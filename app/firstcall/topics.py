"""주제표(topics.csv)를 읽고, 다음에 만들 주제를 고른다.

규칙
- 구분이 '전문가'인 주제는 전문가 출연이 필요하므로 자동으로 만들지 않는다.
- 상태가 '대기'인 주제만 고른다.
- 우선순위가 높은(숫자가 작은) 주제부터, 같은 기둥·형식이 연달아 나오지 않게 고른다.
- 최근 성과가 좋은 기둥에 가산점을 준다.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

FIELDS = ["번호", "기둥", "주제", "구분", "형식", "우선순위", "상태", "메모"]
WAITING = "대기"
USED = "사용됨"
HOLD = "보류"
EXPERT = "전문가"
REVIEW = "감수"
SELF = "자체"
FORMATS = ("qa", "checklist", "myth")


@dataclass
class Topic:
    id: int
    pillar: str
    title: str
    kind: str          # 자체 / 감수 / 전문가
    fmt: str           # qa / checklist / myth
    priority: int
    status: str
    memo: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def needs_review(self) -> bool:
        return self.kind in (REVIEW, EXPERT)


def read_text_any(path: Path) -> str:
    """엑셀이 CP949(ANSI)로 저장한 파일도 읽는다."""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def load(path: Path) -> list[Topic]:
    import io

    topics: list[Topic] = []
    with io.StringIO(read_text_any(path), newline="") as f:
        for row in csv.DictReader(f):
            if not (row.get("주제") or "").strip():
                continue
            fmt = (row.get("형식") or "qa").strip().lower()
            topics.append(
                Topic(
                    id=int(row.get("번호") or len(topics) + 1),
                    pillar=(row.get("기둥") or "").strip(),
                    title=row["주제"].strip(),
                    kind=(row.get("구분") or SELF).strip(),
                    fmt=fmt if fmt in FORMATS else "qa",
                    priority=int(row.get("우선순위") or 3),
                    status=(row.get("상태") or WAITING).strip(),
                    memo=(row.get("메모") or "").strip(),
                )
            )
    return topics


class TopicsLocked(RuntimeError):
    """엑셀에서 주제표를 열어 두면 윈도우가 파일을 잠가서 저장할 수 없다."""


def save(path: Path, topics: list[Topic]) -> None:
    import time

    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        for t in topics:
            w.writerow([t.id, t.pillar, t.title, t.kind, t.fmt, t.priority, t.status, t.memo])
    for _ in range(5):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            time.sleep(2)
    tmp.unlink(missing_ok=True)
    raise TopicsLocked("주제표(topics.csv)가 엑셀에서 열려 있어서 저장하지 못했어요.")


def mark(path: Path, topic_id: int, status: str, memo: str | None = None) -> None:
    topics = load(path)
    for t in topics:
        if t.id == topic_id:
            t.status = status
            if memo is not None:
                t.memo = memo
    save(path, topics)


def append(path: Path, new: list[dict]) -> list[Topic]:
    """새 주제를 주제표 끝에 붙인다. 같은 제목은 건너뛴다."""
    topics = load(path)
    seen = {_norm(t.title) for t in topics}
    next_id = max((t.id for t in topics), default=0) + 1
    added: list[Topic] = []
    for n in new:
        title = (n.get("title") or "").strip()
        if not title or _norm(title) in seen:
            continue
        fmt = (n.get("format") or "qa").lower()
        t = Topic(
            id=next_id,
            pillar=n.get("pillar", "현장·시장"),
            title=title,
            kind=n.get("kind", SELF) if n.get("kind") in (SELF, REVIEW, EXPERT) else REVIEW,
            fmt=fmt if fmt in FORMATS else "qa",
            priority=int(n.get("priority", 2)),
            status=HOLD if n.get("kind") == EXPERT else WAITING,
            memo=n.get("memo", "자동 제안"),
        )
        topics.append(t)
        added.append(t)
        seen.add(_norm(title))
        next_id += 1
    save(path, topics)
    return added


def pick_next(
    topics: list[Topic],
    recent: list[dict] | None = None,
    pillar_scores: dict[str, float] | None = None,
    exclude: set[int] | None = None,
) -> Topic | None:
    """다음 주제를 고른다.

    recent: 최근에 만든 영상 목록(새것이 뒤). 각 항목에 pillar, format 키가 있다.
    pillar_scores: 기둥별 성과 점수(0~1). 높을수록 우선.
    """
    recent = recent or []
    pillar_scores = pillar_scores or {}
    exclude = exclude or set()
    candidates = [t for t in topics if t.status == WAITING and t.kind != EXPERT and t.id not in exclude]
    if not candidates:
        return None
    last = recent[-1] if recent else {}
    last2_formats = [r.get("format") for r in recent[-2:]]

    def score(t: Topic) -> float:
        s = -float(t.priority) * 10.0          # 우선순위 1 → -10, 3 → -30
        if last and t.pillar == last.get("pillar"):
            s -= 6.0                          # 같은 기둥 연속 방지
        if t.fmt in last2_formats:
            s -= 4.0 if last2_formats.count(t.fmt) == 1 else 8.0  # 같은 형식 반복 방지
        s += 5.0 * pillar_scores.get(t.pillar, 0.0)
        s -= t.id * 0.001                     # 동점이면 먼저 적힌 주제
        return s

    return max(candidates, key=score)


def _norm(s: str) -> str:
    return "".join(ch for ch in s if ch.isalnum())
