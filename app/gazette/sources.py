"""Source adapters.  Each adapter returns a list of raw item dicts:

    {source, domain, url, title, published_at, raw_text, media, lang}

Adapters must fail in isolation: one broken source never blocks a round.
"""
from __future__ import annotations

import hashlib
import os
import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode, urljoin, urlsplit

import feedparser
import httpx

from .config import Config
from .textutil import clean_text, strip_html

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class SourceError(RuntimeError):
    pass


def _client(cfg: Config) -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": cfg.general["user_agent"]},
        timeout=cfg.general.get("request_timeout_s", 25),
        follow_redirects=True,
    )


def fetch_source(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    kind = source["type"]
    if kind == "rss":
        items = fetch_rss(cfg, source, client)
    elif kind == "arxiv":
        items = fetch_arxiv(cfg, source, client)
    elif kind == "github_search":
        items = fetch_github(cfg, source, client)
    elif kind == "npm_search":
        items = fetch_npm(cfg, source, client)
    elif kind == "bilibili":
        items = fetch_bilibili(cfg, source, client)
    elif kind == "bilibili_dynamic":
        items = fetch_bilibili_dynamic(cfg, source, client)
    elif kind == "html_list":
        items = fetch_html_list(cfg, source, client)
    elif kind == "local_inbox":
        items = fetch_local_inbox(cfg, source, client)
    elif kind == "steam_new":
        items = fetch_steam(cfg, source, client)
    else:
        raise SourceError(f"unknown source type {kind!r}")

    out = []
    lookback = timedelta(hours=source.get("lookback_hours",
                                          cfg.general.get("lookback_hours", 24)))
    now = datetime.now(cfg.tz)
    excl = [str(k).lower() for k in source.get("exclude_keywords", [])]
    for raw in items:
        title = clean_text(raw.get("title") or "")
        url = (raw.get("url") or "").strip()
        if not title or not url.startswith(("https://", "http://")):
            continue
        if excl and any(k in title.lower() for k in excl):
            continue
        published = raw.get("published_at")
        if published:
            if published > now + timedelta(hours=1):
                published = now
            if now - published > lookback:
                continue
        out.append({
            "source": raw.get("source") or source["name"],
            "domain": source.get("domain"),
            "url": url,
            "title": title,
            "published_at": published,
            "raw_text": clean_text(raw.get("raw_text") or ""),
            "media": raw.get("media"),
            "lang": raw.get("lang", "zh"),
        })
    return out[: source.get("max_items", cfg.general.get("max_items_per_source", 30))]


# --------------------------------------------------------------------------- rss
def fetch_rss(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    try:
        r = client.get(source["url"])
    except httpx.HTTPError as e:
        raise SourceError(f"HTTP {type(e).__name__}: {e}") from e
    ctype = r.headers.get("content-type", "")
    if "html" in ctype and b"<rss" not in r.content[:2000].lower():
        raise SourceError(f"not a feed (content-type={ctype})")
    feed = feedparser.parse(r.content)
    if not feed.entries:
        raise SourceError("feed has 0 entries" + (f"; {feed.bozo_exception}" if feed.bozo else ""))
    items = []
    for e in feed.entries:
        try:
            published = _entry_time(cfg, e)
            link = e.get("link") or (e.get("links") or [{}])[0].get("href")
            body = ""
            if e.get("content"):
                body = " ".join(c.get("value", "") for c in e["content"])
            if len(body) < 200:
                body = (e.get("summary") or e.get("description") or body)
            items.append({
                "url": link,
                "title": strip_html(e.get("title", "")),
                "published_at": published,
                "raw_text": strip_html(body),
                "media": None,
            })
        except Exception:
            continue
    return items


def _entry_time(cfg: Config, entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        t = entry.get(key)
        if t:
            try:
                return datetime(*t[:6], tzinfo=timezone.utc).astimezone(cfg.tz)
            except (TypeError, ValueError):
                pass
    for key in ("published", "updated", "created"):
        raw = entry.get(key)
        if not raw:
            continue
        try:
            from dateutil import parser as dtparser
            dt = dtparser.parse(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(cfg.tz)
        except Exception:
            continue
    return None


# --------------------------------------------------------------------------- arxiv
def fetch_arxiv(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    query = quote(source["query"], safe="")
    url = ("https://export.arxiv.org/api/query?search_query=" + query +
           "&sortBy=submittedDate&sortOrder=descending&max_results=" +
           str(source.get("max_items", 20)))
    try:
        r = client.get(url, timeout=45)
    except httpx.HTTPError as e:
        raise SourceError(f"HTTP {type(e).__name__}: {e}") from e
    feed = feedparser.parse(r.content)
    if not feed.entries:
        raise SourceError("arXiv returned 0 entries")
    items = []
    for e in feed.entries:
        link = e.get("link")
        published = _entry_time(cfg, e)
        authors = ", ".join(a.get("name", "") for a in e.get("authors", [])[:6])
        cats = ", ".join(t.get("term", "") for t in e.get("tags", []))
        abstract = strip_html(e.get("summary", ""))
        items.append({
            "url": link,
            "title": strip_html(e.get("title", "")),
            "published_at": published,
            "raw_text": f"作者：{authors}\n分类：{cats}\n摘要：{abstract}",
            "media": None,
        })
    return items


# --------------------------------------------------------------------------- github
def fetch_github(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    q = quote(source["query"], safe=":+")
    cap = int(source.get("max_items", 10) or 10)
    # 先取一个更大的候选池，按 star / 更新时间过滤后再截到 cap。
    per_page = min(100, max(cap * 6, 30))
    url = (f"https://api.github.com/search/repositories?q={q}"
           f"&sort=updated&order=desc&per_page={per_page}")
    headers = {"Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    try:
        r = client.get(url, headers=headers)
    except httpx.HTTPError as e:
        raise SourceError(f"HTTP {type(e).__name__}: {e}") from e
    if r.status_code == 403 or r.status_code == 429:
        raise SourceError(f"GitHub rate limited ({r.status_code})")
    if r.status_code != 200:
        raise SourceError(f"GitHub search HTTP {r.status_code}")
    data = r.json()
    items, repos = [], []
    exclude = [str(k).lower() for k in source.get("exclude_keywords", [])]
    min_stars = int(source.get("min_stars") or 0)
    max_age_days = int(source.get("max_age_days") or 0)
    now_dt = datetime.now(cfg.tz)
    for repo in data.get("items", []):
        if len(items) >= cap:
            break
        title = repo.get("full_name") or repo.get("name") or ""
        desc = repo.get("description") or ""
        topics = ", ".join(repo.get("topics") or [])
        hay = f"{title} {desc} {topics}".lower()
        if str(source.get("require_keyword", "")).lower() not in hay:
            continue
        if exclude and any(k in hay for k in exclude):
            continue
        if min_stars and int(repo.get("stargazers_count") or 0) < min_stars:
            continue
        if max_age_days:
            pushed_dt = _iso_github(repo.get("pushed_at") or repo.get("updated_at"), cfg)
            if pushed_dt and (now_dt - pushed_dt).days > max_age_days:
                continue
        raw = (f"{desc}\n语言：{repo.get('language')}\n"
               f"stars：{repo.get('stargazers_count')}\n"
               f"topics：{topics}\n更新：{repo.get('pushed_at')}")
        items.append({
            "url": repo.get("html_url"),
            "title": title,
            "published_at": _iso_github(repo.get("pushed_at") or repo.get("updated_at"), cfg),
            "raw_text": raw,
            "media": None,
        })
        if repo.get("full_name"):
            repos.append(repo["full_name"])
    # Recent releases for the freshest repos, so version bumps become their own cards.
    for full in repos[: source.get("release_repos", 0)]:
        try:
            items.extend(_fetch_releases(cfg, full, client))
        except Exception:
            continue
    return items


def _iso_github(value: str | None, cfg: Config) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(cfg.tz)
    except ValueError:
        return None


def _fetch_releases(cfg: Config, full_name: str, client: httpx.Client) -> list[dict]:
    url = f"https://github.com/{full_name}/releases.atom"
    r = client.get(url, timeout=20)
    if r.status_code != 200:
        return []
    feed = feedparser.parse(r.content)
    out = []
    for e in feed.entries[:2]:
        out.append({
            "url": e.get("link"),
            "title": f"{full_name} · {strip_html(e.get('title', 'release'))}",
            "published_at": _entry_time(cfg, e),
            "raw_text": strip_html(e.get("summary", ""))[:4000],
            "media": None,
        })
    return out


# --------------------------------------------------------------------------- npm
def fetch_npm(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    url = ("https://registry.npmjs.org/-/v1/search?text=" +
           quote(source["text"]) + f"&size={source.get('max_items', 20)}")
    try:
        r = client.get(url)
    except httpx.HTTPError as e:
        raise SourceError(f"HTTP {type(e).__name__}: {e}") from e
    if r.status_code != 200:
        raise SourceError(f"npm search HTTP {r.status_code}")
    out = []
    for obj in r.json().get("objects", []):
        pkg = obj.get("package", {})
        date = pkg.get("date")
        published = _iso_github(date, cfg) if date else None
        name = pkg.get("name")
        if not name:
            continue
        out.append({
            "url": (pkg.get("links") or {}).get("npm") or f"https://www.npmjs.com/package/{name}",
            "title": f"{name} {pkg.get('version', '')}".strip(),
            "published_at": published,
            "raw_text": (f"{pkg.get('description') or ''}\n版本：{pkg.get('version')}\n"
                         f"关键词：{', '.join(pkg.get('keywords') or [])}"),
            "media": None,
        })
    return out


# --------------------------------------------------------------------------- bilibili

def _bili_app_params(uid: int, ps: int) -> dict:
    key = os.getenv("BILI_APP_KEY")
    secret = os.getenv("BILI_APP_SECRET")
    if not key or not secret:
        raise SourceError("Set BILI_APP_KEY and BILI_APP_SECRET for this source")
    params = {
        "vmid": uid, "ps": ps, "pn": 1, "order": "pubdate",
        "mobi_app": "android", "platform": "android",
        "appkey": key, "ts": int(time.time()),
    }
    ordered = dict(sorted(params.items()))
    query = urlencode({k: str(v) for k, v in ordered.items()})
    ordered["sign"] = hashlib.md5((query + secret).encode()).hexdigest()
    return ordered


def fetch_bilibili(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    """UP 投稿列表（App API）。"""
    uid = int(source["uid"])
    ps = min(int(source.get("max_items", 10)), 20)
    headers = {"User-Agent": BROWSER_UA, "Referer": "https://app.bilibili.com/"}
    last: dict | None = None
    for attempt in range(3):
        try:
            r = client.get("https://app.bilibili.com/x/v2/space/archive/cursor",
                           params=_bili_app_params(uid, ps), headers=headers, timeout=20)
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            last = {"code": -1, "message": f"{type(e).__name__}: {e}"}
            time.sleep(0.8 + attempt * 0.7)
            continue
        last = data
        if data.get("code") == 0:
            break
        if data.get("code") not in (-352, -412):
            break
        time.sleep(0.8 + attempt * 0.7)
    if not last or last.get("code") != 0:
        raise SourceError(f"bilibili code={last.get('code') if last else '?'} "
                          f"{last.get('message') if last else ''}")
    items = []
    for v in last.get("data", {}).get("item") or []:
        bvid = v.get("bvid")
        if not bvid:
            continue
        title = strip_html(v.get("title") or "")
        if not title:
            continue
        ctime = int(v.get("ctime") or 0)
        pub = datetime.fromtimestamp(ctime, tz=cfg.tz) if ctime else None
        bits = [title]
        if v.get("author"):
            bits.append(f"UP：{v['author']}")
        if v.get("tname"):
            bits.append(f"分区：{v['tname']}")
        if v.get("duration"):
            bits.append(f"时长：{v['duration']} 秒")
        items.append({
            "url": f"https://www.bilibili.com/video/{bvid}",
            "title": title,
            "published_at": pub,
            "raw_text": "\n".join(bits),
            "media": {
                "kind": "video",
                "platform": "bilibili",
                "vid": bvid,
                "aid": v.get("param"),
                "cid": v.get("first_cid"),
                "duration_s": v.get("duration") or None,
                "cover": v.get("cover"),
                "note": "video chain: subtitle else ASR, frames + vision",
            },
        })
    return items


def fetch_bilibili_dynamic(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    """UP 动态（图文/转发/专栏）。需要登录 Cookie：匿名一律 412。

    只收有正文文字的动态：视频投稿（DYNAMIC_TYPE_AV）已由投稿源覆盖，纯图动态没有内容。
    """
    uid = int(source["uid"])
    cookie = cfg.bili_cookie()
    if not cookie:
        raise SourceError("bilibili dynamic needs login cookie "
                          "(BILI_COOKIE or .secrets/bili-cookie.txt)")
    name = source.get("name") or str(uid)
    headers = {"User-Agent": BROWSER_UA,
               "Referer": f"https://space.bilibili.com/{uid}/dynamic",
               "Cookie": cookie}
    last: dict | None = None
    for attempt in range(3):
        try:
            r = client.get("https://api.bilibili.com/x/polymer/web-dynamic/v1/feed/space",
                           params={"host_mid": uid, "offset": "",
                                   "timezone_offset": "-480"},
                           headers=headers, timeout=20)
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            last = {"code": -1, "message": f"{type(e).__name__}: {e}"}
            time.sleep(0.8 + attempt * 0.7)
            continue
        last = data
        if data.get("code") == 0:
            break
        time.sleep(0.8 + attempt * 0.7)
    if not last or last.get("code") != 0:
        raise SourceError(f"bilibili dynamic code={last.get('code') if last else '?'} "
                          f"{last.get('message') if last else ''}")

    out = []
    for it in (last.get("data") or {}).get("items") or []:
        typ = it.get("type") or ""
        if typ == "DYNAMIC_TYPE_AV":
            continue  # 视频投稿走投稿源
        modules = it.get("modules") or {}
        dyn = modules.get("module_dynamic") or {}
        text = clean_text((dyn.get("desc") or {}).get("text") or "")
        major = dyn.get("major") or {}
        mtype = major.get("type")
        if not text and mtype == "MAJOR_TYPE_ARTICLE":
            text = clean_text((major.get("article") or {}).get("title") or "")
        if not text and mtype == "MAJOR_TYPE_OPUS":
            text = clean_text(((major.get("opus") or {}).get("summary") or {}).get("text") or "")
        if len(text) < 20:
            continue  # 纯图或一句转发，没有可判的内容
        author = modules.get("module_author") or {}
        ts = int(author.get("pub_ts") or 0)
        pub = datetime.fromtimestamp(ts, tz=cfg.tz) if ts else None
        title = text[:60].replace("\n", " ")
        out.append({
            "url": f"https://t.bilibili.com/{it.get('id_str')}",
            "title": title,
            "published_at": pub,
            "raw_text": f"{text}\n\nUP：{name}\n动态类型：{typ}",
            "media": None,
        })
    return out


# --------------------------------------------------------------------------- html 列表
_HTML_LINK_RE = re.compile(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_HTML_DATE_RE = re.compile(r'/(\d{6})/t(\d{8})_(\d+)\.s?html?')
_TAG_RE = re.compile(r"<[^>]+>")


def fetch_html_list(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    """抓栏目页的文章列表：链接里带日期（如 /202612/t20261209_6083403.shtml）。

    给没有 RSS 的中文学术/理论站用（2026-12-10 起：中国社会科学网、人民网理论）。
    """
    url = source["url"]
    try:
        r = client.get(url, headers={"User-Agent": BROWSER_UA,
                                     "Accept-Language": "zh-CN,zh;q=0.9"},
                       timeout=25)
    except httpx.HTTPError as e:
        raise SourceError(f"HTTP {type(e).__name__}: {e}") from e
    if r.status_code >= 400:
        raise SourceError(f"HTTP {r.status_code}")
    html = r.text
    base = url if url.endswith("/") else url.rsplit("/", 1)[0] + "/"
    out, seen = [], set()
    for m in _HTML_LINK_RE.finditer(html):
        href = m.group(1).strip()
        title = clean_text(_TAG_RE.sub("", m.group(2)))
        if not title or len(title) < 6:
            continue
        dm = _HTML_DATE_RE.search(href)
        if not dm:
            continue
        link = href if href.startswith("http") else urljoin(base, href)
        if link in seen:
            continue
        seen.add(link)
        try:
            pub = datetime.strptime(dm.group(2), "%Y%m%d").replace(tzinfo=cfg.tz)
        except ValueError:
            pub = None
        out.append({
            "url": link,
            "title": title,
            "published_at": pub,
            "raw_text": title,
            "media": None,
        })
    if not out:
        raise SourceError("no dated article links found on the page")
    return out


# --------------------------------------------------------------------------- 本地投递
def fetch_local_inbox(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    """读本机（家用 IP）抓来的条目：VPS 连不上的源由本地抓、写成 JSON 投到这里。

    目录：<GAZETTE_HOME>/runtime/inbox/*.json；读完移到 inbox/done/。
    文件格式：{"source": "...", "items": [{url, title, published_at, raw_text}]}
    """
    inbox = cfg.home / "runtime" / "inbox"
    done = inbox / "done"
    files = sorted(inbox.glob("*.json")) if inbox.exists() else []
    if not files:
        return []
    done.mkdir(parents=True, exist_ok=True)
    out = []
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            f.rename(done / (f.name + ".bad"))
            continue
        src_name = data.get("source") or source.get("name") or "本地投递"
        for it in data.get("items") or []:
            url = (it.get("url") or "").strip()
            title = clean_text(it.get("title") or "")
            if not url.startswith(("https://", "http://")) or not title:
                continue
            pub = None
            if it.get("published_at"):
                try:
                    pub = datetime.fromisoformat(str(it["published_at"]).replace("Z", "+00:00"))
                    if pub.tzinfo is None:
                        pub = pub.replace(tzinfo=cfg.tz)
                except ValueError:
                    pub = None
            out.append({
                "url": url,
                "title": title,
                "published_at": pub,
                "raw_text": clean_text(it.get("raw_text") or title),
                "media": None,
                "source": it.get("source") or src_name,
            })
        f.rename(done / f.name)
    return out


# --------------------------------------------------------------------------- steam
_APPID_RE = re.compile(r"/app/(\d+)")


def fetch_steam(cfg: Config, source: dict, client: httpx.Client) -> list[dict]:
    try:
        r = client.get(source["url"], timeout=45)
    except httpx.HTTPError as e:
        raise SourceError(f"HTTP {type(e).__name__}: {e}") from e
    feed = feedparser.parse(r.content)
    if not feed.entries:
        raise SourceError("Steam feed returned 0 entries")
    out = []
    checked = 0
    for e in feed.entries:
        if checked >= source.get("max_items", 10):
            break
        link = e.get("link") or ""
        m = _APPID_RE.search(link)
        if not m:
            continue
        checked += 1
        appid = m.group(1)
        try:
            j = client.get(
                f"https://store.steampowered.com/api/appdetails?appids={appid}&cc=cn&l=zh",
                timeout=20).json()
            d = (j.get(appid) or {}).get("data") or {}
            if not d or d.get("type") != "game":
                continue
            if (d.get("release_date") or {}).get("coming_soon"):
                continue
            genres = [g.get("description", "") for g in d.get("genres", [])]
            if not any(("独立" in g or "Indie" in g) for g in genres):
                continue
            price = "免费" if d.get("is_free") else "—"
            if not d.get("is_free") and d.get("price_overview"):
                price = f"¥{d['price_overview'].get('final', 0) / 100:.0f}"
            out.append({
                "url": link,
                "title": d.get("name") or strip_html(e.get("title", "")),
                "published_at": _entry_time(cfg, e),
                "raw_text": (f"{d.get('short_description') or ''}\n"
                             f"类型：{', '.join(genres)}\n价格：{price}\n"
                             f"发行：{(d.get('release_date') or {}).get('date', '')}"),
                "media": None,
            })
        except Exception:
            continue
    return out
