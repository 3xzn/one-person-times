"""Core checks that do not need network or an API key: python -m unittest discover -s tests"""
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from gazette.config import Config
from gazette.db import connect, init_db, iso, now
from gazette.judge import validate_judgment
from gazette.render import collect_events
from gazette.textutil import bucket_index, canonical_url, item_id, similarity


def test_config(home: Path) -> Config:
    raw = {
        "general": {"timezone": "Asia/Shanghai", "retention_hours": 24,
                    "buckets": [2, 6, 12, 24], "score_threshold": 6},
        "paths": {"data_dir": "runtime", "site_dir": "runtime/site",
                  "log_dir": "runtime/logs", "tmp_dir": "runtime/tmp"},
    }
    return Config(home=home, raw=raw, sources=[])


class TextTests(unittest.TestCase):
    def test_canonical_url(self):
        self.assertEqual(
            canonical_url("HTTPS://Example.com/a/?utm_source=x&b=2&a=1#frag"),
            "https://example.com/a?a=1&b=2",
        )

    def test_item_id_stable(self):
        self.assertEqual(item_id("https://x.com/a?utm_source=1"),
                         item_id("https://x.com/a"))

    def test_similarity(self):
        self.assertGreater(similarity("英伟达开源模型获最佳论文", "英伟达开源模型获得最佳论文"), 0.5)
        self.assertLess(similarity("英伟达开源模型", "统计局发布CPI数据"), 0.1)

    def test_bucket(self):
        self.assertEqual(bucket_index(0.5, [2, 6, 12, 24]), 0)
        self.assertEqual(bucket_index(2.1, [2, 6, 12, 24]), 1)
        self.assertEqual(bucket_index(13, [2, 6, 12, 24]), 3)


class RetentionTests(unittest.TestCase):
    def test_25h_item_is_not_on_board(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = test_config(Path(d))
            conn = connect(cfg)
            init_db(conn)
            now_dt = now(cfg)
            old = iso(now_dt - timedelta(hours=25))
            fresh = iso(now_dt - timedelta(hours=23))
            for eid, title, ts, score in (
                ("evt_old", "二十五小时前的旧闻", old, 9),
                ("evt_new", "二十三小时前的新闻", fresh, 7),
            ):
                conn.execute(
                    "INSERT INTO events(id, canonical_title, domain, first_seen_at, "
                    "last_update_at, item_count) VALUES (?,?,?,?,?,1)",
                    (eid, title, "LLM", ts, ts),
                )
                conn.execute(
                    "INSERT INTO items(id, source, domain, url, title, published_at, "
                    "first_seen_at, event_id, score, lead, status, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?, 'judged', ?)",
                    ("id_" + eid, "测试", "LLM", "https://x/" + eid, title, ts, ts,
                     eid, score, "导语", ts),
                )
            conn.commit()
            events = collect_events(conn, cfg)
            self.assertEqual([e["title"] for e in events], ["二十三小时前的新闻"])
            conn.close()


class JudgeGateTests(unittest.TestCase):
    """kind 决定分数上限：定性错了分数再准也不算对。"""

    def _base(self, **kw):
        data = {"event_id": None, "lead": "这是一句判断。", "tags": [], "reason": ""}
        data.update(kw)
        return validate_judgment(data, set())

    def test_increment_capped(self):
        self.assertEqual(self._base(kind="increment", score=9)["score"], 6)

    def test_routine_capped(self):
        self.assertEqual(self._base(kind="routine", score=8)["score"], 4)

    def test_breakthrough_kept(self):
        self.assertEqual(self._base(kind="breakthrough", score=8)["score"], 8)

    def test_missing_kind_defaults_to_increment(self):
        got = self._base(score=9)
        self.assertEqual((got["kind"], got["score"]), ("increment", 6))


class OrderTests(unittest.TestCase):
    def test_order_by_round_then_score(self):
        """先按上版时间倒序；同一轮上版再看分数。"""
        with tempfile.TemporaryDirectory() as d:
            cfg = test_config(Path(d))
            conn = connect(cfg)
            init_db(conn)
            now_dt = now(cfg)
            old = iso(now_dt - timedelta(hours=3))
            same = iso(now_dt - timedelta(hours=1))
            for eid, title, round_at, score in (
                ("evt_old_high", "三小时前的高分", old, 9),
                ("evt_same_low", "一小时前的低分", same, 6),
                ("evt_same_high", "一小时前的高分", same, 8),
            ):
                conn.execute(
                    "INSERT INTO events(id, canonical_title, domain, first_seen_at, "
                    "last_update_at, item_count) VALUES (?,?,?,?,?,1)",
                    (eid, title, "LLM", round_at, round_at),
                )
                conn.execute(
                    "INSERT INTO items(id, source, domain, url, title, published_at, "
                    "first_seen_at, round_at, event_id, score, lead, status, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?, 'judged', ?)",
                    ("id_" + eid, "测试", "LLM", "https://x/" + eid, title,
                     round_at, round_at, round_at, eid, score, "导语", round_at),
                )
            conn.commit()
            titles = [e["title"] for e in collect_events(conn, cfg)]
            self.assertEqual(titles, ["一小时前的高分", "一小时前的低分", "三小时前的高分"])
            conn.close()


if __name__ == "__main__":
    unittest.main()
