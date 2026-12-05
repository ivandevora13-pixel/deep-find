"""Small text helpers shared by search and scoring."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlparse

TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+.#\-]*")

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "could",
    "do", "does", "for", "from", "get", "had", "has", "have", "how", "i",
    "if", "in", "into", "is", "it", "its", "just", "like", "me", "my",
    "of", "on", "or", "our", "out", "please", "should", "so", "some",
    "that", "the", "their", "them", "then", "there", "these", "they",
    "this", "to", "up", "us", "was", "we", "were", "what", "when", "where",
    "which", "who", "why", "will", "with", "would", "you", "your",
}

TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "fbclid", "ref", "ref_src", "source", "spm", "mc_cid", "mc_eid",
}


def tokens(text: str) -> list[str]:
    return [match.group(0).lower() for match in TOKEN_RE.finditer(text or "")]


def key_terms(query: str) -> list[str]:
    """Meaningful, de-duplicated search terms in original order."""
    seen: set[str] = set()
    terms: list[str] = []
    for token in tokens(query):
        if token in STOPWORDS or len(token) == 1 and token not in {"c", "r"}:
            continue
        if token in seen:
            continue
        seen.add(token)
        terms.append(token)
    if not terms:
        terms = [t for t in tokens(query) if t]
    return terms[:10]


def extract_phrases(query: str) -> list[str]:
    phrases = re.findall(r'"([^"]{2,120})"|\'([^\']{2,120})\'', query)
    return [a or b for a, b in phrases if (a or b).strip()]


def strip_quotes(query: str) -> str:
    return re.sub(r'["\']', " ", query)


def norm_space(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def contains_phrase(text: str, phrase: str) -> bool:
    haystack = norm_space(text).lower()
    needle = norm_space(phrase).lower()
    return bool(needle) and needle in haystack


def coverage(terms: list[str], text: str) -> float:
    if not terms:
        return 0.0
    haystack = (text or "").lower()
    hits = sum(1 for term in terms if term in haystack)
    return hits / len(terms)


def normalize_url(url: str) -> str:
    try:
        parsed = urlparse(url)
    except ValueError:
        return url
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/") or "/"
    query = urlencode(
        [(k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in TRACKING_PARAMS]
    )
    return f"{host}{path}" + (f"?{query}" if query else "")


def domain_of(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def human_domain(url: str) -> str:
    return domain_of(url).replace("www.", "")


def path_of(url: str) -> str:
    try:
        return urlparse(url).path
    except ValueError:
        return ""
