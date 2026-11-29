"""Admin registration for attendance records."""

from django.contrib import admin

from .models import Attendance


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = (
        "volunteer",
        "event",
        "status",
        "selection_source",
        "marked_by",
        "marked_at",
    )
    list_filter = ("status", "selection_source", "marked_by")
    search_fields = ("volunteer__username", "event__title", "notes")
    readonly_fields = ("marked_at",)
