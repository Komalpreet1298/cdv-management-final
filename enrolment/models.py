"""
Enrolment models.

An EnrolmentApplication is filled by a citizen who is NOT yet a user.
Only when a Warden Head / SDM approves it (Phase 2) does it become a real
User + VolunteerProfile. That is why this table stores citizen data on its own.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _
import uuid

from .storage import PrivateCivicIssuePhotoStorage


class EnrolmentApplication(models.Model):
    """A citizen's request to join the Civil Defence volunteer corps."""

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")

    name = models.CharField(max_length=120)
    # Stored as a CharField (not a number field) so leading zeros / "+91" work.
    phone = models.CharField(max_length=15)
    email = models.EmailField()
    address = models.TextField()
    # Store only a password hash until approval creates the User account.
    # The raw password is never written to the database.
    password_hash = models.CharField(max_length=128, blank=True)

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
        help_text=_("Reviewed by a Warden Head or SDM/DC (see Phase 2)."),
    )
    applied_at = models.DateTimeField(auto_now_add=True)

    # Who approved/rejected this application. Null while still pending.
    # SET_NULL keeps the historical row even if that reviewer is deleted.
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_applications",
    )

    class Meta:
        # Newest applications first everywhere the list is shown.
        ordering = ["-applied_at"]
        verbose_name = "Enrolment Application"
        verbose_name_plural = "Enrolment Applications"

    def __str__(self):
        return f"{self.name} ({self.get_status_display()})"


class LeadershipContact(models.Model):
    """A public listing for a current Civil Defence or disaster-management leader.

    Office holders change over time, so staff maintain these records in Django
    Admin instead of having names buried in a template. Optional contact and
    photo fields let the page remain useful when only a name and designation
    are available.
    """

    name = models.CharField(max_length=120)
    designation = models.CharField(max_length=150)
    office = models.CharField(max_length=150, blank=True)
    office_phone = models.CharField(max_length=25, blank=True)
    office_email = models.EmailField(blank=True)
    photo = models.ImageField(upload_to="leadership/", blank=True)
    display_order = models.PositiveIntegerField(
        default=0,
        help_text=_("Smaller numbers appear closer to the top of the directory."),
    )
    is_active = models.BooleanField(
        default=True,
        help_text=_("Turn this off when the person no longer holds this position."),
    )

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name = "Leadership Contact"
        verbose_name_plural = "Leadership Contacts"

    def __str__(self):
        return f"{self.name} — {self.designation}"


class CivicIssueReport(models.Model):
    """A public civic-issue report, including a separate immutable AI prediction.

    Citizen submissions are anonymous. The image uses private storage because
    it may contain people, vehicle plates, or details of a private location.
    """

    class Category(models.TextChoices):
        GARBAGE = "garbage", _("Garbage / sanitation")
        POTHOLE = "pothole", _("Pothole / road damage")
        STREETLIGHT = "streetlight", _("Broken streetlight")
        TRAFFIC_SIGNAL = "traffic_signal", _("Damaged traffic signal")
        TREE_OBSTRUCTION = "tree_obstruction", _("Fallen tree / road obstruction")
        ELECTRICAL_HAZARD = "electrical_hazard", _("Electrical hazard")
        WATER_LEAKAGE = "water_leakage", _("Water leakage")
        INFRASTRUCTURE = "infrastructure", _("Public infrastructure damage")
        OTHER = "other", _("Other / unclassifiable")

    class Status(models.TextChoices):
        SUBMITTED = "submitted", _("Submitted")
        UNDER_REVIEW = "under_review", _("Under review")
        ASSIGNED = "assigned", _("Assigned")
        RESOLVED = "resolved", _("Resolved")
        REJECTED = "rejected", _("Rejected")

    class AIDecision(models.TextChoices):
        CIVIC_ISSUE = "civic_issue_detected", _("Civic issue detected")
        NOT_CIVIC = "not_civic_issue", _("Not a civic issue")
        UNCERTAIN = "uncertain", _("Uncertain")
        IMAGE_UNUSABLE = "image_unusable", _("Image unusable")

    tracking_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    image = models.ImageField(storage=PrivateCivicIssuePhotoStorage(), upload_to="civic_issues/%Y/%m/")
    location = models.CharField(max_length=240)
    category = models.CharField(max_length=32, choices=Category.choices)
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)

    ai_category = models.CharField(max_length=32, choices=Category.choices, blank=True, null=True)
    ai_decision = models.CharField(max_length=24, choices=AIDecision.choices, blank=True)
    ai_is_civic_issue = models.BooleanField(null=True, blank=True)
    ai_relevance_confidence = models.FloatField(null=True, blank=True)
    ai_verification_confidence = models.FloatField(null=True, blank=True)
    ai_reasoning_summary = models.TextField(blank=True)
    ai_title = models.CharField(max_length=160, blank=True, null=True)
    ai_description = models.TextField(blank=True, null=True)
    ai_confidence = models.FloatField(null=True, blank=True)
    ai_visual_observations = models.JSONField(default=list, blank=True)
    ai_priority = models.CharField(max_length=20, blank=True, null=True)
    ai_requires_human_review = models.BooleanField(default=True)
    ai_uncertainty_reason = models.TextField(blank=True, null=True)
    suggested_department = models.CharField(max_length=120, blank=True, null=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUBMITTED)
    assigned_department = models.CharField(max_length=120, blank=True)
    staff_notes = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="reviewed_civic_issue_reports",
    )

    class Meta:
        ordering = ["-submitted_at"]
        verbose_name = _("Civic issue report")
        verbose_name_plural = _("Civic issue reports")

    def __str__(self):
        return f"{self.tracking_id} — {self.get_category_display()}"
