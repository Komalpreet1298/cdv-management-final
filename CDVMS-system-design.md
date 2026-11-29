# CDVMS — Civil Defence Volunteer Management System
### System Design & MVP Plan

---

## 1. Roles & Auth

| Role | Who | Access |
|---|---|---|
| **Citizen (guest)** | Anyone, no login | Landing page, marquee/banner, About page, Enrolment form |
| **Volunteer** | Approved citizens | Dashboard, upcoming events (opt-in), past events, media, own attendance/profile |
| **Warden Head (Admin)** | Local admins | Create/manage events, review enrolment applications, view & edit the opted-in volunteer list per event, view attendance (fetched, not entered manually) |
| **SDM / DC (Super Admin)** | District oversight | Everything Warden Heads can do, across all wardens/events; manage Warden Head accounts; district-wide reports |
| **Associated Govt. Official** | Read-only stakeholders | View-only dashboards/reports (no edit rights) — can be added post-MVP |

**Auth model (recommended for MVP):**
- Single `User` table with a `role` field (`volunteer`, `warden`, `sdm_dc`, `official`).
- Citizens are **not** users until an enrolment application is approved — approval is what creates the `User` + `VolunteerProfile` row and (for MVP) emails/SMS a temporary password, or triggers a "set password" link.
- Session or JWT-based auth, gated by role at the route level (middleware that checks `role` before rendering a portal).
- Keep permissions dead simple for MVP: role → fixed set of allowed routes. Don't build a granular permissions system yet — you don't need it and it adds complexity.

---

## 2. Core Modules

1. **Public site** — banner/marquee of recent activity photos, About page, Enrolment form.
2. **Enrolment workflow** — citizen submits application → sits in a review queue → Warden Head/SDM approves or rejects → on approval, a Volunteer account is created.
3. **Event management** — Warden Heads create events with a title, description, date, location, and `slots_total`. Volunteers opt in; once `slots_filled == slots_total`, the opt-in button disables itself.
4. **Volunteer list management** — Warden Heads see everyone opted into an event, and can edit entries (fix a name, remove someone, mark reserve) directly from that list.
5. **Volunteer dashboard** — upcoming events (with opt-in), past events, event media/gallery, and the volunteer's own attendance history.
6. **Attendance (stub for MVP)** — a dedicated `Attendance` table with a `source` field. For now you just seed/import this from a placeholder (CSV import or a fake endpoint) rather than building the marking app itself — that's a separate future project, but the schema is ready for it.
7. **Media** — photos tied to an event, shown on the volunteer dashboard and the public banner marquee.

---

## 3. Data Model (ER Diagram)

```mermaid
erDiagram
    USER ||--o| VOLUNTEER_PROFILE : has
    USER {
        int id
        string name
        string email
        string phone
        string password_hash
        string role
        datetime created_at
    }
    VOLUNTEER_PROFILE {
        int id
        int user_id
        string volunteer_id_code
        string address
        string blood_group
        string photo_url
        string status
    }
    ENROLMENT_APPLICATION {
        int id
        string name
        string phone
        string email
        string address
        string status
        datetime applied_at
        int reviewed_by
    }
    EVENT {
        int id
        string title
        text description
        date event_date
        string location
        int slots_total
        int slots_filled
        int created_by
        string status
    }
    EVENT_OPT_IN {
        int id
        int event_id
        int volunteer_id
        string status
        datetime opted_at
    }
    ATTENDANCE {
        int id
        int event_id
        int volunteer_id
        string status
        datetime marked_at
        string source
    }
    MEDIA_ITEM {
        int id
        int event_id
        string url
        string caption
        datetime uploaded_at
    }
    EVENT ||--o{ EVENT_OPT_IN : has
    USER ||--o{ EVENT_OPT_IN : makes
    EVENT ||--o{ ATTENDANCE : records
    USER ||--o{ ATTENDANCE : has
    EVENT ||--o{ MEDIA_ITEM : has
    ENROLMENT_APPLICATION ||--o| USER : "becomes (on approval)"
```

---

## 4. High-Level Architecture

```mermaid
flowchart TB
    subgraph Public["Public Site (no login)"]
        A[Landing Page<br/>Banner / Marquee] --> B[About Page]
        A --> C[Enrolment Form]
    end

    C --> F[(Enrolment Applications)]
    F --> G[Warden / SDM Review Queue]
    G -->|Approve| H[Create Volunteer Account]

    subgraph AuthLayer["Auth"]
        D[Login]
        E[Role Router]
    end

    D --> E
    E -->|Volunteer| I[Volunteer Dashboard]
    E -->|Warden Head| J[Warden Portal]
    E -->|SDM / DC| K[SDM/DC Portal]

    I --> L[(Events)]
    J --> L
    J --> M[(Event Opt-ins / Volunteer Lists)]
    I --> M
    J --> N[Attendance Module<br/>stub / external feed]
    K --> L
    K --> M
    K --> N
    L --> O[(Media)]
    I --> O
```

---

## 5. Key Flows

### 5.1 Volunteer opting into an event
```mermaid
sequenceDiagram
    participant V as Volunteer
    participant FE as Frontend
    participant API as Backend API
    participant DB as Database

    V->>FE: Click "Opt in" on Event
    FE->>API: POST /events/{id}/optin
    API->>DB: Check slots_filled < slots_total
    alt Slots available
        DB-->>API: OK
        API->>DB: Insert EventOptIn, increment slots_filled
        API-->>FE: Success
        FE-->>V: Show confirmation
    else Slots full
        DB-->>API: Full
        API-->>FE: Error - Event Full
        FE-->>V: Show "Slots full", disable button
    end
```

### 5.2 Warden Head editing the volunteer list for an event
```mermaid
sequenceDiagram
    participant W as Warden Head
    participant FE as Frontend
    participant API as Backend API
    participant DB as Database

    W->>FE: Open Event > Volunteer List
    FE->>API: GET /events/{id}/optins
    API->>DB: Fetch opted-in volunteers
    DB-->>API: List
    API-->>FE: Render list
    W->>FE: Edit / remove an entry
    FE->>API: PATCH /events/{id}/optins/{optinId}
    API->>DB: Update record
    DB-->>API: OK
    API-->>FE: Updated list
```

### 5.3 Citizen → Volunteer account creation
```mermaid
flowchart LR
    A[Citizen fills Enrolment Form] --> B[Application: status = pending]
    B --> C{Warden/SDM Reviews}
    C -->|Approve| D[Create User + VolunteerProfile]
    D --> E[Volunteer notified: set password / login]
    C -->|Reject| F[Application: status = rejected, citizen notified]
```

---

## 6. Site Map

```mermaid
flowchart LR
    Home --> About
    Home --> Enrol[Enrolment Form]
    Home --> Login
    Login --> VDash[Volunteer Dashboard]
    Login --> WPortal[Warden Portal]
    Login --> APortal["SDM / DC Portal"]

    VDash --> UpcomingEvents
    VDash --> PastEvents
    VDash --> Media
    VDash --> Profile

    WPortal --> CreateEvent
    WPortal --> ManageOptins[Manage Volunteer Lists]
    WPortal --> ReviewEnrolments
    WPortal --> ViewAttendance

    APortal --> AllEvents
    APortal --> AllVolunteers
    APortal --> Reports
    APortal --> ManageWardens
```

---

## 7. Recommended Tech Stack

Given your priority ("easy to understand and work on if I need to change anything") and that this is a CRUD-heavy, form-and-list-heavy app (not a real-time or highly interactive one), I'd default to:

- **Backend + templates: Django** — batteries-included auth, a free admin panel (genuinely useful here — Warden Heads editing volunteer lists is basically Django admin's job), a real ORM, and everything lives in one readable codebase. No separate API layer to maintain in MVP.
- **DB:** SQLite for local dev, Postgres for deployment (Django makes this swap trivial).
- **Frontend:** Django templates + Bootstrap (India-gov sites lean server-rendered, tabular, and information-dense — this fits naturally and avoids a separate frontend build/deploy step).
- **Styling:** a Bootstrap theme customized with the tricolour-adjacent palette (navy/maroon/white), an emblem-style header bar, and a footer with the usual gov.in-style links (Terms, Accessibility, Sitemap) — cosmetic, but easy to layer on later.

*Alternative:* if you or oxalpha are more comfortable with a JS-only stack, Next.js + Prisma + NextAuth works too, but it's two more moving parts (API routes + client state) for no real benefit at this scale. I'd only switch if you already know you want a more app-like, less server-rendered feel later.

I've assumed **Django** for the plan below — say the word if you'd rather go Next.js and I'll adjust.

---

## 8. MVP Build Plan (phased)

**Phase 0 — Setup**
- Repo, Django project skeleton, `User` model with `role`, base templates (navbar/footer with gov theme), deploy target picked (Render/Railway/PythonAnywhere all fine for MVP).

**Phase 1 — Public site + Enrolment**
- Landing page with marquee banner (can hardcode images first, wire to `MediaItem` later), About page, Enrolment form → `EnrolmentApplication` table.

**Phase 2 — Auth + Warden review**
- Login, role-based routing. Warden/SDM review queue: approve/reject applications; approval creates `User` + `VolunteerProfile`.

**Phase 3 — Events + Opt-in**
- Warden: create/edit event, set `slots_total`. Volunteer: see upcoming events, opt in (with slot-limit enforcement). Warden: view + edit the opted-in list per event.

**Phase 4 — Volunteer Dashboard**
- Upcoming events, past events, media gallery per event, own attendance history (reads from `Attendance`, which you seed manually/via CSV for now).

**Phase 5 — Attendance stub + polish**
- `Attendance` table + a simple import (CSV upload or fixture) standing in for "fetched from somewhere." Theme polish, responsive check, SDM/DC portal (mostly read-only reports over the same data).

Each phase is a working, demoable slice — good for feeding to oxalpha one phase at a time rather than the whole spec at once, which will keep the generated code easier to review and correct.

---

## 9. Keeping the code maintainable

- One model file, one views file, one urls file per Django "app" (`accounts`, `enrolment`, `events`, `attendance`) rather than one giant app — makes it easy to hand oxalpha one focused piece at a time.
- No premature abstraction: plain Django views over DRF/GraphQL for MVP; add an API layer only if a mobile attendance app needs one later.
- Keep the role-check logic in one place (a small decorator/middleware), not copy-pasted into every view.
- Comment the "why" on the two genuinely tricky bits — slot-limit race handling and the enrolment→account-creation step — since those are the parts most likely to need revisiting.
