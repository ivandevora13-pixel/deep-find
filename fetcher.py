"""Fetch and extract readable text from candidate pages for verification."""

from __future__ import annotations

import re
from dataclasses import dataclass

import requests
from bs4 import BeautifulSoup

from .engines import SESSION

SKIP_TAGS = [
    "script", "style", "noscript", "nav", "footer", "header", "aside",
    "form", "svg", "iframe", "button", "menu", "dialog",
]

TEXT_CONTENT_TYPES = (
    "text/html", "application/xhtml", "text/plain", "application/xml", "text/xml",
)


@dataclass
class Page:
    url: str = ""
    title: str = ""
    text: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.text) and not self.error


def fetch_page(url: str, timeout: float = 8.0, max_bytes: int = 1_500_000) -> Page:
    if not url.startswith(("http://", "https://")):
        return Page(url=url, error="unsupported URL")

    response = None
    try:
        response = SESSION.get(url, timeout=timeout, stream=True, allow_redirects=True)
        if response.status_code >= 400:
            return Page(url=url, error=f"HTTP {response.status_code}")

        content_type = (response.headers.get("content-type") or "").lower()
        if content_type and not any(t in content_type for t in TEXT_CONTENT_TYPES):
            return Page(url=url, error=f"not text ({content_type.split(';')[0][:40]})")

        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_content(65536):
            if not chunk:
                continue
            chunks.append(chunk)
            total += len(chunk)
            if total >= max_bytes:
                break
        raw = b"".join(chunks)
    except requests.RequestException as exc:
        return Page(url=url, error=f"{type(exc).__name__}")
    except Exception as exc:  # defensive: a bad page must not kill a search
        return Page(url=url, error=type(exc).__name__)
    finally:
        if response is not None:
            response.close()

    if not raw:
        return Page(url=url, error="empty body")

    encoding = response.encoding if response is not None and response.encoding else "utf-8"
    try:
        markup = raw.decode(encoding, "replace")
    except LookupError:
        markup = raw.decode("utf-8", "replace")

    try:
        soup = BeautifulSoup(markup, "lxml")
    except Exception:
        soup = BeautifulSoup(markup, "html.parser")

    for tag in soup(SKIP_TAGS):
        tag.decompose()

    page_title = ""
    if soup.title:
        page_title = re.sub(r"\s+", " ", soup.title.get_text(" ", strip=True)).strip()[:300]

    container = soup.find("article") or soup.find("main") or soup.body or soup
    text = container.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text)
    return Page(url=str(response.url), title=page_title, text=text[:150_000])
