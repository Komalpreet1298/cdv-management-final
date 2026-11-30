"""Fetch approved official sources and build a generated local RAG index."""

import csv
import hashlib
import html
from html.parser import HTMLParser
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from io import BytesIO

from django.conf import settings
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from .sources import SOURCES, GovernmentSource, is_approved_url

logger = logging.getLogger(__name__)

MAX_SOURCE_BYTES = 25 * 1024 * 1024
MAX_PDF_PAGES = 500
MAX_CHUNKS_PER_SOURCE = 1000
CHUNK_CHARACTERS = 1400
CHUNK_OVERLAP = 180
SOURCE_REGISTER_RELATIVE_PATH = Path("metadata") / "source_register.csv"
_SOURCE_METADATA_FIELDS = {
    "category",
    "extraction_status",
    "notification_date",
    "published_listed_on_source_page",
    "retrieved",
    "source",
    "source_type",
    "source_url",
    "subcategory",
    "verification_status",
}


class SourceIngestionError(Exception):
    """A source could not be fetched or converted into searchable text."""


class _ApprovedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        destination = urllib.parse.urljoin(request.full_url, new_url)
        if not is_approved_url(destination):
            raise SourceIngestionError("An approved source redirected to an unapproved host.")
        return super().redirect_request(
            request, file_pointer, code, message, headers, destination
        )


class _HTMLTextParser(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "header", "nav", "footer"}
    BLOCK_TAGS = {"br", "p", "div", "section", "article", "li", "h1", "h2", "h3", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.title_parts = []
        self._skipped_tags = []
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP_TAGS:
            self._skipped_tags.append(tag)
            return
        if self._skipped_tags:
            return
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self._skipped_tags:
            if tag == self._skipped_tags[-1]:
                self._skipped_tags.pop()
            return
        if tag == "title":
            self._in_title = False
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._skipped_tags:
            return
        if self._in_title:
            self.title_parts.append(data)
        self.parts.append(data)


def _validate_source(source):
    if not isinstance(source, GovernmentSource) or not is_approved_url(source.url):
        raise SourceIngestionError("A source URL is not on the approved HTTPS host list.")
    if source.kind not in {"html", "pdf"}:
        raise SourceIngestionError("The source type must be HTML or PDF.")


def _download_source(source):
    _validate_source(source)
    request = urllib.request.Request(
        source.url,
        headers={"User-Agent": "CDVMS-Public-Information-Assistant/1.0"},
    )
    opener = urllib.request.build_opener(_ApprovedRedirectHandler())
    try:
        with opener.open(request, timeout=25) as response:
            final_url = response.geturl()
            if not is_approved_url(final_url):
                raise SourceIngestionError("The source resolved to an unapproved URL.")
            body = response.read(MAX_SOURCE_BYTES + 1)
            content_type = response.headers.get_content_type()
    except urllib.error.HTTPError as error:
        raise SourceIngestionError(f"Source returned HTTP {error.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        logger.warning("Official source fetch failed (%s): %s", source.source_id, type(error).__name__)
        raise SourceIngestionError("The official source could not be fetched.") from None

    if len(body) > MAX_SOURCE_BYTES:
        raise SourceIngestionError("The source exceeds the configured download size limit.")
    return final_url, content_type, body


def _normalise_text(value):
    value = unicodedata.normalize("NFKC", html.unescape(value))
    return " ".join(value.split())


def _extract_html(source, body):
    parser = _HTMLTextParser()
    try:
        parser.feed(body.decode("utf-8", errors="replace"))
    except (ValueError, AssertionError):
        raise SourceIngestionError("The official HTML page could not be parsed.") from None
    title = _normalise_text(" ".join(parser.title_parts)) or source.title
    text = _normalise_text(" ".join(parser.parts))
    if len(text) < 80:
        raise SourceIngestionError("The official HTML page did not contain readable body text.")
    return [{"title": title, "text": text, "page": None}]


def _extract_pdf(source, body):
    if not body.startswith(b"%PDF-"):
        raise SourceIngestionError("The source did not contain a valid PDF document.")
    try:
        reader = PdfReader(BytesIO(body), strict=False)
        if reader.is_encrypted:
            raise SourceIngestionError("The PDF is encrypted and cannot be indexed.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise SourceIngestionError("The PDF exceeds the configured page limit.")
        pages = []
        for page_number, page in enumerate(reader.pages, start=1):
            try:
                text = _normalise_text(page.extract_text() or "")
            except (PdfReadError, ValueError, TypeError, KeyError, AttributeError) as error:
                logger.warning(
                    "Could not extract PDF page %s from %s (%s).",
                    page_number,
                    source.source_id,
                    type(error).__name__,
                )
                continue
            if text:
                pages.append({
                    "title": source.title,
                    "text": text,
                    "page": page_number,
                })
    except (PdfReadError, ValueError, TypeError, KeyError, OSError) as error:
        logger.warning(
            "Could not read PDF source %s (%s).",
            source.source_id,
            type(error).__name__,
        )
        raise SourceIngestionError("The PDF could not be read.") from None
    if not pages:
        raise SourceIngestionError("The PDF did not contain extractable text.")
    return pages


def _split_into_chunks(text, max_chunks=MAX_CHUNKS_PER_SOURCE):
    chunks = []
    start = 0
    while start < len(text):
        if len(chunks) >= max_chunks:
            raise SourceIngestionError("The source exceeds the configured chunk limit.")
        end = min(start + CHUNK_CHARACTERS, len(text))
        if end < len(text):
            boundary = text.rfind(" ", start, end)
            if boundary > start:
                end = boundary
        chunk_text = text[start:end].strip()
        if chunk_text:
            chunks.append(chunk_text)
        if end >= len(text):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return chunks


def _source_reference(chunk):
    return {
        key: chunk.get(key)
        for key in (
            "source_id",
            "source_type",
            "source_name",
            "title",
            "url",
            "page",
            "source_date",
            "source_file",
        )
    }


def _source_chunks(source, final_url, pages, body, source_type="official_web", metadata=None):
    metadata = metadata or {}
    chunks = []
    checksum = hashlib.sha256(body).hexdigest()
    for page in pages:
        remaining_chunks = MAX_CHUNKS_PER_SOURCE - len(chunks)
        if remaining_chunks <= 0 and page["text"].strip():
            raise SourceIngestionError("The source exceeds the configured chunk limit.")
        page_chunks = _split_into_chunks(page["text"], remaining_chunks)
        for text in page_chunks:
            chunk_url = final_url or ""
            if source.kind == "pdf" and page["page"] and chunk_url:
                chunk_url = (
                    f"{urllib.parse.urldefrag(final_url).url}#page={page['page']}"
                )
            chunk = {
                "source_id": source.source_id,
                "source_name": metadata.get("source_name", source.title),
                "title": page["title"],
                "url": chunk_url,
                "language": source.language,
                "page": page["page"],
                "checksum": checksum,
                "text": text,
                "source_type": source_type,
            }
            for key in (
                "category",
                "extraction_status",
                "notes",
                "register_source_id",
                "retrieved_on",
                "source_date",
                "source_file",
                "verification_status",
            ):
                if metadata.get(key):
                    chunk[key] = metadata[key]
            chunk["source_refs"] = [_source_reference(chunk)]
            chunks.append(chunk)
    return chunks


def _normalise_document_text(value):
    value = unicodedata.normalize("NFKC", html.unescape(value))
    lines = [" ".join(line.split()) for line in value.splitlines()]
    return "\n".join(line for line in lines if line)


def _document_body(text):
    lines = []
    for line in text.splitlines():
        if re.match(
            r"^\s*(category|subcategory|source(?: url| type)?|extraction type|"
            r"extraction status|verification status|notification date|"
            r"published/listed on source page|retrieved):",
            line,
            flags=re.IGNORECASE,
        ):
            continue
        lines.append(line)
    return "\n".join(lines)


def _header_metadata(text):
    metadata = {}
    for line in text.splitlines()[:30]:
        match = re.match(r"^\s*([A-Za-z][A-Za-z _-]*):\s*(.*?)\s*$", line)
        if not match:
            continue
        key = re.sub(r"[\s-]+", "_", match.group(1).strip().casefold())
        if key in _SOURCE_METADATA_FIELDS and match.group(2):
            metadata[key] = match.group(2).strip()
    return metadata


def _normalise_source_url(url):
    if not isinstance(url, str) or not url.strip():
        return ""
    parsed = urllib.parse.urlsplit(url.strip())
    return urllib.parse.urlunsplit((
        parsed.scheme.casefold(),
        parsed.netloc.casefold(),
        parsed.path,
        parsed.query,
        "",
    )).rstrip("/")


def _read_source_register(root):
    register_path = root / SOURCE_REGISTER_RELATIVE_PATH
    try:
        with register_path.open(encoding="utf-8-sig", newline="") as source_file:
            reader = csv.DictReader(source_file)
            required_fields = {"source_id", "source_title", "source_url"}
            if not reader.fieldnames or not required_fields.issubset(reader.fieldnames):
                raise SourceIngestionError(
                    "The source register must include source_id, source_title, and source_url."
                )
            records = [
                {
                    key.strip(): (value or "").strip()
                    for key, value in row.items()
                    if key
                }
                for row in reader
            ]
    except FileNotFoundError:
        logger.warning("The local knowledge base has no metadata/source_register.csv.")
        return {}, {}, []
    except (OSError, UnicodeError, csv.Error) as error:
        raise SourceIngestionError(
            f"The local source register could not be read ({type(error).__name__})."
        ) from None

    by_url = {}
    by_file = {}
    for record in records:
        key = _normalise_source_url(record.get("source_url", ""))
        if key:
            by_url[key] = record
        file_name = record.get("source_file") or record.get("file_path")
        if file_name:
            by_file[Path(file_name).as_posix().casefold()] = record
    return by_url, by_file, records


def _local_source_id(relative_path):
    path_key = relative_path.replace("\\", "/").casefold()
    return f"local-{hashlib.sha256(path_key.encode('utf-8')).hexdigest()[:16]}"


def _local_source_metadata(
    root,
    path,
    text="",
    register_by_url=None,
    register_by_file=None,
):
    relative_path = path.relative_to(root).as_posix()
    header = _header_metadata(text)
    header_url = header.get("source_url", "")
    registered = (register_by_file or {}).get(relative_path.casefold()) or (
        register_by_url or {}
    ).get(_normalise_source_url(header_url), {})
    first_heading = next(
        (
            line.lstrip("# ").strip()
            for line in text.splitlines()
            if line.lstrip().startswith("#")
        ),
        "",
    )
    title = first_heading or path.stem.replace("_", " ").replace("-", " ").strip()
    source_name = (
        registered.get("source_title")
        or header.get("source")
        or title
    )
    url = registered.get("source_url") or header_url
    if url and not is_approved_url(url.split("#", 1)[0]):
        logger.warning("Skipping unapproved citation URL in %s.", relative_path)
        url = ""
    return {
        "source_id": _local_source_id(relative_path),
        "source_name": source_name,
        "source_date": (
            registered.get("source_date")
            or header.get("notification_date")
            or header.get("published_listed_on_source_page", "")
        ),
        "retrieved_on": registered.get("retrieved_on") or header.get("retrieved", ""),
        "category": registered.get("category") or header.get("category", ""),
        "verification_status": (
            registered.get("verification_status")
            or header.get("verification_status", "")
        ),
        "extraction_status": (
            registered.get("extraction_status")
            or header.get("extraction_status", "")
        ),
        "notes": registered.get("notes", ""),
        "register_source_id": registered.get("source_id", ""),
        "source_file": relative_path,
        "title": title,
        "url": url,
    }


def _csv_pages(path, root, register_by_url):
    relative_path = path.relative_to(root).as_posix()
    try:
        with path.open(encoding="utf-8-sig", newline="") as source_file:
            reader = csv.DictReader(source_file)
            if not reader.fieldnames:
                raise SourceIngestionError("The CSV source has no header row.")
            rows = list(reader)
    except (OSError, UnicodeError, csv.Error) as error:
        raise SourceIngestionError(
            f"The CSV source could not be read ({type(error).__name__})."
        ) from None
    if not rows:
        raise SourceIngestionError("The CSV source contains no data rows.")

    pages = []
    source_metadata = []
    for index, row in enumerate(rows, start=1):
        values = {
            key.strip(): (value or "").strip()
            for key, value in row.items()
            if key
        }
        source_url = values.get("source_url") or values.get("url", "")
        registered = (register_by_url or {}).get(_normalise_source_url(source_url), {})
        title = (
            values.get("source_title")
            or values.get("title")
            or registered.get("source_title")
            or f"{path.stem.replace('_', ' ').title()} row {index}"
        )
        text = "\n".join(
            f"{key.replace('_', ' ').title()}: {value}"
            for key, value in values.items()
            if value
        )
        if not text:
            continue
        if source_url and not is_approved_url(source_url.split("#", 1)[0]):
            logger.warning("Skipping unapproved citation URL in %s row %s.", relative_path, index)
            source_url = ""
        metadata = {
            "source_id": values.get("source_id") or _local_source_id(f"{relative_path}:{index}"),
            "source_name": title,
            "source_date": values.get("source_date", ""),
            "retrieved_on": values.get("retrieved_on", ""),
            "category": values.get("category", ""),
            "verification_status": values.get("verification_status", ""),
            "extraction_status": values.get("extraction_status", ""),
            "notes": values.get("notes", ""),
            "register_source_id": values.get("source_id", ""),
            "source_file": relative_path,
            "title": title,
            "url": source_url,
            "row": index,
        }
        pages.append({"title": title, "text": text, "page": None})
        source_metadata.append(metadata)
    return pages, source_metadata


def _content_fingerprint(text):
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if (
            not stripped
            or stripped.startswith("#")
            or stripped.casefold().startswith("note:")
            or re.match(r"^(category|subcategory|source(?: url| type)?|"
                        r"extraction type|extraction status|verification status|"
                        r"source date|retrieved|notification date|published/listed on source page):",
                        stripped,
                        flags=re.IGNORECASE)
            or ("following" in stripped.casefold() and "|" not in stripped)
            or re.fullmatch(r"[|\-:\s]+", stripped)
        ):
            continue
        normalized_line = stripped.replace("|", " ")
        normalized_line = re.sub(r"^\s*(?:\d+[.)]|[-*])\s*", "", normalized_line)
        tokens = re.findall(r"[\w]+", normalized_line.casefold())
        if tokens and set(tokens).issubset({"officer", "position", "designation"}):
            continue
        if tokens:
            lines.append(" ".join(tokens))
    canonical = "\n".join(lines) or _normalise_text(text).casefold()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _deduplicate_chunks(chunks):
    unique_chunks = {}
    for chunk in chunks:
        fingerprint = _content_fingerprint(chunk["text"])
        existing = unique_chunks.get(fingerprint)
        if existing is None:
            unique_chunks[fingerprint] = chunk
            continue
        references = existing.setdefault("source_refs", [_source_reference(existing)])
        seen = {
            (
                item.get("source_id"),
                item.get("source_file"),
                item.get("page"),
                item.get("url"),
            )
            for item in references
        }
        for reference in chunk.get("source_refs", [_source_reference(chunk)]):
            key = (
                reference.get("source_id"),
                reference.get("source_file"),
                reference.get("page"),
                reference.get("url"),
            )
            if key not in seen:
                references.append(reference)
                seen.add(key)
    return list(unique_chunks.values())


def _local_source_records(root, register_by_url, register_by_file, register_rows):
    records = []
    failures = []
    chunks = []
    if not root.is_dir():
        raise SourceIngestionError(
            f"The local knowledge base directory does not exist: {root}"
        )

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.casefold() not in {".pdf", ".txt", ".csv"}:
            continue
        try:
            relative_path = path.relative_to(root).as_posix()
            try:
                path.resolve().relative_to(root.resolve())
            except ValueError:
                failures.append((relative_path, "Source file must remain inside the knowledge base."))
                continue
            if path.is_symlink():
                failures.append((relative_path, "Source file must remain inside the knowledge base."))
                continue
            if path.stat().st_size > MAX_SOURCE_BYTES:
                raise SourceIngestionError("The local source exceeds the configured size limit.")

            if path.suffix.casefold() == ".csv":
                if path.relative_to(root) == SOURCE_REGISTER_RELATIVE_PATH:
                    rows = register_rows
                    if not rows:
                        raise SourceIngestionError("The source register has no readable rows.")
                    metadata_rows = []
                    pages = []
                    for index, row in enumerate(rows, start=1):
                        source_url = row.get("source_url", "")
                        if source_url and not is_approved_url(source_url.split("#", 1)[0]):
                            logger.warning(
                                "Skipping unapproved source-register URL for row %s.", index
                            )
                            source_url = ""
                        title = row.get("source_title") or f"Source register row {index}"
                        text = "\n".join(
                            f"{key.replace('_', ' ').title()}: {value}"
                            for key, value in row.items()
                            if value
                        )
                        if not text:
                            continue
                        pages.append({"title": title, "text": text, "page": None})
                        metadata_rows.append({
                            "source_id": row.get("source_id") or _local_source_id(
                                f"{relative_path}:{index}"
                            ),
                            "source_name": title,
                            "source_date": row.get("source_date", ""),
                            "retrieved_on": row.get("retrieved_on", ""),
                            "category": row.get("category", ""),
                            "verification_status": row.get("verification_status", ""),
                            "extraction_status": row.get("extraction_status", ""),
                            "notes": row.get("notes", ""),
                            "register_source_id": row.get("source_id", ""),
                            "source_file": relative_path,
                            "title": title,
                            "url": source_url,
                        })
                else:
                    pages, metadata_rows = _csv_pages(path, root, register_by_url)

                for page, metadata in zip(pages, metadata_rows):
                    source = GovernmentSource(
                        metadata["source_id"],
                        metadata["source_name"],
                        metadata["url"],
                        "csv",
                        "en",
                        required=False,
                    )
                    source_chunks = _source_chunks(
                        source,
                        metadata["url"],
                        [page],
                        json.dumps(page, ensure_ascii=False).encode("utf-8"),
                        source_type="local",
                        metadata=metadata,
                    )
                    chunks.extend(source_chunks)
                    records.append({
                        key: value
                        for key, value in metadata.items()
                        if key in {
                            "source_id", "source_name", "title", "url", "source_date",
                            "retrieved_on", "category", "verification_status",
                            "extraction_status", "source_file",
                        }
                    })
                continue

            body = path.read_bytes()
            if len(body) > MAX_SOURCE_BYTES:
                raise SourceIngestionError("The local source exceeds the configured size limit.")
            if path.suffix.casefold() == ".pdf":
                title = path.stem.replace("_", " ").replace("-", " ").strip()
                source = GovernmentSource(
                    _local_source_id(relative_path),
                    title,
                    "",
                    "pdf",
                    "en",
                    required=False,
                )
                pages = _extract_pdf(source, body)
                metadata = _local_source_metadata(
                    root,
                    path,
                    register_by_url=register_by_url,
                    register_by_file=register_by_file,
                )
            else:
                try:
                    text = _normalise_document_text(body.decode("utf-8-sig"))
                except UnicodeError:
                    raise SourceIngestionError("The TXT source is not valid UTF-8.") from None
                if not text:
                    raise SourceIngestionError("The TXT source is empty.")
                metadata = _local_source_metadata(
                    root,
                    path,
                    text,
                    register_by_url,
                    register_by_file,
                )
                pages = [{
                    "title": metadata["title"],
                    "text": _document_body(text),
                    "page": None,
                }]
                title = metadata["source_name"]
                source = GovernmentSource(
                    metadata["source_id"],
                    title,
                    metadata["url"],
                    "txt",
                    "en",
                    required=False,
                )

            source_chunks = _source_chunks(
                source,
                metadata["url"],
                pages,
                body,
                source_type="local",
                metadata=metadata,
            )
            chunks.extend(source_chunks)
            records.append({
                key: value
                for key, value in metadata.items()
                if key in {
                    "source_id", "source_name", "title", "url", "source_date",
                    "retrieved_on", "category", "verification_status",
                    "extraction_status", "source_file",
                }
            })
        except (SourceIngestionError, OSError, csv.Error, UnicodeError) as error:
            failures.append((path.relative_to(root).as_posix(), str(error)))
            logger.warning("Skipped local knowledge source %s: %s", path.name, error)

    return records, chunks, failures


def _atomic_write_index(index, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix="knowledge-index-",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(index, temp_file, ensure_ascii=False, separators=(",", ":"))
        temp_path.replace(path)
    except OSError:
        if temp_path and temp_path.exists():
            temp_path.unlink()
        raise


def rebuild_knowledge_index(fetch_official_sources=True):
    """Build the v2 index from local files, optionally adding live official sources.

    Local-only builds are useful for development or offline deployments: the
    approved source register still controls which citations can be shown, and
    the index clearly records the provenance of each local passage.
    """
    all_chunks = []
    indexed_sources = []
    failed_optional_sources = []
    previous_index = {}
    try:
        with settings.PUBLIC_ASSISTANT_INDEX_PATH.open(encoding="utf-8") as index_file:
            previous_index = json.load(index_file)
        if not isinstance(previous_index, dict) or previous_index.get("version") != 2:
            previous_index = {}
    except (OSError, json.JSONDecodeError):
        # A missing index is normal on the first run. Local approved documents
        # below can still produce the first usable index without network access.
        previous_index = {}

    root = Path(settings.PUBLIC_ASSISTANT_KNOWLEDGE_BASE_PATH)
    try:
        register_by_url, register_by_file, register_rows = _read_source_register(root)
        local_sources, local_chunks, failed_local_sources = _local_source_records(
            root,
            register_by_url,
            register_by_file,
            register_rows,
        )
    except SourceIngestionError:
        raise
    if not local_chunks:
        raise SourceIngestionError(
            "No local knowledge-base content could be indexed; the saved index was not replaced."
        )
    all_chunks.extend(local_chunks)
    indexed_sources.extend(local_sources)

    # Keep the offline path explicit: it still uses the approved local source
    # register above, while avoiding a network call to every configured site.
    sources_to_fetch = SOURCES if fetch_official_sources else ()
    for source in sources_to_fetch:
        try:
            final_url, content_type, body = _download_source(source)
            if source.kind == "pdf":
                if content_type not in {"application/pdf", "application/octet-stream"}:
                    raise SourceIngestionError("The configured PDF source returned a non-PDF response.")
                pages = _extract_pdf(source, body)
            else:
                if content_type not in {"text/html", "application/xhtml+xml"}:
                    raise SourceIngestionError("The configured HTML source returned a non-HTML response.")
                pages = _extract_html(source, body)
            source_chunks = _source_chunks(source, final_url, pages, body)
            if not source_chunks:
                raise SourceIngestionError("The official source did not produce searchable chunks.")
        except SourceIngestionError as error:
            if source.required:
                # Keep this source's last successful passages when a refresh
                # cannot reach it. On the first build, the approved local
                # knowledge base remains a useful, traceable starting index.
                previous_chunks = previous_index.get("chunks", [])
                if isinstance(previous_chunks, list):
                    retained_chunks = []
                    for chunk in previous_chunks:
                        if not isinstance(chunk, dict):
                            continue
                        references = chunk.get("source_refs")
                        if not isinstance(references, list):
                            references = [_source_reference(chunk)]
                        if any(
                            isinstance(reference, dict)
                            and reference.get("source_id") == source.source_id
                            and reference.get("source_type") == "official_web"
                            for reference in references
                        ):
                            retained_chunks.append(chunk)
                    all_chunks.extend(retained_chunks)

                previous_sources = previous_index.get("sources", [])
                if isinstance(previous_sources, list):
                    indexed_sources.extend(
                        item for item in previous_sources
                        if isinstance(item, dict)
                        and item.get("source_id") == source.source_id
                    )
            failed_optional_sources.append((source, str(error)))
            continue

        all_chunks.extend(source_chunks)
        indexed_sources.append({
            "source_id": source.source_id,
            "source_name": source.title,
            "title": source.title,
            "url": final_url,
            "language": source.language,
            "source_type": "official_web",
            "sha256": hashlib.sha256(body).hexdigest(),
        })

    if not all_chunks:
        raise SourceIngestionError("No approved official source could be indexed.")

    all_chunks = _deduplicate_chunks(all_chunks)
    index = {
        "version": 2,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "sources": indexed_sources,
        "chunks": all_chunks,
    }
    _atomic_write_index(index, settings.PUBLIC_ASSISTANT_INDEX_PATH)
    return {
        "source_count": len(indexed_sources),
        "chunk_count": len(all_chunks),
        "failed_optional_sources": failed_optional_sources,
        "failed_local_sources": failed_local_sources,
    }
