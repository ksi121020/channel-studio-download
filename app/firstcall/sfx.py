"""효과음과 배경음악(0.5.1).

효과음은 프로그램이 직접 만든다(휙·뿅·띵·쿵·딸깍·삑·올라가는 소리). 남의 소리를 쓰지 않는다.
배경음악은 assets/bgm 폴더의 '써도 되는 곡'(유튜브 오디오 보관함 등)을 분위기에 맞춰 고르고,
곡이 없으면 프로그램이 직접 만든 잔잔한 반주를 깐다.

곡 정보는 assets/bgm/library.json 에 적는다.
  [{"file": "곡.mp3", "title": "곡 이름", "mood": "bright", "bpm": 110, "energy": 2,
    "source": "YouTube 오디오 보관함", "license": "...", "credit": "설명란에 꼭 적을 글(없으면 빈칸)"}]
분위기(mood): bright 밝고 경쾌 · calm 잔잔 · tense 긴장 · warm 따뜻 · dramatic 반전·웅장
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np

from . import media

SR = media.SAMPLE_RATE
NAMES = ("whoosh", "pop", "ding", "boom", "tick", "buzz", "riser")
MOODS = ("bright", "calm", "tense", "warm", "dramatic")
MOOD_KO = {"bright": "밝고 경쾌", "calm": "잔잔", "tense": "긴장", "warm": "따뜻", "dramatic": "반전·웅장"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}


# ---------------------------------------------------------------------- 효과음
def _t(sec: float) -> np.ndarray:
    return np.arange(int(sec * SR), dtype=np.float32) / SR


def _env(n: int, attack: float, release: float) -> np.ndarray:
    """앞은 attack 초 동안 커지고, 뒤는 release 초 동안 작아지는 모양."""
    e = np.ones(n, dtype=np.float32)
    a, r = max(1, int(attack * SR)), max(1, int(release * SR))
    a, r = min(a, n), min(r, n)
    e[:a] = np.linspace(0, 1, a, dtype=np.float32)
    e[n - r:] *= np.linspace(1, 0, r, dtype=np.float32) ** 2
    return e


def _noise(n: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).uniform(-1, 1, n).astype(np.float32)


def _lowpass(x: np.ndarray, k: float) -> np.ndarray:
    """간단한 저역 통과(k 가 작을수록 부드러운 소리)."""
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):          # 효과음은 짧아서(1초 안팎) 이 정도면 충분히 빠르다
        acc += k * (x[i] - acc)
        y[i] = acc
    return y


def _sweep(f0: float, f1: float, sec: float) -> np.ndarray:
    t = _t(sec)
    f = f0 * (f1 / f0) ** (t / sec)                 # 로그로 미끄러지는 높이
    return np.sin(2 * np.pi * np.cumsum(f) / SR).astype(np.float32)


def _make(name: str) -> np.ndarray:
    if name == "whoosh":
        n = int(0.42 * SR)
        x = _noise(n, 7)
        lo = _lowpass(x, 0.08)
        hi = x - _lowpass(x, 0.5)
        mix = np.linspace(0, 1, n, dtype=np.float32)
        y = lo * (1 - mix) * 2.2 + hi * mix * 0.6
        env = np.clip(np.sin(np.linspace(0, np.pi, n, dtype=np.float32)), 0, 1) ** 1.6
        return y * env * 0.55
    if name == "pop":
        y = _sweep(900, 260, 0.09)
        return y * _env(len(y), 0.002, 0.07) * 0.5
    if name == "ding":
        t = _t(0.75)
        y = np.sin(2 * np.pi * 1318.5 * t) + 0.45 * np.sin(2 * np.pi * 2637 * t) + 0.2 * np.sin(2 * np.pi * 3951 * t)
        return (y * np.exp(-t * 6.5) * _env(len(t), 0.003, 0.05) * 0.32).astype(np.float32)
    if name == "boom":
        body = _sweep(95, 38, 0.75)
        t = _t(0.75)
        thump = body * np.exp(-t * 4.0)
        dust = _lowpass(_noise(len(t), 3), 0.05) * np.exp(-t * 9) * 1.5
        return ((thump + dust) * _env(len(t), 0.004, 0.2) * 0.8).astype(np.float32)
    if name == "tick":
        n = int(0.018 * SR)
        x = _noise(n, 11) - _lowpass(_noise(n, 11), 0.3)
        return x * _env(n, 0.0005, 0.012) * 0.35
    if name == "buzz":
        t = _t(0.3)
        sq = np.sign(np.sin(2 * np.pi * 146 * t)) * 0.5 + np.sin(2 * np.pi * 292 * t) * 0.3
        return (_lowpass(sq.astype(np.float32), 0.25) * _env(len(t), 0.005, 0.08) * 0.3).astype(np.float32)
    if name == "riser":
        n = int(0.8 * SR)
        tone = _sweep(260, 1250, 0.8)
        air = _noise(n, 5) - _lowpass(_noise(n, 5), 0.2)
        ramp = np.linspace(0, 1, n, dtype=np.float32) ** 2.2
        return (tone * 0.22 + air * 0.25) * ramp * _env(n, 0.01, 0.03)
    return np.zeros(1, dtype=np.float32)


_CACHE: dict[str, np.ndarray] = {}


def sound(name: str) -> np.ndarray:
    if name not in _CACHE:
        _CACHE[name] = _make(name).astype(np.float32)
    return _CACHE[name]


def track(cues: list[tuple[float, str]], total: float) -> np.ndarray:
    """(시각, 소리 이름) 목록으로 영상 길이만큼의 효과음 소리줄(모노)을 만든다."""
    out = np.zeros(int(total * SR) + SR, dtype=np.float32)
    for at, name in cues:
        if name not in NAMES or at < 0 or at >= total:
            continue
        s = sound(name)
        i = int(at * SR)
        j = min(len(out), i + len(s))
        out[i:j] += s[: j - i]
    return np.clip(np.nan_to_num(out[: int(total * SR)]), -1, 1)


# ---------------------------------------------------------------------- 소리 파일
def write_stereo(path: Path, x: np.ndarray) -> Path:
    """float(-1~1) 소리를 44.1kHz 16bit wav 로 쓴다. x 는 (n,) 모노 또는 (n, 2) 스테레오."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if x.ndim == 1:
        x = np.stack([x, x], axis=1)
    pcm = (np.clip(np.nan_to_num(x), -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return path


def decode(path: Path, seconds: float | None = None) -> np.ndarray:
    """곡 파일을 (n, 2) float 로 읽는다(ffmpeg)."""
    cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(path)]
    if seconds:
        cmd += ["-t", f"{seconds:.2f}"]
    cmd += ["-f", "f32le", "-ac", "2", "-ar", str(SR), "-"]
    proc = subprocess.run(cmd, capture_output=True, **media.no_window())
    if proc.returncode != 0:
        raise RuntimeError("배경음악을 읽지 못했어요: " + proc.stderr.decode("utf-8", "replace")[:300])
    return np.frombuffer(proc.stdout, dtype="<f4").reshape(-1, 2).copy()


# ---------------------------------------------------------------------- 직접 만든 반주
NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
PRESETS: dict[str, dict[str, Any]] = {
    # 분위기: 빠르기, 화음 진행(근음, 단조 여부), 드럼 세기
    "bright": {"bpm": 104, "chords": [("C", 0), ("G", 0), ("A", 1), ("F", 0)], "drums": 1.0, "pluck": 1.0},
    "calm": {"bpm": 84, "chords": [("A", 1), ("F", 0), ("C", 0), ("G", 0)], "drums": 0.45, "pluck": 0.8},
    "tense": {"bpm": 116, "chords": [("D", 1), ("D", 1), ("A#", 0), ("A", 0)], "drums": 0.9, "pluck": 0.6},
    "warm": {"bpm": 92, "chords": [("F", 0), ("C", 0), ("D", 1), ("A#", 0)], "drums": 0.6, "pluck": 0.9},
}
PRESETS["dramatic"] = {**PRESETS["tense"], "bpm": 96, "drums": 0.7}


def _freq(semi_from_a4: float) -> float:
    return 440.0 * 2 ** (semi_from_a4 / 12)


def _chord_notes(root: str, minor: int, octave: int = 4) -> list[float]:
    base = NOTE[root] - 9 + 12 * (octave - 4)           # A4 기준 반음 수
    third = 3 if minor else 4
    return [_freq(base), _freq(base + third), _freq(base + 7)]


def _tone(f: float, sec: float, decay: float, bright: float = 0.3) -> np.ndarray:
    t = _t(sec)
    y = np.sin(2 * np.pi * f * t) + bright * np.sin(4 * np.pi * f * t) + bright * 0.4 * np.sin(6 * np.pi * f * t)
    return (y * np.exp(-t * decay)).astype(np.float32)


def backing(seconds: float, mood: str = "calm", seed: int = 0) -> np.ndarray:
    """분위기에 맞는 잔잔한 반주(모노)를 만든다. 노래나 남의 곡이 아니다."""
    pr = PRESETS.get(mood, PRESETS["calm"])
    beat = 60.0 / pr["bpm"]
    bar = beat * 4
    n = int((seconds + 1) * SR)
    out = np.zeros(n + SR * 2, dtype=np.float32)
    rng = np.random.default_rng(seed)
    chords = pr["chords"]
    k = 0
    t0 = 0.0
    kick = (_sweep(120, 42, 0.18) * np.exp(-_t(0.18) * 18)).astype(np.float32)
    hat_src = _noise(int(0.04 * SR), 9) - _lowpass(_noise(int(0.04 * SR), 9), 0.4)
    hat = hat_src * np.exp(-_t(0.04) * 90)
    while t0 < seconds + bar:
        root, minor = chords[k % len(chords)]
        notes = _chord_notes(root, minor, 4)
        i0 = int(t0 * SR)
        # 깔리는 화음(천천히 커졌다 작아진다)
        pad_len = int(bar * SR)
        for f in notes:
            p = _tone(f, bar, 0.35, 0.18) * 0.05
            p *= _env(len(p), 0.25, 0.3)
            out[i0:i0 + len(p)] += p[: len(out) - i0]
        # 베이스(1·3박)
        bass_f = _chord_notes(root, minor, 2)[0]
        for b in (0, 2):
            s = _tone(bass_f, beat * 1.6, 2.2, 0.1) * 0.12
            j = i0 + int(b * beat * SR)
            out[j:j + len(s)] += s[: max(0, len(out) - j)]
        # 퉁기는 소리(8분음표로 화음을 오르내린다)
        arp = notes + [notes[0] * 2]
        for e in range(8):
            if rng.random() < 0.15:
                continue
            f = arp[(e if e < 4 else 7 - e) % len(arp)] * 2
            s = _tone(f, 0.35, 9.0, 0.25) * 0.045 * pr["pluck"]
            j = i0 + int(e * beat / 2 * SR)
            out[j:j + len(s)] += s[: max(0, len(out) - j)]
        # 드럼(부드럽게)
        if pr["drums"] > 0:
            for b in range(4):
                j = i0 + int(b * beat * SR)
                if b in (0, 2):
                    out[j:j + len(kick)] += kick[: max(0, len(out) - j)] * 0.22 * pr["drums"]
                jh = i0 + int((b + 0.5) * beat * SR)
                out[jh:jh + len(hat)] += hat[: max(0, len(out) - jh)] * 0.06 * pr["drums"]
        del pad_len
        t0 += bar
        k += 1
    return out[: int(seconds * SR)]


# ---------------------------------------------------------------------- 곡 창고
def library(bgm_dir: Path | None) -> list[dict[str, Any]]:
    """써도 되는 배경음악 목록(파일이 실제로 있는 것만). library.json 이 없으면 파일 이름만으로."""
    if not bgm_dir or not bgm_dir.exists():
        return []
    files = {p.name: p for p in bgm_dir.iterdir() if p.suffix.lower() in AUDIO_EXT}
    meta: list[dict[str, Any]] = []
    lib = bgm_dir / "library.json"
    if lib.exists():
        try:
            raw = json.loads(lib.read_text(encoding="utf-8"))
            meta = [m for m in raw if isinstance(m, dict)] if isinstance(raw, list) else []
        except (OSError, ValueError):
            meta = []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in meta:
        name = str(m.get("file") or "")
        if name in files and name not in seen:
            seen.add(name)
            out.append({**m, "path": files[name], "mood": m.get("mood") if m.get("mood") in MOODS else "calm"})
    for name, p in sorted(files.items()):
        if name not in seen:                     # 정보 없이 넣어 둔 곡은 잔잔한 곡으로 본다
            out.append({"file": name, "title": p.stem, "mood": "calm", "energy": 1, "source": "직접 넣은 곡",
                        "license": "", "credit": "", "path": p})
    return out


def pick(bgm_dir: Path | None, mood: str, key: str, avoid: list[str] | None = None) -> dict[str, Any] | None:
    """분위기가 맞는 곡 가운데 하나를 고른다(같은 영상은 늘 같은 곡, 최근에 쓴 곡은 피한다)."""
    songs = library(bgm_dir)
    if not songs:
        return None
    near = {"dramatic": ["dramatic", "tense"], "tense": ["tense", "dramatic"], "bright": ["bright", "warm"],
            "warm": ["warm", "bright", "calm"], "calm": ["calm", "warm"]}.get(mood, [mood])
    for want in near:
        cands = [s for s in songs if s["mood"] == want]
        fresh = [s for s in cands if s["file"] not in (avoid or [])]
        pool = fresh or cands
        if pool:
            idx = int(hashlib.md5(key.encode()).hexdigest(), 16) % len(pool)
            return pool[idx]
    return None


def _lively_start(x: np.ndarray, win: float = 0.5, max_skip: float = 20.0) -> int:
    """곡이 제 소리로 차기 시작하는 곳(샘플 번호). 앞부분이 조용하면 건너뛴다(최대 20초)."""
    w = int(win * SR)
    n = min(len(x) // w, int(60 / win))
    if n < 4:
        return 0
    rms = np.sqrt(np.mean(np.square(x[: n * w].reshape(n, w, -1)), axis=(1, 2)))
    target = 0.6 * float(np.median(rms))
    for i, v in enumerate(rms):
        if v >= target:
            return int(max(0, i * w - 0.2 * SR)) if i * win <= max_skip else 0
    return 0


def find_song(bgm_dir: Path | None, file: str) -> dict[str, Any] | None:
    """곡 목록에서 파일 이름(또는 곡 제목)이 같은 곡(0.7.3 대표님이 고른 곡)."""
    name = str(file or "").strip()
    if not name:
        return None
    songs = library(bgm_dir)
    hit = next((s for s in songs if s["file"] == name), None)
    if hit is None:
        low = name.lower()
        hit = next((s for s in songs if str(s.get("title") or "").lower() == low), None)
    return hit


def music_bed(total: float, mood: str, key: str, bgm_dir: Path | None, drops: list[float],
              level_db: float = -22.0, avoid: list[str] | None = None, prefer: str = "") -> tuple[np.ndarray, dict[str, Any]]:
    """영상 길이만큼의 배경음악(스테레오)과 그 곡 정보.

    곡은 소리 크기를 맞추고(level_db), 처음과 끝은 부드럽게, 반전 시각(drops)에는 잠깐 멈췄다 다시 나온다.
    목소리가 나올 때 줄이는 일은 마지막 합치기(ffmpeg)에서 한다.
    prefer(0.7.3): 대표님이 고른 곡 파일. 목록에 있으면 분위기와 상관없이 그 곡을 쓴다.
    """
    song = (find_song(bgm_dir, prefer) if prefer else None) or pick(bgm_dir, mood, key, avoid)
    info: dict[str, Any] = {"mood": mood}
    x: np.ndarray | None = None
    if song:
        try:
            x = decode(song["path"], seconds=min(total + 60, 600))
            x = x[_lively_start(x):]                  # 조용한 앞부분(인트로)은 건너뛰고 소리가 차는 곳부터
            info.update(file=song["file"], title=song.get("title") or song["file"], source=song.get("source", ""),
                        credit=song.get("credit", ""))
        except Exception as e:                   # 곡을 못 읽으면 직접 만든 반주로
            info["error"] = str(e)[:200]
            x = None
    if x is None or len(x) < SR:
        mono = backing(total + 1, mood, seed=int(hashlib.md5(key.encode()).hexdigest()[:6], 16))
        x = np.stack([mono, mono], axis=1)
        info.setdefault("title", "기본 반주(프로그램이 만든 소리)")
        info["made"] = True
    n = int(total * SR)
    if len(x) < n:                                # 짧은 곡은 끝과 처음을 겹치며 이어 붙인다(최대 1초)
        fade = max(1, min(SR, len(x) // 4))
        w = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
        out = x.copy()
        while len(out) < n:                       # 한 번에 (곡 길이 - 겹침)만큼 늘어난다
            tail = out[-fade:] * (1 - w) + x[:fade] * w
            out = np.concatenate([out[:-fade], tail, x[fade:]])
        x = out
    x = x[:n].astype(np.float32)
    rms = float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0
    if rms > 1e-5:
        x *= (10 ** (level_db / 20)) / rms
    env = np.ones(n, dtype=np.float32)
    a = min(n, int(0.4 * SR))
    env[:a] = np.linspace(0, 1, a, dtype=np.float32)
    r = min(n, int(1.2 * SR))
    env[n - r:] *= np.linspace(1, 0, r, dtype=np.float32)
    for d in drops:                               # 반전: 0.15초 앞에서 줄였다가 0.9초 뒤 다시
        i0, i1 = int(max(0, d - 0.15) * SR), int(min(total, d + 0.9) * SR)
        if i1 - i0 < int(0.2 * SR):
            continue
        ramp = int(0.08 * SR)
        seg = np.full(i1 - i0, 0.12, dtype=np.float32)
        seg[:ramp] = np.linspace(1, 0.12, ramp, dtype=np.float32)
        seg[-ramp:] = np.linspace(0.12, 1, ramp, dtype=np.float32)
        env[i0:i1] *= seg
    x *= env[:, None]
    return np.clip(x, -1, 1), info
