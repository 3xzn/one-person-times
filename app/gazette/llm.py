"""DeepSeek (OpenAI-compatible) client with token/cost accounting."""
from __future__ import annotations

import contextlib
import json
import os
import time
from datetime import datetime, timezone

import httpx

from .config import Config


class LLMError(RuntimeError):
    pass


def _is_peak(at: datetime, spec: str) -> bool:
    """峰时判断：spec 形如 "01-04,06-10"，按 UTC 小时、仅工作日算峰时。

    中国法定节假日平台按谷时计，这里没有假日表，节假日会被算成峰时（偏高）。
    """
    u = at.astimezone(timezone.utc)
    if u.weekday() >= 5:
        return False
    for part in spec.split(","):
        part = part.strip()
        if not part or "-" not in part:
            continue
        start, end = part.split("-", 1)
        try:
            if int(start) <= u.hour < int(end):
                return True
        except ValueError:
            continue
    return False


class LLM:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.lc = cfg.llm_cfg
        self.base_url = cfg.base_url()
        self.model = os.getenv("DEEPSEEK_MODEL") or self.lc.get("model", "deepseek-flash")
        self.tokens_in = 0
        self.tokens_out = 0
        self.tokens_cached = 0          # 命中上下文缓存的输入 token
        self.calls = 0
        self.failures = 0
        self._cost_usd = 0.0            # 按缓存命中 + 峰谷折算的累计成本
        self.price_in = float(self.lc.get("price_input_per_mtok", 0.30))
        self.price_hit = float(self.lc.get("price_input_cache_hit_per_mtok", 0.006))
        self.price_out = float(self.lc.get("price_output_per_mtok", 1.20))
        self.peak_spec = str(self.lc.get("peak_hours_utc", "01-04,06-10"))
        self.offpeak = float(self.lc.get("offpeak_factor", 0.5))
        # 成本明细：每调一次 chat 追加一条，由 db.record_calls 落库。
        self.entries: list[dict] = []
        self.ctx: dict = {}
        self._client = httpx.Client(
            headers={
                "Authorization": "Bearer " + cfg.api_key(),
                "Content-Type": "application/json",
            },
            timeout=self.lc.get("timeout_s", 120),
        )

    @contextlib.contextmanager
    def use(self, **ctx):
        """给这一段里的调用打上 purpose / item_id / source 标签。"""
        old = self.ctx
        self.ctx = {**old, **ctx}
        try:
            yield
        finally:
            self.ctx = old

    @property
    def cost_usd(self) -> float:
        return self._cost_usd

    def price_usd(self, tokens_in: int, tokens_cached: int, tokens_out: int,
                  at: datetime | None = None) -> float:
        """按缓存命中/未命中 + 峰谷时段折算的美金成本。"""
        cached = max(0, min(int(tokens_cached), int(tokens_in)))
        miss = int(tokens_in) - cached
        usd = (cached * self.price_hit + miss * self.price_in
               + int(tokens_out) * self.price_out) / 1_000_000
        when = at or datetime.now(self.cfg.tz)
        return usd * (1.0 if _is_peak(when, self.peak_spec) else self.offpeak)

    def chat(self, messages: list[dict], *, max_tokens: int,
             json_mode: bool = False, temperature: float | None = None,
             effort: str | None = None) -> str:
        """effort=None 用配置值；"none" 关掉思考（核错这类机械活别让它想）。

        calls.note 仅保存逐次请求的用量与状态，不存正文、推理内容或错误响应。
        """
        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": self.lc.get("temperature", 0.3) if temperature is None else temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        level = effort if effort is not None else self.lc.get("reasoning_effort")
        if level:
            payload["reasoning_effort"] = level

        at = datetime.now(self.cfg.tz)
        tin0, tc0, tout0 = self.tokens_in, self.tokens_cached, self.tokens_out
        ok = 0
        attempts = []
        last_err: Exception | None = None
        try:
            for attempt in range(3):
                detail = {"status": "transport"}
                attempts.append(detail)
                try:
                    r = self._client.post(self.base_url + "/chat/completions", json=payload)
                    detail["status"] = r.status_code
                    if r.status_code in (429, 500, 502, 503, 504):
                        raise LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
                    if r.status_code != 200:
                        raise LLMError(f"HTTP {r.status_code}: {r.text[:300]}")
                    data = r.json()
                    usage = data.get("usage") or {}
                    self._account(usage)
                    choices = data.get("choices") or []
                    choice = choices[0] if choices else {}
                    content = (choice.get("message") or {}).get("content")
                    out = int(usage.get("completion_tokens") or 0)
                    reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
                    finish = choice.get("finish_reason")
                    detail.update(out=out, reasoning=reasoning if isinstance(reasoning, int) else None,
                                  finish=finish if finish in ("stop", "length", "content_filter") else None)
                    if not content or not content.strip():
                        detail["status"] = "empty"
                        if (json_mode and self.lc.get("judge_skip_empty_replays")
                                and (finish == "length" or out >= max_tokens)):
                            self.failures += 1
                            last_err = LLMError("empty content at output limit")
                            break
                        raise LLMError("empty content")
                    detail["status"] = "ok"
                    self.calls += 1
                    ok = 1
                    return content
                except (httpx.HTTPError, LLMError, ValueError, KeyError) as e:
                    last_err = e
                    self.failures += 1
                    if attempt < 2:
                        time.sleep(2 + attempt * 3)
            raise LLMError(f"LLM failed after {len(attempts)} attempt(s): {last_err}")
        finally:
            # 失败的尝试也会计费（空 content 也吃了 token），一并按真实差额记。
            dtin = self.tokens_in - tin0
            dtc = self.tokens_cached - tc0
            dtout = self.tokens_out - tout0
            if dtin or dtout or dtc:
                usd = self.price_usd(dtin, dtc, dtout, at)
                self._cost_usd += usd
                ctx = self.ctx or {}
                self.entries.append({
                    "at": datetime.now(self.cfg.tz).isoformat(timespec="seconds"),
                    "purpose": str(ctx.get("purpose") or "other"),
                    "item_id": ctx.get("item_id"),
                    "source": ctx.get("source"),
                    "model": self.model,
                    "tokens_in": dtin,
                    "tokens_cached": dtc,
                    "tokens_out": dtout,
                    "cents": round(usd * 100, 4),
                    "ok": ok,
                    "note": json.dumps({"effort": level, "limit": max_tokens,
                                        "attempts": attempts}, separators=(",", ":")),
                })

    def _account(self, usage: dict) -> None:
        self.tokens_in += int(usage.get("prompt_tokens") or 0)
        self.tokens_out += int(usage.get("completion_tokens") or 0)
        cached = usage.get("prompt_cache_hit_tokens")
        if cached is None:
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        self.tokens_cached += int(cached or 0)

    # -- JSON helper -----------------------------------------------------
    def chat_json(self, messages: list[dict], *, max_tokens: int) -> dict:
        start = len(self.entries)
        raw = self.chat(messages, max_tokens=max_tokens, json_mode=True, temperature=0.1)
        try:
            return parse_json_object(raw)
        except LLMError:
            if len(self.entries) > start:
                self.mark_result("invalid_json")
            raise

    def mark_result(self, result: str) -> None:
        """调用方补记本次响应的处理结果。"""
        note = json.loads(self.entries[-1]["note"])
        note["result"] = result
        self.entries[-1]["note"] = json.dumps(note, separators=(",", ":"))


def parse_json_object(raw: str) -> dict:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMError("no JSON object in model output")
        try:
            obj = json.loads(text[start:end + 1])
        except json.JSONDecodeError as e:
            raise LLMError(f"invalid JSON: {e}") from e
    if not isinstance(obj, dict):
        raise LLMError("model JSON is not an object")
    return obj
