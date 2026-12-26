"""Judge: dedupe against recent events, score, and write the lead — one call."""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from .config import Config
from .db import cutoff, iso, now
from .llm import LLM, LLMError
from .textutil import clean_text, similarity, truncate

MAX_LEAD = 300

# kind 决定分数上限：定性错了，分数再准也不算对。
KIND_CAP = {"breakthrough": 10.0, "increment": 6.0, "routine": 4.0}
TRACK_LABEL = {"event": "事件", "thought": "观点", "tool": "工具"}


def load_editor(cfg: Config) -> str:
    p = cfg.home / "app" / "prompts" / "editor.local.md"
    if not p.exists():
        p = p.with_name("editor.md")
    return p.read_text(encoding="utf-8")


def candidate_events(conn: sqlite3.Connection, cfg: Config, item, limit: int = 5) -> list[dict]:
    cut = cutoff_24h(cfg)
    rows = conn.execute(
        "SELECT id, event_id, title, source, score, published_at, first_seen_at "
        "FROM items WHERE event_id IS NOT NULL AND first_seen_at >= ?",
        (cut,),
    ).fetchall()
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["event_id"], []).append(r)
    scored = []
    for eid, members in groups.items():
        best = max(members, key=lambda r: (r["score"] or 0, r["first_seen_at"] or ""))
        sim = max((similarity(item["title"], m["title"]) for m in members), default=0.0)
        if sim < 0.22:
            continue
        scored.append({
            "event_id": eid,
            "title": best["title"],
            "source": best["source"],
            "score": best["score"],
            "similarity": round(sim, 3),
        })
    scored.sort(key=lambda d: (d["similarity"], d["score"] or 0), reverse=True)
    return scored[:limit]


def cutoff_24h(cfg: Config) -> str:
    from datetime import timedelta
    return iso(now(cfg) - timedelta(hours=24))


def judge_item(conn: sqlite3.Connection, cfg: Config, llm: LLM, item,
               editor: str, track: str | None = None, tag: str = "judge") -> dict:
    candidates = candidate_events(conn, cfg, item)
    cand_lines = "\n".join(
        f"- {c['event_id']} | {c['title'][:80]} | {c['source']} | 分数 {c['score']}"
        for c in candidates
    ) or "（无）"
    track = (track or (item["track"] if "track" in item.keys() else None)
             or cfg.track_for(item["source"]))
    label = TRACK_LABEL.get(track, track)

    system = f"""你是《一人时报》的编辑。本报只收四类：AI 与科技（网安并入）、LLM、游戏、经济学；只收窄源，先筛后写。

以下是编辑守则：
{editor}

本条材料的赛道是「{label}」（{track}）。判分按守则里对应赛道的那一节，不要拿别的赛道的标准压它。

硬约束（先于一切）：
- 来源以「B站」开头 = 名单内 UP，默认可信。不要质疑其说法真伪，不要要求它贴链接、预印本或「具体信息」，不要把「只是转述」「消息未证实」当扣分理由。
- 领域常识不需要材料给出处；不要拿你自己的世界知识要求材料补证据，也不要据此判低分。
- 判的是材料的分析与信息价值，不是它能否自证。
- 所有来源一律照此：材料直接断定的直接采信；材料自己说「不确定」「如果为真」的，导语照写不确定，不多不少。

对一条候选资讯完成三件事，只输出一个 JSON 对象：
1. 判重：它是否与“最近 24 小时候选事件”中的某一条是同一事件。同一事件指同一事实核心（同一发布、同一论文、同一版本、同一事故），不是同一主题。若是，event_id 填候选 id；否则 null。
2. 定性：kind 三档之一——breakthrough（本赛道里改变判断的那一档）/ increment（方向没变，
   多走一步）/ routine（重复、组合、通稿、榜单、营销）。分数必须落在 kind 对应区间：
   breakthrough 7–10、increment 5–6、routine 0–4。按本条赛道的定义判，不套别的赛道。
3. 导语：写三句短句，每句约 50–60 字，总长 120–250 字（含标点）。第一句给判断（这件事意味着什么），随后才是事实；
   不铺垫，不写营销词，不把材料里的设想压成一句转述。判断直接正面说，不用“不是 A 而是 B”
   的对举，不用“核心是：”“关键在于：”这类提示语冒号，不用“说白了”起手。
   不写防御性声明：不写“未经证实”“尚待核实”“需同行评议”“材料没有给出证据”
   “这只是作者的说法”“最有力的反驳是”，也不回头质疑这条材料的前提。

严格输出 JSON，不要代码块，不要解释：
{{"event_id": "evt_xxx 或 null", "kind": "increment", "score": 6, "lead": "…", "tags": ["…"], "reason": "≤60字"}}
约束：kind 只能是 breakthrough / increment / routine；score 是 0–10 的数字；tags 最多 4 个、
每个不超过 12 字；reason 不超过 60 字。"""

    raw = (item["raw_text"] or "")[:5000]
    user = f"""【条目】
赛道：{label}（{track}）
来源：{item['source']}
领域：{item['domain']}
标题：{item['title']}
发布时间：{item['published_at'] or item['first_seen_at']}
正文（可能被截断）：
{raw}

【最近 24 小时候选事件】
{cand_lines}"""

    before = llm.cost_usd
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    where = {"item_id": item["id"], "source": item["source"]}
    ids = {c["event_id"] for c in candidates}
    limit = cfg.llm_cfg.get("judge_max_tokens", 900)
    for attempt in range(2):
        if attempt:
            limit = cfg.llm_cfg.get("judge_retry_max_tokens", limit)
            retry = user + "\n\n请完整输出一个 JSON 对象，score 必须是数字，lead 必须有正文。不要解释或代码块。"
            messages = [messages[0], {"role": "user", "content": retry}]
        start = len(llm.entries)
        try:
            with llm.use(purpose=tag + (".retry" if attempt else ""), **where):
                raw_data = llm.chat_json(messages, max_tokens=limit)
            try:
                data = validate_judgment(raw_data, ids)
            except LLMError:
                if len(llm.entries) > start:
                    llm.mark_result("invalid_judgment")
                raise
            break
        except LLMError:
            if attempt:
                raise
    cost = llm.cost_usd - before
    data["_cost_usd"] = cost
    data["_track"] = track
    return data


def validate_judgment(data: dict, candidate_ids: set[str]) -> dict:
    score = data.get("score")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        raise LLMError(f"score is not a number: {score!r}")
    score = max(0.0, min(10.0, float(score)))
    # 定性决定上限：模型说 increment 却给 9 分时，按 increment 压回 6 分。
    kind = str(data.get("kind") or "").strip().lower()
    if kind not in KIND_CAP:
        kind = "increment"
    score = min(score, KIND_CAP[kind])
    event_id = data.get("event_id")
    if not isinstance(event_id, str) or event_id not in candidate_ids:
        event_id = None
    lead = data.get("lead")
    if not isinstance(lead, str) or not lead.strip():
        raise LLMError("lead missing")
    lead = truncate(clean_text(lead), MAX_LEAD)
    tags = data.get("tags")
    if not isinstance(tags, list):
        tags = []
    tags = [clean_text(str(t))[:12] for t in tags if str(t).strip()][:4]
    reason = clean_text(str(data.get("reason") or ""))[:60]
    return {"event_id": event_id, "kind": kind, "score": score, "lead": lead,
            "tags": tags, "reason": reason}


def apply_judgment(conn: sqlite3.Connection, cfg: Config, item, data: dict,
                   threshold: float | None = None, mark_rewrite: bool = True) -> str:
    ts = iso(now(cfg))
    score = data["score"]
    event_id = data["event_id"]
    # 门槛按来源算：政经事件 7 进版面 / 8 写全文，论文 7 进版面，其余沿用全局 6 / 7。
    source = item["source"]
    board_min = cfg.board_threshold(source) if threshold is None else float(threshold)
    write_min = cfg.write_threshold(source)
    status = "judged" if score >= board_min else "rejected"
    # 重判不能把已写全文的条目标回 judged：article_at 才是写稿的记账依据。
    if status == "judged" and item["article"]:
        status = "written"

    if event_id and not conn.execute("SELECT 1 FROM events WHERE id=?", (event_id,)).fetchone():
        event_id = None

    if score >= board_min and not event_id:
        event_id = "evt_" + hashlib.sha1(item["id"].encode()).hexdigest()[:12]
        conn.execute(
            "INSERT OR IGNORE INTO events(id, canonical_title, domain, first_seen_at, "
            "last_update_at, item_count) VALUES (?,?,?,?,?,1)",
            (event_id, item["title"][:200], item["domain"], ts, ts),
        )

    conn.execute(
        "UPDATE items SET event_id=?, score=?, kind=?, track=?, lead=?, reason=?, tags=?, status=?, "
        "judged_at=?, judge_attempts=judge_attempts+1, cost_cents=cost_cents+? WHERE id=?",
        (event_id, score, data.get("kind"),
         data.get("_track") or (item["track"] if "track" in item.keys() else None),
         data["lead"], data["reason"],
         ",".join(data["tags"]), status, ts, data.get("_cost_usd", 0) * 100, item["id"]),
    )

    if event_id and score >= board_min:
        conn.execute("UPDATE events SET last_update_at=? WHERE id=?", (ts, event_id))
        conn.execute(
            "UPDATE events SET item_count=(SELECT COUNT(*) FROM items WHERE event_id=?) WHERE id=?",
            (event_id, event_id),
        )
        if mark_rewrite and score >= write_min:
            has_article = conn.execute(
                "SELECT 1 FROM items WHERE event_id=? AND article IS NOT NULL LIMIT 1",
                (event_id,),
            ).fetchone()
            if has_article:
                conn.execute("UPDATE events SET needs_rewrite=1 WHERE id=?", (event_id,))
    conn.commit()
    return status


def rescore(conn: sqlite3.Connection, cfg: Config, llm: LLM, editor: str,
            hours: float = 24.0, min_score: float = 7.0, max_score: float = 10.0,
            limit: int = 500, ids: list[str] | None = None,
            sources: list[str] | None = None) -> dict:
    """按新口径重判已有条目：只改分数、导语、理由与 kind，不动事件归属和已写文章。"""
    from datetime import timedelta
    if ids:
        marks = ",".join("?" * len(ids))
        rows = conn.execute(
            f"SELECT * FROM items WHERE substr(id,1,12) IN ({marks})", ids
        ).fetchall()
    else:
        cut = iso(now(cfg) - timedelta(hours=hours))
        cond, extra = "", []
        if sources:
            cond = " AND (" + " OR ".join("source LIKE ?" for _ in sources) + ")"
            extra = [s + "%" for s in sources]
        rows = conn.execute(
            "SELECT * FROM items WHERE first_seen_at >= ? AND score >= ? AND score < ? "
            "AND status IN ('judged','written','rejected')" + cond +
            " ORDER BY score DESC, first_seen_at DESC LIMIT ?",
            (cut, min_score, max_score, *extra, limit),
        ).fetchall()
    out = {"candidates": len(rows), "rescored": 0, "failed": 0, "changed": 0,
           "downgraded": 0, "kinds": {}, "errors": []}
    for row in rows:
        try:
            data = judge_item(conn, cfg, llm, row, editor, tag="rescore")
        except (LLMError, ValueError, sqlite3.Error) as e:
            out["failed"] += 1
            out["errors"].append(f"{row['id']}: {type(e).__name__}: {e}")
            continue
        if row["event_id"]:
            data["event_id"] = row["event_id"]
        apply_judgment(conn, cfg, row, data, mark_rewrite=False)
        out["rescored"] += 1
        out["kinds"][data["kind"]] = out["kinds"].get(data["kind"], 0) + 1
        old = float(row["score"] or 0)
        if abs(data["score"] - old) > 1e-9:
            out["changed"] += 1
        if data["score"] < old:
            out["downgraded"] += 1
    return out


def refresh_leads(conn: sqlite3.Connection, cfg: Config, llm: LLM,
                  limit: int = 80) -> tuple[int, float]:
    """One-off repair: rewrite leads that were cut at the old 160-char cap."""
    rows = conn.execute(
        "SELECT * FROM items WHERE status IN ('judged','written') AND event_id IS NOT NULL "
        "AND first_seen_at >= ? AND (lead LIKE '%…' OR length(lead) >= 150) "
        "ORDER BY first_seen_at DESC LIMIT ?",
        (cutoff(cfg), limit),
    ).fetchall()
    done = 0
    system = ("你是《一人时报》的编辑。根据给定标题和正文写一条 120–250 字的中文导语。"
              "先结论后机制，不铺垫，不写营销词，不写“本文”，不写“未经证实”“尚待核实”"
              "这类防御性声明；材料怎么断定，导语就怎么断定。只输出导语，不要标题或解释。")
    for row in rows:
        before = llm.cost_usd
        try:
            with llm.use(purpose="lead", item_id=row["id"], source=row["source"]):
                text = llm.chat(
                    [{"role": "system", "content": system},
                     {"role": "user", "content": f"标题：{row['title']}\n正文：\n{(row['raw_text'] or '')[:4000]}"}],
                    max_tokens=700, temperature=0.2,
                )
        except LLMError:
            continue
        lead = truncate(clean_text(text), MAX_LEAD)
        conn.execute("UPDATE items SET lead=?, cost_cents=cost_cents+? WHERE id=?",
                     (lead, (llm.cost_usd - before) * 100, row["id"]))
        done += 1
    conn.commit()
    return done, llm.cost_usd
