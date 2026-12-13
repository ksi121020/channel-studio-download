"""0.6.3 회의방·편집실 대화를 '자비스'처럼(2026-12-07 대표님).

- 회의방은 대표님과 Claude 의 대화가 전부다. 확정 상자·결정 판 같은 것은 화면에 없다. 대표님이 말로 시키면 Claude 가
  답 끝에 '할 일'을 적고(<actions>[…]</actions>), 프로그램이 바로 한다:
  업로드 계획(날짜별 주제) 넣기·빼기, 확정한 편만 제작 시작, 만든 영상 고치기, 제작 멈추기·이어서, 붙인 사진 넣기,
  그림 그리기, 채널 방향 기억하기(방향서는 안 보이는 곳에서 고친다).
- 자동 제작은 회의방에서 '제작 들어가자'고 한 편만 한다(새 주제를 스스로 골라 만들지 않는다).
- 회의방·편집실 대화에 사진·영상을 붙일 수 있다. Claude 가 사진을 보고(영상은 몇 장면을 뽑아서) 말한다.
- 영상 고치기는 대화창 하나로: 말(자막)·화면·목소리·빠르기·썸네일·사진 넣기를 한 번에 알아듣고 고친다.

Studio 가 이 묶음(mixin)을 함께 물려받는다. self.state, self.jobs, self.paths, self.app() 등은 Studio 것을 쓴다.
"""
from __future__ import annotations

import base64
import difflib
import io
import json
import re
import secrets
import shutil
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .. import look as LK
from .. import media
from .. import motion
from .. import profile as profmod
from .. import qa
from .. import render2
from .. import sfx
from ..director import WEB_TEMPLATES
from . import edits as E
from . import footclip as FC
from . import meeting as M
from . import perf as perfmod
from . import production as P
from . import visual as V
from .jobs import Job
from .research import _S, _obj, _strs
from .state import APPROVED, FAILED, IDLE, READY, RUNNING, StudioError, current_stage, now_iso, read_json, write_json

REF_RE = re.compile(r"^[PM]\d{8}-\d{2}$")
CHAT_SUB = "chat"
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VID_EXT = {".mp4", ".mov", ".m4v", ".webm"}
IMG_MAX = 25 * 1024 ** 2
VID_MAX = 1024 ** 3
FILES_PER_MSG = 8
ACTIONS_RE = re.compile(r"<actions>\s*(.*?)\s*</actions>", re.S)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CHAT_KEEP = 200                  # 영상마다 남기는 고치기 대화 수

STAGE_TXT = {"plan": "기획", "script": "대본", "voice": "장면·목소리", "edit": "편집", "check": "검수", "schedule": "올리기",
             "done": "끝"}

AGENT_HOW = (
    "\n\n[회의방에서 일하는 법 — 0.6.3]\n"
    "- 회의방은 대표님과 너의 대화가 전부다. 화면에 '확정' 상자나 단추는 없다. 대표님이 말로 시키면 네가 아래 '할 일'로 바로 처리한다. "
    "할 일은 프로그램이 실제로 해 준다. 못 하는 일을 한 척하지 않는다.\n"
    "- 업로드 계획(날짜별 주제)은 화면 오른쪽에 보인다. 주제·날짜가 정해지면 plan 으로 넣고, 바뀌거나 빠지면 plan·unplan 으로 고친다.\n"
    "- 대본은 회의에서 함께 쓰고 대표님이 확정한다. 대본은 장면마다 [화면] 글자와 [말]로 쓴다.\n"
    "- 제작은 대표님이 '제작 들어가자', '이거 만들어'처럼 분명히 시킨 편만 한다(produce). 그 날짜(편)만 만든다. "
    "여러 편을 한꺼번에 만들라는 말이 없으면 한 편만.\n"
    "- 대본까지 확정한 편이 여러 개 쌓였는데 대표님이 다음 일을 묻거나 일정 이야기를 하면 '확정한 N편을 전부 제작할까요?' 하고 묻는다. "
    "'한번에 해'라고 하면 편마다 produce 를 낸다.\n"
    "- 확정하지 않은 주제·대본은 절대 만들지 않는다. 확정했는지 애매하면 묻는다.\n"
    "- 이미 만들고 있거나 다 만든 영상을 고쳐 달라고 하면 fix 로 그 영상에 넘긴다. 고칠 수 있는 것: 자막 말·화면 글자, 장면 빼기·순서 "
    "바꾸기, 장면 화면(그림·움직이는 틀), 붙인 사진·영상 넣기, 목소리 바꾸기·다시 읽기·예전 목소리로, 빠르기, 배경음악 바꾸기·빼기·크기, "
    "대표님 영상 원래 소리 크기·끄기, 효과음 크기·빼기, 자막 크기·글자색·강조색·높이, 썸네일. request 에는 대표님 말을 그대로, "
    "장면 번호·시간이 있으면 같이 적는다. 어느 영상인지 모르면 묻는다.\n"
    "- 0.7.3: '이렇게 해 줘'처럼 바람만 말한 것(더 젊은 목소리, 신나는 음악, 자막 크게 등)은 프로그램이 후보를 3개쯤 실제로 만들어 "
    "고르기 화면으로 보여 드리고, 대표님이 고르면 그때 영상을 다시 만든다. 그러니 '바꿨어요'가 아니라 '후보를 만들어 보여 드릴게요'라고 말한다.\n"
    "- 제작을 멈추라고 하면 stop, 이어서 하라고 하면 resume.\n"
    "- 대표님이 사진·영상을 붙이면 보고 말한다. 영상은 처음부터 끝까지 고루 뽑은 장면(괄호 안은 시각)으로 보고, "
    "무엇이 나오는지(동작·장소·몇 초쯤 무엇) 정확히 말한다. 장면 몇 장만 보고 짐작한 것은 짐작이라고 말한다.\n"
    "- 회의에 붙인 영상은 그 회의에서 확정한 편을 만들 때 프로그램이 말과 맞는 장면에 알아서 넣는다. 그러니 대본은 영상에 실제로 "
    "나오는 동작·장면에 맞게 쓴다. 특정 장면에 넣으라고 하면 use_file 로 넣는다(file 은 붙인 파일 이름 그대로, scene 은 1부터, "
    "영상이면 start 에 몇 초부터인지, 사진을 썸네일로 넣으면 \"thumb\": true). 영상 넣기는 그 편의 장면(연출안)이 생긴 뒤에 된다.\n"
    "- 이 채널 목소리를 아직 안 골랐으면 제작이 목소리 단계 앞에서 기다린다(지금 상황의 [목소리]를 본다). 제작을 시키거나 이어서 하라고 "
    "할 때 목소리가 없으면 그 사실을 먼저 말한다. 대표님이 이 채널 목소리를 정하거나 바꾸자고 하면 voice 를 낸다(want 에 바라는 목소리: "
    "성별·나이·말투·분위기, 한 영상만 말하면 video 도). 프로그램이 후보 3개를 실제로 읽혀 고르기 화면으로 보여 드린다. 대표님이 고르기 "
    "전에는 목소리가 정해진 게 아니다. 정하지 않은 목소리를 '○○ 목소리로 만들어요'라고 말하지 않는다.\n"
    "- 그림을 그려 보여 달라고 하면 picture.\n"
    "- 채널 방향(누구에게·무엇을·말투·올리는 주기·하지 않을 것)이 새로 정해지면 remember 를 낸다. 방향서는 안 보이는 곳에 남는다.\n"
    "- 할 일은 답 맨 끝에 한 번만 <actions>[…]</actions> 로 적는다(JSON 배열). 할 일이 없으면 적지 않는다. 이 표시는 대표님께 설명하지 않는다.\n"
    "- 할 일을 냈으면 답에서 '…를 시작할게요', '…에 넣었어요'처럼 한 줄로 말한다. 된 일은 프로그램이 답 아래에 따로 붙인다.\n"
    "- '하겠다'고 말한 일은 반드시 할 일로 낸다(0.7.2: '이어서 만들게요'라고 하고 아무것도 안 한 적이 있다). 할 일로 낼 수 없는 일이면 "
    "하겠다고 말하지 말고, 왜 못 하는지와 대신 할 수 있는 것을 말한다.\n"
    "할 일 모양(날짜는 2026-12-09 처럼, video 는 영상 목록의 번호):\n"
    '  {"do":"plan","date":"2026-12-09","title":"제목","hook":"첫 한마디","note":"메모","old_title":"바꿀 때 예전 제목"}\n'
    '  {"do":"unplan","date":"2026-12-09","title":"제목"}\n'
    '  {"do":"produce","date":"2026-12-09","title":"확정한 대본의 제목"}\n'
    '  {"do":"fix","video":"P20261207-02","request":"고칠 내용"}\n'
    '  {"do":"stop","video":"P20261207-02"}   {"do":"resume","video":"P20261207-02"}\n'
    '  {"do":"use_file","file":"chat/1207_0412_ab12cd.jpg","video":"P20261207-02","scene":3}\n'
    '  {"do":"use_file","file":"chat/1211_101500_ab12cd.mp4","video":"P20261211-01","scene":3,"start":12.5}\n'
    '  {"do":"voice","want":"밝고 친근한 20~30대 여자 목소리, 브이로그 말투"}   {"do":"voice","want":"지금보다 젊게","video":"P20261211-01"}\n'
    '  {"do":"picture","text":"그릴 그림 설명"}\n'
    '  {"do":"remember"}\n'
)

# 0.7.5: 자비스(대표님 PC의 비서)로 전해 온 말에 Claude 가 적은 할 일은 바로 하지 않고 대표님이 회의방에서 정한다
HELD_NOTE = "⏸ 자비스로 전해 온 말이라 아래 할 일은 아직 안 했어요. '이대로 하기'를 누르면 해요"
ACT_KO = {"plan": "업로드 계획에 넣기", "unplan": "계획에서 빼기", "produce": "제작 시작", "fix": "영상 고치기",
          "stop": "제작 멈추기", "resume": "제작 이어서 하기", "use_file": "붙인 파일 넣기", "voice": "목소리 후보 만들기",
          "picture": "그림 그리기", "remember": "방향서에 남기기"}


def act_line(a: dict[str, Any]) -> str:
    """할 일 하나를 대표님이 읽는 한 줄로(예: '제작 시작 · 2026-12-15 · 블랙 기사 vs 칭찬 기사')."""
    do = str(a.get("do") or "")
    what = [str(a[k])[:40] for k in ("date", "title", "video", "request", "want", "text") if a.get(k)]
    return ACT_KO.get(do, do or "할 일") + (" · " + " · ".join(what[:2]) if what else "")


# 0.7.2: 답에서 '지금 하겠다'고 한 말(할 일을 빠뜨렸는지 볼 때)
PROMISE_RE = re.compile(r"(시작할게요|시작하겠습니다|만들게요|만들겠습니다|이어서\s*만들|이어서\s*할게요|넣을게요|넣어\s*둘게요|"
                        r"고칠게요|바꿀게요|바꿔\s*둘게요|멈출게요|멈춰\s*둘게요|정할게요|정해\s*둘게요|그릴게요|계획에\s*넣)")
RECOVER_SCHEMA: dict[str, Any] = _obj({
    "actions": {"type": "array", "description": "답에서 지금 바로 하겠다고 한 일. 없으면 빈 목록",
                "items": _obj({"do": _S, "video": _S, "date": _S, "title": _S, "request": _S, "file": _S,
                               "scene": {"type": "integer"}, "start": {"type": "number"}, "want": _S, "text": _S,
                               "hook": _S, "note": _S, "old_title": _S})},
})
VID_FRAMES = (0.05, 0.23, 0.41, 0.59, 0.77, 0.95)       # 0.7.2 붙인 영상에서 뽑는 장면(처음부터 끝까지 고루 6장)
VOICE_WAIT = ("⚠ 이 채널 목소리를 아직 안 골라서 영상이 목소리 단계 앞에서 기다려요. '밝은 여자 목소리로 해'처럼 말씀해 주시면 "
              "후보 3개를 들려 드려요. 고르시면 바로 이어서 만들어요")

# ---------------------------------------------------------------------- 0.6.4 회의방을 더 똑똑하게
MEETING_CHARS = 150_000         # 회의방이 기억하는 대화 길이(글자). 예전엔 최근 40마디만 봤다
MEETING_PICS = 3                # 사진을 다시 보여 주는 최근 말 수
MEETING_SEARCHES = 8            # 한 번 답할 때 웹 검색 한도(예전 2번)
MEETING_FETCHES = 5             # 대화에 나온 링크를 직접 열어 읽는 한도
EFFORTS = {"medium": "보통", "high": "깊게", "xhigh": "아주 깊게", "max": "최고"}
DEFAULT_EFFORT = "high"         # 예전엔 '보통'(medium)이었다. Opus 5.5 의 기본값도 '보통'이다
TOOL_KO = {"read_video": "영상 대본", "channel_stats": "채널 성적", "read_meeting": "지난 회의",
           "web_search": "검색", "web_fetch": "링크 읽기"}

MEETING_TOOLS: list[dict[str, Any]] = [
    {"name": "read_video",
     "description": "이 채널 영상 하나의 자세한 내용을 본다: 지금 단계, 올릴 날, 회의에서 확정한 대본, 실제 대본(장면마다 화면 글자와 말), "
                    "설명란, 편집실에서 고친 이야기, 올린 뒤 성적. 영상 이야기를 하거나 고치기 전에 먼저 본다.",
     "input_schema": {"type": "object", "properties": {
         "video": {"type": "string", "description": "영상 번호(P20261207-02), 또는 영상 제목이나 올릴 날짜(2026-12-09)"}},
         "required": ["video"]}},
    {"name": "channel_stats",
     "description": "이 채널의 유튜브 성적(구독자·총 조회수·최근 28일 조회·시청 시간·구독 늘고 준 수)과 최근 영상 50개의 "
                    "조회·좋아요·댓글·길이, 인스타·페북·블로그에 올라간 상태를 본다. 성적을 근거로 말하거나 다음 주제를 고를 때 먼저 본다.",
     "input_schema": {"type": "object", "properties": {}, "required": []}},
    {"name": "read_meeting",
     "description": "이 채널의 다른 회의(지난 회의)나 지금 회의의 오래된 앞부분에서 오간 말을 읽는다. "
                    "회의 번호를 모르면 빈 글로 부르면 회의 목록을 준다.",
     "input_schema": {"type": "object", "properties": {
         "meeting": {"type": "string", "description": "회의 번호(M20261207-01). 목록만 보려면 빈 글"},
         "find": {"type": "string", "description": "찾을 말(있으면 그 말이 나온 곳 앞뒤만 준다)"}},
         "required": ["meeting"]}},
]


def effort_of(settings: dict[str, Any]) -> str:
    v = str((settings or {}).get("meeting_effort") or "")
    return v if v in EFFORTS else DEFAULT_EFFORT


def looked_line(looked: list[str]) -> str:
    """답 아래 작은 글씨: '찾아본 것: 영상 대본 2번 · 검색 3번'."""
    counts: dict[str, int] = {}
    for x in looked:
        name = TOOL_KO.get(str(x), "")
        if name:
            counts[name] = counts.get(name, 0) + 1
    return " · ".join(f"{k} {v}번" for k, v in counts.items())


def _num(n: Any) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "-"


PICK_KINDS = ["voice", "music", "music_level", "orig_level", "sfx_level", "caption", "scene"]
FIX_SCHEMA: dict[str, Any] = _obj({
    "note": {"type": "string", "description": "대표님께 따로 드릴 말: 물어볼 것 하나, 또는 못 하는 까닭·주의. 한 일·할 일은 쓰지 "
                                              "않는다(프로그램이 실제로 한 일을 따로 적는다). 없으면 빈 글자"},
    "ask": {"type": "boolean", "description": "뜻이 분명하지 않아 아무것도 고치지 않고 note 에 질문만 할 때 true"},
    "lines": {"type": "array", "description": "말(자막)·화면 글자를 바꿀 장면. 바꾸지 않는 칸은 빈 글자",
              "items": _obj({"scene": {"type": "integer"}, "say": _S, "show": _S})},
    "scenes": {"type": "array", "description": "화면(연출)을 정확히 말씀하신 대로 바꿀 장면. 바꾸지 않는 칸은 빈 글자·빈 목록",
               "items": _obj({"scene": {"type": "integer"}, "visual": _S, "motion": _S, "title": _S, "items": _strs(),
                              "number": _S, "camera": _S, "image_prompt": _S})},
    "files": {"type": "array", "description": "붙인 사진·영상을 넣을 곳. scene 은 장면 번호(1부터), 사진을 썸네일로 넣으면 0. "
                                             "영상이면 start 에 몇 초부터 틀지(사진이면 0)",
              "items": _obj({"file": _S, "scene": {"type": "integer"}, "start": {"type": "number"}})},
    "drop": {"type": "array", "items": {"type": "integer"}, "description": "뺄 장면 번호(1부터). 없으면 빈 목록"},
    "order": {"type": "array", "items": {"type": "integer"},
              "description": "장면 순서를 바꿀 때만: 남는 장면 번호를 새 차례대로 빠짐없이 모두(예: 5장면에서 2번과 3번을 바꾸면 "
                             "[1,3,2,4,5], 3번을 맨 앞으로면 [3,1,2,4,5]). 순서를 안 바꾸면 빈 목록"},
    "voice_redo": {"type": "boolean", "description": "같은 목소리로 다시 읽기만 할 때(발음이 뭉개졌다·끊겼다). 목소리(사람)는 그대로다"},
    "voice_back": {"type": "boolean", "description": "'아까 목소리로·예전 목소리로 돌려 줘'처럼 바로 전에 쓰던 목소리로 되돌릴 때"},
    "speed": {"type": "number", "description": "읽는 빠르기를 정확한 값으로 바꿀 때 새 값(0.8~1.4). 그대로면 0"},
    "thumb_text": {"type": "string",
                   "description": "썸네일을 바꾸거나 새로 만들어 달라고 했을 때(글·그림·배경·디자인·'다른 걸로' 모두) 바라는 점을 "
                                  "대표님 말 그대로 짧게. 바라는 점 없이 '썸네일 다른 거 만들어 봐'면 '지금과 다른 새 썸네일'. "
                                  "썸네일 이야기가 없으면 빈 글자"},
    "music": {"type": "string", "enum": ["", "off", "on"], "description": "배경음악을 빼라(off)·다시 넣어라(on). 그대로면 빈 글자"},
    "music_track": {"type": "string", "description": "대표님이 곡을 정확히 골라 말했을 때 그 곡의 파일 이름(곡 목록 그대로). 아니면 빈 글자"},
    "orig": {"type": "string", "enum": ["", "off", "on"],
             "description": "대표님이 찍은 영상의 원래 소리를 끄라(off)·다시 켜라(on). 그대로면 빈 글자"},
    "sfx": {"type": "string", "enum": ["", "off", "on"], "description": "효과음을 빼라(off)·다시 넣어라(on). 그대로면 빈 글자"},
    "caption": _obj({"color": {"type": "string", "description": "자막 글자색을 정확히 말했을 때 #RRGGBB(예: 노란색 #FFD400). 아니면 빈 글자"},
                     "hl": {"type": "string", "description": "강조 글자색을 정확히 말했을 때 #RRGGBB. 아니면 빈 글자"}}),
    "picks": {"type": "array",
              "description": "대표님이 '이렇게 해 줘'라고 바람만 말해서 프로그램이 후보를 몇 개 만들어 보여 드리고 대표님이 골라야 하는 것. "
                             "목소리 바꾸기·배경음악 바꾸기·소리 크기·자막 크기·색·높이·한 장면 화면 바꾸기",
              "items": _obj({"kind": {"type": "string", "enum": PICK_KINDS},
                             "want": {"type": "string", "description": "바라는 점을 대표님 말 그대로 짧게"},
                             "scene": {"type": "integer", "description": "장면 번호(1부터). 영상 전체면 0"},
                             "dir": {"type": "string", "enum": ["", "up", "down"],
                                     "description": "크게·높게·위로·젊게는 up, 작게·낮게·아래로·성숙하게는 down, 상관없으면 빈 글자"},
                             "aspect": {"type": "string", "enum": ["", "size", "color", "place"],
                                        "description": "자막이면 크기(size)·색(color)·높이(place). 자막이 아니면 빈 글자"}})},
    "keep": {"type": "boolean", "description": "대표님이 '앞으로도·계속·항상·다음 영상도'라고 해서 자막·소리 모양을 채널 기본값으로도 정할 때"},
    "cant": {"type": "array", "items": _S, "description": "말씀하신 것 가운데 이 프로그램이 못 하는 것(짧게). 없으면 빈 목록"},
})

FIX_HOW = (
    "너는 영상 편집 담당이다. 대표님이 이 영상을 어떻게 고칠지 말씀하신다. 말씀을 아래 틀로 옮긴다. 프로그램이 그대로 실행하고, "
    "실제로 한 일은 프로그램이 대표님께 따로 알린다. 그러니 너는 할 수 있는 일을 빠짐없이 틀에 적고, 할 수 없는 일은 cant 에 적는다.\n"
    "- 말씀하지 않은 곳은 건드리지 않는다. 장면 번호는 1부터, 지금 장면 번호 그대로.\n"
    "- 고를 게 없는 일(답이 하나)은 바로 하는 칸에: 자막 말 바꾸기(lines: 그 장면의 새 말 전체를 say 에. 화면 글자만이면 show), "
    "장면 빼기(drop), 순서 바꾸기(order), 정확히 말한 화면(scenes), 붙인 사진·영상 넣기(files), 배경음악 빼기·넣기(music), "
    "곡 이름을 정확히 고른 배경음악(music_track), 원래 소리 끄기·켜기(orig), 효과음 빼기·넣기(sfx), 정확히 말한 자막 색(caption), "
    "정확한 빠르기 값(speed), 예전 목소리로 되돌리기(voice_back), 같은 목소리로 다시 읽기(voice_redo).\n"
    "- 고를 게 있는 일(바람만 말함)은 picks 에: 목소리를 바꾸자(더 젊게·남자 목소리로·차분하게 → voice, dir 는 높낮이), "
    "배경음악을 바꾸자(신나는 걸로·다른 곡 → music), 배경음악·원래 소리·효과음을 크게·작게(music_level·orig_level·sfx_level, "
    "dir), 자막을 크게·작게·눈에 띄게·위로(caption, aspect·dir), 한 장면 화면을 바꾸자(더 눈에 띄게·다른 그림으로 → scene, "
    "scene 번호). 프로그램이 후보를 3개쯤 실제로 만들어 대표님께 들려 드리고 보여 드린다. 대표님이 고르면 그때 영상을 다시 만든다.\n"
    "- 썸네일을 바꾸자·새로·다른 걸로 만들어 보자(글·그림·배경·디자인 무엇이든)는 thumb_text 에 바라는 점을 대표님 말 그대로 "
    "짧게(바라는 점 없이 '다른 거'면 '지금과 다른 새 썸네일'). 프로그램이 새 썸네일 후보를 3장쯤 실제로 만들어 보여 드리고, "
    "대표님이 고르면 그걸로 바꾼다. 썸네일 만들기·바꾸기는 cant 가 아니다. 붙인 사진을 썸네일로 넣으라고 하면 thumb_text 가 "
    "아니라 files(scene 0).\n"
    "- 목소리를 '더 젊게·밝게·남자로'처럼 바꾸자는 말은 voice_redo 가 아니다(voice_redo 는 같은 사람 목소리로 다시 읽을 뿐이라 "
    "젊어지지 않는다). 반드시 picks 의 voice 로.\n"
    "- 순서를 바꾸면 order 에 남는 장면을 빠짐없이 모두 적는다. 장면을 빼면서 순서도 바꾸면 drop 과 order 를 같이(order 에는 뺀 장면을 안 쓴다).\n"
    "- 화면(연출)을 정확히 말하면 scenes 에. visual 은 image(사진·그림)나 motion(움직이는 틀). motion 은 다음 가운데 하나: {templates}. "
    "camera 는 {cameras}. 화면 글자에서 강조할 말은 *별표*로. 새 AI 그림이 필요하면 visual=image 와 image_prompt(영어, 글자 없는 실사 사진).\n"
    "- 대표님이 붙인 사진을 장면이나 썸네일에 넣으라고 하면 files 에 파일 이름 그대로(썸네일은 scene 0). 붙인 영상을 장면에 넣으라고 "
    "하면 영상 파일 이름과 장면 번호, start(몇 초부터). 이미 대표님 영상이 들어간 장면에서 다른 구간을 보여 달라고 하면 그 영상 파일과 새 start.\n"
    "- 대표님이 '앞으로도·계속·다음 영상도'라고 하면 keep=true.\n"
    "- 이 프로그램이 못 하는 일(예: 자막 글꼴 바꾸기, 영상 속 사람 지우기, 화면 확대·자르기, 다른 사람 영상 편집)은 하는 척하지 말고 "
    "cant 에 짧게 적는다.\n"
    "- 뜻이 분명하지 않으면 아무것도 고치지 말고 ask=true 와 note 에 질문 하나.\n"
    "- note 는 해요체로 짧게. 한 일·할 일은 쓰지 않는다. 법·규정을 이유로 막지 않는다.\n"
)


def split_actions(text: str) -> tuple[str, list[dict[str, Any]]]:
    """답에서 <actions>[…]</actions> 를 떼어 내 (보여 줄 글, 할 일 목록)."""
    acts: list[dict[str, Any]] = []
    for raw in ACTIONS_RE.findall(text or ""):
        raw = raw.strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, dict):
            data = [data]
        if isinstance(data, list):
            acts += [a for a in data if isinstance(a, dict) and isinstance(a.get("do"), str)]
    clean = ACTIONS_RE.sub("", text or "").strip()
    return clean, acts[:12]


def _img_block(path: Path, side: int = 1400) -> dict[str, Any] | None:
    try:
        from PIL import Image

        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((side, side))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
        return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.b64encode(buf.getvalue()).decode("ascii")}}
    except Exception:
        return None


def _md(day: str) -> str:
    try:
        d = date.fromisoformat(day)
    except (TypeError, ValueError):
        return day or ""
    return f"{d.month}/{d.day}({'월화수목금토일'[d.weekday()]})"


def _norm(t: Any) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", str(t or "")).lower()


class JarvisMixin:
    # ================================================================== 붙인 파일(사진·영상)
    def chat_target(self, ref: str, name: str) -> Path:
        """대화에 붙인 파일을 둘 자리(output/{회의·영상 번호}/chat/)."""
        if not REF_RE.fullmatch(ref or ""):
            raise StudioError("어느 대화에 붙일지 모르겠어요.")
        if ref.startswith("M") and not self.state.meeting(ref):  # type: ignore[attr-defined]
            raise StudioError("회의를 찾지 못했어요.")
        if ref.startswith("P") and not self.state.project(ref):  # type: ignore[attr-defined]
            raise StudioError("영상 카드를 찾지 못했어요.")
        ext = Path(name or "").suffix.lower()
        if ext not in IMG_EXT | VID_EXT:
            raise StudioError("사진(jpg·png·webp)이나 영상(mp4·mov·webm)만 붙일 수 있어요.")
        folder = self.paths.output / ref / CHAT_SUB  # type: ignore[attr-defined]
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{datetime.now():%m%d_%H%M%S}_{secrets.token_hex(3)}{'.jpg' if ext == '.jpeg' else ext}"

    @staticmethod
    def chat_limit(name: str) -> int:
        return IMG_MAX if Path(name or "").suffix.lower() in IMG_EXT else VID_MAX

    def chat_received(self, ref: str, target: Path, original: str) -> dict[str, Any]:
        """받은 파일 정보. 영상은 처음부터 끝까지 고루 6장면을 사진으로 뽑아 둔다(Claude 가 영상을 볼 수 있게).

        0.7.2 보완(2026-12-11 쭉쭉언니): 길이를 ffprobe 로 재서 대표님 PC(ffprobe 없음)에서는 늘 0초로 읽혔고, 세 장면이 모두
        첫 장면이었다. 그래서 회의방이 '영상이 0초라 제대로 안 올라왔다'고 잘못 말하고, 첫 장면만 보고 동작을 잘못 짚었다."""
        kind = "image" if target.suffix.lower() in IMG_EXT else "video"
        info: dict[str, Any] = {"file": f"{CHAT_SUB}/{target.name}", "kind": kind,
                                "name": Path(original or target.name).name[:80], "bytes": target.stat().st_size}
        if kind == "video":
            meta = video_meta(target)
            info["seconds"] = meta["seconds"]
            info["frames"] = list(meta["frames"])
            info["times"] = list(meta["times"])
        return info

    def _clean_files(self, ref: str, files: Any) -> list[dict[str, Any]]:
        """화면이 보낸 붙인 파일 목록을 확인한다(이 대화 폴더에 실제로 있는 것만)."""
        out = []
        base = self.paths.output / ref  # type: ignore[attr-defined]
        for f in (files if isinstance(files, list) else [])[:FILES_PER_MSG]:
            if not isinstance(f, dict):
                continue
            name = str(f.get("file") or "")
            if not re.fullmatch(rf"{CHAT_SUB}/[0-9A-Za-z_\-]+\.[a-z0-9]+", name) or not (base / name).is_file():
                continue
            item = {"file": name, "kind": "video" if Path(name).suffix.lower() in VID_EXT else "image",
                    "name": str(f.get("name") or Path(name).name)[:80]}
            fr = [x for x in (f.get("frames") or []) if isinstance(x, str) and re.fullmatch(rf"{CHAT_SUB}/[0-9A-Za-z_\-]+\.jpg", x)
                  and (base / x).is_file()]
            if fr:
                item["frames"] = fr[:len(VID_FRAMES)]
            if isinstance(f.get("times"), list):
                try:
                    item["times"] = [round(float(t), 1) for t in f["times"]][:len(VID_FRAMES)]
                except (TypeError, ValueError):
                    pass
            if f.get("seconds"):
                try:
                    item["seconds"] = float(f["seconds"])
                except (TypeError, ValueError):
                    pass
            out.append(item)
        return out

    def _file_blocks(self, ref: str, files: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """붙인 파일을 Claude 가 볼 수 있게(사진은 그대로, 영상은 뽑아 둔 장면 사진)."""
        base = self.paths.output / ref  # type: ignore[attr-defined]
        out: list[dict[str, Any]] = []
        for f in files[:FILES_PER_MSG]:
            if f.get("kind") == "image":
                b = _img_block(base / f["file"])
                if b:
                    out += [{"type": "text", "text": f"[붙인 사진 {f['file']} ({f.get('name', '')})]"}, b]
            else:
                # 0.7.2: 예전에 0초로 읽혀 첫 장면만 세 장 뽑힌 영상도 여기서 다시 읽는다(한 번 읽으면 옆 파일에 남는다)
                meta = {"seconds": float(f.get("seconds") or 0), "frames": list(f.get("frames") or []),
                        "times": list(f.get("times") or []), "w": 0, "h": 0}
                try:
                    if (base / f["file"]).is_file():
                        meta = video_meta(base / f["file"])
                except Exception:
                    pass
                times = list(meta.get("times") or [])
                shots: list[dict[str, Any]] = []
                for k, x in enumerate((meta.get("frames") or [])[:len(VID_FRAMES)]):
                    b = _img_block(base / x, 720)
                    if b:
                        if k < len(times):
                            shots.append({"type": "text", "text": f"({_clock(times[k])})"})
                        shots.append(b)
                w, h = int(meta.get("w") or 0), int(meta.get("h") or 0)
                size = f", {'가로' if w >= h else '세로'} {w}×{h}" if w and h else ""
                out.append({"type": "text", "text": f"[붙인 영상 {f['file']} ({f.get('name', '')}, "
                                                    f"{float(meta.get('seconds') or 0):.0f}초{size}) — 처음부터 끝까지 고루 뽑은 장면"
                                                    f" {len([s for s in shots if s.get('type') == 'image'])}장(괄호 안은 시각)]"})
                out += shots
        return out

    def _chat_messages(self, ref: str, msgs: list[dict[str, Any]], opener: str, limit: int = 40,
                       pictures: int = 2, budget: int = 0) -> list[dict[str, Any]]:
        """대화를 API 모양으로(첫 말은 user, 번갈아). 사진은 최근 pictures 개 말에 붙은 것만 보여 준다.

        budget(0.6.4 회의방): 0보다 크면 마디 수(limit) 대신 글자 수로 자른다. 끝에서부터 budget 글자까지 담는다
        (긴 회의에서도 앞에서 정한 것을 잊지 않게. 그보다 앞은 read_meeting 으로 찾아볼 수 있다)."""
        talk = [m for m in msgs if m.get("role") in ("user", "assistant") and (m.get("text") or m.get("files"))]
        if budget > 0:
            rows: list[dict[str, Any]] = []
            used = 0
            for m in reversed(talk):
                size = len(str(m.get("text") or "")) + 40
                if rows and used + size > budget:
                    break
                rows.append(m)
                used += size
            rows.reverse()
        else:
            rows = talk[-limit:]
        with_pics = {id(m) for m in [m for m in rows if m.get("role") == "user" and m.get("files")][-pictures:]}
        out: list[dict[str, Any]] = [{"role": "user", "content": [{"type": "text", "text": opener}]}]
        for m in rows:
            role = m["role"]
            text = str(m.get("text") or "")
            files = m.get("files") or []
            if files:
                # 0.6.3 보완: 원래 이름이 없으면 '=chat/…'처럼 보여서 모델이 '='까지 파일 이름으로 옮겨 적었다
                text += ("\n" if text else "") + "(붙인 파일: " + ", ".join(
                    f"{f['name']}={f['file']}" if f.get("name") else str(f["file"]) for f in files) + ")"
            blocks: list[dict[str, Any]] = [{"type": "text", "text": text or "(사진)"}]
            if role == "user" and id(m) in with_pics:
                blocks += self._file_blocks(ref, files)
            if out[-1]["role"] == role:
                out[-1]["content"] += blocks
            else:
                out.append({"role": role, "content": blocks})
        if out[-1]["role"] != "user":
            out.append({"role": "user", "content": [{"type": "text", "text": "(이어서 말씀해 주세요.)"}]})
        return out

    # ================================================================== 업로드 계획(오른쪽 칸)
    def _plan_load(self) -> dict[str, Any]:
        d = read_json(self._roadmap_path())  # type: ignore[attr-defined]
        if not isinstance(d, dict):
            d = {}
        d.setdefault("short", [])
        return d

    def _plan_save(self, d: dict[str, Any]) -> None:
        d["short"] = sorted([x for x in d.get("short") or [] if isinstance(x, dict) and DATE_RE.match(str(x.get("date") or ""))],
                            key=lambda x: (x["date"], str(x.get("at") or "")))
        write_json(self._roadmap_path(), d)  # type: ignore[attr-defined]
        self.state.rev += 1  # type: ignore[attr-defined]

    def calendar(self) -> dict[str, Any]:
        """오른쪽 '업로드 계획': 날짜별 주제와 그 영상이 지금 어디까지 왔는지."""
        today = date.today()
        since = (today - timedelta(days=14)).isoformat()
        d = self._plan_load()
        projects = self.state.projects(include_archived=False)  # type: ignore[attr-defined]
        by_id = {p["id"]: p for p in projects}
        by_title = {_norm((p.get("script") or {}).get("title") or p.get("title")): p for p in projects}
        by_title.update({_norm(p.get("title")): p for p in projects})
        used: set[str] = set()
        rows: list[dict[str, Any]] = []
        for it in d["short"]:
            if str(it.get("date") or "") < since:
                continue
            p = by_id.get(str(it.get("pid") or "")) or by_title.get(_norm(it.get("title")))
            if p:
                used.add(p["id"])
            rows.append(self._cal_row(it.get("date", ""), str(it.get("title") or ""), p, str(it.get("hook") or ""),
                                      str(it.get("note") or "")))
        for p in projects:                    # 계획에 없는 영상도 올릴 날이 정해져 있으면 보여 준다
            if p["id"] in used:
                continue
            up = (p.get("upload") or {}).get("publish_at") or ""
            day = str(p.get("plan_date") or up[:10] or "")
            if not DATE_RE.match(day) or day < since:
                continue
            rows.append(self._cal_row(day, (p.get("script") or {}).get("title") or p["title"], p, "", ""))
        rows.sort(key=lambda r: (r["date"], r["title"]))
        sched = (self._cfg(quiet=True).get("schedule") or {})  # type: ignore[attr-defined]
        return {"items": rows, "today": today.isoformat(), "time": str(sched.get("publish_time") or "19:00")}

    @staticmethod
    def _cal_row(day: str, title: str, p: dict[str, Any] | None, hook: str, note: str) -> dict[str, Any]:
        row = {"date": day, "title": title, "hook": hook, "note": note, "pid": "", "state": "plan", "label": "계획"}
        if not p:
            return row
        st = current_stage(p)
        up = p.get("upload") or {}
        row["pid"] = p["id"]
        if up.get("youtube_id") or up.get("skipped"):
            row.update(state="done", label="예약됨" if up.get("publish_at", "") > now_iso() else "올림")
        elif st == "check" and p["stages"]["check"]["state"] == READY:
            row.update(state="check", label="검수 기다림")
        elif st in ("schedule", "done"):
            row.update(state="check", label="올리기 차례")
        elif (p.get("auto") or {}).get("hold"):
            row.update(state="hold", label="멈춤")
        else:
            row.update(state="make", label=f"제작 중 · {STAGE_TXT.get(st, st)}")
        return row

    def _plan_put(self, mid: str, a: dict[str, Any]) -> str:
        day, title = str(a.get("date") or ""), " ".join(str(a.get("title") or "").split())[:120]
        if not DATE_RE.match(day) or not title:
            return ""
        try:
            date.fromisoformat(day)
        except ValueError:
            return ""
        d = self._plan_load()
        old = _norm(a.get("old_title") or "")
        hit = None
        for it in d["short"]:
            if old and _norm(it.get("title")) == old:
                hit = it
                break
            if it.get("date") == day and _norm(it.get("title")) == _norm(title):
                hit = it
                break
        moved = hit is not None and hit.get("date") != day
        if hit is None:
            hit = {"format": "qa", "pillar": "", "why": ""}
            d["short"].append(hit)
        hit.update(date=day, title=title, mid=mid, at=now_iso())
        for key in ("hook", "note"):
            if str(a.get(key) or "").strip():
                hit[key] = " ".join(str(a[key]).split())[:300]
        if hit.get("pid"):                    # 이미 만드는 영상이면 올릴 날도 같이 바꾼다
            self.state.update_project(hit["pid"], lambda p: p.__setitem__("plan_date", day))  # type: ignore[attr-defined]
        self._plan_save(d)
        return f"📅 {_md(day)} '{title}' {'날짜를 옮겼어요' if moved else '계획에 넣었어요'}"

    def _plan_drop(self, a: dict[str, Any]) -> str:
        day, title = str(a.get("date") or ""), _norm(a.get("title") or "")
        d = self._plan_load()
        keep, gone = [], []
        for it in d["short"]:
            same = (not day or it.get("date") == day) and (not title or _norm(it.get("title")) == title)
            if same and (day or title) and not it.get("pid"):
                gone.append(it)
            else:
                keep.append(it)
        if not gone:
            return ""
        d["short"] = keep
        self._plan_save(d)
        return "🗑 " + ", ".join(f"{_md(x['date'])} '{x.get('title', '')}'" for x in gone) + " 계획에서 뺐어요"

    # ================================================================== 회의방 답(자비스)
    def _voice_state(self) -> tuple[bool, str]:
        """이 묶음 목소리를 골랐는지와 그 이름(0.7.2: 회의방이 '목소리 단계 앞에서 기다림'을 알고 말하게)."""
        if not self.auto_allowed():  # type: ignore[attr-defined]
            return True, "설정 화면에서 정한 목소리"     # 첫 묶음(예약 작업으로 만드는 곳)은 목소리를 설정 화면에서 정한다
        a = (self.state.settings().get("auto") or {})  # type: ignore[attr-defined]
        return bool(a.get("voice_ok")), str(a.get("voice") or "")

    def _wait_reason(self, p: dict[str, Any], voice_ok: bool) -> str:
        """영상 카드가 왜 안 움직이는지(짧게). 움직이는 중이거나 까닭이 없으면 빈 글."""
        st = current_stage(p)
        a = p.get("auto") or {}
        if st in ("check", "schedule", "done") or self.jobs.pending(ref=p["id"]):  # type: ignore[attr-defined]
            return ""
        if a.get("hold"):
            return "멈춤: " + str(a.get("hold"))[:60]
        state = p["stages"][st]["state"]
        if state == FAILED:
            return "실패: " + str(p["stages"][st].get("error") or "")[:80]
        if a.get("on") and st == "voice" and state == IDLE and not voice_ok:
            return "목소리를 안 골라서 목소리 단계 앞에서 기다림"
        if not a.get("on") and state == IDLE:
            return "자동 제작에 안 들어가 있음"
        return ""

    def _videos_text(self) -> str:
        rows = []
        voice_ok, _ = self._voice_state()
        for p in self.state.projects(include_archived=False):  # type: ignore[attr-defined]
            st = current_stage(p)
            up = p.get("upload") or {}
            when = (up.get("publish_at") or "")[:16].replace("T", " ") or str(p.get("plan_date") or "")
            why = self._wait_reason(p, voice_ok)
            state = ("올림/예약" if up.get("youtube_id") else
                     "검수 기다림" if st == "check" and p["stages"]["check"]["state"] == READY else
                     f"{STAGE_TXT.get(st, st)} 단계" + (f" ({why})" if why else ""))
            rows.append(f"- {p['id']} · {(p.get('script') or {}).get('title') or p['title']} · {state}"
                        + (f" · 올릴 날 {when}" if when else "") + (" · 목소리·영상 있음" if p.get("video") else ""))
        return "\n".join(rows) or "(아직 없음)"

    def _calendar_text(self) -> str:
        cal = self.calendar()
        rows = [f"- {r['date']} · {r['title']} · {r['label']}" + (f" · {r['pid']}" if r['pid'] else "")
                + (f" · 첫 한마디: {r['hook']}" if r['hook'] else "") for r in cal["items"]]
        return "\n".join(rows) or "(아직 없음)"

    def meeting_answer(self, app: Any, mid: str, info: dict[str, Any]) -> dict[str, Any]:
        """회의방에서 대표님 말에 답한다. 답 끝의 할 일은 떼어서 돌려준다.

        0.6.4(대표님: "회의방이 너보다 좀 멍청한 거 같아"):
        - 생각 깊이를 '보통'에서 '깊게'로 올리고 회의방에서 고를 수 있게 했다(보통·깊게·아주 깊게·최고).
        - 최근 40마디 대신 대화 15만 자까지 기억한다. 그보다 앞과 다른 회의는 read_meeting 으로 찾아본다.
        - 답하기 전에 영상 대본(read_video)·채널 성적(channel_stats)·지난 회의(read_meeting)를 직접 찾아보고,
          웹 검색 8번·붙인 링크 읽기 5번까지 쓸 수 있다(예전엔 검색 2번).
        - 지시문(바뀌지 않는 부분)과 지난 대화는 캐시에 두어 다시 읽는 값을 줄인다.
          그날그날 바뀌는 것(오늘 날짜·방향서·업로드 계획·영상 목록)은 대표님 말 바로 앞에 붙인다."""
        m = self.state.meeting(mid) or {}  # type: ignore[attr-defined]
        brain = app.brain
        prof = profmod.of_brain(brain)
        channel = profmod.channel_name(brain, prof)
        report = M.report_text(self.state.report(m.get("report_id", "")))  # type: ignore[attr-defined]
        system = [
            {"type": "text", "text": M.jarvis_system(prof, channel) + AGENT_HOW, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "[이 회의 책상 위의 보고서]\n" + report, "cache_control": {"type": "ephemeral"}},
        ]
        msgs = self._chat_messages(mid, m.get("messages") or [], "(회의를 시작합니다.)",
                                   pictures=MEETING_PICS, budget=MEETING_CHARS)
        last = msgs[-1]
        last["content"] = [{"type": "text", "text": self._meeting_context(brain, prof, mid)}] + list(last["content"])
        effort = effort_of(self.state.settings())  # type: ignore[attr-defined]
        out = brain.ask_text(system, msgs, effort=effort, search_uses=MEETING_SEARCHES, fetch_uses=MEETING_FETCHES,
                             think=True, info=info, tools_extra=MEETING_TOOLS,
                             on_tool=lambda name, inp: self._meeting_tool(mid, name, inp), cache=True)
        text, acts = split_actions(out["text"])
        if not acts and PROMISE_RE.search(text or ""):
            # 0.7.2(2026-12-11): '멈춘 데부터 이어서 만들게요'라고 답하고 할 일을 안 적어서 아무것도 안 됐다.
            # 하겠다는 말이 있는데 할 일이 없으면 한 번 더 물어 할 일을 받아 낸다(대표님 답을 기다리는 일은 빼고)
            try:
                acts = self._recover_actions(brain, text)
            except Exception:
                acts = []
        return {"text": text or "알겠어요.", "actions": acts, "citations": out.get("citations") or [],
                "looked": list(out.get("looked") or []), "effort": effort}

    def _recover_actions(self, brain: Any, text: str) -> list[dict[str, Any]]:
        system = ("너는 회의방 비서다. 아래 글은 방금 대표님께 한 답이다. 이 답에서 '지금 바로 하겠다'고 한 일이 있으면 할 일 목록으로 "
                  "적는다. '확정하시면 …', '말씀해 주시면 …'처럼 대표님 답을 기다리는 일, 이미 끝난 일, 할 일 모양에 없는 일은 적지 않는다. "
                  "그런 일이 없으면 빈 목록. 쓰지 않는 칸은 빈 글이나 0으로 둔다.\n" + AGENT_HOW
                  + "\n[영상 목록]\n" + self._videos_text())
        out = brain.ask_json(system, text, RECOVER_SCHEMA, effort="low")
        known = ("plan", "unplan", "produce", "fix", "stop", "resume", "use_file", "voice", "picture", "remember")
        acts: list[dict[str, Any]] = []
        for a in out.get("actions") or []:
            do = str(a.get("do") or "")
            if do not in known:
                continue
            clean = {k: v for k, v in a.items() if k != "do" and v not in ("", None) and not (k in ("scene", "start") and not v)}
            acts.append({"do": do, **clean})
        return acts[:6]

    def _meeting_context(self, brain: Any, prof: dict[str, Any], mid: str) -> str:
        """대표님 말 바로 앞에 붙이는 '지금 상황'(그날그날 바뀌는 것). 대표님이 한 말이 아니라 프로그램이 붙인 자료다."""
        direction = self.state.direction()  # type: ignore[attr-defined]
        status = "확정됨" if direction.get("confirmed") else "아직 초안"
        now = datetime.now()
        others = [x for x in self.state.meetings() if x.get("id") != mid][:8]  # type: ignore[attr-defined]
        perf = self._perf_brief()
        voice_ok, voice = self._voice_state()
        voice_line = (f"정함: {voice}" if voice_ok else
                      "아직 안 정함 — 영상 제작이 목소리 단계 앞에서 기다려요. 대표님이 원하는 목소리를 말하면 voice 로 정한다")
        return (
            "[지금 상황 — 대표님 말이 아니라 프로그램이 붙인 자료예요]\n"
            f"오늘: {now:%Y-%m-%d %H:%M} ({'월화수목금토일'[now.weekday()]}요일)\n{brain.channel_brief()}\n"
            f"[목소리] {voice_line}\n\n"
            f"[지금 방향서({status}) — 화면에는 안 보인다]\n"
            + (M.direction_text(direction.get("body"), prof.get("direction_labels")) or "(비어 있음)")
            + f"\n\n[업로드 계획 — 화면 오른쪽]\n{self._calendar_text()}"
            + f"\n\n[영상 목록]\n{self._videos_text()}"
            + (f"\n\n[채널 성적 한눈에 — 자세한 건 channel_stats]\n{perf}" if perf else "")
            + ("\n\n[이 채널의 다른 회의 — 읽으려면 read_meeting]\n"
               + "\n".join(f"- {x['id']} · {str(x.get('created_at', ''))[:10]} · {x.get('count', 0)}마디 · {x.get('first', '')}"
                           for x in others) if others else "")
            + "\n\n[대표님 말]"
        )

    def _perf_brief(self) -> str:
        """채널 성적 세 줄(가져온 적이 없으면 빈 글)."""
        data = self.state.performance() or {}  # type: ignore[attr-defined]
        ch = data.get("channel") or {}
        if not ch:
            return ""
        lines = [f"{str(data.get('at', ''))[:16].replace('T', ' ')} 기준 · 구독자 {_num(ch.get('subs'))}명 · "
                 f"총 조회 {_num(ch.get('views'))}회 · 영상 {_num(ch.get('videos'))}개"]
        l28 = ch.get("last28") or {}
        if l28:
            lines.append(f"최근 28일: 조회 {_num(l28.get('views'))}회 · 시청 {_num(l28.get('minutes'))}분 · "
                         f"구독 +{_num(l28.get('subs_gained'))} −{_num(l28.get('subs_lost'))}")
        top = sorted(ch.get("recent") or [], key=lambda r: int(r.get("views") or 0), reverse=True)[:3]
        if top:
            lines.append("조회가 많은 영상: " + " / ".join(f"{r.get('title', '')[:30]}({_num(r.get('views'))}회)" for r in top))
        # 0.7.5 성과 분석(성과 화면과 같은 내용): 우리가 만든 영상의 '평균 대비', 까닭 짐작, 찾은 점, 회의 안건 후보
        try:
            lines += perfmod.brief_lines(self.perf_analysis())  # type: ignore[attr-defined]
        except Exception:
            pass
        return "\n".join(lines)

    # ---------------------------------------------------------------- 0.6.4 회의방이 찾아보는 자료
    def _meeting_tool(self, mid: str, name: str, inp: dict[str, Any]) -> str:
        if name == "read_video":
            raw = str(inp.get("video") or "").strip()
            a = {"video": raw} if REF_RE.fullmatch(raw) else ({"date": raw} if DATE_RE.fullmatch(raw) else {"title": raw})
            return self._video_text(self._video_of(a))
        if name == "channel_stats":
            return self._stats_text()
        if name == "read_meeting":
            return self._meeting_text(mid, str(inp.get("meeting") or "").strip(), str(inp.get("find") or "").strip())
        raise StudioError(f"모르는 도구예요: {name}")

    def _video_text(self, pid: str) -> str:
        p = self.state.project(pid) or {}  # type: ignore[attr-defined]
        if not p:
            raise StudioError("영상을 찾지 못했어요.")
        st = current_stage(p)
        sc = p.get("script") or {}
        up = p.get("upload") or {}
        auto = p.get("auto") or {}
        out = [f"[영상 {p['id']}] {sc.get('title') or p.get('title', '')}",
               f"- 단계: {STAGE_TXT.get(st, st)} ({p['stages'][st]['state']})" + (f" · 멈춤: {auto['hold']}" if auto.get("hold") else ""),
               f"- 형식: {'롱폼' if p.get('shape') == 'long' else '쇼츠'} · 올릴 날: {p.get('plan_date') or (up.get('publish_at') or '')[:10] or '안 정함'}"]
        if up.get("youtube_id"):
            out.append(f"- 유튜브: {up.get('url', '')} · 공개(예약) {str(up.get('publish_at', ''))[:16].replace('T', ' ')}")
            perf = next((r for r in ((self.state.performance() or {}).get("channel") or {}).get("recent") or []  # type: ignore[attr-defined]
                         if r.get("id") == up.get("youtube_id")), None)
            if perf:
                out.append(f"- 성적: 조회 {_num(perf.get('views'))} · 좋아요 {_num(perf.get('likes'))} · 댓글 {_num(perf.get('comments'))}")
                try:                       # 0.7.5 성과 분석: 같은 모양 영상과 견준 값·까닭 짐작·올린 뒤 날짜별 조회
                    x = next((r for r in self.perf_analysis()["ours"] if r["id"] == up.get("youtube_id")), None)  # type: ignore[attr-defined]
                except Exception:
                    x = None
                if x:
                    days = " · ".join(f"{n}일째 {x[k]:,}" for n, k in ((1, "d1"), (3, "d3"), (7, "d7")) if x.get(k) is not None)
                    out.append(f"- 성과 분석: {x['mark_ko']}" + (f"({perfmod.vs_text(x)})" if x.get("vs") is not None else "")
                               + (f" · 평균 시청 {x['avg_pct']}%" if x.get("avg_pct") is not None else "")
                               + (f" · {days}" if days else "") + ("".join(f" · {w}" for w in x.get("why") or [])))
        if p.get("memo"):
            out.append(f"- 메모: {str(p['memo'])[:600]}")
        ms = p.get("meeting_script") or {}
        if ms.get("cards"):
            out.append(f"- 회의에서 확정한 대본({len(ms['cards'])}줄)" + (" · 메모: " + " / ".join(ms.get("notes") or [])[:400] if ms.get("notes") else ""))
        scenes = sc.get("scenes") or []
        if scenes:
            out.append(f"- 실제 대본(장면 {len(scenes)}개):")
            for i, s in enumerate(scenes[:120], 1):
                show = str(s.get("show") or "").strip()
                out.append(f"  {i}. [화면] {show[:120]} / [말] {str(s.get('say') or '').strip()[:400]}" if show
                           else f"  {i}. [말] {str(s.get('say') or '').strip()[:400]}")
        elif ms.get("cards"):
            out += [f"  {i}. {str(c)[:400]}" for i, c in enumerate(ms["cards"][:120], 1)]
        if sc.get("description"):
            out.append(f"- 설명란: {str(sc['description'])[:800]}")
        chat = [c for c in (p.get("chat") or []) if c.get("role") in ("user", "assistant")][-8:]
        if chat:
            out.append("- 편집실에서 오간 말(최근):")
            out += [f"  {'대표님' if c['role'] == 'user' else '편집 담당'}: {str(c.get('text') or '')[:300]}" for c in chat]
        return "\n".join(out)

    def _stats_text(self) -> str:
        data = self.state.performance() or {}  # type: ignore[attr-defined]
        ch = data.get("channel") or {}
        out: list[str] = []
        if ch:
            out.append(self._perf_brief())
            rows = ch.get("recent") or []
            if rows:
                avg = sum(int(r.get("views") or 0) for r in rows) / max(1, len(rows))
                vst = ch.get("video_stats") if isinstance(ch.get("video_stats"), dict) else {}
                try:
                    mine = {x["id"]: x for x in self.perf_analysis()["ours"]}  # type: ignore[attr-defined]
                except Exception:
                    mine = {}
                out.append(f"\n최근 영상 {len(rows)}개(최신 순, 평균 조회 {avg:,.0f}회) — '우리 카드'는 스튜디오에서 만든 영상:")
                for r in rows[:50]:
                    secs = int(r.get("seconds") or 0)
                    st = vst.get(r.get("id")) or {}
                    x = mine.get(r.get("id")) or {}
                    extra = (f" · 평균 시청 {st['avg_pct']}%" if st.get("avg_pct") else "") + \
                        (f" · 우리 카드 {x['pid']}" + (f"({perfmod.vs_text(x)})" if x.get("vs") is not None else
                                                     f"({x.get('mark_ko', '')})") if x else "")
                    out.append(f"- {r.get('published', '')} · {'쇼츠' if r.get('short') else '롱폼'} {secs // 60}:{secs % 60:02d} · "
                               f"조회 {_num(r.get('views'))} · 좋아요 {_num(r.get('likes'))} · 댓글 {_num(r.get('comments'))}{extra} · "
                               f"{r.get('title', '')}")
        else:
            out.append("유튜브 성적을 아직 가져온 적이 없어요(성과 화면에서 '새로 받기'를 누르면 생겨요).")
        snaps = self.state.snapshots()[-6:]  # type: ignore[attr-defined]
        if snaps:
            out.append("\n지난 기록(구독자·총 조회): " + " → ".join(
                f"{str(s.get('at') or s.get('date') or '')[:10]} {_num(s.get('subs'))}명·{_num(s.get('views'))}회" for s in snaps))
        try:
            rows = self.posts()["rows"]  # type: ignore[attr-defined]
        except Exception:
            rows = []
        if rows:
            out.append("\n다른 곳에 올린 상태(최근 10편):")
            for r in rows[:10]:
                cells = []
                for k, c in (r.get("share") or {}).items():
                    if c.get("on"):
                        s = c.get("stats") or {}
                        extra = f"(좋아요 {s.get('likes')}·댓글 {s.get('comments')})" if s else ""
                        cells.append(f"{k} {c.get('state') or '대기'}{extra}")
                out.append(f"- {r.get('title', '')[:40]}: 유튜브 {r['youtube']['state']} · " + " · ".join(cells))
        return "\n".join(out)

    def _meeting_text(self, mid: str, which: str, find: str) -> str:
        if not which:
            ms = self.state.meetings()  # type: ignore[attr-defined]
            return "\n".join(f"- {x['id']} · {str(x.get('created_at', ''))[:10]} · {x.get('count', 0)}마디 · {x.get('first', '')}"
                             for x in ms) or "(회의가 없어요)"
        if not REF_RE.fullmatch(which) or not which.startswith("M"):
            raise StudioError("회의 번호는 M20261207-01 모양이에요. 빈 글로 부르면 목록을 줘요.")
        m = self.state.meeting(which)  # type: ignore[attr-defined]
        if not m:
            raise StudioError("그 회의를 찾지 못했어요.")
        text = M.transcript_tail(m.get("messages") or [], max_chars=200_000)
        if find:
            hits = [i for i in range(len(text)) if text.startswith(find, i)][:6]
            if not hits:
                return f"'{find}'이(가) 나온 곳이 없어요. 회의 길이 {len(text):,}자."
            return "\n…\n".join(text[max(0, i - 1500):i + 2500] for i in hits)
        return text[-40000:] if len(text) > 40000 else text

    def meeting_do(self, mid: str, acts: list[dict[str, Any]], job: Job) -> list[str]:
        """회의방 할 일을 한다. 돌려주는 값: 대표님께 보일 짧은 줄(된 일·못 한 까닭)."""
        out: list[str] = []
        produce: list[dict[str, Any]] = []
        last_files = self._last_files(mid)
        for a in acts:
            do = str(a.get("do") or "")
            try:
                if do == "plan":
                    out.append(self._plan_put(mid, a))
                elif do == "unplan":
                    out.append(self._plan_drop(a))
                elif do == "produce":
                    produce.append(a)
                elif do == "fix":
                    pid = self._video_of(a)
                    files = [f for f in last_files if f.get("file") in json.dumps(a, ensure_ascii=False)] or last_files
                    self.fix_video(pid, str(a.get("request") or ""), files=self._copy_files(mid, pid, files), source="회의방",
                                   mid=mid)
                    out.append(f"🛠 '{self._title(pid)}' 고치기를 시작했어요. 고친 결과는 여기와 편집실에 같이 남아요")
                elif do == "stop":
                    pid = self._video_of(a)
                    self.pause_video(pid, "회의방에서 멈추라고 하셨어요")
                    out.append(f"⏸ '{self._title(pid)}' 제작을 멈췄어요")
                elif do == "resume":
                    pid = self._video_of(a)
                    self.resume_video(pid)
                    out.append(f"▶ '{self._title(pid)}' 제작을 이어서 해요")
                    note = self._voice_wait_note(pid, acts)
                    if note:
                        out.append(note)
                elif do == "use_file":
                    out.append(self._use_file(mid, a, last_files))
                elif do == "voice":
                    out.append(self._voice_choose_start(mid, str(a.get("want") or a.get("text") or "").strip(),
                                                        str(a.get("video") or "")))
                elif do == "picture":
                    text = " ".join(str(a.get("text") or "").split())
                    if text:
                        self.meeting_picture(mid, text)  # type: ignore[attr-defined]
                        out.append("🖼 그림을 그리는 중이에요(30초쯤)")
                elif do == "remember":
                    self._remember(mid)
            except StudioError as e:
                out.append(f"⚠ {e}")
        if produce:
            out += self._produce(mid, produce, job)
            if not self._voice_state()[0] and not any(str(a.get("do")) == "voice" for a in acts):
                out.append(VOICE_WAIT)
        return [x for x in out if x]

    def _voice_wait_note(self, pid: str, acts: list[dict[str, Any]]) -> str:
        """이어서 만들라고 했는데 목소리를 안 골라서 목소리 단계 앞에서 멈출 영상이면 알린다(0.7.2)."""
        if self._voice_state()[0] or any(str(a.get("do")) == "voice" for a in acts):
            return ""
        p = self.state.project(pid) or {}  # type: ignore[attr-defined]
        if not p or current_stage(p) not in ("plan", "script", "voice"):
            return ""
        return VOICE_WAIT

    def _voice_choose_start(self, mid: str, want: str, video: str = "") -> str:
        """0.7.3 회의방 '목소리 바꿔/밝은 여자 목소리로 해': 후보 3개를 실제로 읽혀서 고르기 화면으로(대표님이 들어 보고 고른다).
        고르시면 그 목소리로 정하고, 목소리 단계 앞에서 기다리던 영상은 이어서, 이미 만든 영상은 새 목소리로 다시 만든다."""
        if not self.auto_allowed():  # type: ignore[attr-defined]
            raise StudioError("이 묶음은 설정 화면에서 목소리를 정해요.")
        if not want:
            raise StudioError("어떤 목소리로 할지 말씀해 주세요(예: 밝은 20대 여자 목소리).")
        targets = None
        if video:
            try:
                targets = [self._video_of({"video": video})]
            except StudioError:
                targets = None
        k = self.pick_start(mid, "voice", want, None, "", "", targets, "회의방", "")  # type: ignore[attr-defined]
        n = len(k.get("targets") or [])
        return ("🎧 목소리 후보 3개를 만드는 중이에요. 다 되면 고르는 화면을 열어 드려요. 고르시면 그 목소리로 정하고"
                + (f", 이미 만든 영상 {n}편도 새 목소리로 다시 만들어요" if n else ", 기다리던 영상을 이어서 만들어요"))

    def _last_files(self, mid: str) -> list[dict[str, Any]]:
        for m in reversed((self.state.meeting(mid) or {}).get("messages") or []):  # type: ignore[attr-defined]
            if m.get("role") == "user" and m.get("files"):
                return list(m["files"])
        return []

    def _video_of(self, a: dict[str, Any]) -> str:
        pid = str(a.get("video") or a.get("pid") or "")
        if pid and self.state.project(pid):  # type: ignore[attr-defined]
            return pid
        day, title = str(a.get("date") or ""), _norm(a.get("title") or "")
        for p in self.state.projects(include_archived=False)[::-1]:  # type: ignore[attr-defined]
            if (day and str(p.get("plan_date") or "") == day) or (title and title in (_norm(p.get("title")),
                                                                                    _norm((p.get("script") or {}).get("title")))):
                return p["id"]
        raise StudioError("어느 영상인지 찾지 못했어요. 영상 제목이나 날짜를 말씀해 주세요.")

    def _title(self, pid: str) -> str:
        p = self.state.project(pid) or {}  # type: ignore[attr-defined]
        return str((p.get("script") or {}).get("title") or p.get("title") or pid)[:40]

    def _copy_files(self, src: str, dst: str, files: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """회의방에 붙인 파일을 그 영상의 대화 폴더로 옮겨 쓴다(편집실 대화에서도 보이게)."""
        out = []
        for f in files:
            names = [f["file"]] + list(f.get("frames") or [])
            ok = True
            for n in names:
                a, b = self.paths.output / src / n, self.paths.output / dst / n  # type: ignore[attr-defined]
                try:
                    b.parent.mkdir(parents=True, exist_ok=True)
                    if not b.exists():
                        shutil.copyfile(a, b)
                except OSError:
                    ok = False
            if ok:
                out.append(dict(f))
        return out

    def _use_file(self, mid: str, a: dict[str, Any], last: list[dict[str, Any]]) -> str:
        pid = self._video_of(a)
        name = str(a.get("file") or (last[0]["file"] if last else "")).strip().strip("='\"` ").replace("\\", "/")
        if name and not name.startswith(CHAT_SUB + "/"):
            name = f"{CHAT_SUB}/{name.rsplit('/', 1)[-1]}"
        src = self.paths.output / mid / name  # type: ignore[attr-defined]
        if FC.is_video(name):                    # 0.7.2: 붙인 영상을 장면에(몇 초부터)
            if not FC.REL_RE.fullmatch(name) or not src.is_file():
                raise StudioError("넣을 영상을 찾지 못했어요. 영상을 다시 붙여 주세요.")
            self._copy_files(mid, pid, [{"file": name}])
            try:
                start = float(a.get("start") or 0)
            except (TypeError, ValueError):
                start = 0.0
            return self._put_scene_footage(pid, int(a.get("scene") or 1) - 1, name, start)
        if not re.fullmatch(rf"{CHAT_SUB}/[0-9A-Za-z_\-]+\.(jpg|jpeg|png|webp)", name) or not src.is_file():
            raise StudioError("넣을 사진을 찾지 못했어요. 사진을 다시 붙여 주세요.")
        if a.get("thumb") or str(a.get("scene")) == "0":
            self._put_thumb(pid, src)
            return f"🖼 '{self._title(pid)}' 썸네일로 넣었어요"
        scene = int(a.get("scene") or 1) - 1
        self._put_scene_picture(pid, scene, src)
        return f"🖼 '{self._title(pid)}' {scene + 1}번 장면에 넣었어요. 바뀐 장면만 다시 만들어요"

    def _put_scene_footage(self, pid: str, scene: int, rel: str, start: float, render: bool = True) -> str:
        """0.7.2 붙인 영상을 장면 하나에 넣는다(몇 초부터). 영상이 이미 있으면 바뀐 장면만 다시 만든다."""
        p = self.state.project(pid) or {}  # type: ignore[attr-defined]
        if P.uploaded(p):
            raise StudioError("이미 올린 영상이에요.")
        if not p.get("direction"):
            raise StudioError("아직 장면(연출안)이 없어서 지금은 넣을 수 없어요. 붙여 두신 영상은 목소리·장면 단계에서 "
                              "말과 맞는 장면에 알아서 들어가요.")
        n = len(p["direction"].get("scenes") or [])
        if not 0 <= scene < n:
            raise StudioError(f"장면 번호가 맞지 않아요(1~{n}번).")
        work = self.paths.output / pid  # type: ignore[attr-defined]
        try:
            d = FC.put(work, p["direction"], scene, rel, start, Path(self.paths.fonts))  # type: ignore[attr-defined]
        except (OSError, RuntimeError, ValueError) as e:
            raise StudioError(f"영상을 넣지 못했어요({str(e)[:120]})") from e

        def fn(q: dict[str, Any]) -> None:
            q["direction"] = d
            self._mark_changed(q)  # type: ignore[attr-defined]
        self.state.update_project(pid, fn)  # type: ignore[attr-defined]
        if render:
            j = self._visual_job(pid, "붙인 영상을 장면에 넣기", [scene], draw=False)  # type: ignore[attr-defined]
            if p.get("video"):
                self._after(j.id, lambda: self.rerender(pid))  # type: ignore[attr-defined]
        sc = d["scenes"][scene]
        return (f"🎞 '{self._title(pid)}' {scene + 1}번 장면에 영상을 {FC.clock(float(sc.get('clip_start') or 0))}부터 넣었어요"
                + (". 바뀐 장면만 다시 만들어요" if p.get("video") else ""))

    def _put_thumb(self, pid: str, src: Path) -> None:
        from PIL import Image

        from .. import thumbs as T

        work = self.paths.output / pid  # type: ignore[attr-defined]
        dst = work / "thumbs" / f"u_{src.stem}.jpg"
        dst.parent.mkdir(parents=True, exist_ok=True)
        T.save(Image.open(src).convert("RGB"), dst)

        def fn(q: dict[str, Any]) -> None:
            th = q.get("thumbs") or {"items": [], "pick": 0, "chosen": None}
            th.setdefault("items", []).append({"file": f"thumbs/{dst.name}", "text": "", "layout": "center",
                                               "why": "대표님이 붙인 사진", "src": "붙인 사진"})
            th["chosen"] = len(th["items"]) - 1
            q["thumbs"] = th
        self.state.update_project(pid, fn)  # type: ignore[attr-defined]

    def _put_scene_picture(self, pid: str, scene: int, src: Path, render: bool = True) -> None:
        p = self.state.project(pid) or {}  # type: ignore[attr-defined]
        if P.uploaded(p):
            raise StudioError("이미 올린 영상이에요.")
        if not p.get("direction"):
            raise StudioError("아직 장면(연출안)이 없어요. 목소리·장면 단계가 끝난 뒤에 넣을 수 있어요.")
        work = self.paths.output / pid  # type: ignore[attr-defined]
        dst = work / "img" / f"u_{src.name}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        d, _ = V.update_scene(p["direction"], scene, {"visual": "image", "image_prompt": "(대표님이 붙인 사진)",
                                                       "motion": "none", "camera": "still"})
        d["scenes"][scene]["image"] = f"img/{dst.name}"

        def fn(q: dict[str, Any]) -> None:
            q["direction"] = d
            self._mark_changed(q)  # type: ignore[attr-defined]
        self.state.update_project(pid, fn)  # type: ignore[attr-defined]
        if render:
            j = self._visual_job(pid, "붙인 사진을 장면에 넣기", [scene], draw=False)  # type: ignore[attr-defined]
            if p.get("video"):           # 0.7.2 보완: '바뀐 장면만 다시 만들어요'라고 하고 미리 보기만 바꾸던 것을 실제로 다시 만든다
                self._after(j.id, lambda: self.rerender(pid))  # type: ignore[attr-defined]

    def _produce(self, mid: str, items: list[dict[str, Any]], job: Job) -> list[str]:
        """회의방에서 '제작 들어가자' 한 편만 영상 카드로 만들고 자동 제작에 넣는다."""
        out: list[str] = []
        if not self.auto_allowed():  # type: ignore[attr-defined]
            return ["⚠ 이 묶음은 매일 예약 작업이 따로 만들어서 회의방 제작을 쓰지 않아요"]
        job.step(note="확정한 대본을 찾는 중이에요")
        app = self.app(job)  # type: ignore[attr-defined]
        msgs = (self.state.meeting(mid) or {}).get("messages", [])  # type: ignore[attr-defined]
        focus = "\n".join(f"- {it.get('date', '')} {it.get('title', '')}" for it in items)
        # 0.6.3: '[N편 대본 확정본]'으로 올린 대본은 글자 그대로(모델이 긴 대본을 줄이거나 바꾸지 않게). 시킨 편이 다 있으면 모델을 부르지 않는다
        exact = M.parse_confirmed(msgs)

        def _has(title: str) -> bool:
            return bool(title) and any(difflib.SequenceMatcher(None, _norm(s["title"]), _norm(title)).ratio() >= 0.6
                                       for s in exact)
        if exact and all(_has(str(it.get("title") or "")) for it in items):
            scripts = list(exact)
        else:
            found = M.extract(app.brain, self.state.direction(), msgs, focus=focus)  # type: ignore[attr-defined]
            scripts = list(exact) + [s for s in (found.get("scripts") or [])
                                     if not any(_norm(s["title"]) == _norm(x["title"]) for x in exact)]
        if not self.state.direction().get("confirmed"):  # type: ignore[attr-defined]
            try:
                self.confirm_direction()  # type: ignore[attr-defined]
            except StudioError as e:
                return [f"⚠ 채널 방향을 아직 정하지 못해서 제작을 시작하지 못했어요({e}). 누구에게 무엇을 올릴지 먼저 정해 주세요."]
        perm = self.state.permission()  # type: ignore[attr-defined]
        if not perm["produce"]:
            self.set_permission(True, None)  # type: ignore[attr-defined]
        made_any = False
        for it in items:
            title, day = str(it.get("title") or ""), str(it.get("date") or "")
            if not scripts:
                out.append(f"⚠ '{title}' 확정한 대본을 회의에서 찾지 못했어요. 대본을 한 번 더 보여 드릴 테니 확정해 주세요.")
                continue
            sc = max(scripts, key=lambda s: difflib.SequenceMatcher(None, _norm(s["title"]), _norm(title)).ratio()) \
                if title else scripts[0]
            if title and difflib.SequenceMatcher(None, _norm(sc["title"]), _norm(title)).ratio() < 0.45 and len(scripts) > 1:
                out.append(f"⚠ '{title}' 대본이 어느 것인지 분명하지 않아요. 제목을 다시 말씀해 주세요.")
                continue
            scripts.remove(sc)
            made, same, updated = self._cards_from_meeting(mid, [sc])  # type: ignore[attr-defined]
            key = f"{mid}:{_norm_title(sc['title'])}"
            card = next((p for p in self.state.projects(include_archived=False)[::-1]  # type: ignore[attr-defined]
                         if (p.get("meeting_script") or {}).get("key") == key), None)
            if card and DATE_RE.match(day):
                self.state.update_project(card["id"], lambda p, day=day: p.__setitem__("plan_date", day))  # type: ignore[attr-defined]
            if card:
                d = self._plan_load()
                hit = next((x for x in d["short"] if x.get("date") == day and (_norm(x.get("title")) == _norm(title)
                                                                                or not x.get("pid"))), None) if day else None
                if hit is None and day:
                    hit = {"format": "qa", "pillar": "", "why": "", "date": day}
                    d["short"].append(hit)
                if hit is not None:
                    hit.update(title=sc["title"], pid=card["id"], mid=mid, confirmed=True, at=now_iso())
                    self._plan_save(d)
            if made:
                made_any = True
                out.append(f"🎬 {_md(day) + ' ' if day else ''}'{sc['title']}' 제작을 시작했어요")
            elif updated:
                made_any = True
                out.append(f"🔁 {_md(day) + ' ' if day else ''}'{sc['title']}' 확정한 대본 {len(sc['cards'])}줄로 바꿔서 "
                           "대본부터 다시 만들어요")
            else:
                out.append(f"이미 만들고 있는 대본이에요: '{sc['title']}'")
        if made_any:
            self.state.set_auto(on=True)  # type: ignore[attr-defined]
            self._cache.pop("auto", None)  # type: ignore[attr-defined]
            self.events.add("회의방에서 시킨 편만 자동 제작에 넣었어요", "ok")  # type: ignore[attr-defined]
            self.wake()  # type: ignore[attr-defined]
        return out

    def _remember(self, mid: str) -> None:
        """회의에서 정한 채널 방향을 안 보이는 곳(방향서)에 남긴다. 확정한 방향이면 고쳐서 다시 확정한다."""
        if self.jobs.pending("draft") or self.jobs.pending("remember"):  # type: ignore[attr-defined]
            return

        def run(job: Job) -> None:
            app = self.app(job)  # type: ignore[attr-defined]
            msgs = (self.state.meeting(mid) or {}).get("messages", [])  # type: ignore[attr-defined]
            before = self.state.direction()  # type: ignore[attr-defined]
            body = M.draft(app.brain, before, msgs, whole=True)
            open_points = body.pop("open_points", []) or []
            for key, val in (before.get("body") or {}).items():
                if not body.get(key) and val:
                    body[key] = val                      # 회의에서 다루지 않은 칸은 그대로
            perm = self.state.permission()  # type: ignore[attr-defined]
            if before.get("confirmed"):
                self.state.reopen_direction()  # type: ignore[attr-defined]
            self.state.save_direction(body, f"{mid} 회의에서 정한 것을 남겼어요.", open_points)  # type: ignore[attr-defined]
            try:
                self.confirm_direction()  # type: ignore[attr-defined]
                if perm["produce"] or perm["upload"]:
                    self.set_permission(True if perm["produce"] else None, True if perm["upload"] else None)  # type: ignore[attr-defined]
            except StudioError:
                pass                                     # 빈 칸이 있으면 초안으로 둔다(다음 회의에서 채운다)

        self.jobs.submit("remember", "회의에서 정한 방향 남기기", run, ref=mid, lane="bg")  # type: ignore[attr-defined]

    # ================================================================== 영상 멈추기·이어서·기획 고치기
    def pause_video(self, pid: str, why: str = "대표님이 고치는 중이에요") -> dict[str, Any]:
        p = self.state.project(pid)  # type: ignore[attr-defined]
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        if current_stage(p) == "schedule" and self.jobs.pending(ref=pid):  # type: ignore[attr-defined]
            raise StudioError("유튜브에 올리는 중이라 멈출 수 없어요.")
        for j in self.jobs.cancel(pid):  # type: ignore[attr-defined]
            j.note = "대표님이 멈췄어요"          # step() 은 멈춘 작업에서 바로 예외를 내므로 글만 바꾼다
        self.state.update_project(pid, lambda q: q.setdefault("auto", {}).update(hold=why[:200], hold_at=now_iso()))  # type: ignore[attr-defined]
        self._cache.pop("auto", None)  # type: ignore[attr-defined]
        return self.project_detail(pid)  # type: ignore[attr-defined]

    def resume_video(self, pid: str, start: bool = True) -> dict[str, Any]:
        """멈춘 영상을 이어서 만든다(자동 제작에 넣고, 멈춘 단계는 그 단계부터 다시).

        start=False: 멈춤 표시만 풀고 자동 제작에는 넣지 않는다(원래 자동으로 만들지 않던 카드에서 '취소')."""
        p = self.state.project(pid)  # type: ignore[attr-defined]
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        if P.uploaded(p):
            return self.project_detail(pid)  # type: ignore[attr-defined]
        busy = bool(self.jobs.pending(ref=pid))  # type: ignore[attr-defined]

        def fn(q: dict[str, Any]) -> None:
            a = q.get("auto") if isinstance(q.get("auto"), dict) else {}
            a.update(hold="", hold_at="")                # 멈춤 표시는 늘 푼다(고친 장면을 다시 만드는 중이어도)
            if start:
                a["on"] = True
                a.setdefault("by", "manual")
            q["auto"] = a
            st = current_stage(q)
            if not busy and st not in ("schedule", "done") and q["stages"][st]["state"] in (FAILED, RUNNING):
                P.mark(q, st, IDLE, error="", note="")
        self.state.update_project(pid, fn)  # type: ignore[attr-defined]
        if start and self.auto_allowed() and not (self.state.settings().get("auto") or {}).get("on"):  # type: ignore[attr-defined]
            self.state.set_auto(on=True)  # type: ignore[attr-defined]
        self._cache.pop("auto", None)  # type: ignore[attr-defined]
        self.wake()  # type: ignore[attr-defined]
        return self.project_detail(pid)  # type: ignore[attr-defined]

    def plan_edit(self, pid: str, b: dict[str, Any]) -> dict[str, Any]:
        """제작 화면 '기획' 칸에서 고친 제목·올릴 날·첫 한마디·썸네일 글·메모."""
        def clean(v: Any, n: int) -> str:
            return " ".join(str(v or "").split())[:n]

        def fn(p: dict[str, Any]) -> None:
            if P.uploaded(p):
                raise StudioError("이미 올린 영상이에요.")
            if clean(b.get("title"), 120):
                p["title"] = clean(b.get("title"), 120)
            day = clean(b.get("plan_date"), 10)
            if day == "" and "plan_date" in b:
                p.pop("plan_date", None)
            elif DATE_RE.match(day):
                date.fromisoformat(day)
                p["plan_date"] = day
            if not any(k in b for k in ("memo", "hook", "why", "thumb")):
                return                            # 날짜·제목만 바꿀 때는 메모를 그대로 둔다
            parts = []
            for key, label in (("hook", "첫 한마디"), ("why", "까닭"), ("thumb", "썸네일")):
                if clean(b.get(key), 300):
                    parts.append(f"{label}: {clean(b.get(key), 300)}")
            rest = clean(b.get("memo"), 600)
            p["memo"] = " · ".join(([rest] if rest else []) + parts)
        try:
            q = self.state.update_project(pid, fn)  # type: ignore[attr-defined]
        except ValueError:
            raise StudioError("올릴 날은 2026-12-09 처럼 넣어 주세요.") from None
        d = self._plan_load()                     # 회의방 오른쪽 업로드 계획도 같이(날짜·제목·첫 한마디)
        hit = False
        for it in d["short"]:
            if str(it.get("pid") or "") != pid:
                continue
            hit = True
            if DATE_RE.match(str(q.get("plan_date") or "")):
                it["date"] = q["plan_date"]
            it["title"] = q["title"]
            hook = clean(b.get("hook"), 300)
            if hook:
                it["hook"] = hook
        if hit:
            self._plan_save(d)
        return self.project_detail(pid)  # type: ignore[attr-defined]

    # ================================================================== 영상 고치기 대화(편집실·회의방 같이)
    def fix_video(self, pid: str, text: str, files: list[dict[str, Any]] | None = None, scene: int | None = None,
                  source: str = "편집실", mid: str = "") -> dict[str, Any]:
        """영상 고치기: 대표님 말(과 붙인 사진·영상)을 알아듣고 한 번에 고친다.

        0.7.3(2026-12-11 대표님: "대화창에 원하는 거 넣으면 그냥 다 되게, 고를 게 있으면 3개쯤 보고 듣고 고르게"):
        - 바로 하는 것: 자막 말, 장면 빼기·순서, 정확히 말한 화면, 사진·영상 넣기, 배경음악·원래 소리·효과음 빼기·넣기,
          곡 이름을 고른 배경음악, 정확히 말한 자막 색, 빠르기, 예전 목소리로 되돌리기, 같은 목소리로 다시 읽기.
        - 고르는 것: 목소리·배경음악 바꾸기, 소리 크기, 자막 크기·색·높이, 한 장면 화면, 썸네일(0.7.8: 글만이 아니라
          '다른 거 만들어 봐'도) → 후보를 만들어 고르기 화면으로.
        - 답은 프로그램이 실제로 한 일만 적는다(예전엔 Claude 가 '더 젊은 톤으로 다시 녹음할게요'라고 해 놓고 같은 목소리였다).
        회의방에서 말했으면(mid) 결과를 회의방에도 붙인다."""
        p = self.state.project(pid)  # type: ignore[attr-defined]
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        if P.uploaded(p):
            raise StudioError("이미 예약 업로드한 영상이에요. 유튜브에서 고쳐 주세요.")
        text = (text or "").strip()
        files = self._clean_files(pid, files) if files and not all("kind" in f and "file" in f for f in files) \
            else (files or [])
        if not text and not files:
            raise StudioError("어떻게 고칠지 적어 주세요.")
        if p.get("chat_busy"):
            raise StudioError("앞에 말씀하신 걸 고치는 중이에요. 끝난 뒤에 말씀해 주세요.")
        if scene is not None and text and not re.search(r"\d+\s*번", text):
            text = f"({int(scene) + 1}번 장면을 보고 있어요) " + text

        def add(q: dict[str, Any]) -> None:
            q.setdefault("chat", []).append({"role": "user", "text": text[:4000], "files": files, "at": now_iso(),
                                             "from": source})
            q["chat"] = q["chat"][-CHAT_KEEP:]
            q["chat_busy"] = True
        self.state.update_project(pid, add)  # type: ignore[attr-defined]

        def say(msg: str, role: str = "assistant", **extra: Any) -> None:
            def put(q: dict[str, Any]) -> None:
                q.setdefault("chat", []).append({"role": role, "text": msg, "at": now_iso(), **extra})
                q["chat"] = q["chat"][-CHAT_KEEP:]
            self.state.update_project(pid, put)  # type: ignore[attr-defined]
            if mid:                                  # 회의방에서 말씀하셨으면 회의방에도 결과를
                self._meeting_say_line(mid, f"[{self._title(pid)}] " + msg, **extra)  # type: ignore[attr-defined]

        def run(job: Job) -> None:
            try:
                job.step(0.2, "말씀하신 걸 알아듣는 중이에요")
                app = self.app(job)  # type: ignore[attr-defined]
                plan = self._fix_plan(app, pid)
                note = str(plan.get("note") or "").strip()
                if plan.get("ask"):
                    say(note or str(plan.get("reply") or "").strip() or "어떻게 고칠지 한 번 더 말씀해 주세요.")
                    return
                job.step(0.6, "고치는 중이에요")

                def apply_now() -> None:
                    extra: dict[str, Any] = {}
                    done = self._fix_apply(pid, plan, app=app, source=source, mid=mid, extra=extra)
                    cant = [" ".join(str(x).split())[:120] for x in plan.get("cant") or [] if str(x).strip()][:5]
                    if cant:
                        self._wish(pid, text, cant, source)
                        done.append("⚠ 이건 아직 못 해요: " + " · ".join(cant) + " (바라신 것으로 적어 뒀어요)")
                    if not done:      # 0.6.3 보완: '바꿀게요'라고 답하고 실제로는 아무것도 안 바뀐 채 끝나지 않게
                        done = ["⚠ 실제로 바뀐 것은 없어요. 어느 장면을 어떻게 고칠지 한 번 더 말씀해 주세요"]
                    say("\n".join(done) + (f"\n\n{note}" if note else ""), **extra)

                busy = self.jobs.pending(ref=pid)  # type: ignore[attr-defined]
                if busy is not None:
                    # 0.7.3: 이 영상을 만드는 중이면 끝난 뒤에 고친다(만드는 작업이 끝날 때 연출안을 통째로 저장해서
                    # 지금 고친 것이 덮어써진다)
                    say("⏳ 이 영상은 지금 만드는 중이에요. 끝나면 바로 말씀하신 대로 고칠게요.")
                    self._then(busy.id, apply_now, pid)
                    return
                apply_now()
            except Exception as e:
                say(f"고치지 못했어요({str(e)[:200] or type(e).__name__}). 다시 말씀해 주세요.", "notice")
                raise
            finally:
                self.state.update_project(pid, lambda q: q.__setitem__("chat_busy", False))  # type: ignore[attr-defined]

        self.jobs.submit("fix", f"고치기: {self._title(pid)[:20]}", run, ref=f"chat:{pid}", lane="chat")  # type: ignore[attr-defined]
        return self.project_detail(pid)  # type: ignore[attr-defined]

    def _wish(self, ref: str, text: str, cant: list[str], source: str) -> None:
        """못 한 요청을 남긴다(data/studio/wishes.jsonl). 다음 판에서 무엇을 만들지 고를 때 본다."""
        try:
            with (self.state.dir / "wishes.jsonl").open("a", encoding="utf-8") as f:  # type: ignore[attr-defined]
                f.write(json.dumps({"at": now_iso(), "ref": ref, "from": source, "said": text[:400], "cant": cant},
                                   ensure_ascii=False) + "\n")
        except OSError:
            pass

    def _attached_name(self, pid: str, p: dict[str, Any], raw: str) -> str:
        """모델이 적은 붙인 사진 이름을 실제 파일(chat/…)로 맞춘다. 못 찾으면 ''.

        0.6.3 보완(2026-12-08): 모델이 '=chat/…'나 'chat/' 없이, 또는 원래 이름(낚싯대.jpg)으로 적으면 조용히 건너뛰어서
        '사진을 넣을게요'라고 답하고 아무것도 넣지 않았다."""
        cand = raw.strip().strip("='\"` ").replace("\\", "/")
        sent = [x for m in reversed(p.get("chat") or []) if m.get("role") == "user" for x in (m.get("files") or [])]
        for x in sent:                                  # 원래 이름으로 적었으면 그 파일
            if cand and cand in (str(x.get("name") or ""), str(x.get("file") or "")):
                cand = str(x.get("file") or "")
                break
        if cand and not cand.startswith(CHAT_SUB + "/"):
            cand = f"{CHAT_SUB}/{cand.rsplit('/', 1)[-1]}"
        ok = re.fullmatch(rf"{CHAT_SUB}/[0-9A-Za-z_\-]+\.(jpg|jpeg|png|webp|mp4|mov|m4v|webm)", cand or "", re.I)
        if ok and (self.paths.output / pid / cand).is_file():  # type: ignore[attr-defined]
            return cand
        if cand and FC.is_video(cand):                  # 0.7.2: 영상 장면의 영상(foot/…)이나 들어 있는 영상 이름으로 적었으면
            for sc in (p.get("direction") or {}).get("scenes") or []:
                src = str(sc.get("clip_src") or "")
                if src and Path(src).name in (Path(cand).name, Path(str(sc.get("clip") or "")).name) \
                        and (self.paths.output / pid / src).is_file():  # type: ignore[attr-defined]
                    return src
        imgs = [str(x.get("file")) for x in sent if x.get("kind") == "image"]
        if not raw.strip() and imgs:                    # 이름을 비워 두면 가장 최근에 붙인 사진
            return imgs[0]
        return ""

    def _fix_plan(self, app: Any, pid: str) -> dict[str, Any]:
        p = self.state.project(pid) or {}  # type: ignore[attr-defined]
        sc = p.get("script") or {}
        d = p.get("direction") or {}
        v = p.get("voice") or {}
        th = p.get("thumbs") or {}
        lines = []
        for i, s in enumerate(sc.get("scenes") or []):
            ds = (d.get("scenes") or [{}] * (i + 1))[i] if i < len(d.get("scenes") or []) else {}
            what = ("사진·그림" if ds.get("visual") == "image" and ds.get("motion") in (None, "", "none")
                    else f"틀 {ds.get('motion') or '-'}") if ds else "아직 연출 전"
            if FC.footage_scene(ds):                    # 0.7.2 대표님 영상 장면
                what = (f"대표님 영상 {ds.get('clip_src') or ds.get('clip')} {FC.clock(float(ds.get('clip_start') or 0))}부터"
                        + (" (대표님이 넣음)" if FC.owner_scene(ds) else ""))
            lines.append(f"{i + 1}. [말] {s.get('say', '')}\n   [화면 글자] {s.get('show', '')}\n   [연출] {what}"
                         + (f" · 큰 글자 '{ds.get('title', '')}'" if ds.get("title") else "")
                         + (f" · 항목 {ds.get('items')}" if ds.get("items") else "")
                         + (f" · 숫자 '{ds.get('number')}'" if ds.get("number") else "")
                         + (f" · 카메라 {ds.get('camera')}" if ds.get("camera") else ""))
        # 0.7.3: 지금 자막·소리 모양과 목소리, 고를 수 있는 곡(정확히 고른 곡 이름을 알아듣게)
        lk = LK.merged(app.cfg.get("video") or {}, d)
        mix, cap = lk["mix"], lk["caption"]
        voice_label = str((self.state.settings().get("auto") or {}).get("voice") or "")  # type: ignore[attr-defined]
        music_now = str(((p.get("video") or {}).get("music") or {}).get("title") or mix.get("music_file") or "")
        try:
            songs = sfx.library(V.bgm_dir(app))
        except Exception:
            songs = []
        ctx = (f"[영상] {sc.get('title') or p.get('title')} ({p['id']}, {'가로 롱폼' if p.get('shape') == 'long' else '세로 쇼츠'})\n"
               f"지금 단계: {STAGE_TXT.get(current_stage(p), '')} · 목소리 {'있음, 빠르기 ' + str(v.get('speed')) + '배' if v else '아직 없음'}"
               f"{' (' + voice_label + ')' if voice_label else ''}"
               f" · 영상 {'있음' if p.get('video') else '아직 없음'} · 썸네일 후보 {len(th.get('items') or [])}개\n"
               f"[소리] 배경음악 {'꺼짐' if mix['music'] == 'off' else (music_now or '분위기로 고름')} · 배경음악 크기 {mix['music_db']:g}dB"
               f" · 대표님 영상 원래 소리 {mix['orig']:g} · 효과음 {mix['sfx']:g}\n"
               f"[자막] {LK.describe_caption(cap)}\n"
               + ("[곡 목록(파일 이름 · 제목 · 분위기)]\n" + "\n".join(f"- {x['file']} · {x.get('title', '')} · {x.get('mood', '')}"
                                                           for x in songs[:40]) + "\n" if songs else "")
               + "\n[장면]\n" + "\n".join(lines))
        system = FIX_HOW.format(templates=", ".join(motion.TEMPLATES + WEB_TEMPLATES),
                                cameras=", ".join(render2.CAMERAS)) + "\n\n" + ctx
        msgs = self._chat_messages(pid, p.get("chat") or [], "(이 영상을 고치려고 해요.)", limit=12, pictures=1)
        return app.brain.ask_json_msgs(system, msgs, FIX_SCHEMA, effort="medium")

    def _fix_apply(self, pid: str, plan: dict[str, Any], app: Any = None, source: str = "편집실", mid: str = "",
                   extra: dict[str, Any] | None = None) -> list[str]:
        """정한 고칠 것을 실제로 한다. 무거운 일(다시 녹음·다시 만들기)은 제작 작업 하나로 넘기고,
        고를 것(picks)은 그 작업이 끝난 뒤에 후보를 만든다. 돌려주는 값: 대표님께 보일 줄(실제로 한 일)."""
        p = self.state.project(pid) or {}  # type: ignore[attr-defined]
        n = len((p.get("script") or {}).get("scenes") or [])
        done: list[str] = []
        extra = extra if extra is not None else {}
        work = self.paths.output / pid  # type: ignore[attr-defined]

        # 0) 장면 빼기·순서 바꾸기: 번호가 바뀌므로 맨 먼저 하고, 다른 칸의 장면 번호를 새 번호로 옮긴다
        remap: dict[int, int] | None = None
        restructured = False
        drop = [int(x) for x in plan.get("drop") or [] if isinstance(x, (int, float))]
        order = [int(x) for x in plan.get("order") or [] if isinstance(x, (int, float))]
        if (drop or order) and n:
            try:
                out = E.order_from(n, drop, order)
            except StudioError as e:
                out = []
                done.append(f"⚠ {e}")
            if out:
                if self.jobs.pending(ref=pid):  # type: ignore[attr-defined]
                    done.append("⚠ 이 영상은 지금 만드는 중이라 장면을 빼거나 옮기지 못했어요. 끝난 뒤에 다시 말씀해 주세요")
                else:
                    cfg = (app.cfg if app is not None else self._cfg())  # type: ignore[attr-defined]
                    vcfg = cfg.get("voice") or {}
                    speed = P.speed_of(p, self.state.settings())  # type: ignore[attr-defined]
                    gap = float(vcfg.get("gap_seconds", 0.22)) / max(0.5, speed)

                    def put_order(q: dict[str, Any]) -> None:
                        E.restructure(q, out, work, gap, P.LEAD_SECONDS, P.TAIL_SECONDS)
                        if q.get("direction"):
                            self._mark_changed(q)  # type: ignore[attr-defined]
                    try:
                        p = self.state.update_project(pid, put_order)  # type: ignore[attr-defined]
                        remap = {old: new for new, old in enumerate(out)}
                        restructured = True
                        done.append("✓ " + E.describe_order(n, out))
                        n = len(out)
                    except StudioError as e:
                        done.append(f"⚠ {e}")

        def num(x: Any) -> int | None:
            """틀에 적힌 장면 번호(1부터, 예전 번호) → 지금 번호(0부터). 뺀 장면이면 None."""
            try:
                i = int(x) - 1
            except (TypeError, ValueError):
                return None
            if remap is not None:
                return remap.get(i)
            return i if 0 <= i < n else None

        lines = []
        for x in plan.get("lines") or []:
            i = num(x.get("scene"))
            if i is None or not 0 <= i < n:
                continue
            e: dict[str, Any] = {"i": i}
            if str(x.get("say") or "").strip():
                e["say"] = str(x["say"]).strip()
            if str(x.get("show") or "").strip():
                e["show"] = str(x["show"]).strip()
            if len(e) > 1:
                lines.append(e)
        # 1) 화면(연출)만 바꾸는 장면: 연출안에 바로 넣는다(그림이 필요하면 그 장면만 그린다)
        scene_ch: list[int] = []
        need_draw: list[int] = []
        if p.get("direction"):
            d = p["direction"]
            for x in plan.get("scenes") or []:
                i = num(x.get("scene"))
                if i is None or not 0 <= i < len(d.get("scenes") or []):
                    continue
                ch = {k: x[k] for k in ("visual", "motion", "title", "number", "camera", "image_prompt")
                      if str(x.get(k) or "").strip()}
                if x.get("items"):
                    ch["items"] = [str(t) for t in x["items"] if str(t).strip()]
                if not ch:
                    continue
                d, need = V.update_scene(d, i, ch)
                scene_ch.append(i)
                if need:
                    need_draw.append(i)
            if scene_ch:
                def put(q: dict[str, Any], d: dict[str, Any] = d) -> None:
                    q["direction"] = d
                    self._mark_changed(q)  # type: ignore[attr-defined]
                p = self.state.update_project(pid, put)  # type: ignore[attr-defined]
                done.append("✓ 화면을 바꿨어요: " + ", ".join(f"{i + 1}번" for i in scene_ch))
        # 2) 붙인 사진·영상 넣기
        for f in plan.get("files") or []:
            name = self._attached_name(pid, p, str(f.get("file") or ""))
            if not name:
                done.append(f"⚠ 붙인 사진({str(f.get('file') or '')[:40]})을 찾지 못해서 넣지 못했어요. 사진을 다시 붙여 주세요")
                continue
            src = work / name
            raw_k = int(f.get("scene") or 0)
            if raw_k == 0 and not FC.is_video(name):
                self._put_thumb(pid, src)
                done.append("✓ 붙인 사진을 썸네일로 넣었어요")
                continue
            if raw_k == 0:
                done.append("⚠ 붙인 영상을 몇 번 장면에 넣을지 말씀해 주세요")
                continue
            k0 = num(raw_k)
            if k0 is None:
                done.append(f"⚠ {raw_k}번 장면은 뺀 장면이라 붙인 파일을 넣지 않았어요")
                continue
            k = k0 + 1
            if FC.is_video(name):                       # 0.7.2: 붙인 영상을 장면에(몇 초부터)
                try:
                    start = float(f.get("start") or 0)
                except (TypeError, ValueError):
                    start = 0.0
                try:
                    self._put_scene_footage(pid, k - 1, name, start, render=False)
                except StudioError as e:
                    done.append(f"⚠ {e}")
                    continue
                scene_ch.append(k - 1)
                done.append(f"✓ 붙인 영상을 {k}번 장면에 {FC.clock(start)}부터 넣었어요")
            elif p.get("direction") and 0 < k <= len(p["direction"].get("scenes") or []):
                self._put_scene_picture(pid, k - 1, src, render=False)
                scene_ch.append(k - 1)
                done.append(f"✓ 붙인 사진을 {k}번 장면에 넣었어요")
        # 3) 소리·자막 모양을 정확히 말씀하신 것(배경음악 빼기·넣기·곡, 원래 소리·효과음 끄기·켜기, 자막 색)
        look_lines = self._fix_look(pid, plan, app)
        done += look_lines
        look_changed = bool(look_lines) and any(x.startswith("✓") for x in look_lines)
        if look_changed:
            if plan.get("keep"):
                try:
                    done.append(str(self.look_keep(pid, say=False).get("line") or ""))  # type: ignore[attr-defined]
                except StudioError:
                    pass
            elif any(w in " ".join(look_lines) for w in ("자막", "효과음", "원래 소리", "배경음악 크기")):
                extra["keep"] = {"pid": pid}
        # 4) 무거운 일 하나: 말 바꾸기 > 예전 목소리 > 목소리 다시 > 빠르기 > 바뀐 장면 다시 만들기
        speed = float(plan.get("speed") or 0)
        job: str | None = None
        q = self.state.project(pid) or {}  # type: ignore[attr-defined]
        if lines:
            r = self.edit_lines(pid, lines)  # type: ignore[attr-defined]
            job = r.get("job") or ""
            done.append("✓ 말(자막)을 바꿨어요: " + ", ".join(f"{e['i'] + 1}번" for e in lines)
                        + (" — 바뀐 장면 목소리를 새로 읽고 영상까지 다시 만들어요" if job else ""))
            if not job:
                self.resume_video(pid)
        elif plan.get("voice_back"):
            try:
                done += self.voice_back([pid])  # type: ignore[attr-defined]
            except StudioError as e:
                done.append(f"⚠ {e}")
            pend = self.jobs.pending(ref=pid)  # type: ignore[attr-defined]
            job = pend.id if pend else None
        elif plan.get("voice_redo") and q.get("voice"):
            had_video = bool(q.get("video"))
            j = self.run_stage(pid, "voice", feedback="같은 목소리로 다시 녹음",  # type: ignore[attr-defined]
                               mode="fresh", then="edit" if had_video else "")
            job = j.id
            who = str((self.state.settings().get("auto") or {}).get("voice") or "").replace("일레븐랩스 ", "")  # type: ignore[attr-defined]
            done.append(f"✓ 같은 목소리{f'({who})' if who else ''}로 다시 녹음하고 영상까지 다시 만들어요. "
                        "다른 목소리로 바꾸시려면 '목소리 바꿔 줘'라고 해 주세요")
        elif 0.5 <= speed <= 2.0:
            r = self.set_speed(pid, speed)  # type: ignore[attr-defined]
            job = r.get("job") or ""
            done.append(f"✓ 빠르기를 {speed:g}배로 바꿔요")
        elif (scene_ch or need_draw or restructured or look_changed) and q.get("video"):
            if need_draw:
                done.append("새 그림이 필요한 장면은 그림부터 그려요")
            job = self.rerender(pid).get("job") if not need_draw else self._draw_then_render(pid, need_draw)  # type: ignore[attr-defined]
            done.append("✓ 바뀐 장면만 다시 만들어요")
        elif need_draw:
            self._visual_job(pid, "고친 장면 그림 그리기", need_draw, draw=True)  # type: ignore[attr-defined]
        # 5) 썸네일(무거운 일이 끝난 뒤에) → 새 후보를 실제로 짜고 그려서 고르기로. 고를 때만 이 영상 썸네일이 바뀐다
        #    (0.7.8: '썸네일 다른 거 만들어 봐'에 '아직 못 해요'라고 답하던 것을 고침)
        tt = str(plan.get("thumb_text") or "").strip()
        if tt and "footage" in p:           # 직접 찍은 영상(내 영상) 카드는 연출안이 없어 새 후보를 못 짠다: 솔직하게 알린다
            from .picks import FOOT_THUMB
            self._wish(pid, tt, ["내 영상 카드 썸네일 새 후보 만들기"], source)
            done.append(f"⚠ {FOOT_THUMB} (바라신 것으로 적어 뒀어요)")
        elif tt:
            self._then(job, lambda: self.pick_start(pid, "thumb", tt, None, "", "", [pid], source, mid), pid)  # type: ignore[attr-defined]
            done.append("✓ 썸네일 새 후보를 만들어요. 다 되면 고르는 화면을 열어 드려요")
        # 6) 고를 것: 후보를 실제로 만들어 고르기 화면으로(무거운 일이 있으면 끝난 뒤에)
        from .picks import KIND_KO
        for x in (plan.get("picks") or [])[:3]:
            kind = str(x.get("kind") or "")
            if kind not in KIND_KO:
                continue
            raw = int(x.get("scene") or 0)
            sc_i = num(raw) if raw > 0 else None
            if raw > 0 and sc_i is None:
                done.append(f"⚠ {raw}번 장면은 뺀 장면이라 {KIND_KO[kind]} 후보를 만들지 않았어요")
                continue

            def start(kind: str = kind, x: dict[str, Any] = x, sc_i: int | None = sc_i) -> None:
                self.pick_start(pid, kind, str(x.get("want") or ""), sc_i, str(x.get("dir") or ""),  # type: ignore[attr-defined]
                                str(x.get("aspect") or ""), [pid], source, mid)
            if job:
                self._then(job, start, pid)
                done.append(f"🎧 {KIND_KO[kind]} 후보는 지금 작업이 끝나면 만들어서 고르는 화면을 열어 드려요")
            else:
                try:
                    start()
                    done.append(f"{'🎧' if kind in ('voice', 'music', 'music_level', 'orig_level', 'sfx_level') else '👀'} "
                                f"{KIND_KO[kind]} 후보를 만드는 중이에요. 다 되면 고르는 화면을 열어 드려요")
                except StudioError as e:
                    done.append(f"⚠ {KIND_KO[kind]}: {e}")
        return done

    def _fix_look(self, pid: str, plan: dict[str, Any], app: Any = None) -> list[str]:
        """소리·자막을 정확히 말씀하신 대로(고를 게 없는 것). 연출안의 mix·caption 에 적는다."""
        p = self.state.project(pid) or {}  # type: ignore[attr-defined]
        d = p.get("direction")
        want_any = any(str(plan.get(k) or "") for k in ("music", "music_track", "orig", "sfx")) or any(
            str((plan.get("caption") or {}).get(k) or "") for k in ("color", "hl"))
        if not want_any:
            return []
        if not isinstance(d, dict) or not d.get("scenes"):
            return ["⚠ 장면(연출안)이 생긴 뒤에 소리·자막 모양을 바꿀 수 있어요"]
        out: list[str] = []
        cfg_video = ((app.cfg if app is not None else self._cfg()) or {}).get("video") or {}  # type: ignore[attr-defined]
        base = LK.merged(cfg_video, None)["mix"]
        mix: dict[str, Any] = {}
        clear_scene_orig = False
        if plan.get("music") == "off":
            mix["music"] = "off"
            out.append("✓ 배경음악을 뺐어요")
        elif plan.get("music") == "on":
            mix["music"] = "on"
            out.append("✓ 배경음악을 다시 넣었어요")
        track = str(plan.get("music_track") or "").strip()
        if track:
            try:
                song = sfx.find_song(V.bgm_dir(app or self.app()), track)  # type: ignore[attr-defined]
            except Exception:
                song = None
            if song:
                mix.update(music="on", music_file=song["file"])
                out.append(f"✓ 배경음악을 '{song.get('title') or song['file']}'(으)로 바꿨어요")
            else:
                out.append(f"⚠ '{track}' 곡을 곡 목록에서 찾지 못했어요. '배경음악 바꿔 줘'라고 하시면 후보를 들려 드려요")
        if plan.get("orig") == "off":
            if E.foot_scenes(d):
                mix["orig"] = 0.0
                clear_scene_orig = True
                out.append("✓ 대표님 영상 원래 소리를 껐어요")
            else:
                out.append("⚠ 이 영상에는 대표님이 찍은 영상 장면이 없어요")
        elif plan.get("orig") == "on":
            if E.foot_scenes(d):
                mix["orig"] = base["orig"] if base["orig"] > 0 else LK.ORIG_DEFAULT
                clear_scene_orig = True
                out.append("✓ 대표님 영상 원래 소리를 다시 켰어요")
        if plan.get("sfx") == "off":
            mix["sfx"] = 0.0
            out.append("✓ 효과음을 뺐어요")
        elif plan.get("sfx") == "on":
            mix["sfx"] = base["sfx"] if base["sfx"] > 0 else LK.SFX_DEFAULT
            out.append("✓ 효과음을 다시 넣었어요")
        cap_in = plan.get("caption") or {}
        cap: dict[str, Any] = {}
        c = LK.clean_color(cap_in.get("color"))
        if c:
            cap["color"] = c
            out.append(f"✓ 자막 글자색을 {LK.color_ko(c)}(으)로 바꿨어요")
        hcol = LK.clean_color(cap_in.get("hl"))
        if hcol:
            cap["hl"] = hcol
            out.append(f"✓ 자막 강조색을 {LK.color_ko(hcol)}(으)로 바꿨어요")
        if mix or cap:
            def put(q: dict[str, Any]) -> None:
                dd = q["direction"]
                if mix:
                    E.set_mix(dd, mix)
                if clear_scene_orig:
                    E.set_scene_orig(dd, E.foot_scenes(dd), None)
                if cap:
                    E.set_caption(dd, cap)
                self._mark_changed(q)  # type: ignore[attr-defined]
            self.state.update_project(pid, put)  # type: ignore[attr-defined]
        return out

    def _then(self, job_id: str | None, fn: Any, pid: str = "") -> None:
        """작업이 끝나면(이어서 시작한 작업까지) fn 을 한 번 한다. 못 하면 그 까닭을 편집실 대화에 남긴다."""
        def tell(e: Exception) -> None:
            if pid:
                self._chat_say(pid, f"⚠ {e}")  # type: ignore[attr-defined]

        if not job_id:
            try:
                fn()
            except StudioError as e:
                tell(e)
            return

        def wait() -> None:
            end = time.time() + 3 * 3600
            while time.time() < end:
                busy = [j for j in self.jobs.public(1.0, limit=60)  # type: ignore[attr-defined]
                        if j["id"] == job_id and j["status"] in ("queued", "running")]
                if not busy and not (pid and self.jobs.pending(ref=pid)):  # type: ignore[attr-defined]
                    break
                time.sleep(1.5)
            try:
                fn()
            except StudioError as e:
                tell(e)
            except Exception as e:                     # 화면에 남기고 넘어간다(다른 일은 막지 않는다)
                tell(StudioError(str(e)[:160] or type(e).__name__))
        threading.Thread(target=wait, daemon=True).start()

    def _draw_then_render(self, pid: str, scenes: list[int]) -> str:
        """새 그림이 필요한 장면을 그린 뒤 바뀐 장면만 다시 만든다."""
        j = self._visual_job(pid, "고친 장면 그림 그리기", scenes, draw=True)  # type: ignore[attr-defined]
        self._after(j.id, lambda: self.rerender(pid))  # type: ignore[attr-defined]
        return j.id

    def _after(self, job_id: str | None, fn: Any) -> None:
        """작업이 끝나면 fn 을 한다(작업이 없으면 바로)."""
        if not job_id:
            try:
                fn()
            except StudioError:
                pass
            return

        def wait() -> None:
            end = time.time() + 3 * 3600
            while time.time() < end:
                busy = [j for j in self.jobs.public(1.0, limit=60)  # type: ignore[attr-defined]
                        if j["id"] == job_id and j["status"] in ("queued", "running")]
                if not busy:
                    break
                time.sleep(2)
            for _ in range(30):                     # 이어서 시작한 작업(목소리 → 영상)이 있으면 그것도 기다린다
                try:
                    fn()
                    return
                except StudioError:
                    time.sleep(5)
        threading.Thread(target=wait, daemon=True).start()


def _probe_seconds(path: Path) -> float:
    """영상 길이(초). 0.7.2: ffprobe 대신 프로그램에 들어 있는 ffmpeg 로 잰다(대표님 PC 에는 ffprobe 가 없다)."""
    try:
        return float(qa.probe(path).get("duration") or 0)
    except Exception:
        return 0.0


def _clock(sec: Any) -> str:
    try:
        s = int(round(float(sec)))
    except (TypeError, ValueError):
        return "0:00"
    return f"{s // 60}:{s % 60:02d}"


def video_meta(target: Path) -> dict[str, Any]:
    """붙인 영상의 길이·크기와 처음부터 끝까지 고루 뽑은 장면 6장(0.7.2).
    한 번 만든 것은 옆 파일(<이름>.info.json)에 남겨 다시 쓴다(영상 파일이 바뀌면 다시 만든다)."""
    side = target.with_name(target.stem + ".info.json")
    st = target.stat()
    sig = f"{st.st_size}:{int(st.st_mtime)}:2"
    old = read_json(side)
    if (isinstance(old, dict) and old.get("sig") == sig
            and all((target.parent / Path(str(x)).name).is_file() for x in old.get("frames") or [])):
        return old
    info = qa.probe(target)
    secs = float(info.get("duration") or 0)
    frames: list[str] = []
    times: list[float] = []
    for k, frac in enumerate(VID_FRAMES if secs > 0 else VID_FRAMES[:1]):
        out = target.with_name(f"{target.stem}_f{k + 1}.jpg")
        t = round(secs * frac, 2) if secs > 0 else 0.0
        try:
            media.run_ffmpeg(["-ss", f"{t:.2f}", "-i", str(target), "-frames:v", "1",
                              "-vf", "scale='min(1280,iw)':-2", "-q:v", "4", str(out)])
            if out.exists():
                frames.append(f"{CHAT_SUB}/{out.name}")
                times.append(round(t, 1))
        except Exception:
            pass
    meta = {"sig": sig, "seconds": round(secs, 1), "frames": frames, "times": times,
            "w": int(info.get("width") or 0), "h": int(info.get("height") or 0)}
    try:
        write_json(side, meta)
    except OSError:
        pass
    return meta


def _norm_title(text: Any) -> str:
    from .engine import _norm_title as nt

    return nt(text)
