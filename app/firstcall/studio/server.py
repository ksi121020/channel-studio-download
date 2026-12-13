"""스튜디오 화면을 띄우는 작은 웹 서버.

이 PC 안(127.0.0.1)에서만 열리고, 켤 때마다 새로 만든 열쇠(토큰)가 있어야 들어올 수 있다.
인터넷으로 나가는 주소가 아니라서 다른 사람은 볼 수 없다.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from .. import __version__
from .. import bundles as B
from .. import compliance, media, release
from ..config import ROOT, Paths
from .engine import APP_TITLE, Studio
from .devices import COOKIE as DEVICE_COOKIE
from .hub import Hub
from .notify import NotifyError
from .meeting import field_name
from .state import (DIRECTION_FIELDS, DIRECTION_ROWS, FORMAT_KO, KINDS, PLATFORM_KO, PLATFORMS, STAGE_KO, STAGES,
                    StudioError, now_iso)
from .state import read_json, write_json

STATIC = Path(__file__).parent / "static"
STATIC3 = Path(__file__).parent / "static3"   # 0.5.0 새 화면(3안), PC·휴대폰 같이
APP_NAME = "firstcall-studio"
COOKIE = "fc_studio"
IDLE_EXIT_SECONDS = 20 * 60          # 창을 닫고 이만큼 지나면 스스로 꺼진다
FILE_DIR_RE = re.compile(r"^([PM]\d{8}-\d{2}|_test|_thumb)$")   # 0.7.1: _thumb = 썸네일 디자인 그림·견본·참고 사진
FILE_SUBDIRS = ("board", "img", "thumbs", "blog", "chat", "pick")  # 0.5.1: 연출안 미리 보기, 장면 그림, 썸네일 · 0.5.2: 블로그 사진 · 0.6.3: 대화에 붙인 파일 · 0.7.3 고르기 후보
NAME_RE = re.compile(r"^[^/\\:*?\"<>|]+$")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon",
         ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
         ".otf": "font/otf", ".mp4": "video/mp4", ".wav": "audio/wav", ".mp3": "audio/mpeg",
         ".json": "application/json; charset=utf-8", ".md": "text/plain; charset=utf-8",
         ".txt": "text/plain; charset=utf-8", ".svg": "image/svg+xml",
         ".webmanifest": "application/manifest+json", ".mov": "video/quicktime", ".m4v": "video/mp4",
         ".webm": "video/webm"}
MAX_BODY = 2 * 1024 * 1024

DENIED_PAGE = """<!doctype html><meta charset="utf-8"><title>채널 스튜디오</title>
<body style="font-family:'Malgun Gothic',sans-serif;background:#13203A;color:#fff;padding:48px;line-height:1.7">
<h1 style="color:#FFC83D">이 창으로는 들어올 수 없어요</h1>
<p>스튜디오는 켤 때마다 새 열쇠를 만들어요. 이 창을 닫고 <b>studio.bat</b>(또는 바탕 화면의
'채널 스튜디오')을 다시 눌러 주세요.</p></body>"""


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128      # 0.6.3: 화면 파일을 한꺼번에 받을 때 대기열(기본 5)이 넘쳐 502 가 나던 문제
    allow_reuse_address = os.name != "nt"     # 윈도우에서는 같은 포트에 두 번 열리지 않게

    hub: Hub
    token: str
    port: int
    last_seen: float

    @property
    def studio(self) -> Studio:
        """첫 묶음(첫콜막콜)의 작업실."""
        return self.hub.first


def _int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------- API
Route = Callable[[Studio, "re.Match[str]", dict[str, list[str]], dict[str, Any]], Any]
ROUTES: list[tuple[str, "re.Pattern[str]", Route]] = []


def route(method: str, pattern: str) -> Callable[[Route], Route]:
    def deco(fn: Route) -> Route:
        ROUTES.append((method, re.compile(f"^{pattern}$"), fn))
        return fn
    return deco


ID = r"([A-Z]\d{8}-\d{2})"


@route("GET", "/api/state")
def _state(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.snapshot(_int((q.get("since") or ["0"])[0]))


@route("GET", "/api/live")
def _live(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.live_view()


@route("POST", "/api/launch/now")
def _launch_now(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.launch_now(str(b.get("publish_at") or "")).id}


@route("POST", f"/api/meeting/{ID}/minutes")
def _meeting_minutes(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.meeting_minutes(m.group(1)).id}


@route("GET", "/api/roadmap")
def _roadmap(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.roadmap_info()


@route("POST", "/api/roadmap/build")
def _roadmap_build(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.roadmap_build(_int(b.get("every_days")), str(b.get("start") or "")).id}


@route("POST", "/api/roadmap/save")
def _roadmap_save(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.roadmap_save(b)


@route("POST", "/api/roadmap/cards")
def _roadmap_cards(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.roadmap_to_cards([str(x) for x in (b.get("dates") or [])])


@route("GET", "/api/voice/library")
def _voice_library(s: Studio, m: Any, q: dict, b: dict) -> Any:
    g = lambda k: (q.get(k) or [""])[0]
    return s.voice_library(g("provider"), g("q"), g("gender"), g("age"), _int(g("page")), g("fresh") == "1")


@route("POST", "/api/voice/audition")
def _voice_audition(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.voice_audition(list(b.get("items") or []), str(b.get("text") or "")).id}


@route("POST", "/api/voice/use")
def _voice_use(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.voice_use(dict(b.get("item") or {}))


@route("GET", "/api/meta")
def _meta(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"stages": [{"key": k, "name": STAGE_KO[k]} for k in STAGES],
            "formats": FORMAT_KO, "kinds": list(KINDS),
            "platforms": [{"key": k, "name": PLATFORM_KO[k]} for k in PLATFORMS],
            "rules": {r["id"]: {"why": r["why"], "fix": r["fix"], "level": r["level"],
                                "level_name": compliance.LEVEL_KO[r["level"]], "patterns": len(r.get("patterns") or [])}
                      for r in compliance.COMMON_RULES + compliance.SELLER_RULES + [compliance.CUSTOM_RULE]},
            "direction_fields": [{"key": k, "name": field_name(s.profile, k, n), "kind": t,
                                  "cols": [{"key": c, "name": cn} for c, cn in DIRECTION_ROWS.get(k, [])]}
                                 for k, n, t in DIRECTION_FIELDS]}


@route("POST", "/api/research/start")
def _research(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.start_research().id}


@route("GET", f"/api/report/{ID}")
def _report(s: Studio, m: Any, q: dict, b: dict) -> Any:
    r = s.state.report(m.group(1))
    if not r:
        raise StudioError("보고서를 찾지 못했어요.")
    return r


@route("POST", "/api/meeting/new")
def _meeting_new(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.new_meeting(str(b.get("report_id") or ""))


@route("GET", f"/api/meeting/{ID}")
def _meeting(s: Studio, m: Any, q: dict, b: dict) -> Any:
    mt = s.state.meeting(m.group(1))
    if not mt:
        raise StudioError("회의를 찾지 못했어요.")
    return mt


@route("POST", f"/api/meeting/{ID}/say")
def _meeting_say(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.meeting_say(m.group(1), str(b.get("text") or ""), b.get("files")).id}


# ---- 0.7.5 자비스가 부르는 회의방 문(대표님만 · 채널은 X-Bundle 로) · 자비스로 온 말의 할 일 '이대로 하기 · 안 하기'
@route("POST", "/api/jarvis/meeting")
def _jarvis_say(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.jarvis_say(str(b.get("text") or ""), str(b.get("mid") or ""), b.get("new") is True, b.get("act") is True)


@route("GET", "/api/jarvis/meeting")
def _jarvis_meeting(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.jarvis_meeting((q.get("mid") or [""])[0])


@route("POST", f"/api/meeting/{ID}/held")
def _meeting_held(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.meeting_held(m.group(1), str(b.get("at") or ""), b.get("run") is True)


# ---- 0.6.3 회의방 오른쪽 업로드 계획 · 영상 고치기 대화 · 멈추기·이어서 · 기획 고치기
@route("GET", "/api/calendar")
def _calendar(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.calendar()


@route("POST", f"/api/projects/{ID}/fix")
def _project_fix(s: Studio, m: Any, q: dict, b: dict) -> Any:
    sc = b.get("scene")
    return s.fix_video(m.group(1), str(b.get("text") or ""), s._clean_files(m.group(1), b.get("files")),
                       _int(sc) if sc not in (None, "") else None)


# ---- 0.7.3 고르기(후보를 듣고 보고 고르기) · 앞으로도 이렇게
PICK = r"(K\d{3,5})"
REF = r"([PM]\d{8}-\d{2})"


@route("GET", f"/api/picks/{REF}/{PICK}")
def _pick_get(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.pick_get(m.group(1), m.group(2))


@route("POST", f"/api/picks/{REF}/{PICK}/choose")
def _pick_choose(s: Studio, m: Any, q: dict, b: dict) -> Any:
    targets = b.get("targets")
    return s.pick_choose(m.group(1), m.group(2), _int(b.get("option")),
                         [str(x) for x in targets][:12] if isinstance(targets, list) else None)


@route("POST", f"/api/picks/{REF}/{PICK}/again")
def _pick_again(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.pick_again(m.group(1), m.group(2))


@route("POST", f"/api/picks/{REF}/{PICK}/skip")
def _pick_skip(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.pick_skip(m.group(1), m.group(2))


@route("POST", f"/api/projects/{ID}/look/keep")
def _look_keep(s: Studio, m: Any, q: dict, b: dict) -> Any:
    what = str(b.get("what") or "")
    return s.look_keep(m.group(1), what=what if what in ("caption", "music_level", "orig_level", "sfx_level") else "")


@route("POST", f"/api/projects/{ID}/pause")
def _project_pause(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.pause_video(m.group(1), str(b.get("why") or "대표님이 고치는 중이에요"))


@route("POST", f"/api/projects/{ID}/resume")
def _project_resume(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.resume_video(m.group(1), start=b.get("start") is not False)


@route("POST", f"/api/projects/{ID}/plan_edit")
def _project_plan_edit(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.plan_edit(m.group(1), b)


@route("POST", f"/api/meeting/{ID}/delete")
def _meeting_delete(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.delete_meeting(m.group(1))


@route("POST", f"/api/meeting/{ID}/draft")
def _meeting_draft(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.draft_direction(m.group(1)).id}


@route("POST", f"/api/meeting/{ID}/finalize")
def _meeting_finalize(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.finalize_meeting(m.group(1)).id}


@route("GET", "/api/direction")
def _direction(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.state.direction()


@route("POST", "/api/direction")
def _direction_save(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.save_direction(b.get("body") or {})


@route("POST", "/api/direction/confirm")
def _direction_confirm(s: Studio, m: Any, q: dict, b: dict) -> Any:
    if isinstance(b.get("body"), dict):          # 화면에서 고치던 내용을 먼저 저장하고 확정
        s.save_direction(b["body"])
    return s.confirm_direction()


@route("POST", "/api/direction/reopen")
def _direction_reopen(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.reopen_direction()


@route("POST", "/api/permission")
def _permission(s: Studio, m: Any, q: dict, b: dict) -> Any:
    def flag(key: str) -> bool | None:
        return bool(b[key]) if key in b and b[key] is not None else None
    return s.set_permission(flag("produce"), flag("upload"))


@route("POST", "/api/projects")
def _project_new(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.new_project(b)


@route("POST", "/api/projects/suggest")
def _project_suggest(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.suggest_topics().id}


@route("GET", "/api/suggestions")
def _suggestions(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.suggestions()


@route("GET", f"/api/projects/{ID}")
def _project(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.project_detail(m.group(1))


@route("POST", f"/api/projects/{ID}/run")
def _project_run(s: Studio, m: Any, q: dict, b: dict) -> Any:
    scene = b.get("scene")
    job = s.run_stage(m.group(1), str(b.get("stage") or ""), str(b.get("feedback") or ""),
                      _int(scene) if scene is not None else None,
                      "review" if b.get("mode") == "review" else "write", str(b.get("publish_at") or ""))
    return {"job": job.id}


@route("POST", f"/api/projects/{ID}/approve")
def _project_approve(s: Studio, m: Any, q: dict, b: dict) -> Any:
    ticks = b.get("ticks") if isinstance(b.get("ticks"), dict) else {}
    thumb = b.get("thumb")
    s.approve_stage(m.group(1), str(b.get("stage") or ""), ticks, _int(thumb) if thumb is not None else None)
    return s.project_detail(m.group(1))


# ---- 0.5.1 편집실: 장면 고치기, 말로 고치기, 썸네일, 쇼츠 뽑기
@route("POST", f"/api/projects/{ID}/scene")
def _project_scene(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.scene_edit(m.group(1), _int(b.get("i")), b.get("changes") if isinstance(b.get("changes"), dict) else {})


@route("POST", f"/api/projects/{ID}/scene/redraw")
def _project_redraw(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.scene_redraw(m.group(1), _int(b.get("i")), str(b.get("prompt") or ""))


@route("POST", f"/api/projects/{ID}/talk")
def _project_talk(s: Studio, m: Any, q: dict, b: dict) -> Any:
    sc = b.get("scene")
    return s.direction_talk(m.group(1), str(b.get("text") or ""), _int(sc) if sc not in (None, "") else None)


@route("POST", f"/api/projects/{ID}/rerender")
def _project_rerender(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.rerender(m.group(1))


@route("POST", f"/api/projects/{ID}/speed")
def _project_speed(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.set_speed(m.group(1), b.get("speed"))


@route("POST", f"/api/projects/{ID}/upload/fix")
def _project_upload_fix(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.upload_fix(m.group(1), str(b.get("what") or ""))


@route("POST", f"/api/projects/{ID}/lines")
def _project_lines(s: Studio, m: Any, q: dict, b: dict) -> Any:
    lines = [x for x in (b.get("lines") or []) if isinstance(x, dict)][:60]
    force = [_int(x) for x in (b.get("force") or [])][:60]
    return s.edit_lines(m.group(1), lines, force=force)


@route("POST", f"/api/projects/{ID}/thumb")
def _project_thumb(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.thumb_choose(m.group(1), _int(b.get("i")))


@route("POST", f"/api/projects/{ID}/thumbs")
def _project_thumbs(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.thumbs_remake(m.group(1), str(b.get("text") or ""))


@route("GET", "/api/thumbstyle")
def _thumbstyle(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.thumbstyle()


@route("POST", "/api/thumbstyle")
def _thumbstyle_save(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.thumbstyle_save({k: b[k] for k in ("design", "rules") if k in b})


@route("POST", "/api/thumbstyle/suggest")
def _thumbstyle_suggest(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.thumbstyle_suggest(b.get("accept") is True)


@route("POST", "/api/thumbstyle/samples")
def _thumbstyle_samples(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.thumbstyle_samples().id}


@route("POST", "/api/thumbstyle/analyze")
def _thumbstyle_analyze(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.thumbstyle_analyze().id}


@route("POST", "/api/thumbstyle/ref/delete")
def _thumbstyle_ref_delete(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.thumbstyle_ref_delete(str(b.get("name") or ""))


@route("POST", f"/api/projects/{ID}/shorts")
def _project_shorts(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.shorts_from_long(m.group(1), redo=b.get("redo") is True)


@route("POST", f"/api/projects/{ID}/shape")
def _project_shape(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.set_shape(m.group(1), str(b.get("shape") or ""))


@route("POST", "/api/meeting/plan")
def _plan_meeting(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.plan_meeting(b)


@route("POST", f"/api/meeting/{ID}/plan/confirm")
def _plan_confirm(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.confirm_plan(m.group(1), b)


@route("POST", f"/api/meeting/{ID}/cards")
def _meeting_cards(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.meeting_cards(m.group(1)).id}


@route("POST", f"/api/meeting/{ID}/picture")
def _meeting_picture(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.meeting_picture(m.group(1), str(b.get("text") or ""), str(b.get("ref") or "")).id}


@route("POST", f"/api/meeting/{ID}/picture/use")
def _meeting_picture_use(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.meeting_picture_use(m.group(1), str(b.get("name") or ""), str(b.get("pid") or ""),
                                 str(b.get("use") or ""), _int(b.get("scene") or 0))


@route("POST", "/api/footage/new")
def _footage_new(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.footage_new(b)


@route("POST", f"/api/footage/{ID}/start")
def _footage_start(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.footage_start(m.group(1)).id}


@route("POST", "/api/fonts/install")
def _fonts_install(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.install_fonts().id}


@route("GET", "/api/fonts")
def _fonts(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.fonts_info()


@route("GET", "/api/viral")
def _viral(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.state.viral()


@route("POST", f"/api/projects/{ID}/script")
def _project_script(s: Studio, m: Any, q: dict, b: dict) -> Any:
    s.save_script(m.group(1), b.get("script") if isinstance(b.get("script"), dict) else {})
    return s.project_detail(m.group(1))


@route("POST", f"/api/projects/{ID}/auto")
def _project_auto(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.project_auto(m.group(1), bool(b.get("on")))


@route("POST", f"/api/projects/{ID}/delete")
def _project_delete(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.delete_project(m.group(1))


@route("POST", f"/api/projects/{ID}/restart")
def _project_restart(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.restart_project(m.group(1), b)


@route("POST", f"/api/projects/{ID}/archive")
def _project_archive(s: Studio, m: Any, q: dict, b: dict) -> Any:
    s.archive_project(m.group(1), bool(b.get("archived", True)))
    return {"ok": True}


@route("GET", f"/api/projects/{ID}/preview")
def _project_preview(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.schedule_preview(m.group(1), (q.get("publish_at") or [""])[0])


@route("GET", "/api/performance")
def _performance(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.performance()


@route("POST", "/api/performance/refresh")
def _performance_refresh(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.refresh_performance().id}


@route("POST", "/api/settings")
def _settings(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.save_settings(b)


# ---- 묶음 설정, 계정 연결, 다른 곳에도 올리기
@route("POST", "/api/bundle/template")
def _bundle_template(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.change_template(b.get("template"), b.get("kind"))       # 0.6.0: 잘못 고른 틀 바로잡기


@route("POST", "/api/bundle")
def _bundle_save(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.save_bundle(b)


@route("POST", "/api/connect/youtube")
def _connect_youtube(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.connect_youtube().id}


@route("POST", "/api/disconnect/youtube")
def _disconnect_youtube(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.disconnect_youtube()


@route("POST", "/api/connect/instagram")
def _connect_instagram(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.connect_instagram(str(b.get("token") or "")).id}


@route("GET", "/api/connect/instagram/choices")
def _instagram_choices(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"accounts": s.instagram_choices()}


@route("POST", "/api/connect/instagram/refind")
def _instagram_refind(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"accounts": s.instagram_refind()}


@route("POST", "/api/connect/instagram/test")
def _instagram_test(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.ig_upload_test(str(b.get("file") or "")).id}


@route("POST", "/api/connect/instagram/choose")
def _instagram_choose(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.choose_instagram(str(b.get("ig_id") or ""))


@route("POST", "/api/disconnect/instagram")
def _disconnect_instagram(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.disconnect_instagram()


@route("POST", f"/api/projects/{ID}/share")
def _share_generate(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.share_generate(m.group(1)).id}


@route("POST", f"/api/projects/{ID}/share/save")
def _share_save(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.share_save(m.group(1), b.get("texts") if isinstance(b.get("texts"), dict) else {})


@route("POST", f"/api/projects/{ID}/share/publish")
def _share_publish(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.share_publish(m.group(1), str(b.get("platform") or "")).id}


@route("POST", f"/api/projects/{ID}/share/mark")
def _share_mark(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.share_mark(m.group(1), str(b.get("platform") or ""), str(b.get("url") or ""), bool(b.get("posted", True)))


@route("GET", "/api/blog")
def _blog_status(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.blog_status()


@route("POST", "/api/blog/install")
def _blog_install(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.blog_install().id}


@route("POST", "/api/blog/login")
def _blog_login(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.blog_login().id}


@route("POST", f"/api/projects/{ID}/blog")
def _blog_write(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.blog_write(m.group(1), str(b.get("mode") or "")).id}


@route("GET", "/api/posts")
def _posts(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.posts()


@route("POST", "/api/voice")
def _voice(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.save_voice(b)


@route("POST", "/api/web/selftest")
def _web_selftest(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.web_selftest(str(b.get("shape") or "long")).id}


@route("POST", "/api/voice/clone")
def _voice_clone(s: Studio, m: Any, q: dict, b: dict) -> Any:
    """2026-12-06: 이 채널 output/_voice 폴더에 있는 녹음 파일로 대표님 목소리를 복제(일레븐랩스)하고 이 채널 목소리로 정한다."""
    return {"job": s.voice_clone(str(b.get("file") or ""), str(b.get("name") or "")).id}


@route("POST", "/api/voice/test")
def _voice_test(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.voice_test(str(b.get("text") or "")).id}


@route("GET", "/api/voice/test")
def _voice_test_info(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.voice_test_info()


@route("POST", "/api/auto")
def _auto(s: Studio, m: Any, q: dict, b: dict) -> Any:
    if "on" not in b and ("full" in b or "upload_after_check" in b):
        return s.set_auto_options(b)
    return s.set_auto(bool(b.get("on")))


@route("POST", "/api/auto/stop")
def _auto_stop(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.stop_auto(bool(b.get("now", True)))      # 자동 제작 멈추기(지금 하던 단계까지)


@route("POST", "/api/voice/samples")
def _voice_samples(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"job": s.voice_samples().id}


@route("GET", "/api/voice/samples")
def _voice_samples_info(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.voice_samples_info()


@route("POST", "/api/voice/choose")
def _voice_choose(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return s.choose_voice(str(b.get("id") or ""))


@route("POST", "/api/open")
def _open(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"path": s.open_folder(str(b.get("which") or ""))}


@route("POST", "/api/shortcut")
def _shortcut(s: Studio, m: Any, q: dict, b: dict) -> Any:
    return {"text": s.make_shortcut()}


# ---- 묶음 목록(관리실이 답한다)
HubRoute = Callable[[Hub, dict[str, list[str]], dict[str, Any]], Any]
def _nt(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except NotifyError as e:
        raise StudioError(str(e))


def _dev(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except ValueError as e:
        raise StudioError(str(e))


def _autostart(hub: Hub, on: bool) -> dict[str, Any]:
    """PC를 켜면 스튜디오가 저절로 켜지게(윈도우 '시작프로그램' 폴더에 짧은 실행 파일을 둔다). 대표님이 누를 때만."""
    if os.name != "nt":
        raise StudioError("윈도우 PC에서만 할 수 있어요.")
    folder = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    f = folder / "채널스튜디오_자동시작.cmd"
    if on:
        root = hub.root
        f.write_text("@echo off\r\nchcp 65001 >nul\r\n"
                     f'cd /d "{root}"\r\nset PYTHONUTF8=1\r\n'
                     f'start "" "{root / ".venv" / "Scripts" / "pythonw.exe"}" -m firstcall studio --no-window\r\n',
                     encoding="utf-8")
    else:
        f.unlink(missing_ok=True)
    return {"on": f.exists(), "path": str(f)}


def _tailscale_serve(hub: Hub) -> dict[str, Any]:
    """휴대폰 주소 켜기: 'tailscale serve --bg <포트>' 로 내 기기끼리만 닿는 https 주소를 만든다(대표님이 누를 때만)."""
    import shutil

    exe = shutil.which("tailscale") or ""
    if not exe and os.name == "nt":
        for cand in (r"C:\Program Files\Tailscale\tailscale.exe", r"C:\Program Files (x86)\Tailscale\tailscale.exe"):
            if Path(cand).is_file():
                exe = cand
                break
    if not exe:
        return {"note": "PC에 Tailscale 이 없어요. tailscale.com 에서 깔고 로그인한 뒤 다시 눌러 주세요.",
                "link": "https://tailscale.com/download"}
    port = int(getattr(hub, "port", 8765) or 8765)
    # 0.5.0.1: 먼저 상태를 본다(로그인 안 됨, HTTPS 인증서 꺼짐은 까닭과 고칠 곳을 바로 알려 준다)
    try:
        st0 = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=15, **media.no_window())
        info = json.loads(st0.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        info = {}
    if isinstance(info, dict) and info:
        if info.get("BackendState") not in (None, "Running"):
            return {"note": "PC의 Tailscale 이 로그인돼 있지 않거나 꺼져 있어요. Tailscale 앱에서 로그인·연결한 뒤 다시 눌러 주세요."}
        if "CertDomains" in info and not info.get("CertDomains"):
            return {"note": "Tailscale 관리 화면에서 'HTTPS 인증서(Enable HTTPS)'를 한 번 켜 줘야 해요. "
                            "아래 버튼으로 열어 켠 뒤 다시 눌러 주세요.",
                    "link": "https://login.tailscale.com/admin/dns"}
    try:
        run = subprocess.run([exe, "serve", "--bg", str(port)], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=45, **media.no_window())
    except subprocess.TimeoutExpired as e:
        raw = e.output or b""
        txt = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        link = re.search(r"https://login\.tailscale\.com/\S+", txt)
        if link:
            return {"note": "Tailscale 이 허용을 기다리고 있어요. 아래 버튼으로 열어 허용한 뒤 다시 눌러 주세요.",
                    "link": link.group(0)}
        return {"note": "Tailscale 이 45초 동안 답하지 않았어요. Tailscale 앱이 켜져 있는지 보고 다시 눌러 주세요."}
    except OSError as e:
        return {"note": f"Tailscale 을 부르지 못했어요({type(e).__name__}). Tailscale 앱이 켜져 있고 로그인돼 있는지 봐 주세요."}
    out = (run.stdout or "") + (run.stderr or "")
    link = re.search(r"https://login\.tailscale\.com/\S+", out)
    if run.returncode != 0 or (link and "enable" in out.lower()):
        return {"note": "Tailscale 에서 'HTTPS 주소(serve)'를 한 번 켜 줘야 해요. 아래 버튼으로 열어 허용한 뒤 다시 눌러 주세요."
                if link else f"Tailscale 이 거절했어요: {out.strip()[:200]}", "link": link.group(0) if link else ""}
    try:
        st = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=15, **media.no_window())
        dns = str((json.loads(st.stdout or "{}").get("Self") or {}).get("DNSName") or "").rstrip(".")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        dns = ""
    if not dns:
        return {"note": "주소는 켰는데 이름을 읽지 못했어요. Tailscale 앱에서 이 PC 이름을 확인해 주세요."}
    return {"url": f"https://{dns}/"}


def _autostart_state(hub: Hub) -> dict[str, Any]:
    folder = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return {"on": (folder / "채널스튜디오_자동시작.cmd").exists(), "windows": os.name == "nt"}


HUB_ROUTES: dict[tuple[str, str], HubRoute] = {
    ("GET", "/api/notify"): lambda hub, q, b: hub.notify.public(),
    ("POST", "/api/notify/settings"): lambda hub, q, b: _nt(lambda: hub.notify.save_settings(b)),
    ("POST", "/api/notify/telegram"): lambda hub, q, b: _nt(lambda: hub.notify.set_token(str(b.get("token") or ""))),
    ("POST", "/api/notify/pair"): lambda hub, q, b: _nt(hub.notify.start_pairing),
    ("POST", "/api/notify/test"): lambda hub, q, b: _nt(hub.notify.test),
    ("POST", "/api/notify/unlink"): lambda hub, q, b: _nt(hub.notify.unlink),
    ("POST", "/api/notify/bot-name"): lambda hub, q, b: _nt(lambda: hub.notify.set_bot_name(str(b.get("name") or ""))),
    ("POST", "/api/notify/ack"): lambda hub, q, b: (hub.notify.ack(str(b.get("key") or "")), hub.notify.public())[1],
    ("POST", "/api/notify/check"): lambda hub, q, b: {"bundles": hub.check_connections(fresh=True), **hub.notify.public()},
    ("GET", "/api/gemini"): lambda hub, q, b: hub.first.gemini_status(fresh=bool((q.get("fresh") or [""])[0])),
    ("POST", "/api/gemini/key"): lambda hub, q, b: hub.first.gemini_save_key(str(b.get("key") or "")),
    ("GET", "/api/devices"): lambda hub, q, b: hub.devices.public(),
    ("POST", "/api/devices/pair"): lambda hub, q, b: hub.devices.start(),
    ("POST", "/api/devices/revoke"): lambda hub, q, b: _dev(lambda: hub.devices.revoke(str(b.get("id") or ""))),
    ("GET", "/api/autostart"): lambda hub, q, b: _autostart_state(hub),
    ("POST", "/api/autostart"): lambda hub, q, b: _autostart(hub, bool(b.get("on"))),
    ("POST", "/api/tailscale/serve"): lambda hub, q, b: _tailscale_serve(hub),
    ("GET", "/api/bundles"): lambda hub, q, b: hub.overview(),
    ("POST", "/api/bundles"): lambda hub, q, b: hub.create(b.get("name"), b.get("template"), b.get("kind")),
    ("POST", "/api/bundles/select"): lambda hub, q, b: hub.select(str(b.get("id") or "")),
    ("POST", "/api/names"): lambda hub, q, b: hub.name_chat(b.get("messages")),          # 새 채널 이름 같이 짓기
    ("GET", "/api/names"): lambda hub, q, b: hub.name_chat_result((q.get("id") or [""])[0]),
    # 0.5.3: 사람마다 볼 수 있는 채널(와이프 등). 대표님만 부를 수 있다(_member_hub 가 막는다)
    ("GET", "/api/people"): lambda hub, q, b: _people(hub),
    ("POST", "/api/people"): lambda hub, q, b: _dev(lambda: (hub.devices.add_person(b.get("name"), _bids(hub, b.get("bundles"))), _people(hub))[1]),
    ("POST", "/api/people/update"): lambda hub, q, b: _dev(lambda: (hub.devices.update_person(
        str(b.get("id") or ""), b.get("name") if "name" in b else None,
        _bids(hub, b.get("bundles")) if "bundles" in b else None), _people(hub))[1]),
    ("POST", "/api/people/remove"): lambda hub, q, b: _dev(lambda: (hub.devices.remove_person(str(b.get("id") or "")), _people(hub))[1]),
    ("POST", "/api/people/invite"): lambda hub, q, b: _dev(lambda: hub.devices.start(str(b.get("id") or ""))),
    # 배포판(2026-12-11): 처음 설정(키 넣기 → 유튜브 → 인스타·페북 → 첫 채널)과 새 판 받기
    ("GET", "/api/setup"): lambda hub, q, b: hub.setup.status(),
    ("POST", "/api/setup/key"): lambda hub, q, b: hub.setup.save_key(b.get("which"), b.get("key")),
    ("POST", "/api/setup/google"): lambda hub, q, b: hub.setup.save_google_client(b.get("text")),
    ("POST", "/api/setup/channel"): lambda hub, q, b: hub.setup.name_channel(b.get("name"), b.get("template"), b.get("kind")),
    ("POST", "/api/setup/skip"): lambda hub, q, b: hub.setup.skip(b.get("step")),
    ("POST", "/api/setup/done"): lambda hub, q, b: hub.setup.finish(),
    ("POST", "/api/setup/reopen"): lambda hub, q, b: hub.setup.reopen(),
    ("GET", "/api/update"): lambda hub, q, b: _update_status(hub),
    ("POST", "/api/update/check"): lambda hub, q, b: _upd(lambda: hub.updater.check() if hub.updater else _update_status(hub)),
    ("POST", "/api/update/now"): lambda hub, q, b: _upd(lambda: hub.updater.install() if hub.updater else _update_status(hub)),
    # 0.7.5 설정 백업(하루 한 번 원드라이브 등에 zip). 대표님만(PC 전체 설정)
    ("GET", "/api/backup"): lambda hub, q, b: _bk(lambda bk: bk.public(hub.root)),
    ("POST", "/api/backup"): lambda hub, q, b: _bk(lambda bk: bk.configure(
        hub.root, b.get("folder") if "folder" in b else None, b.get("on") if "on" in b else None)),
    ("POST", "/api/backup/now"): lambda hub, q, b: _bk(lambda bk: (bk.make(hub.root, hub.ids()), bk.public(hub.root))[1]),
    ("POST", "/api/backup/open"): lambda hub, q, b: _bk(lambda bk: bk.open_folder(hub.root)),
}


def _bk(fn: Callable[[Any], Any]) -> Any:
    from . import backup

    try:
        return fn(backup)
    except backup.BackupError as e:
        raise StudioError(str(e))


def _update_status(hub: Hub) -> dict[str, Any]:
    if hub.updater is None:
        return {"release": False, "current": __version__}
    return hub.updater.status()


def _upd(fn: Callable[[], Any]) -> Any:
    from ..release import UpdateError

    try:
        return fn()
    except UpdateError as e:
        raise StudioError(str(e))

ONLY_OWNER = "대표님만 할 수 있어요(PC 전체 설정이에요)."
# 채널 길이지만 PC 자체를 건드리는 일(폴더 열기·바탕화면 바로가기·블로그 도구 설치)은 대표님만
OWNER_PATHS = {"/api/open", "/api/shortcut", "/api/blog/install",
               "/api/jarvis/meeting"}          # 0.7.5: 자비스(대표님 비서)가 부르는 회의방 문도 대표님 기기만
NOT_YOURS = "이 채널은 볼 수 없어요. 대표님께 채널을 열어 달라고 해 주세요."


def _bids(hub: Hub, value: Any) -> list[str]:
    """화면이 보낸 채널 번호 가운데 실제로 있는 것만."""
    items = value if isinstance(value, list) else []
    return [str(x) for x in items if isinstance(x, str) and B.exists(hub.root, x)]


def _people(hub: Hub) -> dict[str, Any]:
    names = {r["id"]: r["name"] for r in hub.light()}
    pub = hub.devices.public()
    for person in pub["people"]:
        person["bundles"] = [{"id": b, "name": names.get(b, b)} for b in person.get("bundles", []) if b in names]
        person["devices"] = sum(1 for d in pub["devices"] if d.get("person") == person["id"])
    return {"people": pub["people"], "bundles": [{"id": k, "name": v} for k, v in names.items()]}


# ---------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "FirstcallStudio"
    server: Server

    def log_message(self, fmt: str, *args: Any) -> None:   # 콘솔이 없는 창에서 돌기 때문에 조용히
        pass

    # ---- 보내기
    def _send(self, code: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj: Any, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), TYPES[".json"])

    def _fail(self, code: int, msg: str) -> None:
        self._json({"error": msg}, code)

    # ---- 확인
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        if host in (f"127.0.0.1:{self.server.port}", f"localhost:{self.server.port}"):
            return True
        # 0.5.0: 휴대폰은 Tailscale(내 기기끼리만 닿는 주소)로 들어온다. tailscale serve 가 이 PC 안에서 넘겨준다
        return self._remote()

    def _remote(self) -> bool:
        """휴대폰처럼 바깥 기기에서 Tailscale 을 거쳐 들어온 요청인지(그런 요청은 기기 출입증이 있어야 한다)."""
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return False
        host = (self.headers.get("Host") or "").lower().split(":")[0]
        fwd = (self.headers.get("X-Forwarded-For") or "").strip()
        return host.endswith(".ts.net") or bool(self.headers.get("Tailscale-User-Login")) or fwd.startswith("100.")

    def _cookies(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k:
                out[k] = v
        return out

    def _authed(self) -> bool:
        c = self._cookies()
        if not self._remote() and secrets.compare_digest(c.get(COOKIE, ""), self.server.token):
            return True
        dev = c.get(DEVICE_COOKIE, "")
        return bool(dev) and self.server.hub.devices.check(dev)

    def _who(self) -> dict[str, Any]:
        """0.5.3: 누구인지. 대표님(PC 열쇠·대표님 기기)은 모든 채널, 초대한 사람은 정해 준 채널만."""
        c = self._cookies()
        if not self._remote() and secrets.compare_digest(c.get(COOKIE, ""), self.server.token):
            return {"owner": True, "person": "", "name": "대표님", "bundles": []}
        ident = self.server.hub.devices.identify(c.get(DEVICE_COOKIE, ""))
        if not ident:
            return {"owner": False, "person": "", "name": "", "bundles": []}
        if not ident["person"]:
            return {"owner": True, "person": "", "name": "대표님", "bundles": []}
        person = self.server.hub.devices.person(ident["person"]) or {}
        allowed = [b for b in person.get("bundles", []) if B.exists(self.server.hub.root, b)]
        return {"owner": False, "person": ident["person"], "name": str(person.get("name") or ""), "bundles": allowed}

    def _me(self, who: dict[str, Any]) -> dict[str, Any]:
        rows = self.server.hub.light()
        if not who["owner"]:
            rows = [r for r in rows if r["id"] in who["bundles"]]
        return {"owner": who["owner"], "name": who["name"], "person": who["person"], "bundles": rows}

    def _member_hub(self, method: str, path: str, query: dict, who: dict[str, Any]) -> None:
        """초대한 사람이 부를 수 있는 관리실 일만(자기 채널 목록·새 채널·이름 짓기·자기 채널 알림)."""
        hub, allowed = self.server.hub, set(who["bundles"])
        if (method, path) == ("GET", "/api/bundles"):
            ov = hub.overview()
            ov["bundles"] = [r for r in ov["bundles"] if r["id"] in allowed]
            ov["total"] = {"today_krw": sum(r["cost"]["today_krw"] for r in ov["bundles"]),
                           "month_krw": sum(r["cost"]["month_krw"] for r in ov["bundles"])}
            return self._json(ov)
        if (method, path) == ("POST", "/api/bundles"):
            b = self._body()
            info = hub.create(b.get("name"), b.get("template"), b.get("kind"))
            hub.devices.grant(who["person"], info["id"])          # 그 사람이 만든 채널은 그 사람 몫
            return self._json(info)
        if (method, path) == ("POST", "/api/bundles/select"):
            bid = str(self._body().get("id") or "")
            return self._json({"ok": True}) if bid in allowed else self._fail(403, NOT_YOURS)
        if path == "/api/names":
            fn = HUB_ROUTES[(method, path)]
            return self._json(fn(hub, query, self._body() if method == "POST" else {}))
        # 0.7.4: 자기 채널 알림 = 연결 끊김(conn) · 올리기 전 미리 알림(due) · 틱톡 딸깍 남은 것(tiktok)
        mine = lambda key: any(key.startswith(f"{k}:{b}:") for k in ("conn", "due", "tiktok") for b in allowed)  # noqa: E731
        if (method, path) == ("GET", "/api/notify"):
            alerts = [a for a in hub.notify.public().get("alerts", []) if mine(str(a.get("key", "")))]
            return self._json({"alerts": alerts, "telegram": {}, "settings": {}, "hc": {}, "history": [], "member": True})
        if (method, path) == ("POST", "/api/notify/ack"):
            key = str(self._body().get("key") or "")
            if not mine(key):
                return self._fail(403, NOT_YOURS)
            hub.notify.ack(key)
            return self._json({"alerts": [], "telegram": {}, "settings": {}, "hc": {}, "history": [], "member": True})
        return self._fail(403, ONLY_OWNER)

    def _read_raw(self) -> bool:
        """POST 본문을 먼저 다 읽어 둔다(중간에 거절해도 다음 요청이 꼬이지 않게)."""
        self._raw = b""
        n = _int(self.headers.get("Content-Length"))
        if n > MAX_BODY:
            self.close_connection = True
            self._fail(413, "보낸 내용이 너무 길어요.")
            return False
        if n > 0:
            self._raw = self.rfile.read(n)
        return True

    def _body(self) -> dict[str, Any]:
        if not self._raw:
            return {}
        try:
            data = json.loads(self._raw.decode("utf-8"))
        except ValueError:
            raise StudioError("보낸 내용을 읽지 못했어요.")
        return data if isinstance(data, dict) else {}

    # ---- 파일
    def _file(self, full: Path) -> None:
        try:
            size = full.stat().st_size
        except OSError:
            return self._fail(404, "파일이 없어요.")
        ctype = TYPES.get(full.suffix.lower(), "application/octet-stream")
        start, end, code = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if m and (m.group(1) or m.group(2)) and size > 0:
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            code = 206
        length = end - start + 1 if size else 0
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with open(full, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass          # 영상을 보다가 창을 닫거나 건너뛴 경우

    def _static(self, base: Path, name: str, allowed: tuple[str, ...]) -> None:
        if not NAME_RE.match(name) or ".." in name or Path(name).suffix.lower() not in allowed:
            return self._fail(404, "파일이 없어요.")
        full = base / name
        if not full.is_file():
            return self._fail(404, "파일이 없어요.")
        self._send(200, full.read_bytes(), TYPES.get(full.suffix.lower(), "application/octet-stream"))

    # ---- 요청 처리
    def do_GET(self) -> None:
        self._handle("GET")

    def do_HEAD(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        """0.5.1: 대표님이 찍은 영상 올리기. 큰 파일을 조금씩 받아 디스크에 바로 쓴다."""
        srv = self.server
        n = _int(self.headers.get("Content-Length"))

        def no(code: int, text: str) -> None:
            self.close_connection = True          # 본문을 읽지 않고 거절하므로 연결을 닫는다
            self._fail(code, text)
        try:
            if not self._host_ok():
                return no(403, "이 PC 안에서만 열 수 있어요.")
            if not self._authed():
                return no(401, "출입이 끊겼어요. 다시 등록해 주세요.")
            if self.headers.get("X-Studio") != "1":
                return no(403, "허용되지 않은 요청이에요.")
            url = urlparse(self.path)
            path, query = unquote(url.path), parse_qs(url.query)
            m = re.fullmatch(r"/api/footage/([A-Z]\d{8}-\d{2})/file", path)
            clone = path == "/api/voice/clone/file"          # 2026-12-06: 목소리 복제용 녹음 파일 올리기
            chat = re.fullmatch(r"/api/chat/([PM]\d{8}-\d{2})/file", path)   # 0.6.3: 회의방·편집실 대화에 사진·영상 붙이기
            ref = path == "/api/thumbstyle/ref"                 # 0.7.1: 참고 썸네일(좋아하는 썸네일 사진) 올리기
            if not m and not clone and not chat and not ref:
                return no(404, "없는 주소예요.")
            who = self._who()
            bid = self.headers.get("X-Bundle") or (query.get("b") or [""])[0] or \
                (B.FIRST if who["owner"] else (who["bundles"][0] if who["bundles"] else ""))
            if not who["owner"] and bid not in who["bundles"]:
                return no(403, NOT_YOURS)
            if not B.exists(srv.hub.root, bid):
                return no(404, "없는 묶음이에요.")
            if n <= 0 or n > 8 * 1024 ** 3:
                return no(413, "영상은 8GB까지 올릴 수 있어요.")
            studio = srv.hub.studio(bid)
            if ref:
                if n > 25 * 1024 ** 2:
                    return no(413, "참고 썸네일은 25MB까지 올릴 수 있어요.")
                try:
                    target = studio.thumbstyle_ref_target((query.get("name") or ["ref.jpg"])[0])
                except StudioError as e:
                    return no(400, str(e))
                data = self.rfile.read(n)
                if len(data) < n:
                    return no(400, "사진을 다 받지 못했어요. 다시 올려 주세요.")
                target.write_bytes(data)
                srv.last_seen = time.time()
                return self._json(studio.thumbstyle_ref_received(target))
            if chat:
                name = (query.get("name") or ["photo.jpg"])[0]
                if n > studio.chat_limit(name):
                    return no(413, "사진은 25MB, 영상은 1GB까지 붙일 수 있어요.")
                target = studio.chat_target(chat.group(1), name)
                part = target.with_name(target.name + ".part")
                left = n
                with open(part, "wb") as f:
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk:
                            break
                        f.write(chunk)
                        left -= len(chunk)
                if left > 0:
                    part.unlink(missing_ok=True)
                    return no(400, "파일을 다 받지 못했어요. 다시 붙여 주세요.")
                part.replace(target)
                srv.last_seen = time.time()
                return self._json(studio.chat_received(chat.group(1), target, name))
            if clone:
                if n > 60 * 1024 ** 2:
                    return no(413, "녹음 파일은 60MB까지 올릴 수 있어요.")
                ext = Path((query.get("name") or ["voice.m4a"])[0]).suffix.lower()
                target = studio.voice_sample_target(ext)
                data = self.rfile.read(n)
                if len(data) < n:
                    return no(400, "녹음 파일을 다 받지 못했어요. 다시 올려 주세요.")
                target.write_bytes(data)
                srv.last_seen = time.time()
                job = studio.voice_clone(target.name, (query.get("label") or [""])[0])
                return self._json({"job": job.id, "bytes": n})
            ext = Path((query.get("name") or ["video.mp4"])[0]).suffix.lower()
            target = studio.footage_target(m.group(1), ext)
            part = target.with_name(target.name + ".part")
            left = n
            with open(part, "wb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    f.write(chunk)
                    left -= len(chunk)
            if left > 0:
                part.unlink(missing_ok=True)
                return no(400, "영상을 다 받지 못했어요. 다시 올려 주세요.")
            part.replace(target)
            srv.last_seen = time.time()
            job = studio.footage_start(m.group(1), target.name)
            return self._json({"job": job.id, "bytes": n})
        except StudioError as e:
            no(400, str(e))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            srv.hub.log.error("영상 올리기 오류\n%s", traceback.format_exc())
            try:
                no(500, f"영상을 받다가 오류가 났어요({type(e).__name__}).")
            except Exception:
                pass

    def _handle(self, method: str) -> None:
        srv = self.server
        try:
            if method == "POST" and not self._read_raw():
                return
            if not self._host_ok():
                return self._fail(403, "이 PC 안에서만 열 수 있어요.")
            url = urlparse(self.path)
            path, query = unquote(url.path), parse_qs(url.query)
            if method == "GET":
                if path == "/api/ping":
                    return self._json({"app": APP_NAME, "version": __version__})
                if path in ("/", "/old"):
                    key = (query.get("k") or [""])[0]
                    if key and not self._remote() and secrets.compare_digest(key, srv.token):
                        return self._send(302, b"", TYPES[".html"], {
                            "Location": path, "Set-Cookie": f"{COOKIE}={srv.token}; Path=/; HttpOnly; SameSite=Strict"})
                    if not self._authed():
                        if self._remote():         # 휴대폰 처음: 6자리 숫자로 이 기기를 등록하는 화면
                            return self._send(200, (STATIC3 / "pair.html").read_bytes(), TYPES[".html"])
                        return self._send(403, DENIED_PAGE.encode("utf-8"), TYPES[".html"])
                    if path == "/old" and not self._who()["owner"]:
                        return self._send(302, b"", TYPES[".html"], {"Location": "/"})
                    page = STATIC / "index.html" if path == "/old" else STATIC3 / "index.html"
                    return self._send(200, page.read_bytes(), TYPES[".html"])
                if path in ("/manifest.webmanifest", "/sw.js"):
                    return self._static(STATIC3, path[1:], (".webmanifest", ".js"))
                if path.startswith("/s3/"):
                    return self._static(STATIC3, path[len("/s3/"):], (".js", ".css", ".png", ".svg", ".html"))
                if path.startswith("/static/"):
                    return self._static(STATIC, path[len("/static/"):], (".js", ".css", ".png", ".ico"))
                if path.startswith("/fonts/"):
                    return self._static(srv.hub.first.paths.fonts, path[len("/fonts/"):], (".otf",))
            if method == "POST" and path == "/api/pair/finish":
                if self.headers.get("X-Studio") != "1":
                    return self._fail(403, "허용되지 않은 요청이에요.")
                b = self._body()
                try:
                    tok = srv.hub.devices.finish(str(b.get("code") or ""), str(b.get("name") or ""),
                                                 self.headers.get("User-Agent") or "")
                except ValueError as e:
                    return self._fail(400, str(e))
                secure = "; Secure" if self._remote() else ""
                body = json.dumps({"ok": True}).encode("utf-8")
                return self._send(200, body, TYPES[".json"], {
                    "Set-Cookie": f"{DEVICE_COOKIE}={tok}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax{secure}"})
            if not self._authed():
                return self._fail(401, "열쇠가 맞지 않아요. 창을 닫고 studio.bat 으로 다시 열어 주세요.")
            if method == "POST" and self.headers.get("X-Studio") != "1":
                return self._fail(403, "허용되지 않은 요청이에요.")
            srv.last_seen = time.time()
            who = self._who()
            if method == "GET" and path == "/api/me":
                return self._json(self._me(who))
            if not who["owner"] and path in ("/api/restart", "/api/quit"):
                return self._fail(403, ONLY_OWNER)
            if method == "POST" and path == "/api/restart":
                # 0.5.1: 새 판을 깔았거나 멈춘 것 같을 때 스튜디오를 다시 켠다(돌고 있는 일이 있으면 끄지 않는다)
                if srv.hub.active():
                    return self._fail(400, "지금 돌고 있는 일이 있어요. 끝난 뒤에 다시 켜 주세요.")
                env = dict(os.environ, FIRSTCALL_TAKEOVER="1", PYTHONUTF8="1")
                subprocess.Popen([sys.executable, "-m", "firstcall", "studio", "--no-window", "--port", str(srv.port)],
                                 cwd=str(ROOT), env=env, close_fds=True, **media.no_window())
                return self._json({"ok": True, "note": "다시 켜는 중이에요. 10초쯤 뒤에 화면을 새로 고쳐 주세요."})
            if method == "POST" and path == "/api/quit":
                self._json({"ok": True})
                threading.Thread(target=lambda: (time.sleep(0.3), srv.shutdown()), daemon=True).start()
                return
            hub_fn = HUB_ROUTES.get((method, path))
            if hub_fn:
                if not who["owner"]:
                    return self._member_hub(method, path, query, who)
                return self._json(hub_fn(srv.hub, query, self._body() if method == "POST" else {}))
            # 어느 묶음의 일인지: 화면이 X-Bundle 로 알려 준다(파일 주소는 ?b=). 없으면 첫 묶음(초대한 사람은 자기 첫 채널)
            bid = self.headers.get("X-Bundle") or (query.get("b") or [""])[0] or \
                (B.FIRST if who["owner"] else (who["bundles"][0] if who["bundles"] else ""))
            if not who["owner"] and bid not in who["bundles"]:
                return self._fail(403, NOT_YOURS)
            if not who["owner"] and path in OWNER_PATHS:
                return self._fail(403, ONLY_OWNER)
            if not B.exists(srv.hub.root, bid):
                return self._fail(404, "없는 묶음이에요. 묶음 고르기 화면에서 다시 골라 주세요.")
            studio = srv.hub.studio(bid)
            if method == "GET" and path.startswith("/files/"):
                parts = path[len("/files/"):].split("/")
                if len(parts) == 3 and parts[1] in FILE_SUBDIRS and FILE_DIR_RE.match(parts[0]) \
                        and NAME_RE.match(parts[2]) and ".." not in parts[2]:
                    return self._file(studio.paths.output / parts[0] / parts[1] / parts[2])
                if len(parts) != 2 or not FILE_DIR_RE.match(parts[0]) or not NAME_RE.match(parts[1]) \
                        or ".." in parts[1]:
                    return self._fail(404, "파일이 없어요.")
                return self._file(studio.paths.output / parts[0] / parts[1])
            for meth, pattern, fn in ROUTES:
                if meth != method:
                    continue
                m = pattern.match(path)
                if m:
                    body = self._body() if method == "POST" else {}
                    out = fn(studio, m, query, body)
                    if path == "/api/state":      # 묶음 이름표와 '다른 묶음이 일하는 중인지'를 같이 보낸다
                        if who["owner"]:
                            out["bundles"] = srv.hub.light()
                            out["busy"] = srv.hub.active()
                        else:                      # 초대한 사람에게는 그 사람 채널만
                            out["bundles"] = [r for r in srv.hub.light() if r["id"] in who["bundles"]]
                            out["busy"] = any(srv.hub.studio(x).jobs.active() for x in who["bundles"])
                        out["me"] = {"owner": who["owner"], "name": who["name"]}
                    return self._json(out)
            self._fail(404, "없는 주소예요.")
        except StudioError as e:
            self._fail(400, str(e))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:  # 화면에는 짧게, 기록에는 자세히
            srv.hub.log.error("화면 요청 처리 오류 %s %s\n%s", method, self.path.split("?")[0], traceback.format_exc())
            try:
                self._fail(500, f"프로그램 오류가 났어요({type(e).__name__}: {str(e)[:200]}). logs 폴더에 기록했어요.")
            except Exception:
                pass


# ---------------------------------------------------------------------- 켜기
def serve(studio: "Studio | Hub", port: int = 8765, tries: int = 20) -> Server:
    """서버를 만든다(아직 돌리지는 않는다). 포트가 쓰이고 있으면 다음 번호를 쓴다.

    작업실(Studio) 하나를 주면 그것을 첫 묶음으로 삼아 관리실(Hub)을 만든다.
    """
    hub = studio if isinstance(studio, Hub) else Hub(first=studio)
    last: Exception | None = None
    for p in ([0] if port == 0 else range(port, port + tries)):
        try:
            srv = Server(("127.0.0.1", p), Handler)
        except OSError as e:
            last = e
            continue
        srv.hub = hub
        srv.token = secrets.token_urlsafe(24)
        srv.port = srv.server_address[1]
        srv.last_seen = time.time()
        return srv
    raise RuntimeError(f"스튜디오를 열 포트를 찾지 못했어요: {last}")


def _ping(port: Any) -> dict[str, Any] | None:
    """그 포트에 스튜디오가 켜져 있으면 그 스튜디오가 알려 주는 정보를, 아니면 None 을 돌려준다."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{int(port)}/api/ping", timeout=1.5) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data if isinstance(data, dict) and data.get("app") == APP_NAME else None
    except Exception:
        return None


def _alive(port: Any) -> bool:
    """스튜디오가 이미 켜져 있는지."""
    return _ping(port) is not None


def _ask(old: dict[str, Any], method: str, path: str) -> Any:
    """이미 켜져 있는 스튜디오에 요청을 보낸다(같은 PC 안에서, session.json 에 적힌 열쇠로)."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{int(old['port'])}{path}", method=method, data=b"" if method == "POST" else None,
        headers={"Cookie": f"{COOKIE}={old.get('token', '')}", "X-Studio": "1"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=4) as r:
        return json.loads(r.read().decode("utf-8") or "null")


def _retire(old: dict[str, Any], wait: float = 12.0) -> bool:
    """다른 판(프로그램을 새로 깔기 전에 켜 둔 것)의 스튜디오를 끈다.

    하던 작업이 있으면 끄지 않고 False 를 돌려준다. 끄기를 요청했으면 True(끝내 안 꺼졌어도 True).
    """
    try:
        state = _ask(old, "GET", "/api/state")
        if (state or {}).get("busy") or any(j.get("status") in ("queued", "running")
                                            for j in (state or {}).get("jobs", [])):
            return False
    except Exception:
        pass                        # 상태를 읽지 못해도 끄기는 요청해 본다
    try:
        _ask(old, "POST", "/api/quit")
    except Exception:
        pass
    end = time.time() + wait
    while time.time() < end and _alive(old.get("port")):
        time.sleep(0.3)
    time.sleep(0.8)                 # 옛 스튜디오가 꺼지면서 자기 기록(session.json)을 지울 틈을 준다
    return True


def _browsers() -> list[str]:
    env = os.environ
    cands = []
    for base in (env.get("ProgramFiles(x86)"), env.get("ProgramFiles"), env.get("LOCALAPPDATA")):
        if base:
            cands.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
            cands.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    edge = [str(c) for c in cands if c.name == "msedge.exe" and c.exists()]
    chrome = [str(c) for c in cands if c.name == "chrome.exe" and c.exists()]
    return edge + chrome


def open_window(url: str) -> None:
    """주소창 없는 프로그램 창으로 연다(엣지·크롬의 앱 창). 안 되면 기본 브라우저로."""
    if os.name == "nt":
        for exe in _browsers():
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1400,940"])
                return
            except OSError:
                continue
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _fatal(paths: Paths, text: str) -> None:
    try:
        paths.logs.mkdir(parents=True, exist_ok=True)
        (paths.logs / "studio-error.txt").write_text(f"{now_iso()}\n{text}\n", encoding="utf-8")
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(  # type: ignore[attr-defined]
                0, "스튜디오를 열지 못했어요.\n\n" + text[-600:] + "\n\nlogs 폴더의 studio-error.txt 에 기록했어요.",
                APP_TITLE, 0x10)
        except Exception:
            pass
    else:
        print(text, file=sys.stderr)


def _watch_idle(srv: Server) -> None:
    while True:
        time.sleep(20)
        keep = bool(srv.hub.notify.data["telegram"].get("chat_id")) or bool(srv.hub.devices.data["devices"])
        if keep:          # 0.5.0: 휴대폰으로 쓰거나 알림을 받는 동안에는 계속 켜 둔다
            continue
        if time.time() - srv.last_seen > IDLE_EXIT_SECONDS and not srv.hub.active() and not srv.hub.auto_pending():
            srv.hub.log.info("창이 닫힌 지 오래돼서 스튜디오를 꺼요.")
            srv.shutdown()
            return


def main(port: int = 8765, window: bool = True, root: Path | None = None) -> int:
    paths = Paths(root or ROOT)
    paths.ensure()
    if sys.stdout is None or sys.stderr is None:       # 검은 창 없이 켠 경우(pythonw)
        console = open(paths.logs / "studio-console.txt", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or console
        sys.stderr = sys.stderr or console
    session = paths.data / "studio" / "session.json"
    old = read_json(session)
    replaced = ""
    info = _ping(old.get("port")) if isinstance(old, dict) and old.get("port") else None
    if info is not None:
        # 같은 판이 켜져 있으면 그 창을 다시 연다. 다른 판이면(프로그램을 새로 깐 뒤) 옛것을 끄고 새로 켠다.
        takeover = os.environ.pop("FIRSTCALL_TAKEOVER", "") == "1"     # 0.5.1: 화면의 '스튜디오 다시 켜기'
        if (info.get("version") == __version__ and not takeover) or not _retire(old):
            if window:
                open_window(f"http://127.0.0.1:{old['port']}/?k={old.get('token', '')}")
            return 0
        replaced = str(info.get("version") or "예전 판")
    try:
        if release.is_release(paths.root):
            release.ensure_user_files(paths.root)        # 배포판을 처음 켜면 빈 설정·주제표·메모를 만든다
        hub = Hub(paths.root)
        studio = hub.first
        srv = serve(hub, port)
    except Exception:
        _fatal(paths, traceback.format_exc())
        return 1
    url = f"http://127.0.0.1:{srv.port}/?k={srv.token}"
    hub.port = srv.port            # 휴대폰 주소 켜기(tailscale serve)가 쓴다
    mine = {"port": srv.port, "token": srv.token, "pid": os.getpid(), "started_at": now_iso(), "version": __version__}
    write_json(session, mine)
    if replaced:
        studio.log.info("켜져 있던 스튜디오(%s)를 끄고 새 판(%s)으로 켰어요.", replaced, __version__)
    studio.log.info("스튜디오를 켰어요: http://127.0.0.1:%s (판 %s)", srv.port, __version__)
    threading.Thread(target=_watch_idle, args=(srv,), daemon=True).start()
    if release.is_release(paths.root):
        # 배포판: 새 판이 있으면 하던 일이 없을 때 받아서 바꾸고 다시 켠다(대표님 PC 판은 하지 않는다)
        hub.updater = release.Updater(paths.root, busy=hub.active, log=studio.log,
                                      quit_fn=srv.shutdown, port=lambda: srv.port)
        hub.updater.start()
    hub.start_autopilot()          # 자동 제작을 켠 묶음은 스튜디오가 켜져 있는 동안 이어서 만든다
    try:
        hub.start_watch(url)       # 0.5.0: 연결 감시·PC 알림·텔레그램·PC 지킴이
    except Exception:
        studio.log.error("알림을 켜지 못했어요\n%s", traceback.format_exc())
    if window:
        open_window(url)
    else:
        print(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        now = read_json(session)
        if not isinstance(now, dict) or now.get("token") == srv.token:     # 새로 켜진 스튜디오의 기록은 지우지 않는다
            try:
                session.unlink()
            except OSError:
                pass
        studio.log.info("스튜디오를 껐어요.")
    return 0
