"""The search loop: fan out, score, verify pages, and keep going until an
exact match shows up or the round/time budget runs out."""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, Callable

from .engines import ENGINES, KIND_LABELS, EngineError, Result
from .fetcher import fetch_page
from .scoring import (
    apply_verification,
    is_strong,
    score_discovery,
    verify_from_snippet,
)
from .textutil import (
    domain_of,
    extract_phrases,
    key_terms,
    normalize_url,
    strip_quotes,
)

Emit = Callable[[str, dict[str, Any]], None]

MODE_ENGINES: dict[str, list[str]] = {
    "web": ["bing", "wikipedia", "hackernews", "youtube"],
    "code": ["bing", "grepapp", "github", "stackexchange", "hackernews"],
    "qa": ["bing", "stackexchange", "hackernews", "wikipedia"],
    "packages": ["bing", "npm", "github"],
    "media": ["bing", "youtube", "openlibrary"],
    "books": ["bing", "openlibrary", "wikipedia"],
}

FORMAT_SPECS = re.compile(
    r"\b(hardcover|paperback|audiobook|ebook|kindle|isbn|edition|used|buy|price|"
    r"cheap|deal|discount|reviews?|dvd|blu-?ray|vinyl|steelbook)\b",
    re.IGNORECASE,
)
EDITION_SPECS = re.compile(
    r"\b(first|1st|limited|special|collector'?s?|anniversary)\s+edition\b", re.IGNORECASE
)


def core_terms(query: str) -> list[str]:
    """Drop buying/format qualifiers so matching is about the actual subject."""
    cleaned = EDITION_SPECS.sub(" ", strip_quotes(query))
    cleaned = FORMAT_SPECS.sub(" ", cleaned)
    terms = key_terms(cleaned)
    return terms or key_terms(query)

FETCHABLE_KINDS = {"web", "wiki", "qa", "discussion"}

CODE_CUES = re.compile(
    r"(source code|\bgithub\b|\bfunction\b|\bclass\b|\bregex\b|\bapi\b|"
    r"\btraceback\b|\bexception\b|\bcompile\b|\bdebug\b|\bsnippet\b|"
    r"\bpython\b|\bjavascript\b|\btypescript\b|\brust\b|\bgolang\b|\bjava\b|"
    r"\bc\+\+\b|\bc#\b|\bflask\b|\bdjango\b|\bfastapi\b|\breact\b|\bvue\b|"
    r"\bsvelte\b|\bnode(?:js)?\b|\bexpress\b|\brails\b|\blaravel\b|\bspring\b|"
    r"\bsse\b|\bwebsocket\b|\bhttp\b|\bjson\b|\byaml\b|\bdocker\b|"
    r"\bkubernetes\b|\bgit\b|\blinux\b|\bbash\b|\bsql\b|\bdatabase\b|"
    r"\bendpoint\b|\bserver\b|\bfrontend\b|\bbackend\b|\bcompiler\b|"
    r"\.(py|js|ts|tsx|jsx|java|cpp|cs|go|rs|rb|php|html|css|sql|sh|json|yml|yaml)\b)",
    re.IGNORECASE,
)
PACKAGE_CUES = re.compile(
    r"(\bnpm\b|\bpip install\b|\bpackage\b|\blibrary\b|\bsdk\b|\bdependency\b|\bmodule for\b|\bcrate\b)",
    re.IGNORECASE,
)
BOOK_STRONG_CUES = re.compile(
    r"(\bpaperback\b|\bhardcover\b|\bisbn\b|\bedition\b|\baudiobook\b|\bebook\b|\bkindle\b)",
    re.IGNORECASE,
)
MEDIA_CUES = re.compile(
    r"(\bvideo\b|\byoutube\b|\bmovie\b|\bfilm\b|\bsong\b|\balbum\b|"
    r"\bdocumentary\b|\btrailer\b|\bepisode\b|\blyrics\b|\bnetflix\b|\bspotify\b)",
    re.IGNORECASE,
)
BOOK_CUES = re.compile(
    r"(\bbook\b|\bnovel\b|\bmemoir\b|\bbiography\b|\btextbook\b)",
    re.IGNORECASE,
)
QA_CUES = re.compile(
    r"^(how|what|why|when|where|who|which|is|are|can|does|do|did|should)\b",
    re.IGNORECASE,
)


def detect_mode(query: str) -> str:
    q = query.strip()
    if BOOK_STRONG_CUES.search(q):
        return "books"
    if MEDIA_CUES.search(q):
        return "media"
    if PACKAGE_CUES.search(q):
        return "packages"
    if CODE_CUES.search(q):
        return "code"
    if BOOK_CUES.search(q):
        return "books"
    if q.endswith("?") or QA_CUES.search(q):
        return "qa"
    return "web"


def _plan_for(query: str, mode: str) -> tuple[str, list[str]]:
    resolved = detect_mode(query) if mode == "auto" else mode
    if mode == "auto":
        names = ["bing", "wikipedia"]
        if resolved == "code":
            names += ["grepapp", "github", "stackexchange"]
        elif resolved == "qa":
            names += ["stackexchange", "hackernews"]
        elif resolved == "packages":
            names += ["npm", "github"]
        elif resolved == "books":
            names += ["openlibrary"]
        elif resolved == "media":
            names += ["youtube", "openlibrary"]
        else:
            names += ["hackernews", "youtube"]
    else:
        names = list(MODE_ENGINES.get(resolved, MODE_ENGINES["web"]))
    # preserve order, drop duplicates
    return resolved, list(dict.fromkeys(names))


def _allowed(url: str, include: list[str], exclude: list[str]) -> bool:
    host = domain_of(url)
    if not host:
        return False
    if any(host == d or host.endswith("." + d) for d in exclude):
        return False
    if include and not any(host == d or host.endswith("." + d) for d in include):
        return False
    return True


def _clean_filter_domains(values: list[str]) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        value = (value or "").strip().lower()
        if not value:
            continue
        value = re.sub(r"^https?://", "", value)
        value = value.split("/")[0].split(":")[0]
        if value.startswith("www."):
            value = value[4:]
        if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", value):
            cleaned.append(value)
    return cleaned


def _query_variants(base: str, terms: list[str], phrase: str | None) -> list[str]:
    variants: list[str] = [base]
    if phrase and phrase.lower() != base.lower():
        variants.append(f'"{phrase}"')
    keywords = " ".join(terms)
    if keywords and keywords.lower() != base.lower():
        variants.append(keywords)
    out: list[str] = []
    seen: set[str] = set()
    for value in variants:
        key = value.lower().strip()
        if key and key not in seen:
            seen.add(key)
            out.append(value)
    return out


def _engine_query(name: str, query: str) -> str:
    """Format words help shopping searches but wreck book/video APIs."""
    if name in {"openlibrary", "youtube"}:
        cleaned = EDITION_SPECS.sub(" ", strip_quotes(query))
        cleaned = FORMAT_SPECS.sub(" ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned or strip_quotes(query).strip()
    return query


def _run_engines(
    names: list[str],
    query: str,
    page: int,
    timeout: float,
    emit: Emit,
    stats: dict[str, Any],
    include: list[str] | None = None,
    exclude: list[str] | None = None,
) -> list[Result]:
    if not names or timeout <= 0:
        return []

    siteless = query
    site_bits = [f"site:{d}" for d in (include or [])[:2]]
    site_bits += [f"-site:{d}" for d in (exclude or [])[:3]]
    if site_bits:
        siteless = f"{query} {' '.join(site_bits)}"

    pool = ThreadPoolExecutor(max_workers=min(8, len(names)))
    futures = {
        pool.submit(
            ENGINES[name],
            _engine_query(name, siteless if name == "bing" else query),
            page,
        ): name
        for name in names
        if name in ENGINES
    }
    started: dict[Any, float] = {future: time.perf_counter() for future in futures}
    done, pending = wait(futures, timeout=max(1.0, timeout))

    collected: list[Result] = []
    for future in done:
        name = futures[future]
        elapsed = time.perf_counter() - started[future]
        try:
            items = future.result()
        except EngineError as exc:
            stats["engine_errors"].append(f"{name}: {exc}")
            emit("log", {"message": f"{name} unavailable ({exc})", "level": "warn"})
            continue
        except Exception as exc:  # noqa: BLE001 - engine isolation
            stats["engine_errors"].append(f"{name}: {type(exc).__name__}")
            emit("log", {"message": f"{name} failed ({type(exc).__name__})", "level": "warn"})
            continue
        stats["queries"] += 1
        stats["sources"][name] = stats["sources"].get(name, 0) + len(items)
        emit(
            "log",
            {
                "message": f"{name} returned {len(items)} result{'s' if len(items) != 1 else ''} in {elapsed:.1f}s",
                "level": "ok" if items else "muted",
            },
        )
        collected.extend(items)

    for future in pending:
        name = futures[future]
        future.cancel()
        stats["engine_errors"].append(f"{name}: timed out")
        emit("log", {"message": f"{name} timed out", "level": "warn"})

    pool.shutdown(wait=False, cancel_futures=True)
    return collected


def _pick_fetch_candidates(results: list[Result], limit: int) -> list[Result]:
    ordered = sorted(results, key=lambda r: r.score, reverse=True)
    picked: list[Result] = []
    per_domain: dict[str, int] = {}
    for result in ordered:
        if result.verified or result.kind not in FETCHABLE_KINDS:
            continue
        if result.score < 12:
            continue
        host = domain_of(result.url)
        if per_domain.get(host, 0) >= 2:
            continue
        per_domain[host] = per_domain.get(host, 0) + 1
        picked.append(result)
        if len(picked) >= limit:
            break
    return picked


def _verify_pages(
    candidates: list[Result],
    terms: list[str],
    phrase: str | None,
    budget: float,
    emit: Emit,
    stats: dict[str, Any],
) -> None:
    if not candidates:
        return
    emit("log", {"message": f"Opening {len(candidates)} candidate page{'s' if len(candidates) != 1 else ''} to verify content", "level": "info"})
    pool = ThreadPoolExecutor(max_workers=min(6, len(candidates)))
    futures = {
        pool.submit(fetch_page, result.url, min(8.0, max(2.0, budget))): result
        for result in candidates
    }
    done, pending = wait(futures, timeout=max(2.0, budget))

    for future in done:
        result = futures[future]
        try:
            page = future.result()
        except Exception as exc:  # noqa: BLE001
            result.fetch_error = type(exc).__name__
            stats["pages_failed"] += 1
            continue
        if not page.ok:
            result.fetch_error = page.error
            stats["pages_failed"] += 1
            continue
        stats["pages_fetched"] += 1
        result.verified = True
        result.final_url = page.url or result.url
        result.page_title = page.title
        apply_verification(result, terms, phrase, page.text, page.title)
        if not result.snippet:
            result.snippet = page.text[:280]
        if result.exact:
            emit("log", {"message": f"Exact phrase verified on {domain_of(result.url)}", "level": "exact"})
        else:
            emit("log", {"message": f"Verified {domain_of(result.url)} ({int(result.coverage * 100)}% of terms present)", "level": "muted"})

    for future in pending:
        result = futures[future]
        future.cancel()
        result.fetch_error = "timeout"
        stats["pages_failed"] += 1

    pool.shutdown(wait=False, cancel_futures=True)


def _rank_key(result: Result) -> tuple[int, float, int]:
    """Exact matches first, then score, then page-verified results."""
    return (1 if result.exact else 0, round(result.score, 2), 1 if result.verified else 0)


def run_search(payload: dict[str, Any], emit: Emit) -> dict[str, Any]:
    started = time.time()
    query = (payload.get("query") or "").strip()
    mode = payload.get("mode") or "auto"
    exact_demand = bool(payload.get("exact"))
    rounds = max(1, min(5, int(payload.get("rounds") or 3)))
    budget = max(15.0, min(120.0, float(payload.get("budget") or 45)))
    include = _clean_filter_domains(payload.get("include") or [])
    exclude = _clean_filter_domains(payload.get("exclude") or [])

    base = re.sub(r"\s+", " ", strip_quotes(query)).strip()
    phrases = extract_phrases(query)
    terms = core_terms(base)

    if exact_demand:
        phrase = phrases[0] if phrases else base
    else:
        phrase = phrases[0] if phrases else None
    if phrase:
        phrase = re.sub(r"\s+", " ", phrase).strip()

    resolved_mode, engines = _plan_for(base, mode)
    variants = _query_variants(base, terms, phrase)

    # Send the user's own phrasing (including quotes) to search engines. If the
    # user demands an exact phrase but typed none, quote the whole query.
    search_query = re.sub(r"\s+", " ", query).strip()
    if exact_demand and not phrases:
        search_query = f'"{base}"'

    stats: dict[str, Any] = {
        "queries": 0,
        "rounds": 0,
        "results_seen": 0,
        "pages_fetched": 0,
        "pages_failed": 0,
        "sources": {},
        "engine_errors": [],
    }

    emit("progress", {"progress": 4, "stage": "Planning the search"})
    emit(
        "log",
        {
            "message": f'Searching {len(engines)} source{"s" if len(engines) != 1 else ""} ({", ".join(engines)}) in {resolved_mode} mode',
            "level": "info",
        },
    )
    if phrase:
        emit("log", {"message": f'Exact phrase target: "{phrase}"', "level": "info"})
    if include:
        emit("log", {"message": f"Restricted to: {', '.join(include)}", "level": "muted"})
    if exclude:
        emit("log", {"message": f"Excluding: {', '.join(exclude)}", "level": "muted"})

    seen_urls: set[str] = set()
    all_results: list[Result] = []
    stopped_reason = "budget"
    round_budget = budget / rounds

    for rnd in range(1, rounds + 1):
        elapsed = time.time() - started
        remaining = budget - elapsed
        if remaining < 6:
            emit("log", {"message": "Time budget nearly exhausted; wrapping up", "level": "warn"})
            stopped_reason = "budget"
            break

        stats["rounds"] = rnd
        progress = 8 + int((rnd - 1) / rounds * 70)
        emit("progress", {"progress": progress, "stage": f"Round {rnd} of {rounds}: searching"})

        round_started = time.time()
        deadline = round_started + max(8.0, min(round_budget, remaining - 2))
        round_queries = [search_query]
        if rnd == 2 and len(variants) > 1:
            round_queries.append(variants[1])
        elif rnd >= 3 and len(variants) > 2:
            round_queries.append(variants[2])

        incoming: list[Result] = []
        for qi, round_query in enumerate(round_queries):
            left = deadline - time.time()
            if left < 3:
                break
            if qi > 0:
                emit("log", {"message": f'Expanding recall with: "{round_query}"', "level": "info"})
                emit("progress", {"progress": progress + 4, "stage": f"Round {rnd}: expanding query"})
            incoming.extend(
                _run_engines(
                    engines,
                    round_query,
                    rnd,
                    min(14.0, left),
                    emit,
                    stats,
                    include=include,
                    exclude=exclude,
                )
            )

        added = 0
        for result in incoming:
            stats["results_seen"] += 1
            if not result.url.startswith(("http://", "https://")):
                continue
            if not _allowed(result.url, include, exclude):
                continue
            key = normalize_url(result.url)
            if key in seen_urls:
                continue
            seen_urls.add(key)
            result.score = score_discovery(result, terms, phrase, resolved_mode)
            if result.kind in {"code", "repo", "package", "book", "video", "qa", "discussion"}:
                verify_from_snippet(result, terms, phrase)
            all_results.append(result)
            added += 1

        emit(
            "log",
            {
                "message": f"Round {rnd}: +{added} new result{'s' if added != 1 else ''} ({len(all_results)} total)",
                "level": "info",
            },
        )
        emit(
            "stats",
            {
                "rounds": rnd,
                "queries": stats["queries"],
                "results_seen": stats["results_seen"],
                "pages_fetched": stats["pages_fetched"],
                "unique": len(all_results),
            },
        )

        # Verify the most promising, not-yet-opened pages.
        remaining = budget - (time.time() - started)
        if remaining > 7:
            emit("progress", {"progress": progress + 12, "stage": f"Round {rnd}: verifying pages"})
            candidates = _pick_fetch_candidates(all_results, limit=5)
            _verify_pages(
                candidates,
                terms,
                phrase,
                min(10.0, remaining - 3),
                emit,
                stats,
            )

        all_results.sort(key=_rank_key, reverse=True)
        exact_hits = [r for r in all_results if r.exact]

        if phrase and exact_hits:
            stopped_reason = "exact"
            emit("log", {"message": f'Exact match found for "{phrase}"', "level": "exact"})
            break
        if not phrase and all_results and is_strong(all_results[0], terms, phrase):
            stopped_reason = "strong"
            emit("log", {"message": "Strong match found; stopping early", "level": "ok"})
            break
        if all_results and all_results[0].score >= 94:
            stopped_reason = "confidence"
            emit("log", {"message": "Very high confidence match; stopping early", "level": "ok"})
            break

    # Final ranking: exact first, then score, then verification.
    all_results.sort(key=_rank_key, reverse=True)
    results = all_results[:30]
    exact_hits = [r for r in all_results if r.exact]

    if phrase and exact_hits:
        verdict = "exact"
        summary = (
            f'Exact match found for "{phrase}". '
            f"{len(exact_hits)} source{'s' if len(exact_hits) != 1 else ''} contain the phrase verbatim."
        )
    elif not phrase and any(is_strong(r, terms, phrase) for r in all_results):
        verdict = "strong"
        summary = (
            "Strong match found: the best result contains every term you asked for."
        )
    elif not phrase and all_results and all_results[0].score >= 78:
        verdict = "strong"
        summary = "Strong match found. Here is the result that best lines up with your request."
    else:
        verdict = "closest"
        if phrase:
            summary = (
                f'No verbatim match for "{phrase}" within the budget. '
                "These are the closest results; try more rounds or fewer exact words."
            )
        else:
            summary = (
                "No single page contained every term. These are the closest matches "
                "after searching and verifying live pages."
            )

    if not all_results:
        summary = (
            "No results came back. The free sources may be rate-limiting this network. "
            "Try a shorter query or wait a moment and search again."
        )

    elapsed = round(time.time() - started, 1)
    emit(
        "log",
        {
            "message": f"Done in {elapsed}s: {len(all_results)} unique results, {stats['pages_fetched']} pages verified",
            "level": "ok",
        },
    )
    emit("progress", {"progress": 100, "stage": "Done"})

    for index, result in enumerate(results, start=1):
        result.meta = dict(result.meta or {})
        result.meta["rank"] = index

    return {
        "query": base,
        "phrase": phrase,
        "mode": resolved_mode,
        "verdict": verdict,
        "summary": summary,
        "stop_reason": stopped_reason,
        "terms": terms,
        "results": [result.as_dict() for result in results],
        "stats": {
            "elapsed": elapsed,
            "rounds": stats["rounds"],
            "queries": stats["queries"],
            "results_seen": stats["results_seen"],
            "pages_fetched": stats["pages_fetched"],
            "pages_failed": stats["pages_failed"],
            "sources": stats["sources"],
            "engine_errors": stats["engine_errors"][:10],
            "unique": len(all_results),
        },
        "kind_labels": KIND_LABELS,
    }
