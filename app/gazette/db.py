"""SQLite layer: schema, connection, time helpers."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .config import Config

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE IF NOT EXISTS items (
  id            TEXT PRIMARY KEY,          -- sha1(canonical_url)
  source        TEXT NOT NULL,
  domain        TEXT,
  url           TEXT NOT NULL,
  canonical_url TEXT,
  title         TEXT NOT NULL,
  lang          TEXT DEFAULT 'zh',
  published_at  TEXT,
  first_seen_at TEXT NOT NULL,
  round_at      TEXT,                       -- 上版时间：本条进入《一人时报》的那一轮开始时刻
  raw_text      TEXT,
  excerpt       TEXT,
  event_id      TEXT,
  score         REAL,
  lead          TEXT,
  reason        TEXT,
  tags          TEXT,
  kind          TEXT,                       -- breakthrough / increment / routine
  track         TEXT,                       -- event / thought / tool（评分赛道）
  article       TEXT,
  article_at    TEXT,
  status        TEXT DEFAULT 'new',
  judge_attempts INTEGER DEFAULT 0,
  judged_at     TEXT,
  media_json    TEXT,
  cost_cents    REAL DEFAULT 0,
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_seen ON items(first_seen_at);
CREATE INDEX IF NOT EXISTS idx_items_event ON items(event_id);
CREATE INDEX IF NOT EXISTS idx_items_status ON items(status);
CREATE INDEX IF NOT EXISTS idx_items_published ON items(published_at);

CREATE TABLE IF NOT EXISTS events (
  id            TEXT PRIMARY KEY,
  canonical_title TEXT,
  domain        TEXT,
  first_seen_at TEXT,
  last_update_at TEXT,
  item_count    INTEGER DEFAULT 1,
  needs_rewrite INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sources (
  name          TEXT PRIMARY KEY,
  type          TEXT,
  url           TEXT,
  domain        TEXT,
  enabled       INTEGER DEFAULT 1,
  last_ok_at    TEXT,
  last_error    TEXT,
  fail_streak   INTEGER DEFAULT 0,
  next_retry_at TEXT,
  last_item_count INTEGER DEFAULT 0,
  last_run_at   TEXT
);

CREATE TABLE IF NOT EXISTS runs (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  stats_json  TEXT,
  cost_cents  REAL DEFAULT 0,
  tokens_in   INTEGER DEFAULT 0,
  tokens_out  INTEGER DEFAULT 0,
  tokens_cached INTEGER DEFAULT 0
);

-- 每次模型调用的明细：成本页按阶段 / 源 / 条目 / 小时拆账都从这里算。
CREATE TABLE IF NOT EXISTS calls (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  at          TEXT NOT NULL,
  purpose     TEXT NOT NULL,            -- judge / judge.retry / lead / write.draft / …
  item_id     TEXT,
  source      TEXT,
  model       TEXT,
  tokens_in   INTEGER DEFAULT 0,
  tokens_out  INTEGER DEFAULT 0,
  tokens_cached INTEGER DEFAULT 0,     -- 其中命中上下文的输入 token
  cents       REAL DEFAULT 0,           -- 美分，实价（缓存命中 + 峰谷折算）
  ok          INTEGER DEFAULT 1,
  note        TEXT
);
CREATE INDEX IF NOT EXISTS idx_calls_at ON calls(at);
CREATE INDEX IF NOT EXISTS idx_calls_item ON calls(item_id);
"""

# 旧库升级：CREATE TABLE IF NOT EXISTS 不会补列，这里逐列登记。
MIGRATIONS = {
    "items": {
        "round_at": "ALTER TABLE items ADD COLUMN round_at TEXT",
        "kind": "ALTER TABLE items ADD COLUMN kind TEXT",
        "track": "ALTER TABLE items ADD COLUMN track TEXT",
        "cost_cents_peak": "ALTER TABLE items ADD COLUMN cost_cents_peak REAL",
    },
    "runs": {
        "tokens_cached": "ALTER TABLE runs ADD COLUMN tokens_cached INTEGER DEFAULT 0",
        "cost_cents_peak": "ALTER TABLE runs ADD COLUMN cost_cents_peak REAL",
    },
    "calls": {
        "tokens_cached": "ALTER TABLE calls ADD COLUMN tokens_cached INTEGER DEFAULT 0",
        "cents_peak": "ALTER TABLE calls ADD COLUMN cents_peak REAL",
    },
}


def _migrate(conn: sqlite3.Connection) -> None:
    for table, columns in MIGRATIONS.items():
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, ddl in columns.items():
            if name not in have:
                conn.execute(ddl)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_round ON items(round_at)")
    # 旧条目的上版时间回填成各自的首次入库时刻；之后每轮插入都会写 round_at。
    conn.execute("UPDATE items SET round_at = first_seen_at WHERE round_at IS NULL")
    conn.commit()


def connect(cfg: Config) -> sqlite3.Connection:
    cfg.ensure_dirs()
    conn = sqlite3.connect(cfg.db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()


def now(cfg: Config) -> datetime:
    return datetime.now(cfg.tz)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def cutoff(cfg: Config, hours: float | None = None) -> str:
    h = cfg.general.get("retention_hours", 24) if hours is None else hours
    return iso(now(cfg) - timedelta(hours=h))


def available_mem_mb() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


def record_run(conn: sqlite3.Connection, started_at: str, stats: dict,
               cost_usd: float, tokens_in: int, tokens_out: int,
               tokens_cached: int = 0) -> None:
    cur = conn.execute(
        "INSERT INTO runs(started_at, finished_at, stats_json, cost_cents, tokens_in, tokens_out, "
        "tokens_cached) VALUES (?,?,?,?,?,?,?)",
        (started_at, stats["finished_at"], json.dumps(stats, ensure_ascii=False),
         round(cost_usd * 100, 4), tokens_in, tokens_out, tokens_cached),
    )
    conn.commit()
    return cur.lastrowid


def record_calls(conn: sqlite3.Connection, entries: list[dict]) -> int:
    """把 LLM 累积的调用明细落库，并清空缓冲。"""
    if not entries:
        return 0
    n = len(entries)
    conn.executemany(
        "INSERT INTO calls(at, purpose, item_id, source, model, tokens_in, tokens_out, "
        "tokens_cached, cents, ok, note) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(e["at"], e["purpose"], e.get("item_id"), e.get("source"), e.get("model"),
          e["tokens_in"], e["tokens_out"], e.get("tokens_cached", 0), e["cents"], e["ok"],
          e.get("note"))
         for e in entries],
    )
    conn.commit()
    entries.clear()
    return n
