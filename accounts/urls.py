"""
URLs for authentication: login, logout, post-login role router, and the
password-set (reset) pages used by approval links.
"""

from django.urls import path

from . import assistant_views
from . import views

app_name = "accounts"

urlpatterns = [
    path("assistant/chat/", assistant_views.command_assistant_chat, name="command_assistant_chat"),
    path(
        "assistant/live/token/",
        assistant_views.command_assistant_live_token,
        name="command_assistant_live_token",
    ),
    path(
        "assistant/live/tool/",
        assistant_views.command_assistant_live_tool,
        name="command_assistant_live_tool",
    ),
    path("volunteers/", views.volunteer_list, name="volunteer_list"),
    path("volunteers/new/", views.volunteer_create, name="volunteer_create"),
    path("volunteers/<int:profile_id>/", views.volunteer_detail, name="volunteer_detail"),
    path("volunteers/<int:profile_id>/edit/", views.volunteer_edit, name="volunteer_edit"),
    path("volunteers/<int:profile_id>/skills/", views.volunteer_skills, name="volunteer_skills"),
    path(
        "profile-change-requests/<int:request_id>/<str:decision>/",
        views.review_profile_change_request,
        name="review_profile_change_request",
    ),
    path("volunteers/<int:profile_id>/training/add/", views.training_create, name="training_create"),
    path("training/<int:training_id>/edit/", views.training_edit, name="training_edit"),
    path("training/<int:training_id>/delete/", views.training_delete, name="training_delete"),
    path("training/<int:training_id>/document/", views.training_document, name="training_document"),
    path("volunteers/<int:profile_id>/availability/", views.availability_manage, name="availability_manage"),
    path("availability/<int:availability_id>/edit/", views.availability_edit, name="availability_edit"),
    path("availability/<int:availability_id>/delete/", views.availability_delete, name="availability_delete"),
    path("my-volunteer-profile/", views.my_volunteer_profile, name="my_volunteer_profile"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("router/", views.role_router, name="role_router"),

    # "Set password" flow reached from the link printed on approval.
    path("reset/<uidb64>/<token>/", views.password_reset_confirm, name="password_reset_confirm"),
    path("reset/done/", views.password_reset_complete, name="password_reset_complete"),
]
