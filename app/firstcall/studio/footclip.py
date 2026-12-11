"""0.7.2 대표님이 찍은 영상을 쇼츠·롱폼 장면에 넣는다.

2026-12-11 대표님(쭉쭉언니): "직접 찍은 사진·영상 올린 거 어떻게 편집되는지 확인하고 싶다." 예전에는 붙인 영상을
장면에 넣는 길이 없어서(사진만 됐다) 운동 영상이 하나도 안 들어간 쇼츠가 나올 뻔했다.

- 어떤 영상을 쓰나: 이 영상 카드 대화에 붙인 영상 + 이 편을 확정한 회의에 붙인 영상(+ 롱폼에서 뽑은 쇼츠면 롱폼 쪽 영상).
  쓰는 영상은 영상 카드 폴더(chat/)로 복사해 둔다.
- 한 번만 다듬기(foot/): 아이폰 HEVC·회전 정보가 있어도 같은 모양(H.264, 긴 쪽 1920 이하, 30fps)으로 바꿔 둔다.
  Claude 가 볼 장면 모음(몇 초마다 한 장, 시각 표시)도 같이 만든다.
- 구간 고르기: 연출 감독이 장면을 짠 뒤, Claude 가 장면 모음을 보고 말과 맞는 장면에 영상(몇 초부터)을 넣는다.
  대표님이 대화로 넣은 장면(clip_by='대표님')은 건드리지 않는다.
- 화면(render2): 세로 쇼츠에 가로 영상은 잘리지 않게 가운데 크게 놓고 위아래는 같은 영상을 흐리게 깐다.
  원래 소리는 작게 남긴다(목소리·배경음악 아래).
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont

from .. import media, qa
from ..render2 import grab_frame
from .research import _S, _obj
from .state import now_iso, read_json, write_json

VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm")
NAME_RE = re.compile(r"[0-9A-Za-z_\-]+\.(?:mp4|mov|m4v|webm)", re.I)
REL_RE = re.compile(r"chat/[0-9A-Za-z_\-]+\.(?:mp4|mov|m4v|webm)", re.I)
REF_RE = re.compile(r"^[PM]\d{8}-\d{2}$")
FOLDER = "foot"
MAX_SOURCES = 6                 # 한 편에 쓰는 대표님 영상(최근 것부터)
SHEET_FRAMES = 20               # 영상마다 Claude 가 보는 장면 수(1.5초마다, 많아야 20장)
META_V = 1                      # 다듬은 영상 정보 판(바꾸면 다시 다듬는다)
BY_OWNER = "대표님"             # 대표님이 대화로 넣은 장면(자동 고르기가 건드리지 않는다)
BY_AUTO = "자동"
KEEP = ("visual", "motion", "title", "items", "number", "image_prompt", "camera", "image")
CLIP_KEYS = ("clip", "clip_src", "clip_start", "clip_len", "clip_by", "clip_why")
Step = Callable[[str], None]


def is_video(name: str) -> bool:
    return Path(str(name or "")).suffix.lower() in VIDEO_EXT


def clock(sec: float) -> str:
    s = int(round(max(0.0, float(sec))))
    return f"{s // 60}:{s % 60:02d}"


# ---------------------------------------------------------------------- 1. 쓸 영상 모으기
def sources(app: Any, p: dict[str, Any], work: Path) -> list[str]:
    """이 영상 카드에서 쓸 대표님 영상(작업 폴더 안 상대 경로 'chat/…', 최근 것부터).

    회의·롱폼 쪽 영상은 이 카드의 chat/ 로 복사한다(편집실 대화에서도 보이고, 회의를 지워도 영상이 남게)."""
    found: dict[str, Path] = {}

    def take(folder: Path) -> None:
        if not folder.is_dir():
            return
        for f in folder.iterdir():
            if f.is_file() and NAME_RE.fullmatch(f.name) and f.name not in found:
                found[f.name] = f

    take(work / "chat")
    ms = p.get("meeting_script") or {}
    for ref in (ms.get("meeting"), ms.get("from_long")):
        if isinstance(ref, str) and REF_RE.fullmatch(ref):
            take(Path(app.paths.output) / ref / "chat")
    if not found:
        return []
    items = sorted(found.items(), key=lambda kv: kv[1].stat().st_mtime, reverse=True)[:MAX_SOURCES]
    (work / "chat").mkdir(parents=True, exist_ok=True)
    out = []
    for name, f in items:
        dst = work / "chat" / name
        if not dst.exists():
            shutil.copyfile(f, dst)
        out.append(f"chat/{name}")
    return out


# ---------------------------------------------------------------------- 2. 한 번만 다듬기
def _font(fonts_dir: Path | None, size: int) -> Any:
    for name in ("Pretendard-Bold.otf", "NotoSansKR-Bold.otf", "Paperlogy-7Bold.ttf", "NotoSansKR-Black.otf"):
        if fonts_dir and (fonts_dir / name).exists():
            try:
                return ImageFont.truetype(str(fonts_dir / name), size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:                                   # 옛 Pillow
        return ImageFont.load_default()


def prepare(work: Path, rel: str, fonts_dir: Path | None = None) -> dict[str, Any]:
    """붙인 영상을 쓸 수 있게 다듬는다(한 번만, foot/ 에 남긴다).

    돌려주는 값: {"src": 'chat/…', "clip": 'foot/….mp4', "seconds", "w", "h", "audio", "times": [...], "sheets": [...]}"""
    if not REL_RE.fullmatch(str(rel or "")):
        raise ValueError("붙인 영상 이름이 이상해요.")
    src = work / rel
    st = src.stat()
    stem = Path(rel).stem
    folder = work / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    meta_p = folder / f"{stem}.json"
    sig = f"{st.st_size}:{int(st.st_mtime)}:{META_V}"
    meta = read_json(meta_p)
    if isinstance(meta, dict) and meta.get("sig") == sig and (work / str(meta.get("clip") or "-")).is_file() \
            and all((work / s).is_file() for s in meta.get("sheets") or ["-"]):
        return meta
    info = qa.probe(src)
    if not info.get("video") or float(info.get("duration") or 0) < 0.3:
        raise RuntimeError(f"영상을 읽지 못했어요({Path(rel).name})")
    clip = f"{FOLDER}/{stem}.mp4"
    tmp = folder / f"{stem}.part.mp4"
    # 회전 정보(아이폰 세로·거꾸로)는 ffmpeg 가 풀어서 바로 선 모양으로 만든다. 긴 쪽 1920 이하, 30fps, H.264
    media.run_ffmpeg(["-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
                      "-vf", "scale=w='min(1920,iw)':h='min(1920,ih)':force_original_aspect_ratio=decrease,"
                             "scale=trunc(iw/2)*2:trunc(ih/2)*2,fps=30,format=yuv420p",
                      "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                      "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "44100",
                      "-movflags", "+faststart", str(tmp)])
    tmp.replace(work / clip)
    pi = qa.probe(work / clip)
    dur = float(pi.get("duration") or info.get("duration") or 0)
    w, h = int(pi.get("width") or info.get("width") or 0), int(pi.get("height") or info.get("height") or 0)
    times, sheets = _sheets(work, clip, stem, dur, w, h, fonts_dir)
    meta = {"sig": sig, "src": rel, "clip": clip, "seconds": round(dur, 2), "w": w, "h": h,
            "audio": bool(pi.get("audio")), "times": times, "sheets": sheets, "at": now_iso()}
    write_json(meta_p, meta)
    return meta


def _sheets(work: Path, clip: str, stem: str, dur: float, w: int, h: int,
            fonts_dir: Path | None) -> tuple[list[float], list[str]]:
    """장면 모음 한 장: 몇 초마다 한 장씩, 칸마다 왼쪽 위에 시각(분:초)."""
    n = max(4, min(SHEET_FRAMES, int(dur / 1.5) + 1))
    step = dur / n
    times = [round(step * (k + 0.5), 2) for k in range(n)]
    wide = w >= h
    tw = 300 if wide else 180
    th = max(2, int(round(tw * max(1, h) / max(1, w))))
    cols = 5 if wide else 7
    rows = math.ceil(n / cols)
    pad = 6
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad), (18, 18, 18))
    d = ImageDraw.Draw(sheet)
    font = _font(fonts_dir, 26 if wide else 22)
    for k, t in enumerate(times):
        x = pad + (k % cols) * (tw + pad)
        y = pad + (k // cols) * (th + pad)
        fr = grab_frame(work / clip, min(t, max(0.0, dur - 0.05)), tw)
        if fr is not None:
            sheet.paste(fr.resize((tw, th)), (x, y))
        label = clock(t)
        box = d.textbbox((0, 0), label, font=font)
        d.rectangle((x, y, x + (box[2] - box[0]) + 14, y + (box[3] - box[1]) + 12), fill=(0, 0, 0))
        d.text((x + 7, y + 6 - box[1]), label, font=font, fill=(255, 226, 64))
    name = f"{FOLDER}/{stem}_sheet.jpg"
    sheet.save(work / name, quality=85)
    return times, [name]


# ---------------------------------------------------------------------- 3. 장면에 넣기·빼기
def set_scene(d: dict[str, Any], i: int, meta: dict[str, Any], start: float, by: str = BY_AUTO,
              why: str = "") -> None:
    """장면 i 에 대표님 영상(몇 초부터)을 넣는다. 원래 연출은 _pre 에 남겨 둔다(되돌릴 수 있게)."""
    sc = d["scenes"][i]
    if sc.get("visual") != "footage" and "_pre" not in sc:
        sc["_pre"] = {k: copy.deepcopy(sc.get(k)) for k in KEEP if k in sc}
    seconds = float(meta.get("seconds") or 0)
    start = min(max(0.0, float(start or 0)), max(0.0, seconds - 0.3))
    sc.update(visual="footage", clip=str(meta["clip"]), clip_src=str(meta.get("src") or ""),
              clip_start=round(start, 2), clip_len=round(seconds, 2), clip_by=by, clip_why=str(why or "")[:160],
              motion="none", items=[], number="", camera="still", image="")


def unset_scene(sc: dict[str, Any]) -> None:
    """자동으로 넣은 영상을 빼고 원래 연출로 되돌린다."""
    pre = sc.pop("_pre", None)
    for k in CLIP_KEYS:
        sc.pop(k, None)
    if isinstance(pre, dict) and pre:
        sc.update(pre)
    if sc.get("visual") not in ("image", "motion"):
        sc["visual"] = "motion"
    if sc.get("visual") == "motion" and sc.get("motion") in (None, "", "none"):
        sc["motion"] = "keyword"


def owner_scene(sc: dict[str, Any]) -> bool:
    return sc.get("visual") == "footage" and bool(sc.get("clip")) and sc.get("clip_by") == BY_OWNER


def footage_scene(sc: dict[str, Any]) -> bool:
    return sc.get("visual") == "footage" and bool(sc.get("clip"))


def scene_len(spans: list[tuple[float, float]], total: float, i: int) -> float:
    if not spans or not 0 <= i < len(spans):
        return 0.0
    a = 0.0 if i == 0 else float(spans[i][0])
    b = float(spans[i + 1][0]) if i + 1 < len(spans) else float(total or spans[i][1])
    return max(0.0, b - a)


# ---------------------------------------------------------------------- 4. 구간 고르기(Claude)
MATCH_SCHEMA: dict[str, Any] = _obj({
    "what": {"type": "string", "description": "영상마다 무엇이 보이는지 한두 줄(동작 이름·장소, 몇 초쯤 무엇)"},
    "scenes": {"type": "array", "description": "대표님 영상을 넣을 장면. 넣지 않을 장면은 적지 않는다",
               "items": _obj({"scene": {"type": "integer", "description": "장면 번호(1부터)"},
                              "video": {"type": "integer", "description": "영상 번호(1부터)"},
                              "start": {"type": "number", "description": "그 장면에서 영상을 틀기 시작할 시각(초)"},
                              "why": _S})},
})

MATCH_HOW = (
    "너는 유튜브 편집자다. 대표님이 직접 찍은 영상을 대본 장면에 넣는다.\n"
    "- 영상마다 장면 모음 그림이 있다. 몇 초마다 한 장씩 뽑은 것이고, 칸 왼쪽 위 노란 숫자가 그 칸의 시각(분:초)이다.\n"
    "- 대표님은 자기 영상이 영상에 많이 들어가길 바란다. 말(내레이션)과 어긋나지 않으면 AI 그림·모션그래픽보다 대표님 영상을 쓴다.\n"
    "- 말이 가리키는 것이 영상에 보이는 장면에 넣는다(예: 동작을 설명하는 말 → 그 동작이 나오는 구간). "
    "영상에 없는 것(출근길·커피·숫자 그래프가 필요한 설명 등)을 말하는 장면에는 넣지 않는다.\n"
    "- start 는 그 장면에서 영상을 틀기 시작할 초다. 장면 길이만큼 이어서 나오니, 말과 맞는 움직임이 그 구간 안에 들게 고른다. "
    "이어지는 장면은 앞 장면이 끝난 곳 근처에서 이어 가거나 다른 움직임으로 넘어가고, 같은 구간을 되풀이하지 않는다.\n"
    "- 영상이 여러 개면 장면마다 가장 맞는 것을 고른다(video 는 1부터). '대표님이 넣은 영상' 장면은 고르지 않는다.\n"
    "- what 에는 영상마다 무엇이 보이는지 한두 줄(동작 이름·장소, 몇 초쯤 무엇)을 쓴다.\n"
)


def _img_block(path: Path, side: int = 1568) -> dict[str, Any] | None:
    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((side, side))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
        return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.b64encode(buf.getvalue()).decode("ascii")}}
    except Exception:
        return None


def _scene_kind(sc: dict[str, Any]) -> str:
    if footage_scene(sc):
        who = "대표님이 넣은 영상" if owner_scene(sc) else "대표님 영상"
        return f"{who}({clock(float(sc.get('clip_start') or 0))}부터)"
    if sc.get("visual") == "image":
        return "대표님이 넣은 사진" if str(sc.get("image_prompt") or "").strip().startswith("(") else "AI 그림"
    return f"모션그래픽({sc.get('motion') or 'keyword'})"


def ask_match(brain: Any, script: dict[str, Any], d: dict[str, Any], metas: list[dict[str, Any]], work: Path,
              spans: list[tuple[float, float]], total: float, notes: str = "") -> dict[str, Any]:
    lines = []
    for i, s in enumerate(script.get("scenes") or []):
        sc = (d.get("scenes") or [{}] * (i + 1))[i] if i < len(d.get("scenes") or []) else {}
        secs = scene_len(spans, total, i)
        lines.append(f"{i + 1}. ({secs:.1f}초) [말] {str(s.get('say') or '').strip()}"
                     + (f" | [화면 글자] {s.get('show')}" if s.get("show") else "")
                     + f" | 지금 연출: {_scene_kind(sc)}")
    blocks: list[dict[str, Any]] = [{"type": "text", "text": (
        f"[영상] {script.get('title', '')}\n"
        + (f"[대표님 메모]\n{notes}\n" if notes else "")
        + "[대본 장면]\n" + "\n".join(lines) + "\n\n[대표님이 찍은 영상]")}]
    for k, m in enumerate(metas, 1):
        shape = "가로" if int(m.get("w") or 0) >= int(m.get("h") or 0) else "세로"
        blocks.append({"type": "text", "text": f"영상 {k}: {Path(str(m.get('src') or '')).name} · "
                                               f"{float(m.get('seconds') or 0):.0f}초 · {shape} — 장면 모음"})
        for s in m.get("sheets") or []:
            b = _img_block(work / s)
            if b:
                blocks.append(b)
    return brain.ask_json_msgs(MATCH_HOW, [{"role": "user", "content": blocks}], MATCH_SCHEMA, effort="medium")


def assign(d: dict[str, Any], metas: list[dict[str, Any]], res: dict[str, Any],
           spans: list[tuple[float, float]], total: float) -> list[int]:
    """Claude 가 고른 장면에 영상을 넣는다. 지난번에 자동으로 넣은 영상은 먼저 되돌린다(대표님이 넣은 것은 그대로)."""
    scenes = d.get("scenes") or []
    for sc in scenes:
        if footage_scene(sc) and not owner_scene(sc):
            unset_scene(sc)
    used: list[int] = []
    for x in res.get("scenes") or []:
        try:
            i, k = int(x.get("scene") or 0) - 1, int(x.get("video") or 0) - 1
            start = float(x.get("start") or 0)
        except (TypeError, ValueError):
            continue
        if not (0 <= i < len(scenes) and 0 <= k < len(metas)) or i in used or owner_scene(scenes[i]):
            continue
        meta = metas[k]
        secs = float(meta.get("seconds") or 0)
        need = scene_len(spans, total, i)
        if need and start + need > secs:              # 장면이 끝나기 전에 영상이 끝나지 않게 앞당긴다
            start = max(0.0, secs - need)
        set_scene(d, i, meta, start, BY_AUTO, str(x.get("why") or ""))
        used.append(i)
    return sorted(used)


def add_thumb(d: dict[str, Any], scene: int) -> None:
    """대표님 영상 장면으로 썸네일 후보를 하나 더한다(진짜 장면이 AI 그림보다 믿음이 간다)."""
    th = d.get("thumbs")
    if not isinstance(th, list) or not th:
        return
    th[:] = [t for t in th if not t.get("from_foot")]
    pick = d.get("pick", 0)
    base = th[pick] if isinstance(pick, int) and 0 <= pick < len(th) else th[0]
    new = copy.deepcopy(base)
    new.update(scene=int(scene), prompt="", card_scene=-1, why="대표님이 찍은 영상 장면", from_foot=True)
    th.append(new)


def should_apply(p: dict[str, Any], d: dict[str, Any], replanned: bool) -> bool:
    """영상 고르기를 할 때: 처음 만드는 카드(영상이 아직 없다), 연출을 새로 짰을 때, 전에 고른 적이 있는 카드(붙인 영상이
    바뀌었으면 다시 고른다). 0.7.2 전에 영상까지 다 만든 카드는 자막 하나 고치다가 장면이 통째로 바뀌지 않게 건드리지 않는다."""
    return bool(replanned or not p.get("video") or isinstance(d.get("footage"), dict))


def _sig(script_sig: str, srcs: list[str], work: Path) -> str:
    parts = [script_sig] + [f"{r}:{(work / r).stat().st_size if (work / r).exists() else 0}" for r in srcs]
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:16]


def apply(app: Any, p: dict[str, Any], d: dict[str, Any], work: Path, spans: list[tuple[float, float]],
          total: float, script_sig: str, step: Step | None = None) -> str:
    """연출안 d 에 대표님 영상을 넣는다(쓸 영상이 있을 때만). 돌려주는 값: 제작 기록에 남길 짧은 글(없으면 빈 글)."""
    try:
        srcs = sources(app, p, work)
    except OSError as e:
        return f"대표님 영상을 가져오지 못했어요({str(e)[:80]})"
    if not srcs or not d.get("scenes"):
        return ""
    sig = _sig(script_sig, srcs, work)
    old = d.get("footage") if isinstance(d.get("footage"), dict) else {}
    if old.get("sig") == sig:
        return ""
    if step:
        step("대표님이 찍은 영상을 다듬는 중이에요")
    metas, errs = [], []
    for rel in srcs:
        try:
            metas.append(prepare(work, rel, Path(app.paths.fonts)))
        except Exception as e:
            errs.append(f"{Path(rel).name}: {str(e)[:120]}")
    if not metas:
        d["footage"] = {"sig": sig, "n": 0, "errors": errs, "at": now_iso()}
        return "대표님 영상을 읽지 못했어요: " + "; ".join(errs[:2])
    if step:
        step("대표님 영상을 보고 장면마다 맞는 구간을 고르는 중이에요")
    notes = "\n".join(f"- {x}" for x in ((p.get("meeting_script") or {}).get("notes") or []))
    try:
        res = ask_match(app.brain, p["script"], d, metas, work, spans, total, notes)
    except Exception as e:
        return f"대표님 영상을 장면에 넣지 못했어요(Claude 에게 답을 받지 못했어요: {type(e).__name__})"
    used = assign(d, metas, res, spans, total)
    d["footage"] = {"sig": sig, "n": len(used), "what": str(res.get("what") or "")[:800], "sources": srcs,
                    "errors": errs, "at": now_iso()}
    if used:
        add_thumb(d, used[0])
        return f"대표님 영상을 {len(used)}개 장면에 넣었어요({', '.join(str(i + 1) + '번' for i in used)})"
    return "대표님 영상과 말이 맞는 장면을 찾지 못했어요. 장면 고치기에서 직접 넣을 수 있어요"


def put(work: Path, d: dict[str, Any], i: int, rel: str, start: float, fonts_dir: Path | None = None,
        why: str = "대표님이 넣으라고 하셨어요") -> dict[str, Any]:
    """대표님이 대화로 '이 영상 3번 장면에 넣어 줘'라고 한 것: 그 장면에 영상을 넣는다(자동 고르기가 건드리지 않게)."""
    meta = prepare(work, rel, fonts_dir)
    d = copy.deepcopy(d)
    set_scene(d, i, meta, start, BY_OWNER, why)
    ch = d.setdefault("changed", [])
    if i not in ch:
        ch.append(i)
    return d
