"""
Admin configuration for the accounts app.

Registering User with a tiny tweak: the `role` and `phone` fields are shown
when editing, so SDM/DC can fix mistakes without touching the database.
"""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.conf import settings

from .models import (
    AuditLog,
    User,
    VolunteerAvailability,
    VolunteerProfile,
    VolunteerSkill,
    VolunteerTraining,
)
from .services import log_audit_action
from .services import next_token_for_batch
from .volunteer_services import log_skill_changes, profile_name


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Read-only event trail for review and investigation."""

    list_display = ("actor_name", "action", "module_name", "object_name", "created_at")
    list_filter = ("action", "actor__role", "module_name", "object_type", "created_at")
    search_fields = ("actor__username", "actor__first_name", "object_name", "details")
    readonly_fields = ("actor", "action", "module_name", "object_name", "object_type", "object_id", "details", "created_at")


@admin.register(User)
class CdvmsUserAdmin(UserAdmin):
    """Standard Django UserAdmin plus our two extra fields."""

    fieldsets = UserAdmin.fieldsets + (
        ("CDVMS role", {"fields": ("role", "phone")}),
    )
    list_display = ("username", "email", "role", "is_active")
    list_filter = UserAdmin.list_filter + ("role",)


@admin.register(VolunteerProfile)
class VolunteerProfileAdmin(admin.ModelAdmin):
    list_display = ("volunteer_id_code", "volunteer_name", "status", "batch", "token_number")
    list_filter = ("status", "batch", "skills")
    search_fields = ("user__username", "user__first_name", "user__last_name", "user__email", "user__phone", "volunteer_id_code")
    exclude = ("skills",)
    readonly_fields = ("volunteer_id_code", "batch", "token_number")

    @admin.display(description="Volunteer")
    def volunteer_name(self, profile):
        return profile_name(profile)

    def save_model(self, request, obj, form, change):
        form._previous_skill_ids = set(obj.skills.values_list("id", flat=True)) if obj.pk else set()
        if not change:
            obj.batch = settings.CDVMS_CURRENT_BATCH
            obj.token_number = next_token_for_batch(obj.batch)
            obj.volunteer_id_code = f"CDV-B{obj.batch}-T{obj.token_number:03d}"
        super().save_model(request, obj, form, change)
        log_audit_action(
            request.user,
            AuditLog.Action.UPDATED if change else AuditLog.Action.CREATED,
            "Volunteer Management",
            profile_name(obj),
            "VolunteerProfile",
            obj.pk,
            "Updated volunteer profile in Django admin." if change else "Created volunteer profile in Django admin.",
        )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        log_skill_changes(request.user, form.instance, getattr(form, "_previous_skill_ids", set()))

    def delete_model(self, request, obj):
        log_audit_action(
            request.user,
            AuditLog.Action.DELETED,
            "Volunteer Management",
            profile_name(obj),
            "VolunteerProfile",
            obj.pk,
            "Deleted volunteer profile in Django admin.",
        )
        for training in obj.training_records.all():
            if training.certificate:
                training.certificate.delete(save=False)
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for profile in queryset:
            self.delete_model(request, profile)


@admin.register(VolunteerSkill)
class VolunteerSkillAdmin(admin.ModelAdmin):
    list_display = ("name", "description")
    search_fields = ("name",)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        log_audit_action(
            request.user,
            AuditLog.Action.UPDATED if change else AuditLog.Action.CREATED,
            "Volunteer Management",
            obj.name,
            "VolunteerSkillCatalog",
            obj.pk,
            "Updated skill catalog entry." if change else "Added skill catalog entry.",
        )

    def delete_model(self, request, obj):
        log_audit_action(request.user, AuditLog.Action.DELETED, "Volunteer Management", obj.name, "VolunteerSkillCatalog", obj.pk, "Removed skill catalog entry.")
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for skill in queryset:
            self.delete_model(request, skill)


@admin.register(VolunteerTraining)
class VolunteerTrainingAdmin(admin.ModelAdmin):
    list_display = ("name", "volunteer", "provider", "completed_on", "expires_on")
    list_filter = ("provider", "completed_on", "expires_on")
    search_fields = ("name", "provider", "volunteer__user__username", "volunteer__user__first_name")
    readonly_fields = ("created_at", "updated_at")

    def has_add_permission(self, request):
        return request.user.role == User.Role.WARDEN

    def has_change_permission(self, request, obj=None):
        return request.user.role == User.Role.WARDEN

    def has_delete_permission(self, request, obj=None):
        return request.user.role == User.Role.WARDEN

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        log_audit_action(
            request.user,
            AuditLog.Action.UPDATED if change else AuditLog.Action.CREATED,
            "Volunteer Management",
            obj.name,
            "VolunteerTraining",
            obj.pk,
            f"{'Updated' if change else 'Added'} training record for {profile_name(obj.volunteer)}.",
        )

    def delete_model(self, request, obj):
        log_audit_action(request.user, AuditLog.Action.DELETED, "Volunteer Management", obj.name, "VolunteerTraining", obj.pk, f"Removed training record for {profile_name(obj.volunteer)}.")
        if obj.certificate:
            obj.certificate.delete(save=False)
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for training in queryset:
            self.delete_model(request, training)


@admin.register(VolunteerAvailability)
class VolunteerAvailabilityAdmin(admin.ModelAdmin):
    list_display = ("volunteer", "date", "start_time", "end_time", "is_available")
    list_filter = ("is_available", "date")
    search_fields = ("volunteer__user__username", "volunteer__user__first_name", "volunteer__user__last_name")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        log_audit_action(
            request.user,
            AuditLog.Action.UPDATED if change else AuditLog.Action.CREATED,
            "Volunteer Management",
            profile_name(obj.volunteer),
            "VolunteerAvailability",
            obj.pk,
            f"{'Updated' if change else 'Added'} availability on {obj.date}.",
        )

    def delete_model(self, request, obj):
        log_audit_action(request.user, AuditLog.Action.DELETED, "Volunteer Management", profile_name(obj.volunteer), "VolunteerAvailability", obj.pk, f"Removed availability on {obj.date}.")
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for record in queryset:
            self.delete_model(request, record)
