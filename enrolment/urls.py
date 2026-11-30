"""URLs for the public site + enrolment (enrolment app)."""

from django.urls import path

from .public_assistant import views as public_assistant_views
from . import views

app_name = "enrolment"

urlpatterns = [
    path(
        "assistant/public/chat/",
        public_assistant_views.public_assistant_chat,
        name="public_assistant_chat",
    ),
    # Landing page at the site root — the project urls.py includes this file.
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("leadership/", views.leadership, name="leadership"),
    path("enrol/", views.enrol, name="enrol"),

    # Warden/SDM review queue (Phase 2).
    path("warden/enrolments/", views.review_queue, name="review_queue"),
    path("warden/enrolments/<int:application_id>/approve/", views.review_approve, name="review_approve"),
    path("warden/enrolments/<int:application_id>/reject/", views.review_reject, name="review_reject"),
]
