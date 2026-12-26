"""Configuration loading for 一人时报.

Layout on both the Windows dev box and the VPS:

    <home>/app/config.toml
    <home>/app/sources.toml
    <home>/<data_dir>/...

`GAZETTE_HOME` overrides <home>.  Local development also picks up
`<home>/.secrets/deepseek.json` (never committed) when env vars are absent.
"""
from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

APP_DIR = Path(__file__).resolve().parent.parent   # <home>/app
DEFAULT_HOME = APP_DIR.parent                      # <home>


def _load_toml(path: Path) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


@dataclass
class Config:
    home: Path
    raw: dict
    sources: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, home: str | Path | None = None) -> "Config":
        root = Path(os.environ.get("GAZETTE_HOME") or home or DEFAULT_HOME).resolve()
        def local_or_default(name: str) -> dict:
            local = root / "app" / f"{name}.local.toml"
            return _load_toml(local if local.exists() else root / "app" / f"{name}.toml")

        raw = local_or_default("config")
        sources = local_or_default("sources").get("sources", [])
        cfg = cls(home=root, raw=raw, sources=sources)
        cfg._load_local_secrets()
        return cfg

    def _load_local_secrets(self) -> None:
        p = self.home / ".secrets" / "deepseek.json"
        if not p.exists():
            return
        data = json.loads(p.read_text(encoding="utf-8"))
        for key in ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"):
            if data.get(key) and not os.environ.get(key):
                os.environ[key] = data[key]

    # -- shortcuts -------------------------------------------------------
    @property
    def general(self) -> dict:
        return self.raw["general"]

    @property
    def llm_cfg(self) -> dict:
        return self.raw["llm"]

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.general.get("timezone", "Asia/Shanghai"))

    @property
    def data_dir(self) -> Path:
        return self.home / self.raw["paths"]["data_dir"]

    @property
    def site_dir(self) -> Path:
        return self.home / self.raw["paths"]["site_dir"]

    @property
    def log_dir(self) -> Path:
        return self.home / self.raw["paths"]["log_dir"]

    @property
    def tmp_dir(self) -> Path:
        return self.home / self.raw["paths"]["tmp_dir"]

    @property
    def asr_model_dir(self) -> Path | None:
        value = self.raw["paths"].get("asr_model_dir")
        return Path(value) if value else None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "gazette.db"

    def track_for(self, source_name: str) -> str:
        """来源 -> 评分赛道（event / thought / tool）。旧条目的 source 在配置里能对上。"""
        for s in self.sources:
            if s.get("name") == source_name:
                return s.get("track") or "event"
        for prefix, track in (("GitHub", "tool"), ("npm", "tool"),
                              ("B站", "thought"), ("arXiv", "thought")):
            if source_name.startswith(prefix):
                return track
        return "event"

    def source_cfg(self, source_name: str) -> dict:
        name = self.raw.get("source_aliases", {}).get(source_name, source_name)
        for s in self.sources:
            if s.get("name") == name:
                return s
        return {}

    def board_threshold(self, source_name: str) -> float:
        """进版面门槛：显式 min_board > 政经默认（事件 7 / 观点 7）> 全局 score_threshold。"""
        src = self.source_cfg(source_name)
        value = src.get("min_board")
        if value is not None:
            return float(value)
        if src.get("domain") == "经济学" and src.get("track") in ("event", "thought"):
            return 7.0
        return float(self.general.get("score_threshold", 6))

    def write_threshold(self, source_name: str) -> float:
        """写全文门槛：显式 min_write > 政经事件默认 8 > 全局 write_threshold。"""
        src = self.source_cfg(source_name)
        value = src.get("min_write")
        if value is not None:
            return float(value)
        if src.get("domain") == "经济学" and src.get("track") == "event":
            return 8.0
        return float(self.general.get("write_threshold", 7))

    def bili_cookie(self) -> str:
        """Bilibili login cookie for subtitles: env first, then .secrets file."""
        value = os.environ.get("BILI_COOKIE", "").strip()
        if value:
            return value
        p = self.home / ".secrets" / "bili-cookie.txt"
        if not p.exists():
            return ""
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                return line
        return ""

    def api_key(self) -> str:
        key = os.environ.get("DEEPSEEK_API_KEY", "")
        if not key:
            raise RuntimeError("DEEPSEEK_API_KEY is not set (use /etc/gazette/env on the VPS)")
        return key

    def base_url(self) -> str:
        return (os.environ.get("DEEPSEEK_BASE_URL")
                or self.llm_cfg.get("base_url")
                or "https://api.deepseek.com").rstrip("/")

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.site_dir, self.log_dir, self.tmp_dir):
            p.mkdir(parents=True, exist_ok=True)
