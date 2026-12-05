"""Relevance scoring and exact-match verification."""

from __future__ import annotations

import math

from .engines import Result
from .textutil import contains_phrase, coverage, tokens

TRUSTED_DOMAINS = {
    "github.com", "gitlab.com", "stackoverflow.com", "wikipedia.org",
    "developer.mozilla.org", "docs.python.org", "python.org", "npmjs.com",
    "pypi.org", "readthedocs.io", "arxiv.org", "nature.com", "acm.org",
    "ieee.org", "nih.gov", "who.int", "openlibrary.org", "archive.org",
}

MODE_KIND_BONUS = {
    "code": {"code": 9, "repo": 9, "qa": 3, "package": 4},
    "qa": {"qa": 9, "discussion": 4},
    "packages": {"package": 9, "repo": 5, "code": 4},
    "books": {"book": 12, "wiki": 2, "web": 1},
    "media": {"video": 9, "book": 9, "wiki": 2},
    "web": {"wiki": 5, "discussion": 4, "video": 2, "book": 2},
    "auto": {"wiki": 4, "discussion": 3, "video": 2, "book": 2},
}


def score_discovery(result: Result, terms: list[str], phrase: str | None, mode: str) -> float:
    """Score a search-engine hit from its title, URL and snippet only."""
    title_l = result.title.lower()
    snippet_l = result.snippet.lower()
    url_l = result.url.lower()
    title_tokens = set(tokens(result.title))
    snippet_tokens = set(tokens(result.snippet))

    if terms:
        title_hits = sum(1 for t in terms if t in title_tokens or t in title_l)
        snippet_hits = sum(1 for t in terms if t in snippet_tokens or t in snippet_l)
        url_hits = sum(1 for t in terms if t in url_l)
        title_ratio = title_hits / len(terms)
        snippet_ratio = snippet_hits / len(terms)
        url_ratio = url_hits / len(terms)
    else:
        title_hits = snippet_hits = 0
        title_ratio = snippet_ratio = url_ratio = 0.0

    score = 6.0 + 32.0 * title_ratio + 15.0 * snippet_ratio + 5.0 * url_ratio

    if terms and title_hits == len(terms):
        score += 12
    elif terms and title_hits >= max(1, len(terms) - 1):
        score += 5

    if terms and snippet_hits == len(terms):
        score += 6

    if phrase:
        if contains_phrase(result.title, phrase):
            score += 14
        if contains_phrase(result.snippet, phrase):
            score += 9
        if contains_phrase(result.url, phrase):
            score += 3

    score += MODE_KIND_BONUS.get(mode, {}).get(result.kind, 0)

    for domain in TRUSTED_DOMAINS:
        if domain in result.url:
            score += 3
            break

    meta = result.meta or {}
    if result.kind == "repo" and meta.get("stars"):
        score += min(4.0, math.log10(max(meta["stars"], 1) + 1) * 1.6)
    if result.kind == "qa" and meta.get("answers"):
        score += min(4.0, math.log10(max(meta["answers"], 1) + 1) * 2.2)
        if meta.get("answered"):
            score += 1.5

    return max(0.0, min(100.0, score))


def apply_verification(
    result: Result,
    terms: list[str],
    phrase: str | None,
    text: str,
    page_title: str = "",
) -> None:
    """Fuse page-level evidence into a result's score.

    The page has to actually contain the words the user asked for, not just rank
    for them. When the user demands an exact phrase, a verbatim hit is what makes
    a result an exact match.
    """
    text = text or ""
    cov = coverage(terms, text)
    phrase_hit = bool(phrase) and contains_phrase(text, phrase)
    title_hit = bool(phrase) and contains_phrase(page_title or result.title, phrase)

    page_score = 38.0 * cov
    if phrase_hit:
        page_score += 24.0
    if title_hit:
        page_score += 6.0
    if terms and cov >= 1.0:
        page_score += 10.0
    if phrase_hit and cov >= 0.6:
        page_score += 6.0
    page_score = min(100.0, page_score)

    final = 0.42 * result.score + 0.58 * page_score

    if phrase_hit and cov >= 0.6:
        final = max(final, 90.0)
    elif phrase_hit:
        final = max(final, 82.0)
    elif terms and cov >= 1.0:
        final = max(final, 80.0)

    result.coverage = cov
    result.exact = bool(phrase_hit and cov >= 0.6)
    result.score = max(0.0, min(100.0, final))


def verify_from_snippet(result: Result, terms: list[str], phrase: str | None) -> None:
    """For structured sources (code, repos, packages) the snippet is the content."""
    text = f"{result.title}\n{result.snippet}\n{result.url}"
    apply_verification(result, terms, phrase, text, page_title=result.title)


def is_strong(result: Result, terms: list[str], phrase: str | None) -> bool:
    if phrase:
        return result.exact
    return bool(terms) and result.coverage >= 1.0 and result.score >= 74.0
