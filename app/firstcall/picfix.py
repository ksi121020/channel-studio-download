"""그림 손보기(0.5.1): 제미니 그림의 '흐린 띠'를 찾아 잘라 낸다.

제미니가 세로 그림을 그릴 때 가끔 가운데만 선명한 사진이고 위·아래에 흐린 띠가 따로 붙어 나온다
(액자 속 사진처럼 가로로 반듯한 경계가 두 줄 생긴다). 그대로 쓰면 장면이 어색하게 잘려 보이므로
  - 그릴 때: 띠가 보이면 한 번 다시 그린다(studio/visual.py)
  - 쓸 때: 그래도 띠가 있으면 선명한 가운데만 잘라 쓴다(뒤에는 같은 그림을 흐리게 깐다)
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

_W = 270            # 살펴볼 때 줄이는 폭(빠르게)


def _sharp(a: np.ndarray) -> float:
    if a.shape[0] < 3 or a.shape[1] < 3:
        return 0.0
    lap = np.abs(a[1:-1, 1:-1] * 4 - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:])
    return float(lap.mean())


def bands(img: Image.Image) -> tuple[float, float] | None:
    """흐린 띠가 위·아래에 붙어 있으면 선명한 가운데의 (위, 아래) 위치를 0~1 로. 없으면 None.

    가로로 곧은 경계(거의 모든 세로줄에서 밝기가 한꺼번에 바뀌는 줄)가 위쪽과 아래쪽에 하나씩 있고,
    적어도 한쪽 바깥이 안쪽보다 훨씬 흐릴 때만 띠로 본다(탁자 끝·수평선 같은 진짜 경계와 구별)."""
    try:
        g0 = img.convert("L")
    except Exception:
        return None
    if g0.width < 32 or g0.height < 64:
        return None
    h = max(64, int(g0.height * _W / g0.width))
    g = np.asarray(g0.resize((_W, h), Image.BILINEAR), dtype=np.float32)
    d = np.abs(np.diff(g, axis=0))
    row, frac = d.mean(axis=1), (d > 12).mean(axis=1)
    floor = max(12.0, 5.0 * (float(np.median(row)) + 0.5))

    def seams(lo: float, hi: float) -> list[int]:
        ys = [y for y in range(int(h * lo), int(h * hi)) if row[y] >= floor and frac[y] >= 0.5]
        return sorted(ys, key=lambda y: -row[y])[:3]

    tops, bots = seams(0.06, 0.42), seams(0.58, 0.94)
    if not tops or not bots:
        return None
    small = g0.resize((_W, h), Image.BILINEAR)
    soft = np.asarray(small.filter(ImageFilter.GaussianBlur(5)), dtype=np.float32)
    for t in tops:
        for b in bots:
            if b - t < h * 0.3:
                continue
            # 1) 위·아래 바깥이 둘 다 안쪽보다 훨씬 흐리다
            r_top = _sharp(g[max(0, t - 40):t + 1]) / max(0.05, _sharp(g[t + 1:t + 42]))
            r_bot = _sharp(g[b + 1:b + 42]) / max(0.05, _sharp(g[max(0, b - 40):b + 1]))
            if r_top < 0.5 and r_bot < 0.5:
                return (t + 2) / h, (b - 1) / h
            # 2) 바깥 띠가 가운데 사진을 크게 키워 흐리게 한 것과 닮았다(흐린 배경 채우기)
            big = ImageOps.fit(small.crop((0, t + 2, _W, b - 1)), (_W, h), Image.BILINEAR)
            c = np.asarray(big.filter(ImageFilter.GaussianBlur(5)), dtype=np.float32)
            for sl in (slice(0, max(1, t - 3)), slice(min(h - 1, b + 3), h)):
                x, y = soft[sl].ravel(), c[sl].ravel()
                if x.size > 50 and x.std() > 1 and y.std() > 1 and float(np.corrcoef(x, y)[0, 1]) >= 0.6:
                    return (t + 2) / h, (b - 1) / h
    return None


def banded_bytes(data: bytes) -> bool:
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return False
    return bands(im) is not None


def unband(img: Image.Image) -> Image.Image:
    """흐린 띠가 있으면 선명한 가운데만 잘라 돌려준다(없으면 그대로)."""
    b = bands(img)
    if b is None:
        return img
    top, bot = int(img.height * b[0]), int(img.height * b[1])
    if bot - top < img.height * 0.25:
        return img
    return img.crop((0, top, img.width, bot))


def fill(img: Image.Image, W: int, H: int) -> Image.Image:
    """그림을 W x H 에 꽉 채운다. 띠는 잘라 내고, 비율이 많이 다르면 같은 그림을 흐리게 깔고 가운데에 놓는다."""
    src = unband(img.convert("RGB"))
    ar_src, ar_dst = src.width / src.height, W / H
    if abs(np.log(ar_src / ar_dst)) <= 0.3:
        return ImageOps.fit(src, (W, H), Image.LANCZOS)
    back = ImageOps.fit(src, (max(8, W // 6), max(8, H // 6)), Image.BILINEAR)
    back = back.filter(ImageFilter.GaussianBlur(6)).resize((W, H), Image.BILINEAR)
    out = ImageEnhance.Brightness(back).enhance(0.55)
    scale = min(W / src.width, H / src.height)
    fw, fh = max(1, int(src.width * scale)), max(1, int(src.height * scale))
    out.paste(src.resize((fw, fh), Image.LANCZOS), ((W - fw) // 2, (H - fh) // 2))
    return out
