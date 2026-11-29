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
