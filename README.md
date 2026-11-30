# Civil Defence Volunteer Management System (CDVMS)

CDVMS is a learning project built with Django. It supports citizen enrolment,
volunteer accounts, Civil Defence events, event media and attendance.

## Run the project locally

From the repository folder:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py seed_staff
python manage.py runserver
```

Set `SEED_ADMIN_PASSWORD` in `.env` before running `seed_staff`. Open
`http://127.0.0.1:8000/` for the public site and `/admin/` to manage records.

Run the automated tests with:

```bash
python manage.py test
```

## Choose the website language

Use the language selector in the navigation bar to choose English, हिन्दी, or
ਪੰਜਾਬੀ. The page changes language immediately when you select one. The choice
is saved in a browser cookie and continues across pages and sign-in. Website
interface text is translated;
volunteer names, event details, and other entered information stay in the
language they were written in.

The Hindi and Punjabi catalogs are in `locale/hi/LC_MESSAGES/` and
`locale/pa/LC_MESSAGES/`. When editing translations, regenerate the HTML/Python
catalogs with `makemessages -l hi -l pa` and the dynamic assistant strings with
`makemessages -d djangojs -l hi -l pa`, then compile both with
`compilemessages --locale=hi --locale=pa`. GNU gettext tools are required for
these catalog-maintenance commands; normal app startup uses the compiled
catalogs.

## CDVMS Command Assistant

The shared Command Assistant is available on authenticated pages. It supports
role-scoped questions about volunteers, enrolment applications, events, and
attendance. Database answers use fixed Django ORM queries; the AI provider
cannot run SQL or select records. Volunteer accounts are limited to their own
profile/attendance and upcoming events. The assistant omits passwords,
addresses, phone numbers, and email addresses from its answers.
It can also guide applicants through the actual enrolment form one field at a
time, report the signed-in volunteer's own application status, and offer
role-appropriate links to existing CDVMS pages.

The assistant uses Python's standard-library HTTP client, so no additional
package installation is required. Add provider settings to the **project-root
`.env` file beside `manage.py`** (copy `.env.example` first):

```dotenv
GEMINI_API_KEY=your-google-gemini-api-key
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_LIVE_MODEL=gemini-3.8-live
```

`GEMINI_MODEL` configures text chat and defaults to the stable
`gemini-3.5-flash-lite` model. `GEMINI_LIVE_MODEL` must remain
`gemini-3.8-live` for real-time audio sessions. The voice client streams
microphone audio to Gemini Live and plays native audio responses. Gemini Live
automatically follows English, Hindi, and Punjabi speech and language switches,
including Romanized Hindi/Punjabi and natural Hinglish/Punjlish. It does not use
a separate language-detection request or third-party transcription service;
Gemini Live provides the input and output transcripts. Django
creates a single-use, short-lived Live API token after authentication. The
permanent API key stays on the server. Voice requires microphone permission and
a secure browser context (HTTPS or localhost). Gemini Live free-tier access and
limits depend on the API account and current Google availability. Restart
Django after changing `.env`. Keep `.env` private and never add provider keys to
templates, JavaScript, or committed files.

The assistant also supports confirmed event creation for Wardens/SDM/DC staff
and event opt-in for volunteers. It collects missing details in conversation,
validates them with the existing Django forms/services, shows a preview, and
requires a clear confirmation in the current turn before writing any records.
Read-only queries and action tools are registered in
`accounts/assistant_builtin_tools.py`. To add a trusted tool module, implement
handlers with the registry in `accounts/assistant_tools.py` and add its Python
module path to `CDVMS_ASSISTANT_TOOL_MODULES` in `cdvms/settings.py`. Tool
schemas and role allowlists are enforced by the backend; never register
user-supplied code or SQL.

## Public Civil Defence Guide

The public Civil Defence Guide is available to visitors from the floating chat
button; it does not require an account and cannot read volunteer or staff
records. It retrieves passages from the approved government sources listed in
`enrolment/public_assistant/sources.py`, asks Gemini to answer only from those
passages, and displays source links from the index. When relevant material is
not found, it says so rather than supplying an unsupported answer.

The guide uses the existing server-side `GEMINI_API_KEY` to generate answers.
Its source index is built locally with keyword retrieval, so indexing does not
call Gemini or use embedding quota. Build or refresh the index with:

```bash
python manage.py rebuild_public_knowledge
```

If the development machine cannot reach the configured official websites, build
an index from the approved local knowledge base instead:

```bash
python manage.py rebuild_public_knowledge --local-only
```

The local-only index contains only material stored under
`knowledge base/chandigarh_cdv_knowledge_base/`. It does not fetch or claim to
include current website content. A normal refresh tries every approved
official source. If one is unavailable, the command reports it and keeps that
source's previous successful snapshot when one exists; local material still
allows the first index to be built when a website cannot be reached.

This command fetches configured government pages and PDFs and also ingests PDF,
TXT, and CSV files from `knowledge base/chandigarh_cdv_knowledge_base/`. The
source register and TXT headers supply source names, official URLs, dates, and
verification metadata. PDF page numbers are retained for citations; duplicate
passages are stored once with references to every matching source. Unavailable
or unreadable local files are reported without preventing other local files
from being indexed. When a document has no verified official URL, the assistant
identifies its title and PDF page without inventing a clickable link.

The command needs internet access for configured web sources but does not call
Gemini. Gemini API quota is used when visitors ask questions. Sources that
cannot be fetched are reported, and their last successful snapshots are
retained when available. A new deployment must build its own index. Local
development can use the built-in memory cache for request throttling.
Production must set
`PUBLIC_ASSISTANT_REDIS_URL` in `.env` to a shared Redis URL, for example
`redis://localhost:6379/0`; the public endpoint stays unavailable if production
Redis is not configured or reachable.

## Civil Defence News & Updates

The public news board at `/news/` displays dated updates from approved official
feeds. The NDMA English RSS feed is currently configured. Chandigarh
Administration, Ministry of Home Affairs and Civil Defence source pages are
linked from the board; add a feed to `news/sources.py` only after verifying that
the official website publishes it. A blocked or unavailable feed does not
remove previously saved updates.

Refresh feeds once manually with:

```bash
python manage.py refresh_civil_defence_news
```

The page automatically reloads once per hour to show any updates already
stored in the database. Schedule the feed refresh for the same hourly interval:

- **Windows:** In Task Scheduler, create a task with a repeating 1-hour
  trigger. Set **Program/script** to
  `<project>\venv\Scripts\python.exe`, **Add arguments** to
  `manage.py refresh_civil_defence_news`, and **Start in** to the project root.
- **Linux:** Add a cron entry, replacing the paths with the deployment paths:

  ```cron
  0 * * * * cd /path/to/cdvms && /path/to/cdvms/venv/bin/python manage.py refresh_civil_defence_news >> /path/to/cdvms/news-refresh.log 2>&1
  ```

The task account must be able to read the project `.env` and write to the
database. The dashboard remains available if a source is down; refresh logs
identify failed feeds, and the last successful records are retained.

The page's Gemini assistant uses the server-side `GEMINI_API_KEY` already
documented above. It answers only from the selected official news records and
displays source links with publication dates. As with the public guide, a
production deployment must configure `PUBLIC_ASSISTANT_REDIS_URL` for public
request throttling. If the key or Gemini service is unavailable, the original
news links remain usable.

## Add activity photos to the homepage

Activity photos are uploaded and stored as event media; they are not static
website files.

1. Sign in with a Warden or SDM/DC account.
2. Open **Events**, select an event, then open **Media**.
3. Upload a photo and add a short caption that explains what the photo shows.
4. The newest photos appear on the public homepage carousel automatically.

For a past activity, create the event with its actual date before uploading its
photos. In local development, uploaded files live under `media/event_media/`.
The `media/` directory is ignored by Git, so back up these files separately.
A deployed site must use persistent media storage; local uploads are not part
of a source-code deployment.

## Update the leadership directory

Sign in to Django Admin with an administrator account and open
**Enrolment → Leadership Contacts**. Add one entry for each current office
holder. Enter the verified name and designation; office, official phone,
official email, and a portrait are optional. Use **Display order** to arrange
the page. Turn **Active** off when a person no longer holds that position.
Only active entries appear at `/leadership/`.

The directory does not contain pre-filled names. Confirm current names and
contact details with the Chandigarh Administration before publishing them.

## Public civic issue reporting

The homepage and navigation link to **Report a Civic Issue**. Citizens can
upload a JPEG, PNG, or WEBP photograph up to 5 MB. Gemini first checks whether
the scene plausibly shows a public/shared civic issue; only a positive, high-
confidence result gets a second issue verification and classification call.
Private rooms, unrelated scenes, and inconclusive photos do not receive an AI
category or department. A citizen can submit one of those results only through
an explicit public/shared-space override with a manual category, and the report
still requires staff review. Citizens can correct positive classifications
before submission. AI analysis is optional at runtime: if Gemini is unavailable,
a manual classification path remains. Images are kept under `private_media/civic_issues/`
outside public media URLs and are served only to Warden Head and SDM/DC accounts.
The citizen must consent before the image is sent to Google Gemini. The report
is stored locally and is never forwarded to a government authority.

`GEMINI_API_KEY` is required for automated analysis. `GEMINI_VISION_MODEL` is
optional and defaults to `GEMINI_MODEL` (currently `gemini-3.5-flash-lite`, which
Google lists with image input support). The GenerateContent API supports JSON
Schema constrained output; the backend validates every response again. The
relevance, verification, and classification thresholds are configurable through
`CIVIC_ISSUE_RELEVANCE_THRESHOLD`, `CIVIC_ISSUE_VERIFICATION_THRESHOLD`, and
`CIVIC_ISSUE_CLASSIFICATION_THRESHOLD` (each 0.0–1.0). These are guardrails on
model-reported scores, not calibrated probabilities. `CIVIC_ISSUE_DEPARTMENT_MAP` is an optional
JSON environment variable for overriding category-to-department suggestions;
the defaults in `cdvms/settings.py` are initial routing suggestions and must be
confirmed with the local Chandigarh authorities before operational use. Production public analysis requires
`PUBLIC_ASSISTANT_REDIS_URL` for the shared hourly rate limit. Deployments must
also attach durable private storage for `private_media/`, restrict filesystem
access to the application account, and include it in protected backups. Do not
serve this directory through a static or media web server.

Staff review is available at **Civic Issue Reports** for the existing Warden
Head and SDM/DC roles. Migrations `0004_civicissuereport` and
`0005_civicissuereport_ai_decision_and_more` create the reports table and add
the saved gate decision and separate relevance/verification scores. Run
`python manage.py migrate` after updating the application.

## Add government and Civil Defence logos

Place approved SVG or PNG image files in `static/img/branding/`, using these
base names:

| Logo | File name |
| --- | --- |
| National Emblem of India | `national-emblem.svg` or `national-emblem.png` |
| Fire Services | `fire-services.svg` or `fire-services.png` |
| Civil Defence | `civil-defence.svg` or `civil-defence.png` |
| Home Guards | `home-guards.svg` or `home-guards.png` |

Use official files that you are authorized to publish. SVG is preferred for
logos; transparent PNG files also work. The public pages show each logo when
its file is present. Keep activity photos in event media instead of this
folder. If you add files while `runserver` is open, restart the server if the
new files do not appear immediately.

## Official information sources

The About page summarizes Civil Defence information in original wording and
links to the official pages for current acts, rules, policies, schemes and
training information:

- [Civil Defence Volunteers portal](https://civildefencevolunteers.gov.in/)
- [Directorate General: Civil Defence](https://dgfscdhg.gov.in/civil-defence)
- [Chandigarh State Disaster Management Authority](https://chandigarh.gov.in/sdma)
