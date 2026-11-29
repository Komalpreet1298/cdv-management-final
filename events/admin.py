"""
Admin registration for the events app — handy for quick fixes and inspection.
"""

from django.contrib import admin

from .models import Event, EventOptIn


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = (
        "title", "event_date", "event_time", "location", "slots_total", "slots_filled", "status",
    )
    list_filter = ("status",)
    search_fields = ("title", "location")


@admin.register(EventOptIn)
class EventOptInAdmin(admin.ModelAdmin):
    list_display = ("volunteer", "event", "status", "opted_at")
    list_filter = ("status",)


from .models import MediaItem  # noqa: E402 (kept at bottom with its own admin)


@admin.register(MediaItem)
class MediaItemAdmin(admin.ModelAdmin):
    list_display = ("event", "caption", "uploaded_at")
    search_fields = ("event__title", "caption")
