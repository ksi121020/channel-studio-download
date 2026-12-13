"""ffmpeg 위치 찾기와 소리 파일 처리."""
from __future__ import annotations

import os
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np

SAMPLE_RATE = 44100


def no_window() -> dict[str, Any]:
    """다른 프로그램을 부를 때 검은 창이 뜨지 않게 하는 실행 옵션(윈도우에서만 쓴다).

    스튜디오와 예약 작업은 창 없는 pythonw 로 돈다. 이 옵션이 없으면 ffmpeg 나 PowerShell 을
    부를 때마다 검은 창이 떴다 사라진다.
    """
    if os.name != "nt":
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}


def ffmpeg_exe() -> str:
    """imageio-ffmpeg 에 들어 있는 ffmpeg 를 우선 쓰고, 없으면 PATH 의 ffmpeg."""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        found = shutil.which("ffmpeg")
        if not found:
            raise RuntimeError("ffmpeg 를 찾을 수 없어요. install.bat 을 다시 실행해 주세요.")
        return found


def run_ffmpeg(args: list[str]) -> None:
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          **no_window())
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 실패: {proc.stderr.strip()[:500]}")


SPEED_MIN, SPEED_MAX = 0.5, 2.0        # 목소리 빠르기로 쓸 수 있는 범위(ffmpeg atempo 가 어느 판에서나 받는 범위)


def to_wav(src: Path, dst: Path, speed: float = 1.0, info: dict[str, Any] | None = None) -> Path:
    """어떤 소리 파일이든 44.1kHz 모노 16bit wav 로 바꾸고 앞뒤 무음만 다듬는다.

    0.5.1: 예전에는 -50dB 보다 작은 소리를 무음으로 보고 잘랐다. 목소리가 작으면 문장 끝('~요')이
    작아지는 중에 잘려서 말이 끊겨 들렸다. 이제는 그 소리의 크기에 맞춰 '진짜 조용한 곳'만 자른다(trim_silence).
    speed: 1.2 면 1.2배 빠르게 읽은 소리로 바꾼다(목소리 높이는 그대로 · ffmpeg atempo).
    """
    sp = min(SPEED_MAX, max(SPEED_MIN, float(speed or 1.0)))
    af = ["-af", f"atempo={sp:.4f}"] if abs(sp - 1.0) > 1e-3 else []
    run_ffmpeg(["-i", str(src), *af, "-ac", "1", "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(dst)])
    cut: dict[str, Any] = {}
    write_wav(dst, trim_silence(read_wav(dst), info=cut))
    if info is not None:                         # 원본 소리 시각 → 다듬은 소리 시각: t / speed - offset
        info.update(speed=sp, offset=cut.get("start", 0) / SAMPLE_RATE)
    return dst


def trim_silence(samples: np.ndarray, sr: int = SAMPLE_RATE, lead_keep: float = 0.05, tail_keep: float = 0.15,
                 fade: float = 0.015, info: dict[str, Any] | None = None) -> np.ndarray:
    """앞뒤의 무음만 잘라 낸다. 무음 기준은 이 소리 자신의 크기로 정한다.

    - 0.01초마다 크기를 재서, 가장 조용한 곳(바닥)과 가장 큰 곳(꼭대기)을 찾는다.
    - 바닥보다 10dB 크거나 꼭대기에서 55dB 안쪽이면 소리로 본다(작아지는 문장 끝도 소리다).
    - 소리가 끝난 뒤 0.15초를 남기고, 맨 끝은 0.015초 동안 부드럽게 줄여 '뚝' 끊기지 않게 한다.
    """
    x = np.asarray(samples)
    win = max(1, int(0.01 * sr))
    n = len(x) // win
    if n < 5:
        return x.astype(np.int16)
    blocks = x[:n * win].astype(np.float64).reshape(n, win)
    level = 20 * np.log10(np.maximum(np.sqrt(np.mean(blocks ** 2, axis=1)), 0.5) / 32768.0)
    floor, peak = float(np.percentile(level, 5)), float(level.max())
    if peak - floor < 20:                       # 조용하거나 잡음뿐인 파일은 건드리지 않는다
        return x.astype(np.int16)
    on = np.nonzero(level > max(floor + 10.0, peak - 55.0))[0]
    if not len(on):
        return x.astype(np.int16)
    a = max(0, int(on[0]) * win - int(lead_keep * sr))
    b = min(len(x), (int(on[-1]) + 1) * win + int(tail_keep * sr))
    b = _cut_late_onset(x, a, b, sr, peak)
    if info is not None:
        info["start"] = a
    out = x[a:b].astype(np.float64)
    k = min(len(out), int(fade * sr))
    if k > 1:
        out[-k:] *= np.linspace(1.0, 0.0, k)
    k0 = min(len(out), int(0.005 * sr))
    if k0 > 1:
        out[:k0] *= np.linspace(0.0, 1.0, k0)
    return np.clip(np.round(out), -32768, 32767).astype(np.int16)


def _cut_late_onset(x: np.ndarray, a: int, b: int, sr: int, peak_db: float) -> int:
    """파일 맨 끝에서 갑자기 시작하다 끊긴 소리를 잘라 낸다(돌려주는 값: 새 끝 위치).

    일레븐랩스가 문장을 다 읽은 뒤 숨소리나 다음 소리를 내기 시작하다 파일이 끝나는 때가 있다.
    말소리가 조용히 사그라든 뒤(꼭대기보다 30dB 넘게 작음) 마지막 0.015초에 20dB 넘게 커지는 소리가 있으면,
    그 앞 가장 조용한 곳에서 끝낸다. 소리 크기를 맞추면(loudnorm) 이 소리가 '틱' 하고 끊긴 소리로 커져서 들린다.
    """
    blk = max(1, int(0.005 * sr))
    seg = x[a:b].astype(np.float64)
    n = len(seg) // blk
    if n < 12:
        return b
    lv = 20 * np.log10(np.maximum(np.sqrt(np.mean(seg[len(seg) - n * blk:].reshape(n, blk) ** 2, axis=1)), 0.5) / 32768.0)
    look = lv[max(0, n - 33):n - 3]                # 마지막 0.015초 앞의 0.15초
    k = int(np.argmin(look))
    valley = float(look[k])
    if float(lv[-3:].max()) < valley + 20 or valley >= peak_db - 30:
        return b
    keep_blocks = max(0, n - 33) + k + 1           # 가장 조용한 곳까지 남긴다
    return a + (len(seg) - n * blk) + keep_blocks * blk


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2 or w.getframerate() != SAMPLE_RATE:
            raise ValueError(f"{path.name}: 44.1kHz 모노 16bit 가 아니에요")
        frames = w.readframes(w.getnframes())
    return np.frombuffer(frames, dtype=np.int16)


def write_wav(path: Path, samples: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(samples.astype(np.int16).tobytes())
    return path


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(round(seconds * SAMPLE_RATE)), dtype=np.int16)


def duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def probe(path: Path) -> dict[str, Any]:
    """0.7.6: 영상의 가로·세로·초당 화면 수·소리 유무·길이(ffmpeg -i 로 읽는다). 못 읽은 값은 0 · False."""
    import re

    out: dict[str, Any] = {"w": 0, "h": 0, "fps": 0.0, "audio": False, "seconds": 0.0}
    try:
        proc = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60, **no_window())
        text = proc.stderr or ""
    except Exception:
        return out
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m:
        out["seconds"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    for line in text.splitlines():
        if "Video:" in line and not out["w"]:
            size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", line)
            if size:
                out["w"], out["h"] = int(size.group(1)), int(size.group(2))
            fps = re.search(r"(\d+(?:\.\d+)?)\s*fps", line)
            if fps:
                out["fps"] = float(fps.group(1))
        elif "Audio:" in line:
            out["audio"] = True
    return out


def join_clips(clips: list[Path], gap: float, lead: float, tail: float, dst: Path,
               gaps: list[float] | None = None) -> list[tuple[float, float]]:
    """장면별 음성을 이어 붙이고, 장면별 (시작, 끝) 초를 돌려준다.

    gaps: 장면마다 그 뒤에 둘 쉼(초). 0.6.2 이어 읽기는 문장 사이 쉼이 소리 안에 이미 있어서 0 을 준다."""
    parts: list[np.ndarray] = [silence(lead)]
    spans: list[tuple[float, float]] = []
    t = lead
    for i, clip in enumerate(clips):
        s = read_wav(clip)
        d = len(s) / SAMPLE_RATE
        spans.append((t, t + d))
        parts.append(s)
        t += d
        if i < len(clips) - 1:
            g = float(gaps[i]) if gaps is not None and i < len(gaps) else gap
            if g > 0:
                parts.append(silence(g))
                t += g
    parts.append(silence(tail))
    write_wav(dst, np.concatenate(parts))
    return spans
