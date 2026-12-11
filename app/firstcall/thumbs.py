"""썸네일: 바탕 그림 위에 크고 굵은 글자를 얹는다(0.5.1, 0.7.1 디자인 6가지).

바탕은 제미니가 그린 그림이거나 영상의 한 장면이다. 글자는 1~2줄, 강조(*말*)는 노란색,
굵은 검은 테두리와 그림자를 넣고, 글자 쪽 바탕을 살짝 어둡게 해서 작은 화면에서도 읽히게 한다.
쇼츠 썸네일은 9:16(1080x1920), 롱폼은 16:9(1280x720). 유튜브 한도(2MB)보다 작게 저장한다.

0.7.1(2026-12-11 대표님): 채널마다 원하는 디자인이 달라서 디자인을 6가지로 늘렸다.
  card   인물·화면 카드형  실사 인물 + 노란 꼬리표 + 굵은 두 줄 + 오른쪽 위 화면 카드(마리오퀵 1편형)
  center 가운데 큰 글자형  가운데 큰 두 줄, 강조 단어 색(예전 기본)
  versus 비교형           왼쪽·오른쪽(쇼츠는 위·아래)을 나눠 전·후를 견준다. 가운데 VS
  number 큰 숫자형         금액·배수·퍼센트를 아주 크게
  news   뉴스형           빨간 꼬리표 띠 + 아래 자막 바
  mood   감성 일상형       사진을 크게, 글자는 작고 부드럽게
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from . import motion, picfix, textfit
from .script import plain

SIZES = {"short": (1080, 1920), "long": (1280, 720)}
MAX_BYTES = 1_900_000

DESIGNS = ("card", "center", "versus", "number", "news", "mood")
DEFAULT_DESIGN = "center"
NAMES = {"card": "인물·화면 카드형", "center": "가운데 큰 글자형", "versus": "비교형", "number": "큰 숫자형",
         "news": "뉴스형", "mood": "감성 일상형"}
DESCS = {
    "card": "실사 인물(감정이 보이게) + 노란 꼬리표(누구 이야기인지) + 굵은 두 줄 글자(둘째 줄 노랑) + 오른쪽 위 화면 카드(앱 화면·장면 캡처)",
    "center": "그림 한가운데 아주 큰 두 줄 글자, 강조 단어만 노랑. 가장 단순하고 멀리서도 읽힌다",
    "versus": "화면을 둘로 나눠 왼쪽(전·흔한 생각)과 오른쪽(후·맞는 것)을 견준다. 양쪽 위에 이름표, 가운데 VS",
    "number": "금액·배수·퍼센트 같은 숫자 하나를 화면을 꽉 채울 만큼 크게, 그 위에 짧은 설명",
    "news": "왼쪽 위 빨간 꼬리표 띠 + 아래 검은 자막 바(뉴스 속보처럼). 정보·사건을 전할 때",
    "mood": "사진을 크게 살리고 글자는 작고 부드럽게(굵은 테두리 없이). 일상·감성·브이로그",
}
# 그림(제미니)에 줄 구도 설명: 글자·카드가 들어갈 자리를 비워 둔다
PROMPT_HINT = {
    "card": {"long": "A realistic Korean adult showing a strong, clear emotion (worried, shocked or relieved), "
                     "upper body, placed on the left half of the frame; the right side of the photo is a calm, darker "
                     "background where an app screenshot card will be placed later.",
             "short": "A realistic Korean adult showing a strong, clear emotion, upper body in the lower half of the "
                      "frame; the top third is a calm, plain background where an app screenshot card will be placed."},
    "center": {"long": "One big clear subject in the middle, strong contrast, dramatic light; uncluttered background "
                       "around the center where big title text will be placed.",
               "short": "One big clear subject in the middle or lower half; the upper part is a plain, uncluttered "
                        "background where big title text will be placed."},
    "versus": {"long": "One clear subject that reads well when the frame is split into left and right halves; "
                       "simple background.",
               "short": "One clear subject that reads well when the frame is split into top and bottom halves; "
                        "simple background."},
    "number": {"long": "One big clear subject on the left third of the frame; the right two thirds are a dark, plain "
                       "background where a huge number will be placed.",
               "short": "One clear subject in the lower third; the middle and top are a dark, plain background where "
                        "a huge number will be placed."},
    "news": {"long": "A realistic documentary-style news photo of the situation, natural light, slightly dramatic; "
                     "keep the bottom third simple because a caption bar sits there.",
             "short": "A realistic documentary-style news photo of the situation; keep the lower third simple "
                      "because a caption bar sits there."},
    "mood": {"long": "A warm, soft, natural everyday lifestyle photo with gentle light and pleasant colors; "
                     "keep the bottom left a little simple for small text.",
             "short": "A warm, soft, natural everyday lifestyle photo with gentle light and pleasant colors; "
                      "keep the lower third a little simple for small text."},
}
RED = (229, 72, 77, 255)
NEWS_RED = (214, 40, 40, 255)
NUM_RE = re.compile(r"\d[\d,.]*\s*(?:%|퍼센트|배|만\s?원|천\s?원|억\s?원|억|원|만|천|개|명|일|시간|분|초|km|kg|년|달|주|번|콜|곳|가지)?")


def name_of(design: str) -> str:
    return NAMES.get(design, NAMES[DEFAULT_DESIGN])


def clean_design(design: Any, default: str = DEFAULT_DESIGN) -> str:
    return design if design in DESIGNS else default


# ---------------------------------------------------------------------- 공통 도구
def _gradient(W: int, H: int, layout: str) -> Image.Image:
    a = np.zeros((H, W), dtype=np.float32)
    if layout == "top":
        h = int(H * 0.5)
        a[:h, :] = np.linspace(190, 0, h)[:, None]
    elif layout == "bottom":
        h = int(H * 0.55)
        a[H - h:, :] = np.linspace(0, 200, h)[:, None]
    elif layout == "left":
        w = int(W * 0.62)
        a[:, :w] = np.linspace(200, 0, w)[None, :]
    else:
        a[:, :] = 70
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
    return img


def _shade(W: int, H: int, *, left: float = 0.0, right: float = 0.0, bottom: float = 0.0, top: float = 0.0,
           reach: float = 0.6, flat: float = 0.0) -> Image.Image:
    """가장자리에서 안쪽으로 옅어지는 검은 그림자(0~255). 글자 쪽 바탕을 어둡게 한다."""
    a = np.full((H, W), flat, dtype=np.float32)
    if left:
        w = max(1, int(W * reach))
        a[:, :w] = np.maximum(a[:, :w], np.linspace(left, 0, w)[None, :])
    if right:
        w = max(1, int(W * reach))
        a[:, W - w:] = np.maximum(a[:, W - w:], np.linspace(0, right, w)[None, :])
    if bottom:
        h = max(1, int(H * reach))
        a[H - h:, :] = np.maximum(a[H - h:, :], np.linspace(0, bottom, h)[:, None])
    if top:
        h = max(1, int(H * reach))
        a[:h, :] = np.maximum(a[:h, :], np.linspace(top, 0, h)[:, None])
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.putalpha(Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "L"))
    return img


def _lines(text: str, n: int = 2) -> list[str]:
    out = [x.strip() for x in str(text or "").replace("\\n", "\n").split("\n") if x.strip()]
    if len(out) > n:                       # 줄이 많으면 뒤 줄을 붙인다
        out = out[:n - 1] + [" ".join(out[n - 1:])]
    return out or [" "]


def _segs(lines: list[str], f: Any, auto: bool) -> list[list[tuple[str, bool]]]:
    """줄마다 (글자, 강조) 조각. 강조(*말*)가 하나도 없으면 둘째 줄을 강조한다(auto)."""
    out = []
    for line in lines:
        w = textfit.wrap(line, f, 10 ** 6)[:1]
        out.append(w[0] if w else [(line.replace("*", ""), False)])
    if auto and len(out) >= 2 and not any(on for segs in out for _, on in segs):
        out[1] = [(s, True) for s, _ in out[1]]
    return out


def _fit(font_path: Path, lines: list[str], max_w: float, start: int, lo: int, step: int = 4) -> int:
    size = start
    while size > lo:
        f = textfit.font(str(font_path), size)
        if max(textfit.text_width(f, x.replace("*", "")) for x in lines) <= max_w:
            break
        size -= step
    return max(lo, size)


def _vm(f: Any) -> tuple[float, float]:
    """글자가 실제로 그려지는 위·아래(그리는 y 에서 얼마나 떨어지는지). 한글은 y+0.3배~y+1.26배쯤에 찍힌다."""
    box = f.getbbox("가힣닭1")
    return float(box[1]), float(box[3])


def _y_bottom(bottom: float, n: int, lh: float, f: Any) -> float:
    """보이는 글자 덩어리의 아래 끝이 bottom 에 오게 하는 첫 줄 y."""
    return bottom - ((n - 1) * lh + _vm(f)[1])


def _y_center(cy: float, n: int, lh: float, f: Any) -> float:
    """보이는 글자 덩어리의 가운데가 cy 에 오게 하는 첫 줄 y."""
    t, b = _vm(f)
    return cy - ((n - 1) * lh + b - t) / 2 - t


def _top_of(y0: float, f: Any) -> float:
    """첫 줄 y 로 그렸을 때 보이는 글자의 위 끝."""
    return y0 + _vm(f)[0]


def _pill_h(size: int, pad: float = 0.45) -> float:
    return size * 1.18 + 2 * size * pad * 0.6


def _cover(img: Image.Image, w: int, h: int, centering: tuple[float, float] = (0.5, 0.5)) -> Image.Image:
    """그림을 w x h 에 잘라 꽉 채운다(띠 없이). 나눈 화면(비교형)에 쓴다."""
    return ImageOps.fit(picfix.unband(img.convert("RGB")), (max(1, w), max(1, h)), Image.LANCZOS, centering=centering)


def _draw_text(canvas: Image.Image, segs_lines: list[list[tuple[str, bool]]], f: Any, *, x: float, y0: float,
               lh: float, align: str, width: float, hl: tuple, ink: tuple = (255, 255, 255, 255),
               stroke: int = 8, stroke_fill: tuple = (0, 0, 0, 255), shadow: int = 10,
               shadow_fill: tuple = (0, 0, 0, 200)) -> tuple[float, float, float, float]:
    """줄들을 그린다. align: left(x 에서 시작) | center(x~x+width 가운데). 돌려주는 값: 그린 범위."""
    W, H = canvas.size
    txt = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d, ds = ImageDraw.Draw(txt), ImageDraw.Draw(sh)
    x_min, x_max = float(W), 0.0
    for i, segs in enumerate(segs_lines):
        w = sum(textfit.text_width(f, s) for s, _ in segs)
        cx = x + (width - w) / 2 if align == "center" else x
        y = y0 + i * lh
        x_min, x_max = min(x_min, cx), max(x_max, cx + w)
        for s, on in segs:
            if shadow:
                ds.text((cx + shadow * 0.8, y + shadow * 1.2), s, font=f, fill=shadow_fill, stroke_width=stroke,
                        stroke_fill=shadow_fill)
            d.text((cx, y), s, font=f, fill=hl if on else ink, stroke_width=stroke, stroke_fill=stroke_fill)
            cx += textfit.text_width(f, s)
    if shadow:
        canvas.alpha_composite(sh.filter(ImageFilter.GaussianBlur(shadow)))
    canvas.alpha_composite(txt)
    return x_min, y0, x_max, y0 + lh * len(segs_lines)


def _pill(canvas: Image.Image, text: str, font_path: Path, size: int, x: float, y: float, *, bg: tuple,
          fg: tuple, align: str = "left", radius: float | None = None, pad: float = 0.45) -> tuple[float, float, float, float]:
    """둥근 꼬리표. align=center 면 x 가 가운데. 돌려주는 값: 꼬리표 범위."""
    text = plain(text)[:24]
    if not text.strip():
        return x, y, x, y
    f = textfit.font(str(font_path), size)
    tw = textfit.text_width(f, text)
    px, py = size * pad * 1.4, size * pad * 0.6
    w, h = tw + 2 * px, size * 1.18 + 2 * py
    if align == "center":
        x -= w / 2
    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle((x, y, x + w, y + h), radius=h / 2 if radius is None else radius, fill=bg)
    top = y + py - size * 0.06
    d.text((x + px, top), text, font=f, fill=fg)
    return x, y, x + w, y + h


def _card(canvas: Image.Image, card: Image.Image, box: tuple[float, float, float, float], *, anchor: str = "tr",
          border: int = 8, radius: int = 20, tilt: float = 0.0) -> tuple[float, float, float, float]:
    """화면 카드(앱 화면·장면 캡처)를 흰 테두리·그림자와 함께 얹는다. box 안에 비율을 지켜 맞춘다."""
    bx, by, bw, bh = box
    src = picfix.unband(card.convert("RGB"))
    scale = min(bw / src.width, bh / src.height)
    if src.width * scale < bw * 0.62:               # 너무 세로로 긴 그림은 가로를 채우고 위쪽을 잘라 쓴다
        w = int(bw * 0.78)
        h = int(min(bh, w * src.height / src.width))
        src = ImageOps.fit(src, (w, h), Image.LANCZOS, centering=(0.5, 0.0))
    else:
        w, h = max(8, int(src.width * scale)), max(8, int(src.height * scale))
        src = src.resize((w, h), Image.LANCZOS)
    pad = border + 24
    layer = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    shadow = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((pad - border + 6, pad - border + 12, pad + w + border + 6,
                                              pad + h + border + 12), radius=radius + border, fill=(0, 0, 0, 170))
    layer.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(12)))
    ImageDraw.Draw(layer).rounded_rectangle((pad - border, pad - border, pad + w + border, pad + h + border),
                                            radius=radius + border, fill=(255, 255, 255, 255))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    layer.paste(src, (pad, pad), mask)
    if tilt:
        layer = layer.rotate(tilt, resample=Image.BICUBIC, expand=True)
    lw, lh_ = layer.size
    if anchor == "tr":
        x, y = bx + bw - lw + pad, by - pad
    elif anchor == "tc":
        x, y = bx + (bw - lw) / 2, by - pad
    else:
        x, y = bx - pad, by - pad
    canvas.alpha_composite(layer, (int(x), int(y)))
    return x + pad, y + pad, x + lw - pad, y + lh_ - pad


def _base(bg: Image.Image, W: int, H: int, color: float = 1.12, contrast: float = 1.06,
          bright: float = 1.0) -> Image.Image:
    img = picfix.fill(bg, W, H)            # 위·아래 흐린 띠가 붙은 그림은 가운데만 쓴다
    img = ImageEnhance.Color(img).enhance(color)
    img = ImageEnhance.Contrast(img).enhance(contrast)
    if bright != 1.0:
        img = ImageEnhance.Brightness(img).enhance(bright)
    return img.convert("RGBA")


def big_of(text: str, big: str = "") -> str:
    """큰 숫자형에 쓸 숫자: big 이 있으면 그것, 없으면 글에서 첫 숫자(단위까지)."""
    b = plain(big or "").strip()
    if b:
        return b[:10]
    m = NUM_RE.search(plain(text or "").replace("\n", " "))
    return m.group(0).strip()[:10] if m else ""


# ---------------------------------------------------------------------- 디자인
def compose(bg: Image.Image, text: str, layout: str, look: motion.Look, shape: str = "short",
            badge: str = "", *, design: str = DEFAULT_DESIGN, tag: str = "", big: str = "",
            card: Image.Image | None = None, labels: list[str] | None = None) -> Image.Image:
    """썸네일 한 장. design 이 없거나 모르는 값이면 예전 모양(center).

    tag: 꼬리표(누구·무엇 이야기인지 짧게), big: 큰 숫자형의 숫자, card: 화면 카드로 얹을 그림(인물·화면 카드형),
    labels: 비교형의 [왼쪽, 오른쪽] 이름표."""
    design = clean_design(design)
    if design == "card":
        return _d_card(bg, text, look, shape, tag, card)
    if design == "versus":
        return _d_versus(bg, text, look, shape, labels or [], big, card)
    if design == "number":
        num = big_of(text, big)
        if num:
            return _d_number(bg, text, look, shape, num, tag)
    if design == "news":
        return _d_news(bg, text, look, shape, tag)
    if design == "mood":
        return _d_mood(bg, text, look, shape, tag)
    return _d_center(bg, text, layout, look, shape, badge or tag)


def _d_center(bg: Image.Image, text: str, layout: str, look: motion.Look, shape: str, badge: str) -> Image.Image:
    """가운데 큰 글자형(예전 기본). layout: top | bottom | center | left."""
    W, H = SIZES.get(shape, SIZES["short"])
    base = _base(bg, W, H)
    base.alpha_composite(_gradient(W, H, layout))
    lines_in = [x.strip() for x in str(text or "").replace("\\n", "\n").split("\n") if x.strip()][:3] or [" "]
    f_path = look.fonts.cover(" ".join(lines_in), look.fonts.punch)
    if shape == "short":
        max_w, start, lo = W - 110, 190, 90
    else:
        max_w = int(W * (0.58 if layout == "left" else 0.9))
        start, lo = 150, 64
    size = _fit(f_path, lines_in, max_w, start, lo, 6)
    f = textfit.font(str(f_path), size)
    stroke = max(6, int(size * 0.1))
    lh = size * 1.12
    block_h = lh * len(lines_in)
    if layout == "top":
        y0 = H * (0.14 if shape == "short" else 0.1)
    elif layout == "bottom":
        y0 = H * (0.86 if shape == "short" else 0.9) - block_h
    else:
        y0 = (H - block_h) / 2
    segs = _segs(lines_in, f, auto=True)
    if layout == "left":
        _draw_text(base, segs, f, x=W * 0.05, y0=y0, lh=lh, align="left", width=max_w, hl=look.c("highlight"),
                   stroke=stroke)
    else:
        _draw_text(base, segs, f, x=0, y0=y0, lh=lh, align="center", width=W, hl=look.c("highlight"), stroke=stroke)
    if badge:
        size_b = 44 if shape == "short" else 34
        x = W / 2 if layout != "left" else W * 0.05
        _pill(base, badge, look.fonts.title, size_b, x, H * 0.05, bg=look.c("accent"), fg=(20, 20, 20, 255),
              align="center" if layout != "left" else "left", pad=0.5)
    return base.convert("RGB")


def _d_card(bg: Image.Image, text: str, look: motion.Look, shape: str, tag: str,
            card: Image.Image | None) -> Image.Image:
    """인물·화면 카드형: 인물 사진 + 노란 꼬리표 + 굵은 두 줄 + 화면 카드."""
    W, H = SIZES.get(shape, SIZES["short"])
    base = _base(bg, W, H, color=1.08, contrast=1.08)
    lines = _lines(text, 2)
    f_path = look.fonts.cover(" ".join(lines), look.fonts.punch)
    hl = look.c("highlight")
    if shape == "short":
        base.alpha_composite(_shade(W, H, bottom=225, reach=0.55, top=90 if card is not None else 0))
        if card is not None:
            _card(base, card, (W * 0.08, H * 0.07, W * 0.84, H * 0.34), anchor="tc", border=9, radius=24)
        size = _fit(f_path, lines, W - 120, 170, 84)
        f = textfit.font(str(f_path), size)
        lh = size * 1.08
        y0 = _y_bottom(H * 0.9, len(lines), lh, f)
        _draw_text(base, _segs(lines, f, auto=True), f, x=0, y0=y0, lh=lh, align="center", width=W, hl=hl,
                   stroke=max(7, int(size * 0.09)), shadow=12)
        if tag:
            ts = max(40, min(64, int(size * 0.42)))
            _pill(base, tag, look.fonts.title, ts, W / 2, _top_of(y0, f) - _pill_h(ts) - size * 0.22, bg=hl,
                  fg=(18, 18, 18, 255), align="center", radius=ts * 0.35)
        return base.convert("RGB")
    base.alpha_composite(_shade(W, H, left=205, reach=0.68))
    base.alpha_composite(_shade(W, H, bottom=170, reach=0.5))
    if card is not None:
        _card(base, card, (W * 0.55, H * 0.07, W * 0.42, H * 0.6), anchor="tr", border=7, radius=16, tilt=-1.5)
    max_w = W * (0.6 if card is not None else 0.88)
    size = _fit(f_path, lines, max_w, 150, 64)
    f = textfit.font(str(f_path), size)
    lh = size * 1.06
    y0 = _y_bottom(H * 0.93, len(lines), lh, f)
    x = W * 0.045
    _draw_text(base, _segs(lines, f, auto=True), f, x=x, y0=y0, lh=lh, align="left", width=max_w, hl=hl,
               stroke=max(6, int(size * 0.09)), shadow=10)
    if tag:
        ts = max(28, min(46, int(size * 0.36)))
        _pill(base, tag, look.fonts.title, ts, x, _top_of(y0, f) - _pill_h(ts) - size * 0.18, bg=hl,
              fg=(18, 18, 18, 255), radius=ts * 0.35)
    return base.convert("RGB")


def _d_versus(bg: Image.Image, text: str, look: motion.Look, shape: str, labels: list[str], big: str,
              card: Image.Image | None) -> Image.Image:
    """비교형: 왼쪽(전·흔한 생각, 흐리고 어둡게) | 오른쪽(후·맞는 것, 또렷하게). 쇼츠는 위 | 아래."""
    W, H = SIZES.get(shape, SIZES["short"])
    hl = look.c("highlight")
    labels = [plain(x)[:12] for x in labels if str(x or "").strip()][:2]
    other = card if card is not None else bg
    base = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    lines = _lines(text, 2)
    f_path = look.fonts.cover(" ".join(lines), look.fonts.punch)
    big = plain(big or "").strip()[:10]
    if shape == "short":
        h1 = H // 2
        a = ImageEnhance.Brightness(ImageEnhance.Color(_cover(other, W, h1)).enhance(0.25)).enhance(0.62)
        b = ImageEnhance.Color(_cover(bg, W, H - h1)).enhance(1.15)
        base.paste(a.convert("RGBA"), (0, 0))
        base.paste(b.convert("RGBA"), (0, h1))
        base.alpha_composite(_shade(W, H, bottom=225, reach=0.32))
        d = ImageDraw.Draw(base)
        d.rectangle((0, h1 - 6, W, h1 + 6), fill=(255, 255, 255, 255))
        ls = 58
        if len(labels) >= 1:
            _pill(base, labels[0], look.fonts.title, ls, W * 0.06, H * 0.05, bg=RED, fg=(255, 255, 255, 255), radius=14)
        if len(labels) >= 2:
            _pill(base, labels[1], look.fonts.title, ls, W * 0.06, h1 + H * 0.035, bg=hl, fg=(18, 18, 18, 255),
                  radius=14)
        _vs(base, W / 2, h1, 86, look)
        size = _fit(f_path, lines, W - 120, 140, 72)
        f = textfit.font(str(f_path), size)
        lh = size * 1.08
        y0 = _y_bottom(H * 0.92, len(lines), lh, f)
        _draw_text(base, _segs(lines, f, auto=True), f, x=0, y0=y0, lh=lh, align="center", width=W, hl=hl,
                   stroke=max(7, int(size * 0.09)))
        if big:
            fb_path = look.fonts.cover(big, look.fonts.punch)
            bs = _fit(fb_path, [big], W * 0.8, 230, 110)
            fb = textfit.font(str(fb_path), bs)
            room_top, room_bot = h1 + H * 0.09, _top_of(y0, f) - H * 0.02
            yb = _y_center((room_top + room_bot) / 2, 1, bs, fb)
            _draw_text(base, [[(big, True)]], fb, x=0, y0=yb, lh=bs, align="center", width=W, hl=hl,
                       stroke=max(8, int(bs * 0.08)))
        return base.convert("RGB")
    w1 = W // 2
    a = ImageEnhance.Brightness(ImageEnhance.Color(_cover(other, w1, H)).enhance(0.25)).enhance(0.62)
    b = ImageEnhance.Color(_cover(bg, W - w1, H)).enhance(1.15)
    base.paste(a.convert("RGBA"), (0, 0))
    base.paste(b.convert("RGBA"), (w1, 0))
    base.alpha_composite(_shade(W, H, bottom=215, reach=0.45))
    ImageDraw.Draw(base).rectangle((w1 - 5, 0, w1 + 5, H), fill=(255, 255, 255, 255))
    ls = 38
    if len(labels) >= 1:
        _pill(base, labels[0], look.fonts.title, ls, w1 / 2, H * 0.06, bg=RED, fg=(255, 255, 255, 255),
              align="center", radius=10)
    if len(labels) >= 2:
        _pill(base, labels[1], look.fonts.title, ls, w1 + (W - w1) / 2, H * 0.06, bg=hl, fg=(18, 18, 18, 255),
              align="center", radius=10)
    size = _fit(f_path, lines, W * 0.9, 108, 56)
    f = textfit.font(str(f_path), size)
    lh = size * 1.08
    y0 = _y_bottom(H * 0.94, len(lines), lh, f)
    text_top = _top_of(y0, f)
    if big:
        fb_path = look.fonts.cover(big, look.fonts.punch)
        bs = _fit(fb_path, [big], (W - w1) * 0.86, 170, 80)
        fb = textfit.font(str(fb_path), bs)
        room_top, room_bot = H * 0.06 + _pill_h(ls) + H * 0.03, text_top - H * 0.03
        yb = _y_center((room_top + room_bot) / 2, 1, bs, fb)
        _draw_text(base, [[(big, True)]], fb, x=w1, y0=yb, lh=bs, align="center", width=W - w1, hl=hl,
                   stroke=max(7, int(bs * 0.08)))
    _vs(base, w1, (H * 0.06 + _pill_h(ls) + text_top) / 2, 56, look)
    _draw_text(base, _segs(lines, f, auto=True), f, x=0, y0=y0, lh=lh, align="center", width=W, hl=hl,
               stroke=max(6, int(size * 0.09)))
    return base.convert("RGB")


def _vs(canvas: Image.Image, cx: float, cy: float, r: float, look: motion.Look) -> None:
    d = ImageDraw.Draw(canvas)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 255, 255, 255), outline=(0, 0, 0, 255),
              width=max(3, int(r * 0.08)))
    f = textfit.font(str(look.fonts.cover("VS", look.fonts.punch)), int(r * 0.95))
    w = textfit.text_width(f, "VS")
    d.text((cx - w / 2, _y_center(cy, 1, r, f)), "VS", font=f, fill=(18, 18, 18, 255))


def _d_number(bg: Image.Image, text: str, look: motion.Look, shape: str, num: str, tag: str) -> Image.Image:
    """큰 숫자형: 숫자 하나를 아주 크게(강조 색), 그 위에 짧은 설명."""
    W, H = SIZES.get(shape, SIZES["short"])
    hl = look.c("highlight")
    lines = [x for x in _lines(text, 2) if plain(x).strip() and plain(x).strip() != num][:2]
    if shape == "short":
        base = _base(bg, W, H, bright=0.92)
        base.alpha_composite(_shade(W, H, flat=70, top=170, reach=0.65))
        box = (0.0, W * 1.0)
        cy = H * 0.46
    else:
        base = _base(bg, W, H, bright=0.95)
        base.alpha_composite(_shade(W, H, right=225, reach=0.7))
        box = (W * 0.36, W * 0.6)
        cy = H * 0.5
    x0, wbox = box
    fb_path = look.fonts.cover(num, look.fonts.punch)
    bs = _fit(fb_path, [num], wbox * 0.9, 420 if shape == "short" else 330, 120, 6)
    fb = textfit.font(str(fb_path), bs)
    tb, bb = _vm(fb)
    big_h = bb - tb
    f, lh, text_h, gap = None, 0.0, 0.0, 0.0
    if lines:
        f_path = look.fonts.cover(" ".join(lines), look.fonts.punch)
        size = _fit(f_path, lines, wbox * 0.92, 120 if shape == "short" else 84, 44)
        f = textfit.font(str(f_path), size)
        lh = size * 1.1
        t, b = _vm(f)
        text_h = (len(lines) - 1) * lh + b - t
        gap = size * 0.45
    top = cy - (text_h + gap + big_h) / 2
    if lines and f is not None:
        y0 = top - _vm(f)[0]
        _draw_text(base, _segs(lines, f, auto=False), f, x=x0, y0=y0, lh=lh, align="center", width=wbox, hl=hl,
                   stroke=max(5, int(lh * 0.08)))
    yb = top + text_h + gap - tb
    _draw_text(base, [[(num, True)]], fb, x=x0, y0=yb, lh=bs, align="center", width=wbox, hl=hl,
               stroke=max(9, int(bs * 0.07)), shadow=14)
    if tag:
        if shape == "short":
            _pill(base, tag, look.fonts.title, 52, W / 2, H * 0.08, bg=hl, fg=(18, 18, 18, 255), align="center",
                  radius=16)
        else:
            _pill(base, tag, look.fonts.title, 34, W * 0.04, H * 0.07, bg=hl, fg=(18, 18, 18, 255), radius=10)
    return base.convert("RGB")


def _d_news(bg: Image.Image, text: str, look: motion.Look, shape: str, tag: str) -> Image.Image:
    """뉴스형: 왼쪽 위 빨간 꼬리표 띠 + 아래 검은 자막 바."""
    W, H = SIZES.get(shape, SIZES["short"])
    hl = look.c("highlight")
    base = _base(bg, W, H, color=1.04, contrast=1.1)
    label = plain(tag or "").strip()[:12] or "핵심 정리"
    lines = _lines(text, 2)
    f_path = look.fonts.cover(" ".join(lines), look.fonts.punch)
    ft_path = look.fonts.cover(label, look.fonts.title)
    if shape == "short":
        bar_top, bar_h = H * 0.64, H * 0.24
        ts, ty = 64, H * 0.07
        max_w, start, lo = W - 150, 120, 60
    else:
        bar_top, bar_h = H * 0.66, H * 0.34
        ts, ty = 44, H * 0.07
        max_w, start, lo = W * 0.88, 92, 44
    ft = textfit.font(str(ft_path), ts)
    tw = textfit.text_width(ft, label)
    band_h = ts * 1.7
    d = ImageDraw.Draw(base)
    d.rectangle((0, ty, tw + ts * 1.6, ty + band_h), fill=NEWS_RED)
    d.rectangle((0, ty + band_h, tw + ts * 1.6, ty + band_h + 6), fill=(255, 255, 255, 255))
    d.text((ts * 0.8, _y_center(ty + band_h / 2, 1, ts, ft)), label, font=ft, fill=(255, 255, 255, 255))
    bar = Image.new("RGBA", (W, int(bar_h) + 1), (10, 12, 18, 226))
    base.alpha_composite(bar, (0, int(bar_top)))
    d = ImageDraw.Draw(base)
    d.rectangle((0, bar_top, 16, H), fill=NEWS_RED)
    d.rectangle((0, bar_top - 6, W, bar_top), fill=NEWS_RED)
    size = _fit(f_path, lines, max_w, start, lo)
    f = textfit.font(str(f_path), size)
    lh = size * 1.16
    while size > lo and (len(lines) - 1) * lh + _vm(f)[1] - _vm(f)[0] > bar_h * 0.82:
        size -= 4
        f = textfit.font(str(f_path), size)
        lh = size * 1.16
    y0 = _y_center(bar_top + bar_h / 2, len(lines), lh, f)
    _draw_text(base, _segs(lines, f, auto=True), f, x=W * 0.06, y0=y0, lh=lh, align="left", width=max_w, hl=hl,
               stroke=0, shadow=0)
    return base.convert("RGB")


def _d_mood(bg: Image.Image, text: str, look: motion.Look, shape: str, tag: str) -> Image.Image:
    """감성 일상형: 사진을 크게, 글자는 작고 부드럽게(얇은 테두리)."""
    W, H = SIZES.get(shape, SIZES["short"])
    base = _base(bg, W, H, color=1.04, contrast=1.0, bright=1.03)
    base.alpha_composite(Image.new("RGBA", (W, H), (255, 196, 140, 20)))
    base.alpha_composite(_shade(W, H, bottom=150, reach=0.45))
    lines = _lines(text, 2)
    f_path = look.fonts.cover(" ".join(lines), look.fonts.title)
    soft = look.c("highlight")
    if shape == "short":
        size = _fit(f_path, lines, W - 160, 104, 56)
        f = textfit.font(str(f_path), size)
        lh = size * 1.22
        y0 = _y_bottom(H * 0.88, len(lines), lh, f)
        _draw_text(base, _segs(lines, f, auto=False), f, x=0, y0=y0, lh=lh, align="center", width=W, hl=soft,
                   stroke=3, stroke_fill=(0, 0, 0, 120), shadow=8, shadow_fill=(0, 0, 0, 150))
        if tag:
            _pill(base, tag, look.fonts.body, 40, W / 2, _top_of(y0, f) - _pill_h(40) - 26, bg=(255, 255, 255, 235),
                  fg=(40, 40, 40, 255), align="center")
        return base.convert("RGB")
    size = _fit(f_path, lines, W * 0.62, 86, 44)
    f = textfit.font(str(f_path), size)
    lh = size * 1.22
    x = W * 0.05
    y0 = _y_bottom(H * 0.92, len(lines), lh, f)
    _draw_text(base, _segs(lines, f, auto=False), f, x=x, y0=y0, lh=lh, align="left", width=W * 0.62, hl=soft,
               stroke=3, stroke_fill=(0, 0, 0, 120), shadow=8, shadow_fill=(0, 0, 0, 150))
    if tag:
        _pill(base, tag, look.fonts.body, 28, x, _top_of(y0, f) - _pill_h(28) - 18, bg=(255, 255, 255, 235),
              fg=(40, 40, 40, 255))
    return base.convert("RGB")


# ---------------------------------------------------------------------- 키 없이 보여 줄 디자인 그림
def demo_background(shape: str, seed: int = 0) -> Image.Image:
    """디자인 그림용 바탕(그림 없이): 부드러운 색 + 사람 모양 실루엣."""
    W, H = SIZES.get(shape, SIZES["short"])
    rng = np.random.default_rng(seed)
    top = np.array([46, 66, 96], dtype=np.float32) + rng.integers(-10, 10, 3)
    bot = np.array([18, 22, 34], dtype=np.float32)
    t = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    arr = (top * (1 - t) + bot * t) * np.ones((1, W, 1), dtype=np.float32)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
    d = ImageDraw.Draw(img)
    cx = W * (0.3 if shape == "long" else 0.5)
    hr = min(W, H) * (0.12 if shape == "long" else 0.11)
    cy = H * (0.36 if shape == "long" else 0.56)
    body = (150, 160, 178)
    d.ellipse((cx - hr, cy - hr, cx + hr, cy + hr), fill=body)
    d.rounded_rectangle((cx - hr * 2.3, cy + hr * 1.15, cx + hr * 2.3, cy + hr * 5), radius=int(hr * 1.4), fill=body)
    return img.filter(ImageFilter.GaussianBlur(2))


def demo_card(shape: str) -> Image.Image:
    """디자인 그림용 화면 카드(앱 화면처럼 줄이 그어진 흰 판)."""
    w, h = (640, 420) if shape == "long" else (900, 560)
    img = Image.new("RGB", (w, h), (246, 248, 252))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w, h * 0.14), fill=(60, 110, 200))
    for i in range(5):
        y = h * (0.2 + i * 0.15)
        d.rounded_rectangle((w * 0.05, y, w * 0.95, y + h * 0.11), radius=10,
                            fill=(120, 200, 255) if i in (1, 2) else (226, 232, 240))
    d.rounded_rectangle((w * 0.04, h * 0.33, w * 0.96, h * 0.63), radius=12, outline=(229, 72, 77), width=6)
    return img


DEMO_TEXT = {
    "card": ("이 글자가\n*크게* 들어가요", "누구 이야기", "", []),
    "center": ("가운데에\n*크게* 들어가요", "", "", []),
    "versus": ("둘을 견주면\n*차이*가 보여요", "", "", ["이전", "이후"]),
    "number": ("한 줄 설명", "", "1.5배", []),
    "news": ("자막 바에 *핵심*을\n짧게 적어요", "꼬리표", "", []),
    "mood": ("작고 부드러운 글자로\n*감성*을 살려요", "오늘의 기록", "", []),
}


def demo(design: str, look: motion.Look, shape: str) -> Image.Image:
    """키 없이 보여 줄 디자인 견본(가짜 바탕·가짜 화면 카드)."""
    design = clean_design(design)
    text, tag, big, labels = DEMO_TEXT[design]
    card = demo_card(shape) if design == "card" else None
    return compose(demo_background(shape, DESIGNS.index(design)), text, "center", look, shape, design=design,
                   tag=tag, big=big, card=card, labels=labels)


def save(img: Image.Image, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    for q in (92, 86, 80, 72):
        img.save(path, "JPEG", quality=q, optimize=True)
        if path.stat().st_size <= MAX_BYTES:
            break
    return path


def info(path: Path) -> dict[str, Any]:
    return {"file": path.name, "bytes": path.stat().st_size if path.exists() else 0}
