# Phase 3 — Events + Opt-in

Read `@00-project-context.md` first. Builds on Phases 0–2 — extend, don't rebuild.

## Task
Let Warden Heads create events, let Volunteers opt in, and let Warden Heads manage the opted-in list.

## Deliverables
1. **Event model** in the `events` app matching the schema (title, description, event_date, location, slots_total, slots_filled, created_by, status).
2. **Warden: create/edit event** (`/warden/events/new`, `/warden/events/<id>/edit`) — form-based, gated to `warden`/`sdm_dc` roles.
3. **Volunteer: browse upcoming events** (`/dashboard/events`) — gated to `volunteer` role, list of events with `event_date >= today`, each with an "Opt in" button.
4. **Opt-in logic**:
   - Enforce `slots_filled < slots_total` before allowing opt-in.
   - Handle the race condition where two volunteers opt in for the last slot at the same time — use a `select_for_update()` or equivalent DB-level lock inside a transaction, not just a Python-side check-then-write. This is the other spot the design doc flags for a clear "why" comment — explain your approach in-code.
   - Once full, the button should show "Slots full" and be disabled server-side too (not just hidden by JS).
5. **Warden: view + edit volunteer list per event** (`/warden/events/<id>/optins`) — list of `EventOptIn` rows for that event, with the ability to edit an entry (fix a name via the linked profile, remove someone / cancel their opt-in, mark as reserve). Match the sequence diagram flow: GET list, PATCH-style update on edit.

## Out of scope for this phase
No attendance yet (Phase 5). No media gallery yet (Phase 4).

## Acceptance check
As a warden: create an event with slots_total=2. As two different volunteer accounts: opt into it — confirm the button disables after 2 opt-ins, and a 3rd volunteer sees "Slots full". As warden: open the volunteer list for that event and remove one entry, confirm `slots_filled` decrements correctly.
