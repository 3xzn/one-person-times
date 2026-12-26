"""Offline request and accounting regression tests."""
import json
import sqlite3
import sys
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from gazette.config import Config
from gazette.db import init_db, record_calls
from gazette.judge import judge_item
from gazette.llm import LLM, LLMError
from gazette.video import _vision
from gazette.write import deai_pass, _edit_problem


def reply(content, out=300, finish="stop", reasoning=None):
    usage = dict(prompt_tokens=2500, prompt_cache_hit_tokens=2200, completion_tokens=out)
    if reasoning is not None:
        usage["completion_tokens_details"] = {"reasoning_tokens": reasoning}
    return httpx.Response(200, json={"usage": usage, "choices": [
        {"message": {"content": content}, "finish_reason": finish}]})


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Config(ROOT, tomllib.loads((ROOT / "app/config.toml").read_text("utf8")))
        self.cfg.llm_cfg.update(reasoning_effort="low", judge_max_tokens=1350,
                                judge_retry_max_tokens=1800, judge_skip_empty_replays=True,
                                vision_effort="none", deai_effort="none")
        with patch.object(Config, "api_key", return_value="dummy"), patch("gazette.llm.httpx.Client"):
            self.llm = LLM(self.cfg)
        self.post = self.llm._client.post
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        init_db(self.db)
        self.good = reply(json.dumps(dict(kind="increment", score=7, lead="导语" * 65)))

    def judge(self):
        item = dict(id="x", source="src", title="title", domain="AI", track="event",
                    first_seen_at="now", published_at=None, raw_text="private")
        return judge_item(self.db, self.cfg, self.llm, item, "editor")

    def test_empty_budget_uses_outer_retry_and_preserves_cost(self):
        self.post.side_effect = [reply("", 1350, "length", 1350), self.good]
        data = self.judge()
        self.assertEqual(data["score"], 6)
        payloads = [call.kwargs["json"] for call in self.post.call_args_list]
        self.assertEqual([p["max_tokens"] for p in payloads], [1350, 1800])
        self.assertEqual([p["reasoning_effort"] for p in payloads], ["low", "low"])
        self.assertAlmostEqual(data["_cost_usd"], self.llm.price_usd(5000, 4400, 1650))
        record_calls(self.db, self.llm.entries)
        rows = self.db.execute("SELECT * FROM calls ORDER BY id").fetchall()
        self.assertEqual([r["ok"] for r in rows], [0, 1])
        self.assertEqual([r["purpose"] for r in rows], ["judge", "judge.retry"])
        self.assertEqual(sum(r["tokens_out"] for r in rows), 1650)
        self.assertNotIn("private", rows[0]["note"])
        self.assertEqual(json.loads(rows[0]["note"])["attempts"][0]["reasoning"], 1350)
        self.assertIsNone(json.loads(rows[1]["note"])["attempts"][0]["reasoning"])

    def test_exhaustion_is_bounded(self):
        self.post.side_effect = [reply("", 1350), reply("", 1800)]
        with self.assertRaises(LLMError):
            self.judge()
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(self.llm.tokens_out, 3150)

    @patch("gazette.llm.time.sleep")
    def test_replay_switch(self, sleep):
        self.llm.lc["judge_skip_empty_replays"] = False
        self.post.side_effect = [reply("", 1350, "length"), self.good]
        self.judge()
        self.assertEqual(len(self.llm.entries), 1)
        self.assertEqual(self.llm.tokens_out, 1650)
        sleep.assert_called_once()

    def test_first_success_unchanged(self):
        self.post.return_value = self.good
        self.judge()
        self.post.assert_called_once()
        self.assertEqual(self.llm.tokens_out, 300)

    def test_parse_and_validation_errors(self):
        self.post.side_effect = [reply('{"private":'), reply("{}")]
        with self.assertRaises(LLMError):
            self.judge()
        self.assertEqual([json.loads(e["note"])["result"] for e in self.llm.entries],
                         ["invalid_json", "invalid_judgment"])
        self.assertNotIn("private", self.llm.entries[0]["note"])

    @patch("gazette.llm.time.sleep")
    def test_transient_errors_still_retry(self, sleep):
        self.post.side_effect = [httpx.Response(503), reply("", 12), self.good]
        self.judge()
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(self.llm.tokens_out, 312)
        self.assertEqual(len(self.llm.entries), 1)

    def test_vision(self):
        self.post.return_value = reply("图表。")
        with patch.object(Path, "read_bytes", return_value=b"image"):
            self.assertEqual(_vision(self.llm, ["mock"]), "图表。")
        self.assertEqual(self.post.call_args.kwargs["json"]["reasoning_effort"], "none")

    @patch("gazette.write._detect_tone", return_value={"test": ["example"]})
    def test_edit(self, detect):
        text = "可能增长10%。" * 55
        fixed = text.replace("增长", "上升")
        self.post.side_effect = [reply(fixed), reply(fixed.replace("10", "11"))]
        self.assertEqual(deai_pass(self.llm, text), fixed)
        self.assertEqual(self.post.call_args.kwargs["json"]["reasoning_effort"], "none")
        self.assertEqual(deai_pass(self.llm, text), text)
        self.assertEqual(json.loads(self.llm.entries[-1]["note"])["result"], "keep_anchors")
        self.assertEqual(_edit_problem(text, fixed.replace("可能", "确定")), "anchors")
        self.assertEqual(_edit_problem(text, fixed + "\n" + fixed), "paragraphs")
        self.assertEqual(_edit_problem(text, fixed[:-1]), "incomplete")

    @patch("gazette.write._detect_tone", return_value={})
    def test_clean_edit_free(self, detect):
        self.assertEqual(deai_pass(self.llm, "原文。"), "原文。")
        self.post.assert_not_called()
