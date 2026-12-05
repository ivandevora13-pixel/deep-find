"""Keyless search backends.

Every source here works without an API key. Web-scale engines are scraped from
their public HTML endpoints, while code, Q&A, package and media sources use
their public JSON APIs. Sources fail independently: a blocked engine returns an
empty list and the search keeps going.
"""

from __future__ import annotations

import base64
import html
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, quote, quote_plus, urlparse

import requests
from bs4 import BeautifulSoup

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
        "Accept-Language": "en-US,en;q=0.9",
        "DNT": "1",
    }
)


class EngineError(RuntimeError):
    pass


@dataclass
class Result:
    title: str
    url: str
    snippet: str = ""
    engine: str = "web"
    kind: str = "web"
    meta: dict[str, Any] = field(default_factory=dict)
    score: float = 0.0
    exact: bool = False
    verified: bool = False
    coverage: float = 0.0
    page_title: str = ""
    final_url: str = ""
    fetch_error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "engine": self.engine,
            "kind": self.kind,
            "meta": self.meta,
            "score": round(self.score, 1),
            "exact": self.exact,
            "verified": self.verified,
            "coverage": round(self.coverage, 3),
        }


def _get(url: str, *, params: dict | None = None, timeout: float = 12, **kwargs) -> requests.Response:
    try:
        response = SESSION.get(url, params=params, timeout=timeout, **kwargs)
    except requests.RequestException as exc:
        raise EngineError(f"{type(exc).__name__}: {str(exc)[:120]}") from exc
    if response.status_code == 429:
        raise EngineError("rate limited (429)")
    if response.status_code >= 400:
        raise EngineError(f"HTTP {response.status_code}")
    return response


def _clean(text: str | None, limit: int = 500) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _soup(markup: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(markup, "lxml")
    except Exception:
        return BeautifulSoup(markup, "html.parser")


def _decode_bing_url(url: str) -> str:
    """Bing wraps outbound links in /ck/a?...&u=a1<base64url>."""
    if "bing.com/ck/a" not in url:
        return url
    try:
        query = parse_qs(urlparse(url).query)
        raw = (query.get("u") or [""])[0]
        if raw.startswith("a1"):
            raw = raw[2:]
            raw += "=" * (-len(raw) % 4)
            decoded = base64.urlsafe_b64decode(raw).decode("utf-8", "ignore")
            if decoded.startswith(("http://", "https://")):
                return decoded
    except Exception:
        pass
    return url


# --------------------------------------------------------------------------- #
# Web search
# --------------------------------------------------------------------------- #


def bing(query: str, page: int = 1) -> list[Result]:
    """Bing organic results. Locale parameters matter: without them Bing
    serves a degraded, sometimes irrelevant result set to non-browser clients."""
    first = 1 + (max(page, 1) - 1) * 10
    response = _get(
        "https://www.bing.com/search",
        params={
            "q": query,
            "setlang": "en-us",
            "cc": "US",
            "count": 20,
            "first": first,
            "form": "QBLH",
        },
        timeout=12,
    )
    soup = _soup(response.text)
    items = soup.select("li.b_algo")
    if not items:
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        if "captcha" in title.lower() or "challenge" in title.lower():
            raise EngineError("captcha / block page")
        raise EngineError("no results parsed")

    results: list[Result] = []
    for li in items:
        anchor = li.select_one("h2 a")
        if not anchor:
            continue
        url = _decode_bing_url(anchor.get("href", ""))
        if not url.startswith(("http://", "https://")):
            continue
        title = _clean(anchor.get_text(" ", strip=True), 240)
        if not title:
            continue
        snippet_el = li.select_one(".b_caption p") or li.select_one("p")
        snippet = _clean(snippet_el.get_text(" ", strip=True) if snippet_el else "", 420)
        results.append(Result(title=title, url=url, snippet=snippet, engine="bing", kind="web"))
    return results


def wikipedia(query: str, page: int = 1) -> list[Result]:
    response = _get(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "format": "json",
            "srlimit": 6,
            "srprop": "snippet",
            "utf8": 1,
        },
        headers={
            "User-Agent": "DeepFind/1.0 (local research tool; runs on user's machine)",
            "Accept": "application/json",
        },
        timeout=10,
    )
    data = response.json()
    results: list[Result] = []
    for item in (data.get("query") or {}).get("search") or []:
        title = _clean(item.get("title"), 240)
        if not title:
            continue
        snippet = _clean(_soup(item.get("snippet") or "").get_text(" ", strip=True), 400)
        url = "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"), safe="()_,-'")
        results.append(
            Result(title=title, url=url, snippet=snippet, engine="wikipedia", kind="wiki")
        )
    return results


def hackernews(query: str, page: int = 1) -> list[Result]:
    response = _get(
        "https://hn.algolia.com/api/v1/search",
        params={
            "query": query,
            "tags": "story",
            "hitsPerPage": 8,
            "page": max(page, 1) - 1,
        },
        timeout=10,
    )
    data = response.json()
    results: list[Result] = []
    for hit in data.get("hits") or []:
        title = _clean(hit.get("title") or hit.get("story_title"), 240)
        url = hit.get("url") or hit.get("story_url") or ""
        if not title or not url:
            continue
        snippet = _clean(hit.get("story_text") or hit.get("comment_text") or "", 360)
        results.append(
            Result(
                title=title,
                url=url,
                snippet=snippet,
                engine="hackernews",
                kind="discussion",
                meta={
                    "points": hit.get("points"),
                    "comments": hit.get("num_comments"),
                    "author": hit.get("author"),
                    "created": (hit.get("created_at") or "")[:10],
                    "hn_url": f"https://news.ycombinator.com/item?id={hit.get('objectID')}",
                },
            )
        )
    return results


# --------------------------------------------------------------------------- #
# Code search
# --------------------------------------------------------------------------- #


def grep_app(query: str, page: int = 1) -> list[Result]:
    response = _get(
        "https://grep.app/api/search",
        params={"q": query, "page": max(page, 1)},
        timeout=12,
    )
    data = response.json()
    results: list[Result] = []
    for hit in (data.get("hits") or {}).get("hits") or []:
        repo = hit.get("repo") or ""
        path = hit.get("path") or ""
        branch = hit.get("branch") or "main"
        if not repo or not path:
            continue
        snippet_soup = _soup((hit.get("content") or {}).get("snippet") or "")
        parts = []
        for row in snippet_soup.select("tr"):
            code_el = row.select_one("pre")
            if code_el:
                line = _clean(code_el.get_text(" ", strip=True), 220)
                if line:
                    parts.append(line)
        code = " · ".join(parts[:8])[:420]
        url = f"https://github.com/{repo}/blob/{branch}/{quote(path, safe='/')}"
        results.append(
            Result(
                title=f"{repo} — {path}",
                url=url,
                snippet=code,
                engine="grep.app",
                kind="code",
                meta={"repo": repo, "path": path, "matches": hit.get("total_matches")},
            )
        )
    return results


def github_repos(query: str, page: int = 1) -> list[Result]:
    response = _get(
        "https://api.github.com/search/repositories",
        params={
            "q": query,
            "sort": "stars",
            "order": "desc",
            "per_page": 8,
            "page": max(page, 1),
        },
        headers={"Accept": "application/vnd.github+json"},
        timeout=12,
    )
    data = response.json()
    results: list[Result] = []
    for item in data.get("items") or []:
        name = item.get("full_name") or item.get("name")
        if not name:
            continue
        results.append(
            Result(
                title=name,
                url=item.get("html_url") or "",
                snippet=_clean(item.get("description") or "", 360),
                engine="github",
                kind="repo",
                meta={
                    "stars": item.get("stargazers_count"),
                    "language": item.get("language"),
                    "updated": (item.get("updated_at") or "")[:10],
                },
            )
        )
    return results


def stackexchange(query: str, page: int = 1) -> list[Result]:
    response = _get(
        "https://api.stackexchange.com/2.3/search/advanced",
        params={
            "order": "desc",
            "sort": "relevance",
            "q": query,
            "site": "stackoverflow",
            "pagesize": 8,
            "page": max(page, 1),
            "filter": "withbody" if page == 1 else "default",
        },
        timeout=12,
    )
    data = response.json()
    results: list[Result] = []
    for item in data.get("items") or []:
        title = _clean(_soup(item.get("title") or "").get_text(" ", strip=True), 240)
        if not title:
            continue
        body = _clean(_soup(item.get("body") or "").get_text(" ", strip=True), 380)
        results.append(
            Result(
                title=title,
                url=item.get("link") or "",
                snippet=body,
                engine="stackoverflow",
                kind="qa",
                meta={
                    "score": item.get("score"),
                    "answers": item.get("answer_count"),
                    "answered": item.get("is_answered"),
                    "tags": item.get("tags") or [],
                },
            )
        )
    return results


# --------------------------------------------------------------------------- #
# Packages, media, books
# --------------------------------------------------------------------------- #


def npm(query: str, page: int = 1) -> list[Result]:
    response = _get(
        "https://registry.npmjs.org/-/v1/search",
        params={"text": query, "size": 6},
        timeout=10,
    )
    data = response.json()
    results: list[Result] = []
    for obj in data.get("objects") or []:
        package = obj.get("package") or {}
        name = package.get("name")
        if not name:
            continue
        results.append(
            Result(
                title=name,
                url=package.get("links", {}).get("npm")
                or f"https://www.npmjs.com/package/{quote(name)}",
                snippet=_clean(package.get("description") or "", 340),
                engine="npm",
                kind="package",
                meta={"version": package.get("version"), "author": package.get("author", {}).get("name") if isinstance(package.get("author"), dict) else package.get("author")},
            )
        )
    return results


def openlibrary(query: str, page: int = 1) -> list[Result]:
    response = _get(
        "https://openlibrary.org/search.json",
        params={
            "q": query,
            "limit": 6,
            "fields": "title,author_name,first_publish_year,key,edition_count,cover_i",
        },
        timeout=12,
    )
    data = response.json()
    results: list[Result] = []
    for doc in data.get("docs") or []:
        title = _clean(doc.get("title"), 240)
        key = doc.get("key")
        if not title or not key:
            continue
        results.append(
            Result(
                title=title,
                url=f"https://openlibrary.org{key}",
                snippet="Book" + (f" by {', '.join(doc.get('author_name') or [])}" if doc.get("author_name") else ""),
                engine="openlibrary",
                kind="book",
                meta={
                    "authors": doc.get("author_name") or [],
                    "year": doc.get("first_publish_year"),
                    "editions": doc.get("edition_count"),
                },
            )
        )
    return results


def youtube(query: str, page: int = 1) -> list[Result]:
    response = _get(
        "https://www.youtube.com/results",
        params={"search_query": query, "hl": "en", "gl": "US"},
        timeout=14,
    )
    match = re.search(
        r"ytInitialData\s*=\s*(\{.*?\});\s*</script>", response.text, re.DOTALL
    )
    if not match:
        raise EngineError("could not read YouTube data")
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise EngineError("bad YouTube JSON") from exc

    videos: list[dict] = []

    def walk(node: Any) -> None:
        if len(videos) >= 12:
            return
        if isinstance(node, dict):
            if "videoRenderer" in node:
                videos.append(node["videoRenderer"])
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)

    results: list[Result] = []
    for video in videos:
        vid = video.get("videoId")
        title = _clean(
            "".join(run.get("text", "") for run in (video.get("title") or {}).get("runs", [])),
            240,
        )
        if not vid or not title:
            continue
        channel = _clean(
            "".join(
                run.get("text", "")
                for run in (video.get("ownerText") or {}).get("runs", [])
            ),
            80,
        )
        desc = ""
        snippets = video.get("detailedMetadataSnippets") or []
        if snippets:
            desc = _clean(
                "".join(
                    run.get("text", "")
                    for run in ((snippets[0].get("snippetText") or {}).get("runs") or [])
                ),
                300,
            )
        results.append(
            Result(
                title=title,
                url=f"https://www.youtube.com/watch?v={vid}",
                snippet=desc,
                engine="youtube",
                kind="video",
                meta={
                    "channel": channel,
                    "duration": (video.get("lengthText") or {}).get("simpleText"),
                    "views": (video.get("viewCountText") or {}).get("simpleText"),
                    "published": (video.get("publishedTimeText") or {}).get("simpleText"),
                },
            )
        )
    return results


# --------------------------------------------------------------------------- #
# Registry + runner
# --------------------------------------------------------------------------- #

ENGINES = {
    "bing": bing,
    "wikipedia": wikipedia,
    "hackernews": hackernews,
    "grepapp": grep_app,
    "github": github_repos,
    "stackexchange": stackexchange,
    "npm": npm,
    "openlibrary": openlibrary,
    "youtube": youtube,
}

KIND_LABELS = {
    "web": "Web",
    "wiki": "Reference",
    "discussion": "Discussion",
    "code": "Source code",
    "repo": "Repository",
    "qa": "Q&A",
    "package": "Package",
    "book": "Book",
    "video": "Video",
}
