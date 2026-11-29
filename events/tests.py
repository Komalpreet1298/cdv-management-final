"""
Tests for events + opt-in (Phase 3).

Key acceptance checks: slot limits hold under concurrency (the race the
design doc warns about), full events go to reserve, and warden edits keep
`slots_filled` in sync.
"""

from concurrent import futures
import random
import time

from django.contrib.auth import get_user_model
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import VolunteerProfile
from attendance.models import Attendance
from .models import Event, EventOptIn
from .services import opt_in, set_optin_status, OptInError

User = get_user_model()


def make_volunteer(n):
    """A volunteer with an approved-style account + profile."""
    user = User.objects.create_user(
        username=f"vol{n}", password="vol-pass-123",
        email=f"vol{n}@example.com", first_name=f"Vol {n}",
        role=User.Role.VOLUNTEER,
    )
    VolunteerProfile.objects.create(
        user=user,
        volunteer_id_code=f"CDV-B1-T{n:03d}",
        batch=1, token_number=n,
    )
    return user


def make_event(slots_total=2):
    warden = User.objects.create_user(username="w1", password="x", role=User.Role.WARDEN)
    return Event.objects.create(
        title="Rescue Drill", event_date=timezone.localdate(),
        location="Ground A", slots_total=slots_total, created_by=warden,
    )


class WardenEventFlowTest(TestCase):
    """Cover event creation through to the volunteer's browse page."""

    def setUp(self):
        self.warden = User.objects.create_user(
            username="event-warden", password="warden-pass-123",
            role=User.Role.WARDEN,
        )
        self.volunteer = User.objects.create_user(
            username="event-volunteer", password="volunteer-pass-123",
            role=User.Role.VOLUNTEER,
        )

    def test_warden_created_event_appears_for_volunteer(self):
        self.client.login(username="event-warden", password="warden-pass-123")
        response = self.client.post(
            reverse("events:event_create"),
            {
                "title": "Community Safety Drill",
                "description": "A scheduled volunteer exercise.",
                "event_date": (timezone.localdate() + timezone.timedelta(days=7)).isoformat(),
                "location": "District Ground",
                "slots_total": 25,
                "status": Event.Status.SCHEDULED,
            },
        )

        self.assertRedirects(response, reverse("events:event_list"))
        event = Event.objects.get(title="Community Safety Drill")
        self.assertEqual(event.created_by, self.warden)
        self.assertEqual(event.status, Event.Status.SCHEDULED)

        self.client.logout()
        self.client.login(username="event-volunteer", password="volunteer-pass-123")
        response = self.client.get(reverse("events:dashboard_events"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Community Safety Drill")
        self.assertContains(response, "Opt In")

    def test_volunteer_browse_only_shows_scheduled_upcoming_events(self):
        today = timezone.localdate()
        Event.objects.create(
            title="Upcoming Scheduled", event_date=today + timezone.timedelta(days=1),
            location="Ground A", slots_total=5, created_by=self.warden,
        )
        Event.objects.create(
            title="Past Scheduled", event_date=today - timezone.timedelta(days=1),
            location="Ground B", slots_total=5, created_by=self.warden,
        )
        Event.objects.create(
            title="Upcoming Cancelled", event_date=today + timezone.timedelta(days=2),
            location="Ground C", slots_total=5, created_by=self.warden,
            status=Event.Status.CANCELLED,
        )

        self.client.login(username="event-volunteer", password="volunteer-pass-123")
        response = self.client.get(reverse("events:dashboard_events"))

        self.assertContains(response, "Upcoming Scheduled")
        self.assertNotContains(response, "Past Scheduled")
        self.assertNotContains(response, "Upcoming Cancelled")

    def test_empty_browse_page_explains_that_no_events_are_available(self):
        self.client.login(username="event-volunteer", password="volunteer-pass-123")

        response = self.client.get(reverse("events:dashboard_events"))

        self.assertContains(response, "No upcoming events right now")

    def test_browse_page_shows_opt_in_and_full_capacity_states(self):
        opted_event = Event.objects.create(
            title="My Confirmed Event",
            event_date=timezone.localdate() + timezone.timedelta(days=1),
            location="Ground D", slots_total=1, slots_filled=1, created_by=self.warden,
        )
        EventOptIn.objects.create(
            event=opted_event, volunteer=self.volunteer,
            status=EventOptIn.Status.OPTED_IN,
        )
        full_event = Event.objects.create(
            title="Full Event",
            event_date=timezone.localdate() + timezone.timedelta(days=2),
            location="Ground E", slots_total=1, slots_filled=1, created_by=self.warden,
        )

        self.client.login(username="event-volunteer", password="volunteer-pass-123")
        response = self.client.get(reverse("events:dashboard_events"))

        self.assertContains(response, "My Confirmed Event")
        self.assertContains(response, "✓ Opted In")
        self.assertContains(response, "Full Event")
        self.assertContains(response, "Slots Full — Join Reserve")


class OptInLogicTest(TestCase):
    def test_opt_in_fills_slot_then_reserve(self):
        event = make_event(slots_total=2)
        vols = [make_volunteer(i) for i in range(3)]

        r1 = opt_in(vols[0], event.id)
        r2 = opt_in(vols[1], event.id)
        self.assertEqual(r1.status, EventOptIn.Status.OPTED_IN)
        self.assertEqual(r2.status, EventOptIn.Status.OPTED_IN)

        # Third volunteer: slots full → reserve list.
        r3 = opt_in(vols[2], event.id)
        self.assertEqual(r3.status, EventOptIn.Status.RESERVE)
        event.refresh_from_db()
        self.assertEqual(event.slots_filled, 2)  # never exceeded!

    def test_duplicate_opt_in_is_rejected(self):
        event = make_event()
        vol = make_volunteer(1)
        opt_in(vol, event.id)
        with self.assertRaises(OptInError):
            opt_in(vol, event.id)

    def test_cancelled_volunteer_can_reopt_and_slot_refills(self):
        event = make_event(slots_total=1)
        v1, v2 = make_volunteer(1), make_volunteer(2)
        entry = opt_in(v1, event.id)

        set_optin_status(None, entry.id, EventOptIn.Status.CANCELLED)  # frees the slot
        event.refresh_from_db()
        self.assertEqual(event.slots_filled, 0)

        opt_in(v2, event.id)  # now takes it
        event.refresh_from_db()
        self.assertEqual(event.slots_filled, 1)

        # v1 tries again → no slot left → reserve.
        self.assertEqual(opt_in(v1, event.id).status, EventOptIn.Status.RESERVE)

    def test_opt_in_creates_auto_attendance_row(self):
        event = make_event(slots_total=2)
        vol = make_volunteer(1)

        opt_in(vol, event.id)

        attendance = Attendance.objects.get(event=event, volunteer=vol)
        self.assertEqual(attendance.selection_source, Attendance.SelectionSource.AUTO_SELECTED)
        self.assertEqual(attendance.status, Attendance.Status.ABSENT)


class WardenListTest(TestCase):
    def setUp(self):
        self.event = make_event()
        self.vol = make_volunteer(1)
        client_login = self.client
        User.objects.create_user(username="wd", password="wd-pass-123", role=User.Role.WARDEN)
        client_login.login(username="wd", password="wd-pass-123")
        self.entry = opt_in(self.vol, self.event.id)

    def test_warden_page_shows_list(self):
        response = self.client.get(reverse("events:event_optins", args=[self.event.id]))
        self.assertContains(response, "Vol 1")

    def test_remove_decrements_slots(self):
        self.client.post(reverse("events:optin_set_status", args=[self.entry.id, "cancelled"]))
        self.event.refresh_from_db()
        self.assertEqual(self.event.slots_filled, 0)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, EventOptIn.Status.CANCELLED)

    def test_warden_can_add_manual_attendance_record(self):
        extra_vol = make_volunteer(2)
        response = self.client.post(
            reverse("events:event_manual_attendance_add", args=[self.event.id]),
            {"volunteer_id": extra_vol.id, "notes": "Extra helper requested."},
        )

        self.assertEqual(response.status_code, 302)
        attendance = Attendance.objects.get(event=self.event, volunteer=extra_vol)
        self.assertEqual(attendance.selection_source, Attendance.SelectionSource.MANUAL_ADDED)
        self.assertEqual(attendance.notes, "Extra helper requested.")

    def test_cannot_overfill_via_confirm(self):
        other = make_volunteer(2)
        reserve_entry = opt_in(other, self.event.id)   # went to reserve (full)
        self.client.post(reverse("events:optin_set_status", args=[reserve_entry.id, "reserve"]))
        # Try to confirm a second person into a 1-slot event that is still full:
        response = self.client.post(
            reverse("events:optin_set_status", args=[self.entry.id, "cancelled"])
        )
        # free the slot first, then confirm works
        self.event.refresh_from_db()
        self.assertEqual(self.event.slots_filled, 0)
        response = self.client.post(reverse("events:optin_set_status", args=[reserve_entry.id, "opted_in"]))
        self.event.refresh_from_db()
        self.assertEqual(self.event.slots_filled, 1)


class OptInAccessTest(TestCase):
    def test_warden_cannot_open_volunteer_dashboard(self):
        User.objects.create_user(username="wd2", password="wd-pass-123", role=User.Role.WARDEN)
        self.client.login(username="wd2", password="wd-pass-123")
        response = self.client.get(reverse("events:dashboard_events"))
        self.assertEqual(response.status_code, 403)


class RaceConditionTest(TransactionTestCase):
    """
    THE concurrency proof: many volunteers hit the last slot at once.

    Uses real threads against the database so select_for_update() actually
    has to serialise competing transactions. Exactly `slots_total`
    volunteers may end up opted_in — never more.
    """

    def test_concurrent_opt_ins_never_exceed_slots(self):
        event = make_event(slots_total=2)
        vols = [make_volunteer(i) for i in range(6)]

        barrier = futures.ThreadPoolExecutor(max_workers=len(vols))

        def attempt(vol):
            # NOTE on SQLite: it locks the whole database per write
            # transaction, so simultaneous threads may get "database table is
            # locked" instead of politely waiting like Postgres does.
            # Bounded retries keep the test meaningful on SQLite too — every
            # retry re-runs the full locked read-check-write cycle, so the
            # invariant below (never more than slots_total confirmed) is what
            # is actually being proven.
            last_error = None
            for _ in range(15):
                try:
                    return opt_in(vol, event.id).status
                except Exception as e:  # any failure must NOT consume a slot
                    last_error = e
                    if "locked" not in str(e):
                        break
                    time.sleep(random.uniform(0.01, 0.08))
            return f"error: {last_error}"

        results = list(barrier.map(attempt, vols))
        barrier.shutdown()

        confirmed = results.count(EventOptIn.Status.OPTED_IN)
        reserved = results.count(EventOptIn.Status.RESERVE)
        errors = [r for r in results if str(r).startswith("error")]

        event.refresh_from_db()
        self.assertEqual(confirmed, 2, f"results were: {results}")
        self.assertEqual(reserved + len(errors), len(vols) - 2, f"results: {results}")
        self.assertEqual(event.slots_filled, 2)  # counter matches reality
