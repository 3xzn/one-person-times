"""Generate a self-contained preview using synthetic data only."""
import sqlite3
import sys
import tomllib
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from gazette.config import Config
from gazette.db import init_db, iso, now
from gazette.render import render_all

ROWS = [
    ("示例实验室", "AI 与科技", "event", 8, "小模型把转写工作搬回了录音笔",
     "一段录音可以在设备上直接变成逐字稿。离线处理减少了等待，也让没有网络的访谈现场能当场核对姓名和数字。"),
    ("纸上研究所", "经济学", "thought", 7, "末班车晚发一小时，谁多了一次换工作的机会？",
     "研究者把夜班招聘表和末班车时刻表叠在一起。过去赶不上回程车的岗位，现在也进入了求职者的选择范围。"),
    ("像素周刊", "游戏", "event", 6, "一张会随潮汐重画的地图",
     "退潮后出现的捷径让玩家重新安排路线。冒险从记住路口，变成了记住潮水抵达的时刻。"),
    ("GitHub · 示例", "LLM", "tool", 7, "把长文切成可追溯的引文卡片",
     "每张卡片保留原文段落号，读者可以从摘要回到上下文。"),
    ("B站·示例频道", "AI 与科技", "thought", 5, "如何读懂一次模型评测", "先看样本，再看总分。"),
]


def demo(root=ROOT):
    raw = tomllib.loads((ROOT / "app/config.toml").read_text("utf8"))
    raw["general"]["title"] += " · 演示"
    raw["paths"].update(site_dir="runtime/demo", data_dir="runtime/demo",
                        log_dir="runtime/demo", tmp_dir="runtime/demo")
    cfg = Config(root, raw)
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    try:
        init_db(db)
        for i, (source, domain, track, score, title, lead) in enumerate(ROWS):
            at = iso(now(cfg) - timedelta(minutes=20 + 50 * i))
            db.execute("""INSERT INTO items
                (id,source,domain,track,url,title,first_seen_at,event_id,score,lead,status,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,'judged',?)""",
                (str(i), source, domain, track, f"https://example.org/{i}", title,
                 at, f"demo{i}", score, "【虚构示例】" + lead, at))
        return render_all(db, cfg)
    finally:
        db.close()


if __name__ == "__main__":
    demo()
    print((ROOT / "runtime/demo/index.html").as_uri())
