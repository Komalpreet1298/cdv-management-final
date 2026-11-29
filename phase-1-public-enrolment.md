# Phase 1 — Public Site + Enrolment

Read `@00-project-context.md` first. This builds on Phase 0's skeleton — don't rebuild the project structure, extend it.

## Task
Build the public-facing site and the citizen enrolment workflow.

## Deliverables
1. **Landing page** (`/`) with a banner/marquee section for recent activity photos. Hardcode 4–6 placeholder images for now (we'll wire this to `MediaItem` in a later phase) — use a simple CSS/Bootstrap carousel or grid, nothing fancy.
2. **About page** (`/about`) — static content, placeholder text is fine, just needs the right template/layout.
3. **Enrolment form** (`/enrol`) — a Django `ModelForm` for `EnrolmentApplication` (name, phone, email, address). On submit:
   - Validate and save with `status = "pending"` and `applied_at = now()`.
   - Show a clear "application received" confirmation page — don't just redirect silently.
   - Basic server-side validation (valid phone format, valid email, required fields). Client-side validation is a nice-to-have, not required.
4. `EnrolmentApplication` model in the `enrolment` app matching the schema in the context file.
5. Django admin registration for `EnrolmentApplication` so I can eyeball submissions immediately, even before the review queue UI exists.

## Out of scope for this phase
No login, no review/approve UI yet (that's Phase 2). No real photos/media system yet (that's Phase 3/4's job) — placeholders only.

## Acceptance check
I should be able to: load the homepage, click through to About, fill out and submit the enrolment form, see a confirmation, and see the new row in Django admin.
