"""한글 글자를 정해진 폭에 맞춰 줄바꿈하고, 강조 단어를 색칠해 그린다.

글꼴에 없는 글자(①, →, · 같은 기호)는 빈칸으로 찍히므로, 줄을 나누기 전에 그 글꼴에 있는
비슷한 글자로 바꾼다(① → 1, → → >, · → ,). 바꿀 것이 없으면 뺀다.
"""
from __future__ import annotations

import itertools
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .script import split_highlight

Segment = tuple[str, bool]          # (글자, 강조 여부)
Line = list[Segment]


@lru_cache(maxsize=256)
def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def text_width(f: ImageFont.FreeTypeFont, text: str) -> float:
    return f.getlength(text)


# ---------------------------------------------------------------- 글꼴에 없는 글자
_SENTINEL = "\U0010FFFD"            # 어느 글꼴에도 없는 글자: 이것과 모양·폭이 같으면 '없는 글자'
_NOTDEF: dict[tuple[str, int], tuple] = {}
_HAS: dict[tuple[str, str], bool] = {}
_PASS = " \n\t*"

_DIGITS: dict[str, str] = {chr(0x2460 + i): str(i + 1) for i in range(20)}          # ①~⑳
_DIGITS.update({chr(0x2776 + i): str(i + 1) for i in range(10)})                     # ❶~❿
_DIGITS.update({chr(0x2780 + i): str(i + 1) for i in range(10)})                     # ➀~➉
_DIGITS.update({chr(0x278A + i): str(i + 1) for i in range(10)})                     # ➊~➓
# 글꼴에 없을 때 대신 쓸 글자(앞에서부터, 그 글꼴에 있는 것). 강조 표시인 * 는 절대 넣지 않는다.
_ALT: dict[str, tuple[str, ...]] = {
    "·": ("ㆍ", "•", ","), "ㆍ": ("·", "•", ","), "•": ("·", "ㆍ", ","), "●": ("•", "·", ","), "∙": ("·", "ㆍ", ","),
    "→": ("▶", ">"), "⇒": ("→", ">"), "➡": ("→", ">"), "➔": ("→", ">"), "⟶": ("→", ">"), "▶": ("→", ">"),
    "►": ("▶", "→", ">"), "←": ("<",), "⇐": ("←", "<"), "↑": ("▲", "+"), "↓": ("▼", "-"),
    "▲": ("↑", "+"), "▼": ("↓", "-"), "…": ("...",), "‥": ("..",),
    "▮": ("■", "|"), "▯": ("□", "|"), "■": ("▮", "|"), "□": ("▯", "|"),
    "✓": ("✔", "O"), "✔": ("✓", "O"), "✅": ("✓", "✔", "O"), "☑": ("✓", "O"),
    "✗": ("✘", "×", "X"), "✘": ("✗", "×", "X"), "❌": ("✗", "×", "X"), "✕": ("×", "X"), "✖": ("×", "X"),
    "×": ("x",), "⭕": ("○", "O"), "○": ("O",), "◯": ("○", "O"),
    "°": ("도",), "℃": ("°C", "도"), "℉": ("°F",),
    "「": ("'",), "」": ("'",), "『": ('"',), "』": ('"',), "“": ('"',), "”": ('"',), "‘": ("'",), "’": ("'",),
    "≤": ("<=",), "≥": (">=",), "≠": ("!=",), "±": ("+-",), "≒": ("≈", "="), "≈": ("=",),
    "₩": ("W",), "€": ("EUR",), "～": ("~",), "〜": ("~",), "－": ("-",), "–": ("-",), "—": ("-",),
    "！": ("!",), "？": ("?",), "：": (":",), "，": (",",), "．": (".",), "％": ("%",),
}


def has_glyph(f: ImageFont.FreeTypeFont, ch: str) -> bool:
    """글꼴에 그 글자가 있는지. 없는 글자는 '없는 글자 모양'과 크기·폭이 똑같이 나온다."""
    if ch in _PASS:
        return True
    path = str(getattr(f, "path", "") or id(f))
    key = (path, ch)
    if key not in _HAS:
        nk = (path, int(getattr(f, "size", 0) or 0))
        if nk not in _NOTDEF:
            _NOTDEF[nk] = (f.getbbox(_SENTINEL), f.getlength(_SENTINEL))
        try:
            _HAS[key] = (f.getbbox(ch), f.getlength(ch)) != _NOTDEF[nk]
        except Exception:
            _HAS[key] = False
    return _HAS[key]


def missing(font_path: Path | str, text: str) -> int:
    """그 글꼴에 없는 글자 수(강조 표시·띄어쓰기는 빼고)."""
    f = font(str(font_path), 40)
    return sum(1 for c in set(text) if not has_glyph(f, c))


@lru_cache(maxsize=32)
def zero_like_o(font_path: Path | str) -> bool:
    """숫자 0 이 거의 동그래서 알파벳 O 처럼 읽히는 글꼴인지('0방울'이 'O방울'로 보인다).
    보통 글꼴의 0 은 세로로 긴 타원(가로/세로 0.75~0.85)이고, 동그란 0 은 0.88 을 넘는다."""
    f = font(str(font_path), 120)
    l, t, r, b = f.getbbox("0")
    return (b - t) > 0 and (r - l) / (b - t) >= 0.88


def clean(text: str, f: ImageFont.FreeTypeFont) -> str:
    """글꼴에 없는 글자를 그 글꼴에 있는 비슷한 글자로 바꾼다(없으면 뺀다)."""
    if all(has_glyph(f, c) for c in text):
        return text
    out: list[str] = []
    for c in text:
        if has_glyph(f, c):
            out.append(c)
            continue
        rep = ""
        alts = ((_DIGITS[c],) if c in _DIGITS else ()) + _ALT.get(c, ())
        for alt in alts:
            if all(has_glyph(f, x) for x in alt):
                rep = alt
                break
        if rep == ",":                       # '숨·땀' → '숨, 땀'
            while out and out[-1] == " ":
                out.pop()
            rep = ", "
        out.append(rep)
    s = re.sub(r" {2,}", " ", "".join(out))
    return re.sub(r", (?=\n|$)", ",", s)


# ---------------------------------------------------------------- 자연스러운 줄 나누기
CLAUSE_ENDS = (",", "면", "고", "서", "데", "지만", "니까", "라도", "든지", "려면", "는데", "처럼", "야", "요.", "다.")
# 뒤 말과 붙어야 자연스러운 끝(목적어·주어 조사 등). 여기서 끊으면 감점.
BOUND_ENDS = ("을", "를", "의", "와", "과")
# 바로 뒤 말을 꾸미는 짧은 말: 여기서 끊으면 '못 / 버텨요'처럼 어색하다.
BIND_NEXT = frozenset({"못", "안", "더", "덜", "꼭", "잘", "또", "왜", "이", "그", "저", "한", "두", "세", "네", "몇",
                       "제일", "가장", "아주", "너무", "정말", "진짜", "딱", "다", "좀", "매일", "하루", "단",
                       "내", "제", "우리", "저희", "이런", "그런", "저런", "어떤", "무슨", "모든", "새", "첫", "옛", "바짝", "확"})


# 앞말에 붙어 쓰는 말(의존 명사 등): 줄 맨 앞에 오면 '마르는 / 게'처럼 어색하다.
BIND_PREV = frozenset({"게", "거", "수", "줄", "때", "데", "적", "척", "채", "중", "뿐", "듯", "듯이", "만큼", "대로"})
BIND_PREV_START = ("것", "거예", "거야", "때문", "뿐이", "만큼", "대로")


def _break_score(word: str, after: str = "") -> float:
    w = word.rstrip("\"')”’」』")
    nxt = after.strip("\"'(“‘「『")
    if nxt in BIND_PREV or nxt.startswith(BIND_PREV_START):
        return 8.0
    if w.endswith(("?", "!", ".", ":", "…")):
        return -6.0
    if w.endswith(CLAUSE_ENDS):
        return -3.0
    if w in BIND_NEXT:
        return 8.0
    if w.endswith(BOUND_ENDS):
        return 4.0
    return 0.0


def _balanced(words: list[list[tuple[str, bool]]], f: ImageFont.FreeTypeFont, max_width: float,
              k: int) -> list[Line] | None:
    """단어들을 k 줄로, 폭이 고르고 말이 자연스럽게 끊기는 곳에서 나눈다. 못 나누면 None."""
    n = len(words)
    if k < 2 or k > 3 or n < k or n > 40:
        return None
    texts = ["".join(c for c, _ in w) for w in words]
    widths: dict[tuple[int, int], float] = {}

    def width(a: int, b: int) -> float:
        if (a, b) not in widths:
            widths[(a, b)] = text_width(f, " ".join(texts[a:b]))
        return widths[(a, b)]

    best: tuple[float, tuple[int, ...]] | None = None
    for cuts in itertools.combinations(range(1, n), k - 1):
        bounds = (0, *cuts, n)
        ws = [width(bounds[i], bounds[i + 1]) for i in range(k)]
        if max(ws) > max_width:
            continue
        score = (max(ws) - min(ws)) / max(1.0, max_width) * 10
        score += sum(_break_score(texts[c - 1], texts[c]) for c in cuts)
        if ws[-1] < 0.35 * max(ws):                 # 마지막 줄만 덩그러니 짧으면 감점
            score += 5
        if best is None or score < best[0]:
            best = (score, bounds)
    if best is None:
        return None
    bounds = best[1]
    lines: list[Line] = []
    for i in range(k):
        chars: list[tuple[str, bool]] = []
        for j, w in enumerate(words[bounds[i]:bounds[i + 1]]):
            if j:
                chars.append((" ", False))
            chars.extend(w)
        lines.append(_merge(chars))
    return lines


def balance(text: str, f: ImageFont.FreeTypeFont, max_width: float) -> list[Line]:
    """wrap 과 같은 줄 수로, 더 고르고 읽기 좋게 나눈다(직접 넣은 줄바꿈이 있으면 그대로)."""
    greedy = wrap(text, f, max_width)
    if len(greedy) < 2 or "\n" in text:
        return greedy
    return _balanced(_tokens(clean(text, f)), f, max_width, len(greedy)) or greedy


def _tokens(text: str) -> list[list[tuple[str, bool]]]:
    """강조 표시를 풀어서 단어(공백 기준) 단위로 묶는다. 각 단어는 (글자, 강조) 목록."""
    chars: list[tuple[str, bool]] = []
    for chunk, hl in split_highlight(text):
        chars.extend((c, hl) for c in chunk)
    words: list[list[tuple[str, bool]]] = []
    cur: list[tuple[str, bool]] = []
    for c, hl in chars:
        if c == "\n":
            if cur:
                words.append(cur)
            words.append([("\n", False)])
            cur = []
        elif c == " ":
            if cur:
                words.append(cur)
            cur = []
        else:
            cur.append((c, hl))
    if cur:
        words.append(cur)
    return words


def _merge(chars: list[tuple[str, bool]]) -> Line:
    line: Line = []
    for c, hl in chars:
        if line and line[-1][1] == hl:
            line[-1] = (line[-1][0] + c, hl)
        else:
            line.append((c, hl))
    return line


def _line_text(chars: list[tuple[str, bool]]) -> str:
    return "".join(c for c, _ in chars)


def wrap(text: str, f: ImageFont.FreeTypeFont, max_width: float) -> list[Line]:
    words = _tokens(clean(text, f))
    lines: list[list[tuple[str, bool]]] = []
    cur: list[tuple[str, bool]] = []
    for word in words:
        if word == [("\n", False)]:
            lines.append(cur)
            cur = []
            continue
        candidate = cur + ([(" ", False)] if cur else []) + word
        if text_width(f, _line_text(candidate)) <= max_width:
            cur = candidate
            continue
        if cur:
            lines.append(cur)
            cur = []
        # 단어 하나가 너무 길면 글자 단위로 자른다
        piece: list[tuple[str, bool]] = []
        for ch in word:
            if text_width(f, _line_text(piece + [ch])) > max_width and piece:
                lines.append(piece)
                piece = []
            piece.append(ch)
        cur = piece
    if cur:
        lines.append(cur)
    return [_merge(l) for l in lines if l]


def fit(
    text: str,
    font_path: Path,
    max_width: float,
    max_lines: int,
    start: int,
    minimum: int,
    step: int = 4,
) -> tuple[list[Line], int]:
    """정해진 폭·줄 수 안에 들어가는 가장 큰 글자 크기를 찾는다(줄은 고르고 자연스럽게 나눈다)."""
    size = start
    while size >= minimum:
        f = font(str(font_path), size)
        lines = wrap(text, f, max_width)
        if len(lines) <= max_lines:
            if len(lines) >= 2 and "\n" not in text:
                lines = _balanced(_tokens(clean(text, f)), f, max_width, len(lines)) or lines
            return lines, size
        size -= step
    f = font(str(font_path), minimum)
    return wrap(text, f, max_width)[:max_lines], minimum


def line_width(line: Line, f: ImageFont.FreeTypeFont) -> float:
    return text_width(f, "".join(s for s, _ in line))


def draw_lines(
    img: Image.Image,
    lines: list[Line],
    font_path: Path,
    size: int,
    *,
    x: float,
    y: float,
    align: str = "center",          # center / left
    box_width: float = 0,
    color: str = "#FFFFFF",
    accent: str = "#FFC83D",
    line_gap: float = 1.28,
    stroke: int = 0,
    stroke_color: str = "#000000",
) -> float:
    """여러 줄을 그리고, 마지막 줄 아래쪽 y 를 돌려준다. x 는 왼쪽 끝(정렬 기준 상자)."""
    draw = ImageDraw.Draw(img)
    f = font(str(font_path), size)
    ascent, _ = f.getmetrics()
    lh = size * line_gap
    for i, line in enumerate(lines):
        w = line_width(line, f)
        cx = x + (box_width - w) / 2 if align == "center" else x
        top = y + i * lh
        for seg, hl in line:
            draw.text(
                (cx, top), seg, font=f, fill=accent if hl else color,
                stroke_width=stroke, stroke_fill=stroke_color,
            )
            cx += text_width(f, seg)
    return y + len(lines) * lh


def block_height(n_lines: int, size: int, line_gap: float = 1.28) -> float:
    return n_lines * size * line_gap


def chunk_caption(text: str, f: ImageFont.FreeTypeFont, max_width: float, max_lines: int = 2) -> list[str]:
    """내레이션을 자막 덩어리(한 번에 최대 2줄)로 나눈다.

    문장 단위로 끊고, 한 문장이 2줄을 넘으면 비슷한 길이로 나눈다.
    아주 짧은 문장은 다음 문장과 합친다.
    """
    import math
    import re

    plain = text.replace("*", "").strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.?!。])\s+", plain) if s.strip()]

    def lines_of(t: str) -> list[str]:
        return ["".join(seg for seg, _ in l) for l in wrap(t, f, max_width)]

    def nice(t: str) -> str:
        """한 덩어리(2줄 이하)를 읽기 좋은 곳에서 줄바꿈한다."""
        return "\n".join("".join(seg for seg, _ in l) for l in balance(t, f, max_width))

    # 짧은 문장 합치기
    merged: list[str] = []
    for s in sentences:
        if merged and (len(merged[-1]) < 9 or len(s) < 9) and len(lines_of(merged[-1] + " " + s)) <= max_lines:
            merged[-1] = merged[-1] + " " + s
        else:
            merged.append(s)

    out: list[str] = []
    for s in merged:
        ls = lines_of(s)
        if len(ls) <= max_lines:
            out.append(nice(s))
            continue
        groups = math.ceil(len(ls) / max_lines)
        parts = _split_balanced(s.split(" "), groups, lines_of, max_lines)
        if parts:
            out.extend(nice(p) for p in parts)
        else:
            out.extend("\n".join(ls[i : i + max_lines]) for i in range(0, len(ls), max_lines))
    return out or [plain]


def _split_balanced(words: list[str], groups: int, lines_of, max_lines: int) -> list[str] | None:
    """문장을 groups 개로, 길이가 비슷하고 말이 자연스럽게 끊기는 곳에서 나눈다."""
    if groups <= 1:
        return [" ".join(words)]
    best: tuple[float, list[str]] | None = None
    total = len(" ".join(words))
    for cut in range(1, len(words)):
        head = " ".join(words[:cut])
        if len(lines_of(head)) > max_lines:
            break
        rest_parts = _split_balanced(words[cut:], groups - 1, lines_of, max_lines)
        if not rest_parts:
            continue
        target = total / groups
        score = abs(len(head) - target)
        if words[cut - 1].endswith(CLAUSE_ENDS):
            score -= 6
        elif words[cut - 1].endswith(BOUND_ENDS):
            score += 4
        if words[cut - 1] in BIND_NEXT or words[cut] in BIND_PREV or words[cut].startswith(BIND_PREV_START):
            score += 10
        if len(head) < 6:
            score += 20
        if best is None or score < best[0]:
            best = (score, [head, *rest_parts])
    return best[1] if best else None
