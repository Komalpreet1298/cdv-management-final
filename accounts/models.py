"""
Account models for CDVMS.

Two tables live here:
1. User        — the single account table for every logged-in person.
2. VolunteerProfile — extra identity details of APPROVED volunteers,
                 created only when their enrolment application is approved
                 (see accounts/services.py).
"""

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from .storage import PrivateTrainingDocumentStorage
from .validators import validate_training_document


class User(AbstractUser):
    """
    The single account table for every logged-in person in the system.

    Design notes (kept simple on purpose):
    - We extend AbstractUser so we keep Django's battle-tested password
      handling, permissions plumbing, and admin integration for free.
    - AbstractUser logs people in by `username`. The design doc's schema has
      no username column, but keeping it costs nothing and lets us use all of
      Django's built-in auth views unchanged. Email is still required and
      unique, so it can identify an account too.
    - `role` is the heart of our authorisation model: one shared decorator
      (accounts/decorators.py) checks this field to decide who may open
      which route. No granular permission system.
    """

    class Role(models.TextChoices):
        """The four system roles from the design doc."""

        VOLUNTEER = "volunteer", _("Volunteer")
        WARDEN = "warden", _("Warden Head")
        SDM_DC = "sdm_dc", _("SDM / DC")
        OFFICIAL = "official", _("Govt Official")  # read-only, post-MVP

    # New citizens always become volunteers; staff roles are assigned by hand.
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.VOLUNTEER,
        help_text=_("Controls which portal/routes this account can access."),
    )

    # Indian phone numbers: 10 digits, optionally written with +91 prefix.
    phone = models.CharField(max_length=15, blank=True)

    def __str__(self):
        """Admin/list displays show 'name (username)' — easier to read."""
        full_name = self.get_full_name() or self.username
        return f"{full_name} ({self.username})"


class VolunteerSkill(models.Model):
    """A reusable skill label that can be assigned to many volunteers."""

    name = models.CharField(max_length=80, unique=True)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class VolunteerProfile(models.Model):
    """Extra details attached to a User whose role is 'volunteer'."""

    class Status(models.TextChoices):
        ACTIVE = "active", _("Active")
        INACTIVE = "inactive", _("Inactive")  # e.g. left the corps

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="volunteer_profile",
    )
    skills = models.ManyToManyField(
        VolunteerSkill,
        blank=True,
        related_name="volunteer_profiles",
    )
    warden_assigned_skills = models.ManyToManyField(
        VolunteerSkill,
        blank=True,
        related_name="warden_assigned_profiles",
    )

    # Official ID shown on the volunteer card. Format: CDV-B<batch>-T<token>
    # e.g. CDV-B1-T042  →  batch 1, token 42. Unique across all volunteers.
    volunteer_id_code = models.CharField(max_length=30, unique=True)

    address = models.TextField(blank=True)
    blood_group = models.CharField(max_length=5, blank=True)

    # Kept as a plain URL/char field per the design schema; a real photo
    # upload can be attached here in a later phase without schema changes.
    photo_url = models.CharField(max_length=255, blank=True)

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
    )

    # The ID code is built from these two numbers (CDV-B<batch>-T<token>).
    # Storing them separately (instead of only inside the string) lets the
    # database enforce "no duplicate batch+token" via a unique constraint,
    # which is how we safely hand out the next token number.
    batch = models.PositiveIntegerField(default=1)
    token_number = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "token_number"],
                name="unique_volunteer_batch_token",
            )
        ]

    def __str__(self):
        return f"{self.volunteer_id_code} — {self.user.get_full_name() or self.user.username}"


class VolunteerProfileChangeRequest(models.Model):
    """A monthly volunteer profile update awaiting staff review."""

    class Status(models.TextChoices):
        PENDING = "pending", _("Pending")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")

    volunteer = models.ForeignKey(
        VolunteerProfile,
        on_delete=models.CASCADE,
        related_name="profile_change_requests",
    )
    request_month = models.DateField()
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=15, blank=True)
    address = models.TextField(blank=True)
    blood_group = models.CharField(max_length=5, blank=True)
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_profile_change_requests",
    )
    review_note = models.CharField(max_length=255, blank=True)
    notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["submitted_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["volunteer", "request_month"],
                name="unique_volunteer_profile_request_month",
            )
        ]

    def __str__(self):
        return f"Profile change for {self.volunteer} ({self.get_status_display()})"


class VolunteerTraining(models.Model):
    """A training or certification record belonging to one volunteer."""

    volunteer = models.ForeignKey(
        VolunteerProfile,
        on_delete=models.CASCADE,
        related_name="training_records",
    )
    name = models.CharField(max_length=150)
    provider = models.CharField(max_length=150)
    completed_on = models.DateField()
    expires_on = models.DateField(null=True, blank=True)
    certificate = models.FileField(
        upload_to="training_certificates/%Y/%m/",
        storage=PrivateTrainingDocumentStorage(),
        validators=[validate_training_document],
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-completed_on", "name"]

    def clean(self):
        if self.expires_on and self.completed_on and self.expires_on < self.completed_on:
            raise ValidationError({"expires_on": _("Expiry date cannot be before completion date.")})

    @property
    def status(self):
        """Calculate validity from the expiry date instead of storing stale status."""
        from django.utils import timezone

        if self.expires_on and self.expires_on < timezone.localdate():
            return _("Expired")
        return _("Valid")

    def __str__(self):
        return f"{self.name} — {self.volunteer}"


class VolunteerAvailability(models.Model):
    """A volunteer's availability or unavailability on a specific date/time."""

    volunteer = models.ForeignKey(
        VolunteerProfile,
        on_delete=models.CASCADE,
        related_name="availability_records",
    )
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_available = models.BooleanField(default=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["date", "start_time"]
        constraints = [
            models.UniqueConstraint(
                fields=["volunteer", "date", "start_time", "end_time"],
                name="unique_volunteer_availability_period",
            )
        ]

    def clean(self):
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValidationError({"end_time": _("End time must be later than start time.")})

    def __str__(self):
        state = _("Available") if self.is_available else _("Unavailable")
        return f"{self.volunteer} — {self.date} {self.start_time}-{self.end_time} ({state})"


class AuditLog(models.Model):
    """A simple, readable audit trail for admin actions across the CDVMS workflow."""

    class Action(models.TextChoices):
        CREATED = "Created", _("Created")
        UPDATED = "Updated", _("Updated")
        DELETED = "Deleted", _("Deleted")
        APPROVED = "Approved", _("Approved")
        REJECTED = "Rejected", _("Rejected")
        ASSIGNED = "Assigned", _("Assigned")
        OPTED_IN = "Opted In", _("Opted In")
        RESERVE = "Reserve", _("Reserve")
        CANCELLED = "Cancelled", _("Cancelled")
        UPLOADED = "Uploaded", _("Uploaded")
        MARKED = "Marked", _("Marked")

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_actions",
    )
    action = models.CharField(max_length=30, choices=Action.choices)
    module_name = models.CharField(max_length=50, help_text=_("Domain/module affected."))
    object_name = models.CharField(max_length=200, help_text=_("Human-readable name of the object."))
    object_type = models.CharField(max_length=50, blank=True)
    object_id = models.PositiveIntegerField(null=True, blank=True)
    details = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "audit log"
        verbose_name_plural = "audit logs"

    def __str__(self):
        actor_name = self.actor.get_full_name() or self.actor.username if self.actor else "System"
        return f"{actor_name} {self.action} {self.module_name} {self.object_name}"

    @property
    def actor_name(self):
        if not self.actor:
            return "System"
        return self.actor.get_full_name() or self.actor.username
