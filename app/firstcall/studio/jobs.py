"""뒤에서 도는 작업과 실시간 기록.

조사·제작처럼 오래 걸리는 일은 '큰 작업' 줄에서 하나씩, 회의 답변은 '대화' 줄에서 따로 돈다.
그래서 조사가 도는 동안에도 회의를 할 수 있다.
"""
from __future__ import annotations

import queue
import threading
import time
import traceback
from typing import Any, Callable

# 달러 단가: 100만 토큰당 (입력, 출력). 공식 가격표(2026-12-01 확인) 기준이고, 모델 이름에 든 글자로 찾는다.
# 'opus-5-5' 가 'opus-5' 보다 먼저 와야 한다.
PRICES: list[tuple[str, float, float]] = [
    ("opus-5-5", 4.0, 20.0),
    ("fable-5-2", 8.0, 40.0),
    ("opus-5", 5.0, 25.0),
    ("sonnet-5", 2.0, 10.0),      # Sonnet 5.5 와 Sonnet 5
]
DEFAULT_PRICE = (2.0, 10.0)       # 모르는 모델은 Sonnet 값으로 어림한다
PRICE_SEARCH = 10.0               # 웹 검색 1,000번당


def price_of(model: str | None) -> tuple[float, float]:
    name = str(model or "")
    for key, pin, pout in PRICES:
        if key in name:
            return pin, pout
    return DEFAULT_PRICE


def usage_cost_usd(usage: dict[str, Any], model: str | None = None) -> float:
    """사용량 한 줄의 비용(달러). 모델은 따로 주거나 usage["model"] 에서 읽는다."""
    pin, pout = price_of(model or usage.get("model"))
    # 0.6.4: 캐시에 적는 입력은 1.25배, 캐시에서 다시 읽는 입력은 0.05배(공식 가격표: Opus 5.5 입력 $4 → 캐시 쓰기 $5, 읽기 $0.20)
    tin = (int(usage.get("input_tokens", 0) or 0) + 1.25 * int(usage.get("cache_creation_input_tokens", 0) or 0)
           + 0.05 * int(usage.get("cache_read_input_tokens", 0) or 0))
    tout = int(usage.get("output_tokens", 0) or 0)
    searches = int((usage.get("server_tool_use") or {}).get("web_search_requests", 0) or 0)
    return tin * pin / 1e6 + tout * pout / 1e6 + searches * PRICE_SEARCH / 1000.0


class Events:
    """실시간 기록(최근 것만 기억)."""

    def __init__(self, keep: int = 500, sink: Callable[[str, str], None] | None = None):
        self._items: list[dict[str, Any]] = []
        self._seq = 0
        self._keep = keep
        self._lock = threading.Lock()
        self._sink = sink

    def add(self, text: str, level: str = "info", job: str = "") -> int:
        with self._lock:
            self._seq += 1
            self._items.append({"seq": self._seq, "t": time.time(), "text": text, "level": level, "job": job})
            del self._items[:-self._keep]
            seq = self._seq
        if self._sink:
            try:
                self._sink(level, text)
            except Exception:
                pass
        return seq

    def since(self, seq: int) -> list[dict[str, Any]]:
        with self._lock:
            return [e for e in self._items if e["seq"] > seq]

    @property
    def last(self) -> int:
        return self._seq


class JobCancelled(Exception):
    """대표님이 카드를 지우거나 새로 만들게 해서 멈춘 작업."""


class Job:
    def __init__(self, jid: str, kind: str, title: str, ref: str, lane: str, events: Events):
        self.id, self.kind, self.title, self.ref, self.lane = jid, kind, title, ref, lane
        self.status = "queued"            # queued → running → done / failed
        self.progress = 0.0
        self.note = ""
        self.error = ""
        self.created = time.time()
        self.started = 0.0
        self.ended = 0.0
        self.cost_usd = 0.0
        self.result: Any = None
        self.cancelled = False
        self._events = events

    def cancel(self) -> None:
        """멈추라고 표시한다. 기다리는 중이면 시작하지 않고, 도는 중이면 다음 진행 알림에서 멈춘다."""
        self.cancelled = True

    def step(self, progress: float | None = None, note: str | None = None) -> None:
        """진행 상황을 알린다(화면의 진행 막대와 실시간 기록에 나온다). 멈추라고 했으면 여기서 멈춘다."""
        if self.cancelled:
            raise JobCancelled("대표님이 멈췄어요")
        if progress is not None:
            self.progress = max(0.0, min(1.0, float(progress)))
        if note:
            self.note = note
            self._events.add(note, "info", self.id)

    def add_usage(self, usage: dict[str, Any], model: str | None = None) -> None:
        self.cost_usd += usage_cost_usd(usage or {}, model)

    def public(self, usd_krw: float) -> dict[str, Any]:
        end = self.ended or time.time()
        return {
            "id": self.id, "kind": self.kind, "title": self.title, "ref": self.ref, "lane": self.lane,
            "status": self.status, "progress": round(self.progress, 3), "note": self.note,
            "error": self.error, "seconds": int(end - self.started) if self.started else 0,
            "cost_krw": int(round(self.cost_usd * usd_krw)),
        }


class JobRunner:
    def __init__(self, events: Events, on_error: Callable[[str], None] | None = None,
                 gate: Any = None):
        self.events = events
        self._on_error = on_error
        # 영상 만들기처럼 무거운 일(main 줄)은 묶음이 달라도 PC에서 한 번에 하나만 돌게 하는 자물쇠
        self._gate = gate
        self._lock = threading.Lock()
        self._jobs: list[Job] = []
        self._n = 0
        self._queues: dict[str, "queue.Queue[tuple[Job, Callable[[Job], Any]]]"] = {}
        # main=영상 제작, chat=회의·추천 같은 짧은 일, link=계정 연결(로그인을 기다리느라 오래 걸릴 수 있다)
        # bg=시장 조사·학습(0.5.2: 조사가 도는 동안에도 영상 제작은 기다리지 않게 따로 돈다)
        for lane in ("main", "chat", "link", "bg"):
            q: "queue.Queue[tuple[Job, Callable[[Job], Any]]]" = queue.Queue()
            self._queues[lane] = q
            threading.Thread(target=self._work, args=(q, self._gate if lane == "main" else None),
                             name=f"studio-{lane}", daemon=True).start()

    def submit(self, kind: str, title: str, fn: Callable[[Job], Any], *, ref: str = "",
               lane: str = "main") -> Job:
        with self._lock:
            self._n += 1
            job = Job(f"J{self._n:04d}", kind, title, ref, lane, self.events)
            self._jobs.append(job)
            del self._jobs[:-60]
        waiting = self._queues[lane].qsize()
        self.events.add(f"{title} 대기 중(앞에 {waiting}개)" if waiting else f"{title} 시작", "info", job.id)
        self._queues[lane].put((job, fn))
        return job

    def _work(self, q: "queue.Queue[tuple[Job, Callable[[Job], Any]]]", gate: Any = None) -> None:
        while True:
            job, fn = q.get()
            if job.cancelled:           # 기다리는 동안 멈추라고 했으면 시작하지 않는다
                job.status, job.ended = "cancelled", time.time()
                self.events.add(f"{job.title} 멈췄어요", "info", job.id)
                continue
            if gate is not None:
                gate.acquire()          # 다른 묶음의 무거운 일이 끝날 때까지 '대기' 상태로 기다린다
            job.status, job.started = "running", time.time()
            try:
                job.result = fn(job)
                job.status, job.progress = "done", 1.0
                self.events.add(f"{job.title} 끝", "ok", job.id)
            except Exception as e:  # 한 작업이 실패해도 프로그램은 계속 돈다
                if job.cancelled or isinstance(e, JobCancelled):
                    job.status = "cancelled"
                    self.events.add(f"{job.title} 멈췄어요", "info", job.id)
                    continue
                job.status = "failed"
                job.error = str(e) if str(e) else type(e).__name__
                self.events.add(f"{job.title} 실패: {job.error}", "error", job.id)
                if self._on_error:
                    try:
                        self._on_error(f"{job.title} 실패: {e}\n{traceback.format_exc()}")
                    except Exception:
                        pass
            finally:
                job.ended = time.time()
                if gate is not None:
                    gate.release()

    def pending(self, kind: str | None = None, ref: str | None = None) -> Job | None:
        """아직 끝나지 않은 같은 작업이 있으면 돌려준다(두 번 누름 방지)."""
        with self._lock:
            for j in reversed(self._jobs):
                if j.status in ("queued", "running") and (kind is None or j.kind == kind) \
                        and (ref is None or j.ref == ref):
                    return j
        return None

    def cancel(self, ref: str) -> list[Job]:
        """이 카드의 기다리는·도는 작업을 모두 멈추게 한다. 돌려주는 값: 멈추라고 한 작업."""
        with self._lock:
            hit = [j for j in self._jobs if j.ref == ref and j.status in ("queued", "running")]
        for j in hit:
            j.cancel()
        return hit

    def active(self) -> bool:
        with self._lock:
            return any(j.status in ("queued", "running") for j in self._jobs)

    def get(self, jid: str) -> Job | None:
        with self._lock:
            return next((j for j in self._jobs if j.id == jid), None)

    def public(self, usd_krw: float, limit: int = 15) -> list[dict[str, Any]]:
        with self._lock:
            jobs = list(self._jobs[-limit:])
        return [j.public(usd_krw) for j in reversed(jobs)]
