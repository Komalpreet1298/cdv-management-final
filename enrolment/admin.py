"""
Admin registration for EnrolmentApplication.

Lets a Warden Head eyeball submissions in Django admin immediately, before
the dedicated review-queue UI exists (Phase 2).
"""

from django.contrib import admin

from .models import EnrolmentApplication, LeadershipContact


@admin.register(EnrolmentApplication)
class EnrolmentApplicationAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "email", "status", "applied_at", "reviewed_by")
    list_filter = ("status",)
    search_fields = ("name", "phone", "email")
    # status/reviewed_by are workflow fields — editable here for now; the
    # Phase 2 review queue is the friendly front-end for the same job.
    readonly_fields = ("applied_at",)
    date_hierarchy = "applied_at"


@admin.register(LeadershipContact)
class LeadershipContactAdmin(admin.ModelAdmin):
    """Let an administrator update the public leadership directory easily."""

    list_display = ("name", "designation", "office", "display_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "designation", "office")
    list_editable = ("display_order", "is_active")
    ordering = ("display_order", "name")
from django.contrib import admin

from .models import CivicIssueReport


@admin.register(CivicIssueReport)
class CivicIssueReportAdmin(admin.ModelAdmin):
    """Keep the restricted report records manageable for trusted administrators."""
    list_display = ("tracking_id", "category", "status", "location", "submitted_at")
    list_filter = ("status", "category")
    search_fields = ("tracking_id", "location", "title")
    readonly_fields = ("tracking_id", "submitted_at", "updated_at")
