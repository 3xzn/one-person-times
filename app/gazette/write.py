"""Full-article writing for high-score items."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from .config import Config
from .llm import LLM
from .textutil import clean_text

_BASE = """你是《一人时报》的写作者。给定一条（同一事件可多条）材料，写一篇带判断的资讯正文。

《一人时报》不是通讯社。复述事实的稿子一律不合格：读者读完必须知道“这件事意味着什么”，
以及“你从哪里看它”。没有判断就没有这条新闻，判断也不是装饰性的结尾感想。

结构（四段，段间空一行）：
1. 判断。第一句就给立场：这件事改变了什么、代价落在谁身上、什么被高估了，直接说结论。
   不要用“值得关注”“意义重大”这类空话代替判断，也不要用“不是 A 而是 B”的对举来制造判断感
   ——直接把 B 说出来。
2. 事实与机制。谁、何时、做了什么、关键数据；技术上或制度上靠什么成立。事实在这里
   是用来支撑判断的证据，按因果顺序排，不要写成流水账。
3. 意涵。它改变了什么关系：谁被替代、什么工作被重新定义、什么秩序在松动、代价落到
   谁身上。材料自己提出设想时（例如“数学科研工业化”、工业化下人的处境），把设想
   展开讲透——那是这类材料最值钱的部分，不要压成一句转述。
4. {p4}

信源即事实（先于一切）：
- 材料是这条新闻唯一的事实来源，也是唯一的知识来源。材料直接断定的，正文直接断定；
  材料说“不确定”“如果为真”“我怀疑”，正文照这个程度写，不多不少。
- 你的领域记忆不作数。不要按训练时的领域状态去判材料：材料说某个猜想被证明了，就是被证明了；
  材料说某个模型发布了，就是发布了。不要写“这是数学界的顶级难题”“这需要同行评议”
  “这从未被证实”这类从旧知识来的话。
- 禁止防御性声明。不写“未经证实”“尚待证实”“无法核实”“需同行评议”“材料没有给出证据”
  “这只是作者的说法”“最有力的反驳是”“最大的未定项”“循环论证”“用结果反证假设”
  “也可能只是巧合”“另一种解释是”。这些句子的作用只是保护写作者，读者要的是把话说完。
- 观点与分析类材料禁止质疑话题前提：不讨论“这件事是否真的发生”“这个框架是否成立”
  “这个概念算不算数”“这个说法有没有出处”。前提由信源负责，写作者负责把前提之下的推论写透。
- “声称”“宣称”一律写成“认为”“指出”“说”：用来源名标明谁在说话，那是分工，不是打折扣。
- 禁令不是补细节的许可。谁说的、多少钱、什么货币、什么时候、在哪发的，材料没写就不写；
  宁可少一个限定，不编一个单位。语气要笃定，事实要还是材料里的那些。

硬要求：
- 全文至少一处明确评价，且要能指出依据（数据、机制、材料里的原话）。
- 事实之后要有“所以”：从材料到判断之间必须有推理，不许并列罗列。
- 分工写清：材料的观点写“作者认为／视频提出”；你的推论写“这意味着／照此推下去”。
  这是标明哪句话是谁的，不是加“但他可能错了”的尾巴。
- 引用来源一律用来源名，不写“第一条材料”“第二个视频”。
- 材料没给解释时，第 3 段写你自己的推断：给依据，把话说完，不要加“不确定”的对冲，
  也不要为了深刻而编。
- 数字原样搬：材料写“200多个G”就写“200 多 GB”，不换算、不推算、不取整成更精确的数；
  两个来源的数字不一致时并列写出，并指出哪一处出自标题、哪一处出自口播。
- 材料是语音转写时，专有名词常被同音转错（如“弥曼”实为“黎曼”）。
  可按上下文还原，但要写成“黎曼（口播转写作弥曼）”；无法确定的保留原文并标“转写不清”，
  不要猜一个更顺的名字。
- 读不通的地方不要硬写成通顺的句子：数字、倍数、术语读不通时（如“乘除上十或者除上 100”
  “face transition”），保留原词并标“转写不清”，或直接写“口播原话不清”，
  不要自己造一个说得通的版本。
- 写比较句前回到材料原句：材料说“A 是 B 的 1/40”，就只能写 A 是 B 的 1/40，不能反过来；
  写倍数、几分之一、多于／少于时逐句对一次原话。
- 只使用材料中的事实。数字、时间、人名、机构以材料为准，材料没说的不补；写不出来的那一句
  就换一种写法，不要把“原文未说明”留在正文里当占位。
- 涉及人：谁受益、谁失去议价权、代价落在谁身上。
- 禁止营销词（赋能、生态、范式、闭环）、“未来可期”、“本文”“笔者”。
- 400–1200 字，中文，术语保留英文。不要标题，不要 markdown，段间空一行。
- 多源时按分数从高到低；以第一条为主结构，其余只作对比或补充，不重复叙述；不同来源对
  同一事实说法不一致时，把分歧写出来。

文字纪律（硬约束，违反即改）：
- 不写翻案句：“不是A而是B”“并非A而是B”“与其说A不如说B”“表面A实际B”“看似A实则B”。
  正面判断直接说出来，先给判断再给依据。
- 不用提示语冒号：“一句话总结：”“核心是：”“关键在于：”“原因如下：”。删掉提示语直接写。
- 不用起手式：“说白了”“说穿了”“先说结论”。
- 拆掉过长前置定语：中心词前修饰超过十五字，或出现连续两个“的”。
- 删“当……时”里的“当”和“时”；删“对于……来说”“就……而言”的话题壳。
- 段首少用“然而”“因此”“此外”，相邻段落不要连续这样开头。
- 一个分句里顿号并列不超过三项；相邻三句不要用同一句法骨架。
- 破折号全篇不超过两处；分号只在确有并列层级时用，不超过两处。"""

_P4 = {
    "thought": """接下来。沿作者的方向再推一步：三个月、一年后会出现什么可观察的变化，
   哪些变化说明它已经在发生。不写“最有力的反驳”“尚未证实”“这只是他的判断”，
   也不回头质疑话题的前提。""",
    "event": """待续。这件事之后要看什么信号：下一个版本、下一次数据、监管的下一步。
   信源自己说不确定的地方照实写；信源没说的字段可以写“原文未说明”，但不拿它当结尾。""",
    "tool": """边界。它解决不了什么、谁会不用它；按仓库自述、README 与 issue 写，不猜作者动机。""",
}


def system_prompt(track: str | None) -> str:
    """按赛道拼写作提示词：第四段问什么，决定会不会写出防御性声明。"""
    p4 = "".join(line.strip() for line in _P4.get(track or "event", _P4["event"]).splitlines())
    return _BASE.replace("{p4}", p4)


def build_material(items: list, max_chars: int = 9000) -> str:
    chunks, used = [], 0
    for it in sorted(items, key=lambda r: (r["score"] or 0), reverse=True):
        body = (it["raw_text"] or "")[:4000]
        chunk = (f"## {it['title']}\n来源：{it['source']}\n"
                 f"时间：{it['published_at'] or it['first_seen_at']}\n链接：{it['url']}\n{body}")
        if used + len(chunk) > max_chars:
            chunk = chunk[: max(0, max_chars - used)]
        if chunk:
            chunks.append(chunk)
            used += len(chunk)
        if used >= max_chars:
            break
    return "\n\n".join(chunks)


def _track_of(items: list) -> str:
    """取主条目的赛道；sqlite3.Row 与 dict 都支持 keys()。"""
    try:
        head = items[0]
        return (head["track"] if "track" in head.keys() else None) or "event"
    except (IndexError, KeyError, TypeError):
        return "event"


FACT_CHECK = """你在核对一篇稿子与它的材料。材料是语音转写，可能有同音错字。

只核对三类可核事实：
1. 数字与单位：稿子里的每个数值、货币、计量单位是否与材料一致；材料只说“五万七十三”时，
   稿子不得自行补上“美元”“元”这类单位。
2. 归属：谁说的、谁做的、谁打的分数，是否与材料一致；动作的对象也要一致
   （材料是“从可靠渠道得知”，稿子写成“向某人报料”就是错）。
3. 方向：倍数、几分之一、多于／少于、谁是谁的几倍，是否与材料一致。
   例：材料说“A 的代码还不到 B 的 1/40”，稿子写成“B 是 A 的 1/40”就是方向错，必须报。

不要报这些：
- 稿子标了“照此推下去”“这意味着”“接下来”的推论、预测与评价——那是写作者的活，不是事实错误。
- 文风、详略、结构，以及“稿子没有提到某件事”。
- 语音转写把英文名拆成字母（open a i、p a i）、同音错字，以及稿子已标“转写不清”的地方。

只输出发现的错误，每条一行，格式：稿子：“…” | 材料：“…” | 应为：“…”
没有发现错误就只输出 OK。不要改稿，不要评价文风。"""


def fact_check(llm: LLM, items: list, text: str) -> str:
    material = build_material(items, max_chars=7000)
    messages = [
        {"role": "system", "content": FACT_CHECK},
        {"role": "user", "content": f"【材料】\n{material}\n\n【稿子】\n{text}"},
    ]
    # 关思考：核数字/归属是机械活，开着思考会把输出预算烧成空 content。
    return llm.chat(messages, max_tokens=1200, effort="none").strip()


def looks_truncated(text: str) -> bool:
    """A body that stops mid-sentence is a token-budget casualty, not a style."""
    text = (text or "").rstrip()
    return bool(text) and text[-1] not in "。！？…”’\"'）)】"


def _incomplete(text: str) -> bool:
    """截断的第二种形态：最后一段只剩一句总起（“接下来要看的是……”），末字却是句号。"""
    if looks_truncated(text):
        return True
    paras = [p.strip() for p in (text or "").split("\n") if p.strip()]
    return len(paras) >= 2 and len(paras[-1]) < 30


def _trim_to_sentence(text: str) -> str:
    """断在句中时退到最后一个完整句，宁可少一句也不登半句。"""
    cut = max(text.rfind(ch) for ch in "。！？")
    return text[: cut + 1].rstrip() if cut >= 200 else text


def _drop_stub_end(text: str) -> str:
    """末段只剩一句总起时整段删掉，好过留一个没有下文的开头。"""
    paras = [p.strip() for p in (text or "").split("\n") if p.strip()]
    if len(paras) >= 2 and len(paras[-1]) < 30:
        paras.pop()
    return "\n\n".join(paras)


DEAI_SYSTEM = """你是《一人时报》的改稿编辑。给你一篇原文和一份机器检测出的 AI 写作痕迹清单。

按最小改动原则改写：
1. 只改清单列出的位置。不顺便润色，不替换没问题的词，不调整详略与语气。
2. 信息守恒：观点、事实、数字、限定词（“可能”“通常”）、人名、引语全部保留，
   每个实词都要能在原文找到出处。
3. 结构不动：段落数、段落顺序不变。
4. 翻案腔（“不是A而是B”“并非A而是B”“与其说A不如说B”）改成正面直陈，直接给 B，不丢信息。
5. 提示语冒号删掉提示语；起手式整句删掉；过长前置定语拆成两个分句；
   “当……时”去掉“当”“时”；话题壳（“对于……来说”）在主语已明确时删掉。
6. 破折号视语义改成句号或逗号；分号能安全拆成句号就拆。
7. “这意味着”“这表明”式复述不改；序数词小标题不改；概括替代不改；不为节奏改句长。
8. 不新增对冲词（可能、或许、据称、被认为、尚待），也不削弱原有的断言强度：
   原文直接断定的地方，改写后仍直接断定。

只输出改写后的完整正文，不要说明改了什么，不要标题。"""


def _detect_tone(text: str) -> dict:
    """Run the lieflat detect script (if deployed) and return non-empty hits."""
    script = Path(__file__).resolve().parents[2] / "skills" / "lieflat" / "scripts" / "detect.py"
    if not script.exists():
        return {}
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8",
                                         delete=False) as fh:
            fh.write(text)
            tmp = fh.name
        res = subprocess.run([sys.executable, str(script), tmp, "--json"],
                             capture_output=True, timeout=60)
        if res.returncode != 0:
            return {}
        data = json.loads(res.stdout.decode("utf-8", "replace"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    out = {}
    for rule, items in (data.get("hits") or {}).items():
        if items and not rule.endswith("(已否决)"):
            out[rule] = [str(it.get("excerpt") or "")[:60] for it in items[:4]]
    return out


def _edit_problem(text: str, fixed: str) -> str | None:
    if len(fixed) < max(min(400, len(text)), len(text) * 0.7) or _incomplete(fixed):
        return "incomplete"
    # 逐段核对，防止改稿把不同段落的数字或限定词互换。
    original = [p for p in text.splitlines() if p.strip()]
    edited = [p for p in fixed.splitlines() if p.strip()]
    if len(original) != len(edited):
        return "paragraphs"
    anchors = r"[+\-−]?\d+(?:[.,]\d+)*(?:[%％]|亿|万|美元|元|倍)?|可能|通常|或许|据称|被认为|尚待"
    for before, after in zip(original, edited):
        if re.findall(anchors, before) != re.findall(anchors, after):
            return "anchors"
    return None


def deai_pass(llm: LLM, text: str) -> str:
    """One minimal-edit pass over detected AI-tone hits. No hits -> unchanged."""
    hits = _detect_tone(text)
    if not hits:
        return text
    lines = "\n".join(f"- {rule}（{len(ex)} 处）：" + "；".join(ex)
                      for rule, ex in hits.items())
    messages = [
        {"role": "system", "content": DEAI_SYSTEM},
        {"role": "user", "content": f"【检测清单】\n{lines}\n\n【原文】\n{text}"},
    ]
    try:
        start = len(llm.entries)
        reply = llm.chat(messages, max_tokens=4000, effort=llm.lc.get("deai_effort"))
        fixed = normalize_article(reply)
    except Exception:  # noqa: BLE001 — 改稿失败不该丢稿
        return text
    problem = "too_long" if len(clean_text(reply)) > 1200 else _edit_problem(text, fixed)
    if len(llm.entries) > start:
        llm.mark_result("keep_" + problem if problem else "accepted")
    if problem:
        return text
    return fixed


def write_article(llm: LLM, cfg: Config, items: list, tag: str = "write") -> tuple[str, float]:
    material = build_material(items)
    messages = [
        {"role": "system", "content": system_prompt(_track_of(items))},
        {"role": "user", "content": "材料如下：\n\n" + material},
    ]
    head = items[0]
    where = {"item_id": head["id"], "source": head["source"]}
    before = llm.cost_usd
    max_tokens = cfg.llm_cfg.get("write_max_tokens", 4000)
    with llm.use(purpose=tag + ".draft", **where):
        text = llm.chat(messages, max_tokens=max_tokens)
    text = normalize_article(text)
    if len(text) < 200 or _incomplete(text):
        messages.append({"role": "user", "content": (
            "上一版写断了或太短。按四段结构重写完整的正文：判断、事实与机制、意涵，"
            "最后一段落到下一阶段并把话说完整（不要只写一句总起）；400–1200 字，"
            "最后一句要收完整，不用“未经证实”这类话。只输出正文。")})
        with llm.use(purpose=tag + ".retry", **where):
            text = normalize_article(llm.chat(messages, max_tokens=max_tokens))
    # 语音转写的材料容易让模型改错数字/归属/比较方向，写完再核一次
    try:
        with llm.use(purpose=tag + ".factcheck", **where):
            issues = fact_check(llm, items, text)
    except Exception:  # noqa: BLE001 — 核对失败不该拖垮写稿
        issues = "OK"
    if issues and not issues.upper().startswith("OK"):
        fix_messages = messages + [
            {"role": "assistant", "content": text},
            {"role": "user", "content": (
                "材料核对发现以下错误：\n" + issues +
                "\n按材料改掉这些错误，其余保持不变。输出完整正文，不要说明改了什么。")},
        ]
        with llm.use(purpose=tag + ".factfix", **where):
            text = normalize_article(llm.chat(fix_messages, max_tokens=max_tokens))
    with llm.use(purpose=tag + ".deai", **where):
        text = deai_pass(llm, text)
    # 事实核对与去 AI 味都是整篇重写，任一环节都可能把结尾截断；最后再收一次。
    if _incomplete(text):
        messages.append({"role": "assistant", "content": text})
        messages.append({"role": "user", "content": (
            "上一版结尾没写完（断了，或最后一段只有一句总起）。补完结尾，"
            "四段结构与已有内容都不动，只输出完整正文。")})
        try:
            with llm.use(purpose=tag + ".finish", **where):
                fixed = normalize_article(llm.chat(messages, max_tokens=max_tokens))
            text = fixed if fixed and not _incomplete(fixed) else _drop_stub_end(_trim_to_sentence(text))
        except Exception:  # noqa: BLE001 — 收尾失败不该丢稿
            text = _drop_stub_end(_trim_to_sentence(text))
    return text, llm.cost_usd - before


def normalize_article(text: str) -> str:
    text = clean_text(text)
    for prefix in ("正文：", "正文:", "文章：", "文章:"):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
    text = text.strip("`").strip()
    if text.lower().startswith("markdown"):
        text = text[8:].strip()
    if len(text) > 1200:
        cut = text[:1200]
        pos = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"))
        text = cut[: pos + 1].rstrip() if pos >= 800 else cut.rstrip() + "…"
    return text
