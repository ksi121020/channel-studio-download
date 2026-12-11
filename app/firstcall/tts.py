"""문장을 음성 파일로 만든다.

silent     : 소리 없음(화면 테스트용). 글자 수로 길이를 잡는다.
windows    : 윈도우 기본 음성(System.Speech). 무료, 설치 필요 없음.
typecast   : 타입캐스트 API (POST https://api.typecast.ai/v1/text-to-speech)
elevenlabs : 일레븐랩스 API (POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}), 기본 모델 eleven_v4
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import requests

from . import media
from .script import plain

SECONDS_PER_CHAR = 0.135   # 한국어 내레이션 대략 1초에 7~8자
DEFAULT_ELEVEN_MODEL = "eleven_v4"   # 0.5.0: 가장 사람 같은 모델을 기본으로(설정에서 바꿀 수 있다)
STORY_CHUNK_CHARS = 2500   # 0.6.2: 한 번에 이어 읽는 글자 수(넘으면 장면 사이에서 나눠 고르게 몇 번에 읽는다)
STORY_FADE = 0.004         # 장면을 자른 자리 앞뒤를 0.004초 부드럽게(뚝 소리 없게)


class TTSError(RuntimeError):
    pass


def clean(text: str) -> str:
    t = plain(text).replace("\n", " ").strip()
    # 화면용 기호를 읽기 좋게
    return t.replace("→", " ").replace("·", ", ").replace("~", "에서 ")


def story_chunks(texts: list[str], limit: int = STORY_CHUNK_CHARS) -> list[list[int]]:
    """0.6.2: 이어 읽을 묶음(장면 번호 목록). 장면 중간에서는 자르지 않고, 묶음 글자 수가 limit 를 넘지 않게
    고르게 나눈다(2,600자를 2,500 + 100 이 아니라 1,300 + 1,300 으로)."""
    sizes = [len(t) + 1 for t in texts]
    total = sum(sizes)
    if not texts:
        return []
    k = max(1, -(-total // max(200, int(limit))))
    target = total / k
    out: list[list[int]] = []
    cur: list[int] = []
    size = 0
    for i, n in enumerate(sizes):
        if cur and (size + n > limit or (size >= target and len(out) < k - 1)):
            out.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += n
    if cur:
        out.append(cur)
    return out


def char_index_map(text: str, chars: list[str]) -> list[int | None]:
    """보낸 글(text)의 글자마다 일레븐랩스가 돌려준 글자 목록(chars)에서 몇 번째인지(못 맞추면 None)."""
    import difflib

    spoken_pos: list[int] = []                 # 말한 글을 한 글자씩 펼쳤을 때 각 글자가 chars 의 몇 번째인지
    for ci, c in enumerate(chars):
        spoken_pos.extend([ci] * max(1, len(str(c))))
    spoken = "".join(str(c) if len(str(c)) else " " for c in chars)
    if spoken == text:
        return [spoken_pos[i] for i in range(len(text))]
    out: list[int | None] = [None] * len(text)
    sm = difflib.SequenceMatcher(None, text, spoken, autojunk=False)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            out[blk.a + k] = spoken_pos[blk.b + k]
    return out


def pause_cuts(x: Any, sr: int, weights: list[int], min_pause: float = 0.12) -> list[float] | None:
    """글자 시각이 없을 때: 말이 쉬는 곳(조용한 구간)에서 장면 경계를 고른다. 장면 글자 수 비율로 짐작한 자리에
    가장 가까운 쉼의 가운데를 고른다. 돌려주는 값: 장면 경계 초 목록(len(weights)-1개) / 못 찾으면 None."""
    import numpy as np

    n_sc = len(weights)
    if n_sc <= 1:
        return []
    win = max(1, int(0.01 * sr))
    n = len(x) // win
    if n < 10:
        return None
    blocks = np.asarray(x[:n * win], dtype=np.float64).reshape(n, win)
    level = 20 * np.log10(np.maximum(np.sqrt(np.mean(blocks ** 2, axis=1)), 0.5) / 32768.0)
    floor, peak = float(np.percentile(level, 5)), float(level.max())
    quiet = level < max(floor + 8.0, peak - 40.0)
    pauses: list[float] = []
    i = 0
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            if (j - i) * 0.01 >= min_pause and i > 0 and j < n:
                pauses.append((i + j) / 2 * 0.01)
            i = j
        else:
            i += 1
    if len(pauses) < n_sc - 1:
        return None
    dur = n * 0.01
    tot = float(sum(max(1, w) for w in weights))
    cuts: list[float] = []
    acc = 0.0
    used = -1
    for k in range(n_sc - 1):
        acc += max(1, weights[k])
        want = dur * acc / tot
        left = n_sc - 1 - k - 1                  # 뒤 경계를 위해 남겨 둘 쉼 수
        cand = [q for q in range(used + 1, len(pauses) - left)]
        if not cand:
            return None
        q = min(cand, key=lambda c: abs(pauses[c] - want))
        cuts.append(pauses[q])
        used = q
    return cuts


class Voice:
    def __init__(self, cfg: dict[str, Any], post: Callable[..., requests.Response] | None = None):
        self.cfg = cfg.get("voice", {})
        self.provider = self.cfg.get("provider", "silent")
        self._post = post or requests.post

    def synth(self, text: str, out_wav: Path, speed: float = 1.0) -> Path:
        """text → 44.1kHz 모노 wav. 앞뒤 무음은 다듬는다. speed: 1.2 면 1.2배 빠르게(받은 원본은 그대로 둔다)."""
        from .voices import speech_text

        model = str(self.cfg.get("elevenlabs_model") or DEFAULT_ELEVEN_MODEL)
        text = speech_text(clean(text), self.provider, model)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        raw = out_wav.with_suffix(".raw" + (".mp3" if self.provider == "elevenlabs" else ".wav"))
        if self.provider == "silent":
            secs = max(1.2, len(text) * SECONDS_PER_CHAR + 0.2) / max(0.5, float(speed or 1.0))
            return media.write_wav(out_wav, media.silence(secs))
        if self.provider == "windows":
            self._windows(text, raw)
        elif self.provider == "typecast":
            self._typecast(text, raw)
        elif self.provider == "elevenlabs":
            self._elevenlabs(text, raw)
        else:
            raise TTSError(f"모르는 음성 방식이에요: {self.provider}")
        info: dict[str, Any] = {}
        media.to_wav(raw, out_wav, speed, info=info)
        self._write_words(raw, out_wav, info)
        # 0.5.1: 받은 원본은 지우지 않고 남긴다(다듬는 방법을 고치거나 같은 대사를 다시 쓸 때 다시 사지 않게)
        try:
            raw.with_suffix(".json").write_text(json.dumps({"key": self.key(text)}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        return out_wav

    def key(self, text: str) -> str:
        """같은 목소리·모델·설정으로 같은 대사를 읽었는지 알아보는 열쇠(원본을 다시 쓸 수 있는지 볼 때)."""
        from .voices import eleven_settings

        model = str(self.cfg.get("elevenlabs_model") or DEFAULT_ELEVEN_MODEL)
        parts = [self.provider, str(self.cfg.get("elevenlabs_voice_id") or ""), model, json.dumps(eleven_settings(model), sort_keys=True),
                 str(self.cfg.get("typecast_voice_id") or ""), str(self.cfg.get("typecast_tempo") or ""), text]
        return hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()

    @property
    def paid(self) -> bool:
        """읽힐 때마다 사용료(크레딧)가 드는 목소리인지."""
        return self.provider in ("elevenlabs", "typecast")

    def _raw_for(self, text: str, out_wav: Path) -> Path | None:
        """같은 대사를 지금 목소리 설정으로 받아 둔 원본 파일(없거나 설정이 다르면 None)."""
        from .voices import speech_text

        if self.provider == "silent":
            return None
        model = str(self.cfg.get("elevenlabs_model") or DEFAULT_ELEVEN_MODEL)
        said = speech_text(clean(text), self.provider, model)
        raw = out_wav.with_suffix(".raw" + (".mp3" if self.provider == "elevenlabs" else ".wav"))
        meta = raw.with_suffix(".json")
        try:
            if raw.exists() and meta.exists() and json.loads(meta.read_text(encoding="utf-8")).get("key") == self.key(said):
                return raw
        except (OSError, ValueError):
            pass
        return None

    def can_reuse(self, text: str, out_wav: Path) -> bool:
        return self._raw_for(text, out_wav) is not None

    def reuse(self, text: str, out_wav: Path, speed: float = 1.0) -> bool:
        """같은 대사를 같은 목소리로 이미 받아 둔 원본이 있으면, 일레븐랩스를 부르지 않고 그 원본을 다시 다듬어 쓴다.

        빠르기(speed)는 원본을 다듬을 때 바꾸므로, 빠르기만 바꿀 때는 크레딧이 들지 않는다."""
        raw = self._raw_for(text, out_wav)
        if raw is None:
            return False
        try:
            info: dict[str, Any] = {}
            media.to_wav(raw, out_wav, speed, info=info)
            self._write_words(raw, out_wav, info)
            return True
        except (OSError, ValueError, RuntimeError):
            return False

    # ---------------------------------------------------------------- 이어 읽기(0.6.2)
    @property
    def can_story(self) -> bool:
        """대본 전체를 한 번에 이어 읽고 장면마다 자를 수 있는지(글자 시각을 주는 일레븐랩스. 설정 voice.continuous: false 면 끈다)."""
        return self.provider == "elevenlabs" and self.cfg.get("continuous", True) is not False

    def story(self, texts: list[str], work: Path, speed: float = 1.0, redo: list[int] | None = None,
              fresh: bool = False, progress: Callable[[float, str], None] | None = None) -> dict[str, Any] | None:
        """0.6.2: 대본 전체를 한 번에(아주 길면 장면 사이에서 나눠 몇 번에) 이어 읽고, 글자마다 소리 난 시각으로
        장면마다 잘라 voice_XX.wav(와 voice_XX.words.json)를 만든다.

        장면마다 따로 읽히면 문장마다 목소리 높낮이·빠르기가 달라지고 문장 끝마다 끊겨 AI처럼 들린다(2026-12-07 대표님).
        한 번에 읽은 소리를 문장 사이 쉼의 가운데에서 자르므로, 이어 붙이면 읽은 그대로다.
        - 받아 둔 원본(같은 글·같은 목소리 설정)이 있으면 다시 읽지 않는다(빠르기만 바꿀 때는 크레딧이 들지 않는다).
        - 말을 고친 장면이 있으면 그 장면이 든 묶음을 통째로 새로 읽는다(한 줄만 따로 읽으면 그 줄만 목소리가 달라진다).
        - redo: 꼭 새로 읽을 장면 번호(그 장면이 든 묶음을 통째로). fresh: 모두 새로 읽기.
        돌려주는 값: {"clips", "ends"(묶음이 끝나는 장면 번호), "chars"(새로 읽은 글자 수), "groups", "kept"} / 못 하면 None.
        """
        import numpy as np

        from .voices import speech_text

        model = str(self.cfg.get("elevenlabs_model") or DEFAULT_ELEVEN_MODEL)
        said = [speech_text(clean(t), self.provider, model) for t in texts]
        work.mkdir(parents=True, exist_ok=True)
        limit = int(self.cfg.get("story_chars") or STORY_CHUNK_CHARS)
        groups = story_chunks(said, limit)
        clips = [work / f"voice_{i:02d}.wav" for i in range(len(texts))]
        sr = media.SAMPLE_RATE
        made = kept = 0
        ends: list[int] = []
        redo_set = set(redo or [])
        for k, idx in enumerate(groups):
            if k < len(groups) - 1:
                ends.append(idx[-1])
            spoken = [i for i in idx if said[i]]
            for i in idx:
                if not said[i]:                   # 말이 없는 장면은 짧은 쉼
                    media.write_wav(clips[i], media.silence(0.3))
                    _unlink(clips[i].with_suffix(".words.json"))
            if not spoken:
                continue
            text = " ".join(said[i] for i in spoken)
            raw = work / f"voice_story_{k:02d}.raw.mp3"
            meta, align_f = raw.with_suffix(".json"), raw.with_suffix(".align.json")
            need = fresh or bool(redo_set & set(idx))
            if not need:
                try:
                    need = not (raw.exists() and json.loads(meta.read_text(encoding="utf-8")).get("key") == self.key(text))
                except (OSError, ValueError):
                    need = True
            if need:
                if progress:
                    progress(k / len(groups), f"대본을 한 번에 이어서 읽는 중이에요({len(text):,}자"
                             + (f", {k + 1}/{len(groups)}번째" if len(groups) > 1 else "") + ")")
                _unlink(meta)
                self._elevenlabs(text, raw)
                meta.write_text(json.dumps({"key": self.key(text)}, ensure_ascii=False), encoding="utf-8")
                made += len(text)
            else:
                kept += 1
            whole = work / f"voice_story_{k:02d}.wav"
            info: dict[str, Any] = {}
            media.to_wav(raw, whole, speed, info=info)
            sp, off = float(info.get("speed") or 1.0) or 1.0, float(info.get("offset") or 0.0)
            x = media.read_wav(whole)
            dur = len(x) / sr
            try:
                al = json.loads(align_f.read_text(encoding="utf-8")) if align_f.exists() else None
            except (OSError, ValueError):
                al = None
            parts = self._story_parts(text, [said[i] for i in spoken], al, sp, off, x, sr)
            if parts is None:
                return None
            cuts, words = parts
            bounds = [0.0] + cuts + [dur]
            for j, i in enumerate(spoken):
                a, b = int(round(bounds[j] * sr)), int(round(bounds[j + 1] * sr))
                seg = np.array(x[a:max(a + 1, b)], dtype=np.float64)
                f = min(len(seg) // 2, int(STORY_FADE * sr))
                if f > 0:
                    ramp = np.linspace(0.0, 1.0, f)
                    seg[:f] *= ramp
                    seg[-f:] *= ramp[::-1]
                media.write_wav(clips[i], np.clip(seg, -32768, 32767).astype(np.int16))
                wf = clips[i].with_suffix(".words.json")
                if words is not None and words[j]:
                    ch, t, e = words[j]
                    wf.write_text(json.dumps({"chars": ch, "t": [round(max(0.0, v - bounds[j]), 3) for v in t],
                                              "e": [round(max(0.0, v - bounds[j]), 3) for v in e]}, ensure_ascii=False),
                                  encoding="utf-8")
                else:
                    _unlink(wf)
            _unlink(whole)
        return {"clips": clips, "ends": ends, "chars": made, "groups": len(groups), "kept": kept}

    @staticmethod
    def _story_parts(text: str, lines: list[str], al: dict[str, Any] | None, sp: float, off: float,
                     x: Any, sr: int) -> tuple[list[float], list[Any] | None] | None:
        """이어 읽은 소리를 장면마다 자를 자리(초)와 장면별 글자 시각. 글자 시각이 있으면 그걸로, 없으면 쉼으로 고른다."""
        dur = len(x) / sr
        ranges, pos = [], 0
        for ln in lines:
            ranges.append((pos, pos + len(ln)))
            pos += len(ln) + 1
        if al and al.get("chars") and len(al.get("t") or []) == len(al["chars"]):
            chars = [str(c) for c in al["chars"]]
            ts = [float(v) / sp - off for v in al["t"]]
            es = [float(v) / sp - off for v in (al.get("e") or al["t"])]
            mp = char_index_map(text, chars)
            spans: list[tuple[float, float, int, int]] = []
            for a, b in ranges:
                got = [mp[q] for q in range(a, b) if mp[q] is not None and not text[q].isspace()]
                if not got:
                    spans = []
                    break
                ia, ib = min(got), max(got)
                spans.append((ts[ia], es[ib], ia, ib))
            ok = bool(spans) and all(spans[j + 1][0] >= spans[j][0] for j in range(len(spans) - 1))
            if ok:
                cuts: list[float] = []
                for j in range(len(spans) - 1):
                    end, nxt = spans[j][1], spans[j + 1][0]
                    c = (end + nxt) / 2 if nxt > end else nxt
                    c = min(max(c, (cuts[-1] if cuts else 0.0) + 0.05), dur - 0.05)
                    cuts.append(c)
                words = [(chars[ia:ib + 1], ts[ia:ib + 1], es[ia:ib + 1]) for _, _, ia, ib in spans]
                return cuts, words
        cuts2 = pause_cuts(x, sr, [len(ln.replace(" ", "")) for ln in lines])
        if cuts2 is None:
            return None
        return cuts2, None

    # ---------------------------------------------------------------- 낱말 시각(자막을 말에 맞추기, 2026-12-06)
    @staticmethod
    def _write_words(raw: Path, out_wav: Path, info: dict[str, Any]) -> None:
        """받아 둔 글자 시각(raw.align.json)을 다듬은 소리 기준으로 바꿔 voice_XX.words.json 에 남긴다. 없으면 지운다."""
        words = out_wav.with_suffix(".words.json")
        align = raw.with_suffix(".align.json")
        try:
            a = json.loads(align.read_text(encoding="utf-8")) if align.exists() else None
        except (OSError, ValueError):
            a = None
        if not a or not a.get("chars"):
            try:
                words.unlink()
            except OSError:
                pass
            return
        sp = float(info.get("speed") or 1.0) or 1.0
        off = float(info.get("offset") or 0.0)

        def conv(xs: list[Any]) -> list[float]:
            return [round(max(0.0, float(x) / sp - off), 3) for x in xs]
        try:
            words.write_text(json.dumps({"chars": a["chars"], "t": conv(a["t"]), "e": conv(a.get("e") or a["t"])},
                                        ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    # ---------------------------------------------------------------- 윈도우 음성
    PS_SCRIPT = r"""
param([string]$TextFile, [string]$OutFile, [string]$Voice, [int]$Rate)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  if ($Voice) { $s.SelectVoice($Voice) }
  else {
    $ko = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'ko-KR' } | Select-Object -First 1
    if (-not $ko) { Write-Error 'NO_KOREAN_VOICE'; exit 3 }
    $s.SelectVoice($ko.VoiceInfo.Name)
  }
  $s.Rate = $Rate
  $text = [System.IO.File]::ReadAllText($TextFile, [System.Text.Encoding]::UTF8)
  $s.SetOutputToWaveFile($OutFile)
  $s.Speak($text)
} finally { $s.Dispose() }
"""

    def _windows(self, text: str, raw: Path) -> None:
        if os.name != "nt":
            raise TTSError("윈도우 음성은 윈도우 PC에서만 쓸 수 있어요.")
        with tempfile.TemporaryDirectory() as td:
            ps1 = Path(td) / "speak.ps1"
            ps1.write_text(self.PS_SCRIPT, encoding="utf-8-sig")
            txt = Path(td) / "text.txt"
            txt.write_text(text, encoding="utf-8")
            cmd = [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
                "-TextFile", str(txt), "-OutFile", str(raw),
                "-Rate", str(int(self.cfg.get("windows_rate", 1))),
            ]
            if self.cfg.get("windows_voice"):
                # 빈 값을 넘기면 PowerShell 5.1 이 인자를 건너뛰는 경우가 있어 값이 있을 때만 넘긴다
                cmd += ["-Voice", str(self.cfg["windows_voice"])]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  **media.no_window())
            if proc.returncode != 0 or not raw.exists():
                if "NO_KOREAN_VOICE" in proc.stderr:
                    raise TTSError("윈도우에 한국어 음성이 없어요. 설정 > 시간 및 언어 > 음성에서 한국어 음성을 추가해 주세요.")
                raise TTSError(f"윈도우 음성 실패: {proc.stderr.strip()[:300]}")

    # ---------------------------------------------------------------- 타입캐스트
    def _typecast(self, text: str, raw: Path) -> None:
        key = os.environ.get("TYPECAST_API_KEY", "").strip()
        voice_id = self.cfg.get("typecast_voice_id", "")
        if not key or not voice_id:
            raise TTSError("타입캐스트 키나 목소리 ID가 없어요.")
        model = self.cfg.get("typecast_model", "ssfm-v30")
        body: dict[str, Any] = {
            "voice_id": voice_id,
            "text": text,
            "model": model,
            "language": "kor",
            "output": {"audio_format": "wav", "audio_tempo": float(self.cfg.get("typecast_tempo", 1.0))},
        }
        if model in ("ssfm-v30", "ssfm-v31"):
            body["prompt"] = {"emotion_type": "preset", "emotion_preset": "normal", "emotion_intensity": 1.0}
        self._download(
            "https://api.typecast.ai/v1/text-to-speech",
            {"X-API-KEY": key, "Content-Type": "application/json"},
            body, raw,
        )

    # ---------------------------------------------------------------- 일레븐랩스
    def _elevenlabs(self, text: str, raw: Path) -> None:
        from .voices import eleven_settings

        model = str(self.cfg.get("elevenlabs_model") or DEFAULT_ELEVEN_MODEL)
        key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
        voice_id = self.cfg.get("elevenlabs_voice_id", "")
        if not key or not voice_id:
            raise TTSError("일레븐랩스 키나 목소리 ID가 없어요.")
        try:
            raw.with_suffix(".align.json").unlink()
        except OSError:
            pass
        # 글자마다 소리 난 시각까지 같이 받는다(자막을 말에 맞추려고). 안 되면 예전처럼 소리만 받는다.
        if self._elevenlabs_ts(text, raw, key, voice_id, model, eleven_settings(model)):
            return
        self._download(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_128",
            {"xi-api-key": key, "Content-Type": "application/json"},
            {"text": text, "model_id": model, "voice_settings": eleven_settings(model)},
            raw,
        )

    def _elevenlabs_ts(self, text: str, raw: Path, key: str, voice_id: str, model: str, settings: dict) -> bool:
        """시각 정보가 붙은 음성 받기. 받았으면 True(소리는 raw, 글자 시각은 raw.align.json)."""
        import base64
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps?output_format=mp3_44100_128"
        body = {"text": text, "model_id": model, "voice_settings": settings}
        delay = 3.0
        for attempt in range(3):
            try:
                r = self._post(url, headers={"xi-api-key": key, "Content-Type": "application/json"}, json=body, timeout=120)
            except requests.RequestException:
                r = None
            if r is not None and r.status_code == 200:
                try:
                    d = r.json()
                except Exception:
                    d = None
                if not (isinstance(d, dict) and d.get("audio_base64")):
                    content = getattr(r, "content", b"") or b""
                    if content and not content.lstrip().startswith(b"{"):
                        raw.write_bytes(content)     # 시각 없이 소리만 왔으면 그 소리를 쓴다(두 번 사지 않게)
                        return True
                    return False
                try:
                    audio = base64.b64decode(d.get("audio_base64") or "")
                except (ValueError, TypeError):
                    return False
                al = d.get("alignment") or d.get("normalized_alignment") or {}
                if not audio:
                    return False
                raw.write_bytes(audio)
                chars = list(al.get("characters") or [])
                ts = list(al.get("character_start_times_seconds") or [])
                te = list(al.get("character_end_times_seconds") or [])
                if chars and len(chars) == len(ts):
                    raw.with_suffix(".align.json").write_text(
                        json.dumps({"chars": chars, "t": ts, "e": te or ts}, ensure_ascii=False), encoding="utf-8")
                return True
            if r is not None and r.status_code not in (429, 500, 502, 503, 504):
                return False
            if attempt < 2:
                time.sleep(delay)
                delay *= 2
        return False

    def _download(self, url: str, headers: dict, body: dict, raw: Path, retries: int = 3) -> None:
        delay = 3.0
        last = ""
        for attempt in range(retries + 1):
            try:
                r = self._post(url, headers=headers, json=body, timeout=120)
            except requests.RequestException as e:
                last = str(e)
            else:
                if r.status_code == 200 and r.content:
                    raw.write_bytes(r.content)
                    return
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                if r.status_code not in (429, 500, 502, 503, 504):
                    break
            if attempt < retries:
                time.sleep(delay)
                delay *= 2
        raise TTSError(f"음성 만들기 실패: {last}")


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass
