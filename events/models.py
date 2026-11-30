"""
Events models: Event and EventOptIn.

An Event is created by a Warden Head with a fixed number of slots.
Volunteers opt in while slots remain; wardens can manage the final list.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Event(models.Model):
    """A civil-defence activity volunteers can join."""

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", _("Scheduled")
        COMPLETED = "completed", _("Completed")
        CANCELLED = "cancelled", _("Cancelled")

    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    event_date = models.DateField(help_text=_("When the event takes place."))
    event_time = models.TimeField(
        null=True,
        blank=True,
        help_text=_("Optional start time for the event."),
    )
    location = models.CharField(max_length=200)

    slots_total = models.PositiveIntegerField(default=1)
    # Maintained by the application (never edited directly): how many
    # volunteers currently hold an opted-in place. Kept as a column so lists
    # don't have to COUNT() rows for every event shown.
    slots_filled = models.PositiveIntegerField(default=0)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_events",
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.SCHEDULED,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["event_date"]

    @property
    def slots_left(self):
        return max(self.slots_total - self.slots_filled, 0)

    def __str__(self):
        return f"{self.title} ({self.event_date})"


class EventOptIn(models.Model):
    """
    A volunteer's participation record for one event.

    Status meanings (important for slot counting!):
      opted_in — holds a confirmed place; CONSUMES one slot.
      reserve  — waitlisted; does NOT consume a slot.
      cancelled— withdrew; does NOT consume a slot.
    """

    class Status(models.TextChoices):
        OPTED_IN = "opted_in", _("Opted In")
        RESERVE = "reserve", _("Reserve")
        CANCELLED = "cancelled", _("Cancelled")

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="optins",
    )
    volunteer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="event_optins",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.OPTED_IN,
    )
    opted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # One participation row per volunteer per event: re-opting after a
        # cancellation updates this row instead of creating duplicates.
        constraints = [
            models.UniqueConstraint(
                fields=["event", "volunteer"],
                name="unique_optin_per_event",
            )
        ]
        ordering = ["opted_at"]

    def __str__(self):
        return f"{self.volunteer} → {self.event} ({self.get_status_display()})"


class MediaItem(models.Model):
    """
    One photo attached to an event.

    Shown on the public landing banner (most recent first) and in the
    dashboard gallery of volunteers who opted into that event.
    """

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="media",
    )
    # NOTE (schema deviation, flagged in 00-project-context.md): the design
    # doc lists a plain `url` column, but wardens UPLOAD files here, so we
    # store an ImageField (safe upload handling) and expose `.url` as a
    # read-only property below — templates still just call item.url.
    image = models.ImageField(upload_to="event_media/%Y/%m/")
    caption = models.CharField(max_length=200, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="uploaded_media",
    )

    class Meta:
        ordering = ["-uploaded_at"]  # newest photos first everywhere

    @property
    def url(self):
        return self.image.url

    def __str__(self):
        return f"{self.event.title} photo {self.pk}"
