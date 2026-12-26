"""One collection/judge/write/render round."""
from __future__ import annotations

import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta

import httpx

from .config import Config
from .db import (available_mem_mb, connect, cutoff, init_db, iso, now, parse_iso,
                 record_calls, record_run)
from .extract import extract_main_text
from .judge import apply_judgment, judge_item, load_editor
from .llm import LLM, LLMError
from .render import render_all
from .sources import fetch_source
from .textutil import canonical_url, item_id
from .video import enrich_video
from .write import write_article


def sync_sources(conn: sqlite3.Connection, cfg: Config) -> None:
    for s in cfg.sources:
        url = s.get("url") or (f"bilibili:{s['uid']}" if s.get("uid") else
                               f"{s['type']}:{s.get('query') or s.get('text') or ''}")
        conn.execute(
            "INSERT INTO sources(name, type, url, domain, enabled) VALUES (?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET type=excluded.type, url=excluded.url, "
            "domain=excluded.domain, enabled=excluded.enabled",
            (s["name"], s["type"], url, s.get("domain"), 1 if s.get("enabled", True) else 0),
        )
    conn.commit()


def _due(conn: sqlite3.Connection, name: str, now_dt) -> bool:
    row = conn.execute("SELECT next_retry_at FROM sources WHERE name=?", (name,)).fetchone()
    if not row or not row["next_retry_at"]:
        return True
    nxt = parse_iso(row["next_retry_at"])
    return nxt is None or nxt <= now_dt


def _mark_ok(conn, name: str, count: int, ts: str) -> None:
    conn.execute(
        "UPDATE sources SET last_ok_at=?, last_error=NULL, fail_streak=0, next_retry_at=NULL, "
        "last_item_count=?, last_run_at=? WHERE name=?",
        (ts, count, ts, name),
    )
    conn.commit()


def _mark_fail(conn, name: str, err: str, ts: str, now_dt) -> None:
    row = conn.execute("SELECT fail_streak FROM sources WHERE name=?", (name,)).fetchone()
    streak = int(row["fail_streak"] or 0) + 1 if row else 1
    minutes = min(10 * (2 ** (streak - 1)), 360)
    conn.execute(
        "UPDATE sources SET last_error=?, fail_streak=?, next_retry_at=?, last_run_at=? WHERE name=?",
        (err[:300], streak, iso(now_dt + timedelta(minutes=minutes)), ts, name),
    )
    conn.commit()


def _tag_track(items: list[dict], source: dict) -> list[dict]:
    """给一条源抓到的条目打上评分赛道（event / thought / tool）。"""
    track = source.get("track") or "event"
    for it in items:
        it.setdefault("track", track)
    return items


def _insert_items(conn: sqlite3.Connection, cfg: Config, raws: list[dict],
                  stats: dict) -> list[sqlite3.Row]:
    ts = iso(now(cfg))
    for raw in raws:
        try:
            canon = canonical_url(raw["url"])
            iid = item_id(raw["url"], fallback=raw["source"] + raw["title"])
            existing = conn.execute("SELECT raw_text FROM items WHERE id=?", (iid,)).fetchone()
            if existing:
                stats["items_dup"] += 1
                if not (existing["raw_text"] or "").strip() and raw["raw_text"]:
                    conn.execute("UPDATE items SET raw_text=? WHERE id=?", (raw["raw_text"], iid))
                continue
            conn.execute(
                "INSERT INTO items(id, source, domain, url, canonical_url, title, lang, "
                "published_at, first_seen_at, round_at, track, raw_text, excerpt, media_json, "
                "status, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'new', ?)",
                (iid, raw["source"], raw["domain"], raw["url"], canon, raw["title"],
                 raw.get("lang", "zh"), iso(raw.get("published_at")), ts, ts,
                 raw.get("track") or "event",
                 raw.get("raw_text") or "", (raw.get("raw_text") or "")[:300],
                 json.dumps(raw.get("media"), ensure_ascii=False) if raw.get("media") else None,
                 ts),
            )
            stats["items_new"] += 1
        except sqlite3.Error as e:
            stats["insert_errors"] += 1
            stats["errors"].append(f"insert {raw.get('url')}: {e}")
    conn.commit()
    rows = conn.execute(
        "SELECT * FROM items WHERE status='new' ORDER BY first_seen_at, score DESC"
    ).fetchall()
    return rows


def _extract_batch(cfg: Config, client: httpx.Client, conn: sqlite3.Connection,
                   rows: list[sqlite3.Row], stats: dict) -> None:
    limit = cfg.general.get("max_extractions_per_round", 30)
    # 仓库条目的正文就是 API 摘要（含 stars），抽 README 会把 stars 冲掉，判分就没证据了。
    todo = [r for r in rows
            if not r["media_json"] and len(r["raw_text"] or "") < 600
            and not r["source"].startswith(("GitHub", "npm"))][:limit]
    if not todo:
        return

    def work(row):
        text, status = extract_main_text(client, row["url"])
        return row["id"], text, status

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(work, r) for r in todo]
        for fut in as_completed(futs):
            try:
                iid, text, status = fut.result()
            except Exception:
                stats["extract_fail"] += 1
                continue
            if text:
                conn.execute("UPDATE items SET raw_text=?, excerpt=? WHERE id=?",
                             (text, text[:300], iid))
                stats["extract_ok"] += 1
            else:
                stats["extract_fail"] += 1
                stats["extract_status"][status] = stats["extract_status"].get(status, 0) + 1
    conn.commit()


def _day_start(cfg: Config) -> str:
    d = now(cfg)
    return iso(d.replace(hour=0, minute=0, second=0, microsecond=0))


def _flush_calls(conn: sqlite3.Connection, llm: LLM) -> None:
    """把累积的模型调用明细落库：成本页按阶段 / 源 / 条目 / 小时拆账都靠它。"""
    record_calls(conn, llm.entries)


def _budget(conn: sqlite3.Connection, cfg: Config) -> tuple[int, int, float]:
    start = _day_start(cfg)
    judges = conn.execute("SELECT COUNT(*) FROM items WHERE judged_at >= ?", (start,)).fetchone()[0]
    writes = conn.execute("SELECT COUNT(*) FROM items WHERE article_at >= ?", (start,)).fetchone()[0]
    cents = conn.execute("SELECT COALESCE(SUM(cost_cents),0) FROM runs WHERE started_at >= ?",
                         (start,)).fetchone()[0]
    return int(judges), int(writes), float(cents) / 100.0



def _enrich_videos(conn, cfg: Config, client: httpx.Client, llm: LLM,
                   stats: dict) -> None:
    """Subtitle / ASR / frames for at most N new video items per round."""
    limit = int(cfg.general.get("max_video_enrich_per_round", 1))
    stats.setdefault("videos_enriched", 0)
    if limit <= 0:
        return
    rows = conn.execute(
        "SELECT * FROM items WHERE status='new' AND media_json IS NOT NULL "
        "ORDER BY first_seen_at DESC LIMIT 50"
    ).fetchall()
    done = 0
    for row in rows:
        if done >= limit:
            break
        try:
            media = json.loads(row["media_json"] or "{}")
        except json.JSONDecodeError:
            continue
        if media.get("kind") != "video" or media.get("enriched"):
            continue
        stats["video_attempts"] = stats.get("video_attempts", 0) + 1
        try:
            result = enrich_video(cfg, client, llm, row, media)
        except Exception as e:
            stats.setdefault("video_errors", []).append(
                f"{row['title'][:36]}: {type(e).__name__}: {e}"[:220])
            media["enriched"] = "failed"
            conn.execute("UPDATE items SET media_json=? WHERE id=?",
                         (json.dumps(media, ensure_ascii=False), row["id"]))
            conn.commit()
            continue
        conn.execute("UPDATE items SET raw_text=?, media_json=? WHERE id=?",
                     (result["raw_text"],
                      json.dumps(result["media"], ensure_ascii=False), row["id"]))
        conn.commit()
        done += 1
    stats["videos_enriched"] = done


def _judge_batch(conn, cfg, llm: LLM, editor: str, stats: dict) -> None:
    judges, _, cost = _budget(conn, cfg)
    if cost >= cfg.general.get("max_cost_usd_per_day", 0.40):
        stats["budget_stop"] = 1
        return
    limit = min(cfg.general.get("max_judges_per_round", 60),
                cfg.general.get("max_judges_per_day", 200) - judges)
    if limit <= 0:
        stats["budget_stop"] = 1
        return
    rows = conn.execute(
        "SELECT * FROM items WHERE status='new' "
        "ORDER BY CASE WHEN source LIKE 'GitHub%' THEN 1 ELSE 0 END, first_seen_at DESC LIMIT ?",
        (limit,)
    ).fetchall()
    for row in rows:
        try:
            data = judge_item(conn, cfg, llm, row, editor)
            status = apply_judgment(conn, cfg, row, data)
            stats["judged"] += 1
            if status == "rejected":
                stats["rejected"] += 1
            else:
                stats["scored"] += 1
        except (LLMError, sqlite3.Error, ValueError) as e:
            conn.execute(
                "UPDATE items SET status='judge_failed', judge_attempts=judge_attempts+1 WHERE id=?",
                (row["id"],))
            conn.commit()
            stats["judge_failed"] += 1
            stats["errors"].append(f"judge {row['id']}: {type(e).__name__}: {e}")


def _write_batch(conn, cfg, llm: LLM, stats: dict) -> None:
    _, writes, cost = _budget(conn, cfg)
    if cost >= cfg.general.get("max_cost_usd_per_day", 0.40):
        stats["budget_stop"] = 1
        return
    limit = min(cfg.general.get("max_writes_per_round", 3),
                cfg.general.get("max_writes_per_day", 10) - writes)
    if limit <= 0:
        stats["budget_stop"] = 1
        return
    base_write = cfg.general.get("write_threshold", 7)
    candidates = conn.execute(
        "SELECT i.* FROM items i WHERE i.status='judged' AND i.score >= ? AND i.article IS NULL "
        "AND i.source NOT LIKE 'GitHub%' AND i.source NOT LIKE 'npm%' "
        "AND (i.event_id IS NULL OR NOT EXISTS (SELECT 1 FROM items x WHERE x.event_id=i.event_id "
        "AND x.article IS NOT NULL)) "
        "ORDER BY i.score DESC, i.first_seen_at LIMIT ?",
        (base_write, limit * 8),
    ).fetchall()
    # 政经事件要 8 分才写全文：先按全局门槛捞候选，再按来源门槛逐条过。
    rows = [r for r in candidates if (r["score"] or 0) >= cfg.write_threshold(r["source"])][:limit]
    for row in rows:
        items = (conn.execute("SELECT * FROM items WHERE event_id=? ORDER BY score DESC",
                              (row["event_id"],)).fetchall()
                 if row["event_id"] else [row])
        try:
            text, cost = write_article(llm, cfg, items, tag="write")
            ts = iso(now(cfg))
            conn.execute(
                "UPDATE items SET article=?, article_at=?, status='written', "
                "cost_cents=cost_cents+? WHERE id=?",
                (text, ts, cost * 100, row["id"]),
            )
            conn.commit()
            stats["written"] += 1
            stats["article_chars"].append(len(text))
        except (LLMError, sqlite3.Error) as e:
            stats["write_failed"] += 1
            stats["errors"].append(f"write {row['id']}: {type(e).__name__}: {e}")


def _rewrite_batch(conn, cfg, llm: LLM, stats: dict) -> None:
    judges, writes, cost = _budget(conn, cfg)
    if cost >= cfg.general.get("max_cost_usd_per_day", 0.40):
        stats["budget_stop"] = 1
        return
    limit = min(cfg.general.get("max_rewrites_per_round", 2),
                max(0, cfg.general.get("max_writes_per_day", 10) - writes))
    if limit <= 0:
        return
    events = conn.execute(
        "SELECT * FROM events WHERE needs_rewrite=1 ORDER BY last_update_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    for ev in events:
        items = conn.execute(
            "SELECT * FROM items WHERE event_id=? AND status IN ('judged','written') "
            "ORDER BY score DESC, first_seen_at DESC", (ev["id"],)
        ).fetchall()
        if len(items) < 2:
            conn.execute("UPDATE events SET needs_rewrite=0 WHERE id=?", (ev["id"],))
            conn.commit()
            continue
        best = items[0]
        try:
            text, cost = write_article(llm, cfg, items, tag="rewrite")
            ts = iso(now(cfg))
            conn.execute(
                "UPDATE items SET article=?, article_at=?, status='written', "
                "cost_cents=cost_cents+? WHERE id=?",
                (text, ts, cost * 100, best["id"]),
            )
            conn.execute("UPDATE events SET needs_rewrite=0 WHERE id=?", (ev["id"],))
            conn.commit()
            stats["rewrites"] += 1
        except (LLMError, sqlite3.Error) as e:
            conn.execute("UPDATE events SET needs_rewrite=0 WHERE id=?", (ev["id"],))
            conn.commit()
            stats["recall_errors"] += 1
            stats["errors"].append(f"rewrite {ev['id']}: {type(e).__name__}: {e}")


def run_round(cfg: Config, only: list[str] | None = None, skip_llm: bool = False,
              no_fetch: bool = False, do_render: bool = True) -> dict:
    cfg.ensure_dirs()
    conn = connect(cfg)
    init_db(conn)
    sync_sources(conn, cfg)
    t0 = time.time()
    started = now(cfg)
    stats = {
        "items_new": 0, "items_dup": 0, "insert_errors": 0,
        "extract_ok": 0, "extract_fail": 0, "extract_status": {},
        "judged": 0, "scored": 0, "rejected": 0, "judge_failed": 0,
        "written": 0, "write_failed": 0, "rewrites": 0, "recall_errors": 0,
        "article_chars": [], "sources_ok": 0, "sources_fail": 0,
        "sources_skipped": 0, "source_items": {}, "source_errors": {},
        "errors": [], "events": 0, "budget_stop": 0,
    }
    selected = [s for s in cfg.sources
                if s.get("enabled", True) and (not only or s["name"] in only)]
    client = httpx.Client(
        headers={"User-Agent": cfg.general["user_agent"]},
        timeout=cfg.general.get("request_timeout_s", 25),
        follow_redirects=True,
    )
    all_raw: list[dict] = []
    llm: LLM | None = None

    try:
        if not no_fetch:
            ts = iso(now(cfg))
            due = []
            for s in selected:
                cap = s.get("max_items_per_day")
                if cap:
                    used = conn.execute(
                        "SELECT COUNT(*) FROM items WHERE source=? AND first_seen_at >= ?",
                        (s["name"], _day_start(cfg)),
                    ).fetchone()[0]
                    if used >= cap:
                        stats["sources_skipped"] += 1
                        stats.setdefault("source_skips", {})[s["name"]] = "daily_cap"
                        continue
                if _due(conn, s["name"], now(cfg)):
                    due.append(s)
                else:
                    stats["sources_skipped"] += 1
            parallel = [s for s in due if s["type"] != "bilibili"]
            serial = [s for s in due if s["type"] == "bilibili"]

            with ThreadPoolExecutor(max_workers=4) as pool:
                futs = {pool.submit(fetch_source, cfg, s, client): s for s in parallel}
                for fut in as_completed(futs):
                    s = futs[fut]
                    try:
                        items = _tag_track(fut.result(), s)
                        all_raw.extend(items)
                        stats["sources_ok"] += 1
                        stats["source_items"][s["name"]] = len(items)
                        _mark_ok(conn, s["name"], len(items), ts)
                    except Exception as e:
                        stats["sources_fail"] += 1
                        stats["source_errors"][s["name"]] = f"{type(e).__name__}: {e}"[:200]
                        _mark_fail(conn, s["name"], f"{type(e).__name__}: {e}", ts, now(cfg))

            for i, s in enumerate(serial):
                try:
                    items = _tag_track(fetch_source(cfg, s, client), s)
                    all_raw.extend(items)
                    stats["sources_ok"] += 1
                    stats["source_items"][s["name"]] = len(items)
                    _mark_ok(conn, s["name"], len(items), ts)
                except Exception as e:
                    stats["sources_fail"] += 1
                    stats["source_errors"][s["name"]] = f"{type(e).__name__}: {e}"[:200]
                    _mark_fail(conn, s["name"], f"{type(e).__name__}: {e}", ts, now(cfg))
                if i < len(serial) - 1:
                    time.sleep(4)

            new_rows = _insert_items(conn, cfg, all_raw, stats)
            _extract_batch(cfg, client, conn, new_rows, stats)

        if not skip_llm:
            llm = LLM(cfg)
            editor = load_editor(cfg)
            _enrich_videos(conn, cfg, client, llm, stats)
            _flush_calls(conn, llm)
            _judge_batch(conn, cfg, llm, editor, stats)
            _flush_calls(conn, llm)
            _write_batch(conn, cfg, llm, stats)
            _flush_calls(conn, llm)
            _rewrite_batch(conn, cfg, llm, stats)
            _flush_calls(conn, llm)
            stats["tokens_in"] = llm.tokens_in
            stats["tokens_out"] = llm.tokens_out
            stats["tokens_cached"] = llm.tokens_cached
            stats["llm_calls"] = llm.calls
            stats["llm_failures"] = llm.failures
            stats["cost_usd"] = round(llm.cost_usd, 5)
        else:
            stats["tokens_in"] = stats["tokens_out"] = stats["tokens_cached"] = 0
            stats["cost_usd"] = 0.0
            stats["llm_calls"] = 0

        if do_render:
            rendered = render_all(conn, cfg)
            stats["events"] = rendered["events"]
        stats["mem_available_mb"] = available_mem_mb()
        stats["duration_s"] = round(time.time() - t0, 1)
        stats["finished_at"] = iso(now(cfg))
        stats["article_avg_chars"] = (round(sum(stats["article_chars"]) /
                                             len(stats["article_chars"]), 1)
                                       if stats["article_chars"] else 0)
        stats.pop("article_chars", None)
        record_run(conn, iso(started), stats, stats["cost_usd"],
                   stats["tokens_in"], stats["tokens_out"], stats.get("tokens_cached", 0))
        _append_log(cfg, stats)
        return stats
    finally:
        if llm is not None:
            try:
                _flush_calls(conn, llm)
            except sqlite3.Error:
                pass
        client.close()
        conn.close()


def _append_log(cfg: Config, stats: dict) -> None:
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    line = json.dumps(stats, ensure_ascii=False)
    with (cfg.log_dir / "rounds.jsonl").open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(json.dumps({k: stats[k] for k in (
        "finished_at", "duration_s", "sources_ok", "sources_fail", "items_new",
        "judged", "written", "events", "cost_usd", "mem_available_mb")}, ensure_ascii=False))
