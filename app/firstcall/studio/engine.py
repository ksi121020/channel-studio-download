"""스튜디오의 중심: 화면에서 누른 일을 받아 상태를 바꾸고, 오래 걸리는 일은 뒤에서 돌린다."""
from __future__ import annotations

import base64
import copy
import json
import os
import re
import subprocess
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from .. import __version__
from .. import bundles as B
from .. import compliance
from .. import log as logmod
from .. import media
from .. import profile as profmod
from .. import release
from ..config import (ROOT, Paths, load_config, load_env, remove_env_value, secret, set_config_value,
                      write_env_value)
from . import meeting as M
from . import perf as PERF
from . import production as P
from . import research as R
from . import seed as seedmod
from . import naverblog as NB
from . import share as SH
from .jobs import Events, Job, JobCancelled, JobRunner, usage_cost_usd
from .editroom import EditRoomMixin
from .footage import FootageMixin
from .jarvis import EFFORTS, HELD_NOTE, JarvisMixin, act_line, effort_of, looked_line
from .picks import PickMixin
from .plus import PlusMixin
from . import thumbstyle as TS
from . import viral as VR
from . import visual as VIS
from .state import (APPROVED, FAILED, FORMAT_KO, IDLE, PLATFORM_KO, PLATFORMS, POST_DRAFT, POST_FAILED, POST_POSTED, READY, RUNNING,
                    SHARE_PLATFORMS, STAGE_KO, STAGES, THINK_MODELS, VOICE_SPEED_MAX, VOICE_SPEED_MIN, StudioError,
                    StudioState, card, current_stage, clean_share, clean_speed, now_iso, read_json, write_json)

VOICE_PROVIDERS = ("silent", "windows", "typecast", "elevenlabs")
ID_RE = re.compile(r"[A-Za-z0-9_\-]{0,80}")
TOKEN_RE = re.compile(r"[A-Za-z0-9_\-|.]{30,1200}")
MEETING_ID_RE = re.compile(r"M\d{8}-\d{2}")          # 0.7.5 자비스가 부르는 회의 번호
TEST_LINE = profmod.DRIVER["test_line"]          # 첫콜막콜의 목소리 시험 문장
APP_TITLE = "채널 스튜디오"
# 묶음 설정 화면에서 고칠 수 있는 채널 칸(config.yaml 의 channel 아래). (칸, 화면 이름, 최대 글자 수)
CHANNEL_FIELDS = (("name", "채널 이름", B.NAME_MAX), ("tagline", "한 줄 소개", 40), ("host_name", "진행자 이름", 20),
                  ("audience", "시청자", 120), ("open_chat_name", "문의처 이름", 40),
                  ("open_chat_url", "문의처 주소", 200))
EVERY_DAYS_MAX = 30                              # 올리는 간격은 1~30일
# 자동 제작(0.3.4)
KEEP_READY_MAX = 6          # 올리기 전 영상을 이 개수보다 많이 쌓지 않는다(사용료가 계속 쌓이지 않게)
SUGGEST_GAP = 60 * 60       # 새 주제를 고르는 일은 한 시간에 한 번까지
FINALIZE_WAIT = 15 * 60     # 회의 결과를 옮기기 전에 만들던 영상 단계가 끝나기를 기다리는 시간(초)
VOICE_SAMPLE_DIR = "_test"  # 목소리 샘플을 두는 곳(화면에서 들을 수 있는 폴더)
# 다른 곳(인스타·페북·블로그·틱톡)에 올리는 때(2026-12-06 대표님 결정)
POST_DELAY_MIN = 10         # 유튜브에 공개되고 이만큼(분) 뒤에
POST_SPACING_MIN = 60       # 같은 시각에 공개되는 영상이 여럿이면 한 시간 간격으로 하나씩
IG_MAX_SECONDS = 90         # 인스타에는 이 길이 이하만. 롱폼은 인스타용 90초 요약판(세로)을 따로 만들어 올린다(2026-12-08 대표님 결정)
IG_TEASER_CUT = 56.0        # 요약판 본편은 이 초 안쪽의 말 끊기는 곳에서 자른다(+ 끝 안내 화면 3.5초). 12/9: 파일을 작게 하려고 1분 안쪽
IG_OUTRO_SECONDS = 3.5
# 12/9: 마리오퀵 영상은 전체 범위 색(yuvj420p, pc)이라 인스타가 보내기 중에 받지 않았다(매일세잔 영상은 보통 범위 yuv420p라 됨).
# 인스타로 보내는 영상은 보통 범위(tv) · BT.709 로 맞춘다.
IG_TV_RANGE = "scale=out_range=tv:out_color_matrix=bt709,format=yuv420p"
IG_COLOR = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
IG_SMALL_BYTES = 4_500_000  # 12/9 시험: 이 PC에서 인스타 보내기는 6MB에 30초(한계). 30초를 넘기면 끊겨서 이 크기 안쪽으로
POST_MIN_GAP_MIN = 45       # 같은 곳에는 적어도 이만큼(분) 띄운다(놓친 것을 한꺼번에 몰아 올리지 않게)
VOICE_KEYS = ("provider", "windows_voice", "windows_rate", "typecast_voice_id", "typecast_tempo", "elevenlabs_voice_id",
              "elevenlabs_model")
DIRECTION_REQUIRED = ("promise", "audience", "pillars", "formats", "cadence")   # 비어 있으면 방향을 확정할 수 없는 칸


def _parse_at(value: Any) -> datetime | None:
    """'2026-12-07T19:00:00+09:00' 같은 시각 글을 읽는다. 못 읽으면 None."""
    try:
        return datetime.fromisoformat(str(value or "").replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def _norm_title(text: Any) -> str:
    """제목 비교용(띄어쓰기·문장부호를 빼고 견준다)."""
    return re.sub(r"[^0-9A-Za-z가-힣]", "", str(text or ""))


def _every_days(v: Any) -> int | None:
    """'며칠에 1개'로 쓸 수 있는 숫자면 그 숫자, 아니면 None."""
    s = str(v).strip()
    return int(s) if re.fullmatch(r"\d{1,2}", s) and 1 <= int(s) <= EVERY_DAYS_MAX else None


def _hhmm(v: Any) -> str:
    """'7:30' → '07:30'. 시각으로 읽을 수 없으면 빈 글자."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(v or "").strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m and int(m.group(1)) <= 23 and int(m.group(2)) <= 59 else ""


class Studio(JarvisMixin, PickMixin, PlusMixin, EditRoomMixin, FootageMixin):
    """묶음 하나의 작업실. 묶음마다 하나씩 만들어지고, 자료·기록·작업 줄이 서로 섞이지 않는다."""

    def __init__(self, root: Path | Paths | None = None, app_factory: Callable[[], Any] | None = None,
                 heavy: Any = None, siblings: Callable[[], list[dict[str, Any]]] | None = None):
        self.paths = root if isinstance(root, Paths) else Paths(root or ROOT)
        self.paths.ensure()
        self._cache: dict[str, tuple[Any, Any]] = {}
        self.bundle_id = B.public_id(self.paths)
        self.log = logmod.setup(self.paths.logs, "studio")
        # 묶음의 틀(지시문·기본 규칙이 틀마다 다르다). 설정 파일에 없으면 묶음을 만들 때 적어 둔 틀을 쓴다
        cfg = self._cfg(quiet=True)
        pro = cfg.get("profile") or {}
        self.profile = profmod.by_id(pro.get("template") or B.registered_template(self.paths),
                                     pro.get("kind") or B.registered_kind(self.paths))
        self.state = StudioState(self.paths.data, seedmod.seed(self.profile["id"]), template=self.profile["id"])
        tag = "" if self.bundle_id == B.FIRST else f"[{self.bundle_id}]"
        self.events = Events(sink=lambda level, text: self.log.info("[화면]%s %s", tag, text))
        self.jobs = JobRunner(self.events, on_error=lambda text: self.log.error(text), gate=heavy)
        self._app_factory = app_factory
        self._siblings = siblings or (lambda: [])      # 다른 묶음의 연결 계정(채널이 겹치지 않게 보려고)
        self._ig_pending: tuple[str, list[dict[str, str]]] | None = None
        # 0.6.3: 메타 토큰 확인·다른 채널 토큰 같이 쓰기는 한 번에 하나만. nudge 는 관리실이 다른 채널도 토큰을 다시 보게 하는 줄
        self._meta_lock = threading.RLock()
        self.nudge: Callable[[], None] = lambda: None
        # 자동 제작: 관리실이 몇 초마다 auto_tick 을 부른다. wake 는 관리실이 바로 한 번 더 보게 깨우는 줄
        self._auto_lock = threading.Lock()
        self._auto_paused = False          # 회의 결과를 옮기는 동안에는 새 일을 시작하지 않는다
        self._auto_suggested = 0.0         # 마지막으로 새 주제를 고르게 한 때
        self.wake: Callable[[], None] = lambda: None
        self._recover()
        self.events.add("스튜디오를 열었어요.")
        self._greet()

    def _greet(self) -> None:
        """새 판으로 바뀐 뒤 처음 열었을 때 한 번만 알려 준다(첫 묶음에서)."""
        if self.bundle_id != B.FIRST or self.state.data.get("seen_version") == __version__:
            return
        fresh = not self.state.data.get("seen_version")
        with self.state.lock:
            self.state.data["seen_version"] = __version__
            self.state._save()
        if fresh and release.is_release(self.paths.root):         # 배포판을 처음 깔았을 때는 '바뀌었어요'라고 하지 않는다
            return
        to = "으로" if __version__[-1:] in "036" else "로"       # 영·삼·육으로, 일·이·사·오·칠·팔·구로
        if release.is_release(self.paths.root):                  # 배포판: 대표님 채널 이야기는 하지 않는다
            self.events.add(f"{APP_TITLE} {__version__}{to} 바뀌었어요. 채널 자료와 키는 그대로예요.", "ok")
            return
        self.events.add(f"{APP_TITLE} {__version__}{to} 바뀌었어요. 첫콜막콜 자료는 그대로예요. "
                        "왼쪽 위 묶음 이름을 누르면 묶음 고르기 화면이 나와요.", "ok")

    # ------------------------------------------------------------------ 준비
    def _recover(self) -> None:
        """지난번에 작업 도중 꺼졌으면 '하는 중' 표시를 풀어 준다."""
        for m in self.state.meetings():
            if m.get("busy"):
                self.state.update_meeting(m["id"], lambda m: m.__setitem__("busy", False))
        for p in self.state.projects(include_archived=True):
            stuck = [s for s in STAGES if p["stages"][s]["state"] == RUNNING]
            if stuck:
                def fix(p: dict[str, Any]) -> None:
                    for s in STAGES:
                        if p["stages"][s]["state"] == RUNNING:
                            P.mark(p, s, FAILED, error="프로그램이 꺼져서 멈췄어요. 다시 눌러 주세요.")
                self.state.update_project(p["id"], fix)
            if self._old_checks(p):    # 0.5.5: 없앤 '전문가 확인'·체크 칸이 남은 검수 결과를 지금 규칙으로 다시 적는다
                def renew(q: dict[str, Any]) -> None:
                    q["checks"] = P.merged_checks(q)
                    q.pop("ticks", None)
                    q.pop("expert", None)
                    if q["stages"]["check"]["state"] == READY:
                        q["stages"]["check"]["note"] = P.check_note(q["checks"])
                    a = q.get("auto") if isinstance(q.get("auto"), dict) else {}
                    if str(a.get("hold") or "").startswith("전체 자동인데 검수에서 볼 항목이 있어서"):
                        a["hold"] = ""                       # 예전 규칙(참고 항목·전문가 확인)으로 멈춘 것은 풀어 준다
                self.state.update_project(p["id"], renew)
            try:        # 올린 영상이 기존 기록에서 빠져 있으면 채운다(예약 작업과 겹쳐서 못 남긴 경우)
                if P.record_legacy(self.paths, p):
                    self.log.info("기존 기록에서 빠져 있던 올린 영상을 다시 남겼어요: %s", p["id"])
            except Exception as e:
                self.log.warning("기존 기록을 맞추지 못했어요(%s): %s", p["id"], e)

    @staticmethod
    def _old_checks(p: dict[str, Any]) -> bool:
        """0.5.4 앞에서 만든 검수 결과(전문가 확인·체크 칸)가 남은, 아직 올리지 않은 카드인지."""
        if P.uploaded(p) or p.get("checks") is None:
            return False
        note = str(p["stages"]["check"].get("note") or "")
        return (any(isinstance(c, dict) and c.get("key") == "expert" for c in p["checks"])
                or "ticks" in p or "expert" in p
                or (p["stages"]["check"]["state"] == READY and note.startswith("볼 항목")))

    def app(self, job: Job | None = None) -> Any:
        """기존 엔진(대본·목소리·영상·유튜브). 부를 때마다 설정 파일을 새로 읽는다."""
        if self._app_factory:
            app = self._app_factory()
        else:
            from ..pipeline import App

            app = App(self.paths)
        d = self.state.direction()
        if not isinstance(app.cfg.get("profile"), dict):
            app.cfg["profile"] = {}
        app.cfg["profile"]["template"] = self.profile["id"]      # 두뇌(Brain)가 이 묶음의 틀로 말하게
        if self.profile.get("kind"):
            app.cfg["profile"]["kind"] = self.profile["kind"]     # 0.6.0: 직접 입력한 채널 성격
        ch = app.cfg.setdefault("channel", {})
        if d.get("confirmed"):
            ch["brief_extra"] = M.direction_text(d["body"], self.profile.get("direction_labels"))
        ch.setdefault("contact_label", self.profile["contact_label"])
        settings = self.state.settings()
        # 보고서·회의처럼 판단이 필요한 일에 쓸 모델(설정 화면에서 고른 것)
        app.cfg.setdefault("brain", {})["model_think"] = settings.get("think_model")
        # 묶음 설정에서 정한 것: 법 검수 규칙, 판매원·광고·AI 음성 표시, 올리는 곳
        app.cfg["compliance"] = settings.get("compliance")
        app.cfg["disclosure"] = settings.get("disclosure")
        app.cfg["platforms"] = settings.get("platforms")
        app.cfg.setdefault("video", {})["disclosure"] = compliance.screen_text(settings.get("disclosure"))
        # 0.5.1: 브랜드 키트(색·글꼴·그림 스타일)와 '터지는 공식' 노트
        brand = settings.get("brand") or {}
        vcfg = app.cfg["video"]
        vcfg["brand"] = brand
        vcfg["ai_mark"] = compliance.AI_MARK if brand.get("ai_mark", True) else ""   # 맨 밑 작은 'AI 영상입니다'
        if brand.get("colors"):
            vcfg["theme"] = {**(vcfg.get("theme") or {}), **brand["colors"]}
        app.cfg["viral_notes"] = VR.notes_text(self.state.viral())
        app.cfg["thumb"] = TS.spec(TS.load(self.paths.data))        # 0.7.1: 이 채널 썸네일 디자인·규칙
        if job is not None:
            self._meter(app, job)
        return app

    @staticmethod
    def _model_name(model: Any) -> str:
        return THINK_MODELS.get(str(model or ""), str(model or ""))

    def _answered_by(self, info: dict[str, Any]) -> str:
        """고른 모델 대신 다른 모델이 답했으면 그 사실을 알리는 한 줄. 아니면 빈 글."""
        if not info.get("fallback"):
            return ""
        return (f"{self._model_name(info.get('wanted'))}로는 답을 받지 못해서 "
                f"{self._model_name(info.get('model'))}가 대신 답했어요. 까닭: {str(info['fallback'])[:200]}")

    @staticmethod
    def _meter(app: Any, job: Job) -> None:
        """이 작업이 쓴 Claude 사용량을 작업 비용에 더한다."""
        try:
            brain = app.brain
        except Exception:
            return            # 키가 없으면 실제로 쓸 때 안내가 나온다
        rec = getattr(brain, "_record_usage", None)
        if rec is None or getattr(brain, "_metered", False):
            return

        def wrapped(model: str, usage: dict[str, Any]) -> None:
            rec(model, usage)
            job.add_usage(usage, model)

        brain._record_usage = wrapped
        brain._metered = True

    def _cached(self, key: str, stamp: Any, fn: Callable[[], Any]) -> Any:
        hit = self._cache.get(key)
        if hit and hit[0] == stamp:
            return hit[1]
        val = fn()
        self._cache[key] = (stamp, val)
        return val

    def _need(self, what: str) -> None:
        perm = self.state.permission()
        if what == "produce" and not perm["produce"]:
            raise StudioError("제작 권한이 꺼져 있어요. 방향을 확정하고 권한 화면에서 켜 주세요.")
        if what == "upload" and not perm["upload"]:
            raise StudioError("업로드 권한이 꺼져 있어요. 권한 화면에서 켜 주세요.")

    # ------------------------------------------------------------------ 화면에 보낼 전체 상황
    def connections(self) -> dict[str, Any]:
        def build() -> dict[str, Any]:
            from .. import google_auth
            from ..store import Store

            load_env(self.paths)
            cfg = self._cfg(quiet=True)
            v = cfg.get("voice", {})
            prov = v.get("provider", "silent")
            tkey, ekey = bool(secret("TYPECAST_API_KEY")), bool(secret("ELEVENLABS_API_KEY"))
            ok = {"silent": True, "windows": os.name == "nt",
                  "typecast": tkey and bool(v.get("typecast_voice_id")),
                  "elevenlabs": ekey and bool(v.get("elevenlabs_voice_id"))}.get(prov, False)
            meta = Store(self.paths.state).data.get("meta", {})
            return {
                "claude": bool(secret("ANTHROPIC_API_KEY")),
                "youtube": google_auth.token_path(self.paths, "youtube").exists(),
                # 0.5.1: 예전에 연결한 열쇠에는 '올린 영상 고치기' 권한이 없다(공개 예약·썸네일 다시 올리기에 필요)
                "youtube_scope": not google_auth.missing(self.paths, "youtube"),
                "drive": google_auth.token_path(self.paths, "drive").exists(),
                "channel": meta.get("channel_title", ""),
                "channel_id": meta.get("channel_id", ""),
                "instagram": bool(secret(self._ig_env())),
                # 0.6.3: 마지막으로 메타에 물어본 결과(여기서는 새로 묻지 않는다) · 같은 토큰을 같이 쓰는 다른 채널
                "instagram_expired": bool(((getattr(self, "_meta_seen", None) or (0, "", {}))[2]).get("expired")),
                "instagram_shared": self._ig_shared(),
                "client_secret": self.paths.client_secret.exists(),
                "voice": {"provider": prov, "ok": ok, "typecast_voice_id": v.get("typecast_voice_id", ""),
                          "elevenlabs_voice_id": v.get("elevenlabs_voice_id", ""),
                          "has_typecast_key": tkey, "has_elevenlabs_key": ekey,
                          "windows": os.name == "nt"},
                "open_chat_url": cfg.get("channel", {}).get("open_chat_url", ""),
                "gemini": self.gemini_cached(),
            }

        return self._cached("conn", int(time.time() / 3), build)

    def costs(self) -> dict[str, int]:
        path = self.paths.data / "usage.jsonl"
        rate = float(self.state.settings().get("usd_krw", 1350))
        try:
            st = path.stat()
        except OSError:
            return {"month_krw": 0, "today_krw": 0}

        def build() -> dict[str, int]:
            month, today = date.today().strftime("%Y-%m"), date.today().isoformat()
            m = t = 0.0
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                usd = usage_cost_usd(row)
                day = str(row.get("date", ""))
                if day.startswith(month):
                    m += usd
                if day == today:
                    t += usd
            return {"month_krw": int(round(m * rate)), "today_krw": int(round(t * rate))}

        return self._cached("cost", (st.st_mtime, st.st_size, rate, date.today()), build)

    def next_step(self) -> dict[str, str]:
        """지금 할 일 한 줄."""
        s = self.state
        d = s.direction()
        perm = s.permission()
        meetings = s.meetings()
        if not d.get("confirmed"):
            if not meetings and not any((s.dir / "reports").glob("R*.json")):
                return {"view": "research", "text": "'새 시장 조사'를 눌러 조사부터 해 보세요. 계정과 목소리는 묶음 설정에서 정해요."}
            if not meetings:
                return {"view": "research", "text": "보고서를 읽고 회의를 시작해 보세요."}
            if not any(m["count"] > 1 for m in meetings):
                return {"view": "meeting", "text": "회의가 열려 있어요. 궁금한 것부터 편하게 말씀해 주세요."}
            if self.auto_allowed():
                return {"view": "meeting", "text": "회의를 이어 가고, 다 정해지면 회의 화면의 '확정하고 자동 제작 시작'을 "
                                                  "눌러 주세요. 방향서 확정부터 영상 만들기까지 알아서 이어서 해요."}
            return {"view": "direction", "text": "회의를 이어 가고, 다 정해지면 방향서를 확정해 주세요."}
        if not perm["produce"]:
            return {"view": "gate", "text": "방향이 확정됐어요. 제작 권한을 켜면 영상을 만들 수 있어요."}
        cards = [card(p) for p in s.projects()]
        if self.auto_allowed() and (s.settings().get("auto") or {}).get("on"):
            a = self.auto_status()
            if a["voice_wait"]:
                return {"view": "bundle", "text": "목소리를 골라야 자동 제작이 이어져요. 묶음 설정의 '자동 제작'에서 샘플을 듣고 골라 주세요."}
            if a["held"]:
                return {"view": "board", "text": f"자동 제작이 멈춘 영상이 {len(a['held'])}개 있어요. 카드에서 까닭을 봐 주세요."}
            if a["approval"]:
                return {"view": "board", "text": f"승인을 기다리는 영상이 {len(a['approval'])}개 있어요. 영상을 보고 '검수 통과'를 눌러 주세요."}
            if a["mode"] == "working":
                return {"view": "board", "text": "자동 제작이 영상을 만드는 중이에요. 다 만들면 검수 단계에서 기다려요."}
        waiting = [c for c in cards if c["stage"] != "done" and c["states"].get(c["stage"]) == "ready"]
        if waiting:
            return {"view": "board", "text": f"확인을 기다리는 영상이 {len(waiting)}개 있어요."}
        if not cards:
            return {"view": "board", "text": "첫 영상 카드를 만들어 보세요."}
        return {"view": "board", "text": "작업판에서 다음 영상을 이어 가요."}

    def snapshot(self, since: int = 0) -> dict[str, Any]:
        s = self.state
        rev = s.rev
        settings = s.settings()
        d = s.direction()
        lists = self._cached("lists", rev, lambda: {
            "reports": s.reports(), "meetings": s.meetings(),
            "projects": [card(p) for p in s.projects(include_archived=True)],
        })
        return {
            "rev": rev, "version": __version__,
            "bundle": self.bundle_info(),
            "connections": self.connections(),
            "permission": s.permission(),
            "direction": {"confirmed": bool(d.get("confirmed")), "confirmed_at": d.get("confirmed_at", ""),
                          "version": d.get("version", 0), "updated_at": d.get("updated_at", ""),
                          "promise": d["body"].get("promise", "")},
            "settings": settings,
            "think_models": [{"id": k, "name": v} for k, v in THINK_MODELS.items()],
            # 0.6.4: 회의방 생각 깊이(고른 값이 없으면 '깊게')
            "meeting_effort": effort_of(settings), "meeting_efforts": [{"id": k, "name": v} for k, v in EFFORTS.items()],
            "thumb": self._thumb_brief(),        # 0.7.1: 이 채널 썸네일 디자인(새 채널 차례에서 다 했는지 보려고)
            **lists,
            "jobs": self.jobs.public(float(settings.get("usd_krw", 1350))),
            "events": self.events.since(since), "last_event": self.events.last,
            "cost": self.costs(), "next": self.next_step(),
            "auto": self.auto_status(),
            "launch": self._cached("launch", rev, lambda: P.launch_info(s)),
        }

    # ------------------------------------------------------------------ 1. 조사
    def start_research(self) -> Job:
        if self.jobs.pending("research"):
            raise StudioError("조사가 이미 돌고 있어요. 끝날 때까지 기다려 주세요.")
        if not self.connections()["claude"]:
            raise StudioError("Claude 키가 없어요. 설정 화면에서 연결 상태를 확인해 주세요.")
        return self.jobs.submit("research", "시장 조사", self._research, lane="bg")

    def _research(self, job: Job) -> str:
        app = self.app(job)
        s = self.state.settings()
        days = int(s.get("research_days", 90))
        keywords, handles = list(s.get("keywords") or []), list(s.get("channels") or [])

        # 보고서 쓰기에서 멈췄을 때 자료를 다시 모으지 않게(검색 비용이 또 들지 않게) 모은 자료를 잠시 보관한다
        cache_file = self.state.dir / "research_cache.json"
        key = {"days": days, "keywords": keywords, "channels": handles}
        cached = read_json(cache_file)
        data = None
        if isinstance(cached, dict) and cached.get("key") == key and self._recent(cached.get("at"), hours=6):
            data = cached.get("data") if isinstance(cached.get("data"), dict) else None
        if data:
            job.step(0.7, "지난번에 모아 둔 자료가 있어서 보고서만 다시 써요")
        else:
            data = self._gather(app, job, days, keywords, handles)
            write_json(cache_file, {"at": now_iso(), "key": key, "data": data})

        # 0.5.1: 터진 영상 고르기 → 제미니가 영상 보기 → '터지는 공식' 노트(실패해도 보고서는 쓴다)
        if not data.get("viral"):
            try:
                yt = app.google.youtube if (data.get("market") or data.get("channels")) else None
            except Exception:
                yt = None
            try:
                data["viral"] = VR.run(app, yt, data, self.state.viral(), lambda t: job.step(note=t),
                                       VIS.gemini_key())
                write_json(cache_file, {"at": now_iso(), "key": key, "data": data})
                if (data["viral"].get("notes") or {}) and not data["viral"].get("stale"):
                    self.state.save_viral(data["viral"])
            except Exception as e:
                data.setdefault("errors", []).append(f"터진 영상 분석을 못 했어요({type(e).__name__}: {str(e)[:120]})")
        job.step(0.75, "보고서를 쓰는 중이에요(2~5분)")
        d = self.state.direction()
        latest = self.state.latest_report()
        info: dict[str, Any] = {}
        body = R.write_report(app.brain, data, days, M.direction_text(d["body"], self.profile.get("direction_labels")),
                              ((latest or {}).get("body") or {}).get("headline", ""), info=info)
        note = self._answered_by(info)
        if note:
            job.step(note=note)
        report = self.state.save_report({
            "title": f"{date.today().year}년 {date.today().month}월 {date.today().day}일 시장 조사",
            "kind": "program", "days": days,
            "keywords": keywords, "data": data, "body": body,
            "source": f"프로그램이 유튜브 자료와 웹 검색으로 조사했어요(최근 {days}일).",
            "model": self._model_name(info.get("model")), "model_note": note,
        })
        try:
            cache_file.unlink()
        except OSError:
            pass
        job.step(1.0, "보고서가 나왔어요")
        return report["id"]

    @staticmethod
    def _recent(at: Any, hours: float) -> bool:
        try:
            when = datetime.fromisoformat(str(at))
        except ValueError:
            return False
        now = datetime.now(when.tzinfo) if when.tzinfo else datetime.now()
        return timedelta(0) <= now - when < timedelta(hours=hours)

    def _gather(self, app: Any, job: Job, days: int, keywords: list[str], handles: list[str]) -> dict[str, Any]:
        """유튜브와 웹 검색으로 자료를 모은다(보고서를 쓰기 전 단계)."""
        data: dict[str, Any] = {"errors": []}

        def why(e: Exception) -> str:
            return f"{type(e).__name__}: {str(e)[:160]}"

        job.step(0.03, "유튜브 연결을 확인하는 중이에요")
        yt = analytics = None
        try:
            yt = app.google.youtube
        except Exception as e:
            data["errors"].append(f"유튜브에 연결하지 못해서 유튜브 자료는 빠졌어요({why(e)})")
        if yt is not None:
            n = max(1, len(keywords) + len(handles))
            done = [0]

            def tick(text: str) -> None:
                done[0] += 1
                job.step(0.05 + 0.4 * done[0] / n, text)

            try:
                data["market"] = R.market(yt, keywords, days, step=tick) if keywords else []
            except Exception as e:
                data["errors"].append(f"유튜브 인기 영상을 가져오지 못했어요({why(e)})")
            try:
                data["channels"] = R.watch(yt, handles, step=tick) if handles else []
                prev = next((r for r in (self.state.report(x["id"]) for x in self.state.reports())
                             if r and r.get("kind") == "program" and (r.get("data") or {}).get("channels")), None)
                if prev:
                    R.add_changes(data["channels"], prev["data"]["channels"], prev.get("created_at", ""))
                data["errors"] += [f"{c['handle']}: {c['error']}" for c in data["channels"] if c.get("error")]
            except Exception as e:
                data["errors"].append(f"지켜보는 채널을 가져오지 못했어요({why(e)})")
            job.step(0.48, "우리 채널 숫자를 확인하는 중이에요")
            try:
                try:
                    analytics = app.google.analytics
                except Exception:
                    analytics = None
                data["own"] = R.own(yt, analytics)
                self._snap(data["own"])
            except Exception as e:
                data["errors"].append(f"우리 채널 숫자를 가져오지 못했어요({why(e)})")

        job.step(0.55, "최근 소식을 확인하는 중이에요(웹 검색, 1~2분)")
        try:
            uses = int(app.cfg.get("brain", {}).get("web_search_max_uses", 6))
            data["news"] = R.news(app.brain, min(days, 60), uses)
        except Exception as e:
            data["errors"].append(f"최근 소식을 확인하지 못했어요({why(e)})")
        if not (data.get("market") or data.get("channels") or data.get("own") or data.get("news")):
            raise StudioError("자료를 하나도 가져오지 못했어요. 설정 화면에서 연결 상태를 확인해 주세요. "
                              + " / ".join(data["errors"]))
        return data

    def _snap(self, own: dict[str, Any]) -> None:
        self.state.add_snapshot({"at": now_iso(), "subs": own.get("subs"), "views": own.get("views", 0),
                                 "videos": own.get("videos", 0)})

    # ------------------------------------------------------------------ 2. 회의
    def new_meeting(self, report_id: str = "") -> dict[str, Any]:
        report = self.state.report(report_id) if report_id else self.state.latest_report()
        m = self.state.new_meeting(report["id"] if report else "",
                                   M.opening(report, self.state.direction(), self.profile))
        self.events.add("회의를 열었어요.")
        return m

    def meeting_say(self, mid: str, text: str, files: Any = None, via: str = "", act: bool = True) -> Job:
        """0.6.3: 회의방은 대표님과 Claude 의 대화가 전부다. Claude 가 답 끝에 적은 할 일(계획 넣기·확정한 편 제작·영상 고치기 등)은
        답을 보여 드린 뒤 바로 하고, 된 일을 답 아래에 짧게 붙인다. 사진·영상을 붙여 말할 수 있다.

        0.7.5: via="jarvis" 는 자비스(대표님 PC의 비서)가 전해 온 말이다. act=False 면 Claude 가 할 일을 적어도 바로 하지 않고
        답 아래에 '이대로 하기 · 안 하기' 단추로 남긴다(대표님이 회의방에서 누른다 — meeting_held)."""
        text = (text or "").strip()
        files = self._clean_files(mid, files)
        if not text and not files:
            raise StudioError("할 말을 적어 주세요.")
        if not self.connections()["claude"]:
            raise StudioError("Claude 키가 없어요. 설정 화면에서 연결 상태를 확인해 주세요.")

        def add(m: dict[str, Any]) -> None:
            if m.get("busy"):
                raise StudioError("답을 쓰는 중이에요. 잠시만 기다려 주세요.")
            m["messages"].append({"role": "user", "text": text[:6000], "at": now_iso(), **({"files": files} if files else {}),
                                  **({"via": via} if via else {})})
            m["busy"] = True

        self.state.update_meeting(mid, add)

        def run(job: Job) -> None:
            try:
                app = self.app(job)
                info: dict[str, Any] = {}
                out = self.meeting_answer(app, mid, info)
                msg = {"role": "assistant", "text": out["text"], "at": now_iso(),
                       "citations": (out.get("citations") or [])[:8],
                       "model": self._model_name(info.get("model")), "model_note": self._answered_by(info),
                       # 0.6.4: 어떤 깊이로 생각했고, 답하기 전에 무엇을 찾아봤는지(답 아래 작은 글씨)
                       "effort": EFFORTS.get(str(out.get("effort") or info.get("effort") or ""), ""),
                       "looked": looked_line(out.get("looked") or [])}
            except Exception as e:
                msg = {"role": "notice", "at": now_iso(),
                       "text": f"답을 받지 못했어요({str(e)[:200] or type(e).__name__}). 다시 보내 주세요."}
                self.state.update_meeting(mid, lambda m: (m["messages"].append(msg), m.__setitem__("busy", False)))
                raise
            acts = out.get("actions") or []
            if acts and not act:
                # 0.7.5: 자비스로 전해 온 말 — 할 일은 대표님이 회의방에서 '이대로 하기'를 눌러야 한다
                msg["held"] = acts
                msg["done"] = [HELD_NOTE] + ["· " + act_line(a) for a in acts]
                acts = []
            if acts:
                msg["working"] = True             # 할 일을 하는 동안 답 아래에 '하는 중' 표시
            self.state.update_meeting(mid, lambda m: (m["messages"].append(msg), m.__setitem__("busy", False)))
            if not acts:
                return
            try:
                done = self.meeting_do(mid, acts, job)
            except Exception as e:
                done = [f"⚠ 하던 일이 멈췄어요({str(e)[:160] or type(e).__name__})"]
            at = msg["at"]

            def put(m: dict[str, Any]) -> None:
                for x in reversed(m["messages"]):
                    if x.get("role") == "assistant" and x.get("at") == at:
                        x.pop("working", None)
                        if done:
                            x["done"] = done
                        break
            self.state.update_meeting(mid, put)

        return self.jobs.submit("meeting", "회의 답변", run, ref=mid, lane="chat")

    def meeting_held(self, mid: str, at: str, run: bool) -> dict[str, Any]:
        """0.7.5: 자비스로 온 말에 Claude 가 적어 둔 할 일을 대표님이 '이대로 하기'(run=True) 또는 '안 하기'로 정한다."""
        if not MEETING_ID_RE.fullmatch(mid or "") or not self.state.meeting(mid):
            raise StudioError("회의를 찾지 못했어요.")
        got: dict[str, Any] = {}

        def claim(mm: dict[str, Any]) -> None:
            # 찾기와 꺼내기를 회의 파일 잠금 안에서 한 번에 한다(두 번 빨리 눌러도 할 일은 한 번만)
            for x in reversed(mm["messages"]):
                if x.get("role") == "assistant" and x.get("at") == at and x.get("held"):
                    got["acts"] = [a for a in x.pop("held") if isinstance(a, dict)]
                    if run:
                        x["working"], x["done"] = True, []
                    else:
                        x["done"] = ["✖ 자비스로 전해 온 말의 할 일은 하지 않기로 했어요"]
                    return

        self.state.update_meeting(mid, claim)
        if "acts" not in got:
            raise StudioError("기다리는 할 일이 없어요(이미 했거나 안 하기로 했어요).")
        if not run:
            self.events.add("회의방: 자비스로 온 할 일을 하지 않기로 했어요.")
            return {"ok": True}

        def work(job: Job) -> None:
            try:
                done = self.meeting_do(mid, got["acts"], job)
            except Exception as e:
                done = [f"⚠ 하던 일이 멈췄어요({str(e)[:160] or type(e).__name__})"]

            def put(mm: dict[str, Any]) -> None:
                for x in reversed(mm["messages"]):
                    if x.get("role") == "assistant" and x.get("at") == at and x.get("working"):
                        x.pop("working", None)
                        x["done"] = done or ["✔ 말씀하신 일을 했어요"]
                        return
            self.state.update_meeting(mid, put)

        return {"job": self.jobs.submit("meeting", "회의방 할 일(자비스로 온 말)", work, ref=mid, lane="chat").id}

    # ------------------------------------------------------------------ 0.7.5 자비스가 부르는 회의방 문
    def jarvis_say(self, text: str, mid: str = "", new: bool = False, act: bool = False) -> dict[str, Any]:
        """자비스(대표님 PC의 비서)가 대표님 말을 이 채널 회의방에 전한다. mid 가 없으면 가장 최근 회의(없거나 new 면 새 회의).

        act=False(기본): 회의방 Claude 가 할 일(계획 넣기·제작·고치기 등)을 적어도 바로 하지 않고 '이대로 하기' 단추로 남긴다.
        자비스는 대표님이 자비스 화면에서 '실행 → 네'를 눌렀을 때만 act=True 로 보낸다(자비스 쪽 약속)."""
        text = (text or "").strip()
        if not text:
            raise StudioError("회의방에 전할 말이 비어 있어요.")
        if mid:
            if not MEETING_ID_RE.fullmatch(mid) or not self.state.meeting(mid):
                raise StudioError("그 회의를 찾지 못했어요.")
        else:
            ms = self.state.meetings()
            mid = ms[0]["id"] if ms and not new else self.new_meeting()["id"]
        job = self.meeting_say(mid, text, via="jarvis", act=act)
        return {"mid": mid, "job": job.id, "bundle": B.public_id(self.paths), "name": self.bundle_info().get("name", ""),
                "act": act}

    def jarvis_meeting(self, mid: str) -> dict[str, Any]:
        """자비스가 회의방 답을 받아 간다: 자비스로 전한 마지막 말과 그 뒤의 첫 답(아직 쓰는 중이면 busy)."""
        if not MEETING_ID_RE.fullmatch(mid or ""):
            raise StudioError("회의 번호는 M20261213-01 모양이에요.")
        m = self.state.meeting(mid)
        if not m:
            raise StudioError("그 회의를 찾지 못했어요.")
        msgs = m.get("messages") or []
        idx = max((i for i, x in enumerate(msgs) if x.get("role") == "user" and x.get("via") == "jarvis"), default=-1)
        ans = next((x for x in msgs[idx + 1:] if x.get("role") in ("assistant", "notice")), None) if idx >= 0 else None
        return {"mid": mid, "busy": bool(m.get("busy")) or bool((ans or {}).get("working")),
                "asked": str(msgs[idx].get("text") or "") if idx >= 0 else "",
                "answer": str((ans or {}).get("text") or ""), "kind": str((ans or {}).get("role") or ""),
                "at": str((ans or {}).get("at") or ""), "done": [str(x) for x in (ans or {}).get("done") or []],
                "waiting": [act_line(a) for a in (ans or {}).get("held") or [] if isinstance(a, dict)]}

    def delete_meeting(self, mid: str) -> dict[str, Any]:
        """회의를 통째로 지운다(휴지통 폴더에 남는다). 확정한 방향과 회의로 만든 영상 카드는 그대로 둔다."""
        m = self.state.meeting(mid)
        if not m:
            raise StudioError("회의를 찾지 못했어요.")
        if self.jobs.pending(ref=mid):
            raise StudioError("이 회의에서 하는 일(답변·정리·확정·그림)이 끝난 뒤에 지워 주세요.")
        self.state.delete_meeting(mid)
        said = next((str(x.get("text") or "") for x in m.get("messages", []) if x.get("role") == "user"), "")
        self.events.add(f"회의를 지웠어요: {mid}" + (f" ({said[:20]})" if said else ""), "ok")
        return {"deleted": mid, "meetings": self.state.meetings()}

    def draft_direction(self, mid: str) -> Job:
        m = self.state.meeting(mid)
        if not m:
            raise StudioError("회의를 찾지 못했어요.")
        if self.state.direction().get("confirmed"):
            raise StudioError("확정된 방향이에요. 고치려면 방향 화면에서 '방향 다시 열기'를 눌러 주세요.")
        if not any(x.get("role") == "user" for x in m.get("messages", [])):
            raise StudioError("회의에서 한마디라도 나눈 뒤에 정리할 수 있어요.")
        if self.jobs.pending("draft"):
            raise StudioError("방향 초안을 정리하는 중이에요.")

        def run(job: Job) -> None:
            job.step(0.3, "회의 내용을 방향 초안에 옮기는 중이에요")
            app = self.app(job)
            meeting = self.state.meeting(mid) or {}
            info: dict[str, Any] = {}
            out = M.draft(app.brain, self.state.direction(), meeting.get("messages", []), info=info)
            open_points = out.pop("open_points", []) or []
            self.state.save_direction(out, f"{mid} 회의 내용으로 정리했어요.", open_points)
            text = "회의 내용을 방향 초안에 정리했어요. 방향 화면에서 읽어 보고 고칠 곳을 고쳐 주세요."
            if open_points:
                text += "\n\n아직 정하지 못한 것:\n" + "\n".join(f"- {x}" for x in open_points)
            if self._answered_by(info):
                text += "\n\n" + self._answered_by(info)
            self.state.update_meeting(mid, lambda m: m["messages"].append(
                {"role": "notice", "text": text, "at": now_iso()}))

        return self.jobs.submit("draft", "방향 초안 정리", run, ref=mid, lane="chat")

    # ------------------------------------------------------------------ 3. 방향과 권한
    def save_direction(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.state.save_direction(body, "대표님이 직접 고쳤어요.")

    def confirm_direction(self) -> dict[str, Any]:
        d = self.state.confirm_direction()
        (self.paths.output / "방향서.md").write_text(
            f"# {self.bundle_info()['name']} 방향서 (제{d['version']}판, {d['confirmed_at'][:10]} 확정)\n\n"
            + M.direction_text(d["body"], self.profile.get("direction_labels")) + "\n", encoding="utf-8")
        self.events.add(f"방향을 확정했어요(제{d['version']}판).", "ok")
        return d

    def reopen_direction(self) -> dict[str, Any]:
        if self.jobs.pending("stage"):
            raise StudioError("영상을 만드는 중에는 방향을 다시 열 수 없어요. 작업이 끝난 뒤에 눌러 주세요.")
        d = self.state.reopen_direction()
        self.events.add("방향을 다시 열었어요. 제작·업로드 권한은 꺼졌어요.")
        return d

    def set_permission(self, produce: bool | None, upload: bool | None) -> dict[str, Any]:
        before = self.state.permission()
        after = self.state.set_permission(produce, upload)
        for key, name in (("produce", "제작 권한"), ("upload", "업로드 권한")):
            if before[key] != after[key]:
                self.events.add(f"{name}을 {'켰어요' if after[key] else '껐어요'}.", "ok" if after[key] else "info")
        return after

    # ------------------------------------------------------------------ 4. 제작
    def new_project(self, f: dict[str, Any]) -> dict[str, Any]:
        self._need("produce")
        p = self.state.new_project(f.get("title", ""), f.get("pillar", ""), f.get("format", "qa"),
                                   f.get("kind", "자체"), f.get("memo", ""), f.get("source", ""),
                                   str(f.get("shape") or ""))
        self.events.add(f"새 영상 카드: {p['title']}")
        return p

    def suggest_topics(self) -> Job:
        self._need("produce")
        if self.jobs.pending("suggest"):
            raise StudioError("주제를 고르는 중이에요.")

        def run(job: Job) -> None:
            job.step(0.3, "방향과 보고서를 보고 주제를 고르는 중이에요")
            app = self.app(job)
            existing = [p["title"] for p in self.state.projects(include_archived=True)]
            info: dict[str, Any] = {}
            topics = M.suggest(app.brain, self.state.direction(), self.state.latest_report(), existing, info=info)
            if self._answered_by(info):
                job.step(note=self._answered_by(info))
            write_json(self.state.dir / "suggestions.json", {"at": now_iso(), "topics": topics})
            self.state.rev += 1

        return self.jobs.submit("suggest", "주제 추천", run, lane="chat")

    def suggestions(self) -> dict[str, Any]:
        return read_json(self.state.dir / "suggestions.json") or {"at": "", "topics": []}

    def run_stage(self, pid: str, stage: str, feedback: str = "", scene: int | None = None,
                  mode: str = "write", publish_at: str = "", then: str = "") -> Job:
        if stage not in STAGES:
            raise StudioError("모르는 단계예요.")
        if stage == "edit" and "footage" in (self.state.project(pid) or {}):
            return self.footage_start(pid)                # 대표님이 찍은 영상은 자동 편집으로
        self._need("upload" if stage == "schedule" else "produce")
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요. 끝난 뒤에 눌러 주세요.")
        if stage in ("plan", "script", "check") and not self.connections()["claude"]:
            raise StudioError("Claude 키가 없어요. 설정 화면에서 연결 상태를 확인해 주세요.")

        if stage == "schedule" and P.youtube_on({"platforms": self.state.settings().get("platforms")}):
            self._no_clash("channel_id", self.connections().get("channel_id"), "유튜브 채널")

        def begin(p: dict[str, Any]) -> None:
            if P.uploaded(p):
                raise StudioError("이미 예약 업로드한 영상이에요.")
            if p.get("archived"):
                raise StudioError("보관한 카드예요. 꺼낸 뒤에 눌러 주세요.")
            for s in STAGES[:STAGES.index(stage)]:
                if p["stages"][s]["state"] != APPROVED:
                    raise StudioError(f"{STAGE_KO[s]} 단계에 먼저 '좋아요'를 눌러 주세요.")
            if p["stages"][stage]["state"] == RUNNING:       # 화면과 자동 제작이 같은 단계를 거의 동시에 누른 경우
                raise StudioError("이 영상은 지금 작업 중이에요. 끝난 뒤에 눌러 주세요.")
            self._unhold(p)
            if feedback.strip():
                p["stages"][stage].setdefault("feedback", []).append(feedback.strip()[:1000])
            P.mark(p, stage, RUNNING, error="", note="")
            P.reset_after(p, stage)

        p = self.state.update_project(pid, begin)

        if stage == "voice" and feedback.strip() and mode == "write":
            mode = "fresh"                         # 목소리를 다시 만들어 달라고 적었으면 받아 둔 원본을 쓰지 않는다

        def run(job: Job) -> None:
            try:
                try:
                    P.RUNNERS[stage](self.app(job), self.state, pid, job, scene=scene, mode=mode,
                                     publish_at=publish_at)
                except Exception as e:
                    if job.cancelled:                         # 카드를 지우거나 새로 만들게 하거나, 자동 제작을 멈췄다
                        def back(p: dict[str, Any]) -> None:  # 멈춘 단계는 '대기'로(다시 켜면 그 단계부터)
                            if p["stages"][stage]["state"] == RUNNING:
                                P.mark(p, stage, IDLE, error="", note="대표님이 멈췄어요")
                        try:
                            self.state.update_project(pid, back)
                        except StudioError:
                            pass                              # 카드를 지웠다
                        raise JobCancelled("멈췄어요") from None
                    msg = str(e) or type(e).__name__
                    self.state.update_project(pid, lambda p: P.mark(p, stage, FAILED, error=msg[:500]))
                    raise
                if stage == "voice" and then == "edit":       # 빠르기만 바꿨으면 영상까지 이어서 만든다
                    self._then_edit(pid, job)
                if stage == "schedule":                       # 예약·썸네일을 못 건 영상이 있으면 알림으로 알린다
                    self._warn_uploads()
            finally:
                self.wake()          # 자동 제작이 다음 단계를 바로 보게

        # 0.7.3: 목소리를 다시 녹음하는 작업이 '빠르기 바꿔 다시 만들기'로 보였다(빠르기를 안 바꿨는데)
        title = (f"{STAGE_KO[stage]}: {p['title'][:22]}" if not then else
                 f"목소리 다시 녹음하고 다시 만들기: {p['title'][:16]}" if feedback.strip() else
                 f"빠르기 바꿔 다시 만들기: {p['title'][:18]}")
        return self.jobs.submit("stage", title, run, ref=pid)

    def approve_stage(self, pid: str, stage: str, ticks: dict[str, Any] | None = None,
                      thumb: int | None = None) -> dict[str, Any]:
        self._need("produce")
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요.")
        p = P.approve(self.state, pid, stage, ticks, thumb)
        self.events.add(f"{STAGE_KO[stage]} 단계에 '좋아요': {p['title'][:22]}", "ok")
        if (p.get("auto") or {}).get("hold"):
            p = self.state.update_project(pid, self._unhold)
        if stage == "check":
            self._upload_after_check(pid)
        self.wake()
        return p

    def _upload_after_check(self, pid: str) -> None:
        """0.5.1: 대표님이 영상·썸네일을 확인(검수 통과)하면 바로 예약 업로드를 시작한다(설정에서 끌 수 있다)."""
        a = self.state.settings().get("auto") or {}
        if not a.get("upload_after_check", True) or not self.state.permission()["upload"]:
            return
        try:
            self.run_stage(pid, "schedule")
            self.events.add("검수를 통과해서 예약 업로드를 시작했어요", "ok")
        except StudioError as e:
            self.events.add(f"예약 업로드는 직접 눌러 주세요: {e}", "warn")

    def save_script(self, pid: str, edited: dict[str, Any]) -> dict[str, Any]:
        """대본 칸에서 직접 고친 것을 저장한다. 목소리까지 만든 카드는 고친 장면만 새로 만들고 영상까지 다시 만든다."""
        p = self.state.project(pid)
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        scenes = edited.get("scenes")
        if isinstance(scenes, list) and len(scenes) != len((p.get("script") or {}).get("scenes") or []):
            raise StudioError("장면 수는 여기서 바꿀 수 없어요. 수정 요청으로 다시 써 주세요.")
        lines = [{"i": i, **{k: e[k] for k in ("say", "show") if isinstance((e or {}).get(k), str)}}
                 for i, e in enumerate(scenes or []) if isinstance(e, dict)]
        extra = {k: edited[k] for k in ("title", "hook", "description", "hashtags") if k in edited}
        out = self.edit_lines(pid, lines, extra=extra)
        q = out["project"]
        q["rebuild"] = {"job": out["job"], "scenes": out["scenes"]}     # 화면에서 알림에 쓴다(저장하지 않는 값)
        return q

    def edit_lines(self, pid: str, lines: list[dict[str, Any]], force: list[int] | None = None,
                   extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """장면의 말(자막)·화면 글자를 고친다(편집실 자막 고치기, 대본 칸 직접 고치기).

        목소리까지 만든 카드는 고친 장면만 새로 만든다: 그 장면 화면(큰 글자·그림)을 새 말에 맞게 연출 감독이
        다시 짜고, 말이 바뀐 줄만 목소리를 새로 읽고(나머지 줄은 만든 그대로), 영상까지 한 작업에서 다시 만든다.
        """
        self._need("produce")
        busy = self.jobs.pending(ref=pid)
        if busy:
            raise StudioError("하던 작업을 멈추는 중이에요. 몇 초 뒤에 다시 눌러 주세요." if busy.cancelled
                              else "이 영상은 지금 작업 중이에요. 끝난 뒤에 고쳐 주세요.")
        cfg = self._cfg()
        cfg["compliance"] = self.state.settings().get("compliance")
        with self._auto_lock:                    # 자동 제작이 그 사이에 이 카드를 건드리지 않게
            p, said, redo = P.edit_lines(self.state, cfg, pid, lines, force, extra)
            if (p.get("auto") or {}).get("hold"):
                p = self.state.update_project(pid, self._unhold)
            job = self._rebuild_scenes(pid, said, redo) if redo and p["stages"]["voice"]["state"] == RUNNING else None
        if job is not None:
            names = ", ".join(f"{i + 1}번" for i in redo)
            self.events.add(f"자막을 고쳐서 {names} 장면을 새로 만들어요({p['title'][:30]})")
        self.wake()
        return {"job": job.id if job else "", "scenes": redo if job else [], "project": self.project_detail(pid)}

    def _rebuild_scenes(self, pid: str, said: list[int], redo: list[int]) -> Job:
        """자막을 고친 장면만 다시 만든다: (검수) → 화면 다시 짜기 → 고친 줄 목소리 → 영상."""
        names = ", ".join(f"{i + 1}번" for i in redo)

        def run(job: Job) -> None:
            stage = "voice"
            try:
                app = self.app(job)
                if self.state.project(pid).get("review_stale"):      # 확정하지 않은 대본은 고친 대본을 다시 검수한다
                    stage = "script"
                    P.RUNNERS["script"](app, self.state, pid, job, mode="review")
                    try:
                        P.approve(self.state, pid, "script")
                    except StudioError as e:
                        self.state.update_project(pid, lambda q: P.mark(q, "voice", IDLE, error="", note=""))
                        job.step(note=f"고친 대본이 검수에서 막혔어요. 대본 칸에서 확인해 주세요: {e}")
                        return
                    stage = "voice"
                    self.state.update_project(pid, lambda q: P.mark(q, "voice", RUNNING, error="", note=""))
                job.step(0.04, f"{names} 장면 화면을 새 말에 맞게 다시 짜는 중이에요")
                d = VIS.replan_scenes(app, self.state.project(pid), redo)

                def put(q: dict[str, Any]) -> None:
                    q.pop("pending_said", None)
                    q.pop("pending_redo", None)
                    sc = q["script"]
                    d["sig"] = VIS.script_sig(sc)
                    d["changed"] = sorted(set(d.get("changed") or []) | set(redo))
                    q["direction"] = d
                    rules = self.state.settings().get("compliance")
                    q["law"] = compliance.scan_script(sc, rules, P.law_extra(app.cfg))
                q = self.state.update_project(pid, put)
                try:
                    (P.work_dir(app, pid) / "대본.json").write_text(json.dumps(q["script"], ensure_ascii=False, indent=2),
                                                                encoding="utf-8")
                except OSError:
                    pass
                P.RUNNERS["voice"](app, self.state, pid, job, mode="write", only=said)
                stage = "edit"
                self._then_edit(pid, job)
            except Exception as e:
                if job.cancelled:
                    raise JobCancelled("멈췄어요") from None
                msg = str(e) or type(e).__name__

                def failed(q: dict[str, Any]) -> None:
                    P.mark(q, stage, FAILED, error=msg[:500])
                    if stage == "script":            # 검수를 받지 못했다: 목소리는 아직 시작하지 않은 것으로 둔다
                        P.mark(q, "voice", IDLE, error="", note="")
                if stage != "edit":                 # 영상 단계 실패는 _then_edit 가 적는다
                    self.state.update_project(pid, failed)
                raise
            finally:
                self.wake()

        p = self.state.project(pid) or {}
        return self.jobs.submit("stage", f"자막 고친 장면 다시 만들기: {str(p.get('title') or '')[:16]}", run, ref=pid)

    # ------------------------------------------------------------------ 카드 지우기 · 방향 다시 잡고 새로 만들기(0.5.1)
    def _drop_output(self, pid: str, waits: list[Job]) -> None:
        """카드의 작업 폴더(그림·목소리·영상)를 지운다. 멈추는 중인 작업이 있으면 끝난 뒤에 지운다."""
        import shutil

        if not re.fullmatch(r"P\d{8}-\d{2}", pid):
            return
        folder = self.paths.output / pid

        def go() -> None:
            deadline = time.time() + 900
            while any(j.status in ("queued", "running") for j in waits) and time.time() < deadline:
                time.sleep(1.0)
            for _ in range(6):                    # 화면에서 영상을 보고 있으면 윈도가 잠깐 지우지 못하게 한다
                shutil.rmtree(folder, ignore_errors=True)
                if not folder.exists():
                    return
                time.sleep(3.0)

        threading.Thread(target=go, name=f"drop-{pid}", daemon=True).start()

    def delete_project(self, pid: str) -> dict[str, Any]:
        """영상 카드를 지운다(만드는 중이면 멈춘다). 유튜브에 올린 영상은 건드리지 않는다."""
        p = self.state.project(pid)
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        up = p.get("upload") or {}
        if up.get("youtube_id") and not up.get("gone"):
            raise StudioError("유튜브에 올린 영상이에요. 유튜브 영상은 유튜브 스튜디오에서 지우고, 카드는 '보관'으로 치워 주세요.")
        stopped = self.jobs.cancel(pid)
        self.state.delete_project(pid)
        self._drop_output(pid, stopped)
        self.events.add(f"영상 카드를 지웠어요: {p['title'][:24]}" + (" (만들던 작업도 멈췄어요)" if stopped else ""), "ok")
        self.wake()
        return {"deleted": pid}

    def restart_project(self, pid: str, f: dict[str, Any]) -> dict[str, Any]:
        """방향을 다시 잡아 처음부터 새로 만든다: 고친 제목·방향 메모·형식으로 새 카드를 만들어 바로 시작하고,
        예전 카드는 지운다(만드는 중이면 멈춘다). 회의 대본을 그대로 쓸지는 keep_script 로 고른다."""
        self._need("produce")
        p = self.state.project(pid)
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        up = p.get("upload") or {}
        if up.get("youtube_id") and not up.get("gone"):
            raise StudioError("이미 유튜브에 올린 영상이에요. 새 카드로 만들어 주세요.")
        if p.get("footage"):
            raise StudioError("내 영상 카드는 '처음부터 다시 편집'으로 다시 만들어요.")
        title = str(f.get("title") or "").strip() or p["title"]
        memo = str(f["memo"]) if isinstance(f.get("memo"), str) else str(p.get("memo") or "")
        fmt = f.get("format") if f.get("format") in FORMAT_KO else p.get("format", "qa")
        shape = f.get("shape") if f.get("shape") in VIS.SHAPES else VIS.shape_of(p)
        keep = bool(f.get("keep_script")) and bool(p.get("meeting_script"))
        new = self.state.new_project(title, p.get("pillar", ""), fmt, p.get("kind", "자체"), memo,
                                     p.get("source", ""), shape)
        old_auto = p.get("auto") if isinstance(p.get("auto"), dict) else {}

        def carry(q: dict[str, Any]) -> None:
            if old_auto.get("on"):
                q["auto"] = {"on": True, "hold": "", "hold_at": "", "by": old_auto.get("by") or "manual"}
            if keep:
                q["meeting_script"] = copy.deepcopy(p["meeting_script"])
            q["replaces"] = pid

        self.state.update_project(new["id"], carry)
        stopped = self.jobs.cancel(pid)
        self.state.delete_project(pid)
        self._drop_output(pid, stopped)
        self.events.add(f"방향을 다시 잡아 처음부터 새로 만들어요: {title[:24]}", "ok")
        try:
            self.run_stage(new["id"], "plan")
        except StudioError as e:
            self.events.add(f"새 카드는 만들었어요. 조사는 직접 눌러 주세요: {e}", "warn")
        self.wake()
        return self.project_detail(new["id"])

    def archive_project(self, pid: str, archived: bool = True) -> dict[str, Any]:
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요.")
        return self.state.update_project(pid, lambda p: p.__setitem__("archived", bool(archived)))

    # ------------------------------------------------------------------ 0.5.1 제작 라이브
    def live_view(self) -> dict[str, Any]:
        """제작 라이브 화면: 아직 다 만들지 않은 카드마다 지금 모습(대본 줄·목소리·그림·렌더 미리 보기).

        화면이 2~3초마다 묻는다. 파일은 이름과 만든 때만 알려 주고, 그림은 /files/ 로 따로 받는다.
        """
        settings = self.state.settings()
        rate = float(settings.get("usd_krw", 1350))
        doing: dict[str, dict[str, Any]] = {}
        queue: list[str] = []
        for j in reversed(self.jobs.public(rate, limit=40)):          # 오래된 것부터: 같은 카드면 새 일이 남는다
            if j["ref"] and j["status"] in ("queued", "running"):
                doing[j["ref"]] = j
                if j["status"] == "queued" and j["ref"] not in queue:
                    queue.append(j["ref"])
        rows: list[dict[str, Any]] = []
        for p in self.state.projects():
            c = card(p)
            pid = p["id"]
            if c["stage"] == "done" and pid not in doing:
                continue
            work = self.paths.output / pid
            sc = p.get("script") or {}
            lines = [str(x.get("say") or "") for x in (sc.get("scenes") or [])]
            if not lines and isinstance(p.get("meeting_script"), dict):
                lines = [str(x) for x in (p["meeting_script"].get("cards") or [])]
            d = p.get("direction") or {}
            scenes = []
            for x in d.get("scenes") or []:
                img = str(x.get("image") or "")
                scenes.append({"visual": str(x.get("visual") or ""), "motion": str(x.get("motion") or ""),
                               "image": img if img and (work / img).exists() else ""})
            imgs: list[dict[str, Any]] = []
            try:
                files = [f for f in (work / "img").glob("*.jpg") if f.is_file()]
                files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
                imgs = [{"file": "img/" + f.name, "t": round(f.stat().st_mtime, 1)} for f in files[:16]]
            except OSError:
                pass
            try:
                live = work / "live.jpg"
                live_t = round(live.stat().st_mtime, 1) if live.is_file() else 0.0
            except OSError:
                live_t = 0.0
            v = p.get("voice") or {}
            vid = p.get("video") or {}
            checks = P.merged_checks(p) if p.get("checks") is not None else None    # 지금 규칙으로 다시 본 결과
            rows.append({
                **c, "job": doing.get(pid),
                "lines": [ln[:160] for ln in lines[:16]], "hook": str(sc.get("hook") or "")[:160],
                "memo": str(p.get("memo") or "")[:240], "format": str(p.get("format") or ""),
                "scenes": scenes, "board": [str(f) for f in ((p.get("board") or {}).get("files") or [])],
                "board_at": str((p.get("board") or {}).get("at") or ""), "imgs": imgs, "live": live_t,
                "voice": {"total": float(v.get("total") or 0), "spans": v.get("spans") or [],
                          "clips": len(v.get("clips") or [])},
                "video": {"seconds": float(vid.get("seconds") or 0), "file": str(vid.get("file") or "")} if vid else None,
                "checks": None if checks is None else {
                    "ok": sum(1 for x in checks if x.get("ok")),
                    "warn": sum(1 for x in checks if not x.get("ok") and x.get("level") == "warn"),
                    "block": sum(1 for x in checks if not x.get("ok") and x.get("level") == "block")},
            })
        # 도는 일 → 기다리는 일 → 대표님 차례 → 나머지 순서
        order = {"running": 0, "queued": 1}
        rows.sort(key=lambda r: (order.get((r["job"] or {}).get("status", ""), 2 if r["states"].get(r["stage"]) == READY else 3),
                                 queue.index(r["id"]) if r["id"] in queue else 0))
        auto = settings.get("auto") or {}
        return {"bundle": self.bundle_id, "cards": rows[:12], "queue": queue,
                "voice_label": str(auto.get("voice") or ""), "now": time.time()}

    def project_detail(self, pid: str) -> dict[str, Any]:
        p = self.state.project(pid)
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        p["stage"] = current_stage(p)
        if p.get("checks") is not None:
            p["checks"] = P.merged_checks(p)
        p["share_info"] = self._share_info(p)
        p["speed"] = self._speed_info(p)
        return p

    def _speed_info(self, p: dict[str, Any]) -> dict[str, Any]:
        """편집실의 목소리 빠르기 칸에 보일 내용(빠르기를 바꿀 때 크레딧이 드는 줄이 몇 개인지까지)."""
        from .. import tts

        v = p.get("voice") if isinstance(p.get("voice"), dict) else None
        scenes = ((p.get("script") or {}).get("scenes")) or []
        folder = self.paths.output / p["id"]
        try:
            voice = tts.Voice(self._cfg(quiet=True))
            paid = voice.paid
            raw = sum(1 for i, s in enumerate(scenes) if voice.can_reuse(str(s.get("say") or ""), folder / f"voice_{i:02d}.wav"))
        except Exception:
            paid, raw = True, 0
        return {"now": (clean_speed(v.get("speed", 1.0)) or 1.0) if v else None,   # 지금 목소리를 만든 빠르기
                "next": P.speed_of(p, self.state.settings()),                    # 다음에 목소리를 만들 때 빠르기
                "default": self.state.settings().get("voice_speed"),             # 채널 기본값(처음 만들 때)
                "lines": len(scenes), "raw": raw, "paid": paid,                  # raw: 크레딧 없이 다시 다듬을 수 있는 줄
                "min": VOICE_SPEED_MIN, "max": VOICE_SPEED_MAX}

    def set_speed(self, pid: str, speed: Any) -> dict[str, Any]:
        """이 영상의 목소리 빠르기를 바꾼다.

        목소리가 이미 있으면 받아 둔 원본을 새 빠르기로 다시 다듬고(원본이 있는 줄은 크레딧이 들지 않는다),
        영상까지 만들었던 카드는 같은 작업에서 영상도 새로 만든다.
        """
        sp = clean_speed(speed)
        if sp is None:
            raise StudioError(f"빠르기는 {VOICE_SPEED_MIN}~{VOICE_SPEED_MAX}배 사이로 골라 주세요.")
        p = self.state.project(pid)
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요. 끝난 뒤에 바꿔 주세요.")
        if P.uploaded(p):
            raise StudioError("이미 예약 업로드한 영상이에요.")
        if "footage" in p:
            raise StudioError("직접 찍은 영상은 목소리 빠르기를 바꿀 수 없어요.")
        had_voice = isinstance(p.get("voice"), dict) and p["stages"]["voice"]["state"] in (READY, APPROVED)
        had_video = had_voice and p["stages"]["edit"]["state"] in (READY, APPROVED)
        old = p.get("voice_speed")

        def put(value: Any) -> Callable[[dict[str, Any]], None]:
            return lambda q: q.pop("voice_speed", None) if value is None else q.__setitem__("voice_speed", value)

        self.state.update_project(pid, put(sp))
        if not had_voice:
            self.events.add(f"목소리 빠르기를 {sp:g}배로 정했어요. 목소리를 만들 때 써요({p['title'][:30]})")
            return {"job": "", "project": self.project_detail(pid)}
        try:
            job = self.run_stage(pid, "voice", then="edit" if had_video else "")
        except StudioError:
            self.state.update_project(pid, put(old))          # 시작하지 못했으면 빠르기도 그대로 둔다
            raise
        self.events.add(f"목소리 빠르기를 {sp:g}배로 바꿔서 다시 만들어요({p['title'][:30]})")
        return {"job": job.id, "project": self.project_detail(pid)}

    def _then_edit(self, pid: str, job: Job) -> None:
        """빠르기를 바꾼 목소리에 '좋아요'를 누르고 같은 작업에서 영상을 새로 만든다."""
        p = self.state.project(pid) or {}
        if (p.get("stages") or {}).get("voice", {}).get("state") != READY:
            return
        try:
            P.approve(self.state, pid, "voice")
        except StudioError as e:                   # 예: 3분이 넘는 쇼츠 — 목소리 단계에서 대표님이 보게 둔다
            job.step(note=f"목소리는 다시 만들었어요. 영상은 만들지 않았어요: {e}")
            return

        def begin(q: dict[str, Any]) -> None:
            self._unhold(q)
            P.mark(q, "edit", RUNNING, error="", note="")
            P.reset_after(q, "edit")

        self.state.update_project(pid, begin)
        try:
            P.RUNNERS["edit"](self.app(job), self.state, pid, job, scene=None, mode="write", publish_at="")
        except Exception as e:
            if job.cancelled:
                raise JobCancelled("멈췄어요") from None
            msg = str(e) or type(e).__name__
            self.state.update_project(pid, lambda q: P.mark(q, "edit", FAILED, error=msg[:500]))
            raise

    def schedule_preview(self, pid: str, publish_at: str = "") -> dict[str, Any]:
        return P.preview(self.app(), self.state, pid, publish_at)

    def _warn_uploads(self) -> None:
        """유튜브에 공개 예약이나 썸네일을 못 건 영상을 알림(경고)으로 한 번씩 알린다."""
        for q in self.state.projects(include_archived=True):
            up = q.get("upload") or {}
            title = str((q.get("script") or {}).get("title") or q.get("title") or "")[:30]
            for key, flag, text in (("publish_error", "warned_publish", "공개 예약을 유튜브에 걸지 못했어요"),
                                    ("thumb_error", "warned_thumb", "썸네일을 유튜브에 올리지 못했어요")):
                if up.get(key) and not up.get(flag):
                    self.events.add(f"⚠ '{title}' {text}: {up[key]}. 카드 '올리기'에서 다시 해 주세요.", "warn")
                    self.state.update_project(q["id"], lambda p, flag=flag: p["upload"].__setitem__(flag, True))

    def upload_fix(self, pid: str, what: str) -> dict[str, Any]:
        """올린 영상에 공개 예약 시각(publish)이나 고른 썸네일(thumb)을 유튜브에 다시 건다."""
        self._need("upload")
        if what not in ("publish", "thumb"):
            raise StudioError("무엇을 다시 할지 모르겠어요.")
        p = self.state.project(pid)
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        P._uploaded_id(p)
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요.")
        key = "publish_error" if what == "publish" else "thumb_error"
        name = "공개 예약 다시 잡기" if what == "publish" else "썸네일 다시 올리기"

        def run(job: Job) -> None:
            from .. import youtube as yt

            job.step(0.3, "유튜브에 다시 보내는 중이에요")
            try:
                msg = (P.fix_publish if what == "publish" else P.fix_thumb)(self.app(job), self.state, pid)
            except StudioError:
                raise
            except Exception as e:
                reason = yt.why(e) if what == "publish" else yt.thumb_reason(e)
                self.state.update_project(pid, lambda q: q["upload"].__setitem__(key, reason))
                raise StudioError(reason) from None
            job.step(1.0, msg)
            self.events.add(f"{msg}({str(p.get('title') or '')[:24]})", "ok")

        job = self.jobs.submit("upload_fix", f"{name}: {str(p.get('title') or '')[:18]}", run, ref=pid, lane="link")
        return {"job": job.id}

    def launch_now(self, publish_at: str = "") -> Job:
        """첫 공개 묶음이 다 모이기 전에, 비공개로 올려 둔 영상만으로 공개 시각을 잡는다."""
        self._need("upload")
        if self.jobs.pending("launch"):
            raise StudioError("첫 공개 시각을 잡는 중이에요.")
        L = P.launch_info(self.state)
        if not L["active"]:
            raise StudioError("첫 공개 묶음이 꺼져 있거나 이미 공개 시각을 잡았어요.")
        if not L["batch"]:
            raise StudioError("아직 비공개로 올려 둔 영상이 없어요.")

        def run(job: Job) -> None:
            job.step(0.3, "비공개로 올려 둔 영상들의 공개 시각을 잡는 중이에요")
            res = P.launch_now(self.app(job), self.state, publish_at)
            for text in res["notes"]:
                job.step(note=text)
            bad = len(res["notes"])          # 0.5.1: 유튜브에 예약을 못 건 영상 수(잘된 것처럼 알리지 않는다)
            if bad:
                self.events.add(f"첫 공개 시각을 {res['publish_text']}로 정했지만 {res['count']}개 가운데 "
                                f"{bad}개는 유튜브에 예약을 걸지 못했어요", "warn")
            else:
                self.events.add(f"첫 공개 시각을 잡았어요: {res['publish_text']}에 {res['count']}개", "ok")
            self._warn_uploads()

        return self.jobs.submit("launch", "첫 공개 시각 잡기", run)

    # ------------------------------------------------------------------ 4-1. 자동 제작(0.3.4)
    # 스튜디오가 켜져 있는 동안 관리실이 몇 초마다 auto_tick 을 부른다. 오래 걸리는 일은 한 번에 하나만 시작한다.
    # 카드마다 기획 → 대본 → 목소리 → 편집 → 검수까지 단계를 알아서 넘기고, 검수 결과가 나오면 멈춰서
    # 대표님 승인을 기다린다('검수 통과'와 '예약 업로드'는 대표님이 누른다). 걸리거나 실패하면 그 카드만 멈춘다.
    def auto_allowed(self) -> bool:
        """첫 묶음(첫콜막콜)은 매일 10시 예약 작업이 따로 만들어서 자동 제작 스위치를 쓰지 않는다.
        배포판의 첫 묶음은 다른 묶음과 똑같이 자동 제작을 쓴다."""
        return not B.legacy_first(self.paths.root, self.bundle_id)

    def _keep_ready(self) -> int:
        """올리기 전 영상을 몇 개까지 만들어 둘지(설정 파일의 schedule.keep_ready, 1~6)."""
        sched = self._cfg(quiet=True).get("schedule") or {}
        try:
            n = int(sched.get("keep_ready", 3))
        except (TypeError, ValueError):
            n = 3
        return max(1, min(KEEP_READY_MAX, n))

    def set_auto(self, on: bool) -> dict[str, Any]:
        if not self.auto_allowed():
            raise StudioError("첫콜막콜 묶음은 매일 10시 예약 작업이 따로 만들어요. 자동 제작 스위치는 다른 묶음에서 써요.")
        before = bool((self.state.settings().get("auto") or {}).get("on"))
        self.state.set_auto(on=bool(on))
        if before != bool(on):
            self.events.add("자동 제작을 켰어요. 스튜디오가 켜져 있는 동안 영상을 이어서 만들어요." if on
                            else "자동 제작을 껐어요. 하던 단계는 끝까지 하고 멈춰요.", "ok" if on else "info")
        self._cache.pop("auto", None)
        self.wake()
        return self.auto_status()

    def stop_auto(self, now: bool = True) -> dict[str, Any]:
        """자동 제작을 멈춘다(2026-12-06 대표님 요청). now=True 면 지금 만들던 단계도 바로 멈춘다
        (그 단계는 '대기'로 돌아가서, 다시 켜면 그 단계 처음부터 다시 한다). 유튜브에 올리는 중인 일은 끝까지 둔다."""
        if not self.auto_allowed():
            raise StudioError("첫콜막콜 묶음은 매일 10시 예약 작업이 따로 만들어요. 자동 제작 스위치는 다른 묶음에서 써요.")
        self.state.set_auto(on=False)
        stopped: list[str] = []
        if now:
            for j in self.jobs.public(1.0, limit=60):
                if j["status"] not in ("queued", "running") or j["kind"] not in ("stage", "shorts") or not j["ref"]:
                    continue
                p = self.state.project(j["ref"]) or {}
                if p and current_stage(p) == "schedule":
                    continue                          # 유튜브에 올리는 중이면 끝까지(반쯤 올라간 영상이 남지 않게)
                for job in self.jobs.cancel(j["ref"]):
                    stopped.append(job.title)
        self.events.add("자동 제작을 멈췄어요." + (f" 하던 일도 멈추게 했어요: {', '.join(stopped)[:120]}"
                                               "(지금 받고 있는 AI 답까지만 하고 멈춰요). 다시 켜면 그 단계부터 이어서 만들어요."
                                               if stopped else " 다시 켜면 이어서 만들어요."), "warn")
        self._cache.pop("auto", None)
        self.wake()
        return {**self.auto_status(), "stopped": stopped}

    def project_auto(self, pid: str, on: bool) -> dict[str, Any]:
        """카드 하나를 자동 제작에 넣거나(멈춘 표시는 지운다) 뺀다."""
        if not self.auto_allowed():
            raise StudioError("첫콜막콜 묶음은 자동 제작을 쓰지 않아요.")
        p = self.state.project(pid)
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        if P.uploaded(p):
            raise StudioError("이미 예약 업로드한 영상이에요.")
        if p.get("archived"):
            raise StudioError("보관한 카드예요. 꺼낸 뒤에 눌러 주세요.")

        def fn(p: dict[str, Any]) -> None:
            a = p.get("auto") if isinstance(p.get("auto"), dict) else {}
            a.update(on=bool(on), hold="", hold_at="")
            a.setdefault("by", "manual")
            p["auto"] = a
            st = current_stage(p)
            if on and st not in ("schedule", "done") and p["stages"][st]["state"] == FAILED:
                P.mark(p, st, IDLE, error="")          # '자동으로 이어서' = 멈춘 단계를 다시 해 본다

        if on and self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요. 끝난 뒤에 눌러 주세요.")
        self.state.update_project(pid, fn)
        self.events.add(("자동 제작에 넣었어요: " if on else "자동 제작에서 뺐어요: ") + p["title"][:30],
                        "ok" if on else "info")
        self._cache.pop("auto", None)
        self.wake()
        return self.project_detail(pid)

    @staticmethod
    def _unhold(p: dict[str, Any]) -> None:
        """대표님이 카드에 손을 대면 '자동 제작 멈춤' 표시를 푼다(다시 막히면 그때 또 멈춘다)."""
        a = p.get("auto")
        if isinstance(a, dict) and a.get("hold"):
            a.update(hold="", hold_at="")

    def _auto_hold(self, pid: str, why: str) -> None:
        """자동 제작에서 이 카드만 멈춘다(다른 카드는 계속 만든다)."""
        why = str(why or "까닭을 알 수 없어요").strip()
        p = self.state.update_project(pid, lambda p: p.setdefault("auto", {}).update(hold=why[:600], hold_at=now_iso()))
        self.events.add(f"자동 제작을 멈췄어요({p['title'][:30]}). {why}"[:300], "error")

    def _auto_survey(self) -> dict[str, Any]:
        """지금 자동 제작이 할 일과 대표님을 기다리는 것을 살핀다(아무것도 바꾸지 않는다)."""
        a = self.state.settings().get("auto") or {}
        out: dict[str, Any] = {"allowed": self.auto_allowed(), "on": bool(a.get("on")),
                               "voice_ok": bool(a.get("voice_ok")), "voice": str(a.get("voice") or ""),
                               "blocked": "", "actions": [], "run": None, "approval": [], "held": [],
                               "voice_wait": [], "working": "", "count": 0, "keep": self._keep_ready(),
                               "need_topic": False}
        if not out["allowed"] or not out["on"]:
            return out
        if self._auto_paused:
            out["blocked"] = "회의 결과를 옮기는 중이에요. 끝나면 이어서 만들어요."
        elif not self.state.permission()["produce"]:
            out["blocked"] = "제작 권한이 꺼져 있어서 기다려요. 방향을 확정하고 권한 화면에서 제작 권한을 켜 주세요."
        elif not self.connections()["claude"]:
            out["blocked"] = "Claude 키가 없어서 기다려요. 설정 화면에서 연결 상태를 확인해 주세요."
        stage_job = self.jobs.pending("stage")
        if stage_job is not None:
            out["working"] = stage_job.title
        # 만든 순서대로(같은 초에 만든 카드는 번호 순서로)
        projects = sorted((p for p in self.state.projects() if not P.uploaded(p)),
                          key=lambda p: (str(p.get("created_at") or ""), p["id"]))
        out["count"] = len(projects)
        for p in projects:
            a = p.get("auto") or {}
            if not a.get("on"):
                continue
            brief = {"id": p["id"], "title": (p.get("script") or {}).get("title") or p["title"]}
            if a.get("hold"):
                out["held"].append({**brief, "why": a["hold"]})
                continue
            st = current_stage(p)
            if st in ("schedule", "done"):
                continue                                  # 검수를 통과한 뒤는 대표님이 예약 업로드할 차례
            state = p["stages"][st]["state"]
            if (VIS.shape_of(p) == "long" and p.get("video") and "shorts" not in p and a.get("on")
                    and (self.state.settings().get("main_shape") == "both")
                    and not self.jobs.pending(kind="shorts", ref=p["id"]) and out["run"] is None):
                out["run"] = ("shorts", p["id"], st, "")          # 롱폼을 다 만들면 쇼츠를 뽑는다(둘 다 모드)
            if st == "check" and state == READY:
                if (self.state.settings().get("auto") or {}).get("full"):
                    out["actions"].append(("approve_full", p["id"], st, ""))   # 전체 자동: 검수·썸네일까지
                else:
                    out["approval"].append(brief)         # 대표님이 영상을 보고 '검수 통과'를 누를 차례
                continue
            if state == RUNNING or self.jobs.pending(ref=p["id"]):
                continue
            if state == FAILED:
                out["actions"].append(("hold", p["id"], st, p["stages"][st].get("error") or "단계가 멈췄어요."))
            elif state == READY and st == "script" and p.get("review_stale"):
                if out["run"] is None:                    # 대표님이 직접 고친 대본은 검수부터 다시 받는다
                    out["run"] = ("run", p["id"], st, "review")
            elif state == READY:
                out["actions"].append(("approve", p["id"], st, ""))
            elif state == IDLE:
                if st == "voice" and not out["voice_ok"]:
                    out["voice_wait"].append(brief)
                elif out["run"] is None:
                    out["run"] = ("run", p["id"], st, "write")
        if out["blocked"]:
            out["actions"], out["run"] = [], None
        elif stage_job is not None:
            out["run"] = None                             # 영상 단계는 묶음마다 한 번에 하나씩
        # 0.6.3: 자동 제작은 회의방에서 '제작 들어가자' 한 편(카드)만 한다. 새 주제를 스스로 골라 카드를 만들지 않는다(대표님 요청)
        out["need_topic"] = False
        return out

    def _fresh_topics(self) -> list[dict[str, Any]]:
        """지금 방향을 확정한 뒤에 고른 추천 주제 가운데 아직 카드로 만들지 않은 것."""
        sug = self.suggestions()
        confirmed_at = str(self.state.direction().get("confirmed_at") or "")
        if not confirmed_at or str(sug.get("at") or "") < confirmed_at:
            return []
        used = {_norm_title(p["title"]) for p in self.state.projects(include_archived=True)}
        return [t for t in (sug.get("topics") or []) if isinstance(t, dict) and _norm_title(t.get("title"))
                and _norm_title(t.get("title")) not in used]

    def _topic_ready(self) -> bool:
        """새 주제 카드를 지금 만들 수 있는지(쓸 추천이 남았거나, 새로 고를 때가 됐는지)."""
        if self._fresh_topics():
            return True
        return not self.jobs.pending("suggest") and time.time() - self._auto_suggested >= SUGGEST_GAP

    def auto_pending(self) -> bool:
        """자동 제작이 지금 할 일이 남았는지(창을 닫아도 할 일이 있으면 스튜디오를 끄지 않으려고)."""
        try:
            s = self._auto_survey()
            if not s["on"] or s["blocked"]:
                return False
            return bool(s["actions"] or s["run"] or s["working"] or (s["need_topic"] and self._topic_ready()))
        except Exception:
            return False

    def auto_tick(self) -> str:
        """자동 제작에서 할 일을 한다. '좋아요'처럼 바로 끝나는 일은 이어서 하고, 오래 걸리는 일은 하나만 시작한다.

        한 일을 짧게 돌려준다(시험과 기록용): "" 할 일 없음, "job" 작업 시작, 그 밖에는 마지막으로 한 일.
        """
        if not self._auto_lock.acquire(blocking=False):
            return ""
        try:
            last = ""
            for _ in range(12):
                act = self._auto_step()
                if act in ("", "job"):
                    return act or last
                last = act
            return last
        finally:
            self._cache.pop("auto", None)
            self._auto_lock.release()

    def _auto_step(self) -> str:
        s = self._auto_survey()
        if not s["on"] or s["blocked"]:
            return ""
        for kind, pid, stage, why in s["actions"]:
            p = self.state.project(pid)
            if not p or current_stage(p) != stage:
                continue
            if kind == "hold":
                self._auto_hold(pid, f"{STAGE_KO[stage]} 단계가 멈췄어요: {why}")
                return "hold"
            if kind == "approve_full":
                # 0.5.5: 참고 항목은 넘어간다. 올리면 안 되는 것(영상 파일이 깨짐, 법에 걸리는 표현 같은 것)만 멈춘다
                bad = P.blocked_checks(P.merged_checks(p))
                if bad:
                    self._auto_hold(pid, "전체 자동인데 검수에서 막힌 항목이 있어서 멈췄어요: " + ", ".join(bad)
                                    + ". 고치면 자동 제작이 이어서 해요.")
                    return "hold"
                try:
                    P.approve(self.state, pid, "check")
                except StudioError as e:
                    self._auto_hold(pid, f"검수 단계에서 멈췄어요. {e}")
                    return "hold"
                self.events.add(f"전체 자동: 검수를 통과시키고 추천 썸네일로 올려요({p['title'][:30]})", "ok")
                self._upload_after_check(pid)
                return "job"
            try:
                P.approve(self.state, pid, stage)
            except StudioError as e:
                now = self.state.project(pid) or {}
                if (now.get("stages") or {}).get(stage, {}).get("state") == APPROVED:
                    continue                              # 그 사이에 대표님이 먼저 눌렀다
                why = str(e).replace(". 고친 뒤에 '좋아요'를 눌러 주세요.", ". 고치면 자동 제작이 이어서 해요.")
                self._auto_hold(pid, f"{STAGE_KO[stage]} 단계에서 멈췄어요. {why}")
                return "hold"
            self.events.add(f"자동 제작: {STAGE_KO[stage]} 단계에 '좋아요'를 눌렀어요({p['title'][:30]})")
            return "approve"
        if s["run"] is not None and s["run"][0] == "shorts":
            try:
                self.shorts_from_long(s["run"][1])
            except StudioError:
                self.state.update_project(s["run"][1], lambda p: p.__setitem__("shorts", []))
                return ""
            return "job"
        if s["run"] is not None:
            _, pid, stage, mode = s["run"]
            try:
                self.run_stage(pid, stage, mode=mode)
            except StudioError as e:
                now = self.state.project(pid) or {}
                if self.jobs.pending(ref=pid) or (now.get("stages") or {}).get(stage, {}).get("state") == RUNNING:
                    return ""                             # 그 사이에 대표님이 먼저 시작했다
                if not self.state.permission()["produce"]:
                    return ""                             # 그 사이에 권한이 꺼졌다(다음 번에 '기다려요'로 보인다)
                self._auto_hold(pid, f"{STAGE_KO[stage]} 단계를 시작하지 못했어요. {e}")
                return "hold"
            return "job"
        if s["need_topic"]:
            return self._auto_topic()
        return ""

    def _auto_topic(self) -> str:
        """올리기 전 영상이 모자라면 새 카드를 만든다.

        0.5.0.1: 주제 지도(단기)에 아직 안 만든 주제가 있으면 날짜 순서대로 그것부터 만든다.
        주제 지도가 비었거나 다 만들었으면 확정한 방향에 맞는 새 주제를 고른다(한 시간에 한 번까지).
        """
        nxt = self._roadmap_next()
        if nxt:
            fmt = nxt.get("format") if nxt.get("format") in FORMAT_KO else "qa"
            memo = f"주제 지도({nxt.get('date', '')}) · 첫 한마디: {nxt.get('hook', '')} · 까닭: {nxt.get('why', '')}"
            p = self.state.new_project(str(nxt["title"]), str(nxt.get("pillar") or ""), fmt, "자체", memo, "주제 지도")

            def mark(p: dict[str, Any], day: str = str(nxt.get("date") or "")) -> None:
                p["auto"] = {"on": True, "hold": "", "by": "roadmap"}
                if day:
                    p["plan_date"] = day          # 0.5.2: 계획한 날 저녁에 올리려고
            self.state.update_project(p["id"], mark)
            self.events.add(f"자동 제작: 주제 지도 {nxt.get('date', '')} 주제로 카드를 만들었어요({p['title'][:30]})", "ok")
            return "topic"
        topics = self._fresh_topics()
        if topics:
            t = topics[0]
            p = self.state.new_project(str(t["title"]), str(t.get("pillar") or ""), str(t.get("format") or "qa"),
                                       str(t.get("kind") or "자체"), str(t.get("why") or ""), "자동 추천")
            self.state.update_project(p["id"], lambda p: p.__setitem__("auto", {"on": True, "hold": "", "by": "suggest"}))
            self.events.add(f"자동 제작: 확정한 방향에 맞는 새 주제로 카드를 만들었어요({p['title'][:30]})", "ok")
            return "topic"
        if self.jobs.pending("suggest") or time.time() - self._auto_suggested < SUGGEST_GAP:
            return ""
        self._auto_suggested = time.time()
        self.suggest_topics()
        return "job"

    def auto_status(self) -> dict[str, Any]:
        """화면에 보일 자동 제작 상황(화면이 몇 초마다 묻기 때문에 잠깐 기억해 둔다)."""
        sig = (self.state.rev, self._auto_paused,
               tuple((j["id"], j["status"]) for j in self.jobs.public(1.0, limit=8)), int(time.time() / 5))
        return self._cached("auto", sig, self._auto_status)

    def _auto_status(self) -> dict[str, Any]:
        s = self._auto_survey()
        parts: list[str] = []
        mode = "none"
        if s["allowed"] and not s["on"]:
            mode = "off"
            parts.append("꺼져 있어요. 켜면 스튜디오가 켜져 있는 동안 영상을 알아서 이어서 만들어요.")
        elif s["allowed"]:
            if s["blocked"]:
                mode = "blocked"
                parts.append(s["blocked"])
            elif s["working"]:
                mode = "working"
                parts.append(f"만드는 중이에요: {s['working']}")
            elif s["run"] or s["actions"]:
                mode = "working"
                parts.append("다음 단계를 시작해요.")
            elif self.jobs.pending("suggest"):
                mode = "working"
                parts.append("확정한 방향에 맞는 새 주제를 고르는 중이에요.")
            elif s["need_topic"]:
                mode = "idle"
                parts.append("확정한 방향에 맞는 새 주제를 골라서 다음 영상을 만들어요." if self._topic_ready() else
                             "새 주제는 한 시간에 한 번까지 골라요. 시간이 되면 다시 골라요.")
            else:
                mode = "idle"
            if s["voice_wait"]:
                mode = "voice" if mode == "idle" else mode
                parts.append(f"목소리를 골라야 이어서 만들어요(기다리는 영상 {len(s['voice_wait'])}개). "
                             "아래 '목소리 고르기'에서 샘플을 듣고 골라 주세요.")
            if s["approval"]:
                mode = "approval" if mode == "idle" else mode
                after = (self.state.settings().get("auto") or {}).get("upload_after_check", True)
                parts.append(f"확인을 기다리는 영상이 {len(s['approval'])}개예요. 작업판에서 영상과 썸네일을 보고 "
                             + ("'검수 통과'를 누르면 바로 예약 업로드돼요." if after and self.state.permission()["upload"]
                                else "'검수 통과'를 누른 뒤 '예약 업로드'를 눌러야 올라가요."))
            if s["held"]:
                mode = "held" if mode == "idle" else mode
                parts.append(f"멈춘 영상이 {len(s['held'])}개예요. 카드에서 까닭을 보고 고친 뒤 '자동으로 이어서'를 눌러 주세요.")
            if mode == "idle" and not s["need_topic"]:
                parts.append("지금은 할 일이 없어요.")
            if not s["blocked"] and s["count"] >= s["keep"]:
                parts.append(f"올리기 전 영상이 {s['keep']}개가 되면 새 영상은 더 만들지 않고 기다려요.")
        opts = self.state.settings().get("auto") or {}
        return {"allowed": s["allowed"], "on": s["on"], "mode": mode, "text": " ".join(parts),
                "full": bool(opts.get("full")), "upload_after_check": bool(opts.get("upload_after_check", True)),
                "voice_ok": s["voice_ok"], "voice": s["voice"], "keep": s["keep"], "count": s["count"],
                "approval": s["approval"], "held": s["held"], "voice_wait": s["voice_wait"]}

    # ---- 회의 결과로 자동 제작 시작
    def _meeting_notice(self, mid: str, text: str) -> None:
        try:
            self.state.update_meeting(mid, lambda m: m["messages"].append({"role": "notice", "text": text, "at": now_iso()}))
        except StudioError:
            pass

    def finalize_meeting(self, mid: str) -> Job:
        """회의 내용으로 방향서를 다시 정리해 확정하고, 확정한 대본마다 영상 카드를 만들고, 자동 제작을 켠다."""
        if not self.auto_allowed():
            raise StudioError("첫콜막콜 묶음은 자동 제작을 쓰지 않아요. 방향 화면에서 확정해 주세요.")
        m = self.state.meeting(mid)
        if not m:
            raise StudioError("회의를 찾지 못했어요.")
        if not any(x.get("role") == "user" for x in m.get("messages", [])):
            raise StudioError("회의에서 한마디라도 나눈 뒤에 할 수 있어요.")
        if m.get("busy"):
            raise StudioError("답을 쓰는 중이에요. 답이 끝난 뒤에 눌러 주세요.")
        if not self.connections()["claude"]:
            raise StudioError("Claude 키가 없어요. 설정 화면에서 연결 상태를 확인해 주세요.")
        if self.jobs.pending("finalize") or self.jobs.pending("draft"):
            raise StudioError("회의 결과를 옮기는 중이에요. 끝날 때까지 기다려 주세요.")

        def run(job: Job) -> None:
            self._auto_paused = True
            try:
                self._finalize(mid, job)
            except Exception as e:
                if not isinstance(e, StudioError) or "방향서를 확정하지 못해서" not in str(e):
                    self._meeting_notice(mid, "회의 결과를 옮기지 못했어요(" + (str(e)[:200] or type(e).__name__)
                                         + "). 잠시 뒤 '확정하고 자동 제작 시작'을 다시 눌러 주세요.")
                raise
            finally:
                self._auto_paused = False
                self._cache.pop("auto", None)
                self.wake()

        return self.jobs.submit("finalize", "회의 결과로 자동 제작 시작", run, ref=mid, lane="chat")

    def meeting_cards(self, mid: str) -> Job:
        """0.5.1: 방향서는 그대로 두고, 회의에서 확정한 대본으로 영상 카드만 만든다(이미 만든 대본은 건너뛴다)."""
        if not self.auto_allowed():
            raise StudioError("첫콜막콜 묶음은 자동 제작을 쓰지 않아요.")
        m = self.state.meeting(mid)
        if not m:
            raise StudioError("회의를 찾지 못했어요.")
        if not self.state.direction().get("confirmed"):
            raise StudioError("방향서를 먼저 확정해 주세요. '이대로 확정 → 자동 제작'을 누르면 같이 해요.")
        if self.jobs.pending("finalize"):
            raise StudioError("회의 결과를 옮기는 중이에요. 끝날 때까지 기다려 주세요.")

        def run(job: Job) -> None:
            app = self.app(job)
            msgs = (self.state.meeting(mid) or {}).get("messages", [])
            job.step(0.2, "회의에서 확정한 대본을 찾는 중이에요")
            found = M.extract(app.brain, self.state.direction(), msgs)
            made, same, updated = self._cards_from_meeting(mid, found["scripts"])
            lines = ["방향서는 그대로 두고, 회의에서 확정한 대본으로 영상 카드를 만들었어요."]
            if made:
                lines += ["", f"**새 카드 {len(made)}개**"] + [f"- {t}" for t in made]
            if updated:
                lines += ["", f"대본이 바뀐 카드 {len(updated)}개는 확정본으로 바꿔서 대본부터 다시 만들어요."]
            if same:
                lines += ["", f"이미 카드로 만든 대본 {len(same)}개는 다시 만들지 않았어요."]
            if not made and not same and not updated:
                lines += ["", "확정한 대본을 찾지 못했어요."]
            if found.get("unclear"):
                lines += ["", "옮기지 않은 것:"] + [f"- {x}" for x in found["unclear"]]
            self._meeting_notice(mid, "\n".join(lines))
            self.events.add(f"회의 대본으로 카드 {len(made)}개를 만들었어요", "ok")
            self.wake()

        return self.jobs.submit("finalize", "회의 대본으로 카드 만들기", run, ref=mid, lane="chat")

    def _finalize(self, mid: str, job: Job) -> None:
        if self.jobs.pending("stage"):
            job.step(0.02, "만들던 영상 단계가 끝나기를 기다리는 중이에요")
            end = time.time() + FINALIZE_WAIT
            while self.jobs.pending("stage"):
                if time.time() > end:
                    raise StudioError("만들던 영상 단계가 오래 걸려서 회의 결과를 옮기지 못했어요.")
                time.sleep(1)
        app = self.app(job)
        msgs = (self.state.meeting(mid) or {}).get("messages", [])
        perm = self.state.permission()
        before = self.state.direction()
        job.step(0.1, "회의 내용으로 방향서를 다시 정리하는 중이에요")
        info: dict[str, Any] = {}
        body = M.draft(app.brain, before, msgs, info=info, whole=True)
        open_points = body.pop("open_points", []) or []
        for key in DIRECTION_REQUIRED:   # 회의에서 다루지 않아 비어 버린 꼭 필요한 칸은 지금 방향서 것을 그대로 쓴다
            if not body.get(key) and (before.get("body") or {}).get(key):
                body[key] = before["body"][key]
        if before.get("confirmed"):
            self.state.reopen_direction()     # 확정한 방향을 고치려면 잠깐 연다(권한은 아래에서 되돌린다)
        self.state.save_direction(body, f"{mid} 회의 결과로 자동 정리했어요.", open_points)
        try:
            d = self.confirm_direction()
        except StudioError as e:
            self._meeting_notice(mid, f"방향서를 확정하지 못해서 자동 제작을 시작하지 않았어요. {e}. 방향 화면에서 "
                                      "빈 칸을 채워 확정하거나, 회의에서 정한 뒤 '확정하고 자동 제작 시작'을 다시 눌러 주세요.")
            raise StudioError(f"방향서를 확정하지 못해서 자동 제작을 시작하지 않았어요. {e}") from e
        self.set_permission(True, True if perm["upload"] else None)
        job.step(0.5, "회의에서 확정한 대본을 찾는 중이에요")
        found = M.extract(app.brain, self.state.direction(), msgs, info=info)
        made, same, updated = self._cards_from_meeting(mid, found["scripts"])
        self.state.set_auto(on=True)
        a = self.state.settings().get("auto") or {}
        lines = [f"회의 결과를 옮겼어요. 방향서 제{d['version']}판을 확정하고 제작 권한과 자동 제작을 켰어요."]
        if made:
            lines += ["", f"**확정한 대본으로 영상 카드 {len(made)}개를 만들었어요.** 위에서부터 차례로 만들어요."]
            lines += [f"- {t}" for t in made]
        if updated:
            lines += ["", f"대본이 바뀐 카드 {len(updated)}개는 확정본으로 바꿔서 대본부터 다시 만들어요."]
        if same:
            lines += ["", f"이 회의에서 이미 카드로 만든 대본 {len(same)}개는 다시 만들지 않았어요."]
        if not made and not same and not updated:
            lines += ["", "확정한 대본을 찾지 못해서 새 카드는 만들지 않았어요. 확정한 방향에 맞는 주제를 골라서 만들어요."]
        if found["unclear"]:
            lines += ["", "옮기지 않은 것(확정했는지 분명하지 않거나 찾지 못했어요):"] + [f"- {x}" for x in found["unclear"]]
        lines += ["", "**대표님이 하실 일**"]
        if not a.get("voice_ok"):
            lines.append("- 묶음 설정의 '자동 제작'에서 목소리 샘플을 듣고 골라 주세요. 고르기 전에는 목소리 단계 앞에서 기다려요.")
        lines.append("- 다 만든 영상은 검수 단계에서 멈춰요. 작업판에서 영상을 보고 '검수 통과'를 누른 뒤 '예약 업로드'를 "
                     "눌러야 올라가요.")
        if not self.state.permission()["upload"]:
            lines.append("- 업로드 권한은 꺼 두었어요. 올릴 때가 되면 권한 화면에서 켜 주세요.")
        if open_points:
            lines += ["", "방향서에서 아직 정하지 못한 것:"] + [f"- {x}" for x in open_points]
        note = self._answered_by(info)
        if note:
            lines += ["", note]
        self._meeting_notice(mid, "\n".join(lines))
        self.events.add(f"회의 결과로 자동 제작을 시작했어요(새 카드 {len(made)}개).", "ok")

    def _cards_from_meeting(self, mid: str, scripts: list[dict[str, Any]]) -> tuple[list[str], list[str], list[str]]:
        """회의에서 확정한 대본마다 영상 카드를 만든다. 돌려주는 값: (새로 만든 것, 그대로 둔 것, 대본을 바꾼 것).

        다시 만들지 않는 것: 같은 대본(제목과 글이 같은 것)으로 만든 카드가 있을 때, 같은 제목의 카드가 아직 만드는 중일 때.
        새로 만드는 것: 대표님이 보관한(지운) 카드뿐일 때, 다 만든 영상이 있어도 대본 글이 바뀐 새 판일 때(0.5.0.1).
        대본을 바꾸는 것(0.6.3): 같은 제목의 카드가 아직 목소리를 만들기 전이고 글이 바뀌었으면, 새 카드를 만들지 않고
        그 카드의 대본을 확정본으로 바꿔 대본 단계부터 다시 만든다(예: 대본이 잘려 들어간 카드를 바로잡을 때).
        """
        have: dict[str, list[dict[str, Any]]] = {}
        for old in self.state.projects(include_archived=True):
            ms = old.get("meeting_script") or {}
            if ms.get("key") and not old.get("archived"):
                have.setdefault(str(ms["key"]), []).append(old)
        made: list[str] = []
        same: list[str] = []
        updated: list[str] = []
        for sc in scripts:
            key = f"{mid}:{_norm_title(sc['title'])}"
            olds = have.get(key, [])
            if any(list((o.get("meeting_script") or {}).get("cards") or []) == list(sc["cards"]) for o in olds):
                same.append(sc["title"])
                continue
            early = [o for o in olds if current_stage(o) != "done" and not P.uploaded(o)
                     and o["stages"]["voice"]["state"] == IDLE and not self.jobs.pending(ref=o["id"])]
            if early:
                def redo(p: dict[str, Any], cards: list[str] = list(sc["cards"]),
                         notes: list[str] = list(sc.get("notes") or [])) -> None:
                    ms = dict(p.get("meeting_script") or {})
                    ms.update(cards=cards, notes=notes, at=now_iso())
                    p["meeting_script"] = ms
                    P.reset_after(p, "plan")             # 조사는 그대로 두고 대본부터 새로 옮긴다
                    p["auto"] = {"on": True, "hold": "", "by": "meeting"}
                self.state.update_project(early[-1]["id"], redo)
                self.events.add(f"확정한 대본으로 바꿔서 대본부터 다시 만들어요({sc['title'][:30]})", "ok")
                updated.append(sc["title"])
                continue
            if any(current_stage(o) != "done" for o in olds):
                same.append(sc["title"])
                continue
            p = self.state.new_project(sc["title"], sc.get("pillar", ""), sc.get("format", "qa"), sc.get("kind", "자체"),
                                       "", f"회의 {mid}")
            cards, notes = list(sc["cards"]), list(sc.get("notes") or [])
            ask = ("회의에서 확정한 아래 대본의 숫자·사건·제도를 확인할 근거 자료를 찾아 주세요. 대본은 바꾸지 않아요.\n"
                   + "\n".join(f"- {c}" for c in cards))[:1500]

            def fill(p: dict[str, Any], key: str = key, cards: list[str] = cards, notes: list[str] = notes,
                     ask: str = ask) -> None:
                p["meeting_script"] = {"meeting": mid, "key": key, "cards": cards, "notes": notes, "at": now_iso()}
                p["auto"] = {"on": True, "hold": "", "by": "meeting"}
                p["stages"]["plan"]["feedback"] = [ask]

            self.state.update_project(p["id"], fill)
            have.setdefault(key, []).append(self.state.project(p["id"]) or p)
            made.append(sc["title"])
        return made, same, updated

    # ---- 목소리 고르기(자동 제작이 목소리 단계로 넘어가기 전에)
    @staticmethod
    def _windows_voices() -> list[dict[str, str]]:
        """이 PC에 깔린 윈도우 음성(이름, 언어, 성별). 윈도우가 아니거나 읽지 못하면 빈 목록."""
        if os.name != "nt":
            return []
        ps = ("Add-Type -AssemblyName System.Speech; "
              "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "foreach ($v in $s.GetInstalledVoices()) { if ($v.Enabled) { $i = $v.VoiceInfo; "
              "Write-Output ($i.Name + [char]9 + $i.Culture.Name + [char]9 + $i.Gender) } }; $s.Dispose()")
        enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
        try:
            proc = subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", enc], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=40, **media.no_window())
        except Exception:
            return []
        out = []
        for line in (proc.stdout or "").splitlines():
            parts = line.strip().split("\t")
            if len(parts) >= 2 and parts[0] and '"' not in parts[0]:
                out.append({"name": parts[0], "culture": parts[1], "gender": parts[2] if len(parts) > 2 else ""})
        return out

    def _first_voice(self) -> dict[str, Any]:
        """첫 묶음(첫콜막콜)이 쓰는 목소리 설정."""
        if self.bundle_id == B.FIRST:
            return dict(self._cfg(quiet=True).get("voice") or {})
        try:
            return dict(load_config(B.paths_for(self.paths.root, B.FIRST)).get("voice") or {})
        except Exception:
            return {}

    @staticmethod
    def _voice_sig(c: dict[str, Any], ko: list[str]) -> tuple[Any, ...]:
        """실제로 같은 소리가 나는 설정인지 견주는 값(윈도우 음성 이름을 비워 두면 첫 한국어 음성을 쓴다)."""
        prov = str(c.get("provider") or "silent")
        if prov == "windows":
            try:
                rate = int(float(c.get("windows_rate", 1)))
            except (TypeError, ValueError):
                rate = 1
            return prov, str(c.get("windows_voice") or (ko[0] if ko else "")), rate
        if prov == "typecast":
            try:
                tempo = round(float(c.get("typecast_tempo", 1.0)), 2)
            except (TypeError, ValueError):
                tempo = 1.0
            return prov, str(c.get("typecast_voice_id") or ""), tempo
        if prov == "elevenlabs":
            return prov, str(c.get("elevenlabs_voice_id") or "")
        return (prov,)

    @staticmethod
    def _voice_label(c: dict[str, Any], ko: list[str]) -> str:
        prov = str(c.get("provider") or "silent")
        if prov == "windows":
            name = str(c.get("windows_voice") or (ko[0] if ko else "한국어 기본 음성"))
            name = name.replace("Microsoft ", "").replace(" Desktop", "")
            try:
                rate = int(float(c.get("windows_rate", 1)))
            except (TypeError, ValueError):
                rate = 1
            return f"윈도우 {name} · 빠르기 {rate}" + (" (보통)" if rate == 0 else "")
        if prov == "typecast":
            return f"타입캐스트 {c.get('typecast_voice_id', '')} · 빠르기 {float(c.get('typecast_tempo', 1.0)):.1f}"
        if prov == "elevenlabs":
            return f"일레븐랩스 {c.get('elevenlabs_voice_id', '')}"
        return "소리 없음(화면 시험용)"

    def _voice_candidates(self) -> list[dict[str, Any]]:
        """샘플로 들려줄 목소리들: 지금 설정, 윈도우 한국어 음성 빠르기별, 키가 있으면 타입캐스트·일레븐랩스."""
        load_env(self.paths)
        v = dict(self._cfg(quiet=True).get("voice") or {})
        first = self._first_voice()
        ko = [x["name"] for x in self._windows_voices() if x.get("culture", "").lower() == "ko-kr"]
        out: list[dict[str, Any]] = []

        def add(c: dict[str, Any]) -> None:
            sig = self._voice_sig(c, ko)
            if all(self._voice_sig(x, ko) != sig for x in out):
                out.append(c)

        cur = {k: v[k] for k in VOICE_KEYS if k in v}
        cur["provider"] = str(v.get("provider") or "silent")
        add({**cur, "current": True})
        for name in ko:
            for rate in ((0, 2, 4) if len(ko) == 1 else (0, 2)):
                add({"provider": "windows", "windows_voice": name, "windows_rate": rate})
        if secret("TYPECAST_API_KEY"):
            ids = list(dict.fromkeys(x for x in (v.get("typecast_voice_id"), first.get("typecast_voice_id"))
                                     if x and ID_RE.fullmatch(str(x))))
            for vid in ids[:2]:
                for tempo in (1.0, 1.1, 1.2):
                    add({"provider": "typecast", "typecast_voice_id": str(vid), "typecast_tempo": tempo})
        if secret("ELEVENLABS_API_KEY"):
            ids = list(dict.fromkeys(x for x in (v.get("elevenlabs_voice_id"), first.get("elevenlabs_voice_id"))
                                     if x and ID_RE.fullmatch(str(x))))
            for vid in ids[:2]:
                add({"provider": "elevenlabs", "elevenlabs_voice_id": str(vid)})
        mine = self._voice_sig(first, ko) if self.bundle_id != B.FIRST and first else None
        for c in out:
            c["label"] = ("지금 설정 · " if c.get("current") else "") + self._voice_label(c, ko)
            c["same_as_first"] = mine is not None and self._voice_sig(c, ko) == mine
        return out[:10]

    def _synth_sample(self, cand: dict[str, Any], text: str, out: Path) -> None:
        from .. import tts

        cfg = copy.deepcopy(self._cfg(quiet=True))
        vc = cfg.setdefault("voice", {})
        for key in VOICE_KEYS:
            if key in cand:
                vc[key] = cand[key]
        tts.Voice(cfg).synth(text, out, P.speed_of({}, self.state.settings()))     # 실제 영상과 같은 빠르기로 들어 본다

    def voice_samples(self) -> Job:
        if self.jobs.pending("voicesample"):
            raise StudioError("목소리 샘플을 만드는 중이에요.")

        def run(job: Job) -> None:
            job.step(0.05, "이 PC에서 쓸 수 있는 목소리를 찾는 중이에요")
            cands = self._voice_candidates()
            text = self.profile["test_line"].format(channel=self.bundle_info()["name"])
            folder = self.paths.output / VOICE_SAMPLE_DIR
            for old in folder.glob("voice_sample_*.wav"):      # 지난번 샘플은 지운다(번호가 섞이지 않게)
                old.unlink(missing_ok=True)
            items, errors = [], []
            for i, c in enumerate(cands):
                job.step(0.1 + 0.85 * i / max(1, len(cands)), f"샘플 {i + 1}/{len(cands)}: {c['label']}")
                name = f"voice_sample_{i + 1}.wav"
                try:
                    self._synth_sample(c, text, folder / name)
                except Exception as e:      # 한 목소리가 안 돼도 나머지는 만든다
                    errors.append(f"{c['label']}: {str(e)[:160] or type(e).__name__}")
                    continue
                items.append({**c, "id": f"s{i + 1}", "file": name})
            write_json(self.state.dir / "voice_samples.json",
                       {"at": now_iso(), "text": text, "items": items, "errors": errors})
            self.state.rev += 1
            if not items:
                raise StudioError("목소리 샘플을 하나도 만들지 못했어요: " + " / ".join(errors))

        return self.jobs.submit("voicesample", "목소리 샘플 만들기", run, lane="chat")

    def voice_samples_info(self) -> dict[str, Any]:
        info = read_json(self.state.dir / "voice_samples.json") or {}
        folder = self.paths.output / VOICE_SAMPLE_DIR
        items = [x for x in info.get("items") or [] if isinstance(x, dict)
                 and (folder / str(x.get("file") or "")).is_file()]
        return {"at": str(info.get("at") or ""), "text": str(info.get("text") or ""), "items": items,
                "errors": list(info.get("errors") or []), "auto": self.auto_status()}

    def choose_voice(self, sample_id: str) -> dict[str, Any]:
        """샘플 가운데 하나를 이 묶음의 목소리로 정한다. 'current' 면 지금 설정을 그대로 쓴다."""
        if not self.auto_allowed():
            raise StudioError("첫콜막콜 묶음은 설정 화면에서 목소리를 정해요.")
        if sample_id == "current":
            label = "지금 설정 · " + self._voice_label(dict(self._cfg(quiet=True).get("voice") or {}), [])
        else:
            info = read_json(self.state.dir / "voice_samples.json") or {}
            pick = next((x for x in info.get("items") or [] if isinstance(x, dict) and x.get("id") == sample_id), None)
            if not pick:
                raise StudioError("고른 샘플을 찾지 못했어요. 샘플을 다시 만들어 주세요.")
            prov = str(pick.get("provider") or "")
            if prov not in VOICE_PROVIDERS:
                raise StudioError("모르는 목소리 방식이에요.")
            todo = [("provider", prov)]
            if prov == "windows":
                todo += [("windows_voice", str(pick.get("windows_voice") or "").replace('"', "")),
                         ("windows_rate", str(int(float(pick.get("windows_rate", 1)))))]
            elif prov == "typecast":
                todo += [("typecast_voice_id", str(pick.get("typecast_voice_id") or "")),
                         ("typecast_tempo", f"{float(pick.get('typecast_tempo', 1.0)):.1f}")]
            elif prov == "elevenlabs":
                todo += [("elevenlabs_voice_id", str(pick.get("elevenlabs_voice_id") or ""))]
                if pick.get("elevenlabs_model"):
                    todo += [("elevenlabs_model", str(pick.get("elevenlabs_model")))]
            for key, val in todo:
                if key.endswith("_voice_id") and not ID_RE.fullmatch(val):
                    raise StudioError("목소리 ID가 이상해서 바꾸지 못했어요.")
            if not pick.get("current"):
                for key, val in todo:
                    try:
                        set_config_value("voice", key, val, self.paths)
                    except KeyError:
                        raise StudioError(f"이 묶음의 설정 파일(config.yaml)에 voice.{key} 칸이 없어서 목소리를 "
                                          "바꾸지 못했어요.") from None
                self._cache.pop("conn", None)
            label = str(pick.get("label") or "")
        self.state.set_auto(voice_ok=True, voice=label)
        self.events.add(f"이 묶음의 목소리를 정했어요: {label}", "ok")
        self._cache.pop("auto", None)
        self.wake()
        return self.auto_status()

    # ------------------------------------------------------------------ 5. 성적
    def refresh_performance(self, auto: bool = False) -> Job:
        """채널 숫자를 가져온다. auto(0.7.5): 하루 한 번 저절로(hub.check_perf) — 날마다 쌓여야 '올린 뒤 7일' 숫자가 생긴다."""
        if self.jobs.pending("performance"):
            raise StudioError("성적을 가져오는 중이에요.")

        def run(job: Job) -> None:
            job.step(0.2, "유튜브에서 우리 채널 숫자를 가져오는 중이에요")
            app = self.app(job)
            yt = app.google.youtube
            try:
                analytics = app.google.analytics
            except Exception:
                analytics = None
            own = R.own(yt, analytics, recent=50)
            self._snap(own)
            old = self.state.performance() or {}
            # 0.7.5: 올린 지 30일 안 된 영상마다 날짜별 조회수(성과 분석의 '1·3·7일째')
            self.state.set_performance({"at": now_iso(), "auto": auto, "channel": own,
                                        "days": PERF.track(old.get("days"), own.get("recent") or [], date.today().isoformat())})
            job.step(0.8, "인스타그램 게시물 숫자를 가져오는 중이에요")
            try:
                self.refresh_share_stats(job)
            except Exception as e:      # 인스타 숫자가 없어도 유튜브 숫자는 남긴다
                job.step(note=f"인스타 숫자는 가져오지 못했어요({type(e).__name__})")

        return self.jobs.submit("performance", "채널 성적 가져오기" + (" (날마다 저절로)" if auto else ""), run)

    def performance(self) -> dict[str, Any]:
        data = self.state.performance()
        snaps = self.state.snapshots()
        return {"data": data, "snapshots": snaps, "posts": self.posts(),
                "analysis": PERF.analyze(data, self._perf_cards(), snaps)}

    def perf_analysis(self) -> dict[str, Any]:
        """0.7.5 성과 분석(성과 화면·회의방이 같이 본다)."""
        return PERF.analyze(self.state.performance(), self._perf_cards(), self.state.snapshots())

    def _perf_cards(self) -> list[dict[str, Any]]:
        """스튜디오 카드 가운데 유튜브에 올린 것(성과 분석이 '우리가 만든 영상'으로 본다)."""
        out = []
        for p in self.state.projects(include_archived=True):
            up = p.get("upload") or {}
            if not up.get("youtube_id"):
                continue
            sc = p.get("script") or {}
            scenes = sc.get("scenes") or []
            first = scenes[0] if scenes and isinstance(scenes[0], dict) else {}
            out.append({"pid": p["id"], "title": sc.get("title") or p.get("title", ""), "youtube_id": str(up["youtube_id"]),
                        "hook": str(first.get("say") or "")[:80], "publish_at": str(up.get("publish_at") or ""),
                        "shape": str(p.get("shape") or "")})
        return out

    # ------------------------------------------------------------------ 묶음
    def _cfg(self, quiet: bool = False) -> dict[str, Any]:
        """이 묶음의 설정 파일(config.yaml). 파일이 바뀌었을 때만 다시 읽는다."""
        try:
            st = self.paths.config.stat()
            return copy.deepcopy(self._cached("cfg", (st.st_mtime_ns, st.st_size), lambda: load_config(self.paths)))
        except Exception as e:
            if quiet:
                return {}
            raise StudioError(f"이 묶음의 설정 파일(config.yaml)을 읽지 못했어요({type(e).__name__}).") from e

    def bundle_info(self) -> dict[str, Any]:
        cfg = self._cfg(quiet=True)
        ch = cfg.get("channel") or {}
        theme = (cfg.get("video") or {}).get("theme") or {}
        sched = cfg.get("schedule") or {}
        return {
            "id": self.bundle_id, "first": self.bundle_id == B.FIRST,
            # 유튜브 예약에 쓰는 일정: 며칠에 1개, 몇 시에 공개(영상마다 예약 단계에서 따로 바꿀 수 있다)
            "every_days": _every_days(sched.get("publish_every_days", 2)) or 2,
            "publish_time": _hhmm(sched.get("publish_time", "19:00")) or "19:00",
            "name": str(ch.get("name") or self.profile["default_name"]),
            "tagline": str(ch.get("tagline") or ""), "host_name": str(ch.get("host_name") or ""),
            "audience": str(ch.get("audience") or ""),
            "contact_label": str(ch.get("contact_label") or self.profile["contact_label"]),
            "open_chat_name": str(ch.get("open_chat_name") or ""), "open_chat_url": str(ch.get("open_chat_url") or ""),
            "template": self.profile["id"], "template_name": self.profile["label"],
            "folder": str(self.paths.home), "direction_labels": self.profile.get("direction_labels") or {},
            # 이 묶음 영상의 색(묶음 고르기 화면에서 간판 색으로 쓴다)
            "theme": {k: str(theme.get(k) or d) for k, d in (("background", "#0E1726"), ("background2", "#16263D"),
                                                            ("accent", "#FFC83D"), ("text", "#FFFFFF"),
                                                            ("muted", "#9FB0C7"))
                      if re.fullmatch(r"#[0-9A-Fa-f]{6}", str(theme.get(k) or d))},
        }

    def link_info(self) -> dict[str, Any]:
        """다른 묶음이 '같은 계정을 쓰고 있지 않은지' 볼 때 쓰는 이 묶음의 연결 계정."""
        from ..store import Store

        meta = Store(self.paths.state).data.get("meta", {})
        ig = ((self.state.settings().get("platforms") or {}).get("instagram") or {}).get("link") or {}
        return {"id": self.bundle_id, "name": self.bundle_info()["name"],
                "channel_id": str(meta.get("channel_id") or ""), "ig_id": str(ig.get("ig_id") or ""),
                # 0.6.3: 이 채널의 메타 토큰이 적힌 .env 이름(값이 아니라 이름만). 만료된 채널이 같은 로그인의 토큰을 같이 쓰려고
                "ig_env": self._ig_env() if ig.get("ig_id") else ""}

    def _no_clash(self, key: str, value: Any, what: str) -> None:
        """다른 묶음과 같은 계정이면 막는다(채널이 섞이지 않게)."""
        if not value:
            return
        clash = next((x for x in self._siblings() if x.get(key) and x[key] == value), None)
        if clash:
            raise StudioError(f"이 {what}은(는) '{clash['name']}' 묶음에도 연결돼 있어요. 묶음마다 다른 계정을 써야 해서 막았어요. "
                              "묶음 설정에서 연결을 확인해 주세요.")

    def light(self) -> dict[str, Any]:
        """왼쪽 위 묶음 이름표에 쓰는 가벼운 요약(1.5초마다 불린다)."""
        def count() -> int:
            cards = [card(p) for p in self.state.projects()]
            return len([c for c in cards if c["stage"] != "done" and c["states"].get(c["stage"]) == "ready"])

        info = self.bundle_info()
        return {"id": self.bundle_id, "name": info["name"], "template": info["template"],
                "busy": self.jobs.active(), "waiting": self._cached("light", self.state.rev, count)}

    def summary(self) -> dict[str, Any]:
        """'묶음 고르기' 화면에 보이는 한 묶음의 요약."""
        s = self.state
        cards = [card(p) for p in s.projects()]
        making = [c for c in cards if c["stage"] != "done"]
        waiting = [c for c in making if c["states"].get(c["stage"]) == "ready"]
        perm, conn, plats = s.permission(), self.connections(), s.settings().get("platforms") or {}
        chips = []
        for k in PLATFORMS:
            v = plats.get(k) or {}
            link = v.get("link") or {}
            label = {"youtube": conn["channel"] if conn["youtube"] else "",
                     "instagram": ("@" + link["username"]) if link.get("username") and conn["instagram"] else ""}.get(k, "")
            chips.append({"key": k, "name": PLATFORM_KO[k], "on": bool(v.get("on")), "linked": bool(label),
                          "label": label or str(v.get("account") or "")})
        return {**self.bundle_info(), "confirmed": bool(s.direction().get("confirmed")),
                "produce": perm["produce"], "upload": perm["upload"],
                "making": len(making), "waiting": len(waiting), "done": len(cards) - len(making),
                "cost": self.costs(), "busy": self.jobs.active(), "platforms": chips, "next": self.next_step()["text"],
                "auto": self.auto_allowed() and bool((s.settings().get("auto") or {}).get("on"))}

    def save_bundle(self, f: dict[str, Any]) -> dict[str, Any]:
        """채널 이름·소개·진행자·시청자·문의처와 올리는 일정을 바꾼다(이 묶음의 config.yaml 에서 그 줄만 고친다)."""
        # (설정 파일의 묶음, 설정 파일의 칸, bundle_info 의 칸, 화면 이름, 값, 줄 끝 설명)
        todo: list[tuple[str, str, str, str, str, str | None]] = []
        for key, label, limit in CHANNEL_FIELDS:
            if key not in f:
                continue
            val = B.clean_text(f[key], limit)
            if key == "name":
                if not val:
                    raise StudioError("채널 이름을 적어 주세요.")
                if any(x.get("name") == val for x in self._siblings()):
                    raise StudioError("같은 이름의 묶음이 이미 있어요.")
            if key == "open_chat_url" and val and not re.fullmatch(r"https?://\S+", val):
                raise StudioError("문의처 주소는 http:// 나 https:// 로 시작해야 해요.")
            todo.append(("channel", key, key, label, val, None))
        if "every_days" in f:
            n = _every_days(f["every_days"])
            if n is None:
                raise StudioError(f"올리는 간격은 1에서 {EVERY_DAYS_MAX} 사이 숫자로 적어 주세요(2면 이틀에 1개).")
            todo.append(("schedule", "publish_every_days", "every_days", "올리는 간격", str(n),
                         "매일 1개" if n == 1 else f"{n}일에 1개"))
        if "publish_time" in f:
            at = _hhmm(f["publish_time"])
            if not at:
                raise StudioError("공개 시각은 19:00처럼 적어 주세요.")
            todo.append(("schedule", "publish_time", "publish_time", "공개 시각", at, None))
        before = self.bundle_info()
        todo = [t for t in todo if str(before.get(t[2], "")) != t[4]]
        for section, key, _, label, val, comment in todo:
            try:
                set_config_value(section, key, val, self.paths, comment=comment)
            except KeyError:
                raise StudioError(f"설정 파일에 '{label}' 칸이 없어서 바꾸지 못했어요. 이 묶음의 config.yaml 을 확인해 주세요.")
        self._cache.pop("cfg", None)
        self._cache.pop("conn", None)
        if todo:
            self.events.add("묶음 설정을 바꿨어요: " + ", ".join(t[3] for t in todo))
            self.state.rev += 1
        return self.bundle_info()

    def change_template(self, template: Any, kind: Any = "") -> dict[str, Any]:
        """0.6.0: 잘못 고른 틀 바로잡기. 회의·조사·영상을 아직 만들지 않은 채널만 바꾼다(지시문이 섞이지 않게)."""
        if B.legacy_first(self.paths.root, self.bundle_id):
            raise StudioError("첫콜막콜 묶음의 틀은 바꿀 수 없어요.")
        template = str(template or "")
        if (self.state.projects(include_archived=True) or self.state.meetings() or self.state.reports()
                or self.state.direction().get("confirmed")):
            raise StudioError("회의·조사·영상을 이미 만든 채널은 틀을 바꿀 수 없어요. 새 채널로 만들어 주세요.")
        if self.jobs.active():
            raise StudioError("하던 작업이 끝난 뒤에 바꿔 주세요.")
        old = self.profile
        if template == old["id"] and (template != "custom" or profmod.clean_kind(kind) == old.get("kind")):
            raise StudioError("이미 그 틀이에요.")
        try:
            B.retemplate(self.paths.root, self.bundle_id, template, kind)
        except B.BundleError as e:
            raise StudioError(str(e)) from e
        self._cache.clear()
        cfg = self._cfg(quiet=True)
        pro = cfg.get("profile") or {}
        self.profile = profmod.by_id(pro.get("template"), pro.get("kind"))
        self.state.retemplate(self.profile["id"], seedmod.seed(self.profile["id"]), seedmod.seed(old["id"]))
        self.events.add(f"채널 틀을 바꿨어요: {old['label']} → {self.profile['label']}", "ok")
        return self.bundle_info()

    # ------------------------------------------------------------------ 0.7.1 채널 썸네일 디자인·학습
    def _thumb_brief(self) -> dict[str, Any]:
        f = TS.path(self.paths.data)
        try:
            st = f.stat()
            stamp: Any = (st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        d = self._cached("thumb", stamp, lambda: TS.load(self.paths.data))
        return {"design": TS.design_of(d), "chosen": bool(d.get("design")), "suggest": bool(d.get("suggest"))}

    def _thumb_shape(self) -> str:
        return "long" if self.state.settings().get("main_shape") in ("long", "both") else "short"

    def _thumb_look(self, shape: str) -> Any:
        """이 채널 글꼴·색으로 썸네일을 그릴 모양(디자인 그림·견본에 쓴다)."""
        from .. import motion
        from .. import thumbs as T

        brand = self.state.settings().get("brand") or {}
        W, H = T.SIZES[shape]
        try:
            theme = dict(((load_config(self.paths).get("video") or {}).get("theme")) or {})
        except Exception:
            theme = {}
        theme.update(brand.get("colors") or {})
        return motion.Look(W, H, motion.FontSet.find(self.paths.fonts, str(brand.get("font") or "")), theme=theme)

    def _thumb_demos(self, shape: str) -> dict[str, str]:
        """키 없이 보여 줄 디자인 그림 6장(이 채널 글꼴·색). 처음 한 번만 그리고 output/_thumb/ 에 둔다."""
        import hashlib

        from .. import thumbs as T

        brand = self.state.settings().get("brand") or {}
        sig = hashlib.sha1(json.dumps([brand.get("font"), brand.get("colors"), __version__], ensure_ascii=False,
                                      sort_keys=True).encode()).hexdigest()[:8]
        folder = TS.folder(self.paths.output)
        out: dict[str, str] = {}
        look = None
        for k in T.DESIGNS:
            name = f"demo_{k}_{shape}_{sig}.jpg"
            if not (folder / name).is_file():
                look = look or self._thumb_look(shape)
                for old in folder.glob(f"demo_{k}_{shape}_*.jpg"):
                    old.unlink(missing_ok=True)
                T.save(T.demo(k, look, shape), folder / name)
            out[k] = f"{TS.FOLDER}/{name}"
        return out

    def thumbstyle(self) -> dict[str, Any]:
        shape = self._thumb_shape()
        v = TS.view(TS.load(self.paths.data), bool(VIS.gemini_key()))
        v["shape"] = shape
        try:
            v["demos"] = self._thumb_demos(shape)
        except Exception as e:                   # 글꼴이 없거나 그리기가 실패해도 설정은 보이게
            v["demos"] = {}
            v["demo_error"] = f"{type(e).__name__}: {str(e)[:120]}"
        v["sampling"] = bool(self.jobs.pending(kind="thumbstyle"))
        return v

    def thumbstyle_save(self, body: dict[str, Any]) -> dict[str, Any]:
        if "design" in body:
            TS.set_design(self.paths.data, str(body.get("design") or ""))
            self.events.add(f"이 채널 썸네일 디자인을 '{self._thumb_name(body.get('design'))}'으로 정했어요. 다음 영상부터 그렇게 만들어요.", "ok")
        if "rules" in body:
            TS.set_rules(self.paths.data, body.get("rules"))
        return self.thumbstyle()

    @staticmethod
    def _thumb_name(design: Any) -> str:
        from .. import thumbs as T
        return T.name_of(str(design or ""))

    def thumbstyle_suggest(self, accept: bool) -> dict[str, Any]:
        sug = (TS.load(self.paths.data).get("suggest") or {}).get("design")
        TS.answer_suggest(self.paths.data, bool(accept))
        if accept and sug:
            self.events.add(f"이 채널 썸네일 디자인을 '{self._thumb_name(sug)}'으로 바꿨어요. 다음 영상부터 그렇게 만들어요.", "ok")
        return self.thumbstyle()

    SAMPLE_SCHEMA: dict[str, Any] = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "견본 썸네일 글자 두 줄(줄바꿈 \\n, 강조는 *말*, 한 줄 9자 안팎)"},
            "tag": {"type": "string", "description": "꼬리표 8자 안팎(누구·무엇 이야기인지)"},
            "big": {"type": "string", "description": "크게 쓸 숫자 하나(예: 1.5배, 3만 원)"},
            "labels": {"type": "array", "items": {"type": "string"}, "description": "비교형 [왼쪽, 오른쪽] 이름표(각 8자 안팎)"},
            "person_prompt": {"type": "string", "description": "영어 그림 설명: 이 채널 주제에 맞는 실제 같은 한국 사람(유명인 아님), 감정이 보이게"},
            "scene_prompt": {"type": "string", "description": "영어 그림 설명: 이 채널 주제에 맞는 장면·물건(사람 없이)"},
        },
        "required": ["text", "tag", "big", "labels", "person_prompt", "scene_prompt"],
        "additionalProperties": False,
    }

    def thumbstyle_samples(self) -> Job:
        """이 채널 주제로 디자인 견본 6장을 그린다(제미니 그림 2장 + 디자인 6가지)."""
        from .. import thumbs as T

        key = VIS.gemini_key()
        if not key:
            raise StudioError("제미니 키가 없어서 이 채널 주제로 견본을 그릴 수 없어요. 아래 디자인 그림을 보고 골라 주세요.")
        if not self.connections()["claude"]:
            raise StudioError("Claude 키가 없어요. 연결 센터에서 확인해 주세요.")
        if self.jobs.pending(kind="thumbstyle"):
            raise StudioError("견본을 그리는 중이에요. 끝나면 보여 드릴게요.")
        shape = self._thumb_shape()

        def run(job: Job) -> None:
            import io as _io

            from PIL import Image

            from .. import director as D

            app = self.app(job)
            job.step(0.1, "이 채널 주제로 견본 글과 그림 설명을 정하는 중이에요")
            c = app.brain.ask_json(
                "너는 유튜브 썸네일 디자이너다. 아래 채널에 어울리는 견본 썸네일 하나의 재료를 만든다. "
                "글자는 극단적이고 궁금하게(그러나 지어낸 사실·숫자를 단정하지 않는 견본 문구로).\n" + app.brain.channel_brief(),
                f"영상 형태: {'가로 롱폼(16:9)' if shape == 'long' else '세로 쇼츠(9:16)'}", self.SAMPLE_SCHEMA, effort="low")
            st = VIS.settings(app.cfg)
            pics: dict[str, Image.Image] = {}
            for i, (k, design) in enumerate((("person", "card"), ("scene", "center"))):
                job.step(0.25 + 0.3 * i, f"견본 그림 {i + 1}/2를 그리는 중이에요")
                prompt = str(c.get(f"{k}_prompt") or "")
                data = VIS.draw_one(key, D.image_prompt(prompt, st["style"], shape, thumb=True, design=design), shape,
                                    st["thumb_model"])
                im = Image.open(_io.BytesIO(data))
                im.load()
                pics[k] = im.convert("RGB")
            job.step(0.85, "디자인 6가지로 견본을 만드는 중이에요")
            r = VIS.renderer(app, shape)
            folder = TS.folder(self.paths.output)
            for old in folder.glob(f"sample_*_{shape}*.jpg"):
                old.unlink(missing_ok=True)
            stamp = datetime.now().strftime("%m%d%H%M%S")
            items: dict[str, str] = {}
            use = {"card": "person", "center": "scene", "versus": "scene", "number": "person", "news": "scene",
                   "mood": "scene"}
            for k in T.DESIGNS:
                img = T.compose(pics[use[k]], str(c.get("text") or ""), "center", r.look, shape, design=k,
                                tag=str(c.get("tag") or ""), big=str(c.get("big") or ""),
                                card=pics["scene"] if k == "card" else (pics["person"] if k == "versus" else None),
                                labels=list(c.get("labels") or []))
                name = f"sample_{k}_{shape}_{stamp}.jpg"
                T.save(img, folder / name)
                items[k] = f"{TS.FOLDER}/{name}"
            TS.update(self.paths.data, lambda d: d.update(samples={"at": now_iso(), "shape": shape, "items": items}))
            self.events.add("이 채널 주제로 썸네일 디자인 견본 6장을 그렸어요. 영상 설정 · 브랜드 키트에서 골라 주세요.", "ok")
            job.step(1.0, "견본 6장을 그렸어요")

        return self.jobs.submit("thumbstyle", "썸네일 디자인 견본 그리기", run, lane="chat")

    def thumbstyle_ref_target(self, name: str) -> Path:
        if len(TS.load(self.paths.data)["refs"]) >= TS.MAX_REFS:
            raise StudioError(f"참고 썸네일은 {TS.MAX_REFS}장까지 올릴 수 있어요. 안 쓰는 것을 지운 뒤 올려 주세요.")
        return TS.ref_target(self.paths.output, name)

    def thumbstyle_ref_received(self, target: Path) -> dict[str, Any]:
        from PIL import Image

        try:
            with Image.open(target) as im:
                im.verify()
        except Exception:
            target.unlink(missing_ok=True)
            raise StudioError("사진을 읽지 못했어요. jpg·png 사진으로 올려 주세요.") from None
        TS.add_ref(self.paths.data, target)
        return self.thumbstyle()

    def thumbstyle_ref_delete(self, name: str) -> dict[str, Any]:
        TS.remove_ref(self.paths.data, self.paths.output, name)
        return self.thumbstyle()

    def thumbstyle_analyze(self) -> Job:
        if not TS.load(self.paths.data)["refs"]:
            raise StudioError("참고 썸네일을 먼저 올려 주세요.")
        if not self.connections()["claude"]:
            raise StudioError("Claude 키가 없어요. 연결 센터에서 확인해 주세요.")

        def run(job: Job) -> None:
            app = self.app(job)
            job.step(0.2, "참고 썸네일을 보고 디자인을 뽑는 중이에요")
            d = TS.analyze_refs(app.brain, self.paths.data, self.paths.output)
            sug = (d.get("suggest") or {}).get("design")
            self.events.add("참고 썸네일을 보고 이 채널 썸네일 규칙을 정리했어요"
                            + (f". 가장 가까운 디자인은 '{self._thumb_name(sug)}'이에요(바꿀지 브랜드 키트에서 골라 주세요)" if sug else "")
                            + ".", "ok")

        return self.jobs.submit("thumbstyle", "참고 썸네일 보기", run, lane="chat")

    def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        before = self.state.settings()
        after = self.state.update_settings(patch)
        for key, text in (("compliance", "법 검수 규칙을 바꿨어요."), ("disclosure", "판매원·광고 표시 문구를 바꿨어요."),
                          ("platforms", "올리는 곳 설정을 바꿨어요."), ("share", "올리기 방식을 바꿨어요.")):
            if key in patch and before.get(key) != after.get(key):
                self.events.add(text)
        return after

    # ------------------------------------------------------------------ 계정 연결(로그인과 토큰 입력은 대표님이 직접)
    def connect_youtube(self) -> Job:
        if self.jobs.pending("link"):
            raise StudioError("연결하는 중이에요. 열린 브라우저에서 로그인을 마쳐 주세요.")
        if not self.paths.client_secret.exists():
            raise StudioError("구글 연결 파일(secrets 폴더의 client_secret.json)이 없어요. "
                              "'처음_읽어주세요.txt'의 구글 준비를 먼저 해 주세요.")
        name = self.bundle_info()["name"]

        def run(job: Job) -> str:
            from .. import google_auth, youtube
            from ..store import Store

            job.step(0.2, f"브라우저가 열려요. '{name}' 채널이 있는 구글 계정으로 로그인하고 '계속'까지 눌러 주세요(5분 안에)")
            tpath = google_auth.token_path(self.paths, "youtube")
            backup = tpath.read_bytes() if tpath.exists() else None
            creds = self._google_login(google_auth, name)
            try:
                job.step(0.8, "연결된 채널을 확인하는 중이에요")
                ch = self._my_channel(youtube, google_auth, creds)
                title = str(ch.get("snippet", {}).get("title") or "")
                clash = next((x for x in self._siblings() if x.get("channel_id") and x["channel_id"] == ch["id"]), None)
                if clash:
                    raise StudioError(f"'{title}' 채널은 '{clash['name']}' 묶음에 이미 연결돼 있어요. "
                                      "묶음마다 다른 채널을 써야 해서 연결하지 않았어요.")
            except Exception:
                if backup is None:           # 확인하지 못했으면 새 열쇠는 버리고 예전 상태로 되돌린다
                    tpath.unlink(missing_ok=True)
                else:
                    tpath.write_bytes(backup)
                raise
            store = Store(self.paths.state)
            store.data["meta"].update({"channel_id": ch["id"], "channel_title": title})
            store.save()
            self.state.set_platform_info("youtube", {"channel_id": ch["id"], "title": title,
                                                     "subs": ch.get("statistics", {}).get("subscriberCount")})
            self._cache.pop("conn", None)
            self.events.add(f"유튜브를 연결했어요: {title}", "ok")
            return title

        return self.jobs.submit("link", "유튜브 연결", run, lane="link")

    def _google_login(self, google_auth: Any, name: str) -> Any:
        return google_auth.credentials(self.paths, "youtube", interactive=True, force=True,
                                       prompt=google_auth.PROMPT_FOR.format(channel=name),
                                       done=google_auth.DONE_PAGE, timeout=300)

    @staticmethod
    def _my_channel(youtube: Any, google_auth: Any, creds: Any) -> dict[str, Any]:
        return youtube.my_channel(google_auth.build("youtube", "v3", creds))

    def disconnect_youtube(self) -> dict[str, Any]:
        if self.bundle_id == B.FIRST:
            raise StudioError("첫 묶음의 유튜브 연결은 예약 작업(매일 자동 실행)도 같이 써요. 끊지 말고 '다시 연결'로 바꿔 주세요.")
        if self.jobs.pending("stage") or self.jobs.pending("link"):
            raise StudioError("작업이 끝난 뒤에 눌러 주세요.")
        from .. import google_auth
        from ..store import Store

        google_auth.token_path(self.paths, "youtube").unlink(missing_ok=True)
        store = Store(self.paths.state)
        for key in ("channel_id", "channel_title"):
            store.data["meta"].pop(key, None)
        store.save()
        self.state.set_platform_info("youtube", None)
        self._cache.pop("conn", None)
        self.events.add("유튜브 연결을 끊었어요.")
        return self.connections()

    def _ig_env(self) -> str:
        """인스타그램 토큰을 .env 에 적는 이름(묶음마다 따로)."""
        return "INSTAGRAM_TOKEN" + (f"_{self.paths.bundle.upper()}" if self.paths.bundle else "")

    def ig_client(self, token: str) -> Any:
        from .. import instagram

        return instagram.Client(token)

    def connect_instagram(self, token: str) -> Job:
        token = re.sub(r"\s", "", str(token or ""))
        if not TOKEN_RE.fullmatch(token):
            raise StudioError("토큰 모양이 맞지 않아요. 메타 개발자 화면에서 복사한 액세스 토큰을 그대로 붙여 넣어 주세요.")
        if self.jobs.pending("link"):
            raise StudioError("연결하는 중이에요. 잠시만 기다려 주세요.")

        def run(job: Job) -> str:
            job.step(0.3, "이 토큰으로 올릴 수 있는 인스타 계정을 찾는 중이에요")
            accounts = self.ig_client(token).accounts()
            cur = self._ig_linked()
            if cur:
                # 0.6.3: 이미 연결된 채널은 '토큰 바꾸기' — 계정은 그대로 두고 토큰만 바꾼다(끊었다 다시 고르지 않아도 된다)
                acc = next((a for a in accounts if a["ig_id"] == str(cur.get("ig_id") or "")), None)
                if not acc:
                    raise StudioError(f"이 토큰으로는 지금 연결된 @{cur.get('username', '')} 계정에 올릴 수 없어요. "
                                      "그 계정의 페이스북 페이지를 관리하는 로그인으로 토큰을 만들었는지 확인해 주세요. "
                                      "다른 계정으로 바꾸려면 '연결 끊기'를 누른 뒤 다시 연결해 주세요.")
                self._link_instagram(token, acc, renew=True)
                return acc["username"]
            # 2026-12-08: 다른 묶음에 이미 연결된 계정은 고를 수 없으니 빼고 본다(마리오퀵 새 계정을 넣으려다
            # 토큰에 매일세잔 계정만 들어 있어서 '이미 연결돼 있어요'만 나오던 것)
            taken = {str(x.get("ig_id") or "") for x in self._siblings() if x.get("ig_id")}
            free = [a for a in accounts if a["ig_id"] not in taken]
            if not free:
                names = ", ".join("@" + a["username"] for a in accounts)
                raise StudioError(f"이 토큰으로 올릴 수 있는 계정({names})이 모두 다른 묶음에 이미 연결돼 있어요. "
                                  "이 묶음에 쓸 새 인스타 계정이 토큰에 들어 있지 않아요. 토큰을 만들 때 메타 창에서 "
                                  "'설정 수정(계정 선택)'을 눌러 새 인스타 계정과 그 페이스북 페이지를 체크한 뒤 다시 만들어 주세요.")
            if len(free) == 1:
                self._link_instagram(token, free[0])
                return free[0]["username"]
            accounts = free
            self._ig_pending = (token, accounts)       # 계정이 여러 개면 화면에서 고르게 한다
            self.state.rev += 1
            job.step(note="계정이 여러 개예요. 묶음 설정에서 이 묶음에 쓸 계정을 골라 주세요")
            return ""

        return self.jobs.submit("link", "인스타그램 연결", run, lane="link")

    def instagram_refind(self) -> list[dict[str, str]]:
        """2026-12-08: 이 묶음에 넣어 둔 메타 연결(토큰)을 그대로 써서 올릴 수 있는 인스타 계정을 다시 찾는다.
        페이스북 페이지에 연결된 인스타를 바꿨을 때(마리오퀵 새 계정) 토큰을 다시 넣지 않고 계정만 다시 고르게 한다.
        고르기는 choose_instagram. 토큰 값은 이 PC 안에서만 쓴다(화면·기록에 안 나온다)."""
        token = secret(self._ig_env())
        if not token:
            raise StudioError("이 묶음에 넣어 둔 메타 연결이 없어요. 연결 센터에서 토큰을 넣어 주세요.")
        if self.jobs.pending("post") or self.jobs.pending("link"):
            raise StudioError("올리는 중이에요. 끝난 뒤에 눌러 주세요.")
        accounts = self.ig_client(token).accounts()
        self._ig_pending = (token, accounts)
        self.state.rev += 1
        return [dict(a) for a in accounts]

    def ig_upload_test(self, rel: str) -> Job:
        """2026-12-09 진단: 이 묶음의 인스타 계정으로 영상 하나를 올리기만 하고(게시 안 함) 보내는 시간과 처리 상태를 본다.
        rel 은 묶음 폴더(bundles) 기준 경로(예: ch02/output/P20261206-01/P20261206-01.mp4). 결과는 작업 메모에 남긴다."""
        base = self.paths.output.parent.parent.resolve()
        video = (base / str(rel or "")).resolve()
        if base not in video.parents or video.suffix.lower() != ".mp4" or not video.is_file():
            raise StudioError("묶음 폴더 안의 mp4 파일만 시험할 수 있어요.")
        link = self._ig_linked()
        if not link:
            raise StudioError("인스타그램이 연결돼 있지 않아요.")
        token = secret(self._ig_env())

        def run(job: Job) -> str:
            job.step(0.2, f"@{link.get('username', '')} 계정에 올리기만 시험하는 중이에요(게시 안 함): {video.name}")
            res = self.ig_client(token).upload_only(link["ig_id"], video)
            text = (f"시험 결과 @{link.get('username', '')} · {video.name} · {res['bytes'] / 1_000_000:.1f}MB · "
                    f"보내기 {res.get('upload_seconds')}초 {('오류: ' + res['upload_error']) if res['upload_error'] else '정상'} · "
                    f"상태 {res['status_code']} {res['status']} · 모두 {res.get('waited_seconds')}초")
            self.events.add(text, "info")
            job.step(1.0, text)
            return text

        return self.jobs.submit("post", f"인스타 올리기 시험: {video.name}", run)

    def instagram_choices(self) -> list[dict[str, str]]:
        return [dict(a) for a in (self._ig_pending[1] if self._ig_pending else [])]

    def choose_instagram(self, ig_id: str) -> dict[str, Any]:
        if not self._ig_pending:
            raise StudioError("고를 계정이 없어요. 토큰을 다시 넣어 주세요.")
        token, accounts = self._ig_pending
        acc = next((a for a in accounts if a["ig_id"] == str(ig_id)), None)
        if not acc:
            raise StudioError("목록에 없는 계정이에요.")
        self._link_instagram(token, acc)
        self._ig_pending = None
        return self.connections()

    def _link_instagram(self, token: str, acc: dict[str, str], renew: bool = False) -> None:
        clash = next((x for x in self._siblings() if x.get("ig_id") and x["ig_id"] == acc["ig_id"]), None)
        if clash:
            raise StudioError(f"@{acc['username']} 계정은 '{clash['name']}' 묶음에 이미 연결돼 있어요. "
                              "묶음마다 다른 계정을 써야 해서 연결하지 않았어요.")
        write_env_value(self._ig_env(), token, self.paths)
        self.state.set_platform_info("instagram", {"ig_id": acc["ig_id"], "username": acc["username"],
                                                   "page": acc.get("page", "")})
        self._cache.pop("conn", None)
        self._meta_seen = None                   # 새 토큰: 상태를 다시 본다(못 올린 글은 share_tick 이 다시 올린다)
        self._meta_warned = 0.0
        self.events.add(f"메타(인스타·페북) 토큰을 새로 바꿨어요: @{acc['username']}" if renew
                        else f"인스타그램을 연결했어요: @{acc['username']}", "ok")
        try:                                     # 0.6.3: 토큰이 만료된 다른 채널이 이 토큰을 같이 쓸 수 있는지 바로 보게 한다
            self.nudge()
        except Exception:
            pass

    def disconnect_instagram(self) -> dict[str, Any]:
        if self.jobs.pending("post") or self.jobs.pending("link"):
            raise StudioError("작업이 끝난 뒤에 눌러 주세요.")
        remove_env_value(self._ig_env(), self.paths)
        self.state.set_platform_info("instagram", None)
        self._ig_pending = None
        self._cache.pop("conn", None)
        self.events.add("인스타그램 연결을 끊었어요.")
        return self.connections()

    # ------------------------------------------------------------------ 0.5.2 올리기(유튜브·인스타·페북·틱톡·블로그)
    def _share_platforms(self) -> list[str]:
        plats = self.state.settings().get("platforms") or {}
        return [k for k in SHARE_PLATFORMS if (plats.get(k) or {}).get("on")]

    def _share_set(self) -> dict[str, Any]:
        return clean_share(None, self.state.settings().get("share"))

    def _share_cfg(self) -> dict[str, Any]:
        cfg = self._cfg(quiet=True)
        cfg["disclosure"] = self.state.settings().get("disclosure")
        cfg.setdefault("channel", {}).setdefault("contact_label", self.profile["contact_label"])
        return cfg

    @staticmethod
    def _ig_too_long(p: dict[str, Any]) -> bool:
        """인스타에 그대로는 못 올리는 영상: 90초가 넘거나(길이를 모르면) 롱폼. 이런 영상은 인스타용 요약판으로(2026-12-08)."""
        v = p.get("video") or {}
        try:
            sec = float(v.get("seconds") or 0)
        except (TypeError, ValueError):
            sec = 0.0
        if sec > 0:
            return sec > IG_MAX_SECONDS
        return (v.get("shape") or p.get("shape")) == "long"

    def _ig_linked(self) -> dict[str, Any]:
        link = ((self.state.settings().get("platforms") or {}).get("instagram") or {}).get("link") or {}
        return link if link.get("ig_id") and secret(self._ig_env()) else {}

    @staticmethod
    def _video_url(p: dict[str, Any]) -> str:
        up = p.get("upload") or {}
        return str(up.get("url") or "") if up.get("youtube_id") else ""

    def _live(self, p: dict[str, Any]) -> bool:
        """유튜브에 공개됐는지(예약 시각이 지났는지). 유튜브를 쓰지 않는 묶음은 검수를 마치면 바로."""
        up = p.get("upload") or {}
        if up.get("skipped"):
            return True
        if not up.get("youtube_id"):
            return not P.youtube_on({"platforms": self.state.settings().get("platforms")})
        at = _parse_at(up.get("publish_at"))
        if at is None:
            return not up.get("hold")             # 첫 공개 묶음을 기다리며 비공개로 올려 둔 영상은 아직 공개 전
        return at <= (datetime.now(at.tzinfo) if at.tzinfo else datetime.now())

    def _blog_photos(self, pid: str, p: dict[str, Any]) -> list[str]:
        """블로그 사진: 고른 썸네일 + 장면 미리보기(모두 8장까지). output/<카드>/blog/ 에 가로 720으로 줄여 둔다."""
        from PIL import Image

        work = self.paths.output / pid
        src: list[Path] = []
        th = VIS.chosen_thumb(p, work)
        if th and th.is_file():
            src.append(th)
        board = [work / str(f) for f in ((p.get("board") or {}).get("files") or [])]
        board = [f for f in board if f.is_file()]
        room = SH.BLOG_PHOTOS_MAX - len(src)
        if len(board) > room > 0:          # 장면이 많으면 고르게 골라낸다
            board = [board[round(i * (len(board) - 1) / (room - 1))] for i in range(room)] if room > 1 else board[:1]
        src += board[:max(0, room)]
        if not src:
            src = [work / "blog" / str(x) for x in ((p.get("share") or {}).get("stills") or [])
                   if (work / "blog" / str(x)).is_file()][:SH.BLOG_PHOTOS_MAX]
        out_dir = work / "blog"
        out_dir.mkdir(parents=True, exist_ok=True)
        names: list[str] = []
        for i, f in enumerate(src, 1):
            dst = out_dir / f"사진_{i:02d}.jpg"
            try:
                with Image.open(f) as im:
                    im = im.convert("RGB")
                    if im.width > 720:
                        im = im.resize((720, round(im.height * 720 / im.width)), Image.LANCZOS)
                    im.save(dst, quality=88)
                names.append(f"blog/{dst.name}")
            except Exception:
                continue
        return names

    def _share_info(self, p: dict[str, Any]) -> dict[str, Any]:
        """카드·올리기 화면에 보일 다섯 곳의 글과 상태."""
        platforms = self._share_platforms()
        sset = self._share_set()
        sh = p.get("share") or {}
        texts, posts = sh.get("texts") or {}, sh.get("posts") or {}
        plats = self.state.settings().get("platforms") or {}
        cfg = self._share_cfg() if platforms else {}
        vurl = self._video_url(p)
        photos = [x for x in sh.get("photos") or [] if (self.paths.output / p["id"] / str(x)).is_file()]
        link = self._ig_linked()
        risky = SH.tiktok_risky(p)
        items = []
        for k in SHARE_PLATFORMS:
            on = k in platforms
            hits = SH.hits_for(k, sh.get("law"))
            fin = SH.final(k, texts, p.get("script"), cfg, vurl if k == "blog" else "") if on and texts.get(k) else {}
            item: dict[str, Any] = {
                "key": k, "name": PLATFORM_KO[k], "on": on, "mode": sset.get(k, "manual"), "has": bool(texts.get(k)),
                "texts": texts.get(k) or {}, "final": fin, "hits": hits, "blocked": bool(compliance.blocked(hits)),
                "post": posts.get(k) or {}, "account": str((plats.get(k) or {}).get("account") or ""),
                "linked": bool(link) if k in ("instagram", "facebook") else False,
                "username": link.get("username", "") if k == "instagram" else "",
                "page": link.get("page", "") if k == "facebook" else ""}
            if k == "instagram" and on and self._ig_too_long(p):
                item["teaser"] = f"롱폼이라 인스타에는 {IG_MAX_SECONDS}초 이하 세로 요약판을 따로 만들어 올려요(끝에 '전체는 유튜브에서' 안내)."
            if k == "tiktok":
                item["risky"] = risky
            if k == "blog":
                item["photos"] = photos
                item["blocks"] = SH.blog_blocks(fin.get("text", ""), photos) if fin else []
                item["check"] = SH.blog_check(texts.get("blog") or {}, len(photos)) if texts.get("blog") else []
                item["blog_id"] = sset.get("blog_id", "")
            items.append(item)
        d = self.state.settings().get("disclosure") or {}
        up = p.get("upload") or {}
        ok = p["stages"]["check"]["state"] == APPROVED
        return {"platforms": items, "ready": ok, "at": sh.get("at", ""), "stills": sh.get("stills") or [],
                "photos": photos, "comment": str(d.get("comment") or "") if d.get("on") else "",
                "live": self._live(p) if ok else False, "settings": sset,
                "youtube": {"id": up.get("youtube_id", ""), "url": up.get("url", ""),
                            "publish_at": up.get("publish_at", ""), "skipped": bool(up.get("skipped"))},
                "generating": bool(self.jobs.pending(kind="share", ref=p["id"]))}

    def _share_project(self, pid: str, platform: str | None = None, to_post: bool = False) -> dict[str, Any]:
        p = self.state.project(pid)
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        if p.get("archived"):
            raise StudioError("보관한 카드예요. 꺼낸 뒤에 눌러 주세요.")
        if p["stages"]["check"]["state"] != APPROVED:
            raise StudioError("검수 단계에 '좋아요'를 누른 뒤에 다른 곳에 올릴 수 있어요.")
        if platform is not None:
            SH.need(platform)
            if platform not in self._share_platforms():
                raise StudioError(f"이 묶음은 {PLATFORM_KO[platform]}을(를) 쓰지 않아요. 올리기 화면에서 켜 주세요.")
        if to_post:
            sh = p.get("share") or {}
            if not (sh.get("texts") or {}).get(platform):
                raise StudioError("올릴 글이 아직 없어요. '올릴 글 만들기'를 먼저 눌러 주세요.")
            hard = compliance.blocked(SH.hits_for(platform, sh.get("law")))
            if hard:
                raise StudioError("법 검수에 걸린 표현이 있어요: " + compliance.brief(hard) + ". 글을 고친 뒤에 올려 주세요.")
            if compliance.blocked(p.get("law")):
                raise StudioError("영상 대본에 법 검수에 걸린 표현이 남아 있어요. 대본을 고친 뒤에 올려 주세요.")
            if ((sh.get("posts") or {}).get(platform) or {}).get("state") == POST_POSTED:
                raise StudioError(f"{PLATFORM_KO[platform]}에는 이미 올렸어요.")
        return p

    def _save_share(self, pid: str, texts: dict[str, Any], photos: list[str] | None = None) -> dict[str, Any]:
        rules = self.state.settings().get("compliance")

        def fn(p: dict[str, Any]) -> None:
            sh = p.setdefault("share", {})
            posts = sh.setdefault("posts", {})
            merged = dict(sh.get("texts") or {})
            for k, v in texts.items():
                if (posts.get(k) or {}).get("state") == POST_POSTED:
                    continue                           # 이미 올린 곳의 글은 바꾸지 않는다
                merged[k] = v
            sh["texts"] = merged
            sh["law"] = compliance.scan(SH.parts(merged), rules)
            sh["at"] = now_iso()
            if photos is not None:
                sh["photos"] = photos

        return self.state.update_project(pid, fn)

    def share_generate(self, pid: str) -> Job:
        self._need("produce")
        p = self._share_project(pid)
        platforms = self._share_platforms()
        if not platforms:
            raise StudioError("이 묶음은 유튜브만 쓰고 있어요. 올리기 화면에서 인스타그램·페이스북·틱톡·블로그를 켜면 올릴 글을 만들 수 있어요.")
        if SH.tiktok_risky(p):
            platforms = [k for k in platforms if k != "tiktok"] or platforms
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요. 끝난 뒤에 눌러 주세요.")
        if not self.connections()["claude"]:
            raise StudioError("Claude 키가 없어요. 설정 화면에서 연결 상태를 확인해 주세요.")

        def run(job: Job) -> None:
            job.step(0.2, "올릴 글을 쓰는 중이에요: " + ", ".join(PLATFORM_KO[k] for k in platforms))
            app = self.app(job)
            texts = SH.generate(app.brain, self.state.project(pid) or p, platforms)
            photos: list[str] | None = None
            if "blog" in platforms:
                job.step(0.85, "블로그에 넣을 사진(썸네일·장면)을 고르는 중이에요")
                try:
                    photos = self._blog_photos(pid, self.state.project(pid) or p)
                except Exception as e:      # 사진이 없어도 글은 쓸 수 있다
                    job.step(note=f"사진은 고르지 못했어요({type(e).__name__}). 글만 준비했어요")
            self._save_share(pid, texts, photos)

        return self.jobs.submit("share", f"올릴 글: {p['title'][:22]}", run, ref=pid, lane="chat")

    def share_save(self, pid: str, texts: dict[str, Any]) -> dict[str, Any]:
        """화면에서 직접 고친 글을 저장하고 법 검수를 다시 한다."""
        self._need("produce")
        self._share_project(pid)
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요.")
        on = [k for k in self._share_platforms() if isinstance((texts or {}).get(k), dict)]
        if not on:
            raise StudioError("고칠 글이 없어요.")
        self._save_share(pid, SH.clean(texts, on))
        return self.project_detail(pid)

    def _set_post(self, pid: str, platform: str, post: dict[str, Any] | None) -> dict[str, Any]:
        def fn(p: dict[str, Any]) -> None:
            posts = p.setdefault("share", {}).setdefault("posts", {})
            if post is None:
                posts.pop(platform, None)
            else:
                posts[platform] = post

        return self.state.update_project(pid, fn)

    def share_publish(self, pid: str, platform: str) -> Job:
        """프로그램이 직접 올린다(인스타그램 릴스, 페이스북 페이지 영상, 네이버 블로그). 업로드 권한이 켜져 있어야 한다."""
        SH.need(platform)
        if platform == "blog":
            return self.blog_write(pid, "publish")
        if platform not in ("instagram", "facebook"):
            raise StudioError(f"{PLATFORM_KO[platform]}은(는) 대표님이 앱에서 올려요. '글 복사'와 '영상 받기'를 눌러 올린 뒤 "
                              "'올렸어요'를 눌러 주세요.")
        self._need("upload")
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요. 끝난 뒤에 눌러 주세요.")
        p = self._share_project(pid, platform, to_post=True)
        link = self._ig_linked()
        if not link:
            raise StudioError("인스타그램(메타)이 연결돼 있지 않아요. 연결 센터에서 연결하거나, 글을 복사해서 직접 올려 주세요.")
        self._no_clash("ig_id", link["ig_id"], "인스타그램 계정")
        from .. import instagram

        caption = SH.final(platform, (p.get("share") or {}).get("texts") or {}, p.get("script"), self._share_cfg())["text"]
        teaser = platform == "instagram" and self._ig_too_long(p)
        channel = str(self.bundle_info().get("name") or "").strip()
        if teaser:
            more = f"▶ 전체 영상은 유튜브 '{channel}'에서 볼 수 있어요" if channel else "▶ 전체 영상은 유튜브에서 볼 수 있어요"
            caption = more + "\n\n" + caption
        if len(caption) > instagram.CAPTION_MAX:
            raise StudioError(f"글이 {instagram.CAPTION_MAX}자를 넘어요({len(caption)}자). 줄여 주세요.")
        # 0.7.6: 쇼츠는 고른 썸네일을 맨 앞에 붙인 판(유튜브에 올린 것과 같은 영상)이 있으면 그것을 올린다
        video, front = P.upload_file(p, self.paths.output / pid)
        if not video.is_file():
            raise StudioError("영상 파일을 찾지 못했어요. 편집 단계를 다시 만들어 주세요.")
        d = self.state.settings().get("disclosure") or {}
        token = secret(self._ig_env())

        def run(job: Job) -> None:
            client = self.ig_client(token)
            self._ensure_thumb(pid, job)          # 0.7.1: 썸네일 없이 올리지 않는다
            try:
                if platform == "instagram":
                    ai = bool(d.get("on") and d.get("ai_on"))
                    reel = video
                    if teaser:
                        # 0.6.3: 롱폼은 인스타가 받지 않는다(마리오퀵 1편, 12/8). 앞부분을 말 끊기는 곳에서 90초 안쪽으로 자르고
                        # 세로판 + 끝 안내 화면('전체는 유튜브에서')으로 만든 요약판을 올린다. 원본 영상은 그대로 둔다.
                        job.step(note=f"롱폼이라 인스타용 {IG_MAX_SECONDS}초 요약판(세로)을 만드는 중이에요")
                        reel = self._ig_teaser(video, self.paths.fonts, channel)
                    elif self._landscape(video):
                        # 가로 영상은 가운데에 원본, 위아래는 흐린 배경으로 채운 세로판으로
                        job.step(note="가로 영상이라 인스타용 세로(9:16)로 다시 만드는 중이에요")
                        reel = self._ig_vertical_copy(video)
                    if not teaser and not self._landscape(video):
                        # 12/9: 인스타는 전체 범위 색(yuvj420p) 영상을 받지 않아서, 보통 범위(tv)로 맞춘 판으로 보낸다
                        reel = self._ig_tv_copy(video)
                    offset = None
                    cover = self._ig_cover_image(self.state.project(pid) or p)     # 0.7.1: 방금 만든 썸네일도
                    if front > 0:
                        # 0.7.6: 영상 맨 앞이 이미 고른 썸네일이라 끝에 또 붙이지 않고, 맨 앞 화면을 커버로
                        job.step(note="영상 맨 앞 썸네일 화면을 인스타 커버로 써요")
                        offset = int(front * 500)
                    elif cover is not None:
                        # 2026-12-09: 인스타 커버가 첫 화면(흐린 배경)으로만 나와서, 고른 썸네일을 끝에 0.8초 붙이고 그 화면을 커버로
                        job.step(note="썸네일을 인스타 커버로 넣는 중이에요")
                        reel, offset = self._ig_with_cover(reel, cover)
                    try:
                        res = client.publish_reel(link["ig_id"], reel, caption, step=job.step, ai_label=ai,
                                                  thumb_offset_ms=offset)
                    except instagram.InstagramError as e:
                        # 0.6.3: 인스타가 이 영상 파일 자체를 받지 않았다(같은 영상은 몇 번을 눌러도 똑같이 실패한다).
                        # 인스타 권장 형식으로 다시 만들어 한 번만 더 올린다. 원본 영상은 그대로 둔다.
                        if not any(k in str(e) for k in ("Request processing failed", "OVERALL_TIMEOUT")):
                            raise                             # 12/9: 메타 쪽 시간 초과(OVERALL_TIMEOUT)도 한 번 더 올린다
                        job.step(note="인스타그램이 이 영상 파일을 받지 않았어요. 인스타 권장 형식으로 다시 만들어 한 번 더 올려요")
                        res = client.publish_reel(link["ig_id"], self._ig_safe_copy(reel), caption, step=job.step,
                                                  ai_label=ai, thumb_offset_ms=offset)
                        res["notes"] = list(res.get("notes") or []) + ["인스타 권장 형식으로 다시 만든 영상으로 올렸어요"]
                    account = "@" + link.get("username", "")
                else:
                    page = client.page_for(link["ig_id"])
                    # 0.7.1: 페이스북에도 고른 썸네일을 넣는다(예전에는 페이스북이 아무 장면이나 골랐다)
                    cover = self._ig_cover_image(self.state.project(pid) or p)
                    if cover is not None:
                        job.step(note="고른 썸네일을 페이스북 영상 썸네일로 넣어요")
                    res = client.publish_page_video(page, video, caption, step=job.step, thumb=cover)
                    account = page.get("name", "")
            except Exception as e:
                msg = str(e) or type(e).__name__
                if platform == "facebook":          # 0.6.3: 페이스북에서 난 오류를 '인스타그램이…'로 적던 것
                    msg = msg.replace("인스타그램이 요청을 받지 않았어요", "페이스북이 요청을 받지 않았어요")
                prev = (((self.state.project(pid) or {}).get("share") or {}).get("posts") or {}).get(platform) or {}
                tries = int(prev.get("tries") or (1 if prev.get("state") == POST_FAILED else 0)) + 1
                self._set_post(pid, platform, {"state": POST_FAILED, "error": msg[:300], "at": now_iso(), "tries": tries})
                raise StudioError(msg[:300]) from None
            for text in res.get("notes") or []:
                job.step(note=text)
            self._set_post(pid, platform, {"state": POST_POSTED, "url": res.get("url", ""), "id": res.get("id", ""),
                                           "by": "program", "at": now_iso(), "notes": res.get("notes") or [],
                                           "account": account})
            self.events.add(f"{PLATFORM_KO[platform]}에 올렸어요: {p['title'][:22]}", "ok")

        return self.jobs.submit("post", f"{PLATFORM_KO[platform]} 올리기: {p['title'][:20]}", run, ref=pid)

    @staticmethod
    def _video_size(video: Path) -> tuple[int, int]:
        """영상의 가로·세로 픽셀(ffmpeg -i 로 읽는다). 못 읽으면 (0, 0)."""
        import subprocess

        from .. import media

        try:
            p = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-i", str(video)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60, **media.no_window())
        except Exception:
            return (0, 0)
        for line in (p.stderr or "").splitlines():
            if "Video:" in line:
                m = re.search(r"\b(\d{2,5})x(\d{2,5})\b", line)
                if m:
                    return (int(m.group(1)), int(m.group(2)))
        return (0, 0)

    @classmethod
    def _landscape(cls, video: Path) -> bool:
        w, h = cls._video_size(video)
        return w > 0 and h > 0 and w > h

    @staticmethod
    def _ig_vertical_copy(video: Path) -> Path:
        """0.6.3: 가로 영상을 인스타 릴스용 세로판(1080x1920)으로 만든다. 가운데에 원본 그대로, 위아래는 같은 영상을
        흐리고 어둡게 채운다. 인스타 권장 형식(H.264 High · 30fps · AAC 48kHz · moov 앞쪽). 영상 폴더의 ig/ 에 따로 두고,
        원본보다 새 파일이 이미 있으면 다시 만들지 않는다."""
        from .. import media

        src = Path(video)
        dst = src.parent / "ig" / f"{src.stem}_ig_vtv.mp4"
        if dst.is_file() and dst.stat().st_size > 0 and dst.stat().st_mtime >= src.stat().st_mtime:
            return dst
        dst.parent.mkdir(parents=True, exist_ok=True)
        graph = ("[0:v]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,"
                 "eq=brightness=-0.12,scale=1080:1920,setsar=1[bg];"
                 "[0:v]scale=1080:-2,setsar=1[fg];"
                 f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{IG_TV_RANGE}[v]")
        tmp = dst.with_name(dst.stem + ".part.mp4")
        media.run_ffmpeg(["-i", str(src), "-filter_complex", graph, "-map", "[v]", "-map", "0:a:0?",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-profile:v", "high", "-level", "4.1",
                          "-r", "30", "-g", "60", "-keyint_min", "30", "-sc_threshold", "0", "-bf", "2",
                          "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                          "-movflags", "+faststart", "-use_editlist", "0", "-shortest", str(tmp)])
        tmp.replace(dst)
        return dst

    @staticmethod
    def _cut_point(video: Path, limit: float = IG_TEASER_CUT, floor: float = 45.0) -> float:
        """limit 초 안쪽에서 말이 끊기는(조용한) 가장 늦은 곳. 못 찾으면 limit."""
        import subprocess

        from .. import media

        try:
            p = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-nostats", "-t", f"{limit + 0.5:.2f}", "-i", str(video),
                                "-vn", "-af", "silencedetect=noise=-32dB:d=0.25", "-f", "null", "-"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                               **media.no_window())
            starts = [float(x) for x in re.findall(r"silence_start:\s*([\d.]+)", p.stderr or "")]
        except Exception:
            starts = []
        good = [t for t in starts if floor <= t <= limit - 0.2]
        return round(max(good) + 0.15, 2) if good else limit

    @staticmethod
    def _outro_card(dst: Path, fonts_dir: Path, channel: str) -> Path:
        """요약판 끝 안내 화면(1080x1920): '뒷이야기는 유튜브 ○○에서'."""
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (1080, 1920), (10, 22, 48))
        d = ImageDraw.Draw(img)
        for y in range(1920):                                   # 위에서 아래로 조금 밝아지는 바탕
            c = int(10 + 26 * y / 1920)
            d.line([(0, y), (1080, y)], fill=(c, c + 14, c + 48))
        fonts = sorted(Path(fonts_dir).glob("NotoSansKR-Black*")) + sorted(Path(fonts_dir).glob("*.otf")) \
            + sorted(Path(fonts_dir).glob("*.ttf"))

        def font(size: int) -> Any:
            for f in fonts:
                try:
                    return ImageFont.truetype(str(f), size)
                except Exception:
                    continue
            return ImageFont.load_default()

        lines = [("뒷이야기는", 96, (255, 255, 255)), ("유튜브에서", 132, (255, 214, 0))]
        if channel:
            lines.append((f"'{channel}'", 110, (255, 255, 255)))
        lines.append(("프로필 링크를 눌러 보세요", 58, (200, 214, 240)))
        hs = [s + 40 for _, s, _ in lines]
        y = (1920 - sum(hs)) // 2
        for (text, size, color), h in zip(lines, hs):
            f = font(size)
            w = d.textlength(text, font=f)
            d.text(((1080 - w) / 2, y), text, font=f, fill=color)
            y += h
        dst.parent.mkdir(parents=True, exist_ok=True)
        img.save(dst, quality=92)
        return dst

    @classmethod
    def _ig_teaser(cls, video: Path, fonts_dir: Path, channel: str = "") -> Path:
        """0.6.3: 롱폼의 인스타용 요약판. 앞부분을 90초 안쪽 말 끊기는 곳에서 자르고, 세로(1080x1920, 가로 영상은 위아래
        흐린 배경)로 바꾼 뒤 끝에 안내 화면 3.5초를 붙인다. 영상 폴더의 ig/ 에 두고, 이미 있으면 다시 만들지 않는다."""
        from .. import media

        src = Path(video)
        dst = src.parent / "ig" / f"{src.stem}_ig_teaser{int(IG_TEASER_CUT)}tv.mp4"
        if dst.is_file() and dst.stat().st_size > 0 and dst.stat().st_mtime >= src.stat().st_mtime:
            return dst
        cut = cls._cut_point(src)
        card = cls._outro_card(src.parent / "ig" / f"{src.stem}_ig_outro.jpg", fonts_dir, channel)
        w, h = cls._video_size(src)
        if w > h:
            body = ("split[a][b];[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,"
                    "eq=brightness=-0.12,scale=1080:1920,setsar=1[bg];[b]scale=1080:-2,setsar=1[fg];"
                    "[bg][fg]overlay=(W-w)/2:(H-h)/2")
        else:
            body = "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1"
        fo = max(0.0, cut - 0.4)
        graph = (f"[0:v]trim=end={cut},setpts=PTS-STARTPTS,{body},fps=30,format=yuv420p,fade=t=out:st={fo:.2f}:d=0.4[v0];"
                 f"[0:a]atrim=end={cut},asetpts=PTS-STARTPTS,afade=t=out:st={max(0.0, cut - 0.6):.2f}:d=0.6,"
                 "aresample=48000,aformat=channel_layouts=stereo[a0];"
                 "[1:v]fps=30,scale=1080:1920,setsar=1,format=yuv420p,fade=t=in:st=0:d=0.3[v1];"
                 f"[2:a]atrim=end={IG_OUTRO_SECONDS},aresample=48000,aformat=channel_layouts=stereo[a1];"
                 f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[vc][a];[vc]{IG_TV_RANGE}[v]")
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.stem + ".part.mp4")
        media.run_ffmpeg(["-i", str(src), "-loop", "1", "-t", f"{IG_OUTRO_SECONDS}", "-i", str(card),
                          "-f", "lavfi", "-t", f"{IG_OUTRO_SECONDS}", "-i", "anullsrc=r=48000:cl=stereo",
                          "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-profile:v", "high", "-level", "4.1",
                          *IG_COLOR, "-g", "60", "-keyint_min", "30", "-sc_threshold", "0", "-bf", "2",
                          "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                          "-movflags", "+faststart", "-use_editlist", "0", str(tmp)])
        tmp.replace(dst)
        return dst

    def _ensure_thumb(self, pid: str, job: Job | None = None) -> None:
        """0.7.1: 올리기 전에 썸네일이 꼭 있게(없으면 영상 장면으로 만든다)."""
        p = self.state.project(pid) or {}
        work = self.paths.output / pid
        if VIS.chosen_thumb(p, work) is not None:
            return
        try:
            made = VIS.ensure_thumbs(self.app(job), p, work)
        except Exception as e:
            if job is not None:
                job.step(note=f"썸네일을 만들지 못했어요({type(e).__name__}). 썸네일 없이 올려요")
            return
        if made:
            self.state.update_project(pid, lambda q: q.update(thumbs=made))
            if job is not None:
                job.step(note="썸네일이 없어서 영상 장면으로 썸네일을 만들었어요")

    def _ig_cover_image(self, p: dict[str, Any]) -> Path | None:
        """인스타 커버로 쓸 썸네일: 고른 것(없으면 추천) 파일. 없으면 None."""
        th = p.get("thumbs") or {}
        items = th.get("items") or []
        if not items:
            return None
        i = th.get("chosen") if isinstance(th.get("chosen"), int) else th.get("pick", 0)
        try:
            f = self.paths.output / p["id"] / str(items[int(i)].get("file") or "")
        except (IndexError, TypeError, ValueError):
            return None
        return f if f.is_file() else None

    @classmethod
    def _ig_with_cover(cls, video: Path, cover: Path) -> tuple[Path, int]:
        """영상 끝에 썸네일 화면을 0.8초 붙인 판과, 그 화면의 위치(ms, 인스타 thumb_offset)를 돌려준다.
        가로 썸네일은 세로(1080x1920)에 흐린 배경으로 채워 가운데에 놓는다. 색은 보통 범위(tv)."""
        from PIL import Image, ImageFilter

        from .. import media

        src = Path(video)
        dst = src.parent / f"{src.stem}_cover.mp4"
        w, h = cls._video_size(src)
        w, h = (w, h) if w > 0 and h > 0 else (1080, 1920)
        img = Image.open(cover).convert("RGB")
        if img.width >= img.height and h > w:                    # 가로 썸네일 → 세로 화면
            bg = img.resize((max(1, round(img.width * h / img.height)), h)).filter(ImageFilter.GaussianBlur(28))
            left = (bg.width - w) // 2
            bg = bg.crop((left, 0, left + w, h)).point(lambda v: int(v * 0.6))
            fg = img.resize((w, round(img.height * w / img.width)))
            bg.paste(fg, (0, (h - fg.height) // 2))
            img = bg
        else:
            img = img.resize((w, h))
        still = src.parent / f"{src.stem}_cover.jpg"
        img.save(still, quality=93)
        dur = cls._video_seconds(src) or 0.0
        hold = 0.8
        graph = (f"[0:v]setsar=1,fps=30,{IG_TV_RANGE}[v0];[0:a]aresample=48000,aformat=channel_layouts=stereo[a0];"
                 f"[1:v]scale={w}:{h},setsar=1,fps=30,{IG_TV_RANGE}[v1];"
                 f"[2:a]atrim=end={hold},aresample=48000,aformat=channel_layouts=stereo[a1];"
                 "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]")
        tmp = dst.with_name(dst.stem + ".part.mp4")
        media.run_ffmpeg(["-i", str(src), "-loop", "1", "-t", f"{hold}", "-i", str(still),
                          "-f", "lavfi", "-t", f"{hold}", "-i", "anullsrc=r=48000:cl=stereo",
                          "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-profile:v", "high", "-level", "4.1",
                          *IG_COLOR, "-g", "60", "-keyint_min", "30", "-sc_threshold", "0", "-bf", "2",
                          "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                          "-movflags", "+faststart", "-use_editlist", "0", str(tmp)])
        tmp.replace(dst)
        total = cls._video_seconds(dst) or (dur + hold)
        return dst, int(max(0.0, total - hold / 2) * 1000)

    @staticmethod
    def _ig_tv_copy(video: Path) -> Path:
        """12/9: 세로 쇼츠는 그대로(같은 크기·화질) 색 범위만 보통 범위(tv)·BT.709 로 다시 만든다. 이미 있으면 그대로 쓴다."""
        from .. import media

        src = Path(video)
        dst = src.parent / "ig" / f"{src.stem}_ig_tv.mp4"
        if dst.is_file() and dst.stat().st_size > 0 and dst.stat().st_mtime >= src.stat().st_mtime:
            return dst
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.stem + ".part.mp4")
        media.run_ffmpeg(["-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-vf", f"setsar=1,{IG_TV_RANGE}",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-profile:v", "high", "-level", "4.1",
                          *IG_COLOR, "-r", "30", "-g", "60", "-keyint_min", "30", "-sc_threshold", "0", "-bf", "2",
                          "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                          "-movflags", "+faststart", "-use_editlist", "0", "-shortest", str(tmp)])
        tmp.replace(dst)
        return dst

    @classmethod
    def _ig_safe_copy(cls, video: Path) -> Path:
        """0.6.3: 인스타가 업로드를 'Request processing failed'로 거절한 영상을 인스타 권장 형식으로 다시 만든다
        (H.264 High · 30fps · AAC 48kHz · 편집 목록 없음 · moov 앞쪽). 영상 폴더의 ig/ 에 따로 둔다.
        2026-12-08: 거절은 파일이 클 때(10MB 넘음, 보내는 데 30초 넘게 걸림) 났다. 매일세잔(6MB 안팎)은 잘 올라갔다.
        그래서 가로 720으로 줄이고 6MB 안쪽이 되게 비트레이트를 맞춘다."""
        from .. import media

        src = Path(video)
        dst = src.parent / "ig" / f"{src.stem}_ig.mp4"
        dst.parent.mkdir(parents=True, exist_ok=True)
        sec = cls._video_seconds(src) or 60.0
        total = min(2500.0, IG_SMALL_BYTES * 0.92 * 8 / 1000 / max(sec, 1.0))   # kbps(그릇 몫을 조금 남긴다)
        vk = max(300, int(total - 128))
        w, h = cls._video_size(src)
        scale = "scale=720:-2" if w >= h else "scale=-2:1280"
        media.run_ffmpeg(["-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-vf", f"{scale},setsar=1,{IG_TV_RANGE}",
                          "-c:v", "libx264", "-preset", "veryfast", "-b:v", f"{vk}k", "-maxrate", f"{int(vk * 1.2)}k",
                          "-bufsize", f"{vk * 2}k", "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p", *IG_COLOR,
                          "-r", "30", "-g", "60", "-keyint_min", "30", "-sc_threshold", "0", "-bf", "2",
                          "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                          "-movflags", "+faststart", "-use_editlist", "0", "-shortest", str(dst)])
        return dst

    @staticmethod
    def _video_seconds(video: Path) -> float:
        """영상 길이(초). ffmpeg -i 로 읽는다. 못 읽으면 0."""
        import subprocess

        from .. import media

        try:
            p = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-i", str(video)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60, **media.no_window())
            m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", p.stderr or "")
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
        except Exception:
            return 0.0

    def share_mark(self, pid: str, platform: str, url: str = "", posted: bool = True) -> dict[str, Any]:
        """대표님이 직접 올린 것을 기록한다(틱톡·블로그, 연결하지 않은 인스타·페북). posted=False 는 기록 지우기."""
        SH.need(platform)
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요.")
        if not posted:
            p = self._share_project(pid, platform)
            cur = ((p.get("share") or {}).get("posts") or {}).get(platform) or {}
            if cur.get("by") == "program" and cur.get("state") == POST_POSTED:
                raise StudioError("프로그램이 올린 기록은 지울 수 없어요.")
            self._set_post(pid, platform, None)
            return self.project_detail(pid)
        self._need("upload")
        p = self._share_project(pid, platform, to_post=True)
        url = str(url or "").strip()[:300]
        if url and not re.fullmatch(r"https?://\S+", url):
            raise StudioError("주소는 http:// 나 https:// 로 시작해야 해요. 모르면 비워 두세요.")
        self._set_post(pid, platform, {"state": POST_POSTED, "url": url, "by": "manual", "at": now_iso()})
        self.events.add(f"{PLATFORM_KO[platform]}에 올렸다고 적었어요: {p['title'][:22]}", "ok")
        return self.project_detail(pid)

    # -------------------------------------------------------------- 네이버 블로그(PC 브라우저로 글쓰기 화면에 넣기)
    def blog_status(self) -> dict[str, Any]:
        return {**NB.status(self.paths), "blog_id": self._share_set().get("blog_id", ""),
                "preparing": bool(self.jobs.pending("blogprep")), "logging_in": bool(self.jobs.pending("bloglogin"))}

    def blog_install(self) -> Job:
        if self.jobs.pending("blogprep"):
            raise StudioError("준비하는 중이에요. 잠시만 기다려 주세요.")

        def run(job: Job) -> None:
            try:
                NB.install(job.step)
            except NB.BlogError as e:
                raise StudioError(str(e)) from None
            self.events.add("블로그 자동 글쓰기 준비를 마쳤어요. 이제 '네이버 로그인'을 눌러 주세요", "ok")

        return self.jobs.submit("blogprep", "블로그 자동 글쓰기 준비", run, lane="link")

    def blog_login(self) -> Job:
        if not NB.installed():
            raise StudioError("먼저 '블로그 자동 준비'를 눌러 주세요(처음 한 번).")
        if self.jobs.pending("bloglogin") or self.jobs.pending("blog"):
            raise StudioError("블로그 창이 이미 일하는 중이에요. 끝난 뒤에 눌러 주세요.")

        def run(job: Job) -> None:
            try:
                ok = NB.Writer(self.paths).login(step=job.step)
            except NB.BlogError as e:
                raise StudioError(str(e)) from None
            if not ok:
                raise StudioError("로그인을 확인하지 못했어요(7분 안에 로그인하지 않았거나 창을 닫았어요). 다시 눌러 주세요.")
            self.events.add("네이버 블로그 로그인을 확인했어요", "ok")

        return self.jobs.submit("bloglogin", "네이버 로그인(PC에 뜬 창에서 직접)", run, lane="link")

    def blog_write(self, pid: str, mode: str = "") -> Job:
        """블로그 글쓰기 화면에 넣고 임시저장(draft)하거나 발행(publish)한다."""
        sset = self._share_set()
        mode = mode or sset.get("blog", "draft")
        if mode not in ("draft", "publish"):
            raise StudioError("블로그는 '임시저장까지'나 '발행까지' 가운데 하나로 골라 주세요.")
        self._need("upload")
        if self.jobs.pending(ref=pid):
            raise StudioError("이 영상은 지금 작업 중이에요. 끝난 뒤에 눌러 주세요.")
        if self.jobs.pending("blog") or self.jobs.pending("bloglogin"):
            raise StudioError("블로그 창이 다른 글을 넣는 중이에요. 끝난 뒤에 눌러 주세요.")
        p = self._share_project(pid, "blog", to_post=True)
        if not sset.get("blog_id"):
            raise StudioError("네이버 블로그 아이디를 먼저 적어 주세요(올리기 화면 · 블로그 칸).")
        if not NB.installed():
            raise StudioError("'블로그 자동 준비'를 먼저 눌러 주세요(처음 한 번).")
        if not NB.read_status(self.paths).get("logged_in"):
            raise StudioError("'네이버 로그인'을 먼저 해 주세요. PC에 뜬 창에서 대표님이 직접 로그인해요.")
        sh = p.get("share") or {}
        texts = sh.get("texts") or {}
        fin = SH.final("blog", texts, p.get("script"), self._share_cfg(), self._video_url(p))
        photos = [x for x in sh.get("photos") or [] if (self.paths.output / pid / str(x)).is_file()]
        blocks = SH.blog_blocks(fin["text"], photos)
        tags = list((texts.get("blog") or {}).get("tags") or [])
        title = fin.get("title") or p["title"]
        bid = sset["blog_id"]
        category = str(sset.get("blog_category") or "")

        def run(job: Job) -> None:
            w = NB.Writer(self.paths, log=lambda t: job.step(note=t))
            try:
                res = w.write(bid, title, blocks, tags, self.paths.output / pid, mode=mode, step=job.step,
                              shot=self.paths.output / pid / "blog" / "멈춘_화면.png", category=category)
            except Exception as e:
                if str(e) == NB.LOGGED_OUT:          # 글쓰기 화면까지 가지도 못했으면 실패로 남기지 않는다(로그인 뒤 저절로 다시)
                    self._set_post(pid, "blog", None)
                else:
                    self._set_post(pid, "blog", {"state": POST_FAILED, "error": str(e)[:300], "at": now_iso(),
                                                 "steps": w.steps[-14:], "mode": mode, "by": "program"})
                raise StudioError(str(e)) from None
            self._set_post(pid, "blog", {"state": POST_POSTED if res["state"] == "posted" else POST_DRAFT,
                                         "url": res.get("url", ""), "by": "program", "at": now_iso(),
                                         "steps": res["steps"][-14:], "missing": res.get("missing") or [], "mode": mode})
            self.events.add(("네이버 블로그에 발행했어요: " if mode == "publish" else "네이버 블로그에 임시저장했어요: ")
                            + p["title"][:22], "ok")

        what = "발행" if mode == "publish" else "임시저장"
        return self.jobs.submit("blog", f"블로그 {what}: {p['title'][:18]}", run, ref=pid, lane="link")

    # -------------------------------------------------------------- 자동 올리기
    def _go_times(self, projects: list[dict[str, Any]]) -> dict[str, datetime]:
        """영상마다 다른 곳(인스타·페북·블로그·틱톡)에 올릴 때(2026-12-06 대표님 결정).

        유튜브에 공개되는 시각 10분 뒤. 같은 시각에 공개되는 영상이 여럿이면(첫 공개 묶음) 만든 순서대로
        한 시간 간격으로 하나씩. 유튜브를 쓰지 않는 영상은 계획한 날(없으면 검수를 마친 때)의 올리는 시각.
        """
        hh, mm = self._post_time()
        groups: dict[datetime, list[dict[str, Any]]] = {}
        for p in projects:
            up = p.get("upload") or {}
            at = _parse_at(up.get("publish_at")) if up.get("youtube_id") and not up.get("skipped") else None
            base = at.astimezone() + timedelta(minutes=POST_DELAY_MIN) if at is not None else self._post_base(p, hh, mm)
            groups.setdefault(base, []).append(p)
        out: dict[str, datetime] = {}
        for base, group in groups.items():
            for i, p in enumerate(sorted(group, key=lambda x: (str(x.get("created_at") or ""), x["id"]))):
                out[p["id"]] = base + timedelta(minutes=POST_SPACING_MIN * i)
        return out

    @staticmethod
    def _post_base(p: dict[str, Any], hh: int, mm: int) -> datetime:
        """유튜브 없이 올리는 영상: 계획한 날의 올리는 시각. 계획한 날이 없으면 검수를 마친 날의 올리는 시각
        (그 시각이 지난 뒤에 검수를 마쳤으면 마친 때)."""
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(p.get("plan_date") or ""))
        if m:
            try:
                return datetime(int(m[1]), int(m[2]), int(m[3]), hh, mm).astimezone()
            except ValueError:
                pass
        done = _parse_at(((p.get("stages") or {}).get("check") or {}).get("at"))
        done = done.astimezone() if done is not None else datetime.now().astimezone()
        return max(done, done.replace(hour=hh, minute=mm, second=0, microsecond=0))

    def _last_posts(self) -> dict[str, datetime]:
        """곳마다 마지막으로 올린 때(프로그램이 올렸든 대표님이 올렸다고 적었든). 같은 곳에 연달아 올리지 않으려고."""
        out: dict[str, datetime] = {}
        for p in self.state.projects(include_archived=True):
            for k, post in (((p.get("share") or {}).get("posts")) or {}).items():
                if not isinstance(post, dict) or post.get("state") != POST_POSTED:
                    continue
                at = _parse_at(post.get("at"))
                if at is not None:
                    at = at.astimezone()
                    if k not in out or at > out[k]:
                        out[k] = at
        return out

    def share_tick(self) -> str:
        """0.5.2 자동 올리기. 검수를 마친 영상의 글을 쓰고, 유튜브가 공개되고 10분 뒤에 인스타·페북·블로그에 올리고
        틱톡은 '올릴 차례' 알림을 띄운다. 같은 시각에 공개된 영상이 여럿이면 한 시간 간격으로 하나씩(_go_times).
        한 번에 일 하나만 시작한다. 실패한 곳은 다시 시도하지 않는다(화면에서 다시 하기)."""
        platforms = self._share_platforms()
        if not platforms:
            return ""
        if any(self.jobs.pending(kind=k) for k in ("share", "post", "blog", "bloglogin", "blogprep")):
            return ""
        tried = self.__dict__.setdefault("_share_tried", {})
        sset = self._share_set()
        perm = self.state.permission()
        now = time.time()
        claude: bool | None = None
        approved = [p for p in self.state.projects() if not p.get("archived") and p["stages"]["check"]["state"] == APPROVED]
        go = self._go_times(approved)
        last = self._last_posts()
        nowdt = datetime.now().astimezone()
        gap = timedelta(minutes=POST_MIN_GAP_MIN)
        spaced = lambda k: k not in last or nowdt - last[k] >= gap                       # noqa: E731
        link = self._ig_linked()

        def failed_meta(x: dict[str, Any]) -> bool:
            ps = ((x.get("share") or {}).get("posts")) or {}
            return any((ps.get(k) or {}).get("state") == POST_FAILED for k in ("instagram", "facebook"))
        # 0.6.3: 새로 올릴 영상부터, 실패해서 다시 올리는 영상은 그 뒤에(같은 곳 45분 간격은 그대로)
        for p in sorted(approved, key=lambda x: (failed_meta(x), go[x["id"]], str(x.get("created_at") or ""))):
            pid = p["id"]
            if self.jobs.pending(ref=pid):
                continue
            sh = p.get("share") or {}
            texts, posts = sh.get("texts") or {}, sh.get("posts") or {}
            want = [k for k in platforms if not (k == "tiktok" and SH.tiktok_risky(p))]
            if sset["auto_texts"] and perm["produce"] and any(k not in texts for k in want):
                if now - tried.get(pid, 0) > 6 * 3600:
                    if claude is None:
                        claude = bool(self.connections()["claude"])
                    if claude:
                        tried[pid] = now
                        try:
                            self.share_generate(pid)
                            return "texts"
                        except StudioError:
                            pass
                continue
            if not perm["upload"]:
                continue
            if not self._post_window():
                continue                                  # 0.5.2: 저녁 7시(유튜브 공개 시각)부터 밤 12시 전까지만
            due = self._live(p) and go[pid] <= nowdt      # 유튜브 공개 10분 뒤(여럿이면 한 시간 간격)
            for k in ("instagram", "facebook"):
                if (k in platforms and sset.get(k) == "auto" and texts.get(k) and self._post_again(posts.get(k), link)
                        and due and spaced(k) and link and now - tried.get(f"{pid}:{k}", 0) > 3600):
                    if not self._meta_ready(k):
                        continue                          # 토큰이 만료됐거나 권한이 없다: 올리지 않고 알린다
                    tried[f"{pid}:{k}"] = now
                    try:
                        self.share_publish(pid, k)
                        return "post"
                    except StudioError as e:
                        self._set_post(pid, k, {"state": POST_FAILED, "error": str(e)[:300], "at": now_iso(), "by": "auto"})
                        return "fail"
            mode = sset.get("blog")
            bpost = posts.get("blog") or {}
            fresh = not bpost or (mode == "publish" and bpost.get("state") == POST_DRAFT)   # 임시저장만 한 글은 발행 차례
            if ("blog" in platforms and mode in ("draft", "publish") and texts.get("blog") and fresh
                    and (mode == "draft" or (due and spaced("blog"))) and sset.get("blog_id") and self._blog_due(sset)
                    and NB.installed() and NB.read_status(self.paths).get("logged_in")
                    and now - tried.get(f"{pid}:blog", 0) > 3600):
                tried[f"{pid}:blog"] = now
                try:
                    self.blog_write(pid, mode)
                    return "blog"
                except StudioError as e:
                    self._set_post(pid, "blog", {"state": POST_FAILED, "error": str(e)[:300], "at": now_iso(), "by": "auto"})
                    return "fail"
            if ("tiktok" in want and texts.get("tiktok") and not posts.get("tiktok") and due
                    and not (sh.get("told") or {}).get("tiktok")):
                self.state.update_project(pid, lambda q: q.setdefault("share", {}).setdefault("told", {})
                                          .__setitem__("tiktok", now_iso()))
                self.events.add(f"틱톡에 올릴 차례예요(딸깍 한 번): {p['title'][:22]}", "warn")
                return "told"
        return ""

    @staticmethod
    def _post_again(post: dict[str, Any] | None, link: dict[str, Any]) -> bool:
        """0.6.3: 이 곳에 (다시) 올려도 되는지. 처음이거나, 실패한 뒤에 메타 토큰을 새로 넣었거나,
        실패가 3번 안쪽이고 마지막 시도에서 한 시간이 지났으면. 올린 곳·임시저장은 다시 올리지 않는다."""
        if not post:
            return True
        if post.get("state") != POST_FAILED:
            return False
        at = str(post.get("at") or "")
        if link.get("at") and at < str(link["at"]):
            return True
        when = _parse_at(at)
        old = when is None or datetime.now().astimezone() - when.astimezone() >= timedelta(hours=1)
        return int(post.get("tries") or 1) < 3 and old

    def meta_status(self, force: bool = False) -> dict[str, Any]:
        """0.6.3: 메타(인스타·페북) 토큰이 아직 쓸 수 있는지, 권한이 다 있는지(10분에 한 번만 메타에 물어본다).

        이 채널 토큰이 만료됐으면, 다른 채널에 넣은 토큰 가운데 이 인스타 계정에도 올릴 수 있는 토큰을 같이 쓴다(_borrow_token)."""
        with self._meta_lock:                       # 화면·자동 올리기·다른 채널 알림이 한꺼번에 불러도 한 번만 본다
            link = self._ig_linked()
            if not link:
                return {"linked": False}
            seen = getattr(self, "_meta_seen", None)
            if not force and seen and time.time() - seen[0] < 600 and seen[1] == str(link.get("at") or ""):
                return seen[2]
            out = self._meta_check()
            if out.get("expired"):
                got = self._borrow_token(link)
                if got:
                    link = self._ig_linked() or link
                    out = {**self._meta_check(), "borrowed": got}
            out["checked"] = now_iso()
            self._meta_seen = (time.time(), str(link.get("at") or ""), out)
            return out

    def _meta_check(self) -> dict[str, Any]:
        from .. import instagram

        client = self.ig_client(secret(self._ig_env()))
        if hasattr(client, "permissions"):
            return {"linked": True, **instagram.token_status(client)}
        return {"linked": True, "ok": None, "expired": False, "missing": [], "error": ""}

    def _ig_shared(self) -> list[str]:
        """0.6.3: 이 채널과 같은 메타 토큰을 쓰는 다른 채널 이름(토큰 값은 이 PC 안에서 비교만 한다)."""
        own = secret(self._ig_env())
        if not own:
            return []
        try:
            sibs = self._siblings()
        except Exception:
            return []
        return [str(x.get("name") or "") for x in sibs if x.get("ig_env") and secret(str(x["ig_env"])) == own]

    def _borrow_token(self, link: dict[str, Any]) -> str:
        """0.6.3: 이 채널의 메타 토큰이 만료됐을 때, 다른 채널에 넣은 토큰 가운데 아직 쓸 수 있고(권한도 다 있고)
        이 채널의 인스타 계정에도 올릴 수 있는 토큰이 있으면 그 토큰을 같이 쓴다. 한 페이스북 로그인으로 여러 채널의
        페이지를 관리하면 토큰은 한 곳에만 새로 넣으면 된다. 토큰 값은 이 PC의 .env 안에서만 옮긴다(화면·기록에 안 나온다).
        같이 쓰게 된 채널 이름을 돌려준다(못 찾으면 빈 값)."""
        from .. import instagram

        want = str(link.get("ig_id") or "")
        tried = {secret(self._ig_env())}
        try:
            sibs = self._siblings()
        except Exception:
            return ""
        for x in sibs:
            env = str(x.get("ig_env") or "")
            tok = secret(env) if env else ""
            if not want or not tok or tok in tried:
                continue
            tried.add(tok)
            try:
                client = self.ig_client(tok)
                if not hasattr(client, "permissions") or instagram.token_status(client).get("ok") is not True:
                    continue                              # 그 토큰도 만료됐거나 권한이 빠졌으면 쓰지 않는다
                acc = next((a for a in client.accounts() if str(a.get("ig_id") or "") == want), None)
            except Exception:
                continue
            if not acc:
                continue                                  # 그 토큰으로는 이 계정에 올릴 수 없다(다른 로그인의 토큰)
            write_env_value(self._ig_env(), tok, self.paths)
            self.state.set_platform_info("instagram", {"ig_id": want,
                                                       "username": acc.get("username") or link.get("username", ""),
                                                       "page": acc.get("page") or link.get("page", "")})
            self._cache.pop("conn", None)
            self._meta_warned = 0.0
            name = str(x.get("name") or "다른 채널")
            self.events.add(f"만료된 메타(인스타·페북) 토큰 대신 '{name}' 채널에 넣은 토큰을 같이 쓰게 했어요"
                            f"(@{acc.get('username') or link.get('username', '')} 계정에도 올릴 수 있는 토큰이에요). "
                            "못 올린 글은 저녁 올리는 시간에 다시 올려요.", "ok")
            return name
        return ""

    def _meta_safe(self) -> dict[str, Any]:
        try:
            return self.meta_status()
        except Exception as e:                          # 화면은 늘 열려야 한다
            return {"linked": True, "ok": None, "expired": False, "missing": [], "error": str(e)[:200]}

    def _meta_ready(self, platform: str) -> bool:
        """올리기 전에 토큰을 본다. 못 쓰면 세 시간에 한 번 알림을 남기고 False."""
        from .. import instagram

        try:
            ms = self.meta_status()
        except Exception:
            return True                               # 확인하지 못하면 막지 않는다(올리다 실패하면 그때 적힌다)
        need = instagram.FB_PERMS if platform == "facebook" else instagram.IG_PERMS
        lacks = [x for x in ms.get("missing") or [] if x in need]
        if not ms.get("expired") and not lacks:
            return True
        if time.time() - float(getattr(self, "_meta_warned", 0.0) or 0.0) > 3 * 3600:
            self._meta_warned = time.time()
            if ms.get("expired"):
                text = ("메타(인스타·페북) 토큰이 만료돼서 올리지 못하고 있어요. 연결 센터 → 인스타그램 '토큰 바꾸기'에 새 토큰을 "
                        "넣어 주세요. 같은 페이스북 로그인으로 관리하는 다른 채널은 그 토큰을 같이 써요. "
                        "넣으면 못 올린 글을 저녁 올리는 시간에 다시 올려요.")
            else:
                text = (f"메타 토큰에 {PLATFORM_KO[platform]}에 올릴 권한({', '.join(lacks)})이 없어서 올리지 못하고 있어요. "
                        "권한을 더 체크해서 새 토큰을 만들어 연결 센터에 넣어 주세요.")
            self.events.add(text, "error")
        return False

    def _post_time(self) -> tuple[int, int]:
        """올리는 시각(유튜브 공개 시각과 같다, 기본 19:00)."""
        try:
            hh, mm = (int(x) for x in str(self.bundle_info().get("publish_time") or "19:00").split(":"))
            return hh, mm
        except (ValueError, TypeError):
            return 19, 0

    def _post_window(self, now: datetime | None = None) -> bool:
        """자동으로 올려도 되는 때: 올리는 시각(저녁 7시)부터 그날 밤 12시 전까지. 놓치면 다음 날 같은 시각에."""
        now = now or datetime.now()
        hh, mm = self._post_time()
        return (now.hour, now.minute) >= (hh, mm)

    def _blog_due(self, sset: dict[str, Any], today: date | None = None) -> bool:
        """블로그를 며칠에 한 편(blog_gap_days)만: 프로그램이 마지막으로 쓴 날에서 그만큼 날이 지났는지(시각은 _post_window).
        0 = 영상마다(유튜브가 올라가면 매번, 2026-12-06 대표님 결정)."""
        try:
            gap = max(0, int(sset.get("blog_gap_days", 0)))
        except (TypeError, ValueError):
            gap = 0
        if gap == 0:
            return True
        count = (POST_POSTED,) if sset.get("blog") == "publish" else (POST_POSTED, POST_DRAFT)   # 발행이면 발행한 글만 센다
        last: date | None = None
        for p in self.state.projects(include_archived=True):
            post = ((p.get("share") or {}).get("posts") or {}).get("blog") or {}
            if post.get("by") == "program" and post.get("state") in count:
                at = _parse_at(post.get("at"))
                if at is not None:
                    d = (at.astimezone() if at.tzinfo else at).date()
                    last = d if last is None or d > last else last
        if last is None:
            return True
        return ((today or date.today()) - last).days >= gap

    def tiktok_waiting(self) -> list[dict[str, Any]]:
        """0.7.4 틱톡 딸깍이 남은 영상: '올릴 차례' 알림은 나갔는데 '올렸어요' 기록이 없는 것(먼저 차례가 된 것부터).

        틱톡을 끈 채널, 틱톡 제외를 권한 영상, 보관한 영상은 세지 않는다."""
        if "tiktok" not in self._share_platforms():
            return []
        out = []
        for p in self.state.projects():
            if p["stages"]["check"]["state"] != APPROVED:
                continue
            sh = p.get("share") or {}
            told = str((sh.get("told") or {}).get("tiktok") or "")
            if told and not (sh.get("posts") or {}).get("tiktok") and not SH.tiktok_risky(p):
                out.append({"id": p["id"], "title": (p.get("script") or {}).get("title") or p["title"], "told": told})
        out.sort(key=lambda x: (x["told"], x["id"]))
        return out

    def posts(self) -> dict[str, Any]:
        """'올리기'·'성과' 화면: 검수를 마친 영상이 다섯 곳 어디에 올라갔고 어디가 남았는지."""
        settings = self.state.settings()
        platforms = self._share_platforms()
        sset = self._share_set()
        yt_on = P.youtube_on({"platforms": settings.get("platforms")})
        rows = []
        approved = [p for p in self.state.projects() if p["stages"]["check"]["state"] == APPROVED]
        go = self._go_times([p for p in approved if not p.get("archived")])
        for p in approved:
            sh, up = p.get("share") or {}, p.get("upload") or {}
            texts, posts = sh.get("texts") or {}, sh.get("posts") or {}
            cells: dict[str, Any] = {}
            for k in SHARE_PLATFORMS:
                post = posts.get(k) or {}
                cells[k] = {"on": k in platforms, "has": bool(texts.get(k)), "state": post.get("state", ""),
                            "url": post.get("url", ""), "at": post.get("at", ""), "by": post.get("by", ""),
                            "error": str(post.get("error") or "")[:240], "stats": post.get("stats") or {},
                            "blocked": bool(compliance.blocked(SH.hits_for(k, sh.get("law"))))}
            cells["tiktok"]["risky"] = bool(SH.tiktok_risky(p))
            work = self.paths.output / p["id"]
            th = VIS.chosen_thumb(p, work)
            tt = ""
            if th is not None and "tiktok" in platforms and not posts.get("tiktok"):
                try:                     # 0.7.1: 틱톡 '커버 업로드'에 넣을 3:4 커버(처음 한 번만 만든다)
                    tt = VIS.tiktok_cover(work, th)
                except Exception:
                    tt = ""
            # 0.7.4: 틱톡 '올릴 차례' 알림이 나갔는데 아직 '올렸어요'를 안 누른 영상(위쪽 '틱톡 딸깍 남은 N편' 단추)
            tt_wait = ("tiktok" in platforms and bool((sh.get("told") or {}).get("tiktok")) and not posts.get("tiktok")
                       and not cells["tiktok"]["risky"])
            rows.append({"id": p["id"], "title": (p.get("script") or {}).get("title") or p["title"],
                         "checked_at": p["stages"]["check"].get("at", ""), "tt_wait": tt_wait,
                         "thumb": th.relative_to(work).as_posix() if th else "", "tt_cover": tt,
                         # 0.7.6: 틱톡 딸깍도 맨 앞 썸네일판이 있으면 그것을 받는다(없으면 원래 영상)
                         "video": P.upload_file(p, work)[0].name if (p.get("video") or {}).get("file") else "",
                         "live": self._live(p),
                         "youtube": {"state": "done" if up.get("youtube_id") else ("skipped" if up.get("skipped") else "wait"),
                                     "publish_at": up.get("publish_at", ""), "url": up.get("url", ""),
                                     "id": up.get("youtube_id", "")},
                         "share": cells, "generating": bool(self.jobs.pending(kind="share", ref=p["id"])),
                         "busy": bool(self.jobs.pending(ref=p["id"])),
                         # 인스타·페북·블로그·틱톡 알림이 나갈 때(유튜브 공개 10분 뒤, 같은 시각 여럿이면 한 시간 간격)
                         "go_at": go[p["id"]].isoformat(timespec="minutes") if p["id"] in go else ""})
        rows.sort(key=lambda r: str(r["checked_at"]), reverse=True)
        link = self._ig_linked()
        plats = settings.get("platforms") or {}
        hh, mm = self._post_time()
        return {"youtube_on": yt_on, "rows": rows, "upload": self.state.permission()["upload"], "settings": sset,
                "tiktok_waiting": sum(1 for r in rows if r["tt_wait"]),
                "post_time": f"{hh:02d}:{mm:02d}", "post_delay": POST_DELAY_MIN, "post_spacing": POST_SPACING_MIN,
                "platforms": [{"key": k, "name": PLATFORM_KO[k], "on": k in platforms, "mode": sset.get(k, "manual"),
                               "account": str((plats.get(k) or {}).get("account") or "")} for k in SHARE_PLATFORMS],
                "meta": {"linked": bool(link), "username": link.get("username", ""), "page": link.get("page", ""),
                         "token": self._meta_safe()},
                "after_check": bool((settings.get("auto") or {}).get("upload_after_check", True))
                and bool(self.state.permission()["upload"]),
                "blog": self.blog_status(),
                "rules": [{"name": a, "want": b, "why": c} for a, b, c in SH.BLOG_RULES]}

    def refresh_share_stats(self, job: Job | None = None) -> int:
        """인스타에 올린 게시물의 좋아요·댓글 수를 가져온다(토큰 권한으로 되는 만큼). 가져온 개수를 돌려준다."""
        link = self._ig_linked()
        if not link:
            return 0
        client = self.ig_client(secret(self._ig_env()))
        n = 0
        for p in self.state.projects():
            post = (((p.get("share") or {}).get("posts") or {}).get("instagram") or {})
            if post.get("state") != POST_POSTED or not post.get("id"):
                continue
            try:
                st = client.media_stats(str(post["id"]))
            except Exception:
                continue
            st["at"] = now_iso()

            def fn(q: dict[str, Any], st: dict[str, Any] = st) -> None:
                cur = q.setdefault("share", {}).setdefault("posts", {}).get("instagram")
                if isinstance(cur, dict):
                    cur["stats"] = st
                    if st.get("url") and not cur.get("url"):
                        cur["url"] = st["url"]

            self.state.update_project(p["id"], fn)
            n += 1
        return n

    # ------------------------------------------------------------------ 설정
    def save_voice(self, f: dict[str, Any]) -> dict[str, Any]:
        root = self.paths            # 목소리 방식과 목소리 ID는 묶음마다 따로, API 키는 모든 묶음이 같이 쓴다
        prov = f.get("provider")
        if prov is not None:
            if prov not in VOICE_PROVIDERS:
                raise StudioError("모르는 목소리 방식이에요.")
            set_config_value("voice", "provider", prov, root)
        for key in ("typecast_voice_id", "elevenlabs_voice_id"):
            if key in f:
                val = str(f[key] or "").strip()
                if not ID_RE.fullmatch(val):
                    raise StudioError("목소리 ID는 영문·숫자·밑줄만 쓸 수 있어요.")
                set_config_value("voice", key, val, root)
        for env, key in (("TYPECAST_API_KEY", "typecast_key"), ("ELEVENLABS_API_KEY", "elevenlabs_key")):
            val = re.sub(r"[\s\x00-\x1f\x7f]", "", str(f.get(key) or ""))
            if val:
                write_env_value(env, val, root)
        self._cache.pop("conn", None)
        self.events.add("목소리 설정을 바꿨어요.")
        return self.connections()

    # ------------------------------------------------------------------ 웹 모션그래픽 점검(2026-12-06)
    def web_selftest(self, shape: str = "long") -> Job:
        """이 PC 에서 웹 장면(엣지·크롬)을 찍을 수 있는지 짧은 시험 영상으로 확인한다(output/_test/web_selftest_*.mp4)."""
        if self.jobs.pending("webtest"):
            raise StudioError("점검 중이에요.")
        shape = "short" if shape == "short" else "long"

        def run(job: Job) -> dict[str, Any]:
            from ..webscene import WebRenderer
            from . import visual as VIS
            job.step(0.1, "웹 장면 시험 영상을 만드는 중이에요")
            app = self.app(job)
            r = WebRenderer(app.cfg, app.paths.fonts, app.paths.footage, VIS.bgm_dir(app), shape=shape,
                            logo=VIS.logo_file(app))
            info = r.selftest(self.paths.output / "_test" / f"web_selftest_{shape}.mp4")
            self.events.add(f"웹 모션그래픽 점검: {info['frames']}틀을 {info['seconds']}초에 만들었어요(초당 {info['fps']}틀)", "ok")
            job.step(1.0, f"점검 끝 · 초당 {info['fps']}틀")
            return info

        return self.jobs.submit("webtest", "웹 모션그래픽 점검", run)

    # ------------------------------------------------------------------ 대표님 목소리 복제(2026-12-06)
    VOICE_EXT = (".m4a", ".mp3", ".wav", ".ogg", ".webm", ".aac", ".flac")

    def voice_sample_target(self, ext: str) -> Path:
        ext = ext if ext in self.VOICE_EXT else ".m4a"
        d = self.paths.output / "_voice"
        d.mkdir(parents=True, exist_ok=True)
        return d / f"sample_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext}"

    def voice_clone(self, file: str, label: str = "") -> Job:
        """output/_voice 의 녹음 파일로 일레븐랩스 즉석 복제 목소리를 만들고, 이 채널 목소리로 정한다.

        키는 PC 의 .env(ELEVENLABS_API_KEY)를 프로그램이 읽어 쓴다. 녹음 파일은 지우지 않는다."""
        if self.jobs.pending("voiceclone"):
            raise StudioError("목소리를 복제하는 중이에요.")
        base = (self.paths.output / "_voice").resolve()
        src = (base / Path(str(file or "")).name).resolve()
        if src.parent != base or not src.exists() or src.suffix.lower() not in self.VOICE_EXT:
            raise StudioError("녹음 파일을 찾지 못했어요. 목소리 화면에서 다시 올려 주세요.")
        load_env(self.paths)
        key = secret("ELEVENLABS_API_KEY")
        if not key:
            raise StudioError("일레븐랩스 키가 없어요. 목소리 설정에서 먼저 키를 넣어 주세요.")
        name = (label or f"{self.bundle_info()['name']} 대표님 목소리")[:60]

        def run(job: Job) -> str:
            import requests
            job.step(0.2, "일레븐랩스에 녹음을 보내는 중이에요")
            mime = {".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg",
                    ".webm": "audio/webm", ".aac": "audio/aac", ".flac": "audio/flac"}[src.suffix.lower()]
            with open(src, "rb") as fh:
                r = requests.post("https://api.elevenlabs.io/v1/voices/add", headers={"xi-api-key": key},
                                  data={"name": name, "description": "채널 스튜디오에서 복제한 대표님 목소리",
                                        "remove_background_noise": "false"},
                                  files=[("files", (src.name, fh, mime))], timeout=180)
            if r.status_code != 200:
                try:
                    detail = r.json().get("detail")
                    msg = detail.get("message") if isinstance(detail, dict) else str(detail or "")
                except ValueError:
                    msg = r.text[:200]
                raise StudioError(f"복제를 못 했어요(HTTP {r.status_code}): {str(msg)[:240]}")
            d = r.json()
            vid = str(d.get("voice_id") or "")
            if not vid or not ID_RE.fullmatch(vid):
                raise StudioError("일레븐랩스가 목소리 번호를 돌려주지 않았어요.")
            job.step(0.8, "이 채널 목소리로 정하는 중이에요")
            self.save_voice({"provider": "elevenlabs", "elevenlabs_voice_id": vid})
            extra = " · 일레븐랩스에서 본인 확인이 필요하다고 해요" if d.get("requires_verification") else ""
            self.events.add(f"대표님 목소리를 복제해서 이 채널 목소리로 정했어요({vid}){extra}", "ok")
            job.step(1.0, f"복제한 목소리 {vid}{extra}")
            return vid

        return self.jobs.submit("voiceclone", "목소리 복제", run, lane="chat")

    def voice_test(self, text: str = "") -> Job:
        if self.jobs.pending("voicetest"):
            raise StudioError("목소리를 만드는 중이에요.")

        def run(job: Job) -> None:
            job.step(0.3, "시험 목소리를 만드는 중이에요")
            app = self.app()
            out = self.paths.output / "_test" / "voice_test.wav"
            line = self.profile["test_line"].format(channel=self.bundle_info()["name"])
            app.voice.synth((text or line)[:300], out, P.speed_of({}, self.state.settings()))
            write_json(self.state.dir / "voice_test.json",
                       {"at": now_iso(), "provider": getattr(app.voice, "provider", "")})
            self.state.rev += 1

        return self.jobs.submit("voicetest", "목소리 시험", run, lane="chat")

    def voice_test_info(self) -> dict[str, Any]:
        info = read_json(self.state.dir / "voice_test.json") or {}
        info["exists"] = (self.paths.output / "_test" / "voice_test.wav").exists()
        return info

    def open_folder(self, which: str) -> str:
        if which.startswith(("project:", "blog:")):
            kind, pid = which.split(":", 1)
            if not self.state.project(pid):
                raise StudioError("영상 카드를 찾지 못했어요.")
            path = self.paths.output / pid / ("blog" if kind == "blog" else "")
        else:
            path = {"root": self.paths.root, "bundle": self.paths.home, "output": self.paths.output,
                    "logs": self.paths.logs, "footage": self.paths.footage, "bgm": self.paths.bgm}.get(which)
            if path is None:
                raise StudioError("모르는 폴더예요.")
        path.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        return str(path)

    def make_shortcut(self) -> str:
        """바탕 화면에 '채널 스튜디오' 바로가기를 만든다(검은 창 없이 열림).

        예전 이름('첫콜막콜…')으로 된 이 프로그램 바로가기(바탕 화면·시작 메뉴)는 휴지통으로 옮긴다
        (다른 프로그램 바로가기는 건드리지 않는다. 휴지통에서 되살릴 수 있다).
        작업 표시줄에 고정된 옛 아이콘은 윈도우가 프로그램이 바꾸지 못하게 막아 두어서, 있으면 알려만 준다."""
        if os.name != "nt":
            raise StudioError("바로가기는 윈도우에서만 만들 수 있어요.")
        root = self.paths.root
        pyw = root / ".venv" / "Scripts" / "pythonw.exe"
        if not pyw.exists():
            raise StudioError("실행 환경(.venv)을 찾지 못했어요. install.bat 을 먼저 실행해 주세요.")

        def q(p: Any) -> str:
            return "'" + str(p).replace("'", "''") + "'"

        # 0.5.7: '채널 스튜디오' 아이콘(휴대폰 앱과 같은 노란 CS). 새 파일 이름이라 윈도우가 옛 '첫' 그림을 다시 쓰지 않는다
        icon = next((p for p in (root / "assets" / "channel-studio.ico", root / "assets" / "studio.ico") if p.exists()),
                    root / "assets" / "studio.ico")
        ps = (
            "$ErrorActionPreference = 'SilentlyContinue'; "
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "          # 한글 파일 이름이 깨지지 않게
            "$w = New-Object -ComObject WScript.Shell; "
            "$d = [Environment]::GetFolderPath('Desktop'); "
            f"$s = $w.CreateShortcut((Join-Path $d '{APP_TITLE}.lnk')); "
            f"$s.TargetPath = {q(pyw)}; $s.Arguments = '-m firstcall studio'; "
            f"$s.WorkingDirectory = {q(root)}; $s.Description = '{APP_TITLE}'; "
            + (f"$s.IconLocation = {q(icon)}; " if icon.exists() else "")
            + "$s.Save(); "
            "Add-Type -AssemblyName Microsoft.VisualBasic; "
            f"$root = {q(root)}; $moved = @(); $pinned = @(); "
            "foreach ($p in @($d, [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('StartMenu'))) { "
            "  if (-not $p -or -not (Test-Path -LiteralPath $p)) { continue }; "
            "  Get-ChildItem -LiteralPath $p -Filter '*.lnk' -Recurse -Depth 1 | Where-Object { $_.Name -like '*첫콜막콜*' } | ForEach-Object { "
            "    $t = $w.CreateShortcut($_.FullName); "
            "    if (($t.TargetPath -like ($root + '*')) -or ($t.WorkingDirectory -like ($root + '*')) -or ($t.Arguments -like '*firstcall*')) { "
            "      try { [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($_.FullName, 'OnlyErrorDialogs', 'SendToRecycleBin'); $moved += $_.Name } catch {} "
            "    } } }; "
            "$pin = Join-Path $env:APPDATA 'Microsoft\\Internet Explorer\\Quick Launch\\User Pinned\\TaskBar'; "
            "if (Test-Path -LiteralPath $pin) { Get-ChildItem -LiteralPath $pin -Filter '*.lnk' | Where-Object { $_.Name -like '*첫콜막콜*' } | ForEach-Object { $pinned += $_.BaseName } }; "
            f"Write-Output ('MADE=' + (Test-Path -LiteralPath (Join-Path $d '{APP_TITLE}.lnk'))); "
            "Write-Output ('MOVED=' + ($moved -join '|')); Write-Output ('PINNED=' + ($pinned -join '|'))"
        )
        enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
        proc = subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", enc], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60,
                              **media.no_window())
        if proc.returncode != 0:
            raise StudioError("바로가기를 만들지 못했어요: " + proc.stderr.strip()[:200])
        out = dict(line.split("=", 1) for line in proc.stdout.splitlines() if "=" in line)
        if out.get("MADE", "").strip().lower() != "true":
            raise StudioError("바로가기를 만들지 못했어요(바탕 화면에 파일이 생기지 않았어요).")
        moved = [x for x in (out.get("MOVED") or "").split("|") if x]
        pinned = [x for x in (out.get("PINNED") or "").split("|") if x]
        text = f"바탕 화면에 '{APP_TITLE}' 바로가기를 만들었어요."
        if moved:
            text += f" 예전 이름 바로가기 {len(moved)}개는 휴지통으로 옮겼어요({', '.join(moved)})."
        if pinned:
            text += (f" 작업 표시줄에 고정된 '{pinned[0]}'은 윈도우가 프로그램이 못 바꾸게 막아 둬서, 그 아이콘을 오른쪽 클릭 → "
                     f"'작업 표시줄에서 제거'하고 바탕 화면의 '{APP_TITLE}'을 다시 고정해 주세요.")
        self.events.add(text, "ok")
        return text
