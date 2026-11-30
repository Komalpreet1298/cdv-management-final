# AGENTS.md

> Status: Phases 0–4 built and working. Verify commands below against
> requirements.txt/settings.py if anything changes.

## Why this project exists (read before writing any code)

This is a LEARNING project — the user is new and building CDVMS to learn. This
shapes everything:

- Write teaching-quality code: comment generously and use docstrings on
  models/views/forms. The usual "minimal comments" rule is explicitly OVERRIDDEN
  here — explain the why, not just the what.
- Keep it simple: modular, beginner-readable, flat folder structure. No clever
  abstractions, no premature optimization, nothing unnecessarily complex.
- The site MUST look like an Indian government website: navy/maroon/white palette,
  emblem-style header bar, gov.in-style footer (Terms / Accessibility / Sitemap).
  Follow this theme consistently across all pages.
- Never silently assume an external service exists. If anything needs setting up
  (a database beyond dev defaults, API keys, email/SMS provider), tell the user
  exactly what to create/install BEFORE relying on it.
- Flag assumptions explicitly instead of guessing silently.
- Learning ≠ prototype. This must be a FULLY FUNCTIONAL, production-ready app.
  No dummy/throwaway code, ever. Some features are deliberately deferred by the
  design doc (attendance seeded via CSV, console-logged "set password" link,
  placeholder banner images) — implement those deferrals exactly as scoped, but
  everything that IS built must be production quality: real validation, security,
  error handling included.

## What this is

CDVMS — Civil Defence Volunteer Management System: a plain-Django web app for citizen
enrolment, civil-defence events, volunteer opt-in, and attendance tracking.
Full design doc: `CDVMS-system-design.md`.

## How work is organized (read first)

- `00-project-context.md` is the canonical context file — roles, auth model, core
  schema, and agent ground rules. Every phase prompt references it via
  `@00-project-context.md`. Keep it up to date as decisions change.
- `phase-N-*.md` files scope each build phase (0–4 exist; the design doc also plans
  a Phase 5 — attendance stub + SDM reports — with no file yet). Work one phase at a
  time, and "extend, don't rebuild": never regenerate earlier phases' structure.

## Hard constraints (violate only if explicitly asked)

- Plain Django views + templates + Bootstrap. No DRF/GraphQL, no API layer, no
  frontend build tooling.
- One Django app per domain: `accounts`, `enrolment`, `events`, `attendance`, and
  the approved public-information `news` domain — never one giant app.
- Custom `User` in `accounts` with `role` choices `volunteer | warden | sdm_dc |
  official`, wired as `AUTH_USER_MODEL` from the very first migration.
- Citizens are NOT users until their `EnrolmentApplication` is approved; approval is
  what creates `User` + `VolunteerProfile` and prints/logs a "set password" link
  (real email/SMS comes later).
- Gate routes through one shared decorator/middleware (e.g.
  `@role_required("warden", "sdm_dc")`) — never copy-paste role checks into views.
  No granular permissions framework for MVP.
- Core operational tables are fixed in `00-project-context.md`. The approved
  news dashboard adds only its documented `CivilDefenceNewsItem` feed cache;
  do not invent other models/fields or alter volunteer and operations data.
- Two spots REQUIRE a "why" comment: (1) slot-limit race on event opt-in — use
  `select_for_update()` inside a transaction, not a Python-side check-then-write;
  (2) the enrolment → account-creation trigger.
- Attendance is a stub for MVP: rows are seeded via CSV/fixture, never entered
  manually; the `source` field anticipates a future external marking app.
- Settings must keep the SQLite(dev) → Postgres(deploy) swap to a one-line
  `DATABASE_URL` change (e.g. `django-environ`).

## Commands

Verified working (run from repo root; `venv/` lives in-repo):

- Setup: `python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt`
  then `cp .env.example .env` and `python manage.py migrate`
- Run dev server: `python manage.py runserver` — every phase must end here working
  and demoable
- After model changes: `python manage.py makemigrations && python manage.py migrate`
- Tests (all): `python manage.py test` — single app: `python manage.py test events`;
  single case: `python manage.py test events.tests.RaceConditionTest`
- Seed first admin: `python manage.py seed_staff` (reads SEED_* vars from .env)
- Demo accounts in dev db: warden1 / vol1 (see README + .env.example)

## Gotchas learned the hard way

- URL names are NAMESPACED (`accounts:login`, `enrolment:home`, `events:optin`) —
  settings.LOGIN_URL etc. and all `{% url %}` tags must include the namespace.
- Django 5: logout requires POST; `BaseUserManager.make_random_password` was removed —
  use `django.utils.crypto.get_random_string`.
- Child templates do NOT inherit `{% load static %}` from base.html.
- The race-condition tests retry on SQLite "database table is locked" (whole-DB
  locking); on Postgres they run without retries.

## Public news dashboard

- The `news` app is a separate domain inside this same Django project, not a
  standalone application. It stores dated snapshots from approved official
  feeds and never reads volunteer or operational records.
- Add a feed only after verifying that the official website publishes it. A
  failed refresh must preserve saved updates and report the unavailable source.
- Production periodic refreshes use the host scheduler to run
  `python manage.py refresh_civil_defence_news`; see README.md for setup.
- The news assistant uses Gemini only with retrieved news records, and links
  and publication dates are rendered from server-side source metadata.
