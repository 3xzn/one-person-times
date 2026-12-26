"""Static HTML rendering: the gazette board, /health and /cost."""
from __future__ import annotations

import html
import json
import sqlite3
from datetime import datetime, timedelta

from .config import Config
from .db import available_mem_mb, iso, now, parse_iso
from .textutil import human_time, rel_time

CSS = """
:root{--paper:#f7f6f1;--card:#fff;--ink:#1c1c1c;--muted:#6b6b6b;--line:#dcd9cf;
--accent:#a8322a;--soft:#f1efe7;--ok:#2f6b45;--warn:#9a6a12;--bad:#9b2c2c}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);
font:16px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif}
a{color:inherit;text-decoration:none;border-bottom:1px solid rgba(0,0,0,.18)}
a:hover{border-bottom-color:var(--accent);color:var(--accent)}
.wrap{max-width:820px;margin:0 auto;padding:0 18px 64px}
.wrap.wide{max-width:1180px}
.masthead{border-bottom:3px double var(--ink);margin:0 0 8px;padding:22px 0 10px;
display:flex;align-items:flex-end;justify-content:space-between;gap:14px;flex-wrap:wrap}
.brand{font:700 40px/1 "Songti SC","Noto Serif CJK SC",serif;letter-spacing:6px}
.brand small{font:400 12px/1.4 -apple-system,sans-serif;letter-spacing:0;color:var(--muted);margin-left:10px}
.stamp{color:var(--muted);font-size:13px;text-align:right}
.stamp b{color:var(--ink);font-weight:600}
.toolbar{display:flex;gap:16px;font-size:13px;color:var(--muted);padding:8px 0 4px;flex-wrap:wrap}
.toolbar a{border-bottom-color:transparent}
.bucket{margin-top:26px}
.bucket h2{font:600 15px/1 -apple-system,sans-serif;letter-spacing:1px;color:var(--muted);
margin:0 0 10px;padding-bottom:7px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between}
.bucket h2 .n{color:var(--accent);font-weight:700}
.card{display:grid;grid-template-columns:46px minmax(0,1fr);gap:14px;background:var(--card);
border:1px solid var(--line);border-radius:6px;padding:15px 16px 13px;margin:0 0 10px}
.card>div{min-width:0}
.card h3,.lead,.meta,.article,.sources{overflow-wrap:anywhere}
.score{font:700 20px/1 -apple-system,sans-serif;color:var(--accent);border:1px solid currentColor;
border-radius:4px;height:38px;display:flex;align-items:center;justify-content:center;
letter-spacing:-.5px;margin-top:2px}
.score.s6{color:#7a746a}.score.s9{background:var(--accent);color:#fff;border-color:var(--accent)}
.card h3{font:600 18px/1.45 -apple-system,sans-serif;margin:0 0 5px;letter-spacing:.1px}
.meta{font-size:12.5px;color:var(--muted);display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.meta .dot{color:var(--line)}
.lead{margin:7px 0 2px;color:#333;overflow-wrap:anywhere}
details{margin-top:8px;border-top:1px dashed var(--line);padding-top:7px}
summary{cursor:pointer;font-size:13px;color:var(--accent);list-style:none;user-select:none}
summary::-webkit-details-marker{display:none}
summary:before{content:"▸ ";font-size:11px}
details[open] summary:before{content:"▾ "}
.article{margin:10px 0 4px;font-size:15.5px;color:#242424}
.article p{margin:0 0 .8em}
.sources{font-size:12.5px;color:var(--muted);display:flex;gap:10px;flex-wrap:wrap;margin-top:9px}
.sources span{color:#8a857a}
.empty{color:#a09a8f;font-size:13px;padding:2px 0 4px;margin:0}
.filters{display:flex;flex-wrap:wrap;gap:7px;align-items:center;margin:6px 0 14px;padding:9px 10px;
background:var(--card);border:1px solid var(--line);border-radius:6px;font-size:12.5px}
.filters .chip{border:1px solid var(--line);background:#fff;border-radius:12px;padding:2px 9px;
cursor:pointer;color:var(--muted);user-select:none}
.filters .chip.on{background:var(--accent);color:#fff;border-color:var(--accent)}
.filters select,.filters input{font:inherit;font-size:12.5px;padding:4px 7px;border:1px solid var(--line);
border-radius:4px;background:#fff;color:var(--ink)}
.filters input[type=search]{flex:1;min-width:150px}
.filters .count{margin-left:auto;color:var(--muted);white-space:nowrap}
.card.hide{display:none}
.empty-filter{display:none;color:#a09a8f;font-size:13px;padding:10px 2px}
.track{font-size:11px;color:#8a857a;border:1px solid var(--line);border-radius:9px;padding:0 6px}
footer{margin-top:40px;border-top:1px solid var(--line);padding-top:14px;font-size:12.5px;color:var(--muted);
display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
.page-title{font:700 26px/1.3 -apple-system,sans-serif;margin:26px 0 4px}
.page-sub{color:var(--muted);font-size:13px;margin:0 0 18px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:16px;margin:0 0 18px}
.panel h2{font-size:14px;margin:0 0 10px;letter-spacing:.5px;color:var(--muted);font-weight:600}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:0 0 18px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:12px 13px}
.kpi b{display:block;font:700 24px/1.15 -apple-system,sans-serif;letter-spacing:-.5px}
.kpi b small{font:400 13px/1.2 -apple-system,sans-serif;color:var(--muted);letter-spacing:0}
.kpi span{font-size:12px;color:var(--muted)}
.split{display:flex;height:26px;border:1px solid var(--line);border-radius:5px;overflow:hidden;margin:2px 0 9px;background:var(--soft)}
.split span{display:flex;align-items:center;justify-content:center;font-size:11px;color:#fff;white-space:nowrap;overflow:hidden;letter-spacing:.5px}
.legend{display:flex;gap:6px 16px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin:0 0 10px}
.legend i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px;vertical-align:-1px}
.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tr.sum td{font-weight:700;background:#fbfaf6}
tr.off td{color:#b3ada2}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.cols>div{min-width:0}
.cols h3{font-size:12.5px;color:var(--muted);font-weight:600;margin:0 0 6px;letter-spacing:.4px}
@media(max-width:700px){.cols{grid-template-columns:1fr}}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600;white-space:nowrap}
.scroll{overflow-x:auto}
.tag{font-size:11.5px;color:#7d766a;background:var(--soft);border-radius:3px;padding:1px 6px}
.st-ok{color:var(--ok)}.st-bad{color:var(--bad)}.st-warn{color:var(--warn)}.st-unk{color:#8a857a}
.state{font-size:12px;font-weight:600;letter-spacing:.3px}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px}
.note{font-size:12px;color:var(--muted)}
@media(max-width:560px){
 .wrap{padding:0 12px 48px}.brand{font-size:32px;letter-spacing:4px}.brand small{display:block;margin:6px 0 0}
 .masthead{display:block}.stamp{text-align:left;margin-top:8px}
 .card{grid-template-columns:38px minmax(0,1fr);gap:10px;padding:13px 12px}
 .score{height:34px;font-size:17px}.card h3{font-size:16.5px}
 .kpis{grid-template-columns:repeat(2,1fr)}
 .masthead{padding-top:16px}
}
"""


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def page(title: str, body: str, refresh_seconds: int | None = None,
         wide: bool = False) -> str:
    refresh = (f'<meta http-equiv="refresh" content="{refresh_seconds}">'
               if refresh_seconds else "")
    wrap_cls = "wrap wide" if wide else "wrap"
    return f"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{refresh}
<title>{esc(title)}</title>
<style>{CSS}</style>
</head><body><div class="{wrap_cls}">
{body}
</div></body></html>
"""


def _trim_article(text: str, limit: int = 1000) -> str:
    if not text or len(text) <= limit:
        return text or ""
    cut = text[:limit]
    pos = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"))
    return cut[: pos + 1].rstrip() if pos >= 650 else cut.rstrip() + "…"


def _clock(dt: datetime | None, now_dt: datetime) -> str:
    """上版时刻：今天只给时分，昨天加前缀，更早给月日。"""
    if not dt:
        return ""
    if dt.date() == now_dt.date():
        return dt.strftime("%H:%M")
    if (now_dt.date() - dt.date()).days == 1:
        return "昨天 " + dt.strftime("%H:%M")
    return dt.strftime("%m-%d %H:%M")


TRACK_LABEL = {"event": "事件", "thought": "观点", "tool": "工具"}


def _card(ev: dict, now_dt: datetime) -> str:
    score = ev["score"]
    score_cls = "s9" if score >= 9 else ("s6" if score < 7 else "")
    tags = "".join(f'<span class="tag">#{esc(t)}</span>' for t in ev["tags"][:4])
    track = ev.get("track") or ""
    track_txt = TRACK_LABEL.get(track, "")
    band = "9" if score >= 9 else ("8" if score >= 8 else ("7" if score >= 7 else
                                                           ("6" if score >= 6 else ("5" if score >= 5 else "0"))))
    source = ev["sources"][0]["source"] if ev["sources"] else ""
    search = " ".join([ev["title"] or "", ev["lead"] or "", source, ev["domain"] or "",
                       track_txt]).lower()
    meta = (f'<span>{esc(ev["source_label"])}</span><span class="dot">·</span>'
            f'<span>{esc(ev["source_count"])} 源</span><span class="dot">·</span>'
            f'<span>上版 {esc(_clock(ev["time"], now_dt))} · {esc(rel_time(ev["time"], now_dt))}</span>'
            f'<span class="dot">·</span>'
            f'<span>{esc(ev["domain"] or "")}</span>'
            + (f'<span class="dot">·</span><span class="track">{esc(track_txt)}</span>' if track_txt else "")
            + (f'<span class="dot">·</span>{tags}' if tags else ""))
    pub = ev.get("published")
    if pub and ev.get("time") and (ev["time"] - pub).total_seconds() > 6 * 3600:
        meta += f'<span class="dot">·</span><span>原文 {esc(human_time(pub))}</span>'
    lead = f'<p class="lead">{esc(ev["lead"])}</p>' if ev["lead"] else ""
    sources = "".join(
        f'<a href="{esc(s["url"])}" target="_blank" rel="noopener">{esc(s["source"])}</a>'
        for s in ev["sources"][:8]
    )
    if ev["article"]:
        article = _trim_article(ev["article"])
        paras = "".join(f"<p>{esc(p)}</p>" for p in article.split("\n\n") if p.strip())
        detail = (f'<details><summary>全文</summary><div class="article">{paras}</div>'
                  f'<div class="sources"><span>来源</span>{sources}</div></details>')
    elif ev["source_count"] > 1:
        detail = (f'<details><summary>来源</summary>'
                  f'<div class="sources"><span>来源</span>{sources}</div></details>')
    else:
        detail = ""
    return f"""<article class="card" data-score="{score:g}" data-band="{band}" data-track="{esc(track)}" data-source="{esc(source)}" data-time="{ev['time'].timestamp():.0f}" data-search="{esc(search)}">
<div class="score {score_cls}">{score:g}</div>
<div><h3><a href="{esc(ev["url"])}" target="_blank" rel="noopener">{esc(ev["title"])}</a></h3>
<div class="meta">{meta}</div>{lead}{detail}</div>
</article>"""


def collect_events(conn: sqlite3.Connection, cfg: Config) -> list[dict]:
    now_dt = now(cfg)
    cut = iso(now_dt - timedelta(hours=cfg.general.get("retention_hours", 24)))
    threshold = cfg.general.get("score_threshold", 6)
    rows = conn.execute(
        "SELECT * FROM items WHERE first_seen_at >= ? "
        "AND status IN ('judged','written') AND score IS NOT NULL AND score >= ? "
        "AND event_id IS NOT NULL",
        (cut, threshold),
    ).fetchall()
    # 每条来源自己的进版面门槛：政经事件 7、论文 7、其余 6（见 config.board_threshold）。
    rows = [r for r in rows
            if float(r["score"] or 0) >= cfg.board_threshold(r["source"])]
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["event_id"], []).append(r)

    events = []
    for eid, recent in groups.items():
        all_items = conn.execute(
            "SELECT * FROM items WHERE event_id=? AND status IN ('judged','written') "
            "ORDER BY score DESC, COALESCE(published_at, first_seen_at) DESC",
            (eid,),
        ).fetchall()
        if not all_items:
            continue
        best = max(recent, key=lambda r: (r["score"] or 0,
                                          r["first_seen_at"] or ""))
        # 版面时钟按「上版时间」走：晚到的旧文本也从进《一人时报》那一刻起算 24 小时，
        # 否则一篇三天前的论文刚上版面就被移出。原始发布时间只作附注。
        # round_at 是同一轮抓取的统一时间戳，因此「同一轮上版」的条目时间严格相等。
        stamps = [(parse_iso(r["round_at"]) or parse_iso(r["first_seen_at"]),
                   parse_iso(r["first_seen_at"])) for r in recent]
        stamps = [(a, b) for a, b in stamps if a]
        if not stamps:
            continue
        event_time = max(a for a, _ in stamps)
        seen = max((b or a) for a, b in stamps)
        published = parse_iso(best["published_at"]) if best["published_at"] else None
        src_map = {}
        for r in all_items:
            src_map.setdefault(r["source"], r["url"])
        article = None
        for r in sorted(all_items, key=lambda r: r["article_at"] or "", reverse=True):
            if r["article"]:
                article = r["article"]
                break
        tags = []
        for r in all_items:
            for t in (r["tags"] or "").split(","):
                if t and t not in tags:
                    tags.append(t)
        events.append({
            "event_id": eid,
            "title": best["title"],
            "url": best["url"],
            "score": float(best["score"] or 0),
            "lead": best["lead"],
            "domain": best["domain"],
            "track": (best["track"] if "track" in best.keys() and best["track"]
                      else cfg.track_for(best["source"])),
            "time": event_time,
            "seen": seen,
            "published": published,
            "source_count": len(src_map),
            "source_label": best["source"] + (" 等" if len(src_map) > 1 else ""),
            "sources": [{"source": s, "url": u} for s, u in src_map.items()],
            "article": article,
            "tags": tags[:3],
            "raw_text": (best["raw_text"] or "")[:2000],
        })
    events.sort(key=_sort_key)
    blocked = [str(k).lower() for k in cfg.general.get("board_blocked_keywords", [])]
    if blocked:
        def _blocked(ev: dict) -> bool:
            if not _is_plugin_event(ev):
                return False
            hay = f"{ev['title']} {ev.get('raw_text', '')} {' '.join(ev.get('tags', []))}".lower()
            return any(k in hay for k in blocked)
        events = [e for e in events if not _blocked(e)]
    return events


def _sort_key(ev: dict) -> tuple:
    """先按上版时间倒序；同一轮上版（时间相同）再按分数倒序。"""
    return (-ev["time"].timestamp(), -ev["score"], -ev["seen"].timestamp())


def _is_plugin_event(ev: dict) -> bool:
    """GitHub / npm 仓库条目进插件副刊，主版面只留新闻。"""
    if not ev["sources"]:
        return False
    src = ev["sources"][0]["source"].lower()
    return src.startswith("github") or src.startswith("npm")


def split_events(events: list[dict], cfg: Config) -> tuple[list[dict], list[dict]]:
    news = [e for e in events if not _is_plugin_event(e)]
    plugins = [e for e in events if _is_plugin_event(e)]
    cap = int(cfg.general.get("max_plugin_events_on_page", 0) or 0)
    if cap and len(plugins) > cap:
        plugins.sort(key=_sort_key)
        plugins = plugins[:cap]
    news.sort(key=_sort_key)
    plugins.sort(key=_sort_key)
    return news, plugins


def _stream(events: list[dict], now_dt: datetime) -> str:
    """一条按上版时间倒序的连续列表；不再按时间桶分组。"""
    if not events:
        return '<p class="empty">暂无</p>'
    cards = "\n".join(_card(e, now_dt) for e in events)
    return f'<div id="board">{cards}<p class="empty-filter" id="fempty">没有符合筛选的条目</p></div>'


def _filters_html(events: list[dict]) -> str:
    sources = sorted({e["sources"][0]["source"] for e in events if e["sources"]})
    opts = "".join(f'<option value="{esc(s)}">{esc(s)}</option>' for s in sources)
    return f"""<div class="filters" id="filters">
<span class="chip on" data-fband="all">全部</span>
<span class="chip" data-fband="9">9–10</span><span class="chip" data-fband="8">8</span>
<span class="chip" data-fband="7">7</span><span class="chip" data-fband="6">6</span>
<select id="ftrack"><option value="">全部赛道</option><option value="event">事件</option>
<option value="thought">观点</option><option value="tool">工具</option></select>
<select id="fsource"><option value="">全部来源</option>{opts}</select>
<input id="fq" type="search" placeholder="搜标题 / 导语 / 来源">
<select id="fsort"><option value="time">上版时间</option><option value="score">分数</option></select>
<select id="fdir"><option value="desc">倒序</option><option value="asc">正序</option></select>
<span class="count" id="fcount"></span>
</div>"""


FILTER_JS = """<script>
(function(){
var KEY='gazette-filters-v1',state={band:'all',track:'',source:'',q:'',sort:'time',dir:'desc'};
try{Object.assign(state,JSON.parse(localStorage.getItem(KEY)||'{}'));}catch(e){}
if(['all','9','8','7','6'].indexOf(state.band)<0)state.band='all';
if(['desc','asc'].indexOf(state.dir)<0)state.dir='desc';
var list=document.getElementById('board');if(!list)return;
var cards=[].slice.call(list.querySelectorAll('article.card'));
var empty=document.getElementById('fempty');
function apply(){var n=0;cards.forEach(function(c){
var ok=(state.band==='all'||c.dataset.band===state.band)
&&(!state.track||c.dataset.track===state.track)
&&(!state.source||c.dataset.source===state.source)
&&(!state.q||c.dataset.search.indexOf(state.q.toLowerCase())>=0);
c.classList.toggle('hide',!ok);if(ok)n++;});
if(empty)empty.style.display=n?'none':'block';
var el=document.getElementById('fcount');if(el)el.textContent='显示 '+n+' / '+cards.length;}
function sort(){var arr=cards.slice(),d=(state.dir==='asc')?1:-1;
if(state.sort==='score')arr.sort(function(a,b){return d*((+a.dataset.score)-(+b.dataset.score)||(+a.dataset.time)-(+b.dataset.time));});
else arr.sort(function(a,b){return d*((+a.dataset.time)-(+b.dataset.time));});
arr.forEach(function(c){list.appendChild(c);});}
function save(){try{localStorage.setItem(KEY,JSON.stringify(state));}catch(e){}}
document.querySelectorAll('#filters .chip').forEach(function(el){
el.classList.toggle('on',el.dataset.fband===state.band);
el.addEventListener('click',function(){state.band=el.dataset.fband;
document.querySelectorAll('#filters .chip').forEach(function(x){x.classList.toggle('on',x===el);});
save();apply();});});
function bind(id,key){var el=document.getElementById(id);if(!el)return;el.value=state[key]||'';
el.addEventListener('change',function(){state[key]=el.value;save();if(key==='sort'||key==='dir')sort();apply();});}
bind('ftrack','track');bind('fsource','source');bind('fsort','sort');bind('fdir','dir');
var q=document.getElementById('fq');if(q){q.value=state.q||'';
q.addEventListener('input',function(){state.q=q.value;save();apply();});}
sort();apply();})();
</script>"""


SORT_JS = """<script>
(function(){
document.querySelectorAll('table').forEach(function(t){
 var hr=t.tHead&&t.tHead.rows[0];if(!hr)return;
 [].forEach.call(hr.cells,function(th,i){
  th.style.cursor='pointer';th.title='点击排序：正序 / 倒序';
  var dir=1;
  th.addEventListener('click',function(){
   var tb=t.tBodies[0];if(!tb)return;
   var rows=[].slice.call(tb.rows);
   function val(r){var c=r.cells[i];if(!c)return '';
    var s=(c.textContent||'').trim().replace(/[¥,%\\s]/g,'');
    return (s!==''&&!isNaN(s))?parseFloat(s):(c.textContent||'').trim();}
   rows.sort(function(a,b){var x=val(a),y=val(b);
    if(typeof x==='number'&&typeof y==='number')return (x-y)*dir;
    return String(x).localeCompare(String(y),'zh')*dir;});
   rows.forEach(function(r){tb.appendChild(r);});
   dir=-dir;});
 });
});
})();
</script>"""


def _refresh_script(refresh: int) -> str:
    return f"""<script>
(function(){{var end=Date.now()+{refresh * 1000};var el=document.getElementById('countdown');
if(!el)return;function tick(){{var s=Math.max(0,Math.round((end-Date.now())/1000));
var m=Math.floor(s/60),ss=s%60;el.textContent=m+':'+(ss<10?'0':'')+ss;}}
tick();setInterval(tick,1000);}})();
</script>"""


def _paper_name(cfg: Config) -> str:
    return cfg.general.get("title", "一人时报")


def _board_page(news: list[dict], plugins: list[dict], now_dt: datetime, cfg: Config) -> str:
    cards = _stream(news, now_dt)
    source_count = len({e["sources"][0]["source"] for e in news if e["sources"]})
    stamp = now_dt.strftime("%Y-%m-%d %H:%M")
    refresh = cfg.general.get("refresh_seconds", 600)
    head = f"""<header class="masthead">
<div class="brand">{esc(_paper_name(cfg))}<small>为你选编 · 24 小时滚动</small></div>
<div class="stamp"><b>{stamp}</b> · {len(news)} 条 · {source_count} 源<br>
<span id="countdown">{refresh // 60}:00</span> 后刷新</div>
</header>
<nav class="toolbar"><a href="plugins.html">插件副刊（{len(plugins)}）</a><a href="up.html">UP 区</a><a href="health.html">源健康</a><a href="cost.html">成本</a>
<span>规则：按上版时间倒序；同一轮上版按分数；满 24 小时移出</span></nav>"""
    footer = f"""<footer><span>生成 {stamp} · 每 {refresh // 60} 分钟一轮</span>
<span><a href="plugins.html">插件</a> · <a href="health.html">/health</a> · <a href="cost.html">/cost</a></span></footer>
{_refresh_script(refresh)}"""
    body = head + "\n" + _filters_html(news) + "\n" + cards + FILTER_JS + footer
    return page(f"{_paper_name(cfg)} · {stamp}", body, refresh)


def _plugins_page(news: list[dict], plugins: list[dict], now_dt: datetime, cfg: Config) -> str:
    cards = _stream(plugins, now_dt)
    stamp = now_dt.strftime("%Y-%m-%d %H:%M")
    refresh = cfg.general.get("refresh_seconds", 600)
    cap = int(cfg.general.get("max_plugin_events_on_page", 0) or 0)
    cap_note = f"，最多 {cap} 条" if cap else ""
    head = f"""<header class="masthead">
<div class="brand">插件副刊<small>{esc(_paper_name(cfg))} · GitHub / npm · 24 小时滚动</small></div>
<div class="stamp"><b>{stamp}</b> · {len(plugins)} 条<br>
<span id="countdown">{refresh // 60}:00</span> 后刷新</div>
</header>
<nav class="toolbar"><a href="index.html">← 主版面（{len(news)} 条）</a><a href="up.html">UP 区</a><a href="health.html">源健康</a><a href="cost.html">成本</a>
<span>从主版面移出的 GitHub / npm 条目{cap_note}</span></nav>"""
    footer = f"""<footer><span>生成 {stamp} · 每 {refresh // 60} 分钟一轮</span>
<span><a href="index.html">/</a> · <a href="health.html">/health</a> · <a href="cost.html">/cost</a></span></footer>
{_refresh_script(refresh)}"""
    body = head + "\n" + _filters_html(plugins) + "\n" + cards + FILTER_JS + footer
    return page(f"{_paper_name(cfg)} · 插件副刊 · {stamp}", body, refresh)


def _last_runs(conn: sqlite3.Connection, limit: int = 8) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        try:
            stats = json.loads(r["stats_json"] or "{}")
        except json.JSONDecodeError:
            stats = {}
        out.append({"row": r, "stats": stats})
    return out


def render_health(conn: sqlite3.Connection, cfg: Config) -> str:
    now_dt = now(cfg)
    rate = float(cfg.llm_cfg.get("usd_cny", 7.2))
    sources = conn.execute("SELECT * FROM sources ORDER BY enabled DESC, name").fetchall()
    runs = _last_runs(conn)
    failing = sum(1 for s in sources if s["fail_streak"] > 0)
    last = runs[0] if runs else None
    last_stats = last["stats"] if last else {}
    cut = iso(now_dt - timedelta(hours=24))
    items_24h = conn.execute(
        "SELECT COUNT(*) FROM items WHERE first_seen_at >= ?", (cut,)).fetchone()[0]
    events_24h = conn.execute(
        "SELECT COUNT(*) FROM events WHERE last_update_at >= ?", (cut,)).fetchone()[0]
    mem = last_stats.get("mem_available_mb") or available_mem_mb()

    kpis = f"""<div class="kpis">
<div class="kpi"><b>{len(sources)}</b><span>源（启用 {sum(1 for s in sources if s["enabled"])}）</span></div>
<div class="kpi"><b class="{'st-bad' if failing else 'st-ok'}">{failing}</b><span>连续失败</span></div>
<div class="kpi"><b>{items_24h}</b><span>24h 新条目</span></div>
<div class="kpi"><b>{events_24h}</b><span>24h 事件</span></div>
</div>"""

    rows = []
    for s in sources:
        last_ok = parse_iso(s["last_ok_at"])
        if s["fail_streak"]:
            st, cls = "失败中", "st-bad"
        elif last_ok and (now_dt - last_ok) < timedelta(hours=6):
            st, cls = "正常", "st-ok"
        elif last_ok:
            st, cls = "久未成功", "st-warn"
        else:
            st, cls = "未抓过", "st-unk"
        rows.append(
            f"<tr><td>{esc(s['name'])}</td><td class='mono'>{esc(s['type'])}</td>"
            f"<td>{esc(s['domain'])}</td><td class='{cls}'>{st}</td>"
            f"<td class='mono'>{esc(human_time(last_ok))}</td>"
            f"<td>{s['fail_streak']}</td><td class='mono'>{esc(human_time(parse_iso(s['next_retry_at'])))}</td>"
            f"<td>{s['last_item_count']}</td>"
            f"<td class='mono'>{esc((s['last_error'] or '')[:80])}</td></tr>"
        )
    source_table = f"""<div class="scroll"><table>
<thead><tr><th>源</th><th>类型</th><th>领域</th><th>状态</th><th>最近成功</th>
<th>连失</th><th>下次重试</th><th>上轮条数</th><th>最近错误</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>"""

    run_rows = []
    for item in runs:
        r, st = item["row"], item["stats"]
        run_rows.append(
            f"<tr><td class='mono'>{esc(r['started_at'][:19])}</td>"
            f"<td>{st.get('duration_s', '—')}s</td>"
            f"<td>{st.get('sources_ok', '—')}/{st.get('sources_ok', 0) + st.get('sources_fail', 0)}</td>"
            f"<td>{st.get('items_new', '—')}</td><td>{st.get('judged', '—')}</td>"
            f"<td>{st.get('written', '—')}</td>"
            f"<td>{r['tokens_in']}/{r['tokens_out']}</td>"
            f"<td>¥{(r['cost_cents'] or 0) / 100 * rate:.4f}</td>"
            f"<td>{st.get('mem_available_mb', '—')} MB</td></tr>"
        )
    runs_table = f"""<div class="scroll"><table>
<thead><tr><th>开始</th><th>耗时</th><th>源 ok/总数</th><th>新条目</th><th>判分</th>
<th>写稿</th><th>token in/out</th><th>成本（¥）</th><th>MemAvailable</th></tr></thead>
<tbody>{''.join(run_rows) or '<tr><td colspan=9>还没有运行记录</td></tr>'}</tbody></table></div>"""

    body = f"""<header class="masthead"><div class="brand">{esc(_paper_name(cfg))}<small>源健康</small></div>
<div class="stamp"><b>{now_dt.strftime('%Y-%m-%d %H:%M')}</b><br><a href="index.html">← 回版面</a> · <a href="plugins.html">插件</a> · <a href="up.html">UP 区</a></div></header>
{kpis}
<div class="panel"><h2>源状态</h2>{source_table}</div>
<div class="panel"><h2>最近运行</h2>{runs_table}
<p class="note">内存 MemAvailable：<b>{mem if mem is not None else '—'}</b> MB</p></div>"""
    return page(f"{_paper_name(cfg)} · 源健康", body)


STAGE_NAMES = {
    "judge": "判分",
    "judge.retry": "判分·重试",
    "lead": "导语修补",
    "write.draft": "写稿·初稿",
    "write.retry": "写稿·截断重写",
    "write.factcheck": "写稿·事实核对",
    "write.factfix": "写稿·事实修正",
    "write.deai": "写稿·去 AI 味",
    "vision": "视频画面理解",
}
STAGE_ORDER = ["判分", "判分·重试", "写稿·初稿", "写稿·截断重写", "写稿·事实核对",
               "写稿·事实修正", "写稿·去 AI 味", "事件改写", "导语修补",
               "重判（一次性）", "视频画面理解", "其他"]


def _stage_name(purpose: str) -> str:
    if purpose.startswith("rewrite"):
        return "事件改写"
    if purpose.startswith("rescore"):
        return "重判（一次性）"
    return STAGE_NAMES.get(purpose, "其他")


def _day_start_str(now_dt: datetime) -> str:
    return now_dt.strftime("%Y-%m-%d") + "T00:00:00"


def render_cost(conn: sqlite3.Connection, cfg: Config) -> str:
    now_dt = now(cfg)
    rate = float(cfg.llm_cfg.get("usd_cny", 7.2))
    day_start = _day_start_str(now_dt)
    yday_start = (now_dt - timedelta(days=1)).strftime("%Y-%m-%d") + "T00:00:00"
    cut24 = iso(now_dt - timedelta(hours=24))
    cut7 = iso(now_dt - timedelta(days=7))
    hours_done = max(now_dt.hour + now_dt.minute / 60.0, 0.5)

    def yuan(cents, nd=2):
        return f"¥{(cents or 0) / 100 * rate:,.{nd}f}"

    def one(sql, args=()):
        return conn.execute(sql, args).fetchone()[0]

    def q(sql, args=()):
        return conn.execute(sql, args).fetchall()

    def num(v):
        return f"{v:,}" if isinstance(v, int) else f"{v:,.0f}"

    def pct(part, total):
        if not total:
            return "0%"
        v = part / total * 100
        return "<1%" if 0 < v < 1 else f"{v:.0f}%"

    # ---------- 日账（runs 为准） ----------
    cost_today = one("SELECT COALESCE(SUM(cost_cents),0) FROM runs WHERE started_at >= ?", (day_start,))
    cost_yday = one("SELECT COALESCE(SUM(cost_cents),0) FROM runs "
                    "WHERE started_at >= ? AND started_at < ?", (yday_start, day_start))
    cost_7d = one("SELECT COALESCE(SUM(cost_cents),0) FROM runs WHERE started_at >= ?", (cut7,))
    days_7d = one("SELECT COUNT(DISTINCT substr(started_at,1,10)) FROM runs WHERE started_at >= ?",
                  (cut7,)) or 1
    runs_today = one("SELECT COUNT(*) FROM runs WHERE started_at >= ?", (day_start,))
    runs_yday = one("SELECT COUNT(*) FROM runs WHERE started_at >= ? AND started_at < ?",
                    (yday_start, day_start))
    cost_24h = one("SELECT COALESCE(SUM(cost_cents),0) FROM runs WHERE started_at >= ?", (cut24,))
    # 昨日同期：昨天 0 点到「今天这个钟点」，用来判断今天是不是真的更贵。
    yday_cut = (now_dt - timedelta(days=1)).isoformat(timespec="seconds")
    cost_yday_same = one("SELECT COALESCE(SUM(cost_cents),0) FROM runs "
                         "WHERE started_at >= ? AND started_at < ?", (yday_start, yday_cut))
    judges_today = one("SELECT COUNT(*) FROM items WHERE judged_at >= ?", (day_start,))
    writes_today = one("SELECT COUNT(*) FROM items WHERE article_at >= ?", (day_start,))
    budget_usd = float(cfg.general.get("max_cost_usd_per_day", 2.40))
    budget_cents = budget_usd * 100
    judge_cap = int(cfg.general.get("max_judges_per_day", 1000))
    write_cap = int(cfg.general.get("max_writes_per_day", 100))
    call_first = one("SELECT MIN(at) FROM calls")
    ledger_on = call_first is not None

    # ---------- 阶段明细 ----------
    def stage_agg(since):
        agg = {}
        for r in q("SELECT purpose, COUNT(*) n, COALESCE(SUM(tokens_in),0) tin, "
                   "COALESCE(SUM(tokens_out),0) tout, COALESCE(SUM(cents),0) c, "
                   "SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END) bad FROM calls "
                   "WHERE at >= ? GROUP BY purpose", (since,)):
            name = _stage_name(r["purpose"])
            a = agg.setdefault(name, {"n": 0, "tin": 0, "tout": 0, "c": 0.0, "bad": 0})
            a["n"] += r["n"]
            a["tin"] += r["tin"] or 0
            a["tout"] += r["tout"] or 0
            a["c"] += r["c"] or 0
            a["bad"] += r["bad"] or 0
        return agg

    st_today = stage_agg(day_start)
    st_24h = stage_agg(cut24)
    tot_today = sum(a["c"] for a in st_today.values())
    tot_24h = sum(a["c"] for a in st_24h.values())

    # ---------- 24h 条目聚合 ----------
    items24 = q("SELECT id, source, domain, track, score, status, article, article_at, "
                "cost_cents, judge_attempts, event_id FROM items WHERE first_seen_at >= ?",
                (cut24,))
    judge_by_item = {r["item_id"]: r["c"] for r in q(
        "SELECT item_id, SUM(cents) c FROM calls WHERE at >= ? AND purpose LIKE 'judge%' "
        "AND item_id IS NOT NULL GROUP BY item_id", (cut24,))}
    write_by_item = {r["item_id"]: r["c"] for r in q(
        "SELECT item_id, SUM(cents) c FROM calls WHERE at >= ? AND "
        "(purpose LIKE 'write.%' OR purpose LIKE 'rewrite.%') AND item_id IS NOT NULL "
        "GROUP BY item_id", (cut24,))}
    calls_by_item = {r["item_id"]: (r["c"], r["n"]) for r in q(
        "SELECT item_id, SUM(cents) c, COUNT(*) n FROM calls WHERE at >= ? "
        "AND item_id IS NOT NULL GROUP BY item_id", (cut24,))}
    # 明细上线前的开销：按条目归集（无全文的条目算判分，有全文的算写稿，后者含该条的判分）。
    hist_judge = sum((it["cost_cents"] or 0.0) for it in items24
                     if it["score"] is not None and not it["article"]
                     and it["id"] not in calls_by_item)
    hist_write = sum((it["cost_cents"] or 0.0) for it in items24
                     if it["article"] and it["id"] not in calls_by_item)
    # 重判走的是「窗口外的老条目」，条目归集看不到它，从 runs 的 stats 认。
    rescore_cents_24h = one("SELECT COALESCE(SUM(cost_cents),0) FROM runs WHERE started_at >= ? "
                            "AND stats_json LIKE '%rescored%'", (cut24,))
    hist_unattr = max(cost_24h - tot_24h - hist_judge - hist_write - rescore_cents_24h, 0.0)
    hist_note = ""
    if hist_judge or hist_write or rescore_cents_24h:
        hist_note = (f"明细上线前的钱另按条目归集（估算）：判分 {yuan(hist_judge)}（无全文的条目）、"
                     f"写稿 {yuan(hist_write)}（有全文的条目，含该条判分）、"
                     f"重判 {yuan(rescore_cents_24h)}（凌晨那批 201 条，条目在窗口外）、"
                     f"未归集 {yuan(hist_unattr)}（窗口外条目的判分、视频画面、导语）。")
    hist_html = f'<p class="note">{esc(hist_note)}</p>' if hist_note else ""

    src = {}
    for it in items24:
        key = it["source"]
        s = src.setdefault(key, {"n": 0, "scored": 0, "board": 0, "ge7": 0, "ge8": 0,
                                 "written": 0, "jc": 0.0, "wc": 0.0, "waste": 0.0,
                                 "waste_n": 0, "chars": 0, "ic": 0.0})
        s["n"] += 1
        s["ic"] += it["cost_cents"] or 0.0
        score = it["score"]
        jc = judge_by_item.get(it["id"], 0.0) or 0.0
        if score is not None:
            s["scored"] += 1
            s["jc"] += jc
            if float(score) >= cfg.board_threshold(key):
                s["board"] += 1
            else:
                s["waste_n"] += 1
                s["waste"] += jc
            if float(score) >= 7:
                s["ge7"] += 1
            if float(score) >= 8:
                s["ge8"] += 1
        if it["article"]:
            s["written"] += 1
            s["wc"] += write_by_item.get(it["id"], 0.0) or 0.0
            s["chars"] += len(it["article"] or "")

    # 配置里有、24h 没抓到的源也列出来（空行），便于看停摆。
    for s in cfg.sources:
        src.setdefault(s["name"], {"n": 0, "scored": 0, "board": 0, "ge7": 0, "ge8": 0,
                                   "written": 0, "jc": 0.0, "wc": 0.0, "waste": 0.0,
                                   "waste_n": 0, "chars": 0, "ic": 0.0})
    caps = {s["name"]: (s.get("max_items_per_day") or s.get("max_items") or "")
            for s in cfg.sources}
    src_list = sorted(src.items(), key=lambda kv: -(kv[1]["ic"] + kv[1]["jc"] + kv[1]["wc"]))
    src_total = {k: sum(v[k] for _, v in src_list) for k in
                 ("n", "scored", "board", "ge7", "ge8", "written", "jc", "wc", "waste", "ic")}
    src_total["chars"] = sum(v["chars"] for _, v in src_list)

    # ---------- 单位成本 ----------
    board_events = len({it["event_id"] for it in items24
                        if it["event_id"] and it["score"] is not None
                        and not it["source"].startswith(("GitHub", "npm"))
                        and float(it["score"]) >= cfg.board_threshold(it["source"])})
    judge_calls_24h = sum(a["n"] for k, a in st_24h.items() if k in ("判分", "判分·重试"))
    write_calls_24h = sum(a["n"] for k, a in st_24h.items()
                          if k.startswith("写稿") or k == "事件改写")
    write_cost_24h = sum(a["c"] for k, a in st_24h.items() if k.startswith("写稿"))
    judge_cost_24h = sum(a["c"] for k, a in st_24h.items() if k in ("判分", "判分·重试"))
    judge_tin = sum(a["tin"] for k, a in st_24h.items() if k in ("判分", "判分·重试"))
    judge_tout = sum(a["tout"] for k, a in st_24h.items() if k in ("判分", "判分·重试"))
    write_tin = sum(a["tin"] for k, a in st_24h.items()
                    if k.startswith("写稿") or k == "事件改写")
    write_tout = sum(a["tout"] for k, a in st_24h.items()
                     if k.startswith("写稿") or k == "事件改写")
    judged_24h = sum(1 for it in items24 if it["score"] is not None)
    arts_24h = sum(1 for it in items24 if it["article"])
    arts_with_calls = sum(1 for it in items24 if it["article"] and it["id"] in write_by_item)
    chars_24h = sum(len(it["article"] or "") for it in items24 if it["article"])
    runs_24h = one("SELECT COUNT(*) FROM runs WHERE started_at >= ?", (cut24,)) or 0
    # 判分/写稿单价把「历史归集」也算进来，否则上线首日全是 0。
    judge_all = judge_cost_24h + hist_judge
    write_all = write_cost_24h + hist_write
    def money_or_dash(cents):
        return yuan(cents, 3) if cents is not None else "—"

    unit = [
        ("每条抓取", "—", "抓取/正文抽取只走网络，不调模型（成本 0）"),
        ("每条判分", money_or_dash(judge_all / judged_24h if judged_24h else None),
         f"判分总成本 ÷ {judged_24h} 条已判（含历史归集）"),
        ("每次判分调用", money_or_dash(judge_cost_24h / judge_calls_24h if judge_calls_24h else None),
         f"24h 共 {judge_calls_24h} 次明细调用"),
        ("每次判分 token", (f"{judge_tin // judge_calls_24h:,} in / {judge_tout // judge_calls_24h:,} out"
                        if judge_calls_24h else "—"),
         "均值；输入主要是正文加候选事件"),
        ("每篇稿", money_or_dash(write_all / arts_24h if arts_24h else None),
         f"含初稿/重写/核对/修正/去 AI 味，24h {arts_24h} 篇"),
        ("每篇稿调用", (f"{write_calls_24h / arts_with_calls:.1f} 次" if arts_with_calls else "—"),
         f"仅 {arts_with_calls} 篇有明细"),
        ("每篇稿 token", (f"{write_tin // arts_with_calls:,} in / {write_tout // arts_with_calls:,} out"
                         if arts_with_calls else "—"), "仅统计有明细的稿"),
        ("每千字", money_or_dash(write_all / (chars_24h / 1000) if chars_24h else None),
         f"24h 正文 {chars_24h:,} 字"),
        ("每条进版面", money_or_dash(cost_24h / board_events if board_events else None),
         f"24h 总成本 ÷ {board_events} 个版面事件"),
        ("每条 ≥7", money_or_dash(cost_24h / src_total["ge7"] if src_total["ge7"] else None),
         f"24h ≥7 分 {src_total['ge7']} 条"),
        ("每条 ≥8", money_or_dash(cost_24h / src_total["ge8"] if src_total["ge8"] else None),
         f"24h ≥8 分 {src_total['ge8']} 条"),
        ("每轮", money_or_dash(cost_24h / runs_24h if runs_24h else None), f"24h {runs_24h} 轮"),
    ]

    # ---------- 今日预算与推算 ----------
    used_pct = cost_today / budget_cents * 100 if budget_cents else 0
    # 一次性开销（重判）从 runs 的 stats 认，calls 明细上线前也能算。
    oneoff_today = one("SELECT COALESCE(SUM(cost_cents),0) FROM runs WHERE started_at >= ? "
                       "AND stats_json LIKE '%rescored%'", (day_start,))
    normal_today = max(cost_today - oneoff_today, 0.0)
    projected = normal_today / hours_done * 24 + oneoff_today

    # ---------- 今日按小时 ----------
    runs_h = {r["h"]: r for r in q(
        "SELECT substr(started_at,12,2) h, COUNT(*) n, COALESCE(SUM(cost_cents),0) c, "
        "COALESCE(SUM(tokens_in),0) tin, COALESCE(SUM(tokens_out),0) tout "
        "FROM runs WHERE started_at >= ? GROUP BY h", (day_start,))}
    judges_h = {r["h"]: r["n"] for r in q(
        "SELECT substr(judged_at,12,2) h, COUNT(*) n FROM items "
        "WHERE judged_at >= ? GROUP BY h", (day_start,))}
    writes_h = {r["h"]: r["n"] for r in q(
        "SELECT substr(article_at,12,2) h, COUNT(*) n FROM items "
        "WHERE article_at >= ? GROUP BY h", (day_start,))}
    hour_rows = []
    acc = 0.0
    for h in range(24):
        key = f"{h:02d}"
        r = runs_h.get(key)
        c = (r["c"] if r else 0.0) or 0.0
        acc += c
        weekday = now_dt.weekday() < 5
        is_peak = weekday and (9 <= h < 12 or 14 <= h < 18)
        offpeak = "" if is_peak else "谷"
        cells = (f"<td class='mono'>{key}:00</td>"
                 f"<td class='num'>{num((r['n'] if r else 0) or 0)}</td>"
                 f"<td class='num'>{num(judges_h.get(key, 0))}</td>"
                 f"<td class='num'>{num(writes_h.get(key, 0))}</td>"
                 f"<td class='num mono'>{num((r['tin'] if r else 0) or 0)}</td>"
                 f"<td class='num mono'>{num((r['tout'] if r else 0) or 0)}</td>"
                 f"<td class='num'>{yuan(c, 2)}</td>"
                 f"<td class='num'>{yuan(acc, 2)}</td>"
                 f"<td class='num'>{offpeak}</td>")
        cls = " class='off'" if not r else ""
        hour_rows.append(f"<tr{cls}>{cells}</tr>")
    hour_table = ("<div class='scroll'><table><thead><tr><th>时段</th><th>轮</th>"
                  "<th>判分</th><th>写稿</th><th>token in</th><th>token out</th>"
                  "<th>成本</th><th>累计</th><th>价</th></tr></thead><tbody>"
                  + "".join(hour_rows) + "</tbody></table></div>")

    # ---------- 按日 ----------
    day_rows = []
    days = q("SELECT substr(started_at,1,10) d, COUNT(*) n, COALESCE(SUM(cost_cents),0) c, "
             "COALESCE(SUM(tokens_in),0) tin, COALESCE(SUM(tokens_out),0) tout "
             "FROM runs GROUP BY d ORDER BY d DESC LIMIT 14")
    calls_d = {r["d"]: r for r in q(
        "SELECT substr(at,1,10) d, COUNT(*) n, COALESCE(SUM(cents),0) c FROM calls "
        "GROUP BY d")}
    judged_d = {r["d"]: r["n"] for r in q(
        "SELECT substr(judged_at,1,10) d, COUNT(*) n FROM items WHERE judged_at IS NOT NULL "
        "GROUP BY d")}
    written_d = {r["d"]: r["n"] for r in q(
        "SELECT substr(article_at,1,10) d, COUNT(*) n FROM items WHERE article_at IS NOT NULL "
        "GROUP BY d")}
    for r in days:
        d = r["d"]
        c = calls_d.get(d)
        day_rows.append(
            f"<tr><td class='mono'>{esc(d)}</td><td class='num'>{num(r['n'])}</td>"
            f"<td class='num'>{num(judged_d.get(d, 0))}</td>"
            f"<td class='num'>{num(written_d.get(d, 0))}</td>"
            f"<td class='num mono'>{num(r['tin'])}</td>"
            f"<td class='num mono'>{num(r['tout'])}</td>"
            f"<td class='num'><b>{yuan(r['c'], 2)}</b></td>"
            f"<td class='num'>{yuan(c['c'], 2) if c else '—'}</td></tr>")
    day_table = ("<div class='scroll'><table><thead><tr><th>日期</th><th>轮</th><th>判分</th>"
                 "<th>写稿</th><th>token in</th><th>token out</th><th>成本（runs）</th>"
                 "<th>明细合计（calls）</th></tr></thead><tbody>" + "".join(day_rows)
                 + "</tbody></table></div>")

    # ---------- 按源 ----------
    src_rows = []
    for name, s in src_list:
        per_board = s["ic"] / s["board"] if s["board"] else None
        hit = (s["board"] / s["scored"] * 100) if s["scored"] else 0
        src_rows.append(
            f"<tr><td>{esc(name)}</td><td class='num'>{num(s['n'])}</td>"
            f"<td class='num'>{num(s['scored'])}</td>"
            f"<td class='num'>{num(s['board'])}</td><td class='num'>{num(s['ge7'])}</td>"
            f"<td class='num'>{num(s['ge8'])}</td><td class='num'>{num(s['written'])}</td>"
            f"<td class='num'>{hit:.0f}%</td>"
            f"<td class='num'><b>{yuan(s['ic'], 3)}</b></td>"
            f"<td class='num'>{yuan(s['jc'], 3)}</td>"
            f"<td class='num'>{yuan(s['wc'], 3)}</td>"
            f"<td class='num'>{yuan(per_board, 2) if per_board is not None else '—'}</td>"
            f"<td class='num'>{yuan(s['waste'], 3)}<span class='note'>/{s['waste_n']}</span></td>"
            f"<td class='num'>{esc(caps.get(name, ''))}</td></tr>")
    totals = src_total
    src_rows.append(
        f"<tr class='sum'><td>合计</td><td class='num'>{num(totals['n'])}</td>"
        f"<td class='num'>{num(totals['scored'])}</td><td class='num'>{num(totals['board'])}</td>"
        f"<td class='num'>{num(totals['ge7'])}</td><td class='num'>{num(totals['ge8'])}</td>"
        f"<td class='num'>{num(totals['written'])}</td>"
        f"<td class='num'>{(totals['board'] / totals['scored'] * 100) if totals['scored'] else 0:.0f}%</td>"
        f"<td class='num'>{yuan(totals['ic'], 3)}</td>"
        f"<td class='num'>{yuan(totals['jc'], 3)}</td>"
        f"<td class='num'>{yuan(totals['wc'], 3)}</td><td class='num'>—</td>"
        f"<td class='num'>{yuan(totals['waste'], 3)}</td><td class='num'>—</td></tr>")
    src_table = ("<div class='scroll'><table><thead><tr><th>源</th><th>抓取</th><th>判分</th>"
                 "<th>进版面</th><th>≥7</th><th>≥8</th><th>写稿</th><th>命中率</th>"
                 "<th>条目¥</th><th>判分¥</th><th>写稿¥</th><th>每条版面¥</th>"
                 "<th>白判¥/条</th><th>限额</th></tr></thead><tbody>"
                 + "".join(src_rows) + "</tbody></table></div>")

    # ---------- 分数段 ----------
    bands = [("9–10", 9, 99), ("8", 8, 8.99), ("7", 7, 7.99), ("6", 6, 6.99),
             ("0–5", 0, 5.99), ("未判", None, None)]
    band_rows = []
    band_total_cents = sum((it["cost_cents"] or 0.0) for it in items24) or 1.0
    for label, lo, hi in bands:
        if lo is None:
            sel = [it for it in items24 if it["score"] is None]
        else:
            sel = [it for it in items24 if it["score"] is not None and lo <= float(it["score"]) <= hi]
        n = len(sel)
        ic = sum((it["cost_cents"] or 0.0) for it in sel)
        jc = sum(judge_by_item.get(it["id"], 0.0) or 0.0 for it in sel)
        band_rows.append(
            f"<tr><td>{label}</td><td class='num'>{num(n)}</td>"
            f"<td class='num'>{yuan(ic, 3)}</td>"
            f"<td class='num'>{yuan(ic / n, 3) if n else '—'}</td>"
            f"<td class='num'>{yuan(jc, 3)}</td>"
            f"<td class='num'>{ic / band_total_cents * 100:.0f}%</td></tr>")
    band_table = ("<div class='scroll'><table><thead><tr><th>分数段</th><th>条目</th>"
                  "<th>条目成本</th><th>每条</th><th>其中判分（明细）</th>"
                  "<th>占条目成本</th></tr></thead><tbody>"
                  + "".join(band_rows) + "</tbody></table></div>")

    # ---------- 最近稿件 ----------
    arts = q("SELECT id, title, source, score, length(article) chars, article_at, cost_cents "
             "FROM items WHERE article_at >= ? ORDER BY article_at DESC LIMIT 20", (cut24,))
    art_rows = []
    for r in arts:
        cc = calls_by_item.get(r["id"])
        cents = cc[0] if cc else None
        ncall = cc[1] if cc else 0
        shown = cents if cents is not None else (r["cost_cents"] or 0.0)
        mark = "" if cents is not None else " <span class='note'>≈</span>"
        per1k = shown / (r["chars"] / 1000) if r["chars"] else None
        score_txt = f"{r['score']:g}" if r["score"] is not None else "—"
        art_rows.append(
            f"<tr><td class='mono'>{esc((r['article_at'] or '')[5:16].replace('T', ' '))}</td>"
            f"<td>{esc((r['title'] or '')[:46])}</td><td>{esc(r['source'])}</td>"
            f"<td class='num'>{score_txt}</td><td class='num'>{num(r['chars'])}</td>"
            f"<td class='num'>{yuan(shown, 3)}{mark}</td>"
            f"<td class='num'>{yuan(per1k, 3) if per1k is not None else '—'}</td>"
            f"<td class='num'>{num(ncall) if ncall else '—'}</td></tr>")
    art_table = ("<div class='scroll'><table><thead><tr><th>时间</th><th>标题</th><th>源</th>"
                 "<th>分</th><th>字数</th><th>条目¥</th><th>¥/千字</th><th>调用</th>"
                 "</tr></thead><tbody>" + ("".join(art_rows) or
                 "<tr><td colspan='8'>24h 内还没有稿件</td></tr>") + "</tbody></table></div>")

    # ---------- 最近轮次 ----------
    runs = q("SELECT * FROM runs ORDER BY id DESC LIMIT 15")
    run_rows = []
    for r in runs:
        try:
            stats = json.loads(r["stats_json"] or "{}")
        except json.JSONDecodeError:
            stats = {}
        c = r["cost_cents"] or 0.0
        tag = ""
        if stats.get("rescored") is not None:
            tag = "重判"
        elif stats.get("written") == 0 and stats.get("judged") == 0 and c > 0.01:
            tag = "异常"
        elif c >= 8.0:
            tag = "一次性"
        started = r["started_at"] or ""
        hm = started[11:16] if len(started) > 16 else ""
        date = started[5:10]
        run_rows.append(
            f"<tr><td class='mono'>{esc(date)} {esc(hm)}</td>"
            f"<td class='num'>{stats.get('duration_s', '—')}s</td>"
            f"<td class='num'>{num(stats.get('judged', 0) or 0)}</td>"
            f"<td class='num'>{num(stats.get('written', 0) or 0)}</td>"
            f"<td class='num mono'>{num(r['tokens_in'] or 0)}</td>"
            f"<td class='num mono'>{num(r['tokens_out'] or 0)}</td>"
            f"<td class='num'>{yuan(c, 3)}</td>"
            f"<td>{tag}</td></tr>")
    run_table = ("<div class='scroll'><table><thead><tr><th>开始</th><th>耗时</th>"
                 "<th>判分</th><th>写稿</th><th>token in</th><th>token out</th>"
                 "<th>成本</th><th>标记</th></tr></thead><tbody>"
                 + ("".join(run_rows) or "<tr><td colspan='8'>还没有运行记录</td></tr>")
                 + "</tbody></table></div>")

    # ---------- 领域 / 赛道 ----------
    def group_stats(key, label):
        out = {}
        for it in items24:
            raw = it[key] or "—"
            k = label.get(raw, raw)
            a = out.setdefault(k, {"n": 0, "board": 0, "written": 0, "c": 0.0})
            a["n"] += 1
            a["c"] += it["cost_cents"] or 0.0
            if it["score"] is not None and float(it["score"]) >= cfg.board_threshold(it["source"]):
                a["board"] += 1
            if it["article"]:
                a["written"] += 1
        return sorted(out.items(), key=lambda kv: -kv[1]["c"])

    def mini_table(rows, head):
        body = "".join(
            f"<tr><td>{esc(k)}</td><td class='num'>{num(v['n'])}</td>"
            f"<td class='num'>{num(v['board'])}</td><td class='num'>{num(v['written'])}</td>"
            f"<td class='num'>{yuan(v['c'], 3)}</td></tr>" for k, v in rows)
        return (f"<div class='scroll'><table><thead><tr><th>{head}</th><th>条目</th>"
                f"<th>进版面</th><th>写稿</th><th>条目¥</th></tr></thead><tbody>{body}"
                f"</tbody></table></div>")
    group_html = (
        f"<div class='cols'><div><h3>按领域</h3>{mini_table(group_stats('domain', {}), '领域')}</div>"
        f"<div><h3>按赛道</h3>{mini_table(group_stats('track', {**TRACK_LABEL, '—': '未标'}), '赛道')}</div></div>")

    # ---------- 门槛模拟 ----------
    est_write_cents = (write_cost_24h / arts_24h) if (arts_24h and write_cost_24h) else 1.85
    n7 = sum(1 for it in items24 if it["article"] and it["score"] is not None
             and 7 <= float(it["score"]) < 8)
    m6 = sum(1 for it in items24 if it["score"] is not None
             and 6 <= float(it["score"]) < 7 and cfg.board_threshold(it["source"]) <= 6)
    save7 = n7 * est_write_cents
    sim_rows = [
        ("现状：版面 ≥6（政经/论文按各自门槛），写稿 ≥7", src_total["board"], arts_24h,
         cost_24h, ""),
        ("写稿门槛 7 → 8", src_total["board"], arts_24h - n7, cost_24h - save7,
         f"少写 {n7} 篇，省 {yuan(save7)}（按 {yuan(est_write_cents, 3)}/篇估）"),
        ("版面门槛 6 → 7", src_total["board"] - m6, arts_24h, cost_24h,
         f"少 {m6} 条版面；成本不变（判分已花，写稿门槛未动）"),
        ("两者同时", src_total["board"] - m6, arts_24h - n7, cost_24h - save7,
         f"少 {m6} 条版面、{n7} 篇稿；省 {yuan(save7)}"),
    ]
    sim_table = ("<div class='scroll'><table><thead><tr><th>情景（近 24 小时回放）</th>"
                 "<th>版面条目</th><th>稿件</th><th>成本</th><th>说明</th></tr></thead><tbody>"
                 + "".join(
                     f"<tr><td>{esc(a)}</td><td class='num'>{num(b)}</td><td class='num'>{num(c)}</td>"
                     f"<td class='num'>{yuan(d, 2)}</td><td class='note'>{esc(e)}</td></tr>"
                     for a, b, c, d, e in sim_rows)
                 + "</tbody></table></div>")

    # ---------- 阶段表 ----------
    stage_rows = []
    keys = [k for k in STAGE_ORDER if k in st_today or k in st_24h]
    for k in keys:
        a = st_today.get(k, {"n": 0, "tin": 0, "tout": 0, "c": 0.0, "bad": 0})
        b = st_24h.get(k, {"n": 0, "tin": 0, "tout": 0, "c": 0.0, "bad": 0})
        stage_rows.append(
            f"<tr><td>{esc(k)}</td>"
            f"<td class='num'>{num(a['n'])}</td><td class='num'>{yuan(a['c'], 3)}</td>"
            f"<td class='num'>{pct(a['c'], tot_today)}</td>"
            f"<td class='num'>{num(b['n'])}</td><td class='num'>{yuan(b['c'], 3)}</td>"
            f"<td class='num'>{pct(b['c'], tot_24h)}</td>"
            f"<td class='num'>{yuan(b['c'] / b['n'], 4) if b['n'] else '—'}</td>"
            f"<td class='num'>{num(b['bad'])}</td></tr>")
    stage_rows.append(
        f"<tr class='sum'><td>合计</td><td class='num'>{num(sum(a['n'] for a in st_today.values()))}</td>"
        f"<td class='num'>{yuan(tot_today, 3)}</td><td class='num'>100%</td>"
        f"<td class='num'>{num(sum(a['n'] for a in st_24h.values()))}</td>"
        f"<td class='num'>{yuan(tot_24h, 3)}</td><td class='num'>100%</td>"
        f"<td class='num'>—</td><td class='num'>—</td></tr>")
    stage_table = ("<div class='scroll'><table><thead><tr><th>阶段</th>"
                   "<th>今日调用</th><th>今日¥</th><th>占比</th><th>24h调用</th><th>24h¥</th>"
                   "<th>占比</th><th>单次¥</th><th>失败</th></tr></thead><tbody>"
                   + "".join(stage_rows) + "</tbody></table></div>")

    # ---------- 钱花在哪：堆叠条 ----------
    def seg(kind):
        if kind == "写稿":
            return sum(a["c"] for k, a in st_24h.items() if k.startswith("写稿"))
        if kind == "判分":
            return sum(a["c"] for k, a in st_24h.items() if k in ("判分", "判分·重试"))
        if kind == "重判（一次性）":
            return st_24h.get("重判（一次性）", {}).get("c", 0.0)
        return sum(a["c"] for k, a in st_24h.items()
                   if k not in ("判分", "判分·重试", "重判（一次性）") and not k.startswith("写稿"))

    split_parts = [("判分", seg("判分"), "#a8322a"), ("写稿", seg("写稿"), "#2f6b45"),
                   ("重判（一次性）", max(seg("重判（一次性）"), rescore_cents_24h), "#6b6b6b"),
                   ("其他", seg("其他"), "#9a6a12")]
    # 明细上线前的钱按条目归集，单列两段；剩下归不到的再列「未归集」，让堆叠条与 runs 对得上。
    if hist_judge > 0.5:
        split_parts.append(("判分（历史归集）", hist_judge, "#d98b84"))
    if hist_write > 0.5:
        split_parts.append(("写稿（历史归集）", hist_write, "#8fbfa6"))
    no_detail = max(cost_24h - sum(p[1] for p in split_parts), 0.0)
    if no_detail > 0.5:
        split_parts.append(("未归集（窗口外条目/视频/导语）", no_detail, "#b3ada2"))
    bar_total = max(sum(p[1] for p in split_parts), cost_24h, 1.0)
    bar_labels = {"判分": "判分", "写稿": "写稿", "重判（一次性）": "重判",
                  "其他": "其他", "判分（历史归集）": "判分*", "写稿（历史归集）": "写稿*",
                  "未归集（窗口外条目/视频/导语）": "未归集"}
    split_bar = "".join(
        f"<span style='width:{v / bar_total * 100:.2f}%;background:{color}' title='{name} {yuan(v)}'>"
        f"{bar_labels.get(name, '') if v / bar_total > 0.08 else ''}</span>"
        for name, v, color in split_parts if v > 0)
    legend = "".join(
        f"<span><i style='background:{color}'></i>{esc(name)} {yuan(v, 2)}"
        f"（{pct(v, bar_total)}）</span>"
        for name, v, color in split_parts if v > 0)

    # ---------- KPI ----------
    kpis = f"""<div class="kpis">
<div class="kpi"><b>{yuan(cost_today)}</b><span>今日（{runs_today} 轮）· 剔一次性 {yuan(normal_today)}</span></div>
<div class="kpi"><b>{yuan(cost_yday)}</b><span>昨日全天（{runs_yday} 轮）· 同期 {yuan(cost_yday_same)}</span></div>
<div class="kpi"><b>{yuan(cost_24h)}</b><span>近 24 小时</span></div>
<div class="kpi"><b>{yuan(cost_7d / max(days_7d, 1))}</b><span>近 7 天日均（有数据 {days_7d} 天）</span></div>
<div class="kpi"><b>{used_pct:.0f}%</b><span>今日预算 ¥{budget_cents / 100 * rate:.2f}（已用 {yuan(cost_today)}）</span></div>
<div class="kpi"><b>{judges_today}<small> / {judge_cap}</small></b><span>今日判分 / 上限（含重判）</span></div>
<div class="kpi"><b>{writes_today}<small> / {write_cap}</small></b><span>今日写稿 / 上限</span></div>
<div class="kpi"><b>{yuan(projected)}</b><span>按今日均速推算全天</span></div>
</div>"""

    # ---------- 单位经济 ----------
    unit_rows = []
    for name, shown, hint in unit:
        unit_rows.append(
            f"<tr><td>{name}</td><td class='num'><b>{esc(shown)}</b></td>"
            f"<td class='note'>{esc(hint)}</td></tr>")
    unit_table = ("<div class='scroll'><table><thead><tr><th>指标</th><th>24h</th>"
                  "<th>口径</th></tr></thead><tbody>" + "".join(unit_rows)
                  + "</tbody></table></div>")

    body = f"""<header class="masthead"><div class="brand">{esc(_paper_name(cfg))}<small>成本</small></div>
<div class="stamp"><b>{now_dt.strftime('%Y-%m-%d %H:%M')}</b><br>
<a href="index.html">← 回版面</a> · <a href="health.html">源健康</a> · <a href="up.html">UP 区</a></div></header>
{kpis}
<div class="panel"><h2>钱花在哪（近 24 小时）</h2>
<div class="split">{split_bar}</div>
<div class="legend">{legend}</div>
<p class="note">明细来自每次模型调用的落库记录（calls 表）{('，从 ' + esc(call_first[:16].replace('T', ' ')) + ' 起') if ledger_on else '（尚未开始记录）'}。
判分按“抓到的每条”收费，与上不上版面无关；写稿只在达到写稿门槛时发生。</p>
{stage_table}
<p class="note">对账：今日 runs 记 {yuan(cost_today, 2)}，calls 明细合计 {yuan(tot_today, 2)}，差 {yuan(cost_today - tot_today, 2)}——
差额来自明细上线前花掉的钱，或没有条目归属的调用。</p>
{hist_html}</div>
<div class="panel"><h2>单位成本</h2>{unit_table}
<p class="note">判分/写稿单价把「历史归集」也算进来（上线首日不然全是 0）；「每次调用 / token」只统计明细上线后的调用。
总量与每轮成本看 runs（权威）。</p></div>
<div class="panel"><h2>今日按小时</h2>{hour_table}
<p class="note">「价」列：峰时＝工作日 09–12、14–18（北京时间），其余时段与周末按谷时半价。
本页成本已按调用时刻的峰谷与缓存命中折算（命中输入 $0.006/M，未命中 $0.30/M）。</p></div>
<div class="panel"><h2>按日</h2>{day_table}
<p class="note">成本取 runs 表（每轮实测 token 折算，权威）；「明细合计」取 calls 表，用来核对拆账是否漏记，两者应接近。
历史日期没有 calls 明细是因为逐调用记账从今天才开始，不是没花钱。</p></div>
<div class="panel"><h2>按源（近 24 小时）</h2>{src_table}
<p class="note">「白判」＝判了但没达到该源进版面门槛的成本（含条目数）。命中率＝进版面 ÷ 已判。写稿¥含事件改写。
条目¥ 是条目累计（全量）；判分¥/写稿¥ 只统计明细上线之后的调用，24h 窗口跨过起点时会偏低，排序与每条版面¥按条目¥。</p></div>
<div class="panel"><h2>判分花在哪个分数段（近 24 小时）</h2>{band_table}
<p class="note">条目成本＝该条目累计模型花费；对 ≥ 写稿门槛的分数段含写稿成本，0–5 分那段基本就是纯判分。</p></div>
<div class="panel"><h2>按领域与赛道（近 24 小时）</h2>{group_html}</div>
<div class="panel"><h2>门槛模拟（近 24 小时回放）</h2>{sim_table}
<p class="note">写稿每篇成本取近 24h 明细均值；没有明细时按 ¥0.13/篇估。判分成本不随写稿门槛变化——它按抓到的每条收，
所以「少写稿」省的是写稿那部分，不是判分那部分。</p></div>
<div class="panel"><h2>最近稿件</h2>{art_table}
<p class="note">条目¥＝该条目下所有模型调用之和（判分＋写稿＋改写）；带 ≈ 的是明细上线前写的稿，用条目累计成本代。</p></div>
<div class="panel"><h2>最近 15 轮</h2>{run_table}
<p class="note">单轮成本突然到几美分以上，通常是批量重判/集中写稿，不是日常轮次。</p></div>
<div class="panel"><h2>口径</h2>
<p class="note">人民币按 1 美元 = {rate:g} 元折算；接口按美元计价：输入 ${cfg.llm_cfg.get('price_input_per_mtok', 0.3)}/1M
（命中缓存 ${cfg.llm_cfg.get('price_input_cache_hit_per_mtok', 0.006)}/1M）、output ${cfg.llm_cfg.get('price_output_per_mtok', 1.2)}/1M，谷时减半
（{esc(cfg.llm_cfg.get('price_note', ''))}）。
费用按调用记录与配置费率估算，请以服务商账单为准。
限额：日判分 {judge_cap}、日写稿 {write_cap}、日成本 ${budget_usd:.2f}（≈¥{budget_usd * rate:.2f}）。</p></div>"""
    return page(f"{_paper_name(cfg)} · 成本", body + SORT_JS, wide=True)




def _fmt_duration(seconds) -> str:
    try:
        s = int(seconds or 0)
    except (TypeError, ValueError):
        return ""
    if s <= 0:
        return ""
    return f"{s // 60}:{s % 60:02d}"


def _up_state(status: str, score) -> tuple[str, str]:
    """(label, css class) for the UP observation page."""
    if status == "new":
        return "待判", "st-unk"
    if status == "judge_failed":
        return "判分失败", "st-warn"
    if score is None:
        return "待判", "st-unk"
    if score >= 6:
        return "进版面", "st-ok"
    return "被拒", "st-bad"


def _up_card(row: sqlite3.Row, now_dt: datetime) -> str:
    score = row["score"]
    score_txt = f"{float(score):g}" if score is not None else "—"
    score_cls = ""
    if score is not None:
        score_cls = "s9" if score >= 9 else ("s6" if score < 7 else "")
    label, state_cls = _up_state(row["status"], score)
    when = row["first_seen_at"] or row["published_at"]
    dt = parse_iso(when)
    media = {}
    try:
        media = json.loads(row["media_json"] or "{}")
    except json.JSONDecodeError:
        media = {}
    duration = _fmt_duration(media.get("duration_s"))
    meta = [f'<span class="state {state_cls}">{label}</span>',
            f'<span class="dot">·</span><span>{esc(rel_time(dt, now_dt))}</span>']
    if duration:
        meta.append(f'<span class="dot">·</span><span class="mono">{duration}</span>')
    if media.get("kind"):
        meta.append(f'<span class="dot">·</span><span>{esc(media["kind"])}</span>')
    if media.get("transcript_chars"):
        meta.append(f'<span class="dot">·</span><span>转写 {int(media["transcript_chars"])} 字</span>')
    if media.get("frames"):
        meta.append(f'<span class="dot">·</span><span>画面 {int(media["frames"])} 帧</span>')
    lead = f'<p class="lead">{esc(row["lead"])}</p>' if row["lead"] else ""
    reason = (f'<p class="note">判分理由：{esc(row["reason"])}</p>'
              if row["reason"] else "")
    return f"""<article class="card">
<div class="score {score_cls}">{score_txt}</div>
<div><h3><a href="{esc(row["url"])}" target="_blank" rel="noopener">{esc(row["title"])}</a></h3>
<div class="meta">{"".join(meta)}</div>{lead}{reason}</div>
</article>"""


def render_up(conn: sqlite3.Connection, cfg: Config) -> tuple[str, int]:
    now_dt = now(cfg)
    days = int(cfg.general.get("up_page_days", 7))
    cut = iso(now_dt - timedelta(days=days))
    rows = conn.execute(
        "SELECT * FROM items WHERE source LIKE 'B站%' AND first_seen_at >= ? "
        "ORDER BY first_seen_at DESC",
        (cut,),
    ).fetchall()

    def up_name(source: str) -> str:
        """把 B站·X 与 B站动态·X 归到同一个 UP 名下（一个 UP 一栏）。"""
        for prefix in ("B站动态·", "B站·"):
            if source.startswith(prefix):
                return source[len(prefix):]
        return source

    grouped: dict[str, list] = {}
    for r in rows:
        grouped.setdefault(up_name(r["source"]), []).append(r)

    names = []
    for s in cfg.sources:
        if s.get("type") in ("bilibili", "bilibili_dynamic"):
            name = up_name(str(s["name"]))
            if name not in names:
                names.append(name)
    for source in grouped:
        if source not in names:
            names.append(source)

    groups = []
    for source in names:
        items = grouped.get(source, [])
        scores = [float(r["score"]) for r in items if r["score"] is not None]
        avg = f"{sum(scores) / len(scores):.1f}" if scores else "—"
        on_board = sum(1 for s in scores if s >= 6)
        groups.append((source, items, avg, on_board))

    sections = []
    for source, items, avg, on_board in groups:
        cards = "\n".join(_up_card(r, now_dt) for r in items)
        if not cards:
            cards = '<p class="empty">近 %d 天暂无</p>' % days
        sections.append(
            f'<section class="bucket"><h2>{esc(source)}'
            f'<span class="n">{len(items)} 条 · 进版面 {on_board} · 均分 {avg}</span></h2>'
            f"{cards}</section>"
        )
    if not sections:
        sections = ['<p class="empty">近 %d 天没有 B 站条目。</p>' % days]

    stamp = now_dt.strftime("%Y-%m-%d %H:%M")
    refresh = cfg.general.get("refresh_seconds", 600)
    head = f"""<header class="masthead">
<div class="brand">UP 区<small>B 站 · 近 {days} 天 · 评分观察</small></div>
<div class="stamp"><b>{stamp}</b> · {len(rows)} 条<br>
<span id="countdown">{refresh // 60}:00</span> 后刷新</div>
</header>
<nav class="toolbar"><a href="index.html">← 主版面</a><a href="plugins.html">插件副刊</a><a href="health.html">源健康</a><a href="cost.html">成本</a>
<span>这里不过 6 分门槛，分数与判分理由照原样显示</span></nav>"""
    footer = f"""<footer><span>生成 {stamp} · 每 {refresh // 60} 分钟一轮</span>
<span><a href="index.html">/</a> · <a href="plugins.html">/plugins</a> · <a href="health.html">/health</a> · <a href="cost.html">/cost</a></span></footer>
{_refresh_script(refresh)}"""
    body = head + "\n" + "\n".join(sections) + footer
    return page(f"{_paper_name(cfg)} · UP 区 · {stamp}", body, refresh), len(rows)

def render_all(conn: sqlite3.Connection, cfg: Config) -> dict:
    cfg.ensure_dirs()
    now_dt = now(cfg)
    news, plugins = split_events(collect_events(conn, cfg), cfg)
    (cfg.site_dir / "index.html").write_text(_board_page(news, plugins, now_dt, cfg), encoding="utf-8")
    (cfg.site_dir / "plugins.html").write_text(_plugins_page(news, plugins, now_dt, cfg), encoding="utf-8")
    up_html, up_count = render_up(conn, cfg)
    (cfg.site_dir / "up.html").write_text(up_html, encoding="utf-8")
    (cfg.site_dir / "health.html").write_text(render_health(conn, cfg), encoding="utf-8")
    (cfg.site_dir / "cost.html").write_text(render_cost(conn, cfg), encoding="utf-8")
    return {"events": len(news), "plugin_events": len(plugins), "up_items": up_count, "generated_at": iso(now_dt)}
