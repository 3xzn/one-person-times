"""Readability-style main-text extraction with a counted fallback."""
from __future__ import annotations

import httpx

from .textutil import clean_text

MIN_CHARS = 200


def extract_main_text(client: httpx.Client, url: str, timeout: float = 20.0) -> tuple[str | None, str]:
    """Return (text, status). status: ok / thin / http_error / parse_error."""
    try:
        r = client.get(url, timeout=timeout)
        if r.status_code != 200:
            return None, "http_error"
        if "html" not in r.headers.get("content-type", ""):
            return None, "parse_error"
        html = r.text
    except httpx.HTTPError:
        return None, "http_error"
    try:
        import trafilatura
        text = trafilatura.extract(
            html,
            url=url,
            include_comments=False,
            include_tables=False,
            favor_precision=True,
            deduplicate=True,
        )
    except Exception:
        return None, "parse_error"
    text = clean_text(text or "")
    if len(text) < MIN_CHARS:
        return None, "thin"
    return text, "ok"
