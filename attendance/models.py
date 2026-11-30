"""Attendance records for volunteer events."""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from events.models import Event


class Attendance(models.Model):
    """One volunteer's event attendance record."""

    class Status(models.TextChoices):
        PRESENT = "present", _("Present")
        ABSENT = "absent", _("Absent")
        LATE = "late", _("Late")

    class SelectionSource(models.TextChoices):
        AUTO_SELECTED = "auto_selected", _("Auto Selected")
        MANUAL_ADDED = "manual_added", _("Manual Added")

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="attendance_records",
    )
    volunteer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="attendance_records",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ABSENT,
    )
    selection_source = models.CharField(
        max_length=20,
        choices=SelectionSource.choices,
        default=SelectionSource.AUTO_SELECTED,
        help_text=_("Whether the volunteer was picked automatically or added manually."),
    )
    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="attendance_markings",
        help_text=_("Admin or warden who last changed this record."),
    )
    marked_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "volunteer"],
                name="unique_attendance_per_event",
            )
        ]
        ordering = ["-marked_at"]

    def is_auto_selected(self):
        """Return True when the attendance row came from the confirmed-volunteer selection."""
        return self.selection_source == self.SelectionSource.AUTO_SELECTED

    def is_manual_added(self):
        """Return True when the attendance row was manually inserted by a warden."""
        return self.selection_source == self.SelectionSource.MANUAL_ADDED

    def __str__(self):
        return f"{self.volunteer} @ {self.event}: {self.get_status_display()}"
