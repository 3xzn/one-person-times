"""Video enrichment: subtitle/ASR transcript + key frames + vision captions.

Only runs for Bilibili video items that were just inserted (see pipeline
`_enrich_videos`).  Everything is best-effort: a failure keeps the item and
leaves the original title/metadata in place.
"""
from __future__ import annotations

import base64
import os
import subprocess
import tempfile
import time
import wave
from pathlib import Path

import httpx

from .config import Config
from .llm import LLM

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
MAX_TRANSCRIPT = 5000
VISION_MAX_TOKENS = 900

_recognizer = None
_recognizer_dir = ""


class VideoError(RuntimeError):
    pass


def _headers(bvid: str) -> dict:
    return {
        "User-Agent": BROWSER_UA,
        "Referer": f"https://www.bilibili.com/video/{bvid}",
        "Origin": "https://www.bilibili.com",
    }


def _playurl(client: httpx.Client, bvid: str, cid: int) -> dict:
    r = client.get(
        "https://api.bilibili.com/x/player/playurl",
        params={"bvid": bvid, "cid": cid, "qn": 16, "fnval": 16, "fourk": 0},
        headers=_headers(bvid), timeout=30,
    )
    data = r.json()
    if data.get("code") != 0:
        raise VideoError(f"playurl code={data.get('code')} {data.get('message')}")
    return data.get("data") or {}


def _urls(item: dict) -> list[str]:
    urls = [item.get("baseUrl") or item.get("base_url") or ""]
    urls += item.get("backupUrl") or item.get("backup_url") or []
    return [u for u in urls if u]


def _pick_audio(dash: dict) -> list[str]:
    items = sorted(dash.get("audio") or [], key=lambda a: a.get("bandwidth") or 0)
    if not items:
        raise VideoError("no dash audio")
    urls = _urls(items[0])
    if not urls:
        raise VideoError("empty audio url")
    return urls


def _pick_video(dash: dict) -> list[str]:
    items = sorted(dash.get("video") or [], key=lambda v: v.get("bandwidth") or 0)
    if not items:
        raise VideoError("no dash video")
    urls = _urls(items[0])
    if not urls:
        raise VideoError("empty video url")
    return urls


def _download(client: httpx.Client, urls: list[str], path: str, bvid: str) -> None:
    last: Exception | None = None
    for url in urls:
        try:
            with client.stream("GET", url, headers=_headers(bvid)) as r:
                r.raise_for_status()
                with open(path, "wb") as f:
                    for chunk in r.iter_bytes(65536):
                        f.write(chunk)
                return
        except Exception as e:  # CDN node failures are common; try the next mirror
            last = e
    raise VideoError(f"download failed: {type(last).__name__}: {last}"[:300])


def _to_wav(m4s_path: str, wav_path: str) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", m4s_path,
         "-ar", "16000", "-ac", "1", wav_path],
        check=True, timeout=300,
    )


def _asr(cfg: Config, wav_path: str) -> str:
    global _recognizer, _recognizer_dir
    model_dir = cfg.asr_model_dir
    if not model_dir:
        raise VideoError("asr_model_dir not configured")
    model = Path(model_dir) / "model.int8.onnx"
    tokens = Path(model_dir) / "tokens.txt"
    if not model.exists() or not tokens.exists():
        raise VideoError(f"asr model missing under {model_dir}")
    try:
        import numpy as np
        import sherpa_onnx
    except ImportError as e:
        raise VideoError(f"asr deps missing: {e}") from e
    if _recognizer is None or _recognizer_dir != str(model_dir):
        _recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
            paraformer=str(model), tokens=str(tokens),
            num_threads=2, sample_rate=16000, feature_dim=80,
            decoding_method="greedy_search",
        )
        _recognizer_dir = str(model_dir)
    with wave.open(wav_path, "rb") as f:
        sr = f.getframerate()
        raw = f.readframes(f.getnframes())
    wav = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    stream = _recognizer.create_stream()
    stream.accept_waveform(sr, wav)
    _recognizer.decode_stream(stream)
    return (stream.result.text or "").strip()


def _subtitle(client: httpx.Client, aid, cid, cookie: str = "",
              duration_s: int = 0, tries: int = 12) -> str:
    """Return the subtitle text, or "".

    Two traps found on 2026-12-10:
    * subtitles are only listed when a login Cookie is sent (anonymous returns []);
    * the ai_subtitle CDN randomly signs a URL that belongs to a *different*
      video (we got LoL / parenting / water-cooling tracks for a maths video).
      So verify the signed path starts with this aid+cid before trusting it.
    """
    if not aid or not cid:
        return ""
    tag = f"{aid}{cid}"
    headers = _headers("")
    if cookie:
        headers["Cookie"] = cookie
    for _ in range(max(1, tries)):
        try:
            r = client.get("https://api.bilibili.com/x/player/v2",
                           params={"aid": aid, "cid": cid}, headers=headers, timeout=20)
            data = r.json()
        except (httpx.HTTPError, ValueError):
            time.sleep(1.0)
            continue
        if data.get("code") != 0:
            time.sleep(1.0)
            continue
        subs = (((data.get("data") or {}).get("subtitle") or {}).get("subtitles") or [])
        url = ""
        for s in subs:
            u = s.get("subtitle_url") or ""
            if u.startswith("//"):
                u = "https:" + u
            if u and tag in u:
                url = u
                break
        if not url:
            time.sleep(1.2)
            continue
        try:
            body = client.get(url, headers={"User-Agent": BROWSER_UA},
                              timeout=30).json()
        except (httpx.HTTPError, ValueError):
            time.sleep(1.0)
            continue
        parts = [str(line.get("content") or "").strip()
                 for line in (body.get("body") or []) if line.get("content")]
        text = "".join(parts).strip()
        # a track much shorter than the video means a partial/failed generation
        if len(text) < 80 or (duration_s > 150 and len(text) < duration_s * 0.8):
            time.sleep(1.2)
            continue
        return text
    return ""


def _frames(video_path: str, out_dir: str, duration_s: int, limit: int = 4) -> list[str]:
    interval = max(30, int((duration_s or 240) / max(limit, 1)))
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", video_path,
         "-vf", f"fps=1/{interval},scale=720:-2", "-frames:v", str(limit),
         os.path.join(out_dir, "f%02d.jpg")],
        check=True, timeout=300,
    )
    return sorted(str(p) for p in Path(out_dir).glob("f*.jpg"))


def _vision(llm: LLM, frames: list[str]) -> str:
    if not frames:
        return ""
    content = [{"type": "text", "text": (
        "这些是同一个中文科技视频的画面。用 3-5 句概括画面里出现的人物、图表、"
        "演示和字幕数字，不要猜视频主题，不要评价。只输出概括。")}]
    for path in frames[:4]:
        b64 = base64.b64encode(Path(path).read_bytes()).decode()
        content.append({"type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + b64}})
    return llm.chat([{"role": "user", "content": content}],
                    max_tokens=VISION_MAX_TOKENS, effort=llm.lc.get("vision_effort")).strip()


def enrich_video(cfg: Config, client: httpx.Client, llm: LLM, row,
                 media: dict) -> dict:
    """Return {"raw_text": ..., "media": ...}.  Raises VideoError on hard failure."""
    bvid = media.get("bvid") or media.get("vid") or ""
    cid = media.get("cid")
    aid = media.get("aid")
    duration = int(media.get("duration_s") or 0)
    if not bvid or not cid:
        raise VideoError("media missing bvid/cid")

    started = time.time()
    transcript = ""
    transcript_src = ""
    caps = ""
    error = ""

    # 1) subtitles first, ASR only when the video has none
    transcript = _subtitle(client, aid, cid, cfg.bili_cookie(), duration)
    if transcript:
        transcript_src = "subtitle"
    else:
        tmp_dir = tempfile.mkdtemp(prefix="gz-video-")
        try:
            try:
                play = _playurl(client, bvid, cid)
                dash = play.get("dash") or {}
                audio_urls = _pick_audio(dash)
                m4s = os.path.join(tmp_dir, "audio.m4s")
                wav = os.path.join(tmp_dir, "audio.wav")
                _download(client, audio_urls, m4s, bvid)
                _to_wav(m4s, wav)
                transcript = _asr(cfg, wav)
                transcript_src = "asr"
            except Exception as e:
                error = f"{type(e).__name__}: {e}"[:300]
                dash = {}

            # 2) key frames + vision captions (best effort)
            try:
                if not dash:
                    play = _playurl(client, bvid, cid)
                    dash = play.get("dash") or {}
                video_urls = _pick_video(dash)
                mp4 = os.path.join(tmp_dir, "video.m4s")
                _download(client, video_urls, mp4, bvid)
                frames = _frames(mp4, tmp_dir, duration)
                with llm.use(purpose="vision", item_id=row["id"], source=row["source"]):
                    caps = _vision(llm, frames)
            except Exception as e:
                error = (error + " | " if error else "") + f"frames: {type(e).__name__}: {e}"[:200]
        finally:
            for p in Path(tmp_dir).glob("*"):
                try:
                    p.unlink()
                except OSError:
                    pass
            try:
                os.rmdir(tmp_dir)
            except OSError:
                pass

    transcript = transcript[:MAX_TRANSCRIPT]
    parts = []
    if transcript:
        label = "字幕" if transcript_src == "subtitle" else "口播转写"
        parts.append(f"【{label}】\n{transcript}")
    if caps:
        parts.append(f"【画面】\n{caps}")
    raw_text = "\n\n".join(parts)

    media = dict(media)
    media.update({
        "enriched": True,
        "transcript_src": transcript_src or "none",
        "transcript_chars": len(transcript),
        "frames": 4 if caps else 0,
        "vision_chars": len(caps),
        "enrich_s": round(time.time() - started, 1),
    })
    if error:
        media["enrich_error"] = error
    else:
        media.pop("enrich_error", None)
    return {"raw_text": raw_text, "media": media}
