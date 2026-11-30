"""Local keyword retrieval over the approved government-source index."""

from collections import Counter
import json
import logging
import math
from pathlib import PurePosixPath
import re

from django.conf import settings

from .sources import is_approved_url

logger = logging.getLogger(__name__)

MAX_CONTEXT_CHUNKS = 4
MIN_QUERY_TERM_COVERAGE = 0.25
STOP_WORDS = {
    "a", "about", "an", "and", "are", "can", "do", "for", "how", "i", "in",
    "is", "it", "me", "of", "on", "or", "the", "to", "what", "when", "where",
    "which", "who", "why", "with", "you",
    "क्या", "कैसे", "क्यों", "कौन", "है", "हैं", "का", "की", "के", "को",
    "में", "से", "और", "लिए", "बताएं",
    "ਕੀ", "ਕਿਵੇਂ", "ਕਿਉਂ", "ਕੌਣ", "ਹੈ", "ਹਨ", "ਦਾ", "ਦੀ", "ਦੇ", "ਨੂੰ",
    "ਵਿੱਚ", "ਤੋਂ", "ਅਤੇ", "ਜਾਂ",
}


class PublicKnowledgeError(Exception):
    """Base error for a missing or unusable public knowledge index."""


class KnowledgeIndexUnavailable(PublicKnowledgeError):
    """The generated knowledge index is missing or invalid."""


def load_knowledge_index():
    """Read and validate the generated index before using it for a public answer."""
    path = settings.PUBLIC_ASSISTANT_INDEX_PATH
    try:
        with path.open(encoding="utf-8") as index_file:
            index = json.load(index_file)
    except FileNotFoundError:
        raise KnowledgeIndexUnavailable(
            "The public knowledge index has not been built. Run rebuild_public_knowledge."
        ) from None
    except (OSError, json.JSONDecodeError):
        logger.exception("Could not read the public assistant knowledge index.")
        raise KnowledgeIndexUnavailable("The public knowledge index could not be read.") from None

    if (
        not isinstance(index, dict)
        or index.get("version") != 2
        or not isinstance(index.get("chunks"), list)
    ):
        raise KnowledgeIndexUnavailable("The public knowledge index has an unsupported format.")
    return index


def _terms(text):
    return {
        term
        for term in re.findall(r"[^\W_]+", text.casefold())
        if len(term) > 1 and term not in STOP_WORDS
    }


def _is_retrievable_chunk(chunk):
    url = chunk.get("url")
    if isinstance(url, str) and is_approved_url(url.split("#", 1)[0]):
        return True
    source_file = chunk.get("source_file")
    if chunk.get("source_type") != "local" or not isinstance(source_file, str):
        return False
    normalized_path = source_file.replace("\\", "/")
    relative_path = PurePosixPath(normalized_path)
    return (
        bool(normalized_path)
        and not relative_path.is_absolute()
        and not re.match(r"^[A-Za-z]:", normalized_path)
        and ".." not in relative_path.parts
    )


def retrieve_relevant_chunks(question):
    """Rank approved source passages by informative query-term overlap."""
    index = load_knowledge_index()
    query_terms = _terms(question)
    if not query_terms:
        return []

    candidates = []
    document_frequency = Counter()
    for chunk in index["chunks"]:
        if (
            not isinstance(chunk, dict)
            or not isinstance(chunk.get("title"), str)
            or not isinstance(chunk.get("text"), str)
            or not _is_retrievable_chunk(chunk)
        ):
            continue
        terms = _terms(f"{chunk['title']} {chunk['text']}")
        if terms:
            candidates.append((chunk, terms))
            document_frequency.update(terms)

    matches = []
    document_count = len(candidates)
    for chunk, terms in candidates:
        matched_terms = query_terms & terms
        coverage = len(matched_terms) / len(query_terms)
        if coverage < MIN_QUERY_TERM_COVERAGE:
            continue

        score = sum(
            math.log1p(document_count / document_frequency[term])
            for term in matched_terms
        )
        matches.append((score, chunk))

    matches.sort(key=lambda item: item[0], reverse=True)
    return [chunk for _, chunk in matches[:MAX_CONTEXT_CHUNKS]]
