"""Forms for events and event media."""

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Event, MediaItem


class EventForm(forms.ModelForm):
    """Warden-facing form; only the editable columns are exposed."""

    class Meta:
        model = Event
        fields = ["title", "description", "event_date", "event_time", "location",
                  "slots_total", "status"]
        widgets = {
            # Native date picker; Django validates the submitted format.
            "event_date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "type": "date",
                    "class": "js-event-date",
                    "placeholder": _("Select event date"),
                    "autocomplete": "off",
                },
            ),
            "event_time": forms.TimeInput(
                format="%H:%M",
                attrs={"type": "time"},
            ),
            "description": forms.Textarea(attrs={"rows": 3}),
        }
        labels = {
            "title": _("Title"),
            "description": _("Description"),
            "event_date": _("Event date"),
            "event_time": _("Event time"),
            "location": _("Location"),
            "slots_total": _("Total volunteer slots"),
            "status": _("Status"),
        }

    def clean_slots_total(self):
        """
        Never allow shrinking slots below what is already filled — that
        would make the event overbooked. Wardens must first move volunteers
        to reserve/cancelled.
        """
        total = self.cleaned_data["slots_total"]
        if self.instance.pk:
            filled = Event.objects.get(pk=self.instance.pk).slots_filled
            if total < filled:
                raise forms.ValidationError(
                    _("%(filled)s volunteers already confirmed — slots cannot be reduced below %(filled)s. Move some to reserve first.")
                    % {"filled": filled}
                )
        return total


class MediaItemForm(forms.ModelForm):
    """Warden-facing upload form: pick a photo + optional caption."""

    class Meta:
        model = MediaItem
        fields = ["image", "caption"]
        labels = {"image": _("Photo"), "caption": _("Caption")}
        widgets = {
            "caption": forms.TextInput(
                attrs={"placeholder": _("e.g. Rescue drill at the river bank")}
            ),
        }
