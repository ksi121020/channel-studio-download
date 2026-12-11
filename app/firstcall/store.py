"""만든 영상들의 진행 상태를 data/state.json 에 저장한다."""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

# 진행 상태
DRAFTED = "drafted"                    # 대본 완성
RENDERED = "rendered"                  # 영상 완성, 검수 통과
AWAITING = "awaiting_approval"         # 대표님 승인 대기
APPROVED = "approved"                  # 승인됨, 업로드 대기
SCHEDULED = "scheduled"                # 유튜브에 예약 업로드 완료
REJECTED = "rejected"                  # 보류(게시 안 함)
FAILED = "failed"                      # 오류
TEST = "test"                          # 시험으로 만든 영상(승인함·업로드 안 함)

ACTIVE = {DRAFTED, RENDERED, AWAITING, APPROVED}


class Store:
    def __init__(self, path: Path):
        self.path = path
        self.data: dict[str, Any] = {"items": [], "meta": {}}
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))
            self.data.setdefault("items", [])
            self.data.setdefault("meta", {})

    # ---- 저장 ----
    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # ---- 조회 ----
    @property
    def items(self) -> list[dict[str, Any]]:
        return self.data["items"]

    def get(self, item_id: str) -> dict[str, Any] | None:
        return next((i for i in self.items if i["id"] == item_id), None)

    def by_status(self, *statuses: str) -> list[dict[str, Any]]:
        return [i for i in self.items if i.get("status") in statuses]

    def published_count(self) -> int:
        return len(self.by_status(SCHEDULED))

    def ready_count(self) -> int:
        """아직 게시 전인 영상(만드는 중·승인 대기·승인됨·예약됨 중 미래 게시)."""
        now = datetime.now().astimezone()
        n = len(self.by_status(*ACTIVE))
        for i in self.by_status(SCHEDULED):
            at = i.get("publish_at")
            if at and datetime.fromisoformat(at) > now:
                n += 1
        return n

    # ---- 변경 ----
    def new_id(self, now: datetime | None = None) -> str:
        now = now or datetime.now()
        prefix = now.strftime("%Y%m%d")
        same = [i for i in self.items if i["id"].startswith(prefix)]
        return f"{prefix}-{len(same) + 1:02d}"

    def add(self, item: dict[str, Any]) -> dict[str, Any]:
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        item.setdefault("created_at", stamp)
        item["updated_at"] = stamp
        self.items.append(item)
        self.save()
        return item

    def update(self, item: dict[str, Any], **changes: Any) -> dict[str, Any]:
        item.update(changes)
        item["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        self.save()
        return item
