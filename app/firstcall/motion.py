"""모션그래픽 장면(0.5.1): 글씨만 나오는 화면 대신 움직이는 그래픽.

장면마다 '틀'(template)을 하나 고른다. 틀은 장면 시간 t(초)를 받아 그 순간의 그림(RGBA)을 돌려준다.
들어오는 움직임(튀어나오기·그려지기)은 처음 1초 안팎에 끝나고, 그 뒤는 같은 그림이라 렌더러가 재사용한다.

틀 목록
  keyword   큰 글자가 한 단어씩 튀어나온다(훅·결론)
  counter   숫자가 0에서 올라간다(7일, 2L, 30%)
  chat      카톡처럼 말풍선이 하나씩 뜬다(사연·대화 재연)
  compare   왼쪽 X · 오른쪽 O 로 나란히 비교한다
  steps     1→2→3 순서가 화살표로 이어진다
  checklist 항목에 체크가 하나씩 그려진다
  scale     단계 막대 위로 표시가 움직여 한 칸을 가리킨다(색 단계, 위험도)
  quiz      보기 3개 가운데 정답이 켜진다
  warning   경고 표시가 깜빡이며 '반전'을 알린다
글자는 모두 화면 글자(show)·연출안의 title/items/number 에서 온다. 그림 안에 새 사실을 지어내지 않는다.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import textfit
from .script import plain

TEMPLATES = ("keyword", "counter", "chat", "compare", "steps", "checklist", "scale", "quiz", "warning", "cta")
TEMPLATE_KO = {"keyword": "큰 글자", "counter": "숫자 올라가기", "chat": "카톡 대화", "compare": "X·O 비교",
               "steps": "순서", "checklist": "체크리스트", "scale": "단계 막대", "quiz": "퀴즈",
               "warning": "경고·반전", "cta": "마무리(채널)"}
SETTLE = 1.6          # 이 시간 뒤로는 그림이 바뀌지 않는다(렌더러가 같은 그림을 다시 쓴다)


# ---------------------------------------------------------------------- 움직임 곡선
def clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return a if x < a else b if x > b else x


def ease_out(x: float) -> float:
    x = clamp(x)
    return 1 - (1 - x) ** 3


def ease_back(x: float, s: float = 1.7) -> float:
    """살짝 넘쳤다 돌아오는 움직임(튀어나오기)."""
    x = clamp(x)
    x -= 1
    return x * x * ((s + 1) * x + s) + 1


def ease_in_out(x: float) -> float:
    x = clamp(x)
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def progress(t: float, start: float, dur: float) -> float:
    return clamp((t - start) / dur) if dur > 0 else (1.0 if t >= start else 0.0)


# ---------------------------------------------------------------------- 색·글꼴
def rgba(h: str, a: int = 255) -> tuple[int, int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def mix(c1: tuple, c2: tuple, k: float) -> tuple[int, int, int, int]:
    return tuple(int(a + (b - a) * k) for a, b in zip(c1, c2))  # type: ignore[return-value]


def luminance(c: tuple) -> float:
    r, g, b = (x / 255 for x in c[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@dataclass
class FontSet:
    """역할별 글꼴. 좋은 글꼴이 글꼴 폴더에 있으면 그것을, 없으면 Noto Sans KR 을 쓴다."""
    caption: Path
    title: Path
    punch: Path
    body: Path
    serif: Path | None = None

    @classmethod
    def find(cls, fonts_dir: Path, prefer: str = "") -> "FontSet":
        """글꼴 폴더에서 역할별 글꼴을 고른다. prefer: noto | pretendard | paperlogy | blackhan | ""(있는 것 가운데 가장 좋은 것)."""
        def pick(*names: str) -> Path | None:
            for n in names:
                p = fonts_dir / n
                if p.exists():
                    return p
            return None

        black = pick("NotoSansKR-Black.otf") or next(iter(sorted(fonts_dir.glob("*.otf"))), fonts_dir / "NotoSansKR-Black.otf")
        bold = pick("NotoSansKR-Bold.otf") or black
        if prefer == "noto":
            return cls(caption=black, title=black, punch=black, body=bold)
        pre_cap = pick("Pretendard-ExtraBold.otf", "Pretendard-Black.otf")
        pre_black = pick("Pretendard-Black.otf", "Pretendard-ExtraBold.otf")
        pre_body = pick("Pretendard-Bold.otf", "Pretendard-SemiBold.otf")
        paper = pick("Paperlogy-9Black.ttf", "Paperlogy-8ExtraBold.ttf")
        han = pick("BlackHanSans-Regular.ttf")
        if prefer == "pretendard":
            return cls(caption=pre_cap or black, title=pre_black or black, punch=pre_black or black, body=pre_body or bold)
        if prefer == "paperlogy":
            return cls(caption=pre_cap or black, title=paper or black, punch=paper or black, body=pre_body or bold)
        if prefer == "blackhan":
            return cls(caption=pre_cap or black, title=pre_black or black, punch=han or black, body=pre_body or bold)
        return cls(
            caption=pre_cap or black,
            title=paper or pre_black or black,
            punch=han or paper or black,
            body=pre_body or bold,
            serif=pick("NotoSerifKR-Black.otf", "NotoSerifKR-Bold.otf"),
        )

    def cover(self, text: str, preferred: Path | None = None) -> Path:
        """글자를 모두 가진 글꼴(먼저 preferred). 블랙한산스처럼 기호가 적은 글꼴에 ①·→ 가 있으면 다른 굵은 글꼴로."""
        first = preferred or self.title
        body = plain(str(text or ""))
        if not body.strip():
            return first
        best, best_miss = first, None
        zero = "0" in body
        for p in (first, self.title, self.punch, self.caption, self.body):
            if not p or not Path(p).exists():
                continue
            miss = textfit.missing(p, body) + (1 if zero and textfit.zero_like_o(p) else 0)
            if miss == 0:
                return p
            if best_miss is None or miss < best_miss:
                best, best_miss = p, miss
        return best


@dataclass
class Look:
    """화면 크기·색·글꼴. 묶음 설정의 영상 색(theme)에서 만든다."""
    W: int
    H: int
    fonts: FontSet
    theme: dict[str, str] = field(default_factory=dict)
    top: int | None = None          # 내용 칸 위쪽(채널 이름·표시 문구 아래). 없으면 기본값
    media: bool = False             # 사진·영상 위에 그리는지(글자에 테두리를 둘러 읽히게)

    def c(self, key: str, a: int = 255) -> tuple[int, int, int, int]:
        d = {"background": "#0E1726", "background2": "#16263D", "accent": "#FFC83D", "text": "#FFFFFF",
             "muted": "#9FB0C7", "danger": "#FF5A5A", "ok": "#3DDC97", "highlight": "#FFD84D"}
        return rgba(self.theme.get(key) or d[key], a)

    @property
    def light(self) -> bool:
        """밝은 바탕인지(글자색을 정할 때 쓴다)."""
        return luminance(self.c("background")) > 0.55

    @property
    def ink(self) -> tuple[int, int, int, int]:
        return self.c("text") if self.light else (255, 255, 255, 255)

    @property
    def vertical(self) -> bool:
        return self.H > self.W

    @property
    def s(self) -> float:
        """세로 1080 기준 크기 비율(가로 영상에서도 같은 틀을 쓰려고)."""
        return min(self.W, self.H) / 1080

    # 내용이 들어가는 곳(쇼츠 화면의 버튼·제목에 가리지 않게)
    @property
    def box(self) -> tuple[int, int, int, int]:
        if self.vertical:
            top = self.top if self.top is not None else int(330 * self.s)
            return (int(70 * self.s), top, self.W - int(150 * self.s), int(1180 * self.s))
        top = self.top if self.top is not None else int(self.H * 0.12)
        return (int(self.W * 0.08), top, int(self.W * 0.92), int(self.H * 0.70))


def _hex(c: tuple) -> str:
    return "#%02X%02X%02X" % tuple(c[:3])


def on_media(look: Look) -> Look:
    """사진·영상 위에 얹는 틀의 색. 밝은 묶음 색(진한 글자)이면 사진 위에서 안 읽히므로
    흰 글자·밝은 강조색·어두운 카드로 바꾼다. 어두운 묶음 색이면 그대로."""
    if not look.light:
        return Look(look.W, look.H, look.fonts, dict(look.theme), look.top, media=True)
    th = dict(look.theme)
    hl = look.c("highlight")
    acc = look.c("accent")
    brand = acc
    for k in (0.2, 0.35, 0.5, 0.65):                 # 브랜드 색을 밝게(어두운 사진 위에서도 보이게)
        if luminance(brand) >= 0.45:
            break
        brand = mix(acc, (255, 255, 255, 255), k)
    th.update({"background": "#11161C", "background2": "#1B232C", "text": "#FFFFFF", "muted": "#E2E8EE",
               "accent": _hex(acc) if luminance(acc) >= 0.45 else _hex(hl), "brand": _hex(brand)})
    return Look(look.W, look.H, look.fonts, th, look.top, media=True)


# ---------------------------------------------------------------------- 그리기 도구
def text_size(f: Any, text: str) -> tuple[float, float]:
    l, t, r, b = f.getbbox(text)
    return r - l, b - t


def draw_text_center(d: ImageDraw.ImageDraw, cx: float, cy: float, text: str, f: Any, fill: Any,
                     stroke: int = 0, stroke_fill: Any = None) -> None:
    d.text((cx, cy), text, font=f, fill=fill, anchor="mm", stroke_width=stroke, stroke_fill=stroke_fill)


def scaled(layer: Image.Image, k: float, center: tuple[float, float], canvas: tuple[int, int],
           alpha: float = 1.0) -> Image.Image:
    """layer 를 center 기준으로 k 배 키워 canvas 크기 투명 그림에 놓는다."""
    out = Image.new("RGBA", canvas, (0, 0, 0, 0))
    if k <= 0.01 or alpha <= 0.01:
        return out
    w, h = layer.size
    nw, nh = max(1, int(w * k)), max(1, int(h * k))
    lay = layer.resize((nw, nh), Image.BILINEAR) if (nw, nh) != (w, h) else layer
    if alpha < 1:
        a = lay.getchannel("A").point(lambda v: int(v * alpha))
        lay = lay.copy()
        lay.putalpha(a)
    out.alpha_composite(lay, (int(center[0] - nw / 2), int(center[1] - nh / 2)))
    return out


def text_layer(text: str, f: Any, fill: tuple, *, stroke: int = 0, stroke_fill: tuple = (0, 0, 0, 255),
               highlight: tuple | None = None, shadow: bool = True) -> Image.Image:
    """한 줄 글자를 딱 맞는 투명 그림으로(강조 *단어* 는 highlight 색)."""
    segs = [(seg, hl) for seg, hl in _split(text)]
    full = "".join(s for s, _ in segs)
    w, h = text_size(f, full)
    pad = stroke + 18
    ascent, descent = f.getmetrics()
    img = Image.new("RGBA", (int(w + pad * 2), int(ascent + descent + pad * 2)), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        x = pad
        for seg, _ in segs:
            sd.text((x + 4, pad + 6), seg, font=f, fill=(0, 0, 0, 110), stroke_width=stroke, stroke_fill=(0, 0, 0, 110))
            x += f.getlength(seg)
        img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
    d = ImageDraw.Draw(img)
    x = pad
    for seg, hl in segs:
        d.text((x, pad), seg, font=f, fill=(highlight if (hl and highlight) else fill),
               stroke_width=stroke, stroke_fill=stroke_fill)
        x += f.getlength(seg)
    return img


def _split(text: str) -> list[tuple[str, bool]]:
    from .script import split_highlight

    return [(s, hl) for s, hl in split_highlight(text)]


def round_rect(d: ImageDraw.ImageDraw, box: tuple, r: float, fill: Any = None, outline: Any = None,
               width: int = 1) -> None:
    d.rounded_rectangle(tuple(int(v) for v in box), radius=int(r), fill=fill, outline=outline, width=width)


def soft_shadow(size: tuple[int, int], box: tuple, r: float, blur: float = 18, alpha: int = 70,
                offset: tuple[int, int] = (0, 12)) -> Image.Image:
    sh = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(sh)
    x0, y0, x1, y1 = box
    d.rounded_rectangle((x0 + offset[0], y0 + offset[1], x1 + offset[0], y1 + offset[1]), radius=int(r),
                        fill=(0, 0, 0, alpha))
    return sh.filter(ImageFilter.GaussianBlur(blur))


def check_mark(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, k: float, color: tuple,
               width: int) -> None:
    """체크 표시를 k(0~1)만큼 그린다."""
    p1, p2, p3 = (cx - r * 0.55, cy + r * 0.02), (cx - r * 0.12, cy + r * 0.42), (cx + r * 0.62, cy - r * 0.45)
    if k <= 0:
        return
    first = min(1.0, k / 0.4)
    mid = (p1[0] + (p2[0] - p1[0]) * first, p1[1] + (p2[1] - p1[1]) * first)
    d.line([p1, mid], fill=color, width=width, joint="curve")
    if k > 0.4:
        sec = (k - 0.4) / 0.6
        end = (p2[0] + (p3[0] - p2[0]) * sec, p2[1] + (p3[1] - p2[1]) * sec)
        d.line([p2, end], fill=color, width=width, joint="curve")


def cross_mark(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, k: float, color: tuple, width: int) -> None:
    if k <= 0:
        return
    a = min(1.0, k / 0.5)
    d.line([(cx - r, cy - r), (cx - r + 2 * r * a, cy - r + 2 * r * a)], fill=color, width=width)
    if k > 0.5:
        b = (k - 0.5) / 0.5
        d.line([(cx + r, cy - r), (cx + r - 2 * r * b, cy - r + 2 * r * b)], fill=color, width=width)


# ---------------------------------------------------------------------- 바탕(모션 장면)
_BACK: dict[tuple, Image.Image] = {}


def backdrop(look: Look, seed: int = 0) -> Image.Image:
    """모션 장면 바탕(같은 크기·색·번호면 한 번 만든 것을 다시 쓴다)."""
    key = (look.W, look.H, tuple(sorted(look.theme.items())), seed)
    if key not in _BACK:
        if len(_BACK) > 24:
            _BACK.clear()
        _BACK[key] = _backdrop(look, seed)
    return _BACK[key].copy()


def _backdrop(look: Look, seed: int = 0) -> Image.Image:
    """모션 장면 바탕: 묶음 색 그라데이션 + 은은한 빛 + 점 무늬(정지 그림)."""
    W, H = look.W, look.H
    top = np.array(look.c("background")[:3], dtype=np.float32)
    bot = np.array(look.c("background2")[:3], dtype=np.float32)
    ys = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    grad = (top * (1 - ys) + bot * ys).repeat(W, axis=1)
    img = Image.fromarray(grad.astype(np.uint8), "RGB").convert("RGBA")
    k = 8                                   # 빛은 작게 그려 흐리게 한 뒤 키운다(빠르게)
    glow = Image.new("RGBA", (max(1, W // k), max(1, H // k)), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    rnd = np.random.default_rng(seed)
    for _ in range(3):
        r = rnd.uniform(0.35, 0.6) * W / k
        cx, cy = rnd.uniform(-0.1, 1.1) * W / k, rnd.uniform(0, 1) * H / k
        gd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=look.c("accent", 30 if look.light else 40))
    glow = glow.filter(ImageFilter.GaussianBlur(max(1, int(140 * look.s / k)))).resize((W, H), Image.BILINEAR)
    img.alpha_composite(glow)
    dots = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dots)
    step = int(54 * look.s)
    col = (0, 0, 0, 14) if look.light else (255, 255, 255, 12)
    for y in range(step // 2, H, step):
        for x in range(step // 2, W, step):
            dd.ellipse((x - 2, y - 2, x + 2, y + 2), fill=col)
    img.alpha_composite(dots)
    return img


# ---------------------------------------------------------------------- 틀
Frame = Callable[[float], Image.Image]


def build(kind: str, look: Look, plan: dict[str, Any], dur: float) -> Frame:
    """틀 이름으로 그리는 함수를 만든다. 모르는 틀이면 keyword."""
    fn = {"keyword": _keyword, "counter": _counter, "chat": _chat, "compare": _compare, "steps": _steps,
          "checklist": _checklist, "scale": _scale, "quiz": _quiz, "warning": _warning,
          "cta": _cta}.get(kind, _keyword)
    return fn(look, plan, dur)


def _title(plan: dict[str, Any]) -> str:
    return str(plan.get("title") or plan.get("show") or "").strip()


def _items(plan: dict[str, Any], n: int = 6) -> list[str]:
    return [str(x).strip() for x in (plan.get("items") or []) if str(x).strip()][:n]


def _title_layer(look: Look, text: str, max_w: float, size: int, color: tuple, highlight: tuple,
                 font: Path | None = None) -> Image.Image:
    """제목(최대 2줄)을 투명 그림으로. 강조는 highlight 색."""
    f_path = look.fonts.cover(text, font or look.fonts.title)
    lines, sz = textfit.fit(text, f_path, max_w, 2, size, int(size * 0.55), step=4)
    f = textfit.font(str(f_path), sz)
    lh = sz * 1.18
    w = max([textfit.line_width(l, f) for l in lines] + [1])
    stroke = max(3, int(sz * 0.07)) if look.media else 0          # 사진 위: 검은 테두리로 또렷하게
    img = Image.new("RGBA", (int(w + 60 + stroke * 2), int(lh * len(lines) + 50 + stroke * 2)), (0, 0, 0, 0))
    textfit.draw_lines(img, lines, f_path, sz, x=30 + stroke, y=18 + stroke, box_width=w, color=_hex(color),
                       accent=_hex(highlight), line_gap=1.18, stroke=stroke, stroke_color="#0A0A0A")
    return img


def _keyword(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    """큰 글자가 단어씩 튀어나온다. 'number' 가 있으면 아래에 작게."""
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    text = _title(plan) or "?"
    words = [w for w in re.split(r"\s+", text) if w]
    f_path = look.fonts.cover(text, look.fonts.punch)
    color, hl = look.ink, look.c("accent") if look.light else look.c("highlight")
    lines, sz = textfit.fit(text, f_path, x1 - x0, 3, int(170 * look.s), int(80 * look.s), step=6)
    f = textfit.font(str(f_path), sz)
    lh = sz * 1.12
    # 단어마다 자리와 그림을 미리 정한다
    placed: list[tuple[Image.Image, float, float]] = []
    cy0 = (y0 + y1) / 2 - lh * (len(lines) - 1) / 2
    for li, line in enumerate(lines):
        line_text = "".join(s for s, _ in line)
        lw = textfit.text_width(f, line_text)
        x = (W - lw) / 2
        for seg, hl_on in line:
            for part in re.split(r"(\s+)", seg):
                if not part:
                    continue
                pw = textfit.text_width(f, part)
                if part.strip():
                    lay = text_layer(part, f, hl if hl_on else color, shadow=not look.light,
                                     stroke=int(5 * look.s) if not look.light else 0,
                                     stroke_fill=(0, 0, 0, 255))
                    placed.append((lay, x + pw / 2, cy0 + li * lh))
                x += pw
    sub = str(plan.get("number") or "").strip()
    sub_lay = _title_layer(look, sub, x1 - x0, int(64 * look.s), look.c("muted"), hl, look.fonts.body) if sub else None
    n = max(1, len(placed))
    gap = min(0.16, 0.9 / n)

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for i, (lay, cx, cy) in enumerate(placed):
            k = progress(t, 0.05 + i * gap, 0.32)
            if k <= 0:
                continue
            img.alpha_composite(scaled(lay, 0.6 + 0.4 * ease_back(k), (cx, cy), (W, H), alpha=min(1.0, k * 2)))
        if sub_lay is not None:
            k = progress(t, 0.15 + n * gap, 0.35)
            if k > 0:
                cy = cy0 + len(lines) * lh + 40 * look.s + (1 - ease_out(k)) * 40 * look.s
                img.alpha_composite(scaled(sub_lay, 1.0, (W / 2, cy), (W, H), alpha=k))
        return img

    frame.settle = max(0.05 + (n - 1) * gap + 0.32, (0.15 + n * gap + 0.35) if sub_lay is not None else 0)
    frame.cues = [(0.05, "pop")] + ([(0.05 + (n - 1) * gap, "pop")] if n > 2 else [])
    return frame


def _num_parts(raw: str) -> tuple[str, float | None, str, int]:
    """'1,500원' → ('', 1500, '원', 0), '2.5L' → ('', 2.5, 'L', 1). 숫자가 없으면 None."""
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)", raw)
    if not m:
        return raw, None, "", 0
    num = m.group(1)
    dec = len(num.split(".")[1]) if "." in num else 0
    return raw[:m.start()], float(num.replace(",", "")), raw[m.end():], dec


def _counter(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    raw = str(plan.get("number") or "").strip() or _title(plan)
    pre, value, post, dec = _num_parts(raw)
    color = look.c("accent")
    ring_r = int(min(290 * look.s, (y1 - y0) * 0.3))
    num_size = int(ring_r * 0.95)
    f_num = textfit.font(str(look.fonts.punch), num_size)
    unit_size = int(ring_r * 0.36)
    while unit_size > 30 and post and textfit.text_width(textfit.font(str(look.fonts.title), unit_size), post) > ring_r * 1.5:
        unit_size -= 4
    f_unit = textfit.font(str(look.fonts.title), unit_size)
    label = _title(plan) if plan.get("number") else ""
    label_lay = _title_layer(look, label, x1 - x0, int(78 * look.s), look.ink, look.c("accent"), look.fonts.title) \
        if label else None
    cy = y0 + ring_r + 40 * look.s

    def fmt(v: float) -> str:
        if value is None:
            return raw
        s = f"{v:,.{dec}f}" if dec else f"{int(round(v)):,}"
        return s

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        k = ease_out(progress(t, 0.1, 0.9))
        # 바깥 고리가 돈다
        box = (W / 2 - ring_r, cy - ring_r, W / 2 + ring_r, cy + ring_r)
        d.arc(box, 0, 360, fill=look.c("muted", 60), width=int(22 * look.s))
        d.arc(box, -90, -90 + 360 * k, fill=color, width=int(22 * look.s))
        num = pre + fmt((value or 0) * k) if value is not None else raw
        pop = 1.0 + 0.06 * math.sin(min(1.0, progress(t, 0.95, 0.25)) * math.pi)
        lay = text_layer(num, f_num, look.ink, shadow=True)
        img.alpha_composite(scaled(lay, pop, (W / 2, cy - (ring_r * 0.12 if post else 0)), (W, H)))
        if post:
            ul = text_layer(post, f_unit, color, shadow=False)
            img.alpha_composite(scaled(ul, 1.0, (W / 2, cy + ring_r * 0.5), (W, H), alpha=progress(t, 0.5, 0.3)))
        if label_lay is not None:
            kk = progress(t, 0.35, 0.4)
            img.alpha_composite(scaled(label_lay, 1.0, (W / 2, cy + ring_r + label_lay.height / 2 + 20 * look.s
                                                        + (1 - ease_out(kk)) * 30), (W, H), alpha=kk))
        return img

    frame.settle = 1.25
    frame.cues = [(0.1 + 0.1 * i, "tick") for i in range(9)] + [(1.0, "ding")]
    return frame


def _panel(look: Look, box: tuple, img_size: tuple[int, int]) -> Image.Image:
    """흰(어두운 바탕이면 짙은) 둥근 판 + 그림자."""
    lay = Image.new("RGBA", img_size, (0, 0, 0, 0))
    lay.alpha_composite(soft_shadow(img_size, box, 36 * look.s))
    d = ImageDraw.Draw(lay)
    if look.media:                     # 흐린 사진 위: 반투명 유리판(사진이 살짝 비친다)
        round_rect(d, box, 36 * look.s, fill=(14, 18, 24, 150), outline=(255, 255, 255, 70), width=max(2, int(2 * look.s)))
        return lay
    fill = (255, 255, 255, 245) if look.light else (24, 28, 36, 235)
    round_rect(d, box, 36 * look.s, fill=fill)
    return lay


CHAT_ME = ("나", "저", "내가", "기사", "기사님", "본인", "나(기사)")


def chat_speaker(raw: str, i: int) -> tuple[bool, str]:
    """0.6.1: 카톡 대화 한 줄 → (내 말인지, 말). '나: 말'·'사장님: 말' 처럼 말 주인이 적혀 있으면 그대로 따르고,
    없으면 예전처럼 번갈아(홀수 번째가 나)."""
    import re as _re
    s = plain(str(raw or "")).strip()
    m = _re.match(r"^([^:：]{1,14})\s*[:：]\s*(.+)$", s)
    if m:
        return m.group(1).strip() in CHAT_ME, m.group(2).strip()
    return i % 2 == 1, s


def _chat(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    """말풍선 대화 재연. items 의 홀수 번째는 왼쪽(상대), 짝수 번째는 오른쪽(나)."""
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    msgs = _items(plan, 6) or [_title(plan)]
    head = _title(plan)
    f = textfit.font(str(look.fonts.body), int(50 * look.s))
    fh = textfit.font(str(look.fonts.title), int(46 * look.s))
    panel = (x0, y0, x1, y1)
    base = _panel(look, panel, (W, H))
    d = ImageDraw.Draw(base)
    head_h = int(110 * look.s)
    round_rect(d, (x0, y0, x1, y0 + head_h), 36 * look.s, fill=look.c("accent"))
    d.rectangle((x0, y0 + head_h - 36 * look.s, x1, y0 + head_h), fill=look.c("accent"))
    if head:
        d.text((x0 + 40 * look.s, y0 + head_h / 2), textfit.clean(plain(head)[:22], fh), font=fh,
               fill=(20, 20, 20, 255) if luminance(look.c("accent")) > 0.6 else (255, 255, 255, 255), anchor="lm")
    bubbles: list[tuple[Image.Image, float, float, bool]] = []
    y = y0 + head_h + 40 * look.s
    max_w = (x1 - x0) * 0.72
    for i, m in enumerate(msgs):
        me, said = chat_speaker(m, i)
        lines = textfit.wrap(said, f, max_w - 60 * look.s)[:3]
        texts = ["".join(s for s, _ in l) for l in lines]
        bw = max(textfit.text_width(f, s) for s in texts) + 60 * look.s
        bh = len(texts) * 50 * look.s * 1.3 + 40 * look.s
        if y + bh > y1 - 30 * look.s:
            break
        lay = Image.new("RGBA", (int(bw), int(bh)), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        fill = look.c("highlight") if me else ((236, 239, 243, 255) if look.light else (54, 60, 72, 255))
        round_rect(ld, (0, 0, bw - 1, bh - 1), 30 * look.s, fill=fill)
        for j, s in enumerate(texts):
            ld.text((30 * look.s, 20 * look.s + j * 50 * look.s * 1.3), s, font=f,
                    fill=(20, 20, 20, 255) if (me or look.light) else (240, 240, 240, 255))
        bx = x1 - 40 * look.s - bw if me else x0 + 40 * look.s
        bubbles.append((lay, bx + bw / 2, y + bh / 2, me))
        y += bh + 28 * look.s
    step = min(0.7, max(0.35, (dur - 0.6) / max(1, len(bubbles))))

    bb = base.getbbox() or (0, 0, W, H)
    base_t = base.crop(bb)                       # 판만 잘라서 판 가운데를 기준으로 키운다
    bc = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        k0 = ease_out(progress(t, 0, 0.35))
        img.alpha_composite(scaled(base_t, 0.94 + 0.06 * k0, bc, (W, H), alpha=k0))
        for i, (lay, cx, cy, me) in enumerate(bubbles):
            k = progress(t, 0.3 + i * step, 0.28)
            if k > 0:
                img.alpha_composite(scaled(lay, 0.7 + 0.3 * ease_back(k), (cx, cy), (W, H), alpha=min(1.0, k * 2)))
        return img

    frame.settle = 0.3 + max(0, len(bubbles) - 1) * step + 0.3
    frame.cues = [(0.3 + i * step, "pop") for i in range(len(bubbles))]
    return frame


def _two_cards(look: Look, n_lines: int) -> tuple[tuple, tuple]:
    x0, y0, x1, y1 = look.box
    gap = 30 * look.s
    mid = (x0 + x1) / 2
    top = y0 + 150 * look.s
    bottom = min(y1, top + 270 * look.s + max(1, n_lines) * 56 * 1.3 * look.s + 60 * look.s)
    return (x0, top, mid - gap / 2, bottom), (mid + gap / 2, top, x1, bottom)


def _compare(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    """왼쪽(틀린 것) X, 오른쪽(맞는 것) O."""
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    its = _items(plan, 2)
    left, right = (its + ["", ""])[:2]
    title = _title(plan)
    title_lay = _title_layer(look, title, x1 - x0, int(86 * look.s), look.ink, look.c("accent")) if title else None
    f = textfit.font(str(look.fonts.body), int(56 * look.s))
    half = (x1 - x0 - 30 * look.s) / 2 - 70 * look.s
    n_lines = max(len(textfit.wrap(plain(x), f, half)[:5]) for x in (left or " ", right or " "))
    lb, rb = _two_cards(look, n_lines)
    bad, good = look.c("danger"), look.c("ok")

    def card(box: tuple, text: str, col: tuple) -> Image.Image:
        lay = _panel(look, box, (W, H))
        d = ImageDraw.Draw(lay)
        cw = box[2] - box[0]
        lines = textfit.wrap(plain(text), f, cw - 70 * look.s)[:5]
        yy = box[1] + 270 * look.s
        for ln in lines:
            s = "".join(c for c, _ in ln)
            d.text(((box[0] + box[2]) / 2, yy), s, font=f, fill=look.c("text") if look.light else (240, 240, 240, 255),
                   anchor="mm")
            yy += 56 * look.s * 1.3
        d.rectangle((box[0], box[1], box[2], box[1] + 14 * look.s), fill=col)
        return lay

    lc, rc = card(lb, left, bad), card(rb, right, good)

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if title_lay is not None:
            k = progress(t, 0, 0.35)
            img.alpha_composite(scaled(title_lay, 1.0, (W / 2, y0 + 60 * look.s + (1 - ease_out(k)) * 30), (W, H), alpha=k))
        for i, (lay, box, col, good_side) in enumerate(((lc, lb, bad, False), (rc, rb, good, True))):
            k = progress(t, 0.25 + i * 0.45, 0.35)
            if k <= 0:
                continue
            dx = (1 - ease_out(k)) * (-120 if i == 0 else 120) * look.s
            moved = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            moved.alpha_composite(lay, (int(dx), 0))
            if k < 1:
                moved.putalpha(moved.getchannel("A").point(lambda v, k=k: int(v * k)))
            img.alpha_composite(moved)
            d = ImageDraw.Draw(img)
            cx, cy, r = (box[0] + box[2]) / 2 + dx, box[1] + 130 * look.s, 70 * look.s
            mk = progress(t, 0.45 + i * 0.45, 0.35)
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)
            if good_side:
                check_mark(d, cx, cy, r * 0.75, mk, (255, 255, 255, 255), int(16 * look.s))
            else:
                cross_mark(d, cx, cy, r * 0.42, mk, (255, 255, 255, 255), int(16 * look.s))
        return img

    frame.settle = 1.3
    frame.cues = [(0.25, "whoosh"), (0.45, "buzz"), (0.9, "ding")]
    return frame


def _list_rows(look: Look, items: list[str], top: float, bottom: float) -> list[tuple[float, float]]:
    n = max(1, len(items))
    gap = 26 * look.s
    h = min(190 * look.s, (bottom - top - gap * (n - 1)) / n)
    return [(top + i * (h + gap), top + i * (h + gap) + h) for i in range(n)]


def _steps(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    its = _items(plan, 5) or [_title(plan)]
    title = _title(plan)
    title_lay = _title_layer(look, title, x1 - x0, int(80 * look.s), look.ink, look.c("accent")) if title else None
    top = y0 + (150 * look.s if title_lay is not None else 20 * look.s)
    rows = _list_rows(look, its, top, y1)
    f = textfit.font(str(look.fonts.body), int(54 * look.s))
    fn = textfit.font(str(look.fonts.punch), int(64 * look.s))
    start = max(0, min(len(its) - 1, int(plan.get("start") or 0)))      # 앞 장면에서 이미 보인 줄 수
    step = min(0.55, max(0.3, (dur - 0.6) / max(1, len(its) - start)))

    def when(i: int) -> float:
        return -1.0 if i < start else 0.2 + (i - start) * step

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if title_lay is not None:
            k = progress(t, 0, 0.35)
            img.alpha_composite(scaled(title_lay, 1.0, (W / 2, y0 + 60 * look.s), (W, H), alpha=k))
        d = ImageDraw.Draw(img)
        for i, (text, (ra, rb)) in enumerate(zip(its, rows)):
            k = 1.0 if i < start else progress(t, when(i), 0.3)
            if k <= 0:
                continue
            cx, cy, r = x0 + 70 * look.s, (ra + rb) / 2, 52 * look.s
            if i > 0:                                  # 위 칸에서 내려오는 선
                pa = rows[i - 1][1]
                d.line([(cx, pa - (rows[i - 1][1] - rows[i - 1][0]) / 2 + r), (cx, pa + (cy - pa - r) * ease_out(k))],
                       fill=look.c("accent"), width=int(8 * look.s))
            pop = ease_back(k)
            rr = r * (0.5 + 0.5 * pop)
            d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=look.c("accent"))
            num_col = (20, 20, 20, 255) if luminance(look.c("accent")) > 0.6 else (255, 255, 255, 255)
            d.text((cx, cy), str(i + 1), font=fn, fill=num_col, anchor="mm")
            box = (cx + r + 26 * look.s, ra, x1, rb)
            card = _panel(look, box, (W, H))
            if k < 1:
                card.putalpha(card.getchannel("A").point(lambda v, k=k: int(v * k)))
            img.alpha_composite(card, (int((1 - ease_out(k)) * 60 * look.s), 0))
            d = ImageDraw.Draw(img)
            lines = textfit.wrap(plain(text), f, box[2] - box[0] - 60 * look.s)[:2]
            yy = cy - (len(lines) - 1) * 54 * look.s * 0.65
            for ln in lines:
                d.text((box[0] + 34 * look.s + (1 - ease_out(k)) * 60 * look.s, yy), "".join(c for c, _ in ln), font=f,
                       fill=look.c("text") if look.light else (240, 240, 240, 255), anchor="lm")
                yy += 54 * look.s * 1.3
        return img

    frame.settle = 0.2 + max(0, len(its) - 1 - start) * step + 0.32
    frame.cues = [(when(i), "pop") for i in range(start, len(its))]
    return frame


def _checklist(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    its = _items(plan, 5) or [_title(plan)]
    title = _title(plan)
    title_lay = _title_layer(look, title, x1 - x0, int(80 * look.s), look.ink, look.c("accent")) if title else None
    top = y0 + (150 * look.s if title_lay is not None else 20 * look.s)
    rows = _list_rows(look, its, top, y1)
    f = textfit.font(str(look.fonts.body), int(56 * look.s))
    start = max(0, min(len(its) - 1, int(plan.get("start") or 0)))      # 앞 장면에서 이미 체크한 줄 수
    step = min(0.55, max(0.3, (dur - 0.6) / max(1, len(its) - start)))

    def when(i: int) -> float:
        return -1.0 if i < start else 0.15 + (i - start) * step

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if title_lay is not None:
            a = 1.0 if start else progress(t, 0, 0.35)
            img.alpha_composite(scaled(title_lay, 1.0, (W / 2, y0 + 60 * look.s), (W, H), alpha=a))
        for i, (text, (ra, rb)) in enumerate(zip(its, rows)):
            k = 1.0 if i < start else progress(t, when(i), 0.3)
            if k <= 0:
                continue
            box = (x0, ra, x1, rb)
            card = _panel(look, box, (W, H))
            if k < 1:
                card.putalpha(card.getchannel("A").point(lambda v, k=k: int(v * k)))
            img.alpha_composite(card, (0, int((1 - ease_out(k)) * 40 * look.s)))
            d = ImageDraw.Draw(img)
            cy = (ra + rb) / 2
            bx = x0 + 40 * look.s
            r = 40 * look.s
            round_rect(d, (bx, cy - r, bx + 2 * r, cy + r), 14 * look.s, outline=look.c("accent"), width=int(7 * look.s))
            ck = 1.0 if i < start else progress(t, when(i) + 0.2, 0.3)
            check_mark(d, bx + r, cy, r * 0.85, ck, look.c("accent"), int(12 * look.s))
            lines = textfit.wrap(plain(text), f, x1 - bx - 2 * r - 70 * look.s)[:2]
            yy = cy - (len(lines) - 1) * 56 * look.s * 0.65
            for ln in lines:
                d.text((bx + 2 * r + 34 * look.s, yy), "".join(c for c, _ in ln), font=f,
                       fill=look.c("text") if look.light else (240, 240, 240, 255), anchor="lm")
                yy += 56 * look.s * 1.3
        return img

    frame.settle = 0.35 + max(0, len(its) - 1 - start) * step + 0.32
    frame.cues = [(when(i) + 0.2, "pop") for i in range(start, len(its))]
    return frame


def _scale(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    """단계 막대. number 가 '2' 면 두 번째 칸을 가리킨다(없으면 마지막)."""
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    its = _items(plan, 6) or ["1", "2", "3"]
    n = len(its)
    try:
        target = max(1, min(n, int(re.sub(r"\D", "", str(plan.get("number") or "")) or n))) - 1
    except ValueError:
        target = n - 1
    title = _title(plan)
    title_lay = _title_layer(look, title, x1 - x0, int(82 * look.s), look.ink, look.c("accent")) if title else None
    colors = [mix(rgba("#FFF6C8"), rgba("#7A3B12"), i / max(1, n - 1)) for i in range(n)]
    f = textfit.font(str(look.fonts.body), int(44 * look.s))
    bar_top, bar_h = (y0 + y1) / 2 - 40 * look.s, 150 * look.s
    cell = (x1 - x0) / n

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if title_lay is not None:
            img.alpha_composite(scaled(title_lay, 1.0, (W / 2, y0 + 70 * look.s), (W, H), alpha=progress(t, 0, 0.35)))
        d = ImageDraw.Draw(img)
        for i in range(n):
            k = progress(t, 0.1 + i * 0.08, 0.25)
            if k <= 0:
                continue
            bx = x0 + i * cell
            h = bar_h * ease_back(k)
            round_rect(d, (bx + 6, bar_top + bar_h - h, bx + cell - 6, bar_top + bar_h), 18 * look.s, fill=colors[i])
            lines = textfit.wrap(plain(its[i]), f, cell - 10)[:2]
            yy = bar_top + bar_h + 50 * look.s
            for ln in lines:
                d.text((bx + cell / 2, yy), "".join(c for c, _ in ln), font=f, fill=look.ink, anchor="mm")
                yy += 46 * look.s
        mk = ease_in_out(progress(t, 0.6, 0.8))
        px = x0 + cell / 2 + (target * cell) * mk
        py = bar_top - 40 * look.s
        tri = [(px, py + 30 * look.s), (px - 34 * look.s, py - 24 * look.s), (px + 34 * look.s, py - 24 * look.s)]
        d.polygon(tri, fill=look.c("accent"))
        if mk >= 1:
            pulse = 1 + 0.08 * math.sin((t - 1.4) * 6)
            r = 18 * look.s * pulse
            bx = x0 + target * cell
            d.rounded_rectangle((bx + 2, bar_top - 4, bx + cell - 2, bar_top + bar_h + 4), radius=int(22 * look.s),
                                outline=look.c("accent"), width=int(8 * look.s))
            del r
        return img

    frame.settle = 1.45
    frame.cues = [(0.6, "riser"), (1.4, "ding")]
    return frame


def _quiz(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    """보기 2~4개. number 가 정답 번호(1부터). 정답은 1.2초 뒤에 켜진다."""
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    its = _items(plan, 4) or ["O", "X"]
    try:
        answer = max(1, min(len(its), int(re.sub(r"\D", "", str(plan.get("number") or "")) or 1))) - 1
    except ValueError:
        answer = 0
    title = _title(plan)
    title_lay = _title_layer(look, title, x1 - x0, int(84 * look.s), look.ink, look.c("accent")) if title else None
    top = y0 + (170 * look.s if title_lay is not None else 20 * look.s)
    rows = _list_rows(look, its, top, y1)
    f = textfit.font(str(look.fonts.body), int(56 * look.s))
    reveal = min(max(1.2, dur * 0.45), 2.2)

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if title_lay is not None:
            img.alpha_composite(scaled(title_lay, 1.0, (W / 2, y0 + 70 * look.s), (W, H), alpha=progress(t, 0, 0.35)))
        d = ImageDraw.Draw(img)
        on = progress(t, reveal, 0.25)
        for i, (text, (ra, rb)) in enumerate(zip(its, rows)):
            k = progress(t, 0.15 + i * 0.15, 0.3)
            if k <= 0:
                continue
            right = i == answer
            base = (255, 255, 255, 240) if look.light else (32, 36, 46, 235)
            fill = mix(base, look.c("ok"), on) if right else mix(base, (base[0], base[1], base[2], 120), on)
            box = (x0 + (1 - ease_out(k)) * 50 * look.s, ra, x1, rb)
            img.alpha_composite(soft_shadow((W, H), box, 30 * look.s, alpha=50))
            round_rect(d, box, 30 * look.s, fill=fill)
            col = (255, 255, 255, 255) if (right and on > 0.5) else (look.c("text") if look.light else (235, 235, 235, 255))
            d.text((box[0] + 40 * look.s, (ra + rb) / 2), textfit.clean(f"{chr(65 + i)}. " + plain(text)[:22], f), font=f, fill=col,
                   anchor="lm")
            if right and on > 0:
                cx, cy = box[2] - 70 * look.s, (ra + rb) / 2
                check_mark(d, cx, cy, 36 * look.s, on, (255, 255, 255, 255), int(11 * look.s))
        return img

    frame.settle = reveal + 0.3
    frame.cues = [(0.15 + i * 0.15, "tick") for i in range(len(its))] + [(reveal, "ding")]
    return frame


def _warning(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    """반전·경고: 큰 세모 경고 표시 + 흔들리는 제목."""
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    title = _title(plan) or "반전!"
    red = look.c("danger")
    title_lay = _title_layer(look, title, x1 - x0, int(130 * look.s), look.ink, red, look.fonts.punch)
    sub = str(plan.get("number") or "").strip()
    sub_lay = _title_layer(look, sub, x1 - x0, int(60 * look.s), look.c("muted"), red, look.fonts.body) if sub else None
    # 세모 → 제목 → 작은 글 순서로 쌓아 내용 칸 가운데에 놓는다(제목이 두 줄이어도 작은 글과 안 겹친다)
    r = 190 * look.s
    gap = 46 * look.s
    rest = gap + title_lay.height + (sub_lay.height if sub_lay is not None else 0)
    avail = y1 - y0
    if r * 1.8 + rest > avail:
        r = max(100 * look.s, (avail - rest) / 1.8)
    top = y0 + max(0.0, (avail - r * 1.8 - rest) / 2)
    cy = top + r
    t_cy = top + r * 1.8 + gap + title_lay.height / 2
    s_cy = top + r * 1.8 + gap + title_lay.height + (sub_lay.height / 2 if sub_lay is not None else 0)

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        k = ease_back(progress(t, 0, 0.35))
        blink = 1.0 if t > 1.2 else (0.55 + 0.45 * abs(math.cos(t * 9)))
        rr = r * k
        tri = [(W / 2, cy - rr), (W / 2 - rr * 1.1, cy + rr * 0.8), (W / 2 + rr * 1.1, cy + rr * 0.8)]
        if rr > 2:
            d.polygon(tri, fill=mix((red[0], red[1], red[2], 0), red, blink))
            d.text((W / 2, cy + rr * 0.15), "!", font=textfit.font(str(look.fonts.punch), max(10, int(220 * look.s * k))),
                   fill=(255, 255, 255, 255), anchor="mm")
        kt = progress(t, 0.25, 0.3)
        if kt > 0:
            shake = math.sin(t * 40) * 10 * look.s * (1 - progress(t, 0.25, 0.7))
            img.alpha_composite(scaled(title_lay, 0.8 + 0.2 * ease_back(kt), (W / 2 + shake, t_cy),
                                       (W, H), alpha=min(1.0, kt * 2)))
        if sub_lay is not None:
            ks = progress(t, 0.6, 0.35)
            img.alpha_composite(scaled(sub_lay, 1.0, (W / 2, s_cy), (W, H), alpha=ks))
        return img

    frame.settle = 1.3
    frame.cues = [(0.0, "boom")]
    return frame


def _cta(look: Look, plan: dict[str, Any], dur: float) -> Frame:
    """마무리: 채널 이름이 크게 뜨고, 한 줄 말과 단추(오픈채팅·구독)가 올라온다.

    모두 내용 칸 안에 들어가게 쌓는다(넘치면 글자를 줄인다). 단추가 아래 자막을 가리지 않는다."""
    W, H = look.W, look.H
    x0, y0, x1, y1 = look.box
    ch = plan.get("_channel") or {}
    name = str(ch.get("name") or "")
    tag = str(ch.get("tagline") or "")
    label = str(ch.get("label") or "구독하고 다음 편 받기")
    chat = bool(ch.get("chat"))
    title = _title(plan)
    accent = look.c("accent")
    name_col = rgba(look.theme["brand"]) if look.theme.get("brand") else accent     # 채널 이름은 브랜드 색
    f_path = look.fonts.cover(label, look.fonts.title)
    f = textfit.font(str(f_path), int(46 * look.s))
    label = textfit.clean(label, f)
    tw = textfit.text_width(f, label)
    bw, bh = min(tw + 90 * look.s, x1 - x0), 104 * look.s
    btn = Image.new("RGBA", (int(bw), int(bh)), (0, 0, 0, 0))
    bd = ImageDraw.Draw(btn)
    fill = accent if chat else (255, 0, 51, 255)
    round_rect(bd, (0, 0, bw - 1, bh - 1), bh / 2, fill=fill)
    bd.text((bw / 2, bh / 2), label, font=f, fill=(20, 20, 20, 255) if chat else (255, 255, 255, 255), anchor="mm")
    gap = 6 * look.s
    avail = (y1 - y0) - 20 * look.s
    name_lay = tag_lay = say_lay = None
    total = 0.0
    for k in (1.0, 0.9, 0.8, 0.7, 0.6):
        name_lay = _title_layer(look, name, x1 - x0, int(150 * look.s * k), name_col, name_col, look.fonts.punch) if name else None
        tag_lay = (_title_layer(look, tag, x1 - x0, int(46 * look.s * max(0.8, k)), look.c("muted"), accent,
                                look.fonts.body) if tag else None)
        say_lay = _title_layer(look, title, x1 - x0, int(78 * look.s * k), look.ink, accent, look.fonts.title) if title else None
        hs = [lay.height for lay in (name_lay, tag_lay, say_lay) if lay is not None] + [bh + 24 * look.s]
        total = sum(hs) + gap * (len(hs) - 1)
        if total <= avail:
            break
    top = y0 + max(0.0, (avail - total) * 0.35)

    def frame(t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        y = top
        if name_lay is not None:
            k = progress(t, 0.05, 0.4)
            img.alpha_composite(scaled(name_lay, 0.7 + 0.3 * ease_back(k), (W / 2, y + name_lay.height / 2), (W, H),
                                       alpha=min(1.0, k * 2)))
            y += name_lay.height + gap
        if tag_lay is not None:
            k = progress(t, 0.3, 0.35)
            img.alpha_composite(scaled(tag_lay, 1.0, (W / 2, y + tag_lay.height / 2), (W, H), alpha=k))
            y += tag_lay.height + gap
        if say_lay is not None:
            k = progress(t, 0.45, 0.35)
            img.alpha_composite(scaled(say_lay, 1.0, (W / 2, y + say_lay.height / 2 + (1 - ease_out(k)) * 30), (W, H),
                                       alpha=k))
            y += say_lay.height + gap
        k = progress(t, 0.7, 0.35)
        if k > 0:
            pulse = 1.0 + (0.04 * math.sin((t - 1.1) * 5) if t > 1.1 else 0.0)
            img.alpha_composite(scaled(btn, (0.6 + 0.4 * ease_back(k)) * pulse, (W / 2, y + 24 * look.s + bh / 2),
                                       (W, H), alpha=min(1.0, k * 2)))
        return img

    frame.settle = 1.1
    frame.cues = [(0.05, "pop"), (0.7, "ding")]
    return frame
