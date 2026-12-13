"""스튜디오 상태 저장: 방향, 권한, 설정, 보고서, 회의, 영상 카드.

모든 값은 data/studio 폴더의 JSON 파일에 남는다. 프로그램을 껐다 켜도 이어서 볼 수 있다.
"""
from __future__ import annotations

import copy
import json
import re
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .. import compliance

STAGES = ["plan", "script", "voice", "edit", "check", "schedule"]
STAGE_KO = {"plan": "기획", "script": "대본", "voice": "목소리", "edit": "편집", "check": "검수",
            "schedule": "예약"}
IDLE, RUNNING, READY, APPROVED, FAILED = "idle", "running", "ready", "approved", "failed"

# 판단이 필요한 일(보고서 쓰기, 회의, 방향서 정리, 주제 추천)에 고를 수 있는 모델
THINK_MODELS = {"claude-opus-5-5": "Opus 5.5", "claude-sonnet-5-5": "Sonnet 5.5"}
MEETING_EFFORTS = ("medium", "high", "xhigh", "max")      # 0.6.4 회의방 생각 깊이(jarvis.EFFORTS 와 같은 순서)
DEFAULT_THINK_MODEL = "claude-opus-5-5"

FORMATS = ("qa", "checklist", "myth")
FORMAT_KO = {"qa": "질문과 답", "checklist": "체크리스트", "myth": "오해와 사실"}
KINDS = ("자체", "감수", "전문가")

# 올리는 곳. 유튜브와 인스타는 프로그램이 올리고, 틱톡과 블로그는 프로그램이 준비하고 대표님이 올린다.
# 페이스북 페이지는 인스타와 이어 두는 곳이라 계정 메모만 적는다(프로그램이 올리지 않는다)
PLATFORMS = ("youtube", "instagram", "facebook", "tiktok", "blog")
PLATFORM_KO = {"youtube": "유튜브", "instagram": "인스타그램", "facebook": "페이스북 페이지", "tiktok": "틱톡", "blog": "네이버 블로그"}
SHARE_PLATFORMS = ("instagram", "facebook", "tiktok", "blog")   # 영상을 다 만든 뒤 '올리기'에서 다루는 곳
# 0.5.2 올리기 방식. auto=유튜브가 공개되는 시각에 프로그램이 올림, manual=대표님이 딸깍.
# 블로그: draft=글쓰기 화면에 넣고 임시저장까지, publish=발행까지, manual=글만 준비
SHARE_MODES = {"instagram": ("auto", "manual"), "facebook": ("auto", "manual"), "tiktok": ("manual",),
               "blog": ("draft", "publish", "manual")}
SHARE_DEFAULT: dict[str, Any] = {"auto_texts": True, "instagram": "auto", "facebook": "auto", "tiktok": "manual",
                                 "blog": "draft", "blog_id": "", "blog_gap_days": 0, "blog_category": ""}
# blog_category: 블로그 발행 때 고를 카테고리 이름(빈 값 = 고르지 않음). 마리오퀵은 '퀵이야기'(2026-12-08 대표님 결정)
# blog_gap_days: 블로그는 며칠에 한 편(1~7). 0 = 영상마다(유튜브가 올라가면 매번, 2026-12-06 대표님 결정)
BLOG_GAP_MAX = 7


def clean_share(value: Any, current: dict[str, Any] | None = None) -> dict[str, Any]:
    """올리기 방식 설정. 모르는 값은 버린다."""
    out = {**SHARE_DEFAULT, **{k: v for k, v in (current or {}).items() if k in SHARE_DEFAULT}}
    v = value if isinstance(value, dict) else {}
    if "auto_texts" in v:
        out["auto_texts"] = bool(v["auto_texts"])
    for k, modes in SHARE_MODES.items():
        if k in v:
            if v[k] not in modes:
                raise StudioError("고를 수 없는 올리기 방식이에요.")
            out[k] = v[k]
    if "blog_id" in v:
        bid = str(v["blog_id"] or "").strip()
        m = re.search(r"blog\.naver\.com/([A-Za-z0-9_-]+)", bid)
        bid = m.group(1) if m else bid
        if bid and not re.fullmatch(r"[A-Za-z0-9_-]{3,40}", bid):
            raise StudioError("네이버 블로그 아이디는 blog.naver.com/ 뒤에 오는 영문·숫자예요.")
        out["blog_id"] = bid
    if "blog_category" in v:
        out["blog_category"] = re.sub(r"\s+", " ", str(v["blog_category"] or "")).strip()[:40]
    if "blog_gap_days" in v:
        try:
            out["blog_gap_days"] = max(0, min(BLOG_GAP_MAX, int(v["blog_gap_days"])))
        except (TypeError, ValueError):
            raise StudioError("블로그는 영상마다(0) 또는 며칠에 한 편(1~7)으로 골라 주세요.")
    try:
        out["blog_gap_days"] = max(0, min(BLOG_GAP_MAX, int(out.get("blog_gap_days", 0))))
    except (TypeError, ValueError):
        out["blog_gap_days"] = 0
    for k, modes in SHARE_MODES.items():
        if out.get(k) not in modes:
            out[k] = SHARE_DEFAULT[k]
    return out
POST_READY, POST_POSTED, POST_FAILED, POST_DRAFT = "ready", "posted", "failed", "draft"

# 자동 제작(0.3.4): 묶음 설정의 스위치와, 자동 제작이 멈추지 않고 이어 가도 되는지 정하는 값
#   on       : 켜면 스튜디오가 켜져 있는 동안 카드를 알아서 이어 만든다(올리기는 늘 대표님 승인)
#   voice_ok : 대표님이 목소리를 골랐는지. 고르기 전에는 목소리 단계 앞에서 기다린다
AUTO_DEFAULT: dict[str, Any] = {"on": False, "voice_ok": False, "voice": "", "at": "",
                                # 0.5.1: full=검수·썸네일·올리기까지 알아서, upload_after_check=검수 통과하면 바로 예약 업로드
                                "full": False, "upload_after_check": True}
SHAPES = ("short", "long")
SHAPE_KO = {"short": "세로 쇼츠", "long": "가로 롱폼"}
MAIN_SHAPES = ("short", "long", "both")          # 주력 형식(both = 롱폼을 만들고 쇼츠를 뽑는다)
BRAND_FONTS = ("noto", "pretendard", "paperlogy", "blackhan")
# 채널 첫 공개 묶음(0.5.1): 처음 count 개를 같은 시각에 한꺼번에 공개하고, 그다음 영상은 gap_days 일 뒤에
LAUNCH_DEFAULT: dict[str, Any] = {"on": False, "count": 3, "gap_days": 3}
# 0.6.3 보완(2026-12-08 대표님 요청, 마리오퀵): 쇼츠는 첫 공개 묶음에 넣지 않고 하루 정한 시각마다 하나씩 공개한다
SHORTS_SLOTS_DEFAULT: dict[str, Any] = {"on": False, "times": ["12:00", "21:00"]}
# 목소리 빠르기(0.5.1): 새로 만드는 영상의 기본값은 1.2배(대표님 요청: 예전보다 0.2배 빠르게). 카드마다 편집실에서 바꾼다
DEFAULT_VOICE_SPEED = 1.2
VOICE_SPEED_MIN, VOICE_SPEED_MAX = 0.8, 1.5
# 0.7.6(2026-12-13 대표님: "검수단계에서 썸네일 선택하기 만들어주고 선택되면 영상젤앞에 썸네일 추가해주고 올릴때 젤 앞화면
# 썸네일화면이 나오게"): 쇼츠를 올릴 때 고른 썸네일을 영상 맨 앞에 몇 초 붙일지. 0 이면 붙이지 않는다(롱폼은 늘 그대로)
THUMB_FRONT_CHOICES = (0.0, 0.5, 1.0, 1.5, 2.0)
THUMB_FRONT_DEFAULT = 1.0
BRAND_COLORS = ("background", "background2", "accent", "text", "muted", "highlight")


def clean_speed(value: Any) -> float | None:
    """목소리 빠르기 값을 0.05배 단위로 맞춘다. 범위(0.8~1.5배) 밖이거나 숫자가 아니면 None."""
    try:
        x = round(float(value) * 20) / 20
    except (TypeError, ValueError):
        return None
    if x != x or not VOICE_SPEED_MIN <= x <= VOICE_SPEED_MAX:      # x != x: 숫자가 아님(NaN)
        return None
    return round(x, 2)


def clean_thumb_front(value: Any) -> float | None:
    """쇼츠 맨 앞 썸네일 길이(초). 고를 수 있는 값(0·0.5·1·1.5·2)이 아니면 None."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return next((c for c in THUMB_FRONT_CHOICES if abs(c - x) < 1e-6), None)


def default_platforms(template: str = "driver") -> dict[str, dict[str, Any]]:
    on = {"driver": ("youtube",), "seller": ("youtube", "instagram", "blog"),
          "food": ("youtube", "instagram", "blog")}.get(template, ("youtube",))
    return {k: {"on": k in on, "account": ""} for k in PLATFORMS}


def clean_platforms(value: Any, current: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """화면에서 온 값 가운데 켜기/끄기와 계정 메모만 받는다(연결 정보는 프로그램이 따로 적는다)."""
    out = copy.deepcopy(current)
    for k in PLATFORMS:
        out.setdefault(k, {"on": False, "account": ""})
        v = (value or {}).get(k) if isinstance(value, dict) else None
        if not isinstance(v, dict):
            continue
        if "on" in v:
            out[k]["on"] = bool(v["on"])
        if "account" in v:
            out[k]["account"] = " ".join(str(v["account"] or "").split())[:160]
    return out

# 방향서 칸. (키, 화면 이름, 종류) 종류: line=한 줄, text=여러 줄, list=줄마다 하나, rows=표
DIRECTION_FIELDS: list[tuple[str, str, str]] = [
    ("promise", "간판 한 줄", "line"),
    ("audience", "누구에게", "text"),
    ("pillars", "다룰 주제", "rows"),
    ("formats", "영상 형식", "rows"),
    ("cadence", "올리는 횟수와 요일", "text"),
    ("tone", "말투와 분위기", "text"),
    ("avoid", "하지 않을 것", "list"),
    ("first_topics", "먼저 만들 영상", "rows"),
    ("funnel", "단톡방으로 오는 길", "text"),
    ("goals", "목표와 점검 기준", "text"),
    ("notes", "그 밖에 정한 것", "text"),
]
DIRECTION_ROWS = {
    "pillars": [("name", "주제"), ("why", "다루는 까닭"), ("share", "비중")],
    "formats": [("name", "형식"), ("length", "길이"), ("how", "만드는 방법")],
    "first_topics": [("title", "제목"), ("format", "형식"), ("pillar", "주제"), ("why", "고른 까닭")],
}


class StudioError(Exception):
    """화면에 그대로 보여 줄 안내 문구."""


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def empty_direction() -> dict[str, Any]:
    body: dict[str, Any] = {}
    for key, _, kind in DIRECTION_FIELDS:
        body[key] = [] if kind in ("list", "rows") else ""
    return body


def clean_direction(body: dict[str, Any] | None) -> dict[str, Any]:
    """화면이나 Claude가 준 방향서를 정해진 칸에 맞춘다(모르는 칸은 버리고 빈 줄은 뺀다)."""
    out = empty_direction()
    body = body or {}
    for key, _, kind in DIRECTION_FIELDS:
        val = body.get(key)
        if kind in ("line", "text"):
            out[key] = str(val or "").strip()
        elif kind == "list":
            items = val if isinstance(val, list) else str(val or "").splitlines()
            out[key] = [str(x).strip() for x in items if str(x).strip()]
        else:
            cols = [c for c, _ in DIRECTION_ROWS[key]]
            rows = []
            for row in val if isinstance(val, list) else []:
                if not isinstance(row, dict):
                    continue
                r = {c: str(row.get(c, "") or "").strip() for c in cols}
                if any(r.values()):
                    rows.append(r)
            out[key] = rows
    return out


def write_json(path: Path, data: Any) -> None:
    """임시 파일에 쓴 뒤 바꿔치기(쓰는 도중 꺼져도 파일이 깨지지 않게)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    for attempt in range(6):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:      # 윈도우에서 백신·동기화 프로그램이 잠깐 잡고 있을 때
            if attempt == 5:
                Path(tmp).unlink(missing_ok=True)
                raise
            time.sleep(0.3)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def blank_stages() -> dict[str, dict[str, Any]]:
    return {s: {"state": IDLE, "error": "", "note": "", "at": "", "feedback": []} for s in STAGES}


def clean_launch(value: Any, current: dict[str, Any] | None = None) -> dict[str, Any]:
    """첫 공개 묶음 설정을 고르게 맞춘다(켜기, 몇 개를 한꺼번에, 그다음 며칠 쉬기)."""
    out = {**LAUNCH_DEFAULT, **{k: v for k, v in (current or {}).items() if k in LAUNCH_DEFAULT}}
    if not isinstance(value, dict):
        return out
    if "on" in value:
        out["on"] = bool(value["on"])
    for key, lo, hi in (("count", 2, 5), ("gap_days", 1, 7)):
        if key in value:
            try:
                out[key] = max(lo, min(hi, int(float(value[key]))))
            except (TypeError, ValueError):
                raise StudioError("첫 공개 묶음의 숫자를 다시 적어 주세요.")
    return out


def clean_shorts_slots(value: Any, current: dict[str, Any] | None = None) -> dict[str, Any]:
    """쇼츠 하루 일정(켜기, 하루에 올릴 시각들 'HH:MM' 1~4개)."""
    out = copy.deepcopy(SHORTS_SLOTS_DEFAULT)
    for k, v in (current or {}).items():
        if k in out:
            out[k] = copy.deepcopy(v)
    if not isinstance(out.get("times"), list) or not out["times"]:
        out["times"] = list(SHORTS_SLOTS_DEFAULT["times"])
    out["on"] = bool(out.get("on"))
    if not isinstance(value, dict):
        return out
    if "on" in value:
        out["on"] = bool(value["on"])
    if "times" in value:
        raw = value["times"] if isinstance(value["times"], list) else re.split(r"[\s,·/]+", str(value["times"]))
        times: list[str] = []
        for x in raw:
            x = str(x).strip()
            if not x:
                continue
            m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(?:시)?", x)
            if not m or not (0 <= int(m[1]) <= 23 and 0 <= int(m[2] or 0) <= 59):
                raise StudioError("쇼츠 올릴 시각은 12:00, 21:00처럼 적어 주세요.")
            t = f"{int(m[1]):02d}:{int(m[2] or 0):02d}"
            if t not in times:
                times.append(t)
        if not 1 <= len(times) <= 4:
            raise StudioError("쇼츠 올릴 시각은 하루 1~4개까지 정할 수 있어요.")
        out["times"] = sorted(times)
    return out


def clean_brand(value: dict[str, Any], current: dict[str, Any] | None) -> dict[str, Any]:
    """브랜드 키트(채널마다): 색, 글꼴, 그림 스타일, 영상 한 편의 그림 수, AI 그림 표시."""
    import re as _re

    out = copy.deepcopy(current or {})
    colors = dict(out.get("colors") or {})
    for k, v in (value.get("colors") or {}).items() if isinstance(value.get("colors"), dict) else []:
        if k in BRAND_COLORS:
            v = str(v or "").strip()
            if not v:
                colors.pop(k, None)
            elif _re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
                colors[k] = v.upper()
            else:
                raise StudioError(f"색은 #FFC83D 처럼 적어 주세요({k}).")
    out["colors"] = colors
    if "font" in value:
        out["font"] = value["font"] if value["font"] in BRAND_FONTS else "noto"
    if "image_style" in value:
        out["image_style"] = " ".join(str(value.get("image_style") or "").split())[:400]
    if "max_images" in value:
        try:
            out["max_images"] = max(0, min(12, int(value["max_images"])))
        except (TypeError, ValueError):
            raise StudioError("그림 수는 숫자로 적어 주세요.")
    if "ai_label" in value:
        out["ai_label"] = bool(value["ai_label"])
    if "ai_mark" in value:                       # 영상 맨 밑 작은 'AI 영상입니다'(기본 켜짐)
        out["ai_mark"] = bool(value["ai_mark"])
    if "glossary" in value:
        items = value["glossary"] if isinstance(value["glossary"], list) else str(value["glossary"] or "").splitlines()
        out["glossary"] = [" ".join(str(x).split())[:40] for x in items if str(x).strip()][:80]
    if "logo" in value:
        out["logo"] = str(value.get("logo") or "")[:120]
    if "engine" in value:                        # 영상 엔진: ""(기본, 그림 카드) | "web"(웹 모션그래픽, 2026-12-06)
        out["engine"] = "web" if value.get("engine") == "web" else ""
    if "web_theme" in value:                     # 웹 모션그래픽 색(바탕 빛·강조색). 비우면 기본 파랑
        from ..webscene.render3 import clean_theme
        out["web_theme"] = {**(out.get("web_theme") or {}), **clean_theme(value.get("web_theme"))}
    if "caption" in value:                       # 0.7.3 채널 기본 자막 모양(크기·글자색·강조색·높이)
        from .. import look as _LK
        out["caption"] = _LK.clean_caption(value.get("caption"))
    if "mix" in value:                           # 0.7.3 채널 기본 소리(배경음악 켜고 끄기·크기, 원래 소리, 효과음)
        from .. import look as _LK
        mix = _LK.clean_mix(value.get("mix"))
        mix.pop("music_file", None)
        out["mix"] = mix
    return out


def current_stage(project: dict[str, Any]) -> str:
    """아직 '좋아요'를 받지 못한 첫 단계. 다 끝났으면 done."""
    for s in STAGES:
        if project["stages"][s]["state"] != APPROVED:
            return s
    return "done"


def thumb_of(project: dict[str, Any]) -> tuple[str, str]:
    """카드의 대표 그림(고른 썸네일 → 추천 썸네일 → 첫 장면 미리 보기). 돌려주는 값: (파일, 만든 때)."""
    th = project.get("thumbs") or {}
    items = th.get("items") or []
    if items:
        i = th.get("chosen") if isinstance(th.get("chosen"), int) else th.get("pick", 0)
        if not isinstance(i, int) or not 0 <= i < len(items):
            i = 0
        f = str((items[i] or {}).get("file") or "")
        if f:
            return f, str(th.get("at") or "")
    b = project.get("board") or {}
    files = b.get("files") or []
    if files:
        return str(files[0]), str(b.get("at") or "")
    return "", ""


def card(project: dict[str, Any]) -> dict[str, Any]:
    """작업판에 보이는 요약."""
    share = project.get("share") or {}
    auto = project.get("auto") or {}
    thumb, thumb_at = thumb_of(project)
    return {
        # 0.5.1: 영상 목록 왼쪽 작은 그림(고른 썸네일이나 첫 장면)
        "thumb": thumb, "thumb_at": thumb_at,
        # 자동 제작 카드인지, 멈췄으면 그 까닭(작업판과 카드 화면에 보인다)
        "auto": {"on": bool(auto.get("on")), "hold": str(auto.get("hold") or ""), "by": str(auto.get("by") or "")},
        "from_meeting": bool(project.get("meeting_script")),
        # 0.7.6 영상 목록 정리(날짜·기간·종류별): 만든 때, 뽑아 온 롱폼(롱폼에서 뽑은 쇼츠만), 대표님이 찍은 영상인지
        "created_at": project.get("created_at", ""),
        "parent": str((project.get("meeting_script") or {}).get("from_long")
                      or (project.get("footage") or {}).get("parent") or ""),
        "own": bool(project.get("footage")),
        "id": project["id"], "title": project["title"], "pillar": project.get("pillar", ""),
        "format": project.get("format", ""), "kind": project.get("kind", ""),
        "shape": project.get("shape") if project.get("shape") in SHAPES else "short",
        "stage": current_stage(project),
        "states": {s: project["stages"][s]["state"] for s in STAGES},
        "updated_at": project.get("updated_at", ""), "archived": bool(project.get("archived")),
        "rev": project.get("rev", 0),
        "script_title": (project.get("script") or {}).get("title", ""),
        "plan_date": str(project.get("plan_date") or ""),          # 0.6.3: 회의방 오른쪽 업로드 계획
        "chat_busy": bool(project.get("chat_busy")),
        "publish_at": (project.get("upload") or {}).get("publish_at", ""),
        "youtube_url": (project.get("upload") or {}).get("url", ""),
        # 첫 공개 묶음으로 비공개로 올려 두고 기다리는 중인지, 유튜브에서 지워진 영상인지
        "launch_hold": bool((project.get("upload") or {}).get("hold")),
        "youtube_gone": bool((project.get("upload") or {}).get("gone")),
        "skipped_youtube": bool((project.get("upload") or {}).get("skipped")),
        # 0.5.1: 유튜브에 공개 예약·썸네일을 못 걸었으면 작업판에 경고 표시
        "upload_warn": ("publish" if (project.get("upload") or {}).get("publish_error")
                        else "thumb" if (project.get("upload") or {}).get("thumb_error") else ""),
        "has_share": bool(share.get("texts")),
        "posts": {k: {"state": v.get("state", ""), "url": v.get("url", ""), "at": v.get("at", "")}
                  for k, v in (share.get("posts") or {}).items()},
    }


class StudioState:
    def __init__(self, data_dir: Path, seed: dict[str, Any] | None = None, template: str = "driver"):
        self.dir = Path(data_dir) / "studio"
        self.template = template          # 묶음의 틀(규칙·표시의 기본값이 틀마다 다르다)
        self.lock = threading.RLock()
        self.rev = 1
        for sub in ("reports", "meetings", "projects"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)
        self.file = self.dir / "studio.json"
        seed = seed or {}
        data = read_json(self.file)
        fresh = not isinstance(data, dict)
        if fresh:
            data = {}
        data.setdefault("version", 1)
        data.setdefault("permission", {"produce": False, "upload": False, "log": []})
        data["permission"].setdefault("log", [])
        base = {"confirmed": False, "confirmed_at": "", "version": 0, "updated_at": now_iso(),
                "source": seed.get("direction_source", ""), "body": seed.get("direction"), "open_points": []}
        cur = data.get("direction") if isinstance(data.get("direction"), dict) else {}
        data["direction"] = {**base, **cur}
        data["direction"]["body"] = clean_direction(data["direction"].get("body"))
        settings = data.setdefault("settings", {})
        had = set(settings)
        for k, v in (seed.get("settings") or {}).items():
            settings.setdefault(k, copy.deepcopy(v))
        # 채널 스튜디오(0.3.0)에서 생긴 칸: 올리는 곳, 법 검수 규칙, 판매원·AI 음성 표시
        settings.setdefault("platforms", default_platforms(template))
        settings.setdefault("compliance", compliance.default_settings(template))
        settings.setdefault("disclosure", compliance.default_disclosure(template))
        # 0.5.1: 주력 형식(판매원 채널은 쇼츠, 기사님 채널은 롱폼+쇼츠)과 브랜드 키트
        settings.setdefault("main_shape", "short")       # 롱폼·둘 다는 '영상 설정'에서 채널마다 고른다
        settings.setdefault("brand", {})
        settings["voice_speed"] = clean_speed(settings.get("voice_speed")) or DEFAULT_VOICE_SPEED
        front = clean_thumb_front(settings.get("thumb_front"))          # 0.7.6: 0(끔)도 고른 값이라 'or' 로 넘기지 않는다
        settings["thumb_front"] = THUMB_FRONT_DEFAULT if front is None else front
        settings["launch"] = clean_launch(None, settings.get("launch") if isinstance(settings.get("launch"), dict) else None)
        settings["share"] = clean_share(None, settings.get("share") if isinstance(settings.get("share"), dict) else None)
        settings["shorts_slots"] = clean_shorts_slots(
            None, settings.get("shorts_slots") if isinstance(settings.get("shorts_slots"), dict) else None)
        # 자동 제작(0.3.4). 예전 판에서 쓰던 묶음은 꺼진 채로 시작한다
        auto = settings.get("auto") if isinstance(settings.get("auto"), dict) else {}
        settings["auto"] = {**AUTO_DEFAULT, **{k: v for k, v in auto.items() if k in AUTO_DEFAULT}}
        if settings.get("think_model") not in THINK_MODELS:       # 없거나 모르는 값이면 기본값으로
            settings.pop("think_model", None)
            had.discard("think_model")
            settings["think_model"] = DEFAULT_THINK_MODEL
        data.setdefault("snapshots", [])
        data.setdefault("viral", {})           # 0.5.1: 잘 터진 영상 분석과 '터지는 공식' 노트
        self.data = data
        if fresh or set(settings) != had:      # 새 판에서 생긴 설정 칸은 파일에도 바로 남긴다
            self._save()
        if seed.get("report") and not any((self.dir / "reports").glob("R*.json")):
            self.save_report(copy.deepcopy(seed["report"]))

    # ------------------------------------------------------------------ 공통
    def _save(self) -> None:
        write_json(self.file, self.data)
        self.rev += 1

    def _new_id(self, sub: str, prefix: str) -> str:
        day = datetime.now().strftime("%Y%m%d")
        n = len(list((self.dir / sub).glob(f"{prefix}{day}-*.json"))) + 1
        # 지운 카드의 번호는 다시 쓰지 않는다(지운 카드는 _deleted 폴더에 남아 있다)
        while (self.dir / sub / f"{prefix}{day}-{n:02d}.json").exists() or \
                (self.dir / sub / "_deleted" / f"{prefix}{day}-{n:02d}.json").exists():
            n += 1
        return f"{prefix}{day}-{n:02d}"

    def _list(self, sub: str, prefix: str) -> list[dict[str, Any]]:
        out = []
        for p in sorted((self.dir / sub).glob(f"{prefix}*.json"), reverse=True):
            d = read_json(p)
            if isinstance(d, dict) and d.get("id"):
                out.append(d)
        return out

    # ------------------------------------------------------------------ 설정
    def settings(self) -> dict[str, Any]:
        with self.lock:
            return copy.deepcopy(self.data["settings"])

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            s = self.data["settings"]
            for key in ("keywords", "channels"):
                if key in patch:
                    items = patch[key] if isinstance(patch[key], list) else str(patch[key]).splitlines()
                    seen: list[str] = []
                    for x in items:
                        x = str(x).strip()
                        if x and x not in seen:
                            seen.append(x)
                    s[key] = seen[:30]
            if "think_model" in patch:
                if patch["think_model"] not in THINK_MODELS:
                    raise StudioError("고를 수 없는 모델이에요.")
                s["think_model"] = patch["think_model"]
            if "meeting_effort" in patch:        # 0.6.4: 회의방 생각 깊이(보통·깊게·아주 깊게·최고)
                if patch["meeting_effort"] not in MEETING_EFFORTS:
                    raise StudioError("생각 깊이는 보통·깊게·아주 깊게·최고 가운데 하나예요.")
                s["meeting_effort"] = patch["meeting_effort"]
            if "platforms" in patch:
                s["platforms"] = clean_platforms(patch["platforms"], s.get("platforms") or default_platforms(self.template))
            if "compliance" in patch:
                s["compliance"] = compliance.clean_settings(patch["compliance"], self.template)
            if "disclosure" in patch:
                s["disclosure"] = compliance.clean_disclosure(patch["disclosure"], self.template, s.get("disclosure"))
            if "main_shape" in patch:
                if patch["main_shape"] not in MAIN_SHAPES:
                    raise StudioError("주력 형식은 쇼츠·롱폼·둘 다 가운데 하나예요.")
                s["main_shape"] = patch["main_shape"]
            if "brand" in patch and isinstance(patch["brand"], dict):
                s["brand"] = clean_brand(patch["brand"], s.get("brand"))
            if "launch" in patch:
                s["launch"] = clean_launch(patch["launch"], s.get("launch"))
            if "share" in patch:
                s["share"] = clean_share(patch["share"], s.get("share"))
            if "shorts_slots" in patch:
                s["shorts_slots"] = clean_shorts_slots(patch["shorts_slots"], s.get("shorts_slots"))
            if "voice_prev" in patch and isinstance(patch["voice_prev"], dict):   # 0.7.3 '아까 목소리로' 되돌리기
                vp = patch["voice_prev"]
                s["voice_prev"] = {k: str(vp.get(k) or "")[:160] for k in
                                   ("provider", "elevenlabs_voice_id", "elevenlabs_model", "label")}
            if "voice_speed" in patch:
                sp = clean_speed(patch["voice_speed"])
                if sp is None:
                    raise StudioError(f"목소리 빠르기는 {VOICE_SPEED_MIN}~{VOICE_SPEED_MAX}배 사이로 골라 주세요.")
                s["voice_speed"] = sp
            if "thumb_front" in patch:
                front = clean_thumb_front(patch["thumb_front"])
                if front is None:
                    raise StudioError("쇼츠 맨 앞 썸네일은 끔 · 0.5초 · 1초 · 1.5초 · 2초 가운데 골라 주세요.")
                s["thumb_front"] = front
            for key, lo, hi in (("research_days", 7, 365), ("usd_krw", 500, 5000)):
                if key in patch:
                    try:
                        s[key] = max(lo, min(hi, int(float(patch[key]))))
                    except (TypeError, ValueError):
                        raise StudioError("숫자로 적어 주세요.")
            self._save()
            return copy.deepcopy(s)

    def set_platform_info(self, platform: str, info: dict[str, Any] | None) -> dict[str, Any]:
        """연결한 계정 정보(채널 이름, 인스타 아이디 같은 것)를 적는다. None 이면 지운다. 열쇠 값은 여기 두지 않는다."""
        if platform not in PLATFORMS:
            raise StudioError("모르는 플랫폼이에요.")
        with self.lock:
            plats = self.data["settings"].setdefault("platforms", default_platforms(self.template))
            cur = plats.setdefault(platform, {"on": False, "account": ""})
            if info is None:
                cur.pop("link", None)
            else:
                cur["link"] = {**info, "at": now_iso()}
            self._save()
            return copy.deepcopy(cur)

    def viral(self) -> dict[str, Any]:
        with self.lock:
            return copy.deepcopy(self.data.get("viral") or {})

    def save_viral(self, v: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self.data["viral"] = copy.deepcopy(v)
            self._save()
            return copy.deepcopy(v)

    def set_auto(self, **kw: Any) -> dict[str, Any]:
        """자동 제작 값을 바꾼다(on, voice_ok, voice). 모르는 값은 버린다."""
        with self.lock:
            a = self.data["settings"].setdefault("auto", dict(AUTO_DEFAULT))
            for key, val in kw.items():
                if key in ("on", "voice_ok", "full", "upload_after_check"):
                    a[key] = bool(val)
                elif key == "voice":
                    a[key] = " ".join(str(val or "").split())[:80]
            a["at"] = now_iso()
            self._save()
            return copy.deepcopy(a)

    # ------------------------------------------------------------------ 방향
    def direction(self) -> dict[str, Any]:
        with self.lock:
            return copy.deepcopy(self.data["direction"])

    def save_direction(self, body: dict[str, Any], source: str,
                       open_points: list[str] | None = None) -> dict[str, Any]:
        with self.lock:
            d = self.data["direction"]
            if d.get("confirmed"):
                raise StudioError("확정된 방향이에요. 고치려면 먼저 '방향 다시 열기'를 눌러 주세요.")
            d["body"] = clean_direction(body)
            d["source"] = source
            d["updated_at"] = now_iso()
            if open_points is not None:      # 회의에서 아직 정하지 못한 것
                d["open_points"] = [str(x).strip() for x in open_points if str(x).strip()][:12]
            self._save()
            return copy.deepcopy(d)

    def retemplate(self, template: str, seed: dict[str, Any], old_seed: dict[str, Any]) -> None:
        """0.6.0: 아직 아무것도 만들지 않은 묶음의 틀을 바꿀 때. 방향서 초안과 조사 설정·법 검수 규칙·표시 문구 가운데
        옛 틀의 처음 값 그대로인 것만 새 틀 것으로 바꾼다(대표님이 고친 값과 올리는 곳·계정 메모·브랜드는 그대로)."""
        with self.lock:
            d = self.data["direction"]
            if d.get("confirmed"):
                raise StudioError("확정한 방향이 있는 채널은 틀을 바꿀 수 없어요.")
            old_body = clean_direction(old_seed.get("direction"))
            if d.get("body") == old_body:
                d.update({"body": clean_direction(seed.get("direction")), "source": seed.get("direction_source", ""),
                          "open_points": [], "updated_at": now_iso()})
            st = self.data["settings"]
            for k, v in (seed.get("settings") or {}).items():
                if k in ("keywords", "channels", "research_days") and st.get(k) == (old_seed.get("settings") or {}).get(k):
                    st[k] = copy.deepcopy(v)
            if st.get("compliance") == compliance.default_settings(self.template):
                st["compliance"] = compliance.default_settings(template)
            if st.get("disclosure") == compliance.default_disclosure(self.template):
                st["disclosure"] = compliance.default_disclosure(template)
            self.template = template
            self._save()

    def confirm_direction(self) -> dict[str, Any]:
        with self.lock:
            d = self.data["direction"]
            body = d["body"]
            missing = [name for key, name, _ in DIRECTION_FIELDS
                       if key in ("promise", "audience", "pillars", "formats", "cadence") and not body.get(key)]
            if missing:
                raise StudioError("아직 비어 있는 칸이 있어요: " + ", ".join(missing))
            d.update({"confirmed": True, "confirmed_at": now_iso(), "version": int(d.get("version", 0)) + 1})
            write_json(self.dir / f"direction_v{d['version']}.json", d)
            self._save()
            return copy.deepcopy(d)

    def reopen_direction(self) -> dict[str, Any]:
        """방향을 다시 고칠 수 있게 연다. 방향이 바뀌는 동안에는 권한도 같이 꺼진다."""
        with self.lock:
            d = self.data["direction"]
            d["confirmed"] = False
            perm = self.data["permission"]
            if perm.get("produce") or perm.get("upload"):
                perm["produce"] = perm["upload"] = False
                perm["log"].append({"at": now_iso(), "text": "방향을 다시 열어서 제작·업로드 권한이 꺼졌어요."})
            self._save()
            return copy.deepcopy(d)

    # ------------------------------------------------------------------ 권한
    def permission(self) -> dict[str, Any]:
        with self.lock:
            p = self.data["permission"]
            confirmed = bool(self.data["direction"].get("confirmed"))
            return {"produce": confirmed and bool(p.get("produce")),
                    "upload": confirmed and bool(p.get("upload")),
                    "log": copy.deepcopy(p.get("log", [])[-20:])}

    def set_permission(self, produce: bool | None = None, upload: bool | None = None) -> dict[str, Any]:
        with self.lock:
            p = self.data["permission"]
            turning_on = produce is True or upload is True
            if turning_on and not self.data["direction"].get("confirmed"):
                raise StudioError("방향을 먼저 확정해야 권한을 켤 수 있어요.")
            for key, name, val in (("produce", "제작 권한", produce), ("upload", "업로드 권한", upload)):
                if val is None or bool(p.get(key)) == bool(val):
                    continue
                p[key] = bool(val)
                p["log"].append({"at": now_iso(), "text": f"{name}을 {'켰어요' if val else '껐어요'}."})
            p["log"] = p["log"][-100:]
            self._save()
        return self.permission()

    # ------------------------------------------------------------------ 보고서
    def save_report(self, report: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            if not report.get("id"):
                report["id"] = self._new_id("reports", "R")
            report.setdefault("created_at", now_iso())
            write_json(self.dir / "reports" / f"{report['id']}.json", report)
            self.rev += 1
            return report

    def report(self, rid: str) -> dict[str, Any] | None:
        if not rid or not rid.replace("-", "").isalnum():
            return None
        return read_json(self.dir / "reports" / f"{rid}.json")

    def reports(self) -> list[dict[str, Any]]:
        return [{"id": r["id"], "created_at": r.get("created_at", ""), "title": r.get("title", ""),
                 "kind": r.get("kind", ""), "headline": (r.get("body") or {}).get("headline", "")}
                for r in sorted(self._list("reports", "R"), key=lambda r: r.get("created_at", ""), reverse=True)]

    def latest_report(self) -> dict[str, Any] | None:
        items = self.reports()
        return self.report(items[0]["id"]) if items else None

    # ------------------------------------------------------------------ 회의
    def new_meeting(self, report_id: str, opening: str) -> dict[str, Any]:
        with self.lock:
            mid = self._new_id("meetings", "M")
            m = {"id": mid, "created_at": now_iso(), "updated_at": now_iso(), "report_id": report_id,
                 "rev": 1, "busy": False,
                 "messages": [{"role": "assistant", "text": opening, "at": now_iso()}]}
            write_json(self.dir / "meetings" / f"{mid}.json", m)
            self.rev += 1
            return m

    def meeting(self, mid: str) -> dict[str, Any] | None:
        if not mid or not mid.replace("-", "").isalnum():
            return None
        return read_json(self.dir / "meetings" / f"{mid}.json")

    def update_meeting(self, mid: str, fn: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        with self.lock:
            m = self.meeting(mid)
            if not m:
                raise StudioError("회의를 찾지 못했어요.")
            fn(m)
            m["updated_at"] = now_iso()
            m["rev"] = int(m.get("rev", 0)) + 1
            write_json(self.dir / "meetings" / f"{mid}.json", m)
            self.rev += 1
            return m

    def delete_meeting(self, mid: str) -> dict[str, Any]:
        """회의를 통째로 지운다. 회의 글은 meetings/_deleted 로 옮겨 둔다(목록에서 빠지고, 번호는 다시 쓰지 않는다).
        확정한 방향, 회의로 만든 영상 카드, 회의에서 그린 그림 파일은 그대로 둔다."""
        with self.lock:
            m = self.meeting(mid)
            if not m:
                raise StudioError("회의를 찾지 못했어요.")
            if m.get("busy"):
                raise StudioError("답을 쓰는 중이에요. 답이 끝난 뒤에 지워 주세요.")
            m["deleted_at"] = now_iso()
            trash = self.dir / "meetings" / "_deleted"
            trash.mkdir(parents=True, exist_ok=True)
            write_json(trash / f"{mid}.json", m)
            (self.dir / "meetings" / f"{mid}.json").unlink(missing_ok=True)
            self.rev += 1
            return m

    def meetings(self) -> list[dict[str, Any]]:
        out = []
        for m in sorted(self._list("meetings", "M"), key=lambda m: m.get("created_at", ""), reverse=True):
            said = [x for x in m.get("messages", []) if x.get("role") == "user"]
            out.append({"id": m["id"], "created_at": m.get("created_at", ""), "rev": m.get("rev", 0),
                        "report_id": m.get("report_id", ""), "busy": bool(m.get("busy")),
                        "count": len(m.get("messages", [])),
                        "plan": str((m.get("plan") or {}).get("state") or ""),          # 0.5.2: 한 달 계획 회의
                        "first": (said[0]["text"][:40] if said else str((m.get("plan") or {}).get("title") or ""))})
        return out

    # ------------------------------------------------------------------ 영상 카드
    def new_project(self, title: str, pillar: str = "", fmt: str = "qa", kind: str = "자체",
                    memo: str = "", source: str = "", shape: str = "") -> dict[str, Any]:
        title = (title or "").strip()
        if not title:
            raise StudioError("주제를 적어 주세요.")
        with self.lock:
            pid = self._new_id("projects", "P")
            if shape not in SHAPES:
                main = self.data["settings"].get("main_shape", "short")
                shape = "long" if main in ("long", "both") else "short"
            p = {"id": pid, "title": title[:120], "pillar": (pillar or "").strip()[:40],
                 "format": fmt if fmt in FORMATS else "qa", "kind": kind if kind in KINDS else "자체",
                 "shape": shape,
                 "memo": (memo or "").strip()[:4000], "source": source, "profile": self.template,
                 "created_at": now_iso(),
                 "updated_at": now_iso(), "rev": 1, "archived": False, "stages": blank_stages()}
            write_json(self.dir / "projects" / f"{pid}.json", p)
            self.rev += 1
            return p

    def project(self, pid: str) -> dict[str, Any] | None:
        if not pid or not pid.replace("-", "").isalnum():
            return None
        return read_json(self.dir / "projects" / f"{pid}.json")

    def update_project(self, pid: str, fn: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        with self.lock:
            p = self.project(pid)
            if not p:
                raise StudioError("영상 카드를 찾지 못했어요.")
            fn(p)
            p["updated_at"] = now_iso()
            p["rev"] = int(p.get("rev", 0)) + 1
            write_json(self.dir / "projects" / f"{pid}.json", p)
            self.rev += 1
            return p

    def delete_project(self, pid: str) -> dict[str, Any]:
        """영상 카드를 지운다. 카드 글은 projects/_deleted 로 옮겨 둔다(목록에서 빠지고, 번호는 다시 쓰지 않는다)."""
        with self.lock:
            p = self.project(pid)
            if not p:
                raise StudioError("영상 카드를 찾지 못했어요.")
            p["deleted_at"] = now_iso()
            trash = self.dir / "projects" / "_deleted"
            trash.mkdir(parents=True, exist_ok=True)
            write_json(trash / f"{pid}.json", p)
            (self.dir / "projects" / f"{pid}.json").unlink(missing_ok=True)
            self.rev += 1
            return p

    def projects(self, include_archived: bool = False) -> list[dict[str, Any]]:
        # 만든 순서대로. 같은 초에 만든 카드(회의 결과로 한꺼번에 만든 카드)는 번호 순서로
        items = sorted(self._list("projects", "P"), key=lambda p: (str(p.get("created_at", "")), str(p.get("id", ""))))
        return [p for p in items if include_archived or not p.get("archived")]

    # ------------------------------------------------------------------ 채널 숫자 기록
    def add_snapshot(self, snap: dict[str, Any]) -> None:
        with self.lock:
            snaps = self.data["snapshots"]
            day = snap.get("at", "")[:10]
            snaps[:] = [s for s in snaps if s.get("at", "")[:10] != day] + [snap]
            self.data["snapshots"] = snaps[-400:]
            self._save()

    def snapshots(self) -> list[dict[str, Any]]:
        with self.lock:
            return copy.deepcopy(self.data["snapshots"])

    def set_performance(self, perf: dict[str, Any]) -> None:
        with self.lock:
            write_json(self.dir / "performance.json", perf)
            self.rev += 1

    def performance(self) -> dict[str, Any] | None:
        return read_json(self.dir / "performance.json")
