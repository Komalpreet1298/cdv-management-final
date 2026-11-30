CHANDIGARH CDV MANAGEMENT - STARTER KNOWLEDGE BASE
==================================================

Purpose
-------
Starter source pack for the RAG feature in the existing CDV Management website.

Important:
- These are source-organised text files, not a complete or legally authoritative manual.
- Some text is transcribed from information/screenshots supplied by the project owner.
- Official web sources are listed in metadata/source_register.csv.
- Verify current designations, officer names, contacts, and operational procedures before public use.
- Do not expose personal volunteer information. Dynamic volunteer counts/availability should come from the application's authorised database, not these static files.

Folder guide
------------
01_organisation/
  Chandigarh SDMA and DDMA membership structures.

02_authority_responsibilities/
  Chandigarh SDMA page information and an excerpt-level summary of the Incident Response Team notification.
  The 2018 Disaster Management Plan is listed as a source, but its full PDF could not be downloaded in this run.

03_civil_defence_training/
  Selected information transcribed from NDRF's official 2026 training calendar.

04_source_images/
  Place original screenshots here. The supplied DDMA screenshot should be copied here by the project owner if it is not already saved locally.

metadata/
  source_register.csv - source URL, source date, extraction status and notes.

RAG ingestion
-------------
The existing public Civil Defence Guide indexes PDF, TXT, and CSV files from this
folder when `python manage.py rebuild_public_knowledge` runs. Source-register rows
and TXT headers provide citation metadata; PDF page numbers are retained. Duplicate
passages keep references to every matching file. Add a `source_file` column to a
source-register row to associate metadata directly with a local file when its URL
does not appear in a TXT header.

Only verified HTTPS URLs from the app's approved government-host list are clickable.
For local documents without a registered official URL, chatbot answers identify the
document and page without fabricating a link. Extraction failures are reported while
readable files remain available. Do not merge SDMA, DDMA, Civil Defence, and
specialist response-force roles into one undifferentiated authority.
