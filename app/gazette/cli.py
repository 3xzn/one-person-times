"""Command line entry point: python -m gazette.cli <command>."""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import timedelta

import httpx

from .config import Config
from .db import connect, init_db, iso, now, record_calls, record_run
from .judge import load_editor, refresh_leads, rescore
from .llm import LLM
from .pipeline import run_round, sync_sources
from .render import render_all
from .sources import fetch_source


def _cfg(args) -> Config:
    return Config.load(getattr(args, "home", None))


def cmd_init(args) -> int:
    cfg = _cfg(args)
    conn = connect(cfg)
    init_db(conn)
    sync_sources(conn, cfg)
    print(f"initialized {cfg.db_path}")
    print("sources:", len(cfg.sources), "enabled:", sum(1 for s in cfg.sources if s.get("enabled", True)))
    conn.close()
    return 0


def cmd_round(args) -> int:
    cfg = _cfg(args)
    only = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
    stats = run_round(cfg, only=only, skip_llm=args.skip_llm,
                      no_fetch=args.no_fetch, do_render=not args.no_render)
    print("round done:", json.dumps({k: stats.get(k) for k in (
        "items_new", "judged", "written", "events", "cost_usd")}, ensure_ascii=False))
    if stats.get("errors"):
        print("errors:", len(stats["errors"]))
        for e in stats["errors"][:5]:
            print(" -", e)
    if stats.get("source_errors"):
        print("source errors:")
        for k, v in stats["source_errors"].items():
            print(f" - {k}: {v}")
    return 0


def cmd_render(args) -> int:
    cfg = _cfg(args)
    conn = connect(cfg)
    init_db(conn)
    info = render_all(conn, cfg)
    print("rendered", info["events"], "events ->", cfg.site_dir)
    conn.close()
    return 0


def cmd_status(args) -> int:
    cfg = _cfg(args)
    conn = connect(cfg)
    init_db(conn)
    print("db:", cfg.db_path)
    for row in conn.execute("SELECT status, COUNT(*) n FROM items GROUP BY status ORDER BY n DESC"):
        print(f"  {row['status']:13s} {row['n']}")
    print("events:", conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
    cut = iso(now(cfg) - timedelta(hours=24))
    print("items last 24h:", conn.execute(
        "SELECT COUNT(*) FROM items WHERE first_seen_at >= ?", (cut,)).fetchone()[0])
    last = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    if last:
        print(f"last run: {last['started_at']} -> {last['finished_at']} "
              f"cost ${(last['cost_cents'] or 0)/100:.4f} tokens {last['tokens_in']}/{last['tokens_out']}")
        st = json.loads(last["stats_json"] or "{}")
        print("  ", json.dumps({k: st.get(k) for k in (
            "sources_ok", "sources_fail", "items_new", "judged", "written",
            "events", "duration_s", "mem_available_mb")}, ensure_ascii=False))
    bad = conn.execute("SELECT name, fail_streak, last_error FROM sources WHERE fail_streak>0 "
                       "ORDER BY fail_streak DESC").fetchall()
    if bad:
        print("failing sources:")
        for r in bad:
            print(f"  {r['name']}: streak={r['fail_streak']} {r['last_error'][:100] if r['last_error'] else ''}")
    conn.close()
    return 0


def cmd_retry_failed(args) -> int:
    cfg = _cfg(args)
    conn = connect(cfg)
    init_db(conn)
    cur = conn.execute("UPDATE items SET status='new' WHERE status='judge_failed'")
    conn.commit()
    print("reset to new:", cur.rowcount)
    conn.close()
    return 0


def cmd_refresh_leads(args) -> int:
    cfg = _cfg(args)
    conn = connect(cfg)
    init_db(conn)
    llm = LLM(cfg)
    n, cost = refresh_leads(conn, cfg, llm, args.limit)
    record_calls(conn, llm.entries)
    render_all(conn, cfg)
    print(f"refreshed {n} leads, cost ${cost:.4f}")
    conn.close()
    return 0


def cmd_rescore(args) -> int:
    """按新口径重判近期已判条目（修评分膨胀用）。"""
    cfg = _cfg(args)
    conn = connect(cfg)
    init_db(conn)
    llm = LLM(cfg)
    editor = load_editor(cfg)
    t0 = time.time()
    started = iso(now(cfg))
    out = rescore(conn, cfg, llm, editor, hours=args.hours,
                  min_score=args.min_score, max_score=args.max_score,
                  limit=args.limit,
                  ids=[x.strip() for x in args.ids.split(",") if x.strip()] if args.ids else None,
                  sources=[x.strip() for x in args.sources.split(",") if x.strip()] if args.sources else None)
    stats = {
        "rescored": out["rescored"], "rescore_failed": out["failed"],
        "rescore_changed": out["changed"], "rescore_downgraded": out["downgraded"],
        "kinds": out["kinds"], "errors": out["errors"][:20],
        "cost_usd": round(llm.cost_usd, 5), "tokens_in": llm.tokens_in,
        "tokens_out": llm.tokens_out, "duration_s": round(time.time() - t0, 1),
        "finished_at": iso(now(cfg)),
    }
    record_calls(conn, llm.entries)
    record_run(conn, started, stats, llm.cost_usd, llm.tokens_in, llm.tokens_out,
               llm.tokens_cached)
    if not args.no_render:
        render_all(conn, cfg)
    print(json.dumps({k: stats[k] for k in (
        "rescored", "rescore_failed", "rescore_changed", "rescore_downgraded",
        "kinds", "cost_usd", "duration_s")}, ensure_ascii=False))
    conn.close()
    return 0


def cmd_test_sources(args) -> int:
    cfg = _cfg(args)
    only = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
    client = httpx.Client(
        headers={"User-Agent": cfg.general["user_agent"]},
        timeout=cfg.general.get("request_timeout_s", 25), follow_redirects=True)
    for s in cfg.sources:
        if only and s["name"] not in only:
            continue
        if not s.get("enabled", True):
            print(f"{s['name']:22s} skipped (disabled)")
            continue
        t0 = time.time()
        try:
            items = fetch_source(cfg, s, client)
            first = items[0]["title"][:48] if items else ""
            print(f"{s['name']:22s} ok   {len(items):3d}  {time.time()-t0:5.1f}s  {first}")
        except Exception as e:
            print(f"{s['name']:22s} FAIL {time.time()-t0:5.1f}s  {type(e).__name__}: {e}")
    client.close()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gazette")
    ap.add_argument("--home", default=None, help="GAZETTE_HOME override")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init"); p.set_defaults(func=cmd_init)
    p = sub.add_parser("round"); p.set_defaults(func=cmd_round)
    p.add_argument("--only", default=None)
    p.add_argument("--skip-llm", action="store_true")
    p.add_argument("--no-fetch", action="store_true")
    p.add_argument("--no-render", action="store_true")
    p = sub.add_parser("render"); p.set_defaults(func=cmd_render)
    p = sub.add_parser("status"); p.set_defaults(func=cmd_status)
    p = sub.add_parser("retry-failed"); p.set_defaults(func=cmd_retry_failed)
    p = sub.add_parser("refresh-leads"); p.set_defaults(func=cmd_refresh_leads)
    p.add_argument("--limit", type=int, default=80)
    p = sub.add_parser("rescore"); p.set_defaults(func=cmd_rescore)
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--min-score", type=float, default=7)
    p.add_argument("--max-score", type=float, default=10)
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--ids", default=None, help="按 12 位 id 前缀重判（逗号分隔，做标定用）")
    p.add_argument("--sources", default=None, help="按来源名前缀重判（逗号分隔，如 B站）")
    p.add_argument("--no-render", action="store_true")
    p = sub.add_parser("test-sources"); p.set_defaults(func=cmd_test_sources)
    p.add_argument("--only", default=None)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
