"""관리실: 묶음마다 작업실(Studio)을 하나씩 두고, 화면이 고른 묶음의 작업실로 일을 넘긴다.

- 작업실은 그 묶음을 처음 열 때 만든다(안 쓰는 묶음은 자리만 있고 일하지 않는다).
- 영상 만들기처럼 무거운 일은 묶음이 달라도 한 번에 하나만 돌게 한다(heavy 자물쇠).
- 묶음끼리 같은 유튜브 채널·인스타 계정을 쓰지 못하게, 서로의 연결 계정을 알려 준다.
- 0.6.3: 한 묶음에 메타 토큰을 새로 넣으면, 토큰이 만료된 다른 묶음이 그 토큰을 같이 쓸 수 있는지 바로 보게 한다(meta_nudge).
- 자동 제작을 켠 묶음은 스튜디오가 켜져 있는 동안 몇 초마다 다음 일을 시킨다(start_autopilot).
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import bundles as B
from ..config import ROOT, secret
from .devices import Devices
from .engine import Studio
from .notify import Notifier
from .state import StudioError


def _ga(word: str) -> str:
    """받침이 있으면 '이', 없으면 '가'(예: 유튜브 연결이, Claude(AI) 열쇠가)."""
    for ch in reversed(str(word)):
        if "가" <= ch <= "힣":
            return "이" if (ord(ch) - 0xAC00) % 28 else "가"
        if ch.isalnum():
            return "가"
    return "이"


class Hub:
    def __init__(self, root: Path | None = None, first: Studio | None = None):
        self.root = Path(first.paths.root if first is not None else (root or ROOT))
        self.heavy = threading.Lock()
        self._lock = threading.RLock()
        self._studios: dict[str, Studio] = {}
        self._wake = threading.Event()        # 자동 제작을 바로 한 번 더 보게 깨우는 줄
        self._auto_stop = threading.Event()
        self._auto_errors: dict[str, str] = {}
        self._perf_tried: dict[str, float] = {}   # 0.7.5: 채널마다 성과 숫자를 저절로 가져오려 한 때(실패하면 6시간 뒤 다시)
        if first is not None:                 # 이미 만들어 둔 첫 묶음 작업실을 그대로 쓴다(시험·시연에서)
            first._siblings = lambda: self.links(B.FIRST)
            first.wake = self._wake.set
            first.nudge = lambda: self.meta_nudge(B.FIRST)
            self._studios[B.FIRST] = first
        self.first = self.studio(B.FIRST)
        self.log = self.first.log
        # 0.5.0: 알림(PC·텔레그램)과 휴대폰 등록은 묶음과 상관없이 하나씩
        self.notify = Notifier(self.root, log=self.log)
        self.devices = Devices(self.root)
        self.notify.handlers["retry"] = self._retry_from_phone
        # 배포판(2026-12-11): 처음 설정과 새 판 받기. 대표님 PC 판에서는 updater 가 없고, 처음 설정 화면도 나오지 않는다
        from .setup import Setup
        self.setup = Setup(self)
        self.updater: Any = None
        self.port = 0

    # ------------------------------------------------------------------ 작업실
    def studio(self, bid: str) -> Studio:
        with self._lock:
            s = self._studios.get(bid)
            if s is None:
                if not B.exists(self.root, bid):
                    raise StudioError("없는 묶음이에요. 묶음 고르기 화면에서 다시 골라 주세요.")
                s = Studio(B.paths_for(self.root, bid), heavy=self.heavy, siblings=lambda b=bid: self.links(b))
                s.wake = self._wake.set
                s.nudge = lambda b=bid: self.meta_nudge(b)
                self._studios[bid] = s
            return s

    def ids(self) -> list[str]:
        return B.ids(self.root)

    def links(self, but: str) -> list[dict[str, Any]]:
        """but 을 뺀 나머지 묶음의 연결 계정(같은 채널을 두 묶음이 쓰지 못하게 하려고)."""
        out = []
        for b in self.ids():
            if b != but:
                try:
                    out.append(self.studio(b).link_info())
                except Exception:
                    continue
        return out

    def meta_nudge(self, but: str) -> threading.Thread:
        """0.6.3: but 묶음에 메타 토큰이 새로 들어왔다. 다른 묶음이 토큰을 다시 보게 한다(만료됐으면 그 토큰을 같이 쓴다).
        메타에 묻는 일이라 화면이 기다리지 않게 따로 돈다."""
        def run() -> None:
            try:
                ids = [b for b in self.ids() if b != but]
            except Exception:
                return
            for b in ids:
                try:
                    st = self.studio(b)
                    if st._ig_linked():
                        st.meta_status(force=True)
                except Exception as e:            # 한 묶음에서 막혀도 다른 묶음은 본다
                    self.log.info("메타 토큰 다시 보기 실패 %s: %s", b, e)

        t = threading.Thread(target=run, name="meta-nudge", daemon=True)
        t.start()
        return t

    def active(self) -> bool:
        with self._lock:
            studios = list(self._studios.values())
        return any(s.jobs.active() for s in studios)

    # ------------------------------------------------------------------ 자동 제작
    def auto_tick(self) -> None:
        """자동 제작을 켠 묶음마다 다음 일을 한 번 시킨다(첫 묶음은 예약 작업이 따로 만든다)."""
        try:
            ids = self.ids()
        except Exception:
            return
        for b in ids:
            try:                              # 0.5.2: 검수를 마친 영상의 글 쓰기·자동 올리기는 모든 묶음에서
                self.studio(b).share_tick()
            except Exception as e:            # 같은 오류는 한 번만 남긴다
                text = f"{type(e).__name__}: {e}"[:300]
                if self._auto_errors.get("share:" + b) != text:
                    self._auto_errors["share:" + b] = text
                    self.log.error("자동 올리기 오류(%s): %s", b, text)
            if B.legacy_first(self.root, b):      # 대표님 PC 판의 첫콜막콜은 예약 작업이 만든다(배포판은 다른 묶음과 같다)
                continue
            try:
                self.studio(b).auto_tick()
                self._auto_errors.pop(b, None)
            except Exception as e:            # 한 묶음에서 막혀도 다른 묶음은 계속한다. 같은 오류는 한 번만 남긴다
                text = f"{type(e).__name__}: {e}"[:300]
                if self._auto_errors.get(b) != text:
                    self._auto_errors[b] = text
                    self.log.error("자동 제작 오류(%s): %s", b, text)

    def auto_pending(self) -> bool:
        """자동 제작이 아직 할 일이 있는 묶음이 있는지(창을 닫아도 그때까지는 스튜디오를 끄지 않는다)."""
        with self._lock:
            studios = [s for b, s in self._studios.items() if not B.legacy_first(self.root, b)]
        return any(s.auto_pending() for s in studios)

    def start_autopilot(self, every: float = 5.0) -> threading.Thread:
        """스튜디오가 켜져 있는 동안 every 초마다(누가 깨우면 바로) 자동 제작을 살핀다."""
        self._auto_stop.clear()

        def loop() -> None:
            self._auto_stop.wait(1.0)         # 화면이 먼저 뜨게
            while not self._auto_stop.is_set():
                self._wake.clear()
                try:
                    self.auto_tick()
                except Exception as e:        # 무슨 일이 있어도 자동 제작 줄은 멈추지 않는다
                    self.log.error("자동 제작 오류: %s", e)
                self._wake.wait(every)

        t = threading.Thread(target=loop, name="studio-auto", daemon=True)
        t.start()
        return t

    def stop_autopilot(self) -> None:
        self._auto_stop.set()
        self._wake.set()

    # ------------------------------------------------------------------ 화면에 보낼 것
    def light(self) -> list[dict[str, Any]]:
        """왼쪽 위 묶음 이름표에 쓰는 가벼운 목록."""
        return [self.studio(b).light() for b in self.ids()]

    def overview(self) -> dict[str, Any]:
        """'묶음 고르기' 화면."""
        rows = [self.studio(b).summary() for b in self.ids()]
        return {"current": B.last(self.root), "bundles": rows, "templates": B.templates(), "max": B.MAX_BUNDLES,
                "total": {"today_krw": sum(r["cost"]["today_krw"] for r in rows),
                          "month_krw": sum(r["cost"]["month_krw"] for r in rows)}}

    # ------------------------------------------------------------------ 바꾸기
    def create(self, name: Any, template: Any, kind: Any = "") -> dict[str, Any]:
        try:
            info = B.create(self.root, name, str(template or ""), kind)
        except B.BundleError as e:
            raise StudioError(str(e)) from e
        studio = self.studio(info["id"])
        studio.events.add(f"'{info['name']}' 묶음을 만들었어요. 계정 연결과 목소리부터 정해 주세요.", "ok")
        self.log.info("새 묶음을 만들었어요: %s (%s, %s)", info["name"], info["id"], info["template"])
        return studio.summary()

    # ------------------------------------------------------------------ 새 채널 이름 같이 짓기(2026-12-06)
    def name_chat(self, messages: Any) -> dict[str, Any]:
        """대화 한 차례를 첫 묶음(대표님 Claude 열쇠)의 '대화' 줄에서 돌린다. 돌려주는 값: {"job": 번호}."""
        from . import names as N

        msgs = N.clean_messages(messages)
        if not msgs or msgs[-1]["role"] != "user":
            raise StudioError("어떤 채널을 만들고 싶은지 적어 주세요.")
        owner = self.first
        if not owner.connections()["claude"]:
            raise StudioError("Claude 키가 없어요. 연결 센터에서 확인해 주세요.")
        if owner.jobs.pending(kind="names"):
            raise StudioError("이름 후보를 찾는 중이에요. 답이 오면 이어서 말해 주세요.")
        studios = [self.studio(b) for b in self.ids()]
        existing = [s.bundle_info()["name"] for s in studios]
        yt_s = next((s for s in studios if s.connections().get("youtube")), None)
        ig_s = next((s for s in studios if s._ig_linked()), None)

        def run(job: Any) -> dict[str, Any]:
            app = owner.app(job)
            yt = ig = None
            ig_id = ""
            if yt_s is not None:
                try:
                    yt = yt_s.app(job).google.youtube
                except Exception:
                    yt = None
            if ig_s is not None:
                try:
                    ig_id = str(ig_s._ig_linked().get("ig_id") or "")
                    ig = ig_s.ig_client(secret(ig_s._ig_env()))
                except Exception:
                    ig = None
            try:
                return N.suggest(app.brain, msgs, existing, yt=yt, ig=ig, ig_id=ig_id, step=job.step)
            except ValueError as e:
                raise StudioError(str(e)) from None

        return {"job": owner.jobs.submit("names", "새 채널 이름 짓기", run, lane="chat").id}

    def name_chat_result(self, jid: str) -> dict[str, Any]:
        job = self.first.jobs.get(str(jid or ""))
        if job is None or job.kind != "names":
            raise StudioError("이름 짓기 작업을 찾지 못했어요. 다시 보내 주세요.")
        out: dict[str, Any] = {"status": job.status, "progress": job.progress, "note": job.note, "error": job.error}
        if job.status == "done":
            out["result"] = job.result
        return out

    def select(self, bid: str) -> dict[str, Any]:
        try:
            B.set_last(self.root, str(bid or ""))
        except B.BundleError as e:
            raise StudioError(str(e)) from e
        return {"current": bid}


    # ------------------------------------------------------------------ 0.5.0 연결 감시
    CONN_NAMES = {"claude": "Claude(AI) 열쇠", "youtube": "유튜브 연결", "instagram": "인스타그램 연결"}

    def check_connections(self, fresh: bool = False) -> list[dict[str, Any]]:
        """켜 둔 묶음마다 연결을 보고, 되던 것이 끊기면 알림을 띄우고, 다시 되면 알림을 닫는다."""
        out = []
        for bid in self.ids():
            try:
                st = self.studio(bid)
                st._cache.pop("conn", None)
                conn = st.connections()
                name = st.bundle_info().get("name", bid)
            except Exception as e:
                self.log.info("연결 점검 실패 %s: %s", bid, e)
                continue
            now = {k: bool(conn.get(k)) for k in self.CONN_NAMES}
            now["voice"] = bool((conn.get("voice") or {}).get("ok"))
            if now["instagram"]:
                # 0.6.3: 토큰이 있어도 만료됐으면 끊긴 것으로 본다(10분에 한 번만 메타에 묻는다. 만료됐으면 다른 채널
                # 토큰을 같이 쓸 수 있는지도 여기서 본다). 인터넷 문제로 확인하지 못한 때는 그대로 둔다
                try:
                    if st.meta_status(force=fresh).get("expired"):
                        now["instagram"] = False
                except Exception as e:
                    self.log.info("메타 토큰 점검 실패 %s: %s", bid, e)
            # 지난번에 본 상태는 파일에 남겨 둔다: PC가 꺼져 있는 동안 끊긴 것도 다음에 켤 때 알린다
            before = self.notify.seen(bid)
            for key, ok in now.items():
                label = self.CONN_NAMES.get(key, "목소리 설정")
                akey = f"conn:{bid}:{key}"
                if ok:
                    self.notify.resolve(akey, f"{name} · {label} 다시 연결됐어요.")
                elif before.get(key):                  # 되던 것이 끊겼을 때만 알린다(처음부터 없던 것은 조용히)
                    fix = "pc"
                    action = "연결 센터에서 '한 번에 다시 연결'을 눌러 주세요."
                    if key == "youtube":
                        action = "연결 센터에서 유튜브 '다시 연결'을 눌러 구글 로그인 한 번만 해 주세요."
                    elif key == "instagram":
                        action = ("메타 토큰이 만료됐어요. 새 토큰을 만들어 연결 센터 → 인스타그램 '토큰 바꾸기'에 붙여 넣어 주세요"
                                  "(같은 페이스북 로그인으로 관리하는 다른 채널은 그 토큰을 같이 써요).")
                    self.notify.raise_alert(akey, f"{name} {label}{_ga(label)} 끊겼어요", "올리기·제작이 이 연결을 기다려요.",
                                            level="urgent" if key in ("claude", "youtube") else "warn",
                                            fix=fix, action=action, buttons=[[("다시 확인해 봐", f"retry:{akey}")]])
            self.notify.remember_seen(bid, now)    # 끊긴 알림 자체는 notify.json 에 남아 다시 켜도 이어진다
            out.append({"bundle": bid, "name": name, **now})
        self._check_gemini(fresh)
        return out

    def _check_gemini(self, fresh: bool = False) -> None:
        """제미니 키는 모든 묶음이 같이 써서 한 번만 본다. 인터넷 문제로 확인 못 한 때는 알림을 바꾸지 않는다."""
        try:
            g = self.first.gemini_status(fresh=fresh)
        except Exception as e:
            self.log.info("제미니 점검 실패: %s", e)
            return
        if g.get("ok") is None:
            return
        before = self.notify.seen("_shared")
        if g.get("ok"):
            self.notify.resolve("conn:gemini", "제미니 다시 연결됐어요.")
        elif before.get("gemini"):
            self.notify.raise_alert("conn:gemini", "제미니(그림·영상) 연결이 끊겼어요", g.get("note", ""), level="warn",
                                    fix="pc", action="연결 센터 '제미니' 줄에 AI Studio 키를 다시 붙여 넣어 주세요.",
                                    buttons=[[("다시 확인해 봐", "retry:conn:gemini")]])
        self.notify.remember_seen("_shared", {"gemini": bool(g.get("ok"))})

    def _retry_from_phone(self, key: str) -> str:
        """텔레그램 '다시 확인해 봐' 버튼: 연결을 다시 보고 결과를 알려 준다."""
        self.check_connections(fresh=True)
        a = self.notify.data["alerts"].get(key) or {}
        return "다시 연결됐어요 ✅" if a.get("resolved") else "아직 끊겨 있어요. PC에서 다시 연결이 필요해요."

    # ------------------------------------------------------------------ 0.7.4 미리 알림
    def check_due(self, now: Any = None) -> dict[str, Any]:
        """대표님 손이 필요한 편(확정 전·검수 기다림·멈춤)과 틱톡 딸깍 남은 것을 알린다(remind.py)."""
        from . import remind

        return remind.check(self, now)

    # ------------------------------------------------------------------ 0.7.5 성과 숫자 날마다 · 설정 백업 날마다
    def check_perf(self, now: datetime | None = None) -> list[str]:
        """유튜브가 이어진 채널은 하루 한 번(9시가 지나서) 숫자를 저절로 가져온다(성과 분석의 '올린 뒤 7일' 숫자가 날마다 쌓이게).
        실패하면 6시간 뒤에 다시 한다. 시킨 채널 번호를 돌려준다."""
        from . import perf as PERF

        now = now or datetime.now()
        started: list[str] = []
        for bid in self.ids():
            if not self.notify.seen(bid).get("youtube"):
                continue
            if time.time() - self._perf_tried.get(bid, 0.0) < PERF.RETRY_SECONDS:
                continue
            try:
                st = self.studio(bid)
                if st.jobs.pending("performance") or not PERF.due(st.state.performance(), now):
                    continue
                self._perf_tried[bid] = time.time()
                st.refresh_performance(auto=True)
                started.append(bid)
            except Exception as e:
                self.log.info("성과 숫자 저절로 가져오기 실패 %s: %s", bid, e)
        return started

    def check_backup(self, now: datetime | None = None) -> dict[str, Any] | None:
        """하루 한 번 설정 백업(backup.py). 사흘 넘게 못 하면 알림 하나."""
        from . import backup as BK

        return BK.daily(self.root, self.ids(), self.notify, now=now)

    def watch_checks(self) -> None:
        """10분마다: 연결 점검, 미리 알림, 성과 숫자(하루 한 번), 설정 백업(하루 한 번). 하나가 막혀도 나머지는 한다."""
        try:
            self.check_connections()
        except Exception as e:
            self.log.info("연결 점검 오류: %s", e)
        try:
            self.check_due()
        except Exception as e:
            self.log.info("미리 알림 오류: %s", e)
        try:
            self.check_perf()
        except Exception as e:
            self.log.info("성과 숫자 날마다 가져오기 오류: %s", e)
        try:
            self.check_backup()
        except Exception as e:
            self.log.info("설정 백업 오류: %s", e)

    def start_watch(self, url: str = "") -> None:
        self.notify.studio_url = url

        def first() -> None:
            self.watch_checks()               # 켜자마자 한 번(기준을 잡는다)

        # 0.6.3: 첫 점검은 메타·제미니에 묻느라 몇 초 걸릴 수 있어서, 화면이 그동안 기다리지 않게 따로 돈다
        threading.Thread(target=first, name="conn-first", daemon=True).start()
        self.notify.start(checks=self.watch_checks)
