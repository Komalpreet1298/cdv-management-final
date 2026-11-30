"""
Root URL configuration for CDVMS.

Each app owns its own URLs under a clear prefix (see the include() calls):
  ""        — public site (landing, about, enrolment) from the enrolment app
  /admin/   — Django admin
Later phases add:
  /accounts/...  login, logout, role routing (Phase 2)
  /events, /dashboard/... (Phase 3-4)
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.i18n import JavaScriptCatalog

urlpatterns = [
    path("admin/", admin.site.urls),
    path("i18n/", include("django.conf.urls.i18n")),
    path("jsi18n/", JavaScriptCatalog.as_view(), name="javascript_catalog"),

    # Public Civil Defence news and the source-grounded news assistant.
    path("news/", include("news.urls")),

    # Public site + enrolment lives at the root ("/", "/about/", "/enrol/").
    path("", include("enrolment.urls")),

    # Auth: /accounts/login/, /accounts/logout/, /accounts/router/,
    # plus the "set password" pages reached from approval links (Phase 2).
    path("accounts/", include("accounts.urls")),

    # Events: warden management (/warden/events/...) and volunteer
    # opt-in pages (/dashboard/events/...) — Phase 3.
    path("", include("events.urls")),

    # Attendance: event attendance sheets and export routes.
    path("", include("attendance.urls")),
]

# In development, serve user-uploaded files (/media/...) directly through
# Django. In production your web server (nginx/Apache/etc.) takes this job.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
