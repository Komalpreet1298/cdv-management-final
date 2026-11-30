"""
Django settings for the CDVMS project.

WHY this file looks the way it does:
- Every value that changes between machines (secret key, debug mode, database,
  allowed hosts) is read from environment variables via `django-environ`.
  That is what lets us run SQLite in development and switch to Postgres in
  production by changing ONE line in the `.env` file (the DATABASE_URL),
  instead of editing code.
- `.env` is git-ignored; `.env.example` shows what it should contain.
"""

from pathlib import Path
import json

import environ

# BASE_DIR is the folder that contains manage.py. All paths below are built
# from it so the project works no matter where it is cloned on disk.
BASE_DIR = Path(__file__).resolve().parent.parent

# Initialise django-environ and point it at the .env file next to manage.py.
# `ignore_missing_file=True` means the app still boots if .env doesn't exist
# (useful on a fresh clone before you copy .env.example).
env = environ.Env(
    DEBUG=(bool, True),
    SECRET_KEY=(str, "dev-only-insecure-key-change-me"),
    DATABASE_URL=(str, f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
    ALLOWED_HOSTS=(list, []),
    CURRENT_BATCH=(int, 1),  # used later for volunteer ID codes (CDV-B<batch>-T<token>)
    PUBLIC_ASSISTANT_REDIS_URL=(str, ""),
)
environ.Env.read_env(BASE_DIR / ".env", ignore_missing_file=True)

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")

# Application definition -------------------------------------------------------

INSTALLED_APPS = [
    # Django's own apps (admin, auth, sessions...) come first.
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Our project apps — one per domain, kept small and readable.
    "accounts.apps.AccountsConfig",
    "enrolment.apps.EnrolmentConfig",
    "events.apps.EventsConfig",
    "attendance.apps.AttendanceConfig",
    "news.apps.NewsConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "cdvms.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # Project-level `templates/` folder holds base.html and other shared
        # templates; each app keeps its own templates inside the app folder.
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "cdvms.wsgi.application"

# Database ---------------------------------------------------------------------
# Dev default: SQLite (zero setup). Production: set DATABASE_URL in .env to a
# Postgres URL, e.g.
#   DATABASE_URL=postgres://user:password@host:5432/cdvms
DATABASES = {
    "default": env.db("DATABASE_URL"),
}

# Keep the existing default cache local, but use a separate shared cache for
# public chatbot throttling when Redis is configured.
PUBLIC_ASSISTANT_REDIS_URL = env("PUBLIC_ASSISTANT_REDIS_URL")
PUBLIC_ASSISTANT_REDIS_CONFIGURED = bool(PUBLIC_ASSISTANT_REDIS_URL)
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "cdvms-default-cache",
    },
    "public_assistant": (
        {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": PUBLIC_ASSISTANT_REDIS_URL,
        }
        if PUBLIC_ASSISTANT_REDIS_CONFIGURED
        else {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "cdvms-public-assistant-cache",
        }
    ),
}

# Password validation ----------------------------------------------------------
# Default Django checkers — good production defaults, keep them.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalisation ---------------------------------------------------------
# India-specific locale: dd-mm-yyyy style dates and IST everywhere.
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
LANGUAGES = [
    ("en-in", "English"),
    ("hi", "हिन्दी"),
    ("pa", "ਪੰਜਾਬੀ"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]

# Static & media files ----------------------------------------------------------
# Static & media files ----------------------------------------------------------
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# User-uploaded files (event photos etc.) live in /media during development.


# Auth --------------------------------------------------------------------------
# CRITICAL: this must point at our custom User model from the very first
# migration. Changing AUTH_USER_MODEL after the first migrate is famously
# painful — that's why we do it now, in Phase 0.
AUTH_USER_MODEL = "accounts.User"
CDVMS_ASSISTANT_TOOL_MODULES = ["accounts.assistant_builtin_tools"]
PUBLIC_ASSISTANT_INDEX_PATH = (
    BASE_DIR / "enrolment" / "public_assistant" / "data" / "knowledge_index.json"
)
PUBLIC_ASSISTANT_KNOWLEDGE_BASE_PATH = (
    BASE_DIR / "knowledge base" / "chandigarh_cdv_knowledge_base"
)

# Auth URLs live inside the `accounts` app namespace (see accounts/urls.py),
# so the names include the namespace prefix.
LOGIN_URL = "accounts:login"  # used by @login_required and role_required
LOGIN_REDIRECT_URL = "accounts:role_router"  # where login sends users; routes by role
LOGOUT_REDIRECT_URL = "enrolment:home"

# Default primary key field type (kept explicit for reproducibility).
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Volunteer ID generation (see accounts/models.py) ------------------------------
# The current enrolment batch number; token numbers are assigned automatically.
CDVMS_CURRENT_BATCH = env("CURRENT_BATCH")

# Citizen issue triage uses a separate model setting so a vision-capable model
# can be selected without changing the existing chatbots' model configuration.
GEMINI_VISION_MODEL = env("GEMINI_VISION_MODEL", default="")
CIVIC_ISSUE_RELEVANCE_THRESHOLD = env("CIVIC_ISSUE_RELEVANCE_THRESHOLD", default=0.80)
CIVIC_ISSUE_VERIFICATION_THRESHOLD = env("CIVIC_ISSUE_VERIFICATION_THRESHOLD", default=0.78)
CIVIC_ISSUE_CLASSIFICATION_THRESHOLD = env("CIVIC_ISSUE_CLASSIFICATION_THRESHOLD", default=0.72)
if any(not 0.0 <= threshold <= 1.0 for threshold in (
    CIVIC_ISSUE_RELEVANCE_THRESHOLD,
    CIVIC_ISSUE_VERIFICATION_THRESHOLD,
    CIVIC_ISSUE_CLASSIFICATION_THRESHOLD,
)):
    raise ValueError("Civic issue confidence thresholds must be between 0.0 and 1.0.")
_DEFAULT_CIVIC_ISSUE_DEPARTMENTS = {
    "garbage": "Municipal Corporation — Sanitation",
    "pothole": "Municipal Corporation — Roads",
    "streetlight": "Municipal Corporation — Street Lighting",
    "traffic_signal": "Traffic Police / Traffic Engineering",
    "tree_obstruction": "Municipal Corporation — Horticulture",
    "electrical_hazard": "Electricity Department",
    "water_leakage": "Water Supply Department",
    "infrastructure": "Municipal Corporation — Public Works",
    "other": "Municipal Corporation — Citizen Services",
}
_department_overrides = json.loads(env(
    "CIVIC_ISSUE_DEPARTMENT_MAP", default="{}"
))
if not isinstance(_department_overrides, dict):
    raise ValueError("CIVIC_ISSUE_DEPARTMENT_MAP must be a JSON object.")
if any(
    category not in _DEFAULT_CIVIC_ISSUE_DEPARTMENTS
    or not isinstance(department, str)
    or not department.strip()
    or len(department) > 120
    for category, department in _department_overrides.items()
):
    raise ValueError("CIVIC_ISSUE_DEPARTMENT_MAP contains an invalid category or department name.")
CIVIC_ISSUE_DEPARTMENT_MAP = {
    **_DEFAULT_CIVIC_ISSUE_DEPARTMENTS,
    **_department_overrides,
}
