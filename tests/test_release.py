import os
import json
import shutil
import httpx
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tools")]
from demo import demo
from gazette.config import Config
from gazette.sources import SourceError, _bili_app_params
from gazette.judge import load_editor
import sources_admin as admin
from gazette.pipeline import run_round


class ReleaseTests(unittest.TestCase):
    def test_demo_is_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            counts = demo(root)
            self.assertEqual([counts[k] for k in ("events", "plugin_events", "up_items")], [3, 1, 1])
            self.assertFalse((root / "runtime/gazette.db").exists())
            for name in ("index", "plugins", "up", "health", "cost"):
                html = (root / f"runtime/demo/{name}.html").read_text("utf8")
                self.assertIn("<title>一人时报 · 演示", html)

    @patch.dict(os.environ, {}, clear=True)
    def test_local_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            (app / "prompts").mkdir(parents=True)
            (app / "config.local.toml").write_text('[general]\ntitle="custom"', "utf8")
            (app / "prompts/editor.local.md").write_text("custom", "utf8")
            path = app / "sources.local.toml"
            with patch.object(admin, "TOML_PATH", path):
                text, crlf = admin.load_text()
                name = admin.validate(text)[0]["name"]
                admin.write_text(admin.set_enabled(text, name, False), crlf)
            cfg = Config.load(tmp)
            self.assertEqual(load_editor(cfg), "custom")
            self.assertEqual(cfg.general["title"], "custom")
            self.assertFalse(cfg.sources[0]["enabled"])

    @patch.dict(os.environ, {}, clear=True)
    def test_no_embedded_bili_credentials(self):
        with self.assertRaises(SourceError):
            _bili_app_params(1, 1)

    @patch.dict(os.environ, {"GAZETTE_HOME": ""})
    def test_rss_to_board(self):
        feed = b"""<rss version="2.0"><channel><title>test</title><item>
            <title>Offline story</title><link>https://example.org/story</link>
            </item></channel></rss>"""
        reply = {"choices": [{"message": {"content": json.dumps({
            "score": 6, "kind": "increment", "lead": "Demo lead"
        })}, "finish_reason": "stop"}], "usage": {}}
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            app = home / "app"
            (app / "prompts").mkdir(parents=True)
            for name in ("config.toml", "sources.toml", "prompts/editor.md"):
                shutil.copyfile(ROOT / "app" / name, app / name)
            cfg = Config.load(home)
            cfg.sources = [dict(name="sample", type="rss", domain="LLM",
                                track="event", url="https://example.org/feed")]
            cfg.general["max_extractions_per_round"] = 0
            with patch.object(Config, "api_key", return_value="dummy"), \
                    patch.object(httpx.Client, "get", return_value=httpx.Response(200, content=feed)), \
                    patch.object(httpx.Client, "post", return_value=httpx.Response(200, json=reply)):
                stats = run_round(cfg)
            self.assertEqual((stats["items_new"], stats["judged"], stats["events"]), (1, 1, 1))
            self.assertIn("Demo lead", (cfg.site_dir / "index.html").read_text("utf8"))
