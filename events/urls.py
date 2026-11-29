"""URLs for the events app."""

from django.urls import path

from . import views

app_name = "events"

urlpatterns = [
    # Warden / SDM
    path("warden/events/", views.event_list, name="event_list"),
    path("warden/events/new/", views.event_create, name="event_create"),
    path("warden/events/<int:event_id>/edit/", views.event_edit, name="event_edit"),
    path("warden/events/<int:event_id>/optins/", views.event_optins, name="event_optins"),
    path("warden/events/<int:event_id>/media/", views.event_media, name="event_media"),
    path("warden/media/<int:media_id>/delete/", views.media_delete, name="media_delete"),
    path(
        "warden/optins/<int:optin_id>/status/<str:new_status>/",
        views.optin_set_status,
        name="optin_set_status",
    ),
    path(
        "warden/events/<int:event_id>/attendance/add/",
        views.event_manual_attendance_add,
        name="event_manual_attendance_add",
    ),

    # Volunteer
    path("dashboard/", views.dashboard, name="dashboard"),
    path("dashboard/profile/", views.profile_view, name="profile"),
    path("dashboard/events/", views.dashboard_events, name="dashboard_events"),
    path("dashboard/events/<int:event_id>/optin/", views.optin_action, name="optin"),
]
