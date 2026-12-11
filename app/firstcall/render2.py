"""0.5.1 영상 엔진: 장면마다 그림(제미니)이나 모션그래픽을 깔고 자막·효과음·배경음악을 얹는다.

- 쇼츠(세로 1080x1920)와 롱폼(가로 1920x1080)을 같은 방법으로 만든다.
- 장면마다 영상 조각을 따로 만들어 둔다(작업 폴더의 segments). 다시 만들 때는 바뀐 장면만 새로 만든다.
- 마지막에 조각을 이어 붙이면서 채널 이름·표시 문구·진행 막대와 소리(목소리·효과음·배경음악)를 한 번에 얹는다.
- 만드는 동안 지금 만드는 화면을 작게(live.jpg) 남겨서 스튜디오 화면이 보여 준다.

장면 연출안(direction.scenes[i]) 한 칸:
  visual  image(그림) | motion(모션그래픽) | footage(현장 영상)
  motion  모션그래픽 틀(motion.TEMPLATES) 또는 none. 그림 장면에 틀을 고르면 그림을 어둡게 깔고 그 위에 그린다
  title / items / number  화면 글자(대본에 있는 말만)
  image   작업 폴더 안 그림 파일 이름(제미니가 그린 것)
  camera  그림 움직임: zoom_in zoom_out pan_left pan_right pan_up pan_down still
  sfx     장면이 바뀔 때 소리: whoosh pop ding boom tick buzz riser none
  drop    true 면 이 장면 시작에서 배경음악을 잠깐 멈춘다(반전)
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from . import look as LK
from . import media, motion, picfix, sfx, textfit
from .render import VIDEO_EXT, Renderer
from .script import plain, split_highlight

ENGINE = "2.1"          # 화면 배치가 바뀌면 올린다(장면 조각을 새로 만든다)
SHAPES = {"short": (1080, 1920), "long": (1920, 1080)}
SHAPE_KO = {"short": "세로 쇼츠", "long": "가로 롱폼"}
CAMERAS = ("zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "still")
CAMERA_KO = {"zoom_in": "다가가기", "zoom_out": "물러나기", "pan_left": "왼쪽으로", "pan_right": "오른쪽으로",
             "pan_up": "위로", "pan_down": "아래로", "still": "멈춤"}
VISUALS = ("image", "motion", "footage")
SFX_CHOICES = ("whoosh", "pop", "ding", "boom", "tick", "buzz", "riser", "none")
PUNCH_FRAMES = 5
Progress = Callable[[float, str], None]


def shape_size(shape: str) -> tuple[int, int]:
    return SHAPES.get(shape, SHAPES["short"])


def file_sig(path: Path | None) -> str:
    if not path or not path.exists():
        return ""
    st = path.stat()
    return f"{path.name}:{st.st_size}:{int(st.st_mtime)}"


def highlights(*texts: str) -> list[str]:
    """*강조* 로 표시한 말(자막에서 같은 말이 나오면 색을 입힌다)."""
    out: list[str] = []
    for t in texts:
        for seg, hl in split_highlight(str(t or "")):
            seg = seg.strip()
            if hl and len(seg) >= 2 and seg not in out:
                out.append(seg)
    return out


def norm_scene(plan: dict[str, Any] | None, scene: dict[str, Any], script: dict[str, Any], idx: int,
               has_footage: bool = False) -> dict[str, Any]:
    """연출안 한 칸을 안전한 모양으로 다듬는다(모르는 값은 기본값으로)."""
    p = dict(plan or {})
    vis = p.get("visual") if p.get("visual") in VISUALS else "motion"
    # 0.7.2: 대표님이 찍은 영상(clip: 작업 폴더 안 'foot/….mp4')을 넣은 장면. 없으면 예전처럼 footage 폴더의 현장 영상
    clip = str(p.get("clip") or "") if vis == "footage" else ""
    if vis == "footage" and not has_footage and not clip:
        vis = "motion"
    tmpl = p.get("motion") if p.get("motion") in motion.TEMPLATES else "none"
    if clip:
        tmpl = "none"                             # 대표님 영상 위에는 틀을 그리지 않는다(사람·동작을 가린다)
    if vis == "motion" and tmpl == "none":
        tmpl = "cta" if scene.get("kind") == "cta" else "keyword"
    title = str(p.get("title") or "").strip()
    # 0.6.1 보완: 대표님이 넣은 그림(캡처·회의 그림, 그림 설명이 '('로 시작)은 대본 화면 글자를 띠로 얹지 않는다 —
    # 띠가 캡처 아래쪽(업체 목록 등)을 가린다. 띠가 필요하면 장면 고치기에서 제목을 적으면 된다
    inserted = vis == "image" and str(p.get("image_prompt") or "").strip().startswith("(")
    if not title and not inserted:
        title = (script.get("hook") if idx == 0 else "") or scene.get("show", "")
    items = [str(x).strip()[:40] for x in (p.get("items") or []) if str(x).strip()][:6]
    out = {
        "visual": vis, "motion": tmpl, "title": title[:60], "items": items,
        "number": str(p.get("number") or "").strip()[:24],
        "image": str(p.get("image") or ""),
        "image_prompt": str(p.get("image_prompt") or "")[:1200],
        "camera": p.get("camera") if p.get("camera") in CAMERAS else ("zoom_in" if idx % 2 == 0 else "pan_right"),
        "sfx": p.get("sfx") if p.get("sfx") in SFX_CHOICES else ("boom" if idx == 0 else "whoosh"),
        "drop": bool(p.get("drop")),
        "start": max(0, int(p.get("start") or 0)),
    }
    if clip:                                     # 영상 장면에만 붙인다(다른 장면의 조각 열쇠가 바뀌지 않게)
        try:
            out["clip_start"] = round(max(0.0, float(p.get("clip_start") or 0)), 2)
        except (TypeError, ValueError):
            out["clip_start"] = 0.0
        out["clip"] = clip
        g = LK._num(p.get("orig_gain"))
        if g is not None:                        # 0.7.3 이 장면만 원래 소리 크기(없으면 영상 전체 값)
            out["orig_gain"] = round(min(LK.ORIG_MAX, max(0.0, g)), 3)
    return out


# ---------------------------------------------------------------------- 0.7.2 대표님 영상
FOOT_GAIN = LK.ORIG_DEFAULT   # 대표님 영상의 원래 소리(목소리·배경음악 아래로 작게). 0.7.3: 영상·장면마다 바꿀 수 있다


def grab_frame(path: Path, t: float, width: int = 0) -> Image.Image | None:
    """영상에서 t 초의 한 장(RGB). 못 뽑으면 None."""
    cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, float(t)):.3f}",
           "-i", str(path), "-frames:v", "1"]
    if width:
        cmd += ["-vf", f"scale={int(width)}:-2"]
    cmd += ["-f", "image2pipe", "-vcodec", "png", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=60, **media.no_window())
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    try:
        import io

        im = Image.open(io.BytesIO(proc.stdout))
        im.load()
        return im.convert("RGB")
    except Exception:
        return None


def mix_audio(voice: int, fx: int, bgm: int | None, orig: int | None, sfx_volume: float) -> str:
    """소리 섞기(ffmpeg filter): 목소리(크기 맞춤) + 효과음 + 배경음악(목소리 나올 때 낮춤) + 대표님 영상 원래 소리(0.7.2).
    입력 번호를 받는다. 대표님 영상 소리가 없으면 예전과 똑같은 글이 나온다."""
    af = f"[{voice}:a]aresample=44100,loudnorm=I=-15:TP=-1.5:LRA=11,aresample=44100,aformat=channel_layouts=stereo"
    af += ",asplit=2[voice][vsc];" if bgm is not None else "[voice];"
    af += f"[{fx}:a]aresample=44100,aformat=channel_layouts=stereo,volume={sfx_volume:.2f}[fx];"
    mix = ["[voice]", "[fx]"]
    if bgm is not None:
        af += (f"[{bgm}:a]aresample=44100,aformat=channel_layouts=stereo[bg0];"
               "[bg0][vsc]sidechaincompress=threshold=0.02:ratio=6:attack=25:release=350[bgd];")
        mix.append("[bgd]")
    if orig is not None:
        af += f"[{orig}:a]aresample=44100,aformat=channel_layouts=stereo[og];"
        mix.append("[og]")
    return af + "".join(mix) + f"amix=inputs={len(mix)}:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[a]"


def footage_sound(parts: list[tuple[Any, ...]], total: float, gain: float = FOOT_GAIN) -> np.ndarray | None:
    """영상 장면마다 대표님 영상의 원래 소리를 그 자리에 작게 깐다. parts: (장면 시작 초, 길이, 영상, 영상 몇 초부터[, 크기]).
    0.7.3: 다섯째 값이 있으면 그 장면만 그 크기(0 이면 그 장면은 소리를 안 깐다)."""
    if not parts or total <= 0:
        return None
    n = int(total * sfx.SR)
    out = np.zeros((n, 2), dtype=np.float32)
    got = False
    for part in parts:
        t0, dur, clip, start = part[:4]
        g = float(part[4]) if len(part) > 4 and part[4] is not None else gain
        if g <= 0.0005:
            continue
        cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, start):.3f}",
               "-t", f"{max(0.05, dur):.3f}", "-i", str(clip), "-vn", "-f", "f32le", "-ac", "2", "-ar", str(sfx.SR), "-"]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=120, **media.no_window())
        except (OSError, subprocess.SubprocessError):
            continue
        if proc.returncode != 0 or len(proc.stdout) < 8:
            continue
        x = np.frombuffer(proc.stdout[: len(proc.stdout) // 8 * 8], dtype="<f4").reshape(-1, 2).copy()
        fade = min(len(x) // 4, int(0.06 * sfx.SR))
        if fade > 0:                              # 장면이 바뀔 때 '딱' 소리가 나지 않게
            ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)[:, None]
            x[:fade] *= ramp
            x[-fade:] *= ramp[::-1]
        i = int(max(0.0, t0) * sfx.SR)
        j = min(n, i + len(x))
        if j > i:
            out[i:j] += x[: j - i] * g
            got = True
    return np.clip(out, -1, 1) if got else None


# ---------------------------------------------------------------------- 바탕
class _Drift:
    """모션 장면 바탕: 브랜드 색 바탕이 천천히 아래로 흐른다."""

    def __init__(self, look: motion.Look, seed: int, n: int):
        self.W, self.H, self.n = look.W, look.H, n
        self.D = int(look.H * 0.06)
        tall = motion.Look(look.W, look.H + self.D, look.fonts, look.theme, look.top)
        self.img = motion.backdrop(tall, seed)

    def at(self, k: int) -> Image.Image:
        off = int(self.D * k / max(1, self.n - 1))
        return self.img.crop((0, off, self.W, off + self.H))


class _BlurDrift:
    """모션 장면 바탕(사진이 있는 영상): 영상 속 사진을 크게 흐리고 어둡게 깔아 사진 장면과 어울리게 한다.
    브랜드 색을 살짝 섞고, 천천히 아래로 흐른다."""

    def __init__(self, img: Image.Image, look: motion.Look, n: int):
        W, H = look.W, look.H
        self.W, self.H, self.n = W, H, n
        self.D = int(H * 0.05)
        src = picfix.unband(img.convert("RGB"))
        small = ImageOps.fit(src, (max(8, W // 8), max(8, (H + self.D) // 8)), Image.BILINEAR)
        small = small.filter(ImageFilter.GaussianBlur(4))
        big = small.resize((W, H + self.D), Image.BILINEAR)
        big = ImageEnhance.Color(ImageEnhance.Brightness(big).enhance(0.4)).enhance(0.85)
        tint = Image.new("RGB", big.size, look.c("accent")[:3])
        self.img = Image.blend(big, tint, 0.12).convert("RGBA")

    def at(self, k: int) -> Image.Image:
        off = int(self.D * k / max(1, self.n - 1))
        return self.img.crop((0, off, self.W, off + self.H))


class _Plain:
    """현장 영상 장면: 바탕은 ffmpeg 가 깔고 파이썬은 투명한 그림만 보낸다."""

    def __init__(self, W: int, H: int):
        self.blank = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    def at(self, k: int) -> Image.Image:
        return self.blank.copy()


class _Still:
    """0.7.2 영상 장면의 미리 보기(장면 그림 모음·썸네일): 영상 한 장을 영상과 같은 배치로."""

    def __init__(self, img: Image.Image):
        self.img = img.convert("RGBA")

    def at(self, k: int) -> Image.Image:
        return self.img.copy()


class _KenBurns:
    """그림 장면 바탕: 그림이 천천히 다가가거나 흐른다. 화면과 비율이 많이 다르면 흐린 그림을 뒤에 깐다."""
    Z = 1.18

    def __init__(self, img: Image.Image, W: int, H: int, camera: str, n: int, dim: float = 0.0):
        self.W, self.H, self.n, self.camera = W, H, n, camera
        src = picfix.unband(img.convert("RGB"))          # 위·아래 흐린 띠가 붙은 그림은 가운데만
        if dim > 0:
            src = ImageEnhance.Brightness(src).enhance(1 - dim)
        ar_src, ar_dst = src.width / src.height, W / H
        self.contain = abs(math.log(ar_src / ar_dst)) > 0.3
        if self.contain:
            back = ImageOps.fit(src, (max(8, W // 6), max(8, H // 6)), Image.BILINEAR)
            back = back.filter(ImageFilter.GaussianBlur(6)).resize((W, H), Image.BILINEAR)
            self.back = ImageEnhance.Brightness(back).enhance(0.5).convert("RGBA")
            scale = min(W / src.width, H / src.height)
            self.fw, self.fh = int(src.width * scale), int(src.height * scale)
            self.fg = src.resize((int(self.fw * 1.08), int(self.fh * 1.08)), Image.LANCZOS).convert("RGBA")
        else:
            self.big = ImageOps.fit(src, (int(W * self.Z), int(H * self.Z)), Image.LANCZOS).convert("RGBA")

    def at(self, k: int) -> Image.Image:
        u = k / max(1, self.n - 1)
        if self.contain:
            s = {"zoom_out": 1.08 - 0.08 * u, "still": 1.03}.get(self.camera, 1.0 + 0.08 * u)
            FW, FH = self.fg.size
            bw, bh = FW / s, FH / s
            x0, y0 = (FW - bw) / 2, (FH - bh) / 2
            piece = self.fg.resize((self.fw, self.fh), Image.BILINEAR, box=(x0, y0, x0 + bw, y0 + bh))
            out = self.back.copy()
            out.alpha_composite(piece, ((self.W - self.fw) // 2, (self.H - self.fh) // 2))
            return out
        BW, BH = self.big.size
        cam = self.camera
        if cam in ("zoom_in", "zoom_out"):
            s = 1.0 + 0.12 * (u if cam == "zoom_in" else 1 - u)
            bw, bh = BW / s, BH / s
            x0, y0 = (BW - bw) / 2, (BH - bh) / 2
        elif cam in ("pan_left", "pan_right", "pan_up", "pan_down"):
            s = 1.1
            bw, bh = BW / s, BH / s
            v = u if cam in ("pan_right", "pan_down") else 1 - u
            if cam in ("pan_left", "pan_right"):
                x0, y0 = (BW - bw) * v, (BH - bh) / 2
            else:
                x0, y0 = (BW - bw) / 2, (BH - bh) * v
        else:
            s = 1.04
            bw, bh = BW / s, BH / s
            x0, y0 = (BW - bw) / 2, (BH - bh) / 2
        return self.big.resize((self.W, self.H), Image.BILINEAR, box=(x0, y0, x0 + bw, y0 + bh))


# ---------------------------------------------------------------------- 장면 하나
class _Scene:
    def __init__(self, r: "Renderer2", script: dict[str, Any], plan: dict[str, Any], idx: int, n: int,
                 evs: list[dict[str, Any]], work: Path, still: bool = False):
        self.r, self.idx, self.n = r, idx, max(1, n)
        W, H = r.W, r.H
        self.dur = self.n / r.fps
        scene = script["scenes"][idx]
        vis, tmpl = plan["visual"], plan["motion"]
        img_path = work / plan["image"] if plan.get("image") else None
        self.footage: Path | None = None
        self.foot_user = False                    # 0.7.2 대표님이 찍은 영상 장면(어둡게 누르지 않고, 원래 소리를 작게 남긴다)
        self.foot_start = 0.0
        self.foot_fit = "cover"
        if vis == "image" and img_path is not None and img_path.exists():
            try:
                pic = Image.open(img_path)
                pic.load()
                self.bg: Any = _KenBurns(pic, W, H, plan["camera"], self.n, 0.42 if tmpl != "none" else 0.1)
            except Exception:
                vis = "motion"
        elif vis == "image":
            vis = "motion"                        # 그림을 못 그렸으면 같은 글자로 모션그래픽
        if vis == "footage" and plan.get("clip"):
            clip = work / plan["clip"]
            pic = None
            if clip.exists():
                self.foot_user = True
                self.foot_start = float(plan.get("clip_start") or 0)
                self.foot_fit = r.foot_fit(clip)
                if still:                         # 미리 보기는 영상 한 장을 영상과 같은 배치로
                    pic = r.foot_frame(clip, self.foot_start + min(0.6, self.dur / 2))
                    if pic is not None:
                        self.bg = _Still(pic)
                else:
                    self.footage = clip
                    self.bg = _Plain(W, H)
            if self.footage is None and pic is None:
                vis = "motion"                    # 영상 파일이 없어졌으면 같은 글자로 모션그래픽
                self.foot_user = False
                if tmpl == "none":
                    tmpl = "keyword"
        elif vis == "footage":
            self.footage = r.pick_footage(f"{idx}:{plan.get('title', '')}")
            if self.footage is None:
                vis = "motion"
            else:
                self.bg = _Plain(W, H)
        dark_bg = vis != "motion"
        if vis == "motion":
            if tmpl == "none":
                tmpl = "keyword"
            bd = work / plan["_backdrop"] if plan.get("_backdrop") else None
            self.bg = None
            if bd is not None and bd.exists():          # 사진이 있는 영상: 그 사진을 흐리게 깔아 어울리게
                try:
                    pic = Image.open(bd)
                    pic.load()
                    self.bg = _BlurDrift(pic, r.look, self.n)
                    dark_bg = True
                except Exception:
                    self.bg = None
            elif plan.get("_bdclip"):                   # 0.7.2 대표님 영상만 있는 영상: 가까운 영상 장면을 흐리게 깐다
                try:
                    rel, t = plan["_bdclip"]
                    raw = r.foot_raw(work / str(rel), float(t)) if (work / str(rel)).exists() else None
                    if raw is not None:
                        self.bg = _BlurDrift(raw, r.look, self.n)
                        dark_bg = True
                except Exception:
                    self.bg = None
            if self.bg is None:
                self.bg = _Drift(r.look, idx * 7 + 3, self.n)
        self.vis, self.tmpl = vis, tmpl
        gp = dict(plan)
        if tmpl == "cta":
            gp["_channel"] = r.channel_card()
        look = motion.on_media(r.look) if dark_bg else r.look      # 사진·흐린 사진 위에서는 흰 글자
        self.graphic = motion.build(tmpl, look, gp, self.dur) if tmpl != "none" else None
        self.settle = float(getattr(self.graphic, "settle", 0.0)) if self.graphic else 0.0
        self.cues = [(float(a), str(b)) for a, b in getattr(self.graphic, "cues", [])] if self.graphic else []
        self.title: tuple[Image.Image, float, float] | None = None
        if self.graphic is None and plan.get("title"):
            self.title = r.title_layer(plan["title"], hook=idx == 0)
            self.settle = max(self.settle, 0.45)
        base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if dark_bg:
            base.alpha_composite(r.shade())
            if self.title is not None:                       # 큰 글자 뒤를 한 번 더 어둡게
                lay, _, cy = self.title
                base.alpha_composite(r.scrim(cy, lay.height))
            elif self.graphic is not None:
                x0, y0, x1, y1 = r.look.box
                base.alpha_composite(r.scrim((y0 + y1) / 2, (y1 - y0) * 0.8, strength=90))
        src = r.source_layer(script, scene)
        if src is not None:
            base.alpha_composite(src[0], src[1])
        self.base = base
        self.keys = highlights(scene.get("show", ""), plan.get("title", ""))
        self.evs = evs
        self._caps: dict[int, tuple[Image.Image, int, int]] = {}
        self._cache: dict[int, Image.Image] = {}
        self._settled_graphic: Image.Image | None = None

    def caption(self, j: int) -> tuple[Image.Image, int, int]:
        if j not in self._caps:
            self._caps[j] = self.r.caption_tight(self.evs[j]["text"], self.keys)
        return self._caps[j]

    def event_at(self, k: int) -> int:
        j = 0
        for i, ev in enumerate(self.evs):
            if ev["k0"] <= k:
                j = i
        return j

    def overlay(self, k: int) -> Image.Image:
        t = k / self.r.fps
        j = self.event_at(k) if self.evs else -1
        since = k - self.evs[j]["k0"] if j >= 0 else 99
        settled = t >= self.settle and since >= 4
        if settled and j in self._cache:
            return self._cache[j]
        ov = self.base.copy()
        W, H = self.r.W, self.r.H
        if self.title is not None:
            lay, cx, cy = self.title
            a = motion.progress(t, 0.0, 0.35)
            sc = 0.75 + 0.25 * motion.ease_back(a) if self.idx == 0 else 1.0
            dy = 0 if self.idx == 0 else (1 - motion.ease_out(a)) * 40
            ov.alpha_composite(motion.scaled(lay, sc, (cx, cy + dy), (W, H), alpha=min(1.0, a * 1.6)))
        if self.graphic is not None:
            if t >= self.settle:
                if self._settled_graphic is None:
                    self._settled_graphic = self.graphic(self.settle)
                ov.alpha_composite(self._settled_graphic)
            else:
                ov.alpha_composite(self.graphic(t))
        if j >= 0:
            lay, x, y = self.caption(j)
            if since < 4:
                kk = motion.ease_back((since + 1) / 4)
                ov.alpha_composite(motion.scaled(lay, 0.86 + 0.14 * kk, (x + lay.width / 2, y + lay.height / 2),
                                                 (W, H), alpha=min(1.0, 0.4 + 0.6 * (since + 1) / 4)))
            else:
                ov.alpha_composite(lay, (x, y))
        if settled:
            self._cache[j] = ov
        return ov

    def frame(self, k: int) -> Image.Image:
        img = self.bg.at(k)
        if img.mode != "RGBA":
            img = img.convert("RGBA")
        img.alpha_composite(self.overlay(k))
        if self.idx > 0 and k < PUNCH_FRAMES and self.footage is None:     # 장면이 바뀔 때 살짝 튀어 들어온다
            z = 1.07 - 0.07 * motion.ease_out((k + 1) / PUNCH_FRAMES)
            W, H = self.r.W, self.r.H
            bw, bh = W / z, H / z
            img = img.resize((W, H), Image.BILINEAR, box=((W - bw) / 2, (H - bh) / 2, (W + bw) / 2, (H + bh) / 2))
        return img


# ---------------------------------------------------------------------- 렌더러
class Renderer2(Renderer):
    def __init__(self, cfg: dict[str, Any], fonts_dir: Path, footage_dir: Path | None = None,
                 bgm_dir: Path | None = None, shape: str = "short", logo: Path | None = None):
        super().__init__(cfg, fonts_dir, footage_dir, bgm_dir)
        v = cfg.get("video") or {}
        self.logo = logo if logo is not None and Path(logo).exists() else None
        self.dark_video: bool | None = None          # plans() 가 정한다: 사진이 들어간 영상이면 어두운 화면
        self.shape = shape if shape in SHAPES else "short"
        self.W, self.H = shape_size(self.shape)
        self.fonts_dir = fonts_dir
        self.ai_mark = str(v.get("ai_mark") or "").strip()      # 맨 밑 작은 'AI 영상입니다'(2026-12-06)
        top = (400 if self.disclosure else 330) if self.shape == "short" else (130 if self.disclosure else 120)
        prefer = str(((v.get("brand") or {}).get("font")) or "")
        self.look = motion.Look(self.W, self.H, motion.FontSet.find(fonts_dir, prefer), dict(self.theme or {}), top)
        self.sfx_volume = float(v.get("sfx_volume", 0.55))
        self.music_on = str(v.get("music", "auto")) != "off"
        self.music_db = float(v.get("music_db", -22))
        self.music_file = ""                                  # 0.7.3 영상마다 고른 곡(없으면 분위기로 고른다)
        self.orig_gain = FOOT_GAIN                            # 0.7.3 대표님 영상 원래 소리 크기
        self._cfg_video = v
        s = self.look.s
        # 자막 자리: 쇼츠는 출처 표시(1192~1244) 아래에서 시작해 아래로 자란다(2줄이어도 출처와 안 겹친다).
        # 롱폼은 화면 아래 끝에서 위로 자란다.
        if self.shape == "short":
            self.cap_cx, self.cap_cy, self.cap_w, self.cap_size = 510, 1300, 820, 64
            self.cap_top = 1272
        else:
            self.cap_cx, self.cap_cy, self.cap_w, self.cap_size = self.W // 2, self.H - 150, 1500, 58
            self.cap_top = None
        self.cap_base, self.cap_top_base, self.cap_lift = self.cap_size, self.cap_top, 0
        self.cap_color: tuple[int, int, int] = (255, 255, 255)
        self.cap_hl: tuple[int, int, int] | None = None      # None = 채널 강조색(테마)
        self.look_now: dict[str, Any] = LK.merged(v, None)
        self.apply_look(self.look_now)
        self._shade: Image.Image | None = None
        self._foot_size: dict[str, tuple[int, int]] = {}             # 0.7.2 대표님 영상 크기·뽑은 장면(한 번만)
        self._foot_raw: dict[tuple[str, float], Image.Image | None] = {}
        del s

    # ------------------------------------------------------------------ 0.7.3 자막·소리 모양
    def apply_look(self, lk: dict[str, Any]) -> None:
        """자막(크기·색·높이)과 소리(배경음악·원래 소리·효과음) 값을 렌더러에 넣는다(look.merged 가 다듬은 값)."""
        self.look_now = lk
        cap, mix = lk["caption"], lk["mix"]
        self.cap_size = max(20, int(round(self.cap_base * float(cap["scale"]))))
        self.cap_color = LK.rgb(cap["color"])
        self.cap_hl = LK.rgb(cap["hl"]) if cap.get("hl") else None
        y = int(cap.get("y") or 0)
        if self.cap_top_base is not None:                     # 쇼츠: 위쪽 기준 자리에서 옮긴다(화면 밖으로는 안 나가게)
            self.cap_top = int(min(self.H - 120 - self.cap_size * 3, max(760, self.cap_top_base + y)))
            self.cap_lift = 0
        else:                                                 # 롱폼: 아래 끝에서 위로만 올린다
            self.cap_lift = int(max(0, min(360, -y)))
        self.music_on = str(self._cfg_video.get("music", "auto")) != "off" and mix["music"] != "off"
        self.music_db = float(mix["music_db"])
        self.music_file = str(mix.get("music_file") or "")
        self.sfx_volume = float(mix["sfx"])
        self.orig_gain = float(mix["orig"])

    def cap_sig(self) -> list[Any] | None:
        """자막 모양이 기본과 다르면 장면 조각 열쇠에 넣을 값(기본이면 None: 예전 조각을 그대로 쓴다)."""
        cap = self.look_now["caption"]
        return None if LK.caption_is_default(cap) else [self.cap_size, list(self.cap_color),
                                                         list(self.cap_hl) if self.cap_hl else None,
                                                         self.cap_top, self.cap_lift]

    # ------------------------------------------------------------------ 0.7.2 대표님 영상
    def foot_fit(self, clip: Path) -> str:
        """영상 배치: 화면과 비율이 비슷하면 꽉 채우고(cover), 많이 다르면(세로 쇼츠에 가로 영상) 잘리지 않게 가운데(contain)."""
        key = str(clip)
        if key not in self._foot_size:
            try:
                from . import qa

                info = qa.probe(Path(clip))
                self._foot_size[key] = (int(info.get("width") or 0), int(info.get("height") or 0))
            except Exception:
                self._foot_size[key] = (0, 0)
        w, h = self._foot_size[key]
        if not w or not h:
            return "cover"
        return "contain" if abs(math.log((w / h) / (self.W / self.H))) > 0.3 else "cover"

    def foot_raw(self, clip: Path, t: float) -> Image.Image | None:
        key = (str(clip), round(float(t), 2))
        if key not in self._foot_raw:
            self._foot_raw[key] = grab_frame(Path(clip), t, 1920)
        im = self._foot_raw[key]
        return im.copy() if im is not None else None

    def foot_frame(self, clip: Path, t: float) -> Image.Image | None:
        """영상 장면 한 장을 실제 영상과 같은 배치로(미리 보기·썸네일). ffmpeg 배치(_encode)와 맞춘다."""
        src = self.foot_raw(clip, t)
        if src is None:
            return None
        W, H = self.W, self.H
        if self.foot_fit(clip) == "contain":
            bw, bh = max(8, W // 4), max(8, H // 4)
            back = ImageOps.fit(src, (bw, bh), Image.BILINEAR).filter(ImageFilter.GaussianBlur(4))
            back = ImageEnhance.Color(ImageEnhance.Brightness(back.resize((W, H), Image.BILINEAR)).enhance(0.72)).enhance(0.85)
            scale = min(W / src.width, H / src.height)
            fw, fh = max(2, int(round(src.width * scale))), max(2, int(round(src.height * scale)))
            back.paste(src.resize((fw, fh), Image.LANCZOS), ((W - fw) // 2, (H - fh) // 2))
            return back.convert("RGBA")
        return ImageOps.fit(src, (W, H), Image.LANCZOS).convert("RGBA")

    # ------------------------------------------------------------------ 부품
    def channel_card(self) -> dict[str, Any]:
        label = f"{self.contact_label} · {self.open_chat_name}" if self.open_chat else "구독하고 다음 편 받기"
        return {"name": self.channel_name, "tagline": self.tagline, "label": label, "chat": self.open_chat}

    def shade(self) -> Image.Image:
        """그림 장면의 위·아래를 살짝 어둡게(채널 이름과 자막이 잘 보이게)."""
        if self._shade is None:
            W, H = self.W, self.H
            a = np.zeros((H, 1), dtype=np.float32)
            top = int(H * (0.2 if self.shape == "short" else 0.22))
            a[:top, 0] = np.linspace(120, 0, top)
            b0 = int(H * 0.55)
            a[b0:, 0] = np.maximum(a[b0:, 0], np.linspace(0, 170, H - b0))
            alpha = Image.fromarray(np.repeat(a, W, axis=1).astype(np.uint8), "L")
            img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            img.putalpha(alpha)
            self._shade = img
        return self._shade

    def source_layer(self, script: dict[str, Any], scene: dict[str, Any]) -> tuple[Image.Image, tuple[int, int]] | None:
        idx = scene.get("source", -1)
        sources = script.get("sources") or []
        if idx is None or not isinstance(idx, int) or idx < 0 or idx >= len(sources):
            return None
        as_of = str(script.get("as_of") or "").replace("-", ".")
        text = f"출처 · {sources[idx].get('publisher') or sources[idx].get('title', '')}"
        if as_of:
            text += f" · {as_of} 기준"
        size = int(28 * self.look.s)
        f = textfit.font(str(self.look.fonts.body), size)
        max_w = self.W * 0.8
        while textfit.text_width(f, text) > max_w and len(text) > 10:
            text = text[:-2] + "…"
        w = int(textfit.text_width(f, text)) + 30
        lay = Image.new("RGBA", (w, size + 24), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        d.rounded_rectangle((0, 0, w - 1, size + 23), radius=(size + 24) // 2, fill=(0, 0, 0, 120))
        d.text((15, 10), text, font=f, fill=(235, 235, 235, 255))
        if self.shape == "short":                # 0.7.3: 자막을 위로 올렸으면 출처 표시도 자막 바로 위로
            pos = (72, min(1192, int(self.cap_top or 1272) - 80))
        else:                                    # 롱폼: 두 줄 자막이 올라올 자리보다 위(내용 칸 아래)
            cap2 = int(self.cap_size * 1.26 * 2 + 2 * (max(5, int(self.cap_size * 0.11)) + 16))
            pos = (60, self.H - 56 - cap2 - 10 - lay.height)
        return lay, pos

    def title_layer(self, text: str, hook: bool = False) -> tuple[Image.Image, float, float]:
        """그림 장면 위 큰 글자(가운데 정렬, 굵은 테두리). 돌려주는 값: (그림, 가운데 x, 가운데 y)."""
        s = self.look.s
        if self.shape == "short":
            max_w, start, lines_max = self.W - 160, int((128 if hook else 104) * s), 3
        else:
            max_w, start, lines_max = int(self.W * 0.72), int((112 if hook else 92) * s), 2
        f_path = self.look.fonts.cover(text, self.look.fonts.punch)
        lines, size = textfit.fit(text, f_path, max_w, lines_max, start, int(start * 0.55), step=4)
        f = textfit.font(str(f_path), size)
        stroke = max(4, int(size * 0.085))
        lh = size * 1.14
        widths = [textfit.line_width(l, f) for l in lines]
        pad = stroke + 24
        w = int(max(widths + [1]) + pad * 2)
        h = int(lh * len(lines) + pad * 2 + size * 0.2)
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        hl = self.look.c("highlight")
        for layer_pass in ("shadow", "text"):
            lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(lay)
            for i, line in enumerate(lines):
                x = (w - widths[i]) / 2
                y = pad + i * lh
                for seg, on in line:
                    if layer_pass == "shadow":
                        d.text((x + 6, y + 9), seg, font=f, fill=(0, 0, 0, 150), stroke_width=stroke,
                               stroke_fill=(0, 0, 0, 150))
                    else:
                        d.text((x, y), seg, font=f, fill=hl if on else (255, 255, 255, 255), stroke_width=stroke,
                               stroke_fill=(10, 10, 10, 255))
                    x += textfit.text_width(f, seg)
            if layer_pass == "shadow":
                lay = lay.filter(ImageFilter.GaussianBlur(7))
            img.alpha_composite(lay)
        if self.shape == "short":
            cy = self.look.box[1] + 6 + h / 2          # 표시 문구 바로 아래에서 시작해 아래로(3줄이어도 위를 안 가린다)
        else:
            cy = self.H * 0.36
        return img, self.W / 2, cy

    def scrim(self, cy: float, h: float, strength: int = 150) -> Image.Image:
        """cy 둘레(높이 h)를 부드럽게 어둡게: 사진 위 큰 글자가 밝은 곳에서도 읽히게."""
        W, H = self.W, self.H
        ys = np.arange(H, dtype=np.float32)
        dist = np.maximum(0.0, np.abs(ys - cy) - h / 2)
        a = strength * np.clip(1 - dist / (170 * self.look.s), 0, 1) ** 1.5
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        img.putalpha(Image.fromarray(np.repeat(a[:, None], W, axis=1).astype(np.uint8), "L"))
        return img

    def caption_tight(self, text: str, keys: list[str]) -> tuple[Image.Image, int, int]:
        """자막 한 덩어리(최대 2줄). 숫자와 강조 단어는 노란색. 돌려주는 값: (그림, 왼쪽 x, 위쪽 y)."""
        size = self.cap_size
        f = textfit.font(str(self.look.fonts.caption), size)
        stroke = max(5, int(size * 0.11))
        lines = [l for l in text.split("\n") if l.strip()] or [" "]
        lh = size * 1.26
        segs = [self._hl_line(l, keys) for l in lines]
        widths = [sum(textfit.text_width(f, s) for s, _ in sg) for sg in segs]
        pad = stroke + 16
        w = int(max(widths) + pad * 2)
        h = int(lh * len(lines) + pad * 2)
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ds, d = ImageDraw.Draw(sh), ImageDraw.Draw(img)
        # 0.7.3: 자막 글자색·강조색(대표님이 고른 값). 어두운 글자는 흰 테두리로(어두운 화면에서도 읽히게)
        hl = (*self.cap_hl, 255) if self.cap_hl else self.look.c("highlight")
        fill = (*self.cap_color, 255)
        dark = (0.2126 * fill[0] + 0.7152 * fill[1] + 0.0722 * fill[2]) / 255 < 0.35
        edge = (255, 255, 255, 255) if dark else (0, 0, 0, 255)
        for i, sg in enumerate(segs):
            x = (w - widths[i]) / 2
            y = pad + i * lh - size * 0.08
            for seg, on in sg:
                ds.text((x + 3, y + 6), seg, font=f, fill=(0, 0, 0, 170), stroke_width=stroke, stroke_fill=(0, 0, 0, 170))
                d.text((x, y), seg, font=f, fill=hl if on else fill, stroke_width=stroke, stroke_fill=edge)
                x += textfit.text_width(f, seg)
        out = sh.filter(ImageFilter.GaussianBlur(5))
        out.alpha_composite(img)
        if self.cap_top is not None:
            return out, int(self.cap_cx - w / 2), int(self.cap_top)
        return out, int(self.cap_cx - w / 2), int(self.H - 56 - h - self.cap_lift)

    @staticmethod
    def _hl_line(line: str, keys: list[str]) -> list[tuple[str, bool]]:
        out: list[tuple[str, bool]] = []
        for word in re.split(r"(\s+)", line):
            if not word:
                continue
            on = bool(word.strip()) and (bool(re.search(r"\d", word)) or any(
                k in word or (len(word.strip()) >= 2 and word.strip(".,!?~") in k) for k in keys))
            if out and out[-1][1] == on:
                out[-1] = (out[-1][0] + word, on)
            else:
                out.append((word, on))
        return out

    def _logo_badge(self, size: int) -> Image.Image | None:
        """채널 로고(묶음 폴더의 assets/logo.png)를 동그랗게. 없으면 None."""
        if self.logo is None:
            return None
        try:
            src = Image.open(self.logo)
            src.load()
        except Exception:
            return None
        k = 3                                         # 크게 그려 줄이면 둥근 가장자리가 매끈하다
        big = ImageOps.fit(src.convert("RGBA"), (size * k, size * k), Image.LANCZOS)
        if src.mode != "RGBA" or src.getchannel("A").getextrema()[0] == 255:      # 투명 배경이 아니면 동그랗게
            mask = Image.new("L", big.size, 0)
            ImageDraw.Draw(mask).ellipse((0, 0, big.width - 1, big.height - 1), fill=255)
            big.putalpha(mask)
        return big.resize((size, size), Image.LANCZOS)

    def chrome_png(self, path: Path) -> Path:
        """모든 장면 위에 처음부터 끝까지 보이는 것(로고·채널 이름, 판매원·광고 표시, 진행 막대 바탕).

        흰 판 없이 화면에 바로 얹는다. 사진이 들어간(어두운) 영상은 흰 글자 + 부드러운 그림자,
        밝은 모션그래픽만 있는 영상은 진한 글자. 로고 파일이 있으면 이름 앞에 동그랗게 넣는다."""
        W, H = self.W, self.H
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dark = self.dark_video if self.dark_video is not None else (not self.look.light)
        ink = (255, 255, 255, 255) if dark else self.look.c("text")
        sub = (255, 255, 255, 225) if dark else self.look.c("muted")
        line = (255, 255, 255, 60) if dark else self.look.c("text", 46)
        txt = Image.new("RGBA", (W, H), (0, 0, 0, 0))          # 글자만 따로 그려 그림자를 깐다
        d = ImageDraw.Draw(txt)
        name = self.channel_name
        if self.shape == "short":
            badge = self._logo_badge(96)
            x_text = 72 + (96 + 20 if badge is not None else 0)
            f_logo = textfit.font(str(self.look.fonts.cover(name, self.look.fonts.title)), 50)
            name = textfit.clean(name, f_logo)
            tag = ""
            f_tag = None
            if self.tagline:
                f_tag = textfit.font(str(self.look.fonts.cover(self.tagline, self.look.fonts.body)), 27)
                tag = textfit.clean(self.tagline, f_tag)
            y_name = 112 if tag else 128
            d.text((x_text, y_name), name, font=f_logo, fill=ink)
            if tag and f_tag:
                d.text((x_text + 2, y_name + 70), tag, font=f_tag, fill=sub)
            if badge is not None:
                txt.alpha_composite(badge, (72, 108))
            line_box = (72, 262, 1008, 266)
            y_disc, x_disc = 300, 72
        else:
            badge = self._logo_badge(64)
            x_text = 60 + (64 + 16 if badge is not None else 0)
            f_logo = textfit.font(str(self.look.fonts.cover(name, self.look.fonts.title)), 40)
            name = textfit.clean(name, f_logo)
            d.text((x_text, 44), name, font=f_logo, fill=ink)
            if badge is not None:
                txt.alpha_composite(badge, (60, 34))
            x_disc = x_text + int(textfit.text_width(f_logo, name)) + 24 if name else x_text
            y_disc = 44
            line_box = None
        if dark:                                       # 밝은 사진 위에서도 읽히게 부드러운 그림자
            shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            shadow.putalpha(txt.getchannel("A").point(lambda v: int(v * 0.55)))
            img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(6)), (0, 3))
        img.alpha_composite(txt)
        dd = ImageDraw.Draw(img)
        if line_box is not None:
            dd.rectangle(line_box, fill=line)
        if self.disclosure:
            size = 32 if self.shape == "short" else 28
            f = textfit.font(str(self.look.fonts.body), size)
            while size > 20 and textfit.text_width(f, self.disclosure) + 48 > W - x_disc - 60:
                size -= 2
                f = textfit.font(str(self.look.fonts.body), size)
            tw = textfit.text_width(f, self.disclosure)
            box = (x_disc, y_disc, x_disc + tw + 44, y_disc + size + 22)
            if dark:                                   # 흰 판 대신 반투명 어두운 판(글자는 또렷하게)
                dd.rounded_rectangle(box, radius=(size + 22) // 2, fill=(0, 0, 0, 120), outline=(255, 255, 255, 90),
                                     width=2)
                dd.text((x_disc + 22, y_disc + 9), self.disclosure, font=f, fill=(255, 255, 255, 255))
            else:
                dd.rounded_rectangle(box, radius=(size + 22) // 2, fill=self.look.c("text", 26))
                dd.text((x_disc + 22, y_disc + 9), self.disclosure, font=f, fill=self.look.c("text"))
        if self.ai_mark:                               # 맨 밑 가운데 작은 글(판 없이, 옅은 그림자로 어디서나 읽히게)
            size = 26 if self.shape == "short" else 22
            f = textfit.font(str(self.look.fonts.body), size)
            tw = textfit.text_width(f, self.ai_mark)
            x, y = int((W - tw) / 2), H - size - (40 if self.shape == "short" else 20)
            sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(sh).text((x, y + 2), self.ai_mark, font=f, fill=(0, 0, 0, 160))
            img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(2)))
            ImageDraw.Draw(img).text((x, y), self.ai_mark, font=f,
                                     fill=(255, 255, 255, 210) if dark else self.look.c("text", 190))
        img.save(path)
        return path

    # ------------------------------------------------------------------ 시간표
    def events(self, script: dict[str, Any], spans: list[tuple[float, float]], total: float) -> list[dict[str, Any]]:
        f = textfit.font(str(self.look.fonts.caption), self.cap_size)
        out: list[dict[str, Any]] = []
        scenes = script["scenes"]
        for i, sc in enumerate(scenes):
            s_start = 0.0 if i == 0 else spans[i][0]
            s_end = spans[i + 1][0] if i + 1 < len(scenes) else total
            chunks = textfit.chunk_caption(sc.get("say", ""), f, self.cap_w - 40, 2)
            weights = [max(1, len(c.replace("\n", ""))) for c in chunks]
            a, b = spans[i]
            t = a
            heard = self._word_starts(i, sc, chunks, a, b)      # 0.5.8: 말한 시각에 맞춰 자막을 바꾼다
            prev = s_start
            for j, (chunk, wgt) in enumerate(zip(chunks, weights)):
                d = (b - a) * wgt / sum(weights)
                c_start = s_start if j == 0 else t
                if j and heard and heard[j] is not None:
                    c_start = max(prev + 0.25, min(b - 0.1, heard[j] - 0.05))
                c_end = s_end if j == len(chunks) - 1 else t + d
                out.append({"scene": i, "chunk": j, "text": chunk, "start": c_start, "end": c_end})
                prev = c_start
                t += d
        return out

    def _word_starts(self, i: int, sc: dict[str, Any], chunks: list[str], a: float, b: float) -> list[float | None] | None:
        """자막 덩어리마다 첫 낱말을 말하기 시작한 시각(일레븐랩스 글자 시각 → 없으면 말소리 구간). 모르면 None."""
        work = getattr(self, "_work", None)
        if work is None or len(chunks) < 2:
            return None
        try:
            from .webscene import timing
            wav = Path(work) / f"voice_{i:02d}.wav"
            al = timing.load_align(Path(work) / f"voice_{i:02d}.words.json")
            if al is None and not wav.exists():
                return None
            words, _ = timing.word_times(plain(sc.get("say", "")), a, b, al, wav if wav.exists() else None)
            if not words:
                return None
            out: list[float | None] = []
            k = 0
            for c in chunks:
                out.append(words[k][1] if k < len(words) else None)
                k += len(c.split())
            return out if k == len(words) else None          # 낱말 수가 안 맞으면 예전처럼 글자 수로
        except Exception:
            return None

    def frames_of(self, script: dict[str, Any], spans: list[tuple[float, float]], total: float) -> list[tuple[int, int]]:
        """장면마다 (첫 틀 번호, 끝 틀 번호). 앞뒤가 빈틈없이 이어진다."""
        n = len(script["scenes"])
        starts = [0.0] + [spans[i][0] for i in range(1, n)]
        ks = [int(round(s * self.fps)) for s in starts] + [int(round(total * self.fps))]
        return [(ks[i], max(ks[i] + 1, ks[i + 1])) for i in range(n)]

    def _scene_events(self, evs: list[dict[str, Any]], i: int, k0: int, k1: int) -> list[dict[str, Any]]:
        out = []
        for e in evs:
            if e["scene"] != i:
                continue
            a = max(0, int(round(e["start"] * self.fps)) - k0)
            out.append({"text": e["text"], "k0": min(a, k1 - k0 - 1)})
        if out:
            out[0]["k0"] = 0
        return out

    def plans(self, script: dict[str, Any], direction: dict[str, Any] | None) -> list[dict[str, Any]]:
        scenes = script["scenes"]
        if direction is not None:                  # 0.7.3: 이 영상에서 고친 자막·소리(없으면 채널 기본값)
            self.apply_look(LK.merged(self._cfg_video, direction))
        raw = list((direction or {}).get("scenes") or [])
        has_foot = self.pick_footage("x") is not None
        out = [norm_scene(raw[i] if i < len(raw) else None, sc, script, i, has_foot) for i, sc in enumerate(scenes)]
        pics = [i for i, p in enumerate(out) if p.get("visual") == "image" and p.get("image")]
        self.dark_video = bool(pics) or any(p.get("visual") == "footage" for p in out) or not self.look.light
        # 0.6.1: 바탕에는 제미니가 그린 '사진' 장면만 깐다(캡처·회의에서 넣은 그림은 글자가 많아 흐리게 깔면 지저분하다)
        photos = [i for i in pics if not str(out[i].get("image_prompt") or "").strip().startswith("(")]
        pics = photos or pics
        if pics:                       # 모션그래픽 장면은 가까운 앞 장면의 사진을 흐리게 깔아 영상과 어울리게
            for i, p in enumerate(out):
                if p.get("visual") == "motion":
                    before = [j for j in pics if j < i]
                    p["_backdrop"] = out[before[-1] if before else pics[0]]["image"]
        else:
            # 0.7.2: 사진은 없고 대표님 영상만 있으면 가까운 영상 장면 한 장을 흐리게 깐다(모션그래픽이 따로 놀지 않게)
            foots = [i for i, p in enumerate(out) if p.get("visual") == "footage" and p.get("clip")]
            if foots:
                for i, p in enumerate(out):
                    if p.get("visual") == "motion":
                        before = [j for j in foots if j < i]
                        j = before[-1] if before else foots[0]
                        p["_bdclip"] = [out[j]["clip"], round(float(out[j].get("clip_start") or 0) + 0.6, 2)]
        return out

    def seg_key(self, script: dict[str, Any], plan: dict[str, Any], i: int, evs: list[dict[str, Any]], n: int,
                work: Path) -> str:
        sc = script["scenes"][i]
        src_i = sc.get("source", -1)
        srcs = script.get("sources") or []
        blob = {
            "engine": ENGINE, "W": self.W, "H": self.H, "fps": self.fps, "crf": self.crf, "preset": self.preset,
            "theme": self.look.theme, "fonts": [p.name for p in (self.look.fonts.caption, self.look.fonts.title,
                                                                 self.look.fonts.punch, self.look.fonts.body)],
            "plan": {k: v for k, v in plan.items() if k != "orig_gain"}, "show": sc.get("show", ""), "i": i, "n": n,
            "evs": evs,
            "img": file_sig(work / plan["image"]) if plan.get("image") else "",
            "bd": file_sig(work / plan["_backdrop"]) if plan.get("_backdrop") else "",
            "src": [srcs[src_i].get("publisher") if isinstance(src_i, int) and 0 <= src_i < len(srcs) else "",
                    script.get("as_of", "")],
            "channel": self.channel_card() if plan.get("motion") == "cta" else {},
            "footage": bool(plan.get("visual") == "footage"),
        }
        if plan.get("clip"):                      # 0.7.2 대표님 영상(파일이 바뀌면 다시 만든다). 다른 장면 열쇠는 그대로
            blob["clip"] = file_sig(work / plan["clip"])
        if plan.get("_bdclip"):
            blob["bdclip"] = file_sig(work / str(plan["_bdclip"][0]))
        cap = self.cap_sig()
        if cap is not None:                       # 0.7.3 자막 크기·색·높이를 바꿨으면 그 장면들을 새로 만든다
            blob["cap"] = cap
        return hashlib.sha1(json.dumps(blob, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()

    # ------------------------------------------------------------------ 미리 보기(연출안)
    def still(self, script: dict[str, Any], plan: dict[str, Any], i: int, work: Path,
              spans: list[tuple[float, float]] | None = None, total: float | None = None,
              captions: bool = True) -> Image.Image:
        """장면 하나가 자리 잡은 모습(연출안 미리 보기와 장면 그림 모음에 쓴다)."""
        self._work = work
        if not captions:
            n = int(self.fps * 4)
            evs: list[dict[str, Any]] = []
        elif spans and total:
            k0, k1 = self.frames_of(script, spans, total)[i]
            evs = self._scene_events(self.events(script, spans, total), i, k0, k1)
            n = k1 - k0
        else:
            n = int(self.fps * 4)
            f = textfit.font(str(self.look.fonts.caption), self.cap_size)
            first = textfit.chunk_caption(script["scenes"][i].get("say", ""), f, self.cap_w - 40, 2)[:1]
            evs = [{"text": first[0] if first else "", "k0": 0}]
        sc = _Scene(self, script, plan, i, n, evs, work, still=True)
        k = min(n - 1, int((sc.settle + 0.1) * self.fps) + 4)
        return sc.frame(k).convert("RGB")

    def board(self, script: dict[str, Any], plans: list[dict[str, Any]], work: Path,
              spans: list[tuple[float, float]] | None = None, total: float | None = None,
              only: list[int] | None = None) -> list[str]:
        """장면마다 미리 보기 그림(작게)을 board 폴더에 남긴다. 돌려주는 값: 파일 이름 목록."""
        d = work / "board"
        d.mkdir(parents=True, exist_ok=True)
        names = []
        size = (432, 768) if self.shape == "short" else (768, 432)
        for i, plan in enumerate(plans):
            name = f"board/b{i:02d}.jpg"
            names.append(name)
            if only is not None and i not in only and (work / name).exists():
                continue
            self.still(script, plan, i, work, spans, total).resize(size, Image.LANCZOS).save(work / name, quality=86)
        return names

    # ------------------------------------------------------------------ 만들기
    def render(self, script: dict[str, Any], direction: dict[str, Any] | None, spans: list[tuple[float, float]],
               total: float, voice_wav: Path, out_mp4: Path, work: Path, key: str,
               progress: Progress | None = None) -> dict[str, Any]:
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        self._work = work
        seg_dir = work / "segments"
        seg_dir.mkdir(parents=True, exist_ok=True)
        plans = self.plans(script, direction)
        evs = self.events(script, spans, total)
        ranges = self.frames_of(script, spans, total)
        n_total = ranges[-1][1]
        say = progress or (lambda f, t: None)
        files: list[Path] = []
        made, reused = [], []
        cues: list[tuple[float, str]] = []
        drops: list[float] = []
        foot_audio: list[tuple[Any, ...]] = []      # 0.7.2 대표님 영상의 원래 소리(작게) · 0.7.3 장면마다 크기
        done_frames = 0
        live = work / "live.jpg"
        last_live = [0.0]
        for i, (k0, k1) in enumerate(ranges):
            n = k1 - k0
            sevs = self._scene_events(evs, i, k0, k1)
            plan = plans[i]
            seg_key = self.seg_key(script, plan, i, sevs, n, work)
            seg = seg_dir / f"s{i:02d}_{seg_key[:12]}.mp4"
            scene = _Scene(self, script, plan, i, n, sevs, work)
            t0 = k0 / self.fps
            if scene.foot_user and scene.footage is not None:
                foot_audio.append((t0, n / self.fps, scene.footage, scene.foot_start,
                                   plan.get("orig_gain", self.orig_gain)))
            if plan.get("sfx") and plan["sfx"] != "none":
                cues.append((t0 if i else 0.02, plan["sfx"]))
            cues += [(t0 + a, b) for a, b in scene.cues if a < n / self.fps]
            if plan.get("drop") or scene.tmpl == "warning":
                drops.append(t0)
            if seg.exists() and seg.stat().st_size > 1000:
                reused.append(i)
                files.append(seg)
                done_frames += n
                say(done_frames / n_total * 0.85, f"{i + 1}번 장면은 그대로 써요")
                continue
            say(done_frames / n_total * 0.85, f"{i + 1}번 장면을 만드는 중이에요")

            def frames(scene: _Scene = scene, n: int = n, i: int = i, base: int = done_frames):
                for k in range(n):
                    img = scene.frame(k)
                    now = time.time()
                    if now - last_live[0] > 0.8:
                        last_live[0] = now
                        try:
                            small = img.convert("RGB")
                            small.thumbnail((360, 360))
                            small.save(live, quality=70)
                        except OSError:
                            pass
                        say((base + k) / n_total * 0.85, f"{i + 1}번 장면을 만드는 중이에요({k * 100 // n}%)")
                    yield img

            self._encode(frames(), n, seg, scene.footage,
                         foot_offset=scene.foot_start if scene.foot_user else (i * 3.7) % 20,
                         user=scene.foot_user, fit=scene.foot_fit)
            made.append(i)
            files.append(seg)
            done_frames += n
        # 다른 이름의 옛 조각은 지운다(같은 장면 번호의 지난 결과)
        keep = {f.name for f in files}
        for old in seg_dir.glob("s*_*.mp4"):
            if old.name not in keep:
                try:
                    old.unlink()
                except OSError:
                    pass
        say(0.88, "조각을 이어 붙이고 소리를 넣는 중이에요")
        mood = str((direction or {}).get("music") or "calm")
        music_info = self._assemble(files, total, n_total, voice_wav, cues, drops, mood, key, out_mp4,
                                    foot_audio=foot_audio)
        sheet = out_mp4.with_name(out_mp4.stem + "_장면.png")
        self.sheet(script, plans, work, spans, total, sheet)
        try:
            live.unlink()
        except OSError:
            pass
        return {"path": str(out_mp4), "seconds": round(total, 2), "frames": n_total,
                "contact_sheet": str(sheet), "made": made, "reused": reused, "music": music_info,
                "footage": any(p["visual"] == "footage" for p in plans), "bgm": bool(music_info),
                "ai_images": sum(1 for p in plans if p["visual"] == "image" and p.get("image")
                                 and (work / p["image"]).exists()),
                "shape": self.shape}

    def _encode(self, frames: Any, n: int, out: Path, footage: Path | None = None, foot_offset: float = 0.0,
                user: bool = False, fit: str = "cover") -> None:
        W, H, fps = self.W, self.H, self.fps
        tmp = out.with_name(out.stem + ".part.mp4")
        cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y"]
        if footage is not None:
            cmd += ["-stream_loop", "-1", "-ss", f"{foot_offset:.2f}", "-i", str(footage)]
        cmd += ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-framerate", str(fps), "-i", "pipe:0"]
        if footage is not None and user and fit == "contain":
            # 0.7.2 대표님 영상(세로 쇼츠에 가로 영상): 잘리지 않게 가운데 크게, 위아래는 같은 영상을 흐리고 어둡게
            bw, bh = max(8, W // 8 * 2), max(8, H // 8 * 2)
            vf = (f"[0:v]fps={fps},setsar=1,split=2[fa][fb];"
                  f"[fa]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},boxblur=6:2,"
                  f"scale={W}:{H},eq=brightness=-0.16:saturation=0.85[bg];"
                  f"[fb]scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[fg];"
                  f"[bg][fg]overlay=(W-w)/2:(H-h)/2[base];"
                  f"[base][1:v]overlay=0:0:format=auto:shortest=1,format=yuv420p[v]")
            cmd += ["-filter_complex", vf, "-map", "[v]"]
        elif footage is not None and user:
            # 0.7.2 대표님 영상(비율이 비슷하면): 꽉 채우고 어둡게 누르지 않는다(위아래 그늘은 그림 쪽에서 깐다)
            vf = (f"[0:v]fps={fps},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[base];"
                  f"[base][1:v]overlay=0:0:format=auto:shortest=1,format=yuv420p[v]")
            cmd += ["-filter_complex", vf, "-map", "[v]"]
        elif footage is not None:
            vf = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,"
                  f"eq=saturation=0.8,drawbox=x=0:y=0:w=iw:h=ih:color=black@0.4:t=fill,fps={fps}[bg];"
                  f"[bg][1:v]overlay=0:0:format=auto:shortest=1,format=yuv420p[v]")
            cmd += ["-filter_complex", vf, "-map", "[v]"]
        else:
            cmd += ["-vf", "format=yuv420p"]
        cmd += ["-frames:v", str(n), "-c:v", "libx264", "-preset", self.preset, "-crf", str(self.crf),
                "-r", str(fps), "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(tmp)]
        with tempfile.TemporaryFile() as err:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err,
                                    **media.no_window())
            assert proc.stdin is not None
            try:
                for img in frames:
                    proc.stdin.write(img.tobytes())
            except BrokenPipeError:
                pass
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                code = proc.wait()
            if code != 0:
                err.seek(0)
                raise RuntimeError("장면 영상 만들기 실패: " + err.read().decode("utf-8", "replace")[:600])
        tmp.replace(out)

    def _assemble(self, files: list[Path], total: float, n_frames: int, voice_wav: Path,
                  cues: list[tuple[float, str]], drops: list[float], mood: str, key: str,
                  out_mp4: Path, foot_audio: list[tuple[Any, ...]] | None = None) -> dict[str, Any]:
        fps = self.fps
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            lst = tdp / "list.txt"
            lst.write_text("".join("file '" + f.resolve().as_posix().replace("'", "'\\''") + "'\n" for f in files),
                           encoding="utf-8")
            chrome = self.chrome_png(tdp / "chrome.png")
            fx = sfx.write_stereo(tdp / "sfx.wav", sfx.track(cues, total))
            music_info: dict[str, Any] = {}
            bgm_wav = None
            if self.music_on:
                bed, music_info = sfx.music_bed(total, mood, key, self.bgm_dir, drops, self.music_db,
                                                prefer=self.music_file)
                bgm_wav = sfx.write_stereo(tdp / "bgm.wav", bed)
            orig = footage_sound(foot_audio or [], total, self.orig_gain)
            orig_wav = sfx.write_stereo(tdp / "orig.wav", orig) if orig is not None else None
            cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "concat", "-safe", "0", "-i", str(lst),
                   "-loop", "1", "-framerate", str(fps), "-i", str(chrome),
                   "-i", str(voice_wav), "-i", str(fx)]
            if bgm_wav:
                cmd += ["-i", str(bgm_wav)]
            if orig_wav:
                cmd += ["-i", str(orig_wav)]
            T = max(0.5, n_frames / fps)
            vf = f"[0:v]setsar=1,fps={fps}[base];[1:v]format=rgba[ch];[base][ch]overlay=0:0:shortest=1"
            if self.shape == "short":
                BW, BH, BX, BY = 936, 8, 72, 262
                fill = "%02X%02X%02X" % tuple(self.look.c("accent")[:3])
                vf += (f"[v1];[v1]split[m][m2];[m2]crop={BW}:{BH}:{BX}:{BY}[slot];"
                       f"color=c=0x{fill}:s={BW}x{BH}:r={fps}[fl];"
                       f"[slot][fl]overlay=x='-w+w*t/{T:.3f}':y=0:shortest=1[slotf];"
                       f"[m][slotf]overlay={BX}:{BY}[v2];[v2]format=yuv420p[v]")
            else:
                vf += ",format=yuv420p[v]"
            af = mix_audio(2, 3, 4 if bgm_wav else None, (5 if bgm_wav else 4) if orig_wav else None, self.sfx_volume)
            cmd += ["-filter_complex", f"{vf};{af}", "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
                    "-c:v", "libx264", "-preset", self.preset, "-crf", str(self.crf), "-r", str(fps),
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
                    "-movflags", "+faststart", str(out_mp4)]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  **media.no_window())
            if proc.returncode != 0:
                raise RuntimeError("영상 합치기 실패: " + proc.stderr.strip()[:700])
        return music_info

    def sheet(self, script: dict[str, Any], plans: list[dict[str, Any]], work: Path,
              spans: list[tuple[float, float]], total: float, out: Path) -> Path:
        """장면마다 한 장씩 뽑아 한눈에 보는 그림(검수용)."""
        thumbs = []
        tw, th = (360, 640) if self.shape == "short" else (640, 360)
        with tempfile.TemporaryDirectory() as td:
            chrome = Image.open(self.chrome_png(Path(td) / "c.png")).convert("RGBA")
        for i, plan in enumerate(plans):
            img = self.still(script, plan, i, work, spans, total).convert("RGBA")
            img.alpha_composite(chrome)
            thumbs.append(img.convert("RGB").resize((tw, th), Image.LANCZOS))
        cols = 4 if self.shape == "short" else 3
        rows = (len(thumbs) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * tw + (cols + 1) * 12, rows * th + (rows + 1) * 12), (24, 24, 24))
        for i, t in enumerate(thumbs):
            r, c = divmod(i, cols)
            sheet.paste(t, (12 + c * (tw + 12), 12 + r * (th + 12)))
        sheet.save(out)
        return out

    def frame_at(self, script: dict[str, Any], direction: dict[str, Any] | None, i: int, work: Path,
                 spans: list[tuple[float, float]], total: float) -> Image.Image:
        """썸네일 바탕으로 쓸 장면 한 장(크게)."""
        plans = self.plans(script, direction)
        return self.still(script, plans[i], i, work, spans, total)


def has_video_files(folder: Path | None) -> bool:
    return bool(folder and folder.exists() and any(p.suffix.lower() in VIDEO_EXT for p in folder.iterdir()))
