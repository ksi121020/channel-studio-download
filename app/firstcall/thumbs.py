"""썸네일(0.5.1): 바탕 그림 위에 크고 굵은 글자를 얹는다.

바탕은 제미니가 그린 그림이거나 영상의 한 장면이다. 글자는 1~2줄, 강조(*말*)는 노란색,
굵은 검은 테두리와 그림자를 넣고, 글자 쪽 바탕을 살짝 어둡게 해서 작은 화면에서도 읽히게 한다.
쇼츠 썸네일은 9:16(1080x1920), 롱폼은 16:9(1280x720). 유튜브 한도(2MB)보다 작게 저장한다.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from . import motion, picfix, textfit

SIZES = {"short": (1080, 1920), "long": (1280, 720)}
MAX_BYTES = 1_900_000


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


def compose(bg: Image.Image, text: str, layout: str, look: motion.Look, shape: str = "short",
            badge: str = "") -> Image.Image:
    W, H = SIZES.get(shape, SIZES["short"])
    base = picfix.fill(bg, W, H)            # 위·아래 흐린 띠가 붙은 그림은 가운데만 쓴다
    base = ImageEnhance.Contrast(ImageEnhance.Color(base).enhance(1.12)).enhance(1.06).convert("RGBA")
    base.alpha_composite(_gradient(W, H, layout))
    lines_in = [x.strip() for x in str(text or "").replace("\\n", "\n").split("\n") if x.strip()][:3] or [" "]
    f_path = look.fonts.cover(" ".join(lines_in), look.fonts.punch)
    if shape == "short":
        max_w, start, lo = W - 110, 190, 90
    else:
        max_w = int(W * (0.58 if layout == "left" else 0.9))
        start, lo = 150, 64
    # 줄마다 같은 크기로(가장 긴 줄이 폭에 맞게)
    size = start
    while size > lo:
        f = textfit.font(str(f_path), size)
        if max(textfit.text_width(f, x.replace("*", "")) for x in lines_in) <= max_w:
            break
        size -= 6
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
    hl = look.c("highlight")
    txt = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d, ds = ImageDraw.Draw(txt), ImageDraw.Draw(sh)
    for i, line in enumerate(lines_in):
        segs = textfit.wrap(line, f, 10 ** 6)[:1]
        segs = segs[0] if segs else [(line, False)]
        if not any(on for _, on in segs) and i == 1 and len(lines_in) >= 2:
            segs = [(s, True) for s, _ in segs]               # 강조 표시가 없으면 둘째 줄을 노랗게
        w = sum(textfit.text_width(f, s) for s, _ in segs)
        x = (W - w) / 2 if layout != "left" else W * 0.05
        y = y0 + i * lh
        for s, on in segs:
            ds.text((x + 8, y + 12), s, font=f, fill=(0, 0, 0, 200), stroke_width=stroke, stroke_fill=(0, 0, 0, 200))
            d.text((x, y), s, font=f, fill=hl if on else (255, 255, 255, 255), stroke_width=stroke,
                   stroke_fill=(0, 0, 0, 255))
            x += textfit.text_width(f, s)
    base.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
    base.alpha_composite(txt)
    if badge:
        fb = textfit.font(str(look.fonts.title), 44 if shape == "short" else 34)
        bw = textfit.text_width(fb, badge) + 44
        bh = (44 if shape == "short" else 34) + 26
        bx, by = (W - bw) / 2 if layout != "left" else W * 0.05, H * 0.05
        dd = ImageDraw.Draw(base)
        dd.rounded_rectangle((bx, by, bx + bw, by + bh), radius=bh / 2, fill=look.c("accent"))
        dd.text((bx + 22, by + 10), badge, font=fb, fill=(20, 20, 20, 255))
    return base.convert("RGB")


def save(img: Image.Image, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    for q in (92, 86, 80, 72):
        img.save(path, "JPEG", quality=q, optimize=True)
        if path.stat().st_size <= MAX_BYTES:
            break
    return path


def info(path: Path) -> dict[str, Any]:
    return {"file": path.name, "bytes": path.stat().st_size if path.exists() else 0}
