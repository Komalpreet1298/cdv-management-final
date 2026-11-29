# Phase 4 — Volunteer Dashboard + Media

Read `@00-project-context.md` first. Builds on Phases 0–3 — extend, don't rebuild.

## Task
Build out the full volunteer dashboard and a real media/gallery system, replacing the Phase 1 placeholder banner.

## Deliverables
1. **MediaItem model** in the `events` app (or a new `media` app if you think that's cleaner — tell me which you chose and why): event_id, url, caption, uploaded_at.
2. **Warden: upload media to an event** — simple file upload form attached to an event, stored via Django's default file storage for now (local `/media` folder in dev — leave a comment on where to swap in S3-style storage later).
3. **Public landing page banner**: replace the Phase 1 hardcoded images with a query pulling recent `MediaItem`s across events (e.g. last 12, most recent first).
4. **Volunteer dashboard** (`/dashboard`) with four sections:
   - Upcoming events (opted-in + not-yet-opted-in, clearly distinguished)
   - Past events (event_date < today, that they opted into)
   - Media gallery (media from events they attended/opted into)
   - Own attendance history (reads from `Attendance` — will be empty until Phase 5 seeds it, that's fine, just build the query and an empty-state UI)
5. **Profile view** — volunteer can see their own `VolunteerProfile` (read-only is fine for MVP; editable is a nice-to-have if time allows, not required).

## Acceptance check
As a volunteer with at least one past opt-in and some event media: log in, see all four dashboard sections populate correctly, and confirm the public landing page banner now shows real uploaded media instead of placeholders.
