"""0.5.1 대표님이 찍은 영상 자동 편집.

1. 받기: 화면(PC·휴대폰)에서 영상 파일을 올리면 작업 폴더에 그대로 저장한다(원본은 건드리지 않는다).
2. 받아쓰기: 소리만 뽑아 제미니가 받아쓴다(시각 포함). 채널 용어집으로 맞춤법을 맞춘다.
3. 자르기: 소리 없는 곳(0.7초 넘게)과 NG·되풀이·군말을 Claude 가 골라 뺀다.
4. 자막: 남긴 말에 맞춰 큰 자막을 얹는다(숫자·강조 노란색).
5. 가리기: 제미니가 장면을 훑어 전화번호·차량번호·주소·이름표가 보이는 곳을 찾아 흐리게 한다.
6. 썸네일 후보, 제목·설명, 쇼츠로 뽑을 구간까지 만든 뒤 검수 단계로 넘긴다(올리기는 대표님 확인 뒤).
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

import requests
from PIL import Image

from .. import gemini as G
from .. import media, textfit
from . import visual as V

Step = Callable[[float, str], None]
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi")
TRANSCRIBE_MODELS = ("gemini-2.5-flash", "gemini-3-flash", "gemini-3-flash-preview", "gemini-2.5-pro")

PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "drop": {"type": "array", "items": {"type": "integer"}, "description": "뺄 말 번호(NG·되풀이·군말·잡담)"},
        "fix": {"type": "array", "description": "자막 고칠 곳(용어·맞춤법)",
                "items": {"type": "object", "properties": {"i": {"type": "integer"}, "text": {"type": "string"}},
                          "required": ["i", "text"], "additionalProperties": False}},
        "title": {"type": "string", "description": "유튜브 제목(45자 이내, 궁금하게, 사실만)"},
        "hook": {"type": "string", "description": "썸네일 큰 글자(2줄 이내)"},
        "description": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "chapters": {"type": "array", "items": {"type": "object", "properties": {"i": {"type": "integer"}, "name": {"type": "string"}},
                                                  "required": ["i", "name"], "additionalProperties": False}},
        "shorts": {"type": "array", "description": "쇼츠로 뽑을 구간(이어지는 말 번호, 30~55초)",
                   "items": {"type": "object", "properties": {"first": {"type": "integer"}, "last": {"type": "integer"},
                                                              "title": {"type": "string"}, "why": {"type": "string"}},
                             "required": ["first", "last", "title", "why"], "additionalProperties": False}},
    },
    "required": ["drop", "fix", "title", "hook", "description", "hashtags", "chapters", "shorts"],
    "additionalProperties": False,
}


def ffprobe_info(path: Path) -> dict[str, Any]:
    from .. import qa

    return qa.probe(path)


def run(cmd: list[str]) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **media.no_window())
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip()[-600:])
    return p.stderr


# ---------------------------------------------------------------------- 2. 받아쓰기
def extract_audio(src: Path, dst: Path) -> Path:
    run([media.ffmpeg_exe(), "-hide_banner", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
         "-c:a", "libmp3lame", "-b:a", "32k", str(dst)])
    return dst


def transcribe(key: str, audio: Path, glossary: list[str], http: Any = None) -> list[dict[str, Any]]:
    """제미니 받아쓰기: [{"start": 초, "end": 초, "text": 말}]."""
    http = http or requests
    data = base64.b64encode(audio.read_bytes()).decode("ascii")
    prompt = ("이 한국어 녹음을 받아써 줘. 말이 끊기는 곳마다 한 덩어리로, 시작·끝 시각(초, 소수 둘째 자리)을 붙여서 "
              'JSON 배열로만 답해: [{"start": 0.0, "end": 2.4, "text": "..."}]. 군말(음, 어)과 NG도 들리는 그대로 적어. '
              + (f"이 낱말은 이렇게 적어: {', '.join(glossary[:60])}." if glossary else ""))
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "audio/mp3", "data": data}}, {"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1}}
    last = ""
    for model in TRANSCRIBE_MODELS:
        r = http.post(f"{G.API}/{model}:generateContent", json=body, timeout=600,
                      headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        if r.status_code == 404:
            last = f"{model} 없음"
            continue
        if r.status_code != 200:
            last = f"HTTP {r.status_code}: {G._why(r)}"
            continue
        text = "".join(p.get("text", "") for c in (r.json() or {}).get("candidates") or []
                       for p in (c.get("content") or {}).get("parts") or [])
        try:
            rows = json.loads(text[text.find("["): text.rfind("]") + 1])
        except ValueError:
            last = "받아쓴 글을 읽지 못했어요"
            continue
        out = []
        for x in rows:
            try:
                a, b = float(x["start"]), float(x["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if b > a and str(x.get("text") or "").strip():
                out.append({"start": round(a, 2), "end": round(b, 2), "text": str(x["text"]).strip()})
        if out:
            return out
        last = "받아쓴 말이 없어요"
    raise G.GeminiError(last or "받아쓰기 실패")


def silences(src: Path, noise_db: int = -35, min_len: float = 0.7) -> list[tuple[float, float]]:
    err = run([media.ffmpeg_exe(), "-hide_banner", "-i", str(src), "-vn", "-af",
               f"silencedetect=noise={noise_db}dB:d={min_len}", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    return list(zip(starts, ends))


# ---------------------------------------------------------------------- 3. 자를 곳
def keep_ranges(segs: list[dict[str, Any]], drop: set[int], quiet: list[tuple[float, float]], total: float,
                pad: float = 0.12) -> list[tuple[float, float]]:
    """남길 구간: 뺄 말과 긴 침묵을 빼고, 말 앞뒤로 조금씩 여유를 둔다."""
    cut: list[tuple[float, float]] = [(s["start"], s["end"]) for i, s in enumerate(segs) if i in drop]
    cut += [(a + pad, b - pad) for a, b in quiet if b - a > 2 * pad + 0.3]
    cut.sort()
    merged: list[list[float]] = []
    for a, b in cut:
        if merged and a <= merged[-1][1] + 0.05:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    keep: list[tuple[float, float]] = []
    t = 0.0
    for a, b in merged:
        if a - t > 0.25:
            keep.append((round(t, 3), round(a, 3)))
        t = max(t, b)
    if total - t > 0.25:
        keep.append((round(t, 3), round(total, 3)))
    return keep


def remap(t: float, keep: list[tuple[float, float]]) -> float | None:
    """원본 시각 → 자른 영상의 시각(뺀 구간이면 None)."""
    acc = 0.0
    for a, b in keep:
        if a <= t <= b:
            return acc + (t - a)
        acc += b - a
    return None


# ---------------------------------------------------------------------- 4~5. 자막·가리기·만들기
def caption_track(r: Any, segs: list[dict[str, Any]], keep: list[tuple[float, float]], out_dir: Path,
                  keys: list[str]) -> Path:
    """자막 그림을 시간 순서로 이어 붙인 ffconcat 파일(그림 하나가 그 시간 동안 보인다)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    blank = out_dir / "blank.png"
    Image.new("RGBA", (r.W, r.H), (0, 0, 0, 0)).save(blank)
    f = textfit.font(str(r.look.fonts.caption), r.cap_size)
    rows: list[tuple[float, float, str]] = []
    for s in segs:
        a, b = remap(s["start"], keep), remap(s["end"], keep)
        if a is None or b is None or b - a < 0.2:
            continue
        chunks = textfit.chunk_caption(s["text"], f, r.cap_w - 40, 2)
        step = (b - a) / max(1, len(chunks))
        for j, c in enumerate(chunks):
            rows.append((a + j * step, a + (j + 1) * step, c))
    lines = ["ffconcat version 1.0"]
    t = 0.0
    for k, (a, b, text) in enumerate(rows):
        if a > t + 0.01:
            lines += [f"file '{blank.as_posix()}'", f"duration {a - t:.3f}"]
        lay, x, y = r.caption_tight(text, keys)
        full = Image.new("RGBA", (r.W, r.H), (0, 0, 0, 0))
        full.alpha_composite(lay, (max(0, x), max(0, y)))
        p = out_dir / f"c{k:04d}.png"
        full.save(p)
        lines += [f"file '{p.as_posix()}'", f"duration {max(0.04, b - max(a, t)):.3f}"]
        t = b
    lines += [f"file '{blank.as_posix()}'", "duration 1.0", f"file '{blank.as_posix()}'"]
    lst = out_dir / "captions.ffconcat"
    lst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lst


def find_private(key: str, src: Path, total: float, every: float, http: Any = None) -> list[dict[str, Any]]:
    """제미니가 장면을 훑어 개인정보(전화번호·차량번호·주소·이름표)가 보이는 곳을 찾는다. 돌려주는 값: 가릴 상자 목록."""
    http = http or requests
    every = max(every, total / 60)
    times = [round(t, 2) for t in [i * every for i in range(int(total / every) + 1)] if t < total]
    boxes: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        for k in range(0, len(times), 10):
            parts: list[dict[str, Any]] = []
            batch = times[k:k + 10]
            for t in batch:
                jpg = Path(td) / f"f{t}.jpg"
                run([media.ffmpeg_exe(), "-hide_banner", "-y", "-ss", f"{t}", "-i", str(src), "-frames:v", "1",
                     "-vf", "scale=640:-2", str(jpg)])
                parts += [{"text": f"[{t}초]"}, {"inline_data": {"mime_type": "image/jpeg",
                                                                "data": base64.b64encode(jpg.read_bytes()).decode()}}]
            parts.append({"text": "각 그림에서 전화번호, 자동차 번호판, 집·회사 주소, 사람 이름이 적힌 이름표나 서류처럼 "
                                  "개인정보가 읽히는 곳만 찾아 JSON 배열로 답해: "
                                  '[{"t": 초, "box": [x0, y0, x1, y1]}] (0~1000 비율). 없으면 [].'})
            body = {"contents": [{"parts": parts}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}
            r = http.post(f"{G.API}/gemini-2.5-flash:generateContent", json=body, timeout=180,
                          headers={"x-goog-api-key": key, "Content-Type": "application/json"})
            if r.status_code != 200:
                continue
            text = "".join(p.get("text", "") for c in (r.json() or {}).get("candidates") or []
                           for p in (c.get("content") or {}).get("parts") or [])
            try:
                for x in json.loads(text[text.find("["): text.rfind("]") + 1] or "[]"):
                    b = [max(0, min(1000, int(v))) for v in x["box"]]
                    if b[2] > b[0] and b[3] > b[1]:
                        boxes.append({"start": max(0.0, float(x["t"]) - every * 0.6),
                                      "end": float(x["t"]) + every * 0.6, "box": b})
            except (ValueError, KeyError, TypeError):
                continue
    return boxes[:12]


def build_filter(W: int, H: int, keep: list[tuple[float, float]], boxes: list[dict[str, Any]], fit: str) -> str:
    """원본을 자르고 이어 붙인 뒤(trim+concat) 크기를 맞추고 개인정보를 흐리게 한다."""
    parts = []
    for i, (a, b) in enumerate(keep):
        parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{i}];"
                     f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{i}]")
    n = len(keep)
    chain = ";".join(parts) + ";" + "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[cv][ca]"
    # 개인정보: 원본 시각을 자른 영상의 시각으로 바꿔서 그 동안만 흐리게
    cur = "cv"
    for k, bx in enumerate(boxes):
        a, b = remap(bx["start"], keep), remap(bx["end"], keep)
        if a is None and b is None:
            continue
        a = a if a is not None else 0.0
        b = b if b is not None else a + 1.5
        x0, y0, x1, y1 = bx["box"]
        chain += (f";[{cur}]split[m{k}][s{k}];[s{k}]crop=iw*{(x1 - x0) / 1000:.3f}:ih*{(y1 - y0) / 1000:.3f}:"
                  f"iw*{x0 / 1000:.3f}:ih*{y0 / 1000:.3f},boxblur=18:2[b{k}];"
                  f"[m{k}][b{k}]overlay=W*{x0 / 1000:.3f}:H*{y0 / 1000:.3f}:enable='between(t,{a:.2f},{b:.2f})'[p{k}]")
        cur = f"p{k}"
    if fit == "cover":
        chain += f";[{cur}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[fv]"
    else:                                   # 비율이 다르면 흐린 바탕 위에 원본 전체
        chain += (f";[{cur}]split[fa][fb];[fa]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                  f"boxblur=30:3,eq=brightness=-0.15[bg];[fb]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
                  f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[fv]")
    return chain


def render(app: Any, src: Path, work: Path, shape: str, segs: list[dict[str, Any]], keep: list[tuple[float, float]],
           boxes: list[dict[str, Any]], keys: list[str], out: Path) -> dict[str, Any]:
    r = V.renderer(app, shape)
    info = ffprobe_info(src)
    src_ratio = (info.get("width") or 1) / max(1, info.get("height") or 1)
    fit = "cover" if abs(src_ratio - r.W / r.H) < 0.15 else "contain"
    caps = caption_track(r, segs, keep, work / "caps", keys)
    chrome = r.chrome_png(work / "caps" / "chrome.png")
    vf = build_filter(r.W, r.H, keep, boxes, fit)
    vf += (f";[1:v]fps={r.fps},format=rgba[cap];[fv][cap]overlay=0:0:eof_action=pass:format=auto[w1];"
           f"[2:v]format=rgba[ch];[w1][ch]overlay=0:0:shortest=0,format=yuv420p[v];"
           f"[ca]loudnorm=I=-15:TP=-1.5:LRA=11,aresample=44100[a]")
    total = sum(b - a for a, b in keep)
    run([media.ffmpeg_exe(), "-hide_banner", "-y", "-i", str(src), "-f", "concat", "-safe", "0", "-i", str(caps),
         "-loop", "1", "-i", str(chrome), "-filter_complex", vf, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", r.preset, "-crf", str(r.crf), "-r", str(r.fps), "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)])
    return {"path": str(out), "seconds": round(total, 2), "fit": fit}


# ---------------------------------------------------------------------- 스튜디오에 붙는 기능
def sheet(src: Path, total: float, out: Path, shape: str) -> Path:
    """편집한 영상에서 8장을 뽑아 한 장으로(검수 화면 글자 잘림 보기용)."""
    tw, th = (270, 480) if shape == "short" else (480, 270)
    frames = []
    with tempfile.TemporaryDirectory() as td:
        for k in range(8):
            t = total * (k + 0.5) / 8
            f = Path(td) / f"{k}.jpg"
            run([media.ffmpeg_exe(), "-hide_banner", "-y", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", str(f)])
            frames.append(Image.open(f).convert("RGB").resize((tw, th)))
    cols = 4
    img = Image.new("RGB", (cols * tw + (cols + 1) * 10, 2 * th + 30), (24, 24, 24))
    for k, fr in enumerate(frames):
        img.paste(fr, (10 + (k % cols) * (tw + 10), 10 + (k // cols) * (th + 10)))
    img.save(out)
    return out


def clock(sec: float) -> str:
    s = int(sec)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class FootageMixin:
    def footage_new(self, f: dict[str, Any]) -> dict[str, Any]:
        """'내 영상' 카드: 기획·대본·목소리는 건너뛰고, 올린 영상을 편집 단계에서 다듬는다."""
        self._need("produce")  # type: ignore[attr-defined]
        from .state import APPROVED, now_iso

        shape = f.get("shape") if f.get("shape") in V.SHAPES else ""
        p = self.state.new_project(str(f.get("title") or "내 영상").strip() or "내 영상", "", "qa", "자체",  # type: ignore[attr-defined]
                                   str(f.get("memo") or ""), "내 영상", shape)

        def fn(q: dict[str, Any]) -> None:
            for s in ("plan", "script", "voice"):
                q["stages"][s].update(state=APPROVED, at=now_iso(), note="대표님이 찍은 영상이라 건너뛰어요")
            q["footage"] = {"state": "waiting", "at": now_iso()}
        return self.state.update_project(p["id"], fn)  # type: ignore[attr-defined]

    def footage_target(self, pid: str, ext: str) -> Path:
        from .state import StudioError

        p = self.state.project(pid)  # type: ignore[attr-defined]
        if not p or "footage" not in p:
            raise StudioError("'내 영상' 카드에만 영상을 올릴 수 있어요.")
        if self.jobs.pending(ref=pid):  # type: ignore[attr-defined]
            raise StudioError("이 카드는 지금 작업 중이에요.")
        if ext not in VIDEO_EXT:
            raise StudioError("영상 파일(mp4·mov 등)만 올릴 수 있어요.")
        d = self.paths.output / pid  # type: ignore[attr-defined]
        d.mkdir(parents=True, exist_ok=True)
        return d / f"source{ext}"

    def footage_start(self, pid: str, name: str = "") -> Any:
        from .state import FAILED, READY, RUNNING, StudioError, now_iso
        from . import production as P

        self._need("produce")  # type: ignore[attr-defined]
        p = self.state.project(pid)  # type: ignore[attr-defined]
        if not p or "footage" not in p:
            raise StudioError("'내 영상' 카드가 아니에요.")
        work = self.paths.output / pid  # type: ignore[attr-defined]
        fp = p["footage"]
        parent = fp.get("parent")
        src = (self.paths.output / parent / fp["src"]) if parent else (work / name if name else work / fp.get("src", ""))  # type: ignore[attr-defined]
        if not src.exists() or not src.is_file():
            raise StudioError("올린 영상이 없어요. 먼저 영상을 올려 주세요.")
        key = V.gemini_key()
        if not key:
            raise StudioError("받아쓰기에 제미니가 필요해요. 설정 화면에서 제미니를 연결해 주세요.")

        def begin(q: dict[str, Any]) -> None:
            q["footage"]["src"] = fp.get("src") if parent else src.name
            q["footage"]["state"] = "editing"
            P.mark(q, "edit", RUNNING, error="", note="")
            P.reset_after(q, "edit")
        self.state.update_project(pid, begin)  # type: ignore[attr-defined]

        def run_job(job: Any) -> None:
            try:
                self._footage_run(job, pid, src, key)
            except Exception as e:
                if getattr(job, "cancelled", False):          # 카드를 지워서 멈췄다
                    raise
                self.state.update_project(pid, lambda q: P.mark(q, "edit", FAILED, error=str(e)[:500]))  # type: ignore[attr-defined]
                raise
        return self.jobs.submit("stage", f"내 영상 편집: {p['title'][:20]}", run_job, ref=pid)  # type: ignore[attr-defined]

    def _footage_run(self, job: Any, pid: str, src: Path, key: str) -> None:
        from .. import thumbs as T
        from .state import READY, now_iso
        from . import production as P

        app = self.app(job)  # type: ignore[attr-defined]
        p = self.state.project(pid)  # type: ignore[attr-defined]
        fp = p["footage"]
        work = P.work_dir(app, pid)
        info = ffprobe_info(src)
        shape = V.shape_of(p)
        total = float(info.get("duration") or 0)
        glossary = list(((app.cfg.get("video") or {}).get("brand") or {}).get("glossary") or [])
        if fp.get("parent"):                       # 롱폼에서 뽑은 쇼츠: 부모의 받아쓴 글에서 구간만
            parent = self.state.project(fp["parent"]) or {}  # type: ignore[attr-defined]
            allsegs = (parent.get("footage") or {}).get("segs") or []
            a, b = fp["clip"]
            segs = [s for i, s in enumerate(allsegs) if a <= i <= b]
            quiet = [(x, y) for x, y in (parent.get("footage") or {}).get("quiet") or []]
            plan = {"drop": [], "fix": []}
            keep = keep_ranges(segs, set(), [q for q in quiet if segs and segs[0]["start"] <= q[0] <= segs[-1]["end"]],
                               segs[-1]["end"] + 0.4 if segs else total)
            keep = [(max(x, segs[0]["start"] - 0.2), y) for x, y in keep if y > segs[0]["start"]] if segs else keep
        else:
            job.step(0.05, "소리를 뽑아 받아쓰는 중이에요(제미니, 길이에 따라 1~5분)")
            segs = transcribe(key, extract_audio(src, work / "audio.mp3"), glossary)
            job.step(0.3, "말이 없는 곳을 찾는 중이에요")
            quiet = silences(src)
            job.step(0.4, "NG·되풀이·군말을 고르고 제목·설명을 쓰는 중이에요")
            rows = [{"i": i, "t": f"{s['start']:.1f}-{s['end']:.1f}", "text": s["text"]} for i, s in enumerate(segs)]
            plan = app.brain.ask_json(
                "너는 유튜브 편집자다. 대표님이 직접 찍은 영상의 받아쓴 글을 보고 편집 계획을 세운다.\n"
                "- drop: NG(말을 고쳐 다시 한 앞부분), 같은 말 되풀이, 군말만 있는 덩어리, 촬영 준비 잡담. 내용이 있는 말은 빼지 않는다.\n"
                "- fix: 받아쓰기가 틀린 낱말을 바르게(용어집을 따른다). 말 자체를 바꾸지 않는다.\n"
                "- title·hook: 극단적이고 궁금하게(대표님 방침), 그러나 영상 내용 그대로의 사실만.\n"
                "- chapters: 롱폼이면 장 나누기(첫 장은 i=0). shorts: 쇼츠로 터질 구간 1~3개(30~55초)."
                + (f"\n용어집: {', '.join(glossary)}" if glossary else "")
                + (f"\n잘 터지는 공식(참고):\n{app.cfg.get('viral_notes')}" if app.cfg.get("viral_notes") else ""),
                json.dumps(rows, ensure_ascii=False), PLAN_SCHEMA, effort="medium")
            for x in plan.get("fix") or []:
                if isinstance(x.get("i"), int) and 0 <= x["i"] < len(segs) and str(x.get("text") or "").strip():
                    segs[x["i"]]["text"] = str(x["text"]).strip()
            drop = {i for i in plan.get("drop") or [] if isinstance(i, int)}
            keep = keep_ranges(segs, drop, quiet, total)
        if not keep:
            raise RuntimeError("남길 구간이 없어요(받아쓴 말이 없거나 모두 빼기로 했어요).")
        job.step(0.5, "개인정보(전화번호·번호판·주소)가 보이는 곳을 찾는 중이에요")
        try:
            span_total = keep[-1][1] - keep[0][0]
            boxes = find_private(key, src, total, 5.0 if span_total > 60 else 3.0)
            boxes = [bx for bx in boxes if keep[0][0] - 2 <= bx["start"] <= keep[-1][1] + 2]
        except Exception as e:
            boxes = []
            job.step(note=f"개인정보 찾기를 못 했어요({str(e)[:80]}). 검수 때 직접 봐 주세요")
        job.step(0.62, "자르고 이어 붙이고 자막을 얹는 중이에요")
        out = work / f"{pid}.mp4"
        res = render(app, src, work, shape, segs, keep, boxes, [], out)
        problems = V.qa_check(out, app.cfg, shape)
        job.step(0.85, "썸네일 후보를 만드는 중이에요")
        r = V.renderer(app, shape)
        items = []
        hook = str(plan.get("hook") or p["title"])
        for k, frac in enumerate((0.15, 0.5)):
            fr = work / "thumbs" / f"frame{k}.jpg"
            fr.parent.mkdir(parents=True, exist_ok=True)
            run([media.ffmpeg_exe(), "-hide_banner", "-y", "-ss", f"{res['seconds'] * frac:.2f}", "-i", str(out),
                 "-frames:v", "1", str(fr)])
            name = f"thumbs/t{k}_f.jpg"
            design = V.thumb_design(app.cfg)          # 0.7.1: 이 채널 썸네일 디자인으로
            T.save(T.compose(Image.open(fr), hook, "top" if k == 0 else "bottom", r.look, shape, design=design),
                   work / name)
            items.append({"file": name, "text": hook, "layout": "top", "why": "영상 장면", "src": "영상 장면",
                          "design": design})
        sheet(out, res["seconds"], work / f"{pid}_장면.png", shape)
        chapters = []
        for c in plan.get("chapters") or []:
            if isinstance(c.get("i"), int) and 0 <= c["i"] < len(segs):
                t = remap(segs[c["i"]]["start"], keep)
                if t is not None:
                    chapters.append(f"{clock(0 if not chapters else t)} {c['name']}")
        desc = str(plan.get("description") or "")
        if len(chapters) >= 3 and shape == "long":
            desc += "\n\n" + "\n".join(chapters)
        script = {"title": str(plan.get("title") or p["title"])[:95], "hook": hook, "format": "qa",
                  "scenes": [{"kind": "point", "say": s["text"], "show": "", "source": -1} for s in segs][:400],
                  "description": desc, "hashtags": list(plan.get("hashtags") or [])[:5], "sources": [],
                  "as_of": now_iso()[:10], "risk": "low", "risk_reasons": []}
        made_shorts = []
        if shape == "long" and not fp.get("parent"):
            for c in (plan.get("shorts") or [])[:3]:
                a, b = c.get("first"), c.get("last")
                if not (isinstance(a, int) and isinstance(b, int) and 0 <= a <= b < len(segs)):
                    continue
                q = self.footage_new({"title": str(c.get("title") or "쇼츠")[:80], "shape": "short",
                                      "memo": f"내 영상 '{p['title']}'에서 뽑은 쇼츠 · {c.get('why', '')}"})
                self.state.update_project(q["id"], lambda x, a=a, b=b: x["footage"].update(  # type: ignore[attr-defined]
                    parent=pid, clip=[a, b], src=src.name, state="waiting"))
                made_shorts.append(q["id"])

        def done(q: dict[str, Any]) -> None:
            q["footage"].update(state="done", segs=segs, quiet=[list(x) for x in quiet], keep=[list(x) for x in keep],
                                boxes=boxes, chapters=chapters, shorts=made_shorts, at=now_iso())
            q["script"] = script
            q["video"] = {"file": out.name, "sheet": f"{pid}_장면.png", "seconds": res["seconds"], "problems": problems,
                          "engine": "footage", "shape": shape, "ai_images": 0, "music": {}, "at": now_iso(),
                          "cut": round(total - res["seconds"], 1), "blurred": len(boxes)}
            q["thumbs"] = {"items": items, "pick": 0, "chosen": None, "errors": [], "at": now_iso()}
            P.mark(q, "edit", READY, error="", note=(f"{total:.0f}초 → {res['seconds']:.0f}초로 다듬었어요 · "
                                                     f"자막 {len(segs)}줄 · 흐리게 {len(boxes)}곳"
                                                     + (f" · 쇼츠 카드 {len(made_shorts)}개" if made_shorts else "")))
        self.state.update_project(pid, done)  # type: ignore[attr-defined]
        for sid in made_shorts:                   # 뽑은 쇼츠는 이어서 만든다
            try:
                self.footage_start(sid)
            except Exception:
                pass
