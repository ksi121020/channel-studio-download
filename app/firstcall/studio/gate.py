"""차단기: 제작 권한과 업로드 권한.

스튜디오에서 방향을 확정한 뒤 대표님이 직접 켠다. 파일이 없거나 읽지 못하면 잠긴 것으로 본다.
예약 작업(매일·매시간 실행)과 명령어 실행도 이 값을 따른다.
"""
from __future__ import annotations

import json
from pathlib import Path

PRODUCE_LOCKED = ("제작 권한이 꺼져 있어요. 스튜디오(studio.bat)에서 방향을 확정하고 "
                  "'제작 권한'을 켜 주세요.")
UPLOAD_LOCKED = ("업로드 권한이 꺼져 있어요. 스튜디오(studio.bat)에서 방향을 확정하고 "
                 "'업로드 권한'을 켜 주세요.")


def state_file(data_dir: Path) -> Path:
    return Path(data_dir) / "studio" / "studio.json"


def read(data_dir: Path) -> dict[str, bool]:
    """{"produce": 제작 가능, "upload": 업로드 가능}. 방향이 확정돼 있어야 둘 다 켜진다."""
    try:
        data = json.loads(state_file(data_dir).read_text(encoding="utf-8"))
        confirmed = bool((data.get("direction") or {}).get("confirmed"))
        perm = data.get("permission") or {}
        return {
            "produce": confirmed and bool(perm.get("produce")),
            "upload": confirmed and bool(perm.get("upload")),
        }
    except Exception:
        return {"produce": False, "upload": False}
