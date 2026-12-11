"""완성된 영상을 자동으로 점검한다."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from . import media


def probe(path: Path) -> dict[str, Any]:
    """ffmpeg 로 영상 정보를 읽는다(ffprobe 없이)."""
    proc = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          **media.no_window())
    err = proc.stderr
    info: dict[str, Any] = {"duration": 0.0, "width": 0, "height": 0, "audio": False, "video": False}
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", err)
    if m:
        h, mi, s = m.groups()
        info["duration"] = int(h) * 3600 + int(mi) * 60 + float(s)
    v = re.search(r"Stream #\S+.*Video: .*?(\d{3,5})x(\d{3,5})", err)
    if v:
        info["video"] = True
        info["width"], info["height"] = int(v.group(1)), int(v.group(2))
    info["audio"] = bool(re.search(r"Stream #\S+.*Audio:", err))
    return info


def decodes_cleanly(path: Path) -> bool:
    proc = subprocess.run([media.ffmpeg_exe(), "-v", "error", "-i", str(path), "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          **media.no_window())
    return proc.returncode == 0 and not proc.stderr.strip()


def check(path: Path, cfg: dict[str, Any]) -> list[str]:
    """문제 목록. 빈 목록이면 통과."""
    v = cfg.get("video", {})
    problems: list[str] = []
    if not path.exists() or path.stat().st_size < 50_000:
        return ["영상 파일이 없거나 너무 작아요."]
    info = probe(path)
    if not info["video"]:
        problems.append("영상 트랙이 없어요.")
    if not info["audio"]:
        problems.append("소리 트랙이 없어요.")
    if (info["width"], info["height"]) != (int(v.get("width", 1080)), int(v.get("height", 1920))):
        problems.append(f"화면 크기가 {info['width']}x{info['height']}예요.")
    if info["duration"] > 179:
        problems.append("3분이 넘어서 쇼츠로 분류되지 않아요.")
    if info["duration"] < float(v.get("min_seconds", 20)):
        problems.append(f"영상이 {info['duration']:.0f}초로 너무 짧아요.")
    if not decodes_cleanly(path):
        problems.append("영상 파일을 끝까지 읽는 중 오류가 났어요.")
    return problems
