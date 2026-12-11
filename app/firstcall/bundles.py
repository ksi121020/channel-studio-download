"""채널 묶음: 채널 스튜디오가 여러 채널을 섞이지 않게 따로 관리하는 단위.

- 첫 묶음(main)은 첫콜막콜이다. 예전부터 쓰던 자리(프로그램 폴더 바로 아래의 config.yaml, data, output …)를
  그대로 쓰고, 파일을 옮기거나 지우지 않는다.
- 새 묶음은 bundles/<번호>/ 아래에 설정·자료·결과물을 따로 둔다. 구글 로그인 열쇠도 secrets/<번호>/ 에 따로 둔다.
- 묶음 목록은 bundles/bundles.json 에 적는다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from . import profile as profmod
from .config import Paths, load_config, set_config_value

FIRST = "main"                    # 첫 묶음(첫콜막콜)을 화면과 주소에서 부르는 이름
MAX_BUNDLES = 12
NAME_MAX = 20
_lock = threading.RLock()

TOPICS_HEADER = "﻿번호,기둥,주제,구분,형식,우선순위,상태,메모\n"

# 새 묶음의 영상 화면 색. 첫콜막콜(남색 바탕에 노란 글자)과 한눈에 달라 보이게 한다
THEMES = {
    "seller": {"background": "#D9EEDF", "background2": "#F5FAF3", "accent": "#12784F", "text": "#12261D",
               "muted": "#50685B", "danger": "#C8452C", "ok": "#12784F"},
    "general": {"background": "#101B2D", "background2": "#1B2C47", "accent": "#7CC4FF", "text": "#FFFFFF",
                "muted": "#A6B6CC", "danger": "#FF6B6B", "ok": "#4ADE9A"},
    # 0.6.0 맛집·나들이: 따뜻한 크림 바탕에 토마토색 강조
    "food": {"background": "#FFF4E6", "background2": "#FFFAF2", "accent": "#E8552D", "text": "#2B1A12",
             "muted": "#7A6253", "danger": "#C8452C", "ok": "#2F8F5B"},
}
THEMES["custom"] = THEMES["general"]
DOMAINS = {
    "seller": ["mfds.go.kr", "foodsafetykorea.go.kr", "kdca.go.kr", "health.kdca.go.kr", "mohw.go.kr",
               "nhis.or.kr", "ftc.go.kr", "law.go.kr", "korea.kr"],
    "general": ["gov.kr", "korea.kr", "law.go.kr"],
    "food": ["korean.visitkorea.or.kr", "visitkorea.or.kr", "gg.go.kr", "korea.kr", "ftc.go.kr"],
}
DOMAINS["custom"] = DOMAINS["general"]
DEFAULTS = {
    "seller": {"tagline": "하루 세 번, 나를 챙기는 루틴", "host_name": "판매원",
               "audience": "건강을 챙기고 싶지만 꾸준히 하기 어려운 분",
               "footer": "영상 내용은 일반 정보예요. 몸 상태에 따른 판단은 의사·약사와 상담하세요.",
               "category": "26", "synthetic": "true", "paid": "true", "approval": "all"},
    "general": {"tagline": "", "host_name": "진행자", "audience": "이 주제가 궁금한 분",
                "footer": "영상 내용은 일반 정보예요. 개별 상황은 전문가와 상담하세요.",
                "category": "27", "synthetic": "false", "paid": "false", "approval": "all"},
    "food": {"tagline": "", "host_name": "진행자", "audience": "맛집과 나들이 장소를 찾는 분",
             "footer": "가격·영업시간은 가 본 날 기준이에요. 가기 전에 가게 안내를 한 번 더 확인해 주세요.",
             "category": "19", "synthetic": "false", "paid": "false", "approval": "all"},
}
DEFAULTS["custom"] = DEFAULTS["general"]
MEMOS = {
    "seller": ("﻿# 운영자 메모: 한 줄에 하나씩 적어 주세요. # 로 시작하는 줄은 무시해요.\n"
               "# 실제로 겪은 일과, 회사(스폰서)가 준 승인 문구만 적어 주세요. 대본이 이 메모만 경험으로 써요.\n"
               "# 예) 아침에는 물 200ml에 타서 출근 전에 마신다.\n"),
    "general": ("﻿# 운영자 메모: 한 줄에 하나씩 적어 주세요. # 로 시작하는 줄은 무시해요.\n"
                "# 실제로 겪은 일만 적어 주세요. 대본이 이 메모만 경험으로 써요.\n"),
    "food": ("﻿# 운영자 방문 메모: 한 줄에 하나씩 적어 주세요. # 로 시작하는 줄은 무시해요.\n"
             "# 직접 가 본 곳만 적어 주세요(가 본 날짜, 먹은 메뉴와 가격, 느낌, 주차·아이 의자 같은 것, 협찬 여부).\n"
             "# 대본은 이 메모에 있는 것만 경험으로 써요. 협찬이면 꼭 '협찬'이라고 적어 주세요.\n"
             "# 예) 12/6 양주 ○○칼국수, 바지락칼국수 9,000원, 국물이 진함, 주차 5대, 아기 의자 있음, 협찬 아님\n"),
}
MEMOS["custom"] = MEMOS["general"]


class BundleError(Exception):
    """화면에 그대로 보여 줄 안내 문구."""


# ---------------------------------------------------------------------- 목록 파일
def reg_path(root: Path) -> Path:
    return Path(root) / "bundles" / "bundles.json"


def _read(root: Path) -> dict[str, Any]:
    try:
        data = json.loads(reg_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    items = [x for x in data.get("items") or [] if isinstance(x, dict) and _valid(x.get("id"))]
    return {"version": 1, "last": str(data.get("last") or FIRST), "items": items}


def _write(root: Path, data: dict[str, Any]) -> None:
    path = reg_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".bundles-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _valid(bid: Any) -> bool:
    return isinstance(bid, str) and bool(re.fullmatch(r"ch\d{2}", bid))


# ---------------------------------------------------------------------- 찾기
def ids(root: Path) -> list[str]:
    """묶음 번호 목록. 첫 묶음이 맨 앞이다. 폴더가 사라진 묶음은 뺀다."""
    with _lock:
        return [FIRST] + [x["id"] for x in _read(root)["items"] if Paths(Path(root), x["id"]).config.exists()]


def legacy_first(root: Path, bid: str) -> bool:
    """대표님 PC 판의 첫 묶음(첫콜막콜)인지. 배포판(release.json 이 있는 폴더)의 첫 묶음은 다른 묶음과 똑같이 쓴다
    (자동 제작 스위치·틀 바꾸기·목소리 고르기). 대표님 PC 판은 지금까지와 똑같다."""
    from . import release

    return bid == FIRST and not release.is_release(Path(root))


def exists(root: Path, bid: str) -> bool:
    return bid == FIRST or (_valid(bid) and bid in ids(root))


def paths_for(root: Path, bid: str) -> Paths:
    if bid == FIRST:
        return Paths(Path(root))
    if not exists(root, bid):
        raise BundleError("없는 묶음이에요.")
    return Paths(Path(root), bid)


def public_id(paths: Paths) -> str:
    return paths.bundle or FIRST


def last(root: Path) -> str:
    """지난번에 열어 둔 묶음(없어졌으면 첫 묶음)."""
    with _lock:
        bid = _read(root)["last"]
    return bid if exists(root, bid) else FIRST


def set_last(root: Path, bid: str) -> None:
    if not exists(root, bid):
        raise BundleError("없는 묶음이에요.")
    with _lock:
        data = _read(root)
        if data["last"] != bid:
            data["last"] = bid
            if data["items"] or bid != FIRST or reg_path(root).exists():
                _write(root, data)


def info(root: Path, bid: str) -> dict[str, Any]:
    paths = paths_for(root, bid)
    try:
        cfg = load_config(paths)
    except Exception:
        cfg = {}
    pro = cfg.get("profile") or {}
    prof = profmod.by_id(pro.get("template") or registered_template(paths), pro.get("kind") or registered_kind(paths))
    ch = cfg.get("channel") or {}
    return {"id": bid, "name": str(ch.get("name") or prof["default_name"]), "tagline": str(ch.get("tagline") or ""),
            "template": prof["id"], "template_name": prof["label"], "first": bid == FIRST,
            "folder": str(paths.home)}


def registered_template(paths: Paths) -> str:
    """묶음을 만들 때 적어 둔 틀. 설정 파일에서 profile 칸이 지워졌을 때 대신 쓴다(첫 묶음은 빈 글)."""
    if not paths.bundle:
        return ""
    with _lock:
        item = next((x for x in _read(paths.root)["items"] if x["id"] == paths.bundle), None)
    return str((item or {}).get("template") or "")


def registered_kind(paths: Paths) -> str:
    """0.6.0: '직접 입력' 묶음을 만들 때 적은 채널 성격(설정 파일의 profile.kind 가 지워졌을 때 대신 쓴다)."""
    if not paths.bundle:
        return ""
    with _lock:
        item = next((x for x in _read(paths.root)["items"] if x["id"] == paths.bundle), None)
    return str((item or {}).get("kind") or "")


def templates() -> list[dict[str, str]]:
    """새 채널을 만들 때 고르는 틀. custom 은 '직접 입력'(채널 성격을 적는 칸이 같이 나온다)."""
    from . import release

    out = []
    for t in profmod.NEW_TEMPLATES:
        p = profmod.PROFILES[t]
        out.append({"id": t, "name": "직접 입력" if t == "custom" else p["label"],
                    "blurb": "목록에 맞는 틀이 없으면 채널 성격을 직접 적어요(규칙은 일반 정보 채널과 같아요)" if t == "custom"
                    else p["blurb"],
                    # 배포판에서는 대표님 채널 이름(매일세잔)을 추천 이름으로 내놓지 않는다
                    "suggest": p["default_name"] if t == "seller" and not release.is_release() else "", "kind": t == "custom"})
    return out


# ---------------------------------------------------------------------- 만들기
def clean_text(value: Any, limit: int) -> str:
    """설정 파일에 한 줄로 적을 수 있는 글로(따옴표·역슬래시·줄바꿈은 뺀다)."""
    text = re.sub(r"[\"\\\x00-\x1f\x7f]", " ", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _config_text(name: str, template: str, kind: str = "") -> str:
    d, theme = DEFAULTS[template], THEMES[template]
    kind_line = f'\n  kind: {json.dumps(kind, ensure_ascii=False)}            # 직접 적은 채널 성격' if template == "custom" else ""
    domains = "\n".join(f'    - "{x}"' for x in DOMAINS[template])
    q = lambda s: json.dumps(s, ensure_ascii=False)        # noqa: E731  (JSON 글은 YAML 에서도 그대로 읽힌다)
    return f"""# {name} 묶음 설정 (채널 스튜디오)
# 이 파일은 이 묶음에만 적용돼요. 채널 이름·소개·목소리는 채널 스튜디오의 '묶음 설정'과 '설정' 화면에서 바꾸는 게 편해요.

profile:
  template: "{template}"         # 묶음의 틀. 바꾸지 마세요(대본 지시문과 검수 규칙이 여기에 맞춰져 있어요){kind_line}

channel:
  name: {q(name)}
  tagline: {q(d['tagline'])}
  host_name: {q(d['host_name'])}            # 영상 속에서 진행자를 부르는 이름
  audience: {q(d['audience'])}
  contact_label: "문의"          # 영상 끝과 설명란에서 문의처 앞에 붙는 말
  open_chat_name: ""             # 문의받는 곳 이름. 예: 카카오톡 채널
  open_chat_url: ""              # 문의받는 주소. 비어 있으면 영상 끝 안내에서 빠져요.
  description_footer: |
    {d['footer']}

schedule:
  timezone: "Asia/Seoul"
  publish_every_days: 2          # 이틀에 1개
  publish_time: "19:00"          # 게시 시각
  keep_ready: 3
  max_new_per_run: 0             # 이 묶음은 스튜디오에서 직접 만들어요(자동 제작 없음)

approval:
  mode: "{d['approval']}"                    # 모든 영상을 대표님이 승인한 뒤 게시
  review_first_n: 10

brain:
  provider: "claude"
  model_write: "claude-sonnet-5-5"     # 조사·대본 작성
  model_review: "claude-sonnet-5-5"    # 사실·표현 검수
  web_search_max_uses: 6
  prefer_domains:                      # 근거 자료로 우선 쓰는 공식 사이트
{domains}

voice:
  # silent     : 소리 없이 화면만 (시험용)
  # windows    : 윈도우 기본 한국어 음성 (무료, 기계음)
  # typecast   : 타입캐스트 API (유료, 자연스러움)
  # elevenlabs : 일레븐랩스 API (유료)
  provider: "windows"
  windows_voice: ""              # 비우면 한국어 음성을 자동으로 골라요
  windows_rate: 1                # -10 ~ 10
  typecast_voice_id: ""          # tc_ 로 시작하는 목소리 ID (다른 묶음과 다른 목소리를 쓰세요)
  typecast_model: "ssfm-v30"
  typecast_tempo: 1.1
  elevenlabs_voice_id: ""
  elevenlabs_model: "eleven_multilingual_v2"
  gap_seconds: 0.22              # 문장 사이 쉬는 시간

video:
  width: 1080
  height: 1920
  fps: 30
  max_seconds: 59
  min_seconds: 20
  crf: 21
  preset: "veryfast"
  theme:
    background: "{theme['background']}"
    background2: "{theme['background2']}"
    accent: "{theme['accent']}"
    text: "{theme['text']}"
    muted: "{theme['muted']}"
    danger: "{theme['danger']}"
    ok: "{theme['ok']}"
  use_footage: true              # 이 묶음의 assets/footage 폴더에 세로 영상이 있으면 배경으로 써요
  bgm_volume: 0.08               # 이 묶음의 assets/bgm 폴더에 음악 파일이 있으면 작게 깔아요

youtube:
  category_id: "{d['category']}"
  default_language: "ko"
  made_for_kids: false
  synthetic_media: {d['synthetic']}          # 유튜브의 'AI로 만든 콘텐츠' 표시
  paid_promotion: {d['paid']}           # 유튜브의 '유료 프로모션 포함' 표시
  tags: []

safety:
  banned_phrases:                # 대본에 들어가면 검수에서 막아요(광고 규칙은 묶음 설정의 '법 검수 규칙'에 따로 있어요)
    - "무조건"
    - "100%"
    - "보장"
  expert_topics_need_review: true
  similarity_limit: 0.55            # 이전 대본과 이만큼 비슷하면 다시 써요
"""


def create(root: Path, name: Any, template: str, kind: Any = "") -> dict[str, Any]:
    """새 묶음을 만든다. 폴더와 설정 파일만 만들고, 계정 연결이나 영상 제작은 하지 않는다."""
    root = Path(root)
    name = clean_text(name, NAME_MAX)
    if not name:
        raise BundleError("채널 이름을 적어 주세요.")
    if template not in profmod.NEW_TEMPLATES:
        raise BundleError("고를 수 없는 틀이에요.")
    kind = profmod.clean_kind(kind) if template == "custom" else ""
    if template == "custom" and not kind:
        raise BundleError("'직접 입력'은 어떤 채널인지 적어 주세요. 예: 캠핑 채널, 육아 정보 채널")
    with _lock:
        now = ids(root)
        if len(now) >= MAX_BUNDLES:
            raise BundleError(f"묶음은 {MAX_BUNDLES}개까지 만들 수 있어요.")
        if any(info(root, b)["name"] == name for b in now):
            raise BundleError("같은 이름의 묶음이 이미 있어요.")
        data = _read(root)
        used = {x["id"] for x in data["items"]}
        n = 2
        while f"ch{n:02d}" in used or (root / "bundles" / f"ch{n:02d}").exists():
            n += 1
        bid = f"ch{n:02d}"
        paths = Paths(root, bid)
        paths.home.mkdir(parents=True)
        paths.ensure()
        paths.config.write_text(_config_text(name, template, kind), encoding="utf-8")
        paths.topics.write_text(TOPICS_HEADER, encoding="utf-8")
        paths.memos.write_text(MEMOS[template], encoding="utf-8")
        (paths.footage / "여기에_세로영상을_넣으세요.txt").write_text(
            "이 묶음의 영상 배경으로 쓸 세로 영상(mp4)을 이 폴더에 넣으면 프로그램이 골라 써요.\n", encoding="utf-8")
        (paths.bgm / "여기에_배경음악을_넣으세요.txt").write_text(
            "이 묶음의 영상에 작게 깔 음악 파일(mp3, wav)을 이 폴더에 넣으면 프로그램이 골라 써요.\n", encoding="utf-8")
        load_config(paths)                      # 만든 설정 파일이 제대로 읽히는지 확인
        data["items"].append({"id": bid, "name": name, "template": template, **({"kind": kind} if kind else {}),
                              "created_at": datetime.now().astimezone().isoformat(timespec="seconds")})
        _write(root, data)
    return info(root, bid)


# ---------------------------------------------------------------------- 0.6.0 틀 바꾸기(아직 아무것도 만들지 않은 묶음)
# 화면에서 정할 수 있는 값(묶음 설정·목소리 화면)은 새 설정 파일로 옮겨 적는다
KEEP_CHANNEL = ("tagline", "host_name", "audience", "contact_label", "open_chat_name", "open_chat_url")
KEEP_SCHEDULE = ("publish_every_days", "publish_time")
KEEP_VOICE = ("provider", "windows_voice", "windows_rate", "typecast_voice_id", "typecast_model", "typecast_tempo",
              "elevenlabs_voice_id", "elevenlabs_model", "gap_seconds")


def retemplate(root: Path, bid: str, template: str, kind: Any = "") -> dict[str, Any]:
    """묶음의 틀을 바꾼다. 설정 파일은 새 틀의 기본으로 다시 쓰고, 화면에서 정한 값(채널 소개·진행자·시청자·문의처,
    올리는 간격·시각, 목소리)은 옮겨 적는다. 옛 틀의 기본값 그대로인 칸(예: 진행자 '판매원')은 새 틀의 기본값을 쓴다.
    원래 설정 파일은 config.yaml.bak-날짜시각 으로 남긴다. 회의·영상이 있는지는 부르는 쪽(스튜디오)이 먼저 본다."""
    root = Path(root)
    if legacy_first(root, bid) or (bid != FIRST and not _valid(bid)):
        raise BundleError("첫콜막콜 묶음의 틀은 바꿀 수 없어요.")
    if template not in profmod.NEW_TEMPLATES:
        raise BundleError("고를 수 없는 틀이에요.")
    kind = profmod.clean_kind(kind) if template == "custom" else ""
    if template == "custom" and not kind:
        raise BundleError("'직접 입력'은 어떤 채널인지 적어 주세요. 예: 캠핑 채널, 육아 정보 채널")
    paths = paths_for(root, bid)
    with _lock:
        old = load_config(paths)
        pro = old.get("profile") or {}
        old_t = str(pro.get("template") or registered_template(paths) or "general")
        old_d = DEFAULTS.get(old_t, DEFAULTS["general"])
        ch = old.get("channel") or {}
        name = clean_text(ch.get("name"), NAME_MAX) or profmod.by_id(template, kind)["default_name"]
        keep: list[tuple[str, str, str]] = []
        for key in KEEP_CHANNEL:
            val = ch.get(key)
            if val in (None, "") or (key in old_d and str(val) == str(old_d[key])):
                continue                                   # 옛 틀의 기본값이면 새 틀의 기본값을 쓴다
            keep.append(("channel", key, clean_text(val, 200)))
        for section, keys in (("schedule", KEEP_SCHEDULE), ("voice", KEEP_VOICE)):
            sec = old.get(section) or {}
            keep += [(section, k, clean_text(sec[k], 120)) for k in keys if k in sec and sec[k] not in (None, "")]
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(paths.config, paths.config.with_name(f"config.yaml.bak-{stamp}"))
        paths.config.write_text(_config_text(name, template, kind), encoding="utf-8")
        fresh = load_config(paths)
        for section, key, val in keep:
            if str(((fresh.get(section) or {}).get(key))) == val:
                continue                                   # 새 기본값과 같으면 그대로 둔다
            set_config_value(section, key, val, paths)
        load_config(paths)                                 # 고친 설정 파일이 제대로 읽히는지 확인
        if paths.memos.exists() and paths.memos.read_text(encoding="utf-8") == MEMOS.get(old_t):
            paths.memos.write_text(MEMOS[template], encoding="utf-8")     # 아무것도 안 적은 메모 안내만 새 틀 것으로
        data = _read(root)
        for item in data["items"]:
            if item["id"] == bid:
                item["template"] = template
                item.pop("kind", None)
                if kind:
                    item["kind"] = kind
        _write(root, data)
    return info(root, bid)
