"""本机源管理。仅写入 app/sources.local.toml。"""
from __future__ import annotations

import hashlib
import json
import re
import socket
import sqlite3
import sys
import threading
import time
import tomllib
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "app" / "sources.toml"
TOML_PATH = ROOT / "app" / "sources.local.toml"
REPORT_DB = ROOT / "runtime" / "gazette.db"
HOST, PORT = "127.0.0.1", 4326

DOMAINS = ["AI 与科技", "LLM", "游戏", "经济学"]
TRACKS = ["event", "thought", "tool"]
TYPES = ["rss", "arxiv", "github_search", "npm_search", "bilibili",
         "bilibili_dynamic", "html_list", "local_inbox", "steam_new"]

_save_lock = threading.Lock()


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def load_text() -> tuple[str, bool]:
    """返回 (LF 文本, 原文件是否 CRLF)。"""
    raw = (TOML_PATH if TOML_PATH.exists() else DEFAULT_PATH).read_bytes()
    crlf = b"\r\n" in raw
    return raw.decode("utf-8").replace("\r\n", "\n"), crlf


def write_text(text: str, crlf: bool) -> bytes:
    data = (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")
    tmp = TOML_PATH.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(TOML_PATH)
    return data


def parse_sources(text: str) -> list[dict]:
    data = tomllib.loads(text)
    return list(data.get("sources") or [])


def _blocks(lines: list[str]) -> list[tuple[int, int]]:
    starts = [i for i, ln in enumerate(lines) if ln.strip() == "[[sources]]"]
    out = []
    for k, s in enumerate(starts):
        e = starts[k + 1] if k + 1 < len(starts) else len(lines)
        out.append((s, e))
    return out


def _name_of(lines, s: int, e: int) -> str | None:
    for i in range(s, e):
        if lines[i].strip().startswith("name"):
            return lines[i].split("=", 1)[1].strip().strip('"')
    return None


def set_enabled(text: str, name: str, enabled: bool) -> str:
    lines = text.splitlines(keepends=True)
    for s, e in _blocks(lines):
        if _name_of(lines, s, e) != name:
            continue
        for i in range(s, e):
            if re.match(r"\s*enabled\s*=", lines[i]):
                lines[i] = f"enabled = {'true' if enabled else 'false'}\n"
                return "".join(lines)
        # 没有 enabled 行：插在 name 行后面
        for i in range(s, e):
            if lines[i].strip().startswith("name"):
                lines.insert(i + 1, f"enabled = {'true' if enabled else 'false'}\n")
                return "".join(lines)
    raise ValueError(f"没有这个源：{name}")


def remove_block(text: str, name: str) -> str:
    lines = text.splitlines(keepends=True)
    for s, e in reversed(_blocks(lines)):
        if _name_of(lines, s, e) != name:
            continue
        while s > 0 and lines[s - 1].strip().startswith("#"):
            s -= 1
        del lines[s:e]
        return "".join(lines)
    raise ValueError(f"没有这个源：{name}")


def make_block(f: dict) -> str:
    def q(v: str) -> str:
        return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'

    t = f["type"]
    out = ["[[sources]]", f"name = {q(f['name'])}", f"track = {q(f.get('track') or 'event')}",
           f"type = {q(t)}"]
    if t in ("rss", "html_list", "steam_new"):
        out.append(f"url = {q(f.get('url', ''))}")
    if t == "arxiv":
        out.append("query = " + "'" + str(f.get("query", "")).replace("'", "\\'") + "'")
    if t == "github_search":
        out.append(f"query = {q(f.get('query', ''))}")
        out.append(f"min_stars = {int(f.get('min_stars') or 50)}")
    if t in ("bilibili", "bilibili_dynamic"):
        out.append(f"uid = {int(f.get('uid') or 0)}")
    if t == "npm_search":
        out.append(f"text = {q(f.get('text', ''))}")
    out.append(f"domain = {q(f.get('domain') or 'LLM')}")
    if f.get("max_items"):
        out.append(f"max_items = {int(f['max_items'])}")
    note = f.get("note") or f"{datetime.now():%Y-%m-%d} 源管理页添加"
    out.append(f"note = {q(note)}")
    return "\n".join(out) + "\n"


def validate(text: str) -> list[dict]:
    src = parse_sources(text)
    names = [s.get("name") for s in src]
    if len(names) != len(set(names)):
        dup = {n for n in names if names.count(n) > 1}
        raise ValueError("源名重复：" + "、".join(sorted(dup)))
    for s in src:
        for key in ("name", "type", "domain", "track"):
            if not s.get(key):
                raise ValueError(f"源 {s.get('name') or '?'} 缺字段 {key}")
        if s["type"] not in TYPES:
            raise ValueError(f"未知类型 {s['type']}（{s['name']}）")
    return src


# ---------------------------------------------------------------- stats
def load_stats() -> tuple[dict, str | None]:
    if not REPORT_DB.exists():
        return {}, None
    at = datetime.fromtimestamp(REPORT_DB.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    cut = (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")
    try:
        con = sqlite3.connect(REPORT_DB.as_uri() + "?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT source, COUNT(*) n, "
            "SUM(CASE WHEN status IN ('judged','written') THEN 1 ELSE 0 END) board, "
            "SUM(CASE WHEN score>=6 THEN 1 ELSE 0 END) ge6, "
            "COALESCE(SUM(cost_cents),0) cents "
            "FROM items WHERE first_seen_at>=? GROUP BY source", (cut,)).fetchall()
        con.close()
    except sqlite3.Error:
        return {}, at
    stats = {r["source"]: {"n": r["n"], "board": r["board"] or 0,
                           "ge6": r["ge6"] or 0, "cents": round(r["cents"], 2)}
             for r in rows}
    return stats, at


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 安静
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def valid_host(self):
        return self.headers.get("Host") == f"{HOST}:{self.server.server_port}"

    def do_GET(self):
        if not self.valid_host():
            return self.send_error(403)
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/state":
            raw = (TOML_PATH if TOML_PATH.exists() else DEFAULT_PATH).read_bytes()
            text = raw.decode("utf-8").replace("\r\n", "\n")
            stats, at = load_stats()
            src = parse_sources(text)
            self._json({"sources": src, "stats": stats, "stats_at": at,
                        "path": str(TOML_PATH), "md5": md5(raw)})
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if not self.valid_host() or self.headers.get("Origin") != f"http://{HOST}:{self.server.server_port}":
            return self.send_error(403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= 1048576:
                return self.send_error(413)
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("object required")
        except ValueError:
            return self._json({"ok": False, "message": "请求不是合法 JSON"}, 400)
        with _save_lock:
            return self.handle_action(body)

    def handle_action(self, body):
        if self.path == "/api/save":
            try:
                text, crlf = load_text()
                for op in body.get("ops") or []:
                    text = set_enabled(text, op["name"], bool(op["enabled"]))
                for name in body.get("dels") or []:
                    text = remove_block(text, name)
                for f in body.get("adds") or []:
                    text = text.rstrip("\n") + "\n\n" + make_block(f)
                validate(text)
                write_text(text, crlf)
            except (ValueError, TypeError, KeyError, OSError) as e:
                return self._json({"ok": False, "message": str(e)}, 400)
            return self._json({"ok": True, "message": "已保存到本地，下一轮生效"})
        if self.path == "/api/refresh":
            return self._json({"ok": True, "message": "已刷新本地统计"})
        self._json({"ok": False, "message": "unknown endpoint"}, 404)


def pick_port() -> int:
    for p in range(PORT, PORT + 8):
        with socket.socket() as s:
            try:
                s.bind((HOST, p))
                return p
            except OSError:
                continue
    return PORT


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>一人时报 · 源管理</title>
<style>
:root{--ink:#1d1d1f;--muted:#77736b;--line:#e6e2da;--soft:#f7f5f0;--card:#fff;--accent:#b4541e}
*{box-sizing:border-box}
body{margin:0;background:#faf9f6;color:var(--ink);font:14px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:28px 20px 80px}
h1{font-size:19px;margin:0 0 4px}
.sub{color:var(--muted);font-size:12.5px;margin-bottom:18px}
.bar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0 0 14px}
button{font:inherit;cursor:pointer;border:1px solid var(--line);background:#fff;border-radius:6px;padding:6px 12px}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
button:disabled{opacity:.5;cursor:default}
input,select{font:inherit;border:1px solid var(--line);border-radius:6px;padding:6px 8px;background:#fff}
input[type=search]{width:220px}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:8px;overflow:hidden}
th,td{padding:7px 9px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle;font-size:13px}
th{background:var(--soft);font-weight:600;white-space:nowrap;cursor:pointer;user-select:none}
th.no{cursor:default}
tr.off td{color:#a9a49a}
tr.off td:first-child{color:inherit}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#4b8b3b;margin-right:6px}
tr.off .dot{background:#bdb8ad}
.panel{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin:18px 0}
.panel h2{font-size:14px;margin:0 0 10px}
.grid{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.hint{color:var(--muted);font-size:12px}
#toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:#1d1d1f;color:#fff;
padding:9px 16px;border-radius:8px;font-size:13px;opacity:0;pointer-events:none;transition:opacity .2s}
#toast.on{opacity:.94}
.tag{font-size:11px;color:#7d766a;background:var(--soft);border-radius:3px;padding:0 5px}
a.del{color:#b4541e;text-decoration:none;font-size:11px;margin-left:4px;opacity:.7}
a.del:hover{opacity:1}
.dirty{color:#b4541e}
</style></head><body><div class="wrap">
<h1>源管理</h1>
<div class="sub" id="sub">读取中…</div>

<div class="bar">
  <input type="search" id="q" placeholder="搜名称 / 领域 / 类型">
  <label class="hint"><input type="checkbox" id="onlyon"> 只看启用</label>
  <span class="hint" id="count"></span>
  <span style="flex:1"></span>
  <button id="refresh">刷新统计</button>
  <button class="primary" id="save">保存到本地</button>
</div>

<table id="tbl"><thead><tr>
  <th class="no">开</th><th data-k="name">名称</th><th data-k="domain">领域</th><th data-k="track">赛道</th>
  <th data-k="type">类型</th><th data-k="n" class="num">24h 抓取</th><th data-k="board" class="num">进版面</th>
  <th data-k="ge6" class="num">≥6</th><th data-k="cents" class="num">成本/24h</th><th class="no">备注</th>
</tr></thead><tbody></tbody></table>

<div class="panel">
  <h2>新增源</h2>
  <div class="grid">
    <select id="atype"></select>
    <input id="aname" placeholder="名称，如 B站·某某" size="18">
    <select id="adomain"></select>
    <select id="atrack"></select>
    <span id="afields" class="grid"></span>
    <button id="add">加入清单</button>
  </div>
  <p class="hint" id="ahint" style="margin:8px 0 0">保存到 sources.local.toml，下一轮生效。</p>
</div>

<p class="hint">停用一个源不会立刻清掉它已经上版面的条目（24 小时自然过期）。保存后下一轮生效，不用重启服务。</p>
<div id="toast"></div>
</div>
<script>
var state={src:[],stats:{},statsAt:null,md5:null},edited={},dels=[],adds=[];
var FIELDS={rss:[['url','RSS 地址']],arxiv:[['query','arXiv 查询，如 cat:cs.CL AND abs:"agent"']],
 github_search:[['query','GitHub 查询'],['min_stars','最低星数','50']],
 npm_search:[['text','npm 关键词']],bilibili:[['uid','UP 主 uid']],
 bilibili_dynamic:[['uid','UP 主 uid']],html_list:[['url','栏目页地址']],
 local_inbox:[],steam_new:[['url','Feed 地址']]};
var TYPE_LABEL={rss:'RSS',arxiv:'arXiv',github_search:'GitHub 搜索',npm_search:'npm 搜索',
 bilibili:'B站 UP 视频',bilibili_dynamic:'B站 UP 动态',html_list:'栏目页',local_inbox:'本地投递',steam_new:'Steam 新品'};
function el(id){return document.getElementById(id)}
function toast(m){var t=el('toast');t.textContent=m;t.classList.add('on');setTimeout(function(){t.classList.remove('on')},2600)}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function isOn(s){var k='n:'+s.name;return k in edited?edited[k]:s.enabled!==false}
var sortKey=null,sortDir=1;
function valOf(s){var v=s[sortKey];if(v==null||v===''){v=(state.stats[s.name]||{})[sortKey]}
 return (typeof v==='number')?v:(v==null?'':String(v))}
function render(){
 var q=el('q').value.trim().toLowerCase(),onlyon=el('onlyon').checked;
 var rows=state.sources.filter(function(s){if(dels.indexOf(s.name)>=0)return false;
  if(onlyon&&!isOn(s))return false;
  if(!q)return true;return (s.name+' '+s.domain+' '+s.type).toLowerCase().indexOf(q)>=0});
 rows.sort(function(a,b){if(sortKey){var x=valOf(a),y=valOf(b);
  if(typeof x==='number'&&typeof y==='number')return (x-y)*sortDir;
  return String(x).localeCompare(String(y),'zh')*sortDir;}
  if(a.domain!==b.domain)return a.domain.localeCompare(b.domain,'zh');
  return a.name.localeCompare(b.name,'zh')});
 var tb=el('tbl').tBodies[0];tb.innerHTML='';
 rows.forEach(function(s){
  var st=state.stats[s.name]||{},on=isOn(s),tr=document.createElement('tr');
  if(!on)tr.className='off';
  tr.innerHTML='<td><input type="checkbox" '+(on?'checked':'')+'></td>'
   +'<td><span class="dot"></span>'+esc(s.name)+(s.note?'':'')+'</td>'
   +'<td>'+esc(s.domain)+'</td><td>'+esc(s.track)+'</td>'
   +'<td><span class="tag">'+esc(s.type)+'</span></td>'
   +'<td class="num">'+(st.n||0)+'</td><td class="num">'+(st.board||0)+'</td>'
   +'<td class="num">'+(st.ge6||0)+'</td><td class="num">'+(st.cents!=null?'¥'+(st.cents/100*7.2).toFixed(2):'—')+'</td>'
   +'<td class="hint">'+esc(s.note||'')+' <a href="#" class="del" title="从清单删除">删</a></td>';
  var del=tr.querySelector('.del');
  if(del)del.addEventListener('click',function(e){e.preventDefault();
   if(!confirm('从清单里删除「'+s.name+'」？保存后生效。'))return;
   dels.push(s.name);render();});
  tr.querySelector('input').addEventListener('change',function(e){
   edited['n:'+s.name]=e.target.checked;render();
  });
  tb.appendChild(tr);
 });
 el('count').textContent='共 '+state.sources.length+' 个源 · 启用 '+state.sources.filter(isOn).length
  +(dels.length?' · 待删 '+dels.length:'')
  +(Object.keys(edited).length||dels.length||adds.length?' · ':'')
  +(Object.keys(edited).length||dels.length||adds.length?'<span class="dirty">有未保存修改</span>':'');
}
document.querySelectorAll('#tbl thead th[data-k]').forEach(function(th){
 th.addEventListener('click',function(){var k=th.dataset.k;
  if(sortKey===k){sortDir=-sortDir}else{sortKey=k;sortDir=1}render();});});
function load(){
 fetch('/api/state').then(function(r){return r.json()}).then(function(d){
  state=d;el('sub').textContent='配置文件 '+d.path+' · 统计截至 '+(d.stats_at||'无数据');
  render();
 });
}
function fillSelect(id,arr,labels){var s=el(id);s.innerHTML=arr.map(function(v){
 return '<option value="'+esc(v)+'">'+esc(labels&&labels[v]||v)+'</option>'}).join('')}
fillSelect('atype',Object.keys(FIELDS),TYPE_LABEL);
fillSelect('adomain',['AI 与科技','LLM','游戏','经济学']);
fillSelect('atrack',['event','thought','tool'],{event:'事件',thought:'观点',tool:'工具'});
function buildFields(){var t=el('atype').value,f=FIELDS[t]||[],h='';
 f.forEach(function(x){h+='<label class="hint">'+esc(x[1])+' <input data-f="'+x[0]+'" size="16" value="'+esc(x[2]||'')+'"></label>'});
 el('afields').innerHTML=h}
el('atype').addEventListener('change',buildFields);buildFields();
el('q').addEventListener('input',render);el('onlyon').addEventListener('change',render);
el('add').addEventListener('click',function(){
 var f={type:el('atype').value,name:el('aname').value.trim(),domain:el('adomain').value,track:el('atrack').value};
 if(!f.name){toast('先填名称');return}
 el('afields').querySelectorAll('input[data-f]').forEach(function(i){f[i.dataset.f]=i.value.trim()});
 adds.push(f);el('aname').value='';
 el('ahint').textContent='待新增 '+adds.length+' 个：'+adds.map(function(x){return x.name}).join('、');
 toast('已加入清单，记得保存');
});
el('save').addEventListener('click',function(){
 var ops=Object.keys(edited).map(function(k){return{name:k.slice(2),enabled:edited[k]}});
 el('save').disabled=true;
 fetch('/api/save',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({ops:ops,dels:dels,adds:adds})}).then(function(r){return r.json()}).then(function(d){
  toast(d.message);el('save').disabled=false;
  if(d.ok){edited={};dels=[];adds=[];el('ahint').textContent='保存到 sources.local.toml，下一轮生效。';load()}
 });
});
el('refresh').addEventListener('click',function(){
 el('refresh').disabled=true;el('refresh').textContent='刷新中…';
 fetch('/api/refresh',{method:'POST',body:'{}'}).then(function(r){return r.json()}).then(function(d){
  toast(d.message);el('refresh').disabled=false;el('refresh').textContent='刷新统计';load();
 });
});
load();
</script></body></html>
"""


def main():
    port = pick_port()
    srv = ThreadingHTTPServer((HOST, port), Handler)
    url = f"http://{HOST}:{port}/"
    print(f"一人时报 · 源管理 -> {url}  (Ctrl+C 退出)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
