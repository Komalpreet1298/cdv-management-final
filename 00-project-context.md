# CDVMS — Project Context
<!-- 
Reference this file (`@00-project-context.md`) in every prompt so the agent has consistent context across phases. Keep this file up to date as decisions change. -->

## What this is
Civil Defence Volunteer Management System (CDVMS) — a Django web app for managing citizen enrolment, event creation, volunteer opt-in, and attendance tracking under a district civil defence structure.

## Roles
- **Citizen (guest)** — no login. Landing page, About, Enrolment form.
- **Volunteer** — approved citizens. Dashboard, upcoming/past events, media, own attendance/profile.
- **Warden Head (Admin)** — local admin. Create/manage events, review enrolment applications, view/edit opted-in volunteer list per event, view attendance (fetched, not manually entered).
- **SDM / DC (Super Admin)** — district oversight. Everything Warden Heads can do, across all wardens/events, plus manage Warden Head accounts and district-wide reports.
- **Associated Govt. Official** — read-only, post-MVP.

## Auth model
- Single `User` table with a `role` field: `volunteer`, `warden`, `sdm_dc`, `official`.
- Citizens are NOT users until an enrolment application is approved. Approval creates the `User` + `VolunteerProfile` and sends a "set password" link (or temp password via email/SMS).
- Session or JWT auth, gated by role at the route level via one shared decorator/middleware — do not copy-paste role checks into every view.
- No granular permissions system for MVP. Role → fixed set of allowed routes only.

## Tech stack
- **Backend:** Django (batteries-included auth, admin panel, ORM). No DRF/GraphQL layer for MVP — plain Django views + templates.
- **DB:** SQLite for local dev, Postgres for deployment.
- **Frontend:** Django templates + Bootstrap. Server-rendered, no separate frontend build step.
- **Styling:** Bootstrap theme, navy/maroon/white palette, emblem-style header bar, gov.in-style footer (Terms, Accessibility, Sitemap).
- **Public information assistant:** An anonymous floating guide in the existing Django site. It uses Gemini with a generated local retrieval index built from explicitly approved government sources and the project's curated local knowledge base (`knowledge base/chandigarh_cdv_knowledge_base/`, PDF/TXT/CSV). It must cite verified source links and publication dates when available, retain PDF page numbers, identify uncitable local documents without inventing URLs, and abstain when the index has no relevant evidence. It must not access CDVMS user or operational records. Rebuild the index with `python manage.py rebuild_public_knowledge`; production requires shared Redis via `PUBLIC_ASSISTANT_REDIS_URL` for public request throttling.
- **Public news dashboard:** A public notice board in the same site, implemented in the `news` domain app. It stores snapshots from verified official RSS feeds, keeps prior items when a feed is unavailable, and uses the existing server-side Gemini integration only with retrieved news. Responses cite source links and publication dates from server-side news records.

## Code organization
- One Django app per domain: `accounts`, `enrolment`, `events`, `attendance`, and the approved `news` public-information domain. Each app gets its own models/views/urls file — don't build one giant app.
- Keep role-check logic in a single decorator/middleware, reused everywhere.
- Comment the "why" on two specifically tricky bits: (1) slot-limit race handling on event opt-in, (2) the enrolment → account-creation step.

## Data model (core tables)
- `User(id, name, email, phone, password_hash, role, created_at)`
- `VolunteerProfile(id, user_id, volunteer_id_code, address, blood_group, photo_url, status)`
  - *Decision update:* `volunteer_id_code` format is `CDV-B<batch>-T<token>` (e.g. CDV-B1-T042).
    `batch` and `token_number` are ALSO stored as explicit columns on `VolunteerProfile`
    (unique together) so duplicate IDs are impossible at the DB level.
  - Volunteer identity/contact fields remain on the linked `User`; skills are a many-to-many relation to `VolunteerSkill`.
- `VolunteerSkill(id, name, description)` — reusable skill catalog assigned to profiles.
- `VolunteerProfile.warden_assigned_skills` tracks staff-assigned skills separately so volunteers cannot remove them from their profile.
- `VolunteerProfileChangeRequest` stores one profile change request per volunteer per calendar month; approved changes are applied by staff and shown to the volunteer on their dashboard.
- `VolunteerTraining(id, volunteer_id, name, provider, completed_on, expires_on, certificate)` — multiple training records per profile. Certificate PDFs are stored outside public `MEDIA_ROOT` and delivered only through an authenticated owner/staff view. Valid/expired status is calculated from expiry date.
- `VolunteerAvailability(id, volunteer_id, date, start_time, end_time, is_available, notes)` — date-specific availability periods; end time must be after start time and duplicate periods are constrained.
- `EnrolmentApplication(id, name, phone, email, address, status, applied_at, reviewed_by)`
- `Event(id, title, description, event_date, location, slots_total, slots_filled, created_by, status)`
- `EventOptIn(id, event_id, volunteer_id, status, opted_at)`
- `Attendance(id, event_id, volunteer_id, status, marked_at, source)`
- `MediaItem(id, event_id, url, caption, uploaded_at)`

## Approved public-news extension
- `CivilDefenceNewsItem(id, source_key, source_name, title, description, category, published_at, url, fetched_at)` stores official feed snapshots for the public notice board. This table is limited to public news and does not add fields to volunteer or operations records.

## Ground rules for the agent
- Don't invent new models/fields without flagging it first — check against this schema.
  - Decision update: the Volunteer Management feature explicitly adds `VolunteerSkill`, `VolunteerTraining`, and `VolunteerAvailability`, and a skills many-to-many field on `VolunteerProfile`; the existing `VolunteerProfile.status` and `User` contact fields remain the source of truth.
  - Approved news-dashboard extension: `news.CivilDefenceNewsItem` is the only new public-news record; add only verified official feeds and keep the Gemini news assistant restricted to retrieved news records.
- Don't add a permissions framework, DRF, or frontend build tooling unless explicitly asked.
- Every phase should end in something runnable and demoable (`python manage.py runserver` should work).
- Flag any assumption you make explicitly in your response, don't silently guess.
- make the code modular, simplified and easy for a beginner to read, understand and adapt according to needs
