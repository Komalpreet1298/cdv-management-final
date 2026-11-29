from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import AuditLog, User
from attendance.models import Attendance
from events.models import Event


class AttendanceModelTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="warden1",
            email="warden1@example.com",
            password="pass1234",
            role=User.Role.WARDEN,
        )
        self.volunteer = User.objects.create_user(
            username="vol1",
            email="vol1@example.com",
            password="pass1234",
            role=User.Role.VOLUNTEER,
        )
        self.event = Event.objects.create(
            title="Flood Relief Drill",
            description="Community drill",
            event_date="2026-10-10",
            location="Delhi",
            slots_total=30,
            created_by=self.admin,
        )

    def test_auto_selected_attendance_tracks_selection_source(self):
        record = Attendance.objects.create(
            event=self.event,
            volunteer=self.volunteer,
            status=Attendance.Status.PRESENT,
            selection_source=Attendance.SelectionSource.AUTO_SELECTED,
            marked_by=self.admin,
            notes="Selected automatically from confirmed volunteers.",
        )

        self.assertEqual(record.selection_source, Attendance.SelectionSource.AUTO_SELECTED)
        self.assertTrue(record.is_auto_selected())
        self.assertFalse(record.is_manual_added())

    def test_manual_added_attendance_tracks_selection_source(self):
        record = Attendance.objects.create(
            event=self.event,
            volunteer=self.volunteer,
            status=Attendance.Status.ABSENT,
            selection_source=Attendance.SelectionSource.MANUAL_ADDED,
            marked_by=self.admin,
            notes="Needed as extra volunteer.",
        )

        self.assertEqual(record.selection_source, Attendance.SelectionSource.MANUAL_ADDED)
        self.assertFalse(record.is_auto_selected())
        self.assertTrue(record.is_manual_added())

    def test_duplicate_attendance_for_same_event_and_volunteer_is_blocked(self):
        Attendance.objects.create(
            event=self.event,
            volunteer=self.volunteer,
            status=Attendance.Status.PRESENT,
            selection_source=Attendance.SelectionSource.AUTO_SELECTED,
            marked_by=self.admin,
        )

        with self.assertRaises((IntegrityError, ValidationError)):
            with transaction.atomic():
                Attendance.objects.create(
                    event=self.event,
                    volunteer=self.volunteer,
                    status=Attendance.Status.ABSENT,
                    selection_source=Attendance.SelectionSource.MANUAL_ADDED,
                    marked_by=self.admin,
                )


class AttendanceSheetViewTest(TestCase):
    def setUp(self):
        self.warden = User.objects.create_user(
            username="warden2",
            email="warden2@example.com",
            password="pass1234",
            role=User.Role.WARDEN,
        )
        self.volunteer = User.objects.create_user(
            username="vol2",
            email="vol2@example.com",
            password="pass1234",
            role=User.Role.VOLUNTEER,
        )
        self.event = Event.objects.create(
            title="Community Clean-up",
            description="Neighborhood cleanup",
            event_date="2026-11-01",
            location="Bengaluru",
            slots_total=10,
            created_by=self.warden,
        )
        self.attendance = Attendance.objects.create(
            event=self.event,
            volunteer=self.volunteer,
            status=Attendance.Status.ABSENT,
            selection_source=Attendance.SelectionSource.AUTO_SELECTED,
            marked_by=self.warden,
            notes="Auto-created from confirmed opt-in.",
        )
        self.client.login(username="warden2", password="pass1234")

    def test_attendance_sheet_loads_for_warden(self):
        response = self.client.get(reverse("attendance:event_attendance", args=[self.event.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Community Clean-up")
        self.assertContains(response, "Present")

    def test_initial_unmarked_attendance_row_renders_without_error(self):
        self.attendance.marked_by = None
        self.attendance.save(update_fields=["marked_by"])

        response = self.client.get(reverse("attendance:event_attendance", args=[self.event.id]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Not marked yet")
        self.assertContains(response, "Absent")

    def test_warden_can_mark_attendance_status(self):
        response = self.client.post(
            reverse("attendance:event_attendance_mark", args=[self.event.id, self.attendance.id, "present"]),
        )
        self.attendance.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.attendance.status, Attendance.Status.PRESENT)

    def test_warden_can_add_extra_volunteer_from_attendance_sheet(self):
        extra_volunteer = User.objects.create_user(
            username="extra-volunteer",
            email="extra@example.com",
            password="pass1234",
            role=User.Role.VOLUNTEER,
        )

        response = self.client.post(
            reverse("attendance:event_attendance_add_volunteer", args=[self.event.id]),
            {
                "volunteer_id": extra_volunteer.id,
                "notes": "Emergency replacement",
            },
        )

        self.assertRedirects(response, reverse("attendance:event_attendance", args=[self.event.id]))
        extra_attendance = Attendance.objects.get(
            event=self.event,
            volunteer=extra_volunteer,
        )
        self.assertEqual(
            extra_attendance.selection_source,
            Attendance.SelectionSource.MANUAL_ADDED,
        )
        self.assertEqual(extra_attendance.status, Attendance.Status.ABSENT)
        self.assertEqual(extra_attendance.notes, "Emergency replacement")

    def test_warden_can_export_attendance_excel(self):
        response = self.client.get(reverse("attendance:event_attendance_export", args=[self.event.id]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("openxmlformats-officedocument.spreadsheetml.sheet", response["Content-Type"])

    def test_volunteer_cannot_open_warden_attendance_sheet(self):
        self.client.logout()
        self.client.login(username="vol2", password="pass1234")

        response = self.client.get(reverse("attendance:event_attendance", args=[self.event.id]))

        self.assertEqual(response.status_code, 403)


class DistrictDashboardViewTest(TestCase):
    def setUp(self):
        self.sdm = User.objects.create_user(
            username="sdm-admin",
            email="sdm@example.com",
            password="pass1234",
            role=User.Role.SDM_DC,
        )
        self.warden = User.objects.create_user(
            username="warden-report",
            email="warden-report@example.com",
            password="pass1234",
            role=User.Role.WARDEN,
        )
        self.volunteer_a = User.objects.create_user(
            username="vol-report-a",
            email="vol-report-a@example.com",
            password="pass1234",
            role=User.Role.VOLUNTEER,
        )
        self.volunteer_b = User.objects.create_user(
            username="vol-report-b",
            email="vol-report-b@example.com",
            password="pass1234",
            role=User.Role.VOLUNTEER,
        )
        self.event_one = Event.objects.create(
            title="Flood Response Drill",
            event_date="2026-10-15",
            location="Patna",
            slots_total=10,
            created_by=self.warden,
        )
        self.event_two = Event.objects.create(
            title="Medical Camp",
            event_date="2026-10-20",
            location="Gaya",
            slots_total=20,
            created_by=self.warden,
        )
        Attendance.objects.create(
            event=self.event_one,
            volunteer=self.volunteer_a,
            status=Attendance.Status.PRESENT,
            selection_source=Attendance.SelectionSource.AUTO_SELECTED,
            marked_by=self.warden,
        )
        Attendance.objects.create(
            event=self.event_two,
            volunteer=self.volunteer_b,
            status=Attendance.Status.ABSENT,
            selection_source=Attendance.SelectionSource.AUTO_SELECTED,
            marked_by=self.warden,
        )
        self.client.login(username="sdm-admin", password="pass1234")

    def test_sdm_dashboard_shows_live_summary_and_recent_events(self):
        response = self.client.get(reverse("attendance:sdm_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "District overview")
        self.assertContains(response, "2")
        self.assertContains(response, "Flood Response Drill")
        self.assertContains(response, "Medical Camp")
        self.assertContains(response, "Present")
        self.assertContains(response, "Absent")


class AuditLogTest(TestCase):
    def test_admin_actions_are_logged_for_dashboard_review(self):
        warden = User.objects.create_user(
            username="audit-warden",
            email="audit-warden@example.com",
            password="pass1234",
            role=User.Role.WARDEN,
        )
        volunteer = User.objects.create_user(
            username="audit-volunteer",
            email="audit-volunteer@example.com",
            password="pass1234",
            role=User.Role.VOLUNTEER,
        )
        self.client.login(username="audit-warden", password="pass1234")

        self.client.post(
            reverse("events:event_create"),
            {
                "title": "Blood Donation Camp",
                "description": "Community blood drive.",
                "event_date": "2026-11-03",
                "location": "New Delhi",
                "slots_total": 15,
                "status": Event.Status.SCHEDULED,
            },
        )

        self.client.post(
            reverse("events:event_manual_attendance_add", args=[Event.objects.get(title="Blood Donation Camp").id]),
            {"volunteer_id": volunteer.id, "notes": "Assigned for duty."},
        )

        self.assertTrue(
            AuditLog.objects.filter(
                action="Created",
                module_name="Event",
                object_name="Blood Donation Camp",
                actor=warden,
            ).exists()
        )
        self.assertTrue(
            AuditLog.objects.filter(
                action="Assigned",
                module_name="Attendance",
                object_name__icontains="audit-volunteer",
                actor=warden,
            ).exists()
        )


class ActivityLogPageTest(TestCase):
    def setUp(self):
        self.sdm = User.objects.create_user(
            username="activity-sdm",
            email="activity-sdm@example.com",
            password="pass1234",
            role=User.Role.SDM_DC,
        )
        self.entry = AuditLog.objects.create(
            actor=self.sdm,
            action=AuditLog.Action.UPDATED,
            module_name="Event",
            object_name="Community Drill",
            object_type="Event",
            object_id=12,
            details="Updated the event schedule.",
        )

    def test_staff_activity_log_displays_audit_fields_and_navigation(self):
        self.client.login(username="activity-sdm", password="pass1234")

        response = self.client.get(reverse("attendance:audit_log"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Activity Log")
        self.assertContains(response, "activity-sdm")
        self.assertContains(response, "Updated")
        self.assertContains(response, "Event")
        self.assertContains(response, "Community Drill")
        self.assertContains(response, "Updated the event schedule.")
        self.assertContains(response, "User role")
        self.assertContains(response, "Object type")
        self.assertContains(response, reverse("attendance:audit_log"))

    def test_activity_log_filters_by_role_module_and_object_type(self):
        warden = User.objects.create_user(
            username="activity-warden",
            email="activity-warden@example.com",
            password="pass1234",
            role=User.Role.WARDEN,
        )
        AuditLog.objects.create(
            actor=warden,
            action=AuditLog.Action.CREATED,
            module_name="Attendance",
            object_name="Community Drill attendance",
            object_type="Attendance",
        )
        self.client.login(username="activity-sdm", password="pass1234")

        response = self.client.get(
            reverse("attendance:audit_log"),
            {"role": User.Role.WARDEN, "module": "Attendance", "object_type": "Attendance"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Community Drill attendance")
        self.assertNotContains(response, "Community Drill</td>")

    def test_activity_log_is_not_embedded_in_district_dashboard(self):
        self.client.login(username="activity-sdm", password="pass1234")

        response = self.client.get(reverse("attendance:sdm_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Recent Audit Activity")
        self.assertNotContains(response, self.entry.details)

    def test_volunteer_cannot_open_activity_log(self):
        User.objects.create_user(
            username="activity-volunteer",
            email="activity-volunteer@example.com",
            password="pass1234",
            role=User.Role.VOLUNTEER,
        )
        self.client.login(username="activity-volunteer", password="pass1234")

        response = self.client.get(reverse("attendance:audit_log"))

        self.assertEqual(response.status_code, 403)
