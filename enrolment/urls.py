"""URLs for the public site + enrolment (enrolment app)."""

from django.urls import path

from . import views

app_name = "enrolment"

urlpatterns = [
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
