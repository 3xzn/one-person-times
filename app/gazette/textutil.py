"""Text, URL and time helpers shared by the pipeline."""
from __future__ import annotations

import html
import hashlib
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "spm", "from", "src", "ref", "refer", "fbclid", "gclid", "yclid",
    "share_source", "share_medium", "share_plat", "share_tag", "timestamp",
    "scene", "subscene", "sessionid", "vd_source", "unique_k",
}

_WS = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL = re.compile(r"\n{3,}")
_TAG = re.compile(r"<[^>]+>")


def canonical_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    scheme = (parts.scheme or "https").lower()
    host = (parts.hostname or "").lower()
    if not host:
        return url
    port = parts.port
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() not in TRACKING_PARAMS and not k.lower().startswith("utm_")]
    query.sort()
    return urlunsplit((scheme, netloc, path, urlencode(query), ""))


def item_id(url: str, fallback: str = "") -> str:
    key = canonical_url(url) or fallback
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def strip_html(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<script.*?</script>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = _TAG.sub(" ", text)
    return clean_text(text)


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", html.unescape(text))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _WS.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    return _MULTI_NL.sub("\n\n", text).strip()


def truncate(text: str, limit: int, suffix: str = "…") -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rstrip()
    # Prefer a sentence/clause boundary in the last 40% of the window.
    for sep in ("。", "；", "！", "？", ". ", "; "):
        pos = cut.rfind(sep)
        if pos >= int(limit * 0.6):
            return cut[: pos + len(sep)].rstrip()
    return cut + suffix


def bigrams(text: str) -> set[str]:
    norm = re.sub(r"[\s\W_]+", "", (text or "").lower())
    return {norm[i:i + 2] for i in range(len(norm) - 1)} if len(norm) > 1 else {norm}


def similarity(a: str, b: str) -> float:
    A, B = bigrams(a), bigrams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)


def parse_feed_time(entry) -> datetime | None:
    """feedparser entry -> aware UTC datetime (or None)."""
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        t = entry.get(key)
        if t:
            try:
                return datetime(*t[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
    for key in ("published", "updated", "created"):
        raw = entry.get(key)
        if not raw:
            continue
        try:
            from dateutil import parser as dtparser
            dt = dtparser.parse(raw)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            continue
    return None


def iso_or_none(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="seconds") if dt else None


def rel_time(dt: datetime | None, now: datetime) -> str:
    if not dt:
        return ""
    seconds = max(0, int((now - dt).total_seconds()))
    minutes = seconds // 60
    if minutes < 1:
        return "刚刚"
    if minutes < 60:
        return f"{minutes} 分钟前"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} 小时前"
    return f"{hours // 24} 天前"


def age_hours(dt: datetime | None, now: datetime) -> float:
    if not dt:
        return 999.0
    return max(0.0, (now - dt).total_seconds() / 3600.0)


def bucket_index(hours: float, edges: list[int]) -> int:
    for i, edge in enumerate(edges):
        if hours <= edge:
            return i
    return len(edges) - 1


def human_time(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "—"


def parse_any_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def hours_ago(cfg_tz, hours: float) -> datetime:
    return datetime.now(cfg_tz) - timedelta(hours=hours)
