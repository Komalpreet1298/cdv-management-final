"""
Enrolment models.

An EnrolmentApplication is filled by a citizen who is NOT yet a user.
Only when a Warden Head / SDM approves it (Phase 2) does it become a real
User + VolunteerProfile. That is why this table stores citizen data on its own.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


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
