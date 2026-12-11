"""대본과 음성으로 세로 쇼츠 영상(1080x1920)을 만든다.

화면은 파이썬(Pillow)으로 투명 레이어를 그리고, ffmpeg 가 배경(단색 그라데이션 또는
assets/footage 의 현장 영상) 위에 겹친 뒤 음성과 합친다.

화면 배치는 유튜브 쇼츠 화면의 버튼·제목에 가리지 않는 안전 영역 안에 둔다.
"""
from __future__ import annotations

import hashlib
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import media, textfit
from .script import plain

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg"}

# 화면 배치(1080x1920 기준)
X0, X1 = 72, 1008
CONTENT_W = X1 - X0
LOGO_Y, TAG_Y = 128, 206
BAR_Y, BAR_H = 262, 8
CARD_TOP, CARD_BOTTOM = 500, 1060
SUB_CX, SUB_W, SUB_CY = 510, 820, 1300
POP_FRAMES = 6


@dataclass
class Fonts:
    black: Path
    bold: Path


def hex_rgba(h: str, a: int = 255) -> tuple[int, int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


class Renderer:
    def __init__(self, cfg: dict[str, Any], fonts_dir: Path, footage_dir: Path | None = None,
                 bgm_dir: Path | None = None):
        v = cfg.get("video", {})
        self.cfg = cfg
        self.W = int(v.get("width", 1080))
        self.H = int(v.get("height", 1920))
        self.fps = int(v.get("fps", 30))
        self.crf = int(v.get("crf", 21))
        self.preset = v.get("preset", "veryfast")
        self.theme = v.get("theme", {})
        self.use_footage = bool(v.get("use_footage", True))
        self.bgm_volume = float(v.get("bgm_volume", 0.08))
        self.fonts = Fonts(fonts_dir / "NotoSansKR-Black.otf", fonts_dir / "NotoSansKR-Bold.otf")
        self.footage_dir = footage_dir
        self.bgm_dir = bgm_dir
        ch = cfg.get("channel", {})
        self.channel_name = ch.get("name", "")
        self.tagline = ch.get("tagline", "")
        self.open_chat = bool(ch.get("open_chat_url"))
        self.open_chat_name = ch.get("open_chat_name", "")
        self.contact_label = ch.get("contact_label") or "오픈채팅"
        # 판매원·광고 표시. 적혀 있으면 모든 장면 위쪽에 처음부터 끝까지 보인다
        self.disclosure = str(v.get("disclosure") or "").strip()
        # 맨 밑 작은 'AI 영상입니다'(2026-12-06). 설정에 없으면 넣는다(끄려면 video.ai_mark: "")
        self.ai_mark = str(v.get("ai_mark", "AI 영상입니다") or "").strip()

    # ------------------------------------------------------------------ 색
    def c(self, key: str, a: int = 255) -> tuple[int, int, int, int]:
        defaults = {
            "background": "#0E1726", "background2": "#16263D", "accent": "#FFC83D",
            "text": "#FFFFFF", "muted": "#9FB0C7", "danger": "#FF5A5A", "ok": "#3DDC97",
        }
        return hex_rgba(self.theme.get(key, defaults[key]), a)

    def _hex(self, key: str) -> str:
        r, g, b, _ = self.c(key)
        return f"#{r:02X}{g:02X}{b:02X}"

    def blank(self) -> Image.Image:
        return Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))

    # ------------------------------------------------------------------ 배경
    def background_png(self, path: Path) -> Path:
        top = np.array(self.c("background")[:3], dtype=np.float32)
        bottom = np.array(self.c("background2")[:3], dtype=np.float32)
        ys = np.linspace(0, 1, self.H, dtype=np.float32)[:, None, None]
        grad = (top * (1 - ys) + bottom * ys).repeat(self.W, axis=1)
        img = Image.fromarray(grad.astype(np.uint8), "RGB").convert("RGBA")
        # 오른쪽 위 은은한 빛
        glow = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.ellipse((self.W - 520, -420, self.W + 420, 520), fill=self.c("accent", 36))
        glow = glow.filter(ImageFilter.GaussianBlur(120))
        img = Image.alpha_composite(img, glow)
        # 사선 무늬
        stripes = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(stripes)
        for x in range(-self.H, self.W, 56):
            sd.line([(x, self.H), (x + self.H, 0)], fill=(255, 255, 255, 7), width=14)
        img = Image.alpha_composite(img, stripes)
        img.convert("RGB").save(path)
        return path

    def pick_footage(self, key: str) -> Path | None:
        if not (self.use_footage and self.footage_dir and self.footage_dir.exists()):
            return None
        clips = sorted(p for p in self.footage_dir.iterdir() if p.suffix.lower() in VIDEO_EXT)
        if not clips:
            return None
        idx = int(hashlib.md5(key.encode()).hexdigest(), 16) % len(clips)
        return clips[idx]

    def pick_bgm(self, key: str) -> Path | None:
        if not (self.bgm_dir and self.bgm_dir.exists()):
            return None
        tracks = sorted(p for p in self.bgm_dir.iterdir() if p.suffix.lower() in AUDIO_EXT)
        if not tracks:
            return None
        idx = int(hashlib.md5(("bgm" + key).encode()).hexdigest(), 16) % len(tracks)
        return tracks[idx]

    # ------------------------------------------------------------------ 공통 부품
    def _pill(self, img: Image.Image, x: float, y: float, text: str, bg: tuple, fg: str,
              size: int = 34, pad_x: int = 22, pad_y: int = 10) -> tuple[float, float]:
        f = textfit.font(str(self.fonts.bold), size)
        w = textfit.text_width(f, text)
        d = ImageDraw.Draw(img)
        h = size + pad_y * 2
        d.rounded_rectangle((x, y, x + w + pad_x * 2, y + h), radius=h / 2, fill=bg)
        d.text((x + pad_x, y + pad_y - size * 0.12), text, font=f, fill=fg)
        return x + w + pad_x * 2, y + h

    def _card(self, img: Image.Image, top: float, bottom: float, edge: tuple | None = None) -> None:
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((X0, top, X1, bottom), radius=36, fill=self.c("background2", 238))
        d.rounded_rectangle((X0, top, X0 + 12, bottom), radius=6, fill=edge or self.c("accent"))

    def _source_line(self, img: Image.Image, script: dict, scene: dict, y: float) -> None:
        idx = scene.get("source", -1)
        sources = script.get("sources") or []
        if idx is None or idx < 0 or idx >= len(sources):
            return
        as_of = script.get("as_of", "").replace("-", ".")
        text = f"출처 · {sources[idx].get('publisher') or sources[idx].get('title', '')}"
        if as_of:
            text += f" · {as_of} 기준"
        f = textfit.font(str(self.fonts.bold), 28)
        while textfit.text_width(f, text) > CONTENT_W and len(text) > 10:
            text = text[:-2] + "…"
        ImageDraw.Draw(img).text((X0 + 4, y), text, font=f, fill=self._hex("muted"))

    def _check(self, d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, color: tuple) -> None:
        d.line([(cx - r * 0.45, cy), (cx - r * 0.1, cy + r * 0.35), (cx + r * 0.5, cy - r * 0.35)],
               fill=color, width=int(r * 0.22), joint="curve")

    def _cross(self, d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, color: tuple) -> None:
        k = r * 0.38
        w = int(r * 0.22)
        d.line([(cx - k, cy - k), (cx + k, cy + k)], fill=color, width=w)
        d.line([(cx - k, cy + k), (cx + k, cy - k)], fill=color, width=w)

    # ------------------------------------------------------------------ 고정 레이어
    def static_layer(self) -> Image.Image:
        img = self.blank()
        d = ImageDraw.Draw(img)
        f_logo = textfit.font(str(self.fonts.black), 60)
        d.text((X0, LOGO_Y - 14), self.channel_name, font=f_logo, fill=self._hex("accent"))
        f_tag = textfit.font(str(self.fonts.bold), 30)
        d.text((X0 + 2, TAG_Y - 6), self.tagline, font=f_tag, fill=self._hex("muted"))
        if self.disclosure:
            size = 34
            while size > 22 and textfit.text_width(textfit.font(str(self.fonts.bold), size),
                                                   self.disclosure) + 48 > CONTENT_W:
                size -= 2
            # 바탕과 반대 색으로(어두운 화면에는 밝은 딱지, 밝은 화면에는 어두운 딱지)
            self._pill(img, X0, BAR_Y + BAR_H + 30, self.disclosure, self.c("text", 238), self._hex("background"),
                       size=size, pad_x=24, pad_y=12)
        if self.ai_mark:
            f = textfit.font(str(self.fonts.bold), 26)
            tw = textfit.text_width(f, self.ai_mark)
            d.text((int((self.W - tw) / 2), self.H - 26 - 40), self.ai_mark, font=f, fill=self.c("text", 190))
        return img

    # ------------------------------------------------------------------ 장면 레이어
    def scene_layer(self, script: dict, idx: int) -> Image.Image:
        scene = script["scenes"][idx]
        kind = scene.get("kind")
        if kind == "hook":
            return self._hook(script, scene)
        if kind == "item":
            return self._items(script, idx)
        if kind in ("myth", "fact"):
            return self._myth_fact(script, idx)
        if kind == "cta":
            return self._cta(script, scene)
        return self._point(script, idx)

    def _hook(self, script: dict, scene: dict) -> Image.Image:
        img = self.blank()
        label = {"qa": "오늘의 질문", "checklist": "꼭 챙기세요", "myth": "이거 아셨어요?"}.get(
            script.get("format", "qa"), "오늘의 질문")
        _, pill_bottom = self._pill(img, X0, CARD_TOP + 10, label, self.c("accent"), self._hex("background"))
        text = script.get("hook") or scene.get("show", "")
        lines, size = textfit.fit(text, self.fonts.black, CONTENT_W, 3, 116, 72)
        h = textfit.block_height(len(lines), size, 1.22)
        y = pill_bottom + 40 + max(0, (CARD_BOTTOM - pill_bottom - 40 - h) / 2) - 20
        textfit.draw_lines(img, lines, self.fonts.black, size, x=X0, y=y, align="left",
                           box_width=CONTENT_W, color=self._hex("text"), accent=self._hex("accent"),
                           line_gap=1.22)
        return img

    def _point(self, script: dict, idx: int) -> Image.Image:
        img = self.blank()
        scene = script["scenes"][idx]
        n = sum(1 for s in script["scenes"][: idx + 1] if s.get("kind") == "point")
        inner_w = CONTENT_W - 80
        lines, size = textfit.fit(scene.get("show", ""), self.fonts.black, inner_w, 3, 96, 58)
        h = textfit.block_height(len(lines), size)
        bottom = min(CARD_BOTTOM, max(CARD_TOP + 330, CARD_TOP + 40 + 56 + 36 + h + 44))
        self._card(img, CARD_TOP, bottom)
        _, pill_bottom = self._pill(img, X0 + 40, CARD_TOP + 40, f"포인트 {n}", self.c("accent"),
                                    self._hex("background"), size=32)
        space_top, space_bottom = pill_bottom + 28, bottom - 44
        y = space_top + max(0, (space_bottom - space_top - h) / 2)
        textfit.draw_lines(img, lines, self.fonts.black, size, x=X0 + 40, y=y, align="left",
                           color=self._hex("text"), accent=self._hex("accent"))
        self._source_line(img, script, scene, bottom + 18)
        return img

    def _items(self, script: dict, idx: int) -> Image.Image:
        img = self.blank()
        d = ImageDraw.Draw(img)
        items = [i for i, s in enumerate(script["scenes"]) if s.get("kind") == "item"]
        upto = [i for i in items if i <= idx]
        text_x = X0 + 40 + 84 + 24
        text_w = X1 - 40 - text_x
        row_past = 86
        list_top = CARD_TOP + 120

        def current_block(i: int) -> tuple[list, int, float]:
            lines, size = textfit.fit(script["scenes"][i].get("show", ""), self.fonts.black, text_w, 2, 76, 48)
            return lines, size, max(104.0, textfit.block_height(len(lines), size) + 20)

        # 카드 높이는 마지막 항목까지 다 나왔을 때 기준으로 고정(장면마다 카드가 출렁이지 않게)
        full = (len(items) - 1) * row_past + max(current_block(i)[2] for i in items)
        bottom = min(CARD_BOTTOM, list_top + full + 40)
        self._card(img, CARD_TOP, bottom)
        self._pill(img, X0 + 40, CARD_TOP + 36, f"체크리스트 {len(upto)}/{len(items)}",
                   self.c("accent"), self._hex("background"), size=30)
        y = list_top
        past_font = textfit.font(str(self.fonts.bold), 40)
        for i in upto[:-1]:
            r = 30
            cx, cy = X0 + 40 + 42, y + 34
            d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=self.c("muted"), width=4)
            self._check(d, cx, cy, r, self.c("muted"))
            t = plain(script["scenes"][i].get("show", ""))
            while textfit.text_width(past_font, t) > text_w and len(t) > 2:
                t = t[:-2] + "…"
            d.text((text_x, y + 8), t, font=past_font, fill=self._hex("muted"))
            y += row_past
        cur_i = upto[-1]
        lines, size, _ = current_block(cur_i)
        r = 42
        cx, cy = X0 + 40 + 42, y + 52
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=self.c("accent"))
        f_num = textfit.font(str(self.fonts.black), 46)
        num = str(len(upto))
        d.text((cx - textfit.text_width(f_num, num) / 2, cy - 33), num, font=f_num, fill=self._hex("background"))
        textfit.draw_lines(img, lines, self.fonts.black, size, x=text_x, y=y + 6, align="left",
                           color=self._hex("text"), accent=self._hex("accent"))
        self._source_line(img, script, script["scenes"][cur_i], bottom + 18)
        return img

    def _myth_fact(self, script: dict, idx: int) -> Image.Image:
        img = self.blank()
        d = ImageDraw.Draw(img)
        scene = script["scenes"][idx]
        if scene.get("kind") == "myth":
            self._card(img, CARD_TOP, CARD_BOTTOM, edge=self.c("danger"))
            r = 28
            cx, cy = X0 + 40 + r, CARD_TOP + 40 + r
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=self.c("danger"))
            self._cross(d, cx, cy, r, (255, 255, 255, 255))
            f = textfit.font(str(self.fonts.bold), 34)
            d.text((cx + r + 16, cy - 24), "흔한 오해", font=f, fill=self._hex("danger"))
            inner_w = CONTENT_W - 80
            lines, size = textfit.fit(scene.get("show", ""), self.fonts.black, inner_w, 3, 88, 56)
            h = textfit.block_height(len(lines), size)
            top = CARD_TOP + 130
            y = top + max(0, (CARD_BOTTOM - 40 - top - h) / 2)
            textfit.draw_lines(img, lines, self.fonts.black, size, x=X0 + 40, y=y, align="left",
                               color=self._hex("text"), accent=self._hex("danger"))
            return img
        # fact: 바로 앞 오해를 작게 지우고, 사실 카드
        prev = next((script["scenes"][j] for j in range(idx - 1, -1, -1)
                     if script["scenes"][j].get("kind") == "myth"), None)
        top = CARD_TOP
        if prev:
            f = textfit.font(str(self.fonts.bold), 38)
            t = plain(prev.get("show", ""))
            while textfit.text_width(f, t) > CONTENT_W - 70 and len(t) > 2:
                t = t[:-2] + "…"
            r = 20
            cx, cy = X0 + r, CARD_TOP + 30
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=self.c("danger", 200))
            self._cross(d, cx, cy, r, (255, 255, 255, 255))
            tx = X0 + 2 * r + 16
            d.text((tx, CARD_TOP + 6), t, font=f, fill=self._hex("muted"))
            tw = textfit.text_width(f, t)
            d.line([(tx, CARD_TOP + 34), (tx + tw, CARD_TOP + 34)], fill=self.c("muted"), width=4)
            top = CARD_TOP + 90
        self._card(img, top, CARD_BOTTOM, edge=self.c("ok"))
        r = 28
        cx, cy = X0 + 40 + r, top + 40 + r
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=self.c("ok"))
        self._check(d, cx, cy, r, self.c("background"))
        f = textfit.font(str(self.fonts.bold), 34)
        d.text((cx + r + 16, cy - 24), "사실은", font=f, fill=self._hex("ok"))
        inner_w = CONTENT_W - 80
        lines, size = textfit.fit(scene.get("show", ""), self.fonts.black, inner_w, 3, 88, 54)
        h = textfit.block_height(len(lines), size)
        t2 = top + 130
        y = t2 + max(0, (CARD_BOTTOM - 40 - t2 - h) / 2)
        textfit.draw_lines(img, lines, self.fonts.black, size, x=X0 + 40, y=y, align="left",
                           color=self._hex("text"), accent=self._hex("ok"))
        self._source_line(img, script, scene, CARD_BOTTOM + 18)
        return img

    def _cta(self, script: dict, scene: dict) -> Image.Image:
        img = self.blank()
        d = ImageDraw.Draw(img)
        f_logo = textfit.font(str(self.fonts.black), 128)
        w = textfit.text_width(f_logo, self.channel_name)
        d.text(((self.W - w) / 2, CARD_TOP + 10), self.channel_name, font=f_logo, fill=self._hex("accent"))
        f_tag = textfit.font(str(self.fonts.bold), 36)
        w = textfit.text_width(f_tag, self.tagline)
        d.text(((self.W - w) / 2, CARD_TOP + 186), self.tagline, font=f_tag, fill=self._hex("muted"))
        lines, size = textfit.fit(scene.get("show", ""), self.fonts.black, CONTENT_W, 2, 76, 52)
        y = textfit.draw_lines(img, lines, self.fonts.black, size, x=X0, y=CARD_TOP + 280,
                               align="center", box_width=CONTENT_W, color=self._hex("text"),
                               accent=self._hex("accent"))
        label = f"{self.contact_label} · {self.open_chat_name}" if self.open_chat else "구독하고 다음 편 받기"
        f = textfit.font(str(self.fonts.bold), 38)
        pw = textfit.text_width(f, label) + 56
        x = (self.W - pw) / 2
        bg = self.c("accent") if self.open_chat else (255, 0, 51, 255)
        fg = self._hex("background") if self.open_chat else "#FFFFFF"
        self._pill(img, x, y + 30, label, bg, fg, size=38, pad_x=28, pad_y=14)
        return img

    # ------------------------------------------------------------------ 자막
    def caption_layer(self, text: str) -> Image.Image:
        img = self.blank()
        size = 56
        f = textfit.font(str(self.fonts.black), size)
        lines = text.split("\n")
        lh = size * 1.3
        widths = [textfit.text_width(f, l) for l in lines]
        box_w = max(widths) + 60
        box_h = lh * len(lines) + 34
        top = SUB_CY - box_h / 2
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((SUB_CX - box_w / 2, top, SUB_CX + box_w / 2, top + box_h),
                            radius=22, fill=(0, 0, 0, 150))
        for i, (line, w) in enumerate(zip(lines, widths)):
            d.text((SUB_CX - w / 2, top + 14 + i * lh), line, font=f, fill="#FFFFFF",
                   stroke_width=3, stroke_fill="#000000")
        return img

    # ------------------------------------------------------------------ 타임라인
    def timeline(self, script: dict, spans: list[tuple[float, float]], total: float) -> list[dict]:
        """장면·자막 덩어리별 (시작, 끝, 장면 번호, 자막) 목록."""
        f = textfit.font(str(self.fonts.black), 56)
        events: list[dict] = []
        scenes = script["scenes"]
        for i, sc in enumerate(scenes):
            s_start = 0.0 if i == 0 else spans[i][0]
            s_end = spans[i + 1][0] if i + 1 < len(scenes) else total
            chunks = textfit.chunk_caption(sc.get("say", ""), f, SUB_W - 60, 2)
            weights = [max(1, len(c.replace("\n", ""))) for c in chunks]
            a, b = spans[i]
            t = a
            for j, (chunk, wgt) in enumerate(zip(chunks, weights)):
                dur = (b - a) * wgt / sum(weights)
                c_start = s_start if j == 0 else t
                c_end = s_end if j == len(chunks) - 1 else t + dur
                events.append({"scene": i, "chunk": j, "text": chunk, "start": c_start, "end": c_end})
                t += dur
        return events

    # ------------------------------------------------------------------ 만들기
    def render(self, script: dict, spans: list[tuple[float, float]], total: float,
               voice_wav: Path, out_mp4: Path, key: str) -> dict[str, Any]:
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        W, H, fps = self.W, self.H, self.fps
        n_frames = int(round(total * fps))
        events = self.timeline(script, spans, total)

        static = self.static_layer()
        scene_imgs = {i: self.scene_layer(script, i) for i in range(len(script["scenes"]))}
        states: dict[tuple[int, int], np.ndarray] = {}
        base_no_scene: dict[tuple[int, int], Image.Image] = {}
        for ev in events:
            k = (ev["scene"], ev["chunk"])
            cap = self.caption_layer(ev["text"])
            under = Image.alpha_composite(static, cap)
            base_no_scene[k] = under
            states[k] = np.array(
                Image.alpha_composite(Image.alpha_composite(static, scene_imgs[ev["scene"]]), cap), dtype=np.uint8)

        track = np.array(self.c("muted", 70), dtype=np.uint8)
        fill = np.array(self.c("accent"), dtype=np.uint8)
        scene_starts = {}
        for ev in events:
            scene_starts.setdefault(ev["scene"], ev["start"])

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            footage = self.pick_footage(key)
            bgm = self.pick_bgm(key)
            bg_png = self.background_png(tdp / "bg.png")
            cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y"]
            if footage:
                cmd += ["-stream_loop", "-1", "-i", str(footage)]
            else:
                cmd += ["-loop", "1", "-framerate", str(fps), "-i", str(bg_png)]
            cmd += ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-framerate", str(fps), "-i", "pipe:0"]
            cmd += ["-i", str(voice_wav)]
            if bgm:
                cmd += ["-stream_loop", "-1", "-i", str(bgm)]
            bg_chain = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
            if footage:
                bg_chain += (",eq=saturation=0.75,gblur=sigma=5,"
                             "drawbox=x=0:y=0:w=iw:h=ih:color=black@0.55:t=fill")
            bg_chain += f",fps={fps}[bg]"
            vf = f"{bg_chain};[bg][1:v]overlay=0:0:format=auto,format=yuv420p[v]"
            af = "[2:a]loudnorm=I=-15:TP=-1.5:LRA=11,aresample=44100[voice]"
            if bgm:
                af += (f";[3:a]volume={self.bgm_volume:.3f},aresample=44100[bgm];"
                       "[voice][bgm]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]")
            else:
                af += ";[voice]anull[a]"
            cmd += ["-filter_complex", f"{vf};{af}", "-map", "[v]", "-map", "[a]",
                    "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", self.preset, "-crf", str(self.crf),
                    "-r", str(fps), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
                    "-movflags", "+faststart", str(out_mp4)]
            err_path = tdp / "ffmpeg.err"
            with open(err_path, "w", encoding="utf-8") as err:
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err,
                                        **media.no_window())
                assert proc.stdin is not None
                ev_i = 0
                try:
                    for n in range(n_frames):
                        t = n / fps
                        while ev_i + 1 < len(events) and events[ev_i + 1]["start"] <= t:
                            ev_i += 1
                        ev = events[ev_i]
                        k = (ev["scene"], ev["chunk"])
                        since = t - scene_starts[ev["scene"]]
                        pop = int(since * fps)
                        if ev["chunk"] == 0 and 0 <= pop < POP_FRAMES:
                            frame = self._pop_frame(base_no_scene[k], scene_imgs[ev["scene"]], pop)
                        else:
                            frame = states[k]
                        frame[BAR_Y:BAR_Y + BAR_H, X0:X1] = track
                        filled = int(CONTENT_W * min(1.0, t / total))
                        if filled > 0:
                            frame[BAR_Y:BAR_Y + BAR_H, X0:X0 + filled] = fill
                        proc.stdin.write(frame.tobytes())
                finally:
                    proc.stdin.close()
                    code = proc.wait()
            if code != 0:
                raise RuntimeError("영상 만들기 실패: " + err_path.read_text(encoding="utf-8", errors="replace")[:600])

        sheet = out_mp4.with_name(out_mp4.stem + "_장면.png")
        self.contact_sheet(script, events, static, scene_imgs, sheet)
        return {"path": str(out_mp4), "seconds": round(total, 2), "frames": n_frames,
                "footage": str(footage) if footage else "", "bgm": str(bgm) if bgm else "",
                "contact_sheet": str(sheet)}

    def _pop_frame(self, under: Image.Image, layer: Image.Image, i: int) -> np.ndarray:
        k = (i + 1) / POP_FRAMES
        ease = 1 - (1 - k) ** 3
        moved = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        moved.paste(layer, (0, int((1 - ease) * 36)))
        if ease < 1:
            alpha = moved.getchannel("A").point(lambda a: int(a * ease))
            moved.putalpha(alpha)
        return np.array(Image.alpha_composite(under, moved), dtype=np.uint8)

    def stills(self, script: dict, out_dir: Path) -> list[Path]:
        """장면마다 한 장씩 큰 그림으로 내보낸다(블로그에 붙일 사진)."""
        out_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as td:
            bg = Image.open(self.background_png(Path(td) / "bg.png")).convert("RGBA")
        base = Image.alpha_composite(bg, self.static_layer())
        files = []
        for i in range(len(script["scenes"])):
            frame = Image.alpha_composite(base, self.scene_layer(script, i))
            path = out_dir / f"장면_{i + 1:02d}.jpg"
            frame.convert("RGB").save(path, quality=90)
            files.append(path)
        return files

    def contact_sheet(self, script: dict, events: list[dict], static: Image.Image,
                      scene_imgs: dict[int, Image.Image], out: Path) -> Path:
        """장면마다 한 장씩 뽑아 한눈에 보는 그림(검수·승인용)."""
        with tempfile.TemporaryDirectory() as td:
            bg = Image.open(self.background_png(Path(td) / "bg.png")).convert("RGBA")
        thumbs = []
        for i in range(len(script["scenes"])):
            ev = next(e for e in events if e["scene"] == i)
            frame = Image.alpha_composite(bg, static)
            frame = Image.alpha_composite(frame, scene_imgs[i])
            frame = Image.alpha_composite(frame, self.caption_layer(ev["text"]))
            thumbs.append(frame.convert("RGB").resize((360, 640), Image.LANCZOS))
        cols = 4
        rows = (len(thumbs) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 360 + (cols + 1) * 12, rows * 640 + (rows + 1) * 12), (24, 24, 24))
        for i, t in enumerate(thumbs):
            r, c = divmod(i, cols)
            sheet.paste(t, (12 + c * 372, 12 + r * 652))
        sheet.save(out)
        return out
