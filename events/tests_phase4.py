"""
Tests for the volunteer dashboard + media (Phase 4).

Uses a tiny real PNG so ImageField uploads are exercised honestly.
"""

import struct
import zlib

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import VolunteerProfile
from attendance.models import Attendance
from .models import Event, EventOptIn, MediaItem

User = get_user_model()


def make_volunteer(n=1):
    user = User.objects.create_user(
        username=f"vol{n}", password="vol-pass-123", email=f"vol{n}@example.com",
        first_name=f"Vol {n}", role=User.Role.VOLUNTEER,
    )
    VolunteerProfile.objects.create(
        user=user, volunteer_id_code=f"CDV-B1-T{n:03d}", batch=1, token_number=n,
        address=f"Ward {n}", blood_group="O+",
    )
    return user


def make_event(days_offset, slots_total=5, title="Drill"):
    warden, _ = User.objects.get_or_create(
        username="w9",
        defaults={"role": User.Role.WARDEN},
    )
    return Event.objects.create(
        title=title,
        event_date=timezone.localdate() + timezone.timedelta(days=days_offset),
        location="Ground", slots_total=slots_total, created_by=warden,
    )


def tiny_png():
    """Smallest valid 1x1 PNG — enough to satisfy a real image upload."""

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


class DashboardTest(TestCase):
    def setUp(self):
        self.vol = make_volunteer()
        self.client.login(username="vol1", password="vol-pass-123")

    def test_dashboard_shows_four_sections(self):
        response = self.client.get(reverse("events:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "My Upcoming Events")
        self.assertContains(response, "Past Events")
        self.assertContains(response, "Event Media")
        self.assertContains(response, "My Attendance Record")
        self.assertNotContains(response, "see photos")
        self.assertContains(response, "Browse Events")

    def test_sections_populate_from_real_data(self):
        future = make_event(+7, title="Future Drill")
        past = make_event(-3, title="Old Drill")
        EventOptIn.objects.create(event=future, volunteer=self.vol)
        EventOptIn.objects.create(event=past, volunteer=self.vol)
        Attendance.objects.create(
            event=past, volunteer=self.vol, status=Attendance.Status.PRESENT,
        )

        media_file = SimpleUploadedFile("photo.png", tiny_png(), content_type="image/png")
        MediaItem.objects.create(event=past, image=media_file, caption="Team photo")

        response = self.client.get(reverse("events:dashboard"))
        self.assertContains(response, "Future Drill")   # upcoming section
        self.assertContains(response, "Old Drill")      # past + gallery sections
        self.assertContains(response, "Team photo")     # gallery caption
        self.assertContains(response, "Present")        # attendance badge
        self.assertNotContains(response, "No photos yet")

    def test_profile_view_shows_id_card(self):
        response = self.client.get(reverse("events:profile"))
        self.assertContains(response, "CDV-B1-T001")
        self.assertContains(response, "Vol 1")


class MediaManagementTest(TestCase):
    def setUp(self):
        self.event = make_event(+1)
        User.objects.create_user(username="wd4", password="wd-pass-123", role=User.Role.WARDEN)
        self.warden_client = self.client
        self.warden_client.login(username="wd4", password="wd-pass-123")

    def test_warden_uploads_and_landing_uses_real_media(self):
        upload = SimpleUploadedFile("banner.png", tiny_png(), content_type="image/png")
        response = self.warden_client.post(
            reverse("events:event_media", args=[self.event.id]),
            {"image": upload, "caption": "Camp opening"},
        )
        self.assertRedirects(response, reverse("events:event_media", args=[self.event.id]))
        item = MediaItem.objects.get(caption="Camp opening")
        self.assertTrue(item.image.storage.exists(item.image.name))
        item.image.delete(save=False)  # clean the uploaded file from /media

        # The public banner now prefers real uploads over placeholders.
        response = self.client.get(reverse("enrolment:home"))
        self.assertContains(response, "Camp opening")

    def test_non_warden_cannot_upload(self):
        make_volunteer(7)
        self.client.logout()
        self.client.login(username="vol7", password="vol-pass-123")
        upload = SimpleUploadedFile("x.png", tiny_png(), content_type="image/png")
        response = self.client.post(
            reverse("events:event_media", args=[self.event.id]),
            {"image": upload},
        )
        self.assertEqual(response.status_code, 403)
