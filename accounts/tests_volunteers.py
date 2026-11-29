from datetime import time, timedelta

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from attendance.models import Attendance
from events.models import Event, EventOptIn

from .forms import VolunteerAvailabilityForm, VolunteerTrainingForm
from .models import (
    AuditLog,
    User,
    VolunteerAvailability,
    VolunteerProfile,
    VolunteerProfileChangeRequest,
    VolunteerSkill,
    VolunteerTraining,
)


def make_volunteer(username, token_number=1, **user_fields):
    """Create a user and their existing one-to-one volunteer profile."""
    user = User.objects.create_user(
        username=username,
        email=user_fields.pop("email", f"{username}@example.com"),
        password="Volunteer-pass-123!",
        first_name=user_fields.pop("first_name", username.title()),
        role=User.Role.VOLUNTEER,
        **user_fields,
    )
    profile = VolunteerProfile.objects.create(
        user=user,
        volunteer_id_code=f"CDV-B1-T{token_number:03d}",
        batch=1,
        token_number=token_number,
        address="Ward 4",
    )
    return user, profile


def make_event(warden, title, offset=1):
    return Event.objects.create(
        title=title,
        event_date=timezone.localdate() + timedelta(days=offset),
        location="District ground",
        slots_total=10,
        created_by=warden,
    )


class VolunteerModelTests(TestCase):
    def setUp(self):
        self.user, self.profile = make_volunteer("model-volunteer")

    def test_profile_can_have_multiple_normalized_skills_and_status(self):
        first, _ = VolunteerSkill.objects.get_or_create(name="First Aid")
        second, _ = VolunteerSkill.objects.get_or_create(name="Crowd Management")
        self.profile.skills.add(first, second)
        self.profile.status = VolunteerProfile.Status.INACTIVE
        self.profile.save()

        self.assertSetEqual(set(self.profile.skills.all()), {first, second})
        self.assertEqual(self.profile.status, VolunteerProfile.Status.INACTIVE)

    def test_training_rejects_expiry_before_completion(self):
        training = VolunteerTraining(
            volunteer=self.profile,
            name="First Aid",
            provider="Red Cross",
            completed_on=timezone.localdate(),
            expires_on=timezone.localdate() - timedelta(days=1),
        )

        with self.assertRaises(ValidationError):
            training.full_clean()

    def test_training_status_is_derived_from_expiry(self):
        training = VolunteerTraining.objects.create(
            volunteer=self.profile,
            name="First Aid",
            provider="Red Cross",
            completed_on=timezone.localdate() - timedelta(days=1),
            expires_on=timezone.localdate() + timedelta(days=1),
        )

        self.assertEqual(training.status, "Valid")
        training.expires_on = timezone.localdate() - timedelta(days=1)
        self.assertEqual(training.status, "Expired")

    def test_availability_rejects_start_at_or_after_end(self):
        form = VolunteerAvailabilityForm(data={
            "date": timezone.localdate().isoformat(),
            "start_time": "14:00",
            "end_time": "14:00",
            "is_available": "on",
            "notes": "",
        })

        self.assertFalse(form.is_valid())
        self.assertIn("end_time", form.errors)

    def test_training_form_rejects_expiry_before_completion(self):
        form = VolunteerTrainingForm(data={
            "name": "First Aid",
            "provider": "Red Cross",
            "completed_on": timezone.localdate().isoformat(),
            "expires_on": (timezone.localdate() - timedelta(days=1)).isoformat(),
        })

        self.assertFalse(form.is_valid())
        self.assertIn("expires_on", form.errors)


class VolunteerManagementViewTests(TestCase):
    def setUp(self):
        self.warden = User.objects.create_user(
            username="volunteer-warden",
            email="warden@example.com",
            password="Warden-pass-123!",
            role=User.Role.WARDEN,
        )
        self.sdm = User.objects.create_user(
            username="volunteer-sdm",
            email="sdm@example.com",
            password="SDM-pass-123!",
            role=User.Role.SDM_DC,
        )
        self.volunteer, self.profile = make_volunteer(
            "directory-volunteer", first_name="Priya", phone="9876543210"
        )
        self.skill, _ = VolunteerSkill.objects.get_or_create(name="First Aid")
        self.profile.skills.add(self.skill)

    def test_authorized_staff_can_open_directory_and_volunteer_cannot(self):
        self.client.login(username="volunteer-warden", password="Warden-pass-123!")
        response = self.client.get(reverse("accounts:volunteer_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Priya")

        self.client.logout()
        self.client.login(username="directory-volunteer", password="Volunteer-pass-123!")
        response = self.client.get(reverse("accounts:volunteer_list"))
        self.assertEqual(response.status_code, 403)

    def test_official_remains_read_only_and_cannot_open_management(self):
        official = User.objects.create_user(
            username="volunteer-official",
            password="Official-pass-123!",
            role=User.Role.OFFICIAL,
        )
        self.client.login(username=official.username, password="Official-pass-123!")

        self.assertEqual(self.client.get(reverse("accounts:volunteer_list")).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("accounts:volunteer_detail", args=[self.profile.pk])).status_code,
            403,
        )

    def test_search_and_skill_status_training_filters(self):
        training = VolunteerTraining.objects.create(
            volunteer=self.profile,
            name="First Aid Certification",
            provider="Red Cross",
            completed_on=timezone.localdate(),
        )
        self.client.login(username="volunteer-sdm", password="SDM-pass-123!")

        response = self.client.get(reverse("accounts:volunteer_list"), {
            "q": "9876543210",
            "status": VolunteerProfile.Status.ACTIVE,
            "skill": self.skill.pk,
            "training": training.name,
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["page_obj"].object_list), [self.profile])

    def test_availability_filter_supports_date_and_time_window(self):
        availability_date = timezone.localdate() + timedelta(days=3)
        VolunteerAvailability.objects.create(
            volunteer=self.profile,
            date=availability_date,
            start_time=time(9, 0),
            end_time=time(13, 0),
        )
        self.client.login(username="volunteer-warden", password="Warden-pass-123!")

        response = self.client.get(reverse("accounts:volunteer_list"), {
            "availability_date": availability_date.isoformat(),
            "availability_start": "10:00",
            "availability_end": "12:00",
        })

        self.assertEqual(list(response.context["page_obj"].object_list), [self.profile])

    def test_directory_paginates(self):
        for number in range(2, 28):
            make_volunteer(f"directory-{number}", token_number=number)
        self.client.login(username="volunteer-sdm", password="SDM-pass-123!")

        first_page = self.client.get(reverse("accounts:volunteer_list"))
        second_page = self.client.get(reverse("accounts:volunteer_list"), {"page": 2})

        self.assertEqual(first_page.context["page_obj"].paginator.num_pages, 2)
        self.assertEqual(second_page.context["page_obj"].number, 2)

    def test_staff_profile_history_and_attendance_summary_are_derived(self):
        present_event = make_event(self.warden, "First Aid Drill", -2)
        absent_event = make_event(self.warden, "Traffic Exercise", -1)
        Attendance.objects.create(
            event=present_event,
            volunteer=self.volunteer,
            status=Attendance.Status.PRESENT,
        )
        Attendance.objects.create(
            event=absent_event,
            volunteer=self.volunteer,
            status=Attendance.Status.ABSENT,
        )
        EventOptIn.objects.create(event=make_event(self.warden, "Opt-in Only"), volunteer=self.volunteer)
        self.client.login(username="volunteer-warden", password="Warden-pass-123!")

        response = self.client.get(reverse("accounts:volunteer_detail", args=[self.profile.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["attendance_summary"]["assigned"], 2)
        self.assertEqual(response.context["attendance_summary"]["attended"], 1)
        self.assertEqual(response.context["attendance_summary"]["absent"], 1)
        self.assertEqual(response.context["attendance_summary"]["percentage"], 50)
        self.assertEqual(response.context["deployments"].count(), 2)
        self.assertContains(response, "First Aid Drill")
        self.assertNotContains(response, "Opt-in Only")

    def test_volunteer_can_view_and_edit_only_own_profile(self):
        other_user, other_profile = make_volunteer("other-profile", token_number=2)
        self.client.login(username=self.volunteer.username, password="Volunteer-pass-123!")

        own_response = self.client.get(reverse("accounts:my_volunteer_profile"))
        other_availability_response = self.client.get(
            reverse("accounts:availability_manage", args=[other_profile.pk])
        )

        self.assertEqual(own_response.status_code, 200)
        self.assertContains(own_response, self.profile.volunteer_id_code)
        self.assertContains(own_response, "Manage Skills")
        self.assertEqual(other_availability_response.status_code, 404)

    def test_profile_change_request_requires_warden_approval_and_notifies_volunteer(self):
        self.client.login(username=self.volunteer.username, password="Volunteer-pass-123!")
        response = self.client.post(reverse("accounts:my_volunteer_profile"), {
            "first_name": "Priya Revised",
            "last_name": "Kumar",
            "email": self.volunteer.email,
            "phone": self.volunteer.phone,
            "address": "Ward 8",
            "blood_group": "O+",
        })

        self.assertRedirects(response, reverse("accounts:my_volunteer_profile"))
        self.volunteer.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.volunteer.first_name, "Priya")
        self.assertEqual(self.profile.address, "Ward 4")
        change_request = VolunteerProfileChangeRequest.objects.get(volunteer=self.profile)
        self.assertEqual(change_request.status, VolunteerProfileChangeRequest.Status.PENDING)
        self.assertEqual(change_request.request_month, timezone.localdate().replace(day=1))

        self.client.logout()
        self.client.login(username=self.warden.username, password="Warden-pass-123!")
        review_page = self.client.get(reverse("events:event_list"))
        self.assertContains(review_page, "Volunteer Profile Change Requests")
        self.assertContains(review_page, "Priya Revised")
        response = self.client.post(reverse(
            "accounts:review_profile_change_request",
            args=[change_request.pk, "approve"],
        ))

        self.assertRedirects(response, reverse("events:event_list"))
        self.volunteer.refresh_from_db()
        self.profile.refresh_from_db()
        change_request.refresh_from_db()
        self.assertEqual(self.volunteer.first_name, "Priya Revised")
        self.assertEqual(self.profile.address, "Ward 8")
        self.assertEqual(change_request.status, VolunteerProfileChangeRequest.Status.APPROVED)
        self.assertEqual(change_request.reviewed_by, self.warden)

        self.client.logout()
        self.client.login(username=self.volunteer.username, password="Volunteer-pass-123!")
        dashboard = self.client.get(reverse("events:dashboard"))
        self.assertContains(dashboard, "Your profile change request was approved by the Warden.")
        change_request.refresh_from_db()
        self.assertIsNotNone(change_request.notified_at)
        self.assertNotContains(
            self.client.get(reverse("events:dashboard")),
            "Your profile change request was approved by the Warden.",
        )

    def test_rejected_profile_request_uses_monthly_limit(self):
        self.client.login(username=self.volunteer.username, password="Volunteer-pass-123!")
        response = self.client.post(reverse("accounts:my_volunteer_profile"), {
            "first_name": "Priya Revised",
            "last_name": "Volunteer",
            "email": self.volunteer.email,
            "phone": self.volunteer.phone,
            "address": "Ward 8",
            "blood_group": "O+",
        })
        self.assertRedirects(response, reverse("accounts:my_volunteer_profile"))
        change_request = VolunteerProfileChangeRequest.objects.get(volunteer=self.profile)

        self.client.logout()
        self.client.login(username=self.warden.username, password="Warden-pass-123!")
        response = self.client.post(reverse(
            "accounts:review_profile_change_request",
            args=[change_request.pk, "reject"],
        ))
        self.assertRedirects(response, reverse("events:event_list"))

        self.volunteer.refresh_from_db()
        self.profile.refresh_from_db()
        change_request.refresh_from_db()
        self.assertEqual(self.volunteer.first_name, "Priya")
        self.assertEqual(self.profile.address, "Ward 4")
        self.assertEqual(change_request.status, VolunteerProfileChangeRequest.Status.REJECTED)

        self.client.logout()
        self.client.login(username=self.volunteer.username, password="Volunteer-pass-123!")
        response = self.client.post(reverse("accounts:my_volunteer_profile"), {
            "first_name": "Priya Again",
            "last_name": "Volunteer",
            "email": self.volunteer.email,
            "phone": self.volunteer.phone,
            "address": "Ward 9",
            "blood_group": "A+",
        })
        self.assertRedirects(response, reverse("accounts:my_volunteer_profile"))
        self.assertEqual(
            VolunteerProfileChangeRequest.objects.filter(volunteer=self.profile).count(),
            1,
        )
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.address, "Ward 4")

    def test_volunteer_can_add_skill_only_to_own_profile(self):
        _, other_profile = make_volunteer("skills-other-profile", token_number=2)
        self.client.login(username=self.volunteer.username, password="Volunteer-pass-123!")

        form_response = self.client.get(
            reverse("accounts:volunteer_skills", args=[self.profile.pk])
        )
        own_response = self.client.post(
            reverse("accounts:volunteer_skills", args=[self.profile.pk]),
            {"skills": [self.skill.pk], "new_skill": "Volunteer Added Skill"},
        )
        other_response = self.client.post(
            reverse("accounts:volunteer_skills", args=[other_profile.pk]),
            {"skills": [], "new_skill": "Unauthorized Skill"},
        )

        self.assertEqual(form_response.status_code, 200)
        self.assertContains(form_response, f'href="{reverse("events:dashboard")}"')
        self.assertEqual(own_response.status_code, 302)
        self.assertRedirects(own_response, reverse("events:dashboard"))
        self.assertEqual(other_response.status_code, 404)
        self.assertTrue(self.profile.skills.filter(name="Volunteer Added Skill").exists())
        self.assertFalse(VolunteerSkill.objects.filter(name="Unauthorized Skill").exists())
        self.assertTrue(AuditLog.objects.filter(
            actor=self.volunteer,
            action=AuditLog.Action.CREATED,
            object_type="VolunteerSkillCatalog",
            object_name="Volunteer Added Skill",
        ).exists())
        self.assertTrue(AuditLog.objects.filter(
            actor=self.volunteer,
            action=AuditLog.Action.CREATED,
            object_type="VolunteerSkill",
            object_name="Volunteer Added Skill",
        ).exists())

    def test_only_warden_can_create_edit_or_delete_training(self):
        training = VolunteerTraining.objects.create(
            volunteer=self.profile,
            name="First Aid",
            provider="Red Cross",
            completed_on=timezone.localdate(),
        )
        for username, password in (
            (self.sdm.username, "SDM-pass-123!"),
            (self.volunteer.username, "Volunteer-pass-123!"),
        ):
            self.client.logout()
            self.client.login(username=username, password=password)
            self.assertEqual(
                self.client.get(reverse("accounts:training_create", args=[self.profile.pk])).status_code,
                403,
            )
            self.assertEqual(
                self.client.get(reverse("accounts:training_edit", args=[training.pk])).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(reverse("accounts:training_delete", args=[training.pk])).status_code,
                403,
            )

        self.client.logout()
        self.client.login(username=self.warden.username, password="Warden-pass-123!")
        profile_response = self.client.get(reverse("accounts:volunteer_detail", args=[self.profile.pk]))
        self.assertEqual(profile_response.status_code, 200)
        self.assertContains(profile_response, reverse("accounts:training_create", args=[self.profile.pk]))

    def test_sdm_can_view_training_but_cannot_see_mutation_controls(self):
        training = VolunteerTraining.objects.create(
            volunteer=self.profile,
            name="First Aid",
            provider="Red Cross",
            completed_on=timezone.localdate(),
        )
        self.client.login(username=self.sdm.username, password="SDM-pass-123!")

        response = self.client.get(reverse("accounts:volunteer_detail", args=[self.profile.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, training.name)
        self.assertNotContains(response, reverse("accounts:training_create", args=[self.profile.pk]))
        self.assertNotContains(response, reverse("accounts:training_edit", args=[training.pk]))

    def test_staff_create_logs_volunteer_creation(self):
        self.client.login(username="volunteer-sdm", password="SDM-pass-123!")
        response = self.client.post(reverse("accounts:volunteer_create"), {
            "username": "created-by-staff",
            "first_name": "Anita",
            "last_name": "Kumar",
            "email": "anita@example.com",
            "phone": "+91 98765 43211",
            "password": "Anita-Initial-Password-921!",
            "password_confirmation": "Anita-Initial-Password-921!",
            "address": "Ward 9",
            "blood_group": "O+",
            "status": VolunteerProfile.Status.ACTIVE,
        })

        self.assertEqual(response.status_code, 302)
        created = User.objects.get(username="created-by-staff")
        self.assertTrue(created.check_password("Anita-Initial-Password-921!"))
        self.assertTrue(AuditLog.objects.filter(
            action=AuditLog.Action.CREATED,
            object_type="VolunteerProfile",
            object_id=created.volunteer_profile.pk,
        ).exists())
        self.assertFalse(created.volunteer_profile.skills.exists())

    def test_profile_status_and_skill_changes_are_audited(self):
        self.client.login(username="volunteer-sdm", password="SDM-pass-123!")

        response = self.client.post(reverse("accounts:volunteer_edit", args=[self.profile.pk]), {
            "first_name": "Priya",
            "last_name": "Volunteer",
            "email": self.volunteer.email,
            "phone": self.volunteer.phone,
            "address": self.profile.address,
            "blood_group": "",
            "status": VolunteerProfile.Status.INACTIVE,
        })

        self.assertEqual(response.status_code, 302)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.status, VolunteerProfile.Status.INACTIVE)
        self.assertTrue(AuditLog.objects.filter(
            action=AuditLog.Action.UPDATED,
            object_type="VolunteerProfile",
            details__contains="Status changed",
        ).exists())

    def test_warden_can_assign_skills_volunteer_cannot_remove(self):
        self.client.login(username="volunteer-warden", password="Warden-pass-123!")
        response = self.client.post(
            reverse("accounts:volunteer_skills", args=[self.profile.pk]),
            {"skills": [], "new_skill": "Radio Operations"},
        )

        self.assertRedirects(
            response,
            reverse("accounts:volunteer_detail", args=[self.profile.pk]),
        )
        locked_skill = VolunteerSkill.objects.get(name="Radio Operations")
        self.assertTrue(self.profile.skills.filter(pk=locked_skill.pk).exists())
        self.assertTrue(self.profile.warden_assigned_skills.filter(pk=locked_skill.pk).exists())

        self.client.logout()
        self.client.login(username=self.volunteer.username, password="Volunteer-pass-123!")
        response = self.client.post(
            reverse("accounts:volunteer_skills", args=[self.profile.pk]),
            {"skills": [], "new_skill": ""},
        )

        self.assertRedirects(response, reverse("events:dashboard"))
        self.assertTrue(self.profile.skills.filter(pk=locked_skill.pk).exists())
        self.assertFalse(self.profile.skills.filter(pk=self.skill.pk).exists())

    def test_warden_can_open_skill_assignment_form(self):
        self.client.login(username="volunteer-warden", password="Warden-pass-123!")

        detail_response = self.client.get(
            reverse("accounts:volunteer_detail", args=[self.profile.pk])
        )
        response = self.client.get(
            reverse("accounts:volunteer_skills", args=[self.profile.pk])
        )

        self.assertContains(
            detail_response,
            reverse("accounts:volunteer_skills", args=[self.profile.pk]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Skills assigned by staff")
        self.assertContains(response, "cannot be removed by the volunteer")

    def test_training_and_availability_changes_are_audited(self):
        self.client.login(username="volunteer-warden", password="Warden-pass-123!")
        training_response = self.client.post(
            reverse("accounts:training_create", args=[self.profile.pk]),
            {
                "name": "First Aid Certification",
                "provider": "Red Cross",
                "completed_on": timezone.localdate().isoformat(),
                "expires_on": "",
            },
        )
        availability_date = timezone.localdate() + timedelta(days=1)
        availability_response = self.client.post(
            reverse("accounts:availability_manage", args=[self.profile.pk]),
            {
                "date": availability_date.isoformat(),
                "start_time": "09:00",
                "end_time": "13:00",
                "is_available": "on",
                "notes": "Morning shift",
            },
        )

        self.assertEqual(training_response.status_code, 302)
        self.assertEqual(availability_response.status_code, 302)
        self.assertTrue(AuditLog.objects.filter(object_type="VolunteerTraining", action=AuditLog.Action.CREATED).exists())
        self.assertTrue(AuditLog.objects.filter(object_type="VolunteerAvailability", action=AuditLog.Action.CREATED).exists())

    def test_certificate_is_downloaded_only_by_owner_or_staff(self):
        training = VolunteerTraining.objects.create(
            volunteer=self.profile,
            name="First Aid",
            provider="Red Cross",
            completed_on=timezone.localdate(),
        )
        training.certificate.save("certificate.pdf", ContentFile(b"%PDF-1.4 private test"), save=True)
        other_user, _ = make_volunteer("certificate-other", token_number=2)
        self.client.login(username=other_user.username, password="Volunteer-pass-123!")

        self.assertEqual(
            self.client.get(reverse("accounts:training_document", args=[training.pk])).status_code,
            404,
        )
        self.client.logout()
        self.client.login(username=self.volunteer.username, password="Volunteer-pass-123!")
        owner_response = self.client.get(reverse("accounts:training_document", args=[training.pk]))

        self.assertEqual(owner_response.status_code, 200)
        self.assertEqual(owner_response["Content-Type"], "application/pdf")
        self.assertEqual(b"".join(owner_response.streaming_content), b"%PDF-1.4 private test")


class VolunteerAdminTests(TestCase):
    def test_superuser_can_create_profile_with_generated_id_in_admin(self):
        admin_user = User.objects.create_superuser(
            username="volunteer-admin",
            email="admin@example.com",
            password="Admin-pass-123!",
        )
        volunteer = User.objects.create_user(
            username="admin-managed",
            email="admin-managed@example.com",
            password="Volunteer-pass-123!",
            role=User.Role.VOLUNTEER,
        )
        self.client.login(username=admin_user.username, password="Admin-pass-123!")

        response = self.client.post(reverse("admin:accounts_volunteerprofile_add"), {
            "user": volunteer.pk,
            "address": "Ward 10",
            "blood_group": "AB+",
            "status": VolunteerProfile.Status.ACTIVE,
            "skills": [],
            "_save": "Save",
        })

        self.assertEqual(response.status_code, 302)
        profile = volunteer.volunteer_profile
        self.assertEqual(profile.volunteer_id_code, "CDV-B1-T001")
        self.assertTrue(AuditLog.objects.filter(
            actor=admin_user,
            action=AuditLog.Action.CREATED,
            object_type="VolunteerProfile",
            object_id=profile.pk,
        ).exists())