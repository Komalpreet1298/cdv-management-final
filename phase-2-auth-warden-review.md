# Phase 2 — Auth + Warden Review Queue

Read `@00-project-context.md` first. This builds on Phases 0–1 — extend, don't rebuild.

## Task
Add login, role-based routing, and the enrolment review workflow.

## Deliverables
1. **Login page** using Django's built-in auth views (customize the template to match our theme, don't reinvent the auth logic).
2. **Role-based routing**: a single reusable decorator (e.g. `@role_required("warden", "sdm_dc")`) used to gate views — not copy-pasted permission checks. Explain where you put it and why.
3. **Review queue** (`/warden/enrolments`) visible to `warden` and `sdm_dc` roles: a list of `EnrolmentApplication` rows with `status = "pending"`, each with Approve/Reject buttons.
4. **Approval flow**: on Approve —
   - Create a `User` (role=`volunteer`) + `VolunteerProfile` from the application data.
   - Generate a `volunteer_id_code` (define a simple scheme, e.g. `CDV-<district>-<sequence>` — pick something sensible and tell me what you chose).
   - Set `EnrolmentApplication.status = "approved"` and `reviewed_by`.
   - For MVP: don't wire up real email/SMS sending yet — instead, generate a Django `PasswordResetForm`-style "set password" link and just print/log it to the console, with a clear code comment marking where real email delivery would plug in later.
5. **Rejection flow**: sets `status = "rejected"`, `reviewed_by`. No account created.
6. Warden/SDM cannot see or approve their own... (n/a, just make sure only pending applications show by default, with a simple filter for approved/rejected history).

## Comment the tricky bit
This is one of the two places the design doc flags as needing a clear "why" comment — explain in-code why approval is the trigger for account creation rather than doing it at submission time.

## Acceptance check
I should be able to log in as a seeded warden user, see pending applications, approve one, and confirm a new `User`+`VolunteerProfile` exists with a printed "set password" link in the console/logs.
