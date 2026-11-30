"""URLs for the public site + enrolment (enrolment app)."""

from django.urls import path

from .public_assistant import views as public_assistant_views
from . import views
from .public_issues import views as public_issue_views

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
    path("report-civic-issue/", public_issue_views.report_issue, name="report_issue"),
    path("warden/civic-issues/", public_issue_views.staff_report_list, name="staff_report_list"),
    path("warden/civic-issues/<int:report_id>/", public_issue_views.staff_report_detail, name="staff_report_detail"),
    path("warden/civic-issues/<int:report_id>/photo/", public_issue_views.staff_report_image, name="staff_report_image"),

    # Warden/SDM review queue (Phase 2).
    path("warden/enrolments/", views.review_queue, name="review_queue"),
    path("warden/enrolments/<int:application_id>/approve/", views.review_approve, name="review_approve"),
    path("warden/enrolments/<int:application_id>/reject/", views.review_reject, name="review_reject"),
]
