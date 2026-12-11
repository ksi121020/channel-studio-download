"""0.7.3 목소리 높낮이 재기(목소리 고르기에서 '더 젊게·더 낮게'를 실제로 맞추려고).

2026-12-11: 대표님이 '목소리를 더 젊게'라고 했는데, 일레븐랩스 목록의 나이 표시는 거의 다 young 이라 목록만 보고는
지금 목소리보다 젊게 들리는 목소리를 고를 수 없었다. 같은 문장을 읽힌 소리의 높낮이(기본 주파수)를 재 보니
지금 목소리(약 240Hz)보다 4반음쯤 높은 목소리(약 300Hz)가 확실히 젊게 들렸다. 그래서 후보를 실제로 재서 고른다.
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

import numpy as np

from . import media

SR = 16000


def load(path: Path, seconds: float = 30.0) -> np.ndarray:
    """소리 파일 → 16kHz 모노(앞에서 seconds 초까지)."""
    cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-t", f"{seconds:.1f}", "-i", str(path),
           "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    proc = subprocess.run(cmd, capture_output=True, timeout=120, **media.no_window())
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:200] or "소리를 읽지 못했어요")
    return np.frombuffer(proc.stdout[: len(proc.stdout) // 4 * 4], dtype="<f4").copy()


def f0_track(x: np.ndarray, fmin: float = 80.0, fmax: float = 500.0, frame: int = 1024, hop: int = 160) -> np.ndarray:
    """프레임마다 기본 주파수(Hz). 소리가 작거나 주기가 뚜렷하지 않은 프레임은 뺀다(자기상관, FFT)."""
    if len(x) < frame + hop:
        return np.zeros(0)
    tmin, tmax = int(SR / fmax), int(SR / fmin)
    n = (len(x) - frame) // hop + 1
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(frame)[None, :]
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    keep = rms > 0.3 * (np.sqrt(np.mean(x ** 2)) + 1e-9)
    frames = frames[keep]
    if not len(frames):
        return np.zeros(0)
    spec = np.fft.rfft(frames, 2 * frame, axis=1)
    ac = np.fft.irfft(np.abs(spec) ** 2, axis=1)[:, :frame]
    ac = ac / np.maximum(ac[:, :1], 1e-12)
    seg = ac[:, tmin:tmax]
    lag = np.argmax(seg, axis=1)
    peak = seg[np.arange(len(seg)), lag]
    ok = peak > 0.45
    lag = lag[ok] + tmin
    if not len(lag):
        return np.zeros(0)
    f0 = SR / lag.astype(np.float64)
    med = np.median(f0)
    return f0[(f0 < med * 1.7) & (f0 > med * 0.6)]          # 한 옥타브 튀는 프레임은 버린다


def median_f0(path: Path) -> float:
    """소리 파일의 높낮이 중앙값(Hz). 못 재면 0."""
    try:
        f0 = f0_track(load(path))
    except Exception:
        return 0.0
    return float(np.median(f0)) if len(f0) >= 15 else 0.0


def semitones(a: float, b: float) -> float:
    """a 가 b 보다 몇 반음 높은지(낮으면 음수). 둘 중 하나라도 못 쟀으면 0."""
    if a <= 0 or b <= 0:
        return 0.0
    return 12.0 * math.log2(a / b)
