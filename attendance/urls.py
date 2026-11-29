"""URLs for attendance management."""

from django.urls import path

from . import views

app_name = "attendance"

urlpatterns = [
    path("sdm/dashboard/", views.sdm_dashboard, name="sdm_dashboard"),
    path("auditlog/", views.audit_log, name="audit_log"),
    path(
        "warden/events/<int:event_id>/attendance/",
        views.event_attendance,
        name="event_attendance",
    ),
    path(
        "warden/events/<int:event_id>/attendance/add-volunteer/",
        views.event_attendance_add_volunteer,
        name="event_attendance_add_volunteer",
    ),
    path(
        "warden/events/<int:event_id>/attendance/<int:attendance_id>/mark/<str:new_status>/",
        views.event_attendance_mark,
        name="event_attendance_mark",
    ),
    path(
        "warden/events/<int:event_id>/attendance/export/",
        views.event_attendance_export,
        name="event_attendance_export",
    ),
]
