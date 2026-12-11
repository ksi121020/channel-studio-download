"""0.7.3 영상 모양 고치기: 자막(크기·글자색·강조색·높이)과 소리(배경음악 곡·켜고 끄기·크기, 대표님 영상 원래 소리, 효과음).

2026-12-11 대표님: "배경음악 바꾸기·빼기·크기 조절, 대표님 영상 원래 소리 크기, 장면 빼기·순서 바꾸기, 자막 크기·색
전부 대화창에 말하면 되게 해 줘. 고를 게 있으면 3개 정도 뽑아서 실제로 보고 듣고 고르게."

값은 세 곳에서 합친다(뒤가 앞을 덮는다):
  1) 설정 파일(config.yaml 의 video.music_db·sfx_volume·music) — 예전부터 있던 기본값
  2) 채널 기본값(브랜드 키트 brand.caption·brand.mix) — '앞으로 만드는 영상도 이렇게'
  3) 영상마다 고친 값(연출안 direction.caption·direction.mix, 장면마다 orig_gain)
렌더러는 늘 merged() 가 다듬은 값만 쓴다(이상한 값이 들어와도 영상이 깨지지 않게).
"""
from __future__ import annotations

import math
import re
from typing import Any

# ---------------------------------------------------------------------- 범위·기본값
CAP_SCALE_MIN, CAP_SCALE_MAX = 0.7, 1.5
CAP_Y_MIN, CAP_Y_MAX = -320, 240          # 자막 높이(px, 위로는 -). 롱폼은 아래 끝에 붙어 있어서 위로만(0 이하)
MUSIC_DB_MIN, MUSIC_DB_MAX = -40.0, -10.0
MUSIC_DB_DEFAULT = -22.0
ORIG_MAX, ORIG_DEFAULT = 2.0, 0.22        # 대표님 영상 원래 소리(0.7.2 의 FOOT_GAIN)
SFX_MAX, SFX_DEFAULT = 1.2, 0.55

CAPTION_DEFAULT: dict[str, Any] = {"scale": 1.0, "color": "#FFFFFF", "hl": "", "y": 0}
MIX_KEYS = ("music", "music_file", "music_db", "orig", "sfx")

# 대표님이 말로 한 색 이름 → 색(영상 위에서 잘 보이는 밝은 쪽으로)
COLOR_WORDS: list[tuple[tuple[str, ...], str]] = [
    (("흰", "하얀", "하양", "화이트", "white"), "#FFFFFF"),
    (("노랑", "노란", "옐로", "yellow"), "#FFD400"),
    (("빨강", "빨간", "붉은", "레드", "red"), "#FF3B30"),
    (("주황", "오렌지", "orange"), "#FF8A00"),
    (("연두",), "#A8E05F"),
    (("초록", "녹색", "그린", "green"), "#2ECC71"),
    (("하늘",), "#5AC8FA"),
    (("남색", "네이비", "navy"), "#1E3A8A"),
    (("파랑", "파란", "블루", "blue"), "#2F80FF"),
    (("분홍", "핑크", "pink"), "#FF5FA2"),
    (("보라", "퍼플", "purple"), "#A259FF"),
    (("민트", "mint"), "#3EE0C5"),
    (("금색", "골드", "gold"), "#F5C542"),
    (("검정", "검은", "블랙", "black"), "#111111"),
    (("회색", "그레이", "gray", "grey"), "#9AA0A6"),
]
COLOR_KO = {"#FFFFFF": "흰색", "#FFD400": "노란색", "#FF3B30": "빨간색", "#FF8A00": "주황색", "#A8E05F": "연두색",
            "#2ECC71": "초록색", "#5AC8FA": "하늘색", "#1E3A8A": "남색", "#2F80FF": "파란색", "#FF5FA2": "분홍색",
            "#A259FF": "보라색", "#3EE0C5": "민트색", "#F5C542": "금색", "#111111": "검은색", "#9AA0A6": "회색"}
# 자막 색 후보(글자색, 강조색): 고르기 화면에 보일 조합. 앞에서부터 지금 것과 다른 것을 쓴다
COLOR_SCHEMES: list[tuple[str, str]] = [
    ("#FFFFFF", "#FFD400"), ("#FFD400", "#FFFFFF"), ("#FFFFFF", "#3EE0C5"), ("#FFFFFF", "#FF5FA2"),
    ("#FFFFFF", "#FF8A00"), ("#5AC8FA", "#FFFFFF"), ("#FFFFFF", "#A8E05F"),
]


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def clean_color(v: Any) -> str:
    """'#ffd400'·'노란색' → '#FFD400'. 모르는 값은 빈 글."""
    s = str(v or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"#?[0-9A-Fa-f]{6}", s):
        return "#" + s.lstrip("#").upper()
    low = s.lower()
    for words, hexv in COLOR_WORDS:
        if any(w in low for w in words):
            return hexv
    return ""


def color_ko(hexv: str) -> str:
    return COLOR_KO.get(str(hexv or "").upper(), str(hexv or ""))


def rgb(hexv: str) -> tuple[int, int, int]:
    h = clean_color(hexv) or "#FFFFFF"
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def luminance(hexv: str) -> float:
    r, g, b = (c / 255 for c in rgb(hexv))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def clean_caption(v: Any) -> dict[str, Any]:
    """자막 모양에서 쓸 수 있는 값만(없는 칸은 넣지 않는다)."""
    out: dict[str, Any] = {}
    if not isinstance(v, dict):
        return out
    s = _num(v.get("scale"))
    if s is not None and s > 0:
        out["scale"] = round(min(CAP_SCALE_MAX, max(CAP_SCALE_MIN, s)), 3)
    if "color" in v:
        c = clean_color(v.get("color"))
        if c:
            out["color"] = c
    if "hl" in v:
        c = clean_color(v.get("hl"))
        out["hl"] = c                      # 빈 글 = 채널 색(테마 강조색)
    y = _num(v.get("y"))
    if y is not None:
        out["y"] = int(round(min(CAP_Y_MAX, max(CAP_Y_MIN, y))))
    return out


def clean_mix(v: Any) -> dict[str, Any]:
    """소리 값에서 쓸 수 있는 것만."""
    out: dict[str, Any] = {}
    if not isinstance(v, dict):
        return out
    if v.get("music") in ("on", "off"):
        out["music"] = v["music"]
    if "music_file" in v:
        f = str(v.get("music_file") or "").strip()
        out["music_file"] = f if f and "/" not in f and "\\" not in f and ".." not in f and len(f) < 200 else ""
    db = _num(v.get("music_db"))
    if db is not None:
        out["music_db"] = round(min(MUSIC_DB_MAX, max(MUSIC_DB_MIN, db)), 1)
    for key, hi in (("orig", ORIG_MAX), ("sfx", SFX_MAX)):
        g = _num(v.get(key))
        if g is not None:
            out[key] = round(min(hi, max(0.0, g)), 3)
    return out


def defaults(cfg_video: dict[str, Any] | None) -> dict[str, Any]:
    v = cfg_video or {}
    db = _num(v.get("music_db"))
    sfx = _num(v.get("sfx_volume"))
    return {"caption": dict(CAPTION_DEFAULT),
            "mix": {"music": "off" if str(v.get("music", "auto")) == "off" else "on", "music_file": "",
                    "music_db": MUSIC_DB_DEFAULT if db is None else db,
                    "orig": ORIG_DEFAULT, "sfx": SFX_DEFAULT if sfx is None else sfx}}


def merged(cfg_video: dict[str, Any] | None, direction: dict[str, Any] | None = None) -> dict[str, Any]:
    """설정 파일 → 채널 기본값(브랜드 키트) → 영상마다 고친 값 순서로 합친 자막·소리."""
    out = defaults(cfg_video)
    brand = (cfg_video or {}).get("brand") or {}
    out["caption"].update(clean_caption(brand.get("caption")))
    ch_mix = clean_mix(brand.get("mix"))
    ch_mix.pop("music_file", None)         # 곡은 영상마다 고른다(채널 기본값으로 한 곡을 박지 않는다)
    out["mix"].update(ch_mix)
    d = direction or {}
    out["caption"].update(clean_caption(d.get("caption")))
    out["mix"].update(clean_mix(d.get("mix")))
    return out


def caption_is_default(cap: dict[str, Any]) -> bool:
    c = {**CAPTION_DEFAULT, **clean_caption(cap)}
    return (abs(float(c["scale"]) - 1.0) < 1e-6 and c["color"] == "#FFFFFF" and not c["hl"] and int(c["y"]) == 0)


# ---------------------------------------------------------------------- 말로 보여 주기
def describe_caption(cap: dict[str, Any], base: dict[str, Any] | None = None) -> str:
    c = {**CAPTION_DEFAULT, **clean_caption(cap)}
    sc = float(c["scale"])
    parts = ["기본 크기" if abs(sc - 1.0) < 1e-6 else f"크기 {sc:.2f}".rstrip("0").rstrip(".") + "배"]
    parts.append(f"글자 {color_ko(c['color'])}")
    parts.append(f"강조 {color_ko(c['hl'])}" if c["hl"] else "강조 채널 색")
    if int(c["y"]):
        parts.append(f"{abs(int(c['y']))}px {'위로' if int(c['y']) < 0 else '아래로'}")
    return " · ".join(parts)


def db_words(delta: float) -> str:
    if abs(delta) < 0.5:
        return "지금 그대로"
    return f"지금보다 {abs(delta):.0f}dB {'크게' if delta > 0 else '작게'}"


def gain_words(new: float, cur: float) -> str:
    if new <= 0.001:
        return "끄기"
    if cur <= 0.001:
        return f"켜기({new:.2f})"
    r = new / cur
    return f"지금의 {r:.1f}배" if r >= 1 else f"지금의 {r:.2f}배"


# ---------------------------------------------------------------------- 고르기 후보(3개 안팎)
def _uniq(vals: list[Any], cur: Any, key: Any = None) -> list[Any]:
    out: list[Any] = []
    k = key or (lambda x: x)
    for v in vals:
        if k(v) == k(cur) or any(k(v) == k(o) for o in out):
            continue
        out.append(v)
    return out


def caption_options(cur: dict[str, Any], aspect: str, direction: str = "", want: str = "") -> list[dict[str, Any]]:
    """자막 고르기 후보. aspect: size(크기)·color(색)·place(높이). direction: up(크게·위로)·down(작게·아래로)."""
    c = {**CAPTION_DEFAULT, **clean_caption(cur)}
    opts: list[dict[str, Any]] = []
    if aspect == "size":
        s = float(c["scale"])
        steps = (0.9, 0.8, 0.7) if direction == "down" else (1.15, 1.3, 1.45)
        vals = _uniq([round(min(CAP_SCALE_MAX, max(CAP_SCALE_MIN, s * k)), 2) for k in steps], round(s, 2))
        opts = [{**c, "scale": v} for v in vals]
    elif aspect == "place":
        y = int(c["y"])
        steps = (60, 120, 180) if direction == "down" else (-80, -160, -240)
        vals = _uniq([int(min(CAP_Y_MAX, max(CAP_Y_MIN, y + k))) for k in steps], y)
        opts = [{**c, "y": v} for v in vals]
    else:
        named = clean_color(want)
        schemes = list(COLOR_SCHEMES)
        if named:                                  # '빨간 계열로'처럼 색을 말했으면 그 색이 들어간 조합을 앞으로
            schemes = [(named, "#FFFFFF" if named != "#FFFFFF" else "#FFD400"), ("#FFFFFF", named)] + schemes
        cur_pair = (c["color"], c["hl"] or "")
        seen: list[tuple[str, str]] = []
        for pair in schemes:
            if pair == cur_pair or pair in seen:
                continue
            seen.append(pair)
            opts.append({**c, "color": pair[0], "hl": pair[1]})
            if len(opts) == 3:
                break
    return opts[:3]


def level_options(kind: str, cur: float, direction: str) -> list[float]:
    """소리 크기 후보. kind: music(dB)·orig·sfx(배율). direction: up·down·off."""
    if kind == "music":
        steps = (3.0, 6.0, 9.0) if direction == "up" else (-4.0, -8.0, -12.0)
        vals = [round(min(MUSIC_DB_MAX, max(MUSIC_DB_MIN, cur + k)), 1) for k in steps]
        return _uniq(vals, round(cur, 1))[:3]
    hi = ORIG_MAX if kind == "orig" else SFX_MAX
    base = cur if cur > 0.001 else (ORIG_DEFAULT if kind == "orig" else SFX_DEFAULT)
    if direction == "up":
        mult = (1.8, 3.0, 4.5) if kind == "orig" else (1.4, 1.8, 2.2)
        vals = [round(min(hi, base * k), 3) for k in mult]
    else:
        vals = [round(base * 0.55, 3), round(base * 0.3, 3), 0.0]
    return _uniq(vals, round(cur, 3))[:3]
