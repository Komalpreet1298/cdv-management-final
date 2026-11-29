# Phase 0 — Project Setup

Read `@00-project-context.md` first for full project context.

## Task
Set up the initial Django project skeleton for CDVMS.

## Deliverables
1. A Django project named `cdvms`, using a virtual environment (`venv`), with a `requirements.txt`.
2. Four Django apps: `accounts`, `enrolment`, `events`, `attendance`.
3. A custom `User` model in `accounts` with a `role` field (choices: `volunteer`, `warden`, `sdm_dc`, `official`), set as `AUTH_USER_MODEL` from the start (don't let me end up needing a painful migration later).
4. Base templates: a `base.html` with a navbar and footer in a simple gov-style theme (navy/maroon/white palette, placeholder emblem/header bar, footer with Terms/Accessibility/Sitemap links — content can be lorem-ipsum for now).
5. SQLite configured for local dev, with settings structured so switching to Postgres later is a one-line `DATABASE_URL` change (use `django-environ` or similar for settings).
6. A working `python manage.py runserver` that shows the base template on `/`.
7. A `.gitignore` appropriate for Django + venv.
8. A short `README.md` explaining how to set up and run the project locally.

## Out of scope for this phase
No auth logic yet, no enrolment form, no events. Just skeleton + base theme + custom User model wired up correctly.

## Before you start
Tell me your plan first (what package versions, folder layout) — I want to review before you generate files.
