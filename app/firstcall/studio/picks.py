"""0.7.3 고르기: 대화창에서 '이렇게 해 줘'라고 하면 후보를 3개 안팎 실제로 만들어 보여 주고(듣기·보기),
대표님이 고르면 그때 그걸로 영상을 다시 만든다.

2026-12-11 대표님: "목소리 어떻게 바꿔 줘 하면 3개 정도 추천할 거 뽑은 다음에 그 페이지로 옮겨서 듣게 하고 선택하게 하면
그걸로 영상 만들면 되잖아. 배경음악도 목소리도 전부 다."

고르기 하나(pick)는 영상 카드(p["picks"]) 또는 회의(m["picks"])에 남는다. 후보 소리·그림은 output/{번호}/pick/ 에 둔다.
  kind     voice(목소리) · music(배경음악 곡) · music_level·orig_level·sfx_level(소리 크기) · caption(자막 모양)
           · scene(한 장면의 화면) · thumb(썸네일: 0.7.8부터 새 후보를 실제로 짜고 그려서, 고를 때만 이 영상 썸네일을 바꾼다)
  status   making(만드는 중) → ready(고르기) → chosen(골랐다) / skipped(그대로 두기) / failed
  options  [{label, desc, file(소리)·image(그림), value}] · current: 지금 것(같은 모양으로 비교)
고르기가 다 되면 대화(편집실, 회의방에서 말했으면 회의방에도)에 '고르기' 단추가 달린 말이 붙고, 화면이 고르기 화면을 연다.
"""
from __future__ import annotations

import copy
import json
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any


from .. import look as LK
from .. import media, motion, render2, sfx
from .. import pitch as PT
from .. import thumbs as T
from ..director import WEB_TEMPLATES
from . import edits as E
from . import footclip as FC
from . import production as P
from . import thumbstyle as TS
from . import visual as V
from .jobs import Job
from .research import _S, _obj, _strs
from .state import APPROVED, READY, StudioError, now_iso

PICK_SUB = "pick"
PICK_KEEP = 16                     # 영상·회의마다 남기는 고르기 수
PICK_ID_RE = re.compile(r"^K\d{3,5}$")
KIND_KO = {"voice": "목소리", "music": "배경음악", "music_level": "배경음악 크기", "orig_level": "대표님 영상 원래 소리 크기",
           "sfx_level": "효과음 크기", "caption": "자막 모양", "scene": "장면 화면", "thumb": "썸네일"}
LISTEN = ("voice", "music", "music_level", "orig_level", "sfx_level")       # 듣고 고르는 것(나머지는 보고 고른다)
SAMPLE_CHARS = 110                 # 목소리 후보가 읽을 글자 수(대본 앞부분, 문장 단위)
PREVIEW_SECONDS = 18.0             # 음악·소리 크기 미리 듣기 길이
VOICE_TRY = 8                      # 목소리 후보를 몇 개까지 견줘 보는지(미리듣기 소리로 높낮이를 잰다)
THUMB_NEW = "지금과 다른 새 썸네일"   # 0.7.8: 바라는 점 없이 '썸네일 다른 거 만들어 봐'라고 했을 때의 바람
OWN_THUMB_SRC = ("회의 그림", "붙인 사진")   # 대표님이 넣은 썸네일(production.py 와 같은 기준): 새 후보로 바꿔도 남긴다
# 직접 찍은 영상(내 영상) 카드는 연출안이 없어(썸네일 = 영상 장면 2장) 새 후보를 짤 수 없다. 엉뚱한 까닭 대신 이렇게 알린다
FOOT_THUMB = "직접 찍은 영상(내 영상) 카드는 아직 썸네일 새 후보를 못 만들어요. 검수 칸의 썸네일 후보 가운데 골라 주세요"

VOICE_RANK_SCHEMA: dict[str, Any] = _obj({
    "picks": {"type": "array", "description": "바람에 맞는 목소리(가장 맞는 것부터, 최대 8개)",
              "items": _obj({"id": _S, "why": _S})},
    "pitch": {"type": "string", "enum": ["", "up", "down"],
              "description": "바람이 지금 목소리보다 높게 들려야 하면(더 젊게·어리게·가늘게·밝게) up, 낮게(더 성숙하게·중후하게·굵게) "
                             "down, 높낮이와 상관없으면 빈 글자"},
})
MUSIC_PICK_SCHEMA: dict[str, Any] = _obj({
    "picks": {"type": "array", "description": "바람에 맞는 곡 3개(가장 맞는 것부터)", "items": _obj({"file": _S, "why": _S})},
})
SCENE_PICK_SCHEMA: dict[str, Any] = _obj({
    "options": {"type": "array", "description": "이 장면 화면 후보 3개(서로 확실히 다르게)",
                "items": _obj({"visual": {"type": "string", "enum": ["image", "motion"]}, "motion": _S, "title": _S,
                               "items": _strs(), "number": _S, "image_prompt": _S, "why": _S})},
})


def _fetch(url: str, dst: Path, timeout: float = 20.0) -> bool:
    """미리듣기 소리 받기(크레딧이 들지 않는 공개 주소). 못 받으면 False."""
    if not re.match(r"^https://", url or ""):
        return False
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ChannelStudio/0.7.3"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(6 * 1024 * 1024)
        if len(data) < 2000:
            return False
        dst.write_bytes(data)
        return True
    except Exception:
        return False


def _to_mp3(src: Path, dst: Path, start: float = 0.0, dur: float = 0.0) -> Path:
    cmd = ["-y"]
    if start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    if dur > 0:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(src), "-vn", "-ac", "2", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "128k", str(dst)]
    media.run_ffmpeg(cmd)
    return dst


def _thumb_key(it: dict[str, Any]) -> str:
    """'다른 후보 보기'에서 다시 내지 말라고 연출 감독에게 알려 줄 썸네일 한 줄(글 · 디자인 · 바탕)."""
    text = " / ".join(x.strip() for x in str(it.get("text") or "").replace("*", "").splitlines() if x.strip())
    design = str(it.get("design") or "")
    bits = [f"글 '{text}'" if text else "", T.name_of(design) if design else "", str(it.get("src") or "")]
    return " · ".join(x for x in bits if x)[:160]


def _thumb_desc(it: dict[str, Any], why: bool = False) -> str:
    """고르기 화면에 보일 썸네일 설명(디자인 · 바탕 · 까닭)."""
    design = str(it.get("design") or "")
    bits = [T.name_of(design) if design else "", str(it.get("src") or ""), str(it.get("why") or "").strip() if why else ""]
    return " · ".join(x for x in bits if x)[:200]


def sample_line(script: dict[str, Any] | None) -> tuple[str, int]:
    """목소리 후보가 읽을 말: 대본 앞 장면들(문장 단위, 110자 안팎). 돌려주는 값: (말, 마지막 장면 번호)."""
    from ..script import plain

    out, last = "", -1
    for i, s in enumerate((script or {}).get("scenes") or []):
        say = plain(str(s.get("say") or "")).strip()
        if not say:
            continue
        if out and len(out) + len(say) > SAMPLE_CHARS:
            break
        out = (out + " " + say).strip()
        last = i
        if len(out) >= SAMPLE_CHARS * 0.6:
            break
    return out, last


class PickMixin:
    # ================================================================== 고르기 기록
    def _pick_holder(self, ref: str) -> dict[str, Any]:
        if ref.startswith("P"):
            p = self.state.project(ref)  # type: ignore[attr-defined]
            if not p:
                raise StudioError("영상 카드를 찾지 못했어요.")
            return p
        m = self.state.meeting(ref)  # type: ignore[attr-defined]
        if not m:
            raise StudioError("회의를 찾지 못했어요.")
        return m

    def _pick_save(self, ref: str, fn: Any) -> dict[str, Any]:
        if ref.startswith("P"):
            return self.state.update_project(ref, fn)  # type: ignore[attr-defined]
        return self.state.update_meeting(ref, fn)  # type: ignore[attr-defined]

    def pick_get(self, ref: str, pick_id: str) -> dict[str, Any]:
        h = self._pick_holder(ref)
        k = next((x for x in h.get("picks") or [] if x.get("id") == pick_id), None)
        if not k:
            raise StudioError("고르기를 찾지 못했어요. 대화창에서 다시 말씀해 주세요.")
        out = copy.deepcopy(k)
        out["ref"] = ref
        out["kind_ko"] = KIND_KO.get(k.get("kind", ""), "")
        out["listen"] = k.get("kind") in LISTEN
        if ref.startswith("P"):
            out["video_title"] = str((h.get("script") or {}).get("title") or h.get("title") or "")
        return out

    def _pick_put(self, ref: str, pick_id: str, **kw: Any) -> dict[str, Any]:
        def fn(h: dict[str, Any]) -> None:
            for x in h.get("picks") or []:
                if x.get("id") == pick_id:
                    x.update(kw)
                    break
        self._pick_save(ref, fn)
        return self.pick_get(ref, pick_id)

    def _pick_dir(self, ref: str) -> Path:
        d = self.paths.output / ref / PICK_SUB  # type: ignore[attr-defined]
        d.mkdir(parents=True, exist_ok=True)
        return d

    # ================================================================== 대화에 알리기
    def _chat_say(self, pid: str, text: str, **extra: Any) -> None:
        from .jarvis import CHAT_KEEP

        def put(q: dict[str, Any]) -> None:
            q.setdefault("chat", []).append({"role": "assistant", "text": text, "at": now_iso(), **extra})
            q["chat"] = q["chat"][-CHAT_KEEP:]
        try:
            self.state.update_project(pid, put)  # type: ignore[attr-defined]
        except StudioError:
            pass

    def _meeting_say_line(self, mid: str, text: str, **extra: Any) -> None:
        def put(m: dict[str, Any]) -> None:
            m.setdefault("messages", []).append({"role": "assistant", "text": text, "at": now_iso(), "from": "편집실",
                                                 **extra})
        try:
            self.state.update_meeting(mid, put)  # type: ignore[attr-defined]
        except StudioError:
            pass

    def _tell(self, ref: str, mid: str, text: str, **extra: Any) -> None:
        """고르기 소식을 말한 곳에: 영상이면 편집실 대화에, 회의방에서 말했으면 회의방에도."""
        if ref.startswith("P"):
            self._chat_say(ref, text, **extra)
        if mid and mid != ref:
            title = ""
            if ref.startswith("P"):
                p = self.state.project(ref) or {}  # type: ignore[attr-defined]
                title = str((p.get("script") or {}).get("title") or p.get("title") or "")[:40]
            self._meeting_say_line(mid, (f"[{title}] " if title else "") + text, **extra)
        elif ref.startswith("M"):
            self._meeting_say_line(ref, text, **extra)

    # ================================================================== 시작
    def pick_start(self, ref: str, kind: str, want: str = "", scene: int | None = None, direction: str = "",
                   aspect: str = "", targets: list[str] | None = None, source: str = "편집실", mid: str = "",
                   exclude: list[str] | None = None) -> dict[str, Any]:
        """후보 만들기를 시작한다(작업 줄 'chat'). 돌려주는 값: 고르기 기록(만드는 중)."""
        if kind not in KIND_KO:
            raise StudioError("모르는 고르기예요.")
        holder = self._pick_holder(ref)
        if ref.startswith("P"):
            p = holder
            if P.uploaded(p):
                raise StudioError("이미 예약 업로드한 영상이에요. 유튜브에서 고쳐 주세요.")
            if kind == "thumb" and "footage" in p:
                raise StudioError(FOOT_THUMB + ".")
            if kind != "voice" and not (isinstance(p.get("voice"), dict) and p.get("direction")):
                raise StudioError("목소리와 장면(연출안)이 생긴 뒤에 고를 수 있어요.")
            if kind == "orig_level" and not E.foot_scenes(p.get("direction")):
                raise StudioError("이 영상에는 대표님이 찍은 영상 장면이 없어요.")
            if kind == "scene":
                n = len((p.get("direction") or {}).get("scenes") or [])
                if scene is None or not 0 <= int(scene) < n:
                    raise StudioError("몇 번 장면을 바꿀지 말씀해 주세요.")
            # 0.7.8: 썸네일은 새 후보를 짜서 만든다(이미 있는 후보가 없어도 된다)
        elif kind != "voice":
            raise StudioError("영상을 정해서 말씀해 주세요(어느 영상의 무엇을 바꿀지).")
        if targets is None:
            targets = [ref] if ref.startswith("P") else self._voice_targets()
        rec = {"id": "", "kind": kind, "status": "making", "want": str(want or "")[:300],
               "scene": int(scene) if scene is not None else None, "dir": direction if direction in ("up", "down") else "",
               "aspect": aspect if aspect in ("size", "color", "place") else "", "targets": list(targets or [])[:12],
               "from": source, "mid": mid if mid and mid != ref else "", "exclude": list(exclude or [])[:30],
               "options": [], "current": None, "note": "", "at": now_iso()}

        gone: list[str] = []

        def add(h: dict[str, Any]) -> None:
            ks = list(h.get("picks") or [])
            nums = [int(str(x.get("id") or "K0")[1:]) for x in ks if PICK_ID_RE.fullmatch(str(x.get("id") or ""))]
            rec["id"] = f"K{(max(nums) + 1 if nums else 1):05d}"
            ks.append(rec)
            gone.extend(str(x.get("id") or "") for x in ks[:-PICK_KEEP])
            h["picks"] = ks[-PICK_KEEP:]
        self._pick_save(ref, add)
        pick_id = rec["id"]
        folder = self.paths.output / ref / PICK_SUB  # type: ignore[attr-defined]
        for old in gone:                          # 오래된 고르기의 후보 소리·그림은 지운다(쌓이지 않게)
            if PICK_ID_RE.fullmatch(old) and folder.exists():
                for f in folder.glob(f"{old}_*"):
                    f.unlink(missing_ok=True)

        def run(job: Job) -> None:
            try:
                job.step(0.05, f"{KIND_KO[kind]} 후보를 만드는 중이에요")
                self._pick_make(ref, pick_id, job)
            except Exception as e:
                msg = str(e)[:200] or type(e).__name__
                self._pick_put(ref, pick_id, status="failed", note=msg)
                self._tell(ref, rec["mid"], f"⚠ {KIND_KO[kind]} 후보를 만들지 못했어요({msg}). 다시 말씀해 주세요.")
                raise
            k = self.pick_get(ref, pick_id)
            n = len(k.get("options") or [])
            how = "듣고" if kind in LISTEN else "보고"
            self._tell(ref, rec["mid"],
                       f"👀 썸네일 새 후보 {n}개를 만들었어요. 고르기 화면에서 보고 골라 주세요. 고르시면 그 썸네일로 바꿔요."
                       if kind == "thumb" else
                       f"🎧 {KIND_KO[kind]} 후보 {n}개를 만들었어요. 고르기 화면에서 {how} 골라 주세요. 고르시면 그걸로 영상을 다시 만들어요."
                       if kind in LISTEN else
                       f"👀 {KIND_KO[kind]} 후보 {n}개를 만들었어요. 고르기 화면에서 {how} 골라 주세요. 고르시면 그걸로 영상을 다시 만들어요.",
                       pick={"ref": ref, "id": pick_id, "kind": kind})

        self.jobs.submit("pick", f"{KIND_KO[kind]} 후보 만들기", run, ref=f"pick:{ref}", lane="chat")  # type: ignore[attr-defined]
        return self.pick_get(ref, pick_id)

    def pick_again(self, ref: str, pick_id: str) -> dict[str, Any]:
        """같은 바람으로 다른 후보를 다시 만든다(이미 보여 드린 것은 빼고)."""
        k = self.pick_get(ref, pick_id)
        seen = list(k.get("exclude") or []) + [str((o.get("value") or {}).get("key") or "") for o in k.get("options") or []]
        self._pick_put(ref, pick_id, status="skipped")
        return self.pick_start(ref, k["kind"], k.get("want", ""), k.get("scene"), k.get("dir", ""), k.get("aspect", ""),
                               k.get("targets"), k.get("from", "편집실"), k.get("mid", ""), [x for x in seen if x])

    def pick_skip(self, ref: str, pick_id: str) -> dict[str, Any]:
        return self._pick_put(ref, pick_id, status="skipped")

    # ================================================================== 후보 만들기
    def _pick_make(self, ref: str, pick_id: str, job: Job) -> None:
        k = self.pick_get(ref, pick_id)
        kind = k["kind"]
        maker = {"voice": self._make_voice, "music": self._make_music, "music_level": self._make_level,
                 "orig_level": self._make_level, "sfx_level": self._make_level, "caption": self._make_caption,
                 "scene": self._make_scene, "thumb": self._make_thumb}[kind]
        out = maker(ref, k, job)
        if not out.get("options"):
            raise StudioError(out.get("note") or "고를 만한 후보를 찾지 못했어요")
        self._pick_put(ref, pick_id, status="ready", options=out["options"], current=out.get("current"),
                       note=out.get("note", ""), ready_at=now_iso(),
                       **({"made": out["made"]} if out.get("made") else {}))   # 0.7.8 썸네일: 고르면 쓸 새 후보 묶음

    # ---------------------------------------------------------------- 목소리
    def _voice_targets(self) -> list[str]:
        """회의방에서 목소리를 바꾸면 새 목소리로 다시 녹음할 영상: 목소리까지 만들었고 아직 안 올린 영상."""
        out = []
        for p in self.state.projects(include_archived=False):  # type: ignore[attr-defined]
            if P.uploaded(p) or "footage" in p:
                continue
            if (p.get("stages") or {}).get("voice", {}).get("state") in (READY, APPROVED) and p.get("voice"):
                out.append(p["id"])
        return out[:12]

    def _sample_source(self, ref: str) -> dict[str, Any] | None:
        """목소리 후보가 읽을 대본과 '지금 목소리'를 자를 영상(이 영상, 회의면 가장 최근에 목소리를 만든 영상)."""
        if ref.startswith("P"):
            return self.state.project(ref)  # type: ignore[attr-defined]
        best = None
        for p in self.state.projects(include_archived=False):  # type: ignore[attr-defined]
            if (p.get("script") or {}).get("scenes"):
                full = self.state.project(p["id"]) or {}  # type: ignore[attr-defined]
                if full.get("voice") and (best is None or str(full.get("updated_at")) > str(best.get("updated_at"))):
                    best = full
                elif best is None:
                    best = full
        return best

    def _synth_voice(self, real: dict[str, Any], text: str, out: Path, speed: float) -> None:
        from .. import tts
        from .engine import VOICE_KEYS

        cfg = copy.deepcopy(self._cfg(quiet=True))  # type: ignore[attr-defined]
        vc = cfg.setdefault("voice", {})
        for key in VOICE_KEYS:
            if key in real:
                vc[key] = real[key]
        tts.Voice(cfg).synth(text, out, speed)

    def _voice_rank(self, want: str, cands: list[dict[str, Any]], current_id: str, job: Job) -> tuple[list[dict[str, Any]], str]:
        """Claude 가 바람에 맞는 목소리를 고른다(최대 8개, 맞는 순서). 못 하면 한국어 목소리를 앞에서부터."""
        rows = [f"{c['id']} · {c.get('name', '')} · {'담아 둔 목소리' if c.get('mine') else '공유 목소리'} · "
                f"{c.get('gender', '')} · {c.get('age', '')} · {c.get('accent', '')} · {c.get('use_case', '')} · "
                f"{str(c.get('desc') or '')[:110]}" for c in cands]
        try:
            app = self.app(job)  # type: ignore[attr-defined]
            out = app.brain.ask_json(
                "너는 유튜브 채널 목소리 감독이다. 대표님 바람에 맞는 목소리를 목록에서 골라 맞는 순서로 적는다(최대 8개). "
                "한국어를 자연스럽게 읽는 목소리(설명·억양이 한국어인 것)를 먼저, 성별이 바람과 다르면 고르지 않는다. "
                f"지금 쓰는 목소리({current_id})는 고르지 않는다. id 는 목록 그대로, why 는 해요체 한 문장(무엇이 바람에 맞는지).",
                f"[대표님 바람]\n{want or '지금과 다른 좋은 목소리'}\n\n[목소리 목록: id · 이름 · 종류 · 성별 · 나이 · 억양 · 쓰임 · 설명]\n"
                + "\n".join(rows), VOICE_RANK_SCHEMA, effort="low")
            by_id = {c["id"]: c for c in cands}
            ranked = []
            for x in out.get("picks") or []:
                c = by_id.get(str(x.get("id") or "").strip())
                if c and c["id"] != current_id and c not in ranked:
                    ranked.append({**c, "why": str(x.get("why") or "").strip().rstrip(".。 ")})
            if ranked:
                return ranked[:VOICE_TRY], str(out.get("pitch") or "")
        except Exception:
            pass
        ko = [c for c in cands if c["id"] != current_id and ("korean" in str(c.get("desc", "")).lower()
                                                             or c.get("accent") in ("seoul", "standard"))]
        return (ko or [c for c in cands if c["id"] != current_id])[:VOICE_TRY], ""

    def _make_voice(self, ref: str, k: dict[str, Any], job: Job) -> dict[str, Any]:
        lib = self.voice_library("elevenlabs")  # type: ignore[attr-defined]
        if not lib.get("has_key"):
            raise StudioError(str(lib.get("note") or "일레븐랩스 키가 없어서 목소리 후보를 만들지 못했어요."))
        cur = dict(lib.get("current") or {})
        current_id = str(cur.get("elevenlabs_voice_id") or "")
        seen = set(k.get("exclude") or [])
        cands = [dict(x, mine=True) for x in lib.get("mine") or []][:40] + list(lib.get("items") or [])[:40]
        cands = [c for c in cands if c.get("id") and c["id"] not in seen]
        if not cands:
            raise StudioError("고를 수 있는 목소리를 찾지 못했어요. 묶음 설정의 목소리 오디션에서 찾아 주세요.")
        job.step(0.1, "바라시는 목소리에 맞는 후보를 고르는 중이에요")
        ranked, pitch_dir = self._voice_rank(k.get("want", ""), cands, current_id, job)
        if k.get("dir") in ("up", "down"):
            pitch_dir = k["dir"]
        src = self._sample_source(ref) or {}
        line, last = sample_line(src.get("script"))
        if not line:
            line = self.profile["test_line"].format(channel=self.bundle_info()["name"])  # type: ignore[attr-defined]
            last = -1
        speed = P.speed_of(src, self.state.settings()) if src else P.speed_of({}, self.state.settings())  # type: ignore[attr-defined]
        folder = self._pick_dir(ref)
        pid_ = k["id"]
        settings = self.state.settings()  # type: ignore[attr-defined]
        cur_label = str((settings.get("auto") or {}).get("voice") or "지금 목소리")
        # 지금 목소리: 이 영상 목소리에서 그 말 부분을 자른다(크레딧 없이). 없으면 새로 읽힌다
        current = None
        cur_f0 = 0.0
        work = self.paths.output / str(src.get("id") or "") if src.get("id") else None  # type: ignore[attr-defined]
        v = src.get("voice") if isinstance(src.get("voice"), dict) else None
        if work and v and last >= 0 and (work / "voice.wav").exists() and len(v.get("spans") or []) > last:
            a, b = float(v["spans"][0][0]), float(v["spans"][last][1])
            try:
                f = _to_mp3(work / "voice.wav", folder / f"{pid_}_0.mp3", max(0.0, a - 0.05), b - a + 0.25)
                current = {"label": "지금 이 영상 목소리", "desc": cur_label.replace("일레븐랩스 ", ""), "file": f"{PICK_SUB}/{f.name}"}
                cur_f0 = PT.median_f0(f)
            except Exception:
                current = None
        if current is None and current_id:
            try:
                wav = folder / f"{pid_}_0.wav"
                self._synth_voice({"provider": "elevenlabs", "elevenlabs_voice_id": current_id,
                                   "elevenlabs_model": cur.get("elevenlabs_model") or "eleven_v4"}, line, wav, speed)
                f = _to_mp3(wav, folder / f"{pid_}_0.mp3")
                wav.unlink(missing_ok=True)
                current = {"label": f"지금: {cur_label.replace('일레븐랩스 ', '')}", "file": f"{PICK_SUB}/{f.name}"}
                cur_f0 = PT.median_f0(f)
            except Exception:
                current = None
        # 높낮이가 바람의 방향이면(더 젊게·더 낮게): 미리듣기 소리(크레딧 없음)로 재서 그 방향인 목소리만 후보로.
        # 2026-12-11 PC 시험: 지금 목소리가 이미 높은데 Claude 가 고른 8개만 재 보니 모두 더 낮아서, '더 젊게'에 낮은 목소리
        # 셋이 나왔다. 그래서 같은 성별의 다른 목소리까지 넓게 재고, 그래도 없으면 없다고 말한다.
        order = list(ranked)
        measured: dict[str, float] = {}
        note = ""
        sign = 1 if pitch_dir == "up" else -1
        word = ("높게(젊게)" if pitch_dir == "up" else "낮게(성숙하게)")
        if pitch_dir and cur_f0 > 0:
            job.step(0.25, "후보 목소리 높낮이를 재는 중이에요")
            want_txt = str(k.get("want") or "")
            gender = ("female" if re.search(r"여자|여성|언니|누나", want_txt) else
                      "male" if re.search(r"남자|남성|오빠|형", want_txt) else "")
            if not gender:
                gs = [str(c.get("gender") or "") for c in ranked[:3] if c.get("gender")]
                gender = max(set(gs), key=gs.count) if gs else ""
            ranked_ids = {c["id"] for c in ranked}
            extra = [c for c in cands if c["id"] != current_id and c["id"] not in ranked_ids and c.get("preview")
                     and (not gender or c.get("gender") == gender)][:16]
            pool = ranked + extra
            with tempfile.TemporaryDirectory() as td:
                for c in pool:
                    f = Path(td) / f"{c['id']}.mp3"
                    if _fetch(str(c.get("preview") or ""), f):
                        measured[c["id"]] = PT.median_f0(f)

            def ok(c: dict[str, Any]) -> bool:
                f0 = measured.get(c["id"], 0.0)
                return f0 > 0 and sign * PT.semitones(f0, cur_f0) >= 1.0
            good = [c for c in ranked if ok(c)] + sorted(
                [c for c in extra if ok(c)], key=lambda c: -sign * PT.semitones(measured.get(c["id"], 0.0), cur_f0))
            if good:
                order = good
            else:
                note = (f"지금 목소리보다 더 {word} 들리는 목소리를 찾지 못했어요(지금 목소리가 이미 그런 편이에요). "
                        "바라신 느낌에 가까운 목소리를 들려 드려요. 높낮이 차이는 후보마다 적어 뒀어요")
        # 마지막 후보 3개를 같은 말·같은 빠르기로 읽힌다
        options: list[dict[str, Any]] = []
        errors: list[str] = []
        for c in order:
            if len(options) >= 3:
                break
            job.step(0.4 + 0.15 * len(options), f"{c.get('name', '')} 목소리로 읽는 중이에요")
            try:
                real = self._ensure_voice(dict(c, provider="elevenlabs",  # type: ignore[attr-defined]
                                               model=cur.get("elevenlabs_model") or "eleven_v4"))
                wav = folder / f"{pid_}_{len(options) + 1}.wav"
                self._synth_voice(real, line, wav, speed)
                f = _to_mp3(wav, folder / f"{pid_}_{len(options) + 1}.mp3")
                wav.unlink(missing_ok=True)
            except Exception as e:
                errors.append(f"{c.get('name', '')}: {str(e)[:100]}")
                continue
            f0 = PT.median_f0(f)
            st = PT.semitones(f0, cur_f0)
            if pitch_dir and cur_f0 > 0 and f0 > 0 and not note and sign * st < 0.5:
                f.unlink(missing_ok=True)            # 읽혀 보니 바람과 반대 방향이면 빼고 다음 후보로
                continue
            bits = [str(c.get("name") or "").split(" - ")[0].replace("스튜디오 ", "")]
            gk = {"female": "여자", "male": "남자"}.get(str(c.get("gender") or ""), "")
            if gk:
                bits.append(gk)
            desc = []
            if cur_f0 > 0 and f0 > 0 and abs(st) >= 0.5:
                desc.append(f"지금보다 {abs(st):.0f}반음 {'높아요' if st > 0 else '낮아요'}")
            if c.get("why"):
                desc.append(str(c["why"]))
            options.append({"label": " · ".join(bits), "desc": " · ".join(desc), "file": f"{PICK_SUB}/{f.name}",
                            "value": {"key": c["id"], "voice": real, "name": str(c.get("name") or "")}})
        if errors and not options:
            note = "목소리를 다 읽히지 못했어요: " + "; ".join(errors[:2])
        elif pitch_dir and cur_f0 > 0 and not note and len(options) < 3:
            note = f"지금 목소리보다 더 {word} 들리는 목소리를 {len(options)}개 찾았어요"
        return {"options": options, "current": current, "note": note}

    # ---------------------------------------------------------------- 소리 미리 듣기(실제 영상과 같은 섞기)
    def _mix_preview(self, p: dict[str, Any], d: dict[str, Any], out: Path, mix: dict[str, Any],
                     t0: float = 0.0, seconds: float = PREVIEW_SECONDS, app: Any = None) -> Path:
        """영상 소리 가운데 t0 부터 seconds 초를 '이 값이면 이렇게 들린다'로 만든다(목소리·효과음·배경음악·원래 소리)."""
        work = P.work_dir(app, p["id"])
        v = p["voice"]
        total = float(v["total"])
        t0 = max(0.0, min(t0, max(0.0, total - 3.0)))
        end = min(total, t0 + seconds)
        r = V.renderer(app, V.shape_of(p))
        lk = LK.merged(r._cfg_video, d)
        lk["mix"].update(LK.clean_mix(mix))
        r.apply_look(lk)
        plans = r.plans(p["script"], {**d, "mix": lk["mix"], "caption": lk["caption"]})
        spans = [(float(a), float(b)) for a, b in v["spans"]]
        starts = [0.0] + [a for a, _ in spans[1:]]
        cues = [(max(0.02, s), str(pl.get("sfx") or "none")) for s, pl in zip(starts, plans)
                if pl.get("sfx") and pl["sfx"] != "none" and s < end]
        drops = [s for s, pl in zip(starts, plans) if pl.get("drop") or pl.get("motion") == "warning"]
        parts = []
        for i, (s, pl) in enumerate(zip(starts, plans)):
            if s >= end:
                break
            if pl.get("visual") == "footage" and pl.get("clip") and (work / str(pl["clip"])).exists():
                nxt = starts[i + 1] if i + 1 < len(starts) else total
                parts.append((s, nxt - s, work / str(pl["clip"]), float(pl.get("clip_start") or 0),
                              pl.get("orig_gain", r.orig_gain)))
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            fx = sfx.write_stereo(tdp / "fx.wav", sfx.track(cues, end))
            bgm = None
            if r.music_on:
                bed, _ = sfx.music_bed(end, str(d.get("music") or "calm"), p["id"], r.bgm_dir, drops, r.music_db,
                                       prefer=r.music_file)
                bgm = sfx.write_stereo(tdp / "bgm.wav", bed)
            orig = render2.footage_sound(parts, end, r.orig_gain)
            ow = sfx.write_stereo(tdp / "orig.wav", orig) if orig is not None else None
            cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-t", f"{end:.3f}",
                   "-i", str(work / "voice.wav"), "-i", str(fx)]
            if bgm:
                cmd += ["-i", str(bgm)]
            if ow:
                cmd += ["-i", str(ow)]
            af = render2.mix_audio(0, 1, 2 if bgm else None, (3 if bgm else 2) if ow else None, r.sfx_volume)
            cmd += ["-filter_complex", af + ";[a]atrim=start=" + f"{t0:.3f}" + ",asetpts=PTS-STARTPTS[o]", "-map", "[o]",
                    "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", str(out)]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  **media.no_window())
            if proc.returncode != 0:
                raise RuntimeError("미리 듣기 소리를 만들지 못했어요: " + proc.stderr.strip()[:300])
        return out

    # ---------------------------------------------------------------- 배경음악 곡
    def _make_music(self, ref: str, k: dict[str, Any], job: Job) -> dict[str, Any]:
        p = self.state.project(ref)  # type: ignore[attr-defined]
        app = self.app(job)  # type: ignore[attr-defined]
        d = copy.deepcopy(p["direction"])
        songs = sfx.library(V.bgm_dir(app))
        if not songs:
            raise StudioError("고를 배경음악이 없어요. assets\\bgm 폴더에 곡을 넣어 주세요.")
        lk = LK.merged((app.cfg.get("video") or {}), d)
        now_file = str(lk["mix"].get("music_file") or ((p.get("video") or {}).get("music") or {}).get("file") or "")
        if not now_file:
            title = str(((p.get("video") or {}).get("music") or {}).get("title") or "")
            hit = next((s for s in songs if s.get("title") == title), None)
            now_file = hit["file"] if hit else ""
        seen = set(k.get("exclude") or []) | {now_file}
        pool = [s for s in songs if s["file"] not in seen]
        if not pool:
            raise StudioError("다른 곡이 없어요. assets\\bgm 폴더에 곡을 더 넣어 주세요.")
        chosen: list[tuple[dict[str, Any], str]] = []
        job.step(0.15, "바라시는 느낌에 맞는 곡을 고르는 중이에요")
        try:
            rows = [f"{s['file']} · {s.get('title', '')} · 분위기 {s.get('mood', '')} · 힘 {s.get('energy', '')} · "
                    f"{str(s.get('desc') or s.get('genre') or '')[:80]}" for s in pool]
            out = app.brain.ask_json(
                "너는 유튜브 영상 음악 감독이다. 대표님 바람과 영상 내용에 맞는 배경음악 3곡을 목록에서 골라 맞는 순서로 적는다. "
                "지금 곡은 목록에 없다. 셋은 서로 느낌이 조금씩 다르게. file 은 목록의 파일 이름 그대로, why 는 해요체 한 문장.",
                f"[대표님 바람]\n{k.get('want') or '지금 곡과 다른 느낌'}\n\n[영상] {(p.get('script') or {}).get('title', '')} · "
                f"연출 분위기 {d.get('music', '')}\n\n[곡 목록: 파일 · 제목 · 분위기 · 힘 · 설명]\n" + "\n".join(rows),
                MUSIC_PICK_SCHEMA, effort="low")
            by = {s["file"]: s for s in pool}
            for x in out.get("picks") or []:
                s = by.get(str(x.get("file") or "").strip())
                if s and all(s is not c for c, _ in chosen):
                    chosen.append((s, str(x.get("why") or "").strip().rstrip(".。 ")))
        except Exception:
            chosen = []
        mood = str(d.get("music") or "calm")
        near = {"dramatic": ["dramatic", "tense"], "tense": ["tense", "dramatic"], "bright": ["bright", "warm"],
                "warm": ["warm", "bright", "calm"], "calm": ["calm", "warm"]}.get(mood, [mood])
        for s in sorted(pool, key=lambda s: (s.get("mood") not in near, near.index(s["mood"]) if s.get("mood") in near else 9)):
            if len(chosen) >= 3:
                break
            if all(s is not c for c, _ in chosen):
                chosen.append((s, ""))
        folder = self._pick_dir(ref)
        options = []
        current = None
        total = len(chosen) + 1
        try:
            job.step(0.3, "지금 곡을 같은 자리로 미리 듣기로 만드는 중이에요")
            f = self._mix_preview(p, d, folder / f"{k['id']}_0.mp3", {}, app=app)
            cur_title = str(((p.get("video") or {}).get("music") or {}).get("title") or (now_file or "지금 곡"))
            current = {"label": f"지금: {cur_title}" if lk["mix"]["music"] != "off" else "지금: 배경음악 없음",
                       "file": f"{PICK_SUB}/{f.name}"}
        except Exception:
            current = None
        for n, (s, why) in enumerate(chosen[:3], 1):
            job.step(0.3 + 0.6 * n / total, f"'{s.get('title', s['file'])}' 미리 듣기를 만드는 중이에요")
            f = self._mix_preview(p, d, folder / f"{k['id']}_{n}.mp3", {"music": "on", "music_file": s["file"]}, app=app)
            desc = [f"분위기 {s.get('mood', '')}"] + ([why] if why else [])
            if s.get("source"):
                desc.append(str(s["source"]))
            options.append({"label": str(s.get("title") or s["file"]), "desc": " · ".join(desc),
                            "file": f"{PICK_SUB}/{f.name}", "value": {"key": s["file"], "music_file": s["file"]}})
        return {"options": options, "current": current}

    # ---------------------------------------------------------------- 소리 크기(배경음악·원래 소리·효과음)
    def _make_level(self, ref: str, k: dict[str, Any], job: Job) -> dict[str, Any]:
        p = self.state.project(ref)  # type: ignore[attr-defined]
        app = self.app(job)  # type: ignore[attr-defined]
        d = copy.deepcopy(p["direction"])
        lk = LK.merged((app.cfg.get("video") or {}), d)
        kind = {"music_level": "music", "orig_level": "orig", "sfx_level": "sfx"}[k["kind"]]
        direction = k.get("dir") or ("down" if re.search(r"작|줄|낮|조용|빼", k.get("want", "")) else "up")
        t0 = 0.0
        scene = k.get("scene")
        if kind == "orig":
            foots = E.foot_scenes(d)
            i = scene if scene is not None and scene in foots else (foots[0] if foots else 0)
            v = p["voice"]
            t0 = max(0.0, float(v["spans"][i][0]) - 0.3) if i < len(v["spans"]) else 0.0
            cur = float(d["scenes"][i].get("orig_gain", lk["mix"]["orig"])) if scene is not None else float(lk["mix"]["orig"])
        elif kind == "music":
            cur = float(lk["mix"]["music_db"])
            if lk["mix"]["music"] == "off":
                raise StudioError("지금 배경음악이 꺼져 있어요. '배경음악 다시 넣어 줘'라고 말씀해 주세요.")
        else:
            cur = float(lk["mix"]["sfx"])
        vals = LK.level_options(kind, cur, direction)
        folder = self._pick_dir(ref)
        name = {"music": "배경음악", "orig": "원래 소리", "sfx": "효과음"}[kind]
        job.step(0.2, f"지금 {name} 크기를 미리 듣기로 만드는 중이에요")

        def mix_for(val: float) -> tuple[dict[str, Any], dict[str, Any]]:
            if kind == "music":
                return {"music_db": val}, {}
            if kind == "sfx":
                return {"sfx": val}, {}
            if scene is not None:
                dd = copy.deepcopy(d)
                E.set_scene_orig(dd, [int(scene)], val)
                return {}, dd
            return {"orig": val}, {}

        f = self._mix_preview(p, d, folder / f"{k['id']}_0.mp3", {}, t0=t0, app=app)
        current = {"label": f"지금 {name} 크기", "file": f"{PICK_SUB}/{f.name}"}
        options = []
        for n, val in enumerate(vals, 1):
            job.step(0.2 + 0.25 * n, f"{name} 크기 {n}번 미리 듣기를 만드는 중이에요")
            mix, dd = mix_for(val)
            f = self._mix_preview(p, dd or d, folder / f"{k['id']}_{n}.mp3", mix, t0=t0, app=app)
            label = LK.db_words(val - cur) if kind == "music" else LK.gain_words(val, cur)
            options.append({"label": f"{name} {label}", "desc": "", "file": f"{PICK_SUB}/{f.name}",
                            "value": {"key": f"{kind}:{val}", "kind": kind, "level": val, "scene": scene}})
        return {"options": options, "current": current}

    # ---------------------------------------------------------------- 자막 모양(그림으로 비교)
    def _scene_for_caption(self, p: dict[str, Any]) -> int:
        """자막을 견줘 볼 장면: 말이 길어 두 줄이 나오는 장면을, 사진·영상 장면 가운데서 먼저."""
        scenes = (p.get("script") or {}).get("scenes") or []
        ds = (p.get("direction") or {}).get("scenes") or []
        best, score = 0, -1.0
        for i, s in enumerate(scenes):
            n = len(str(s.get("say") or ""))
            vis = (ds[i] if i < len(ds) else {}).get("visual")
            sc = min(n, 40) + (15 if vis in ("image", "footage") else 0) - (5 if i == 0 else 0)
            if sc > score:
                best, score = i, sc
        return best

    def _still_with(self, app: Any, p: dict[str, Any], d: dict[str, Any], i: int, out: Path) -> Path:
        work = P.work_dir(app, p["id"])
        r = V.renderer(app, V.shape_of(p))
        plans = r.plans(p["script"], d)
        v = p.get("voice") or {}
        spans = [(float(a), float(b)) for a, b in v.get("spans") or []] or None
        total = float(v.get("total") or 0) or None
        img = r.still(p["script"], plans[i], i, work, spans, total)
        w, h = img.size
        img.resize((w // 2, h // 2)).save(out, quality=86)
        return out

    def _make_caption(self, ref: str, k: dict[str, Any], job: Job) -> dict[str, Any]:
        p = self.state.project(ref)  # type: ignore[attr-defined]
        app = self.app(job)  # type: ignore[attr-defined]
        d = copy.deepcopy(p["direction"])
        lk = LK.merged((app.cfg.get("video") or {}), d)
        aspect = k.get("aspect") or ("color" if LK.clean_color(k.get("want", "")) or "색" in k.get("want", "") else
                                     "place" if re.search(r"위로|아래로|올려|내려|위치|높이", k.get("want", "")) else "size")
        direction = k.get("dir") or ("down" if re.search(r"작|줄|아래|내려", k.get("want", "")) else "up")
        opts = LK.caption_options(lk["caption"], aspect, direction, k.get("want", ""))
        if not opts:
            raise StudioError("더 바꿀 수 있는 자막 모양이 없어요(가장 크게·작게 한 상태예요).")
        i = self._scene_for_caption(p)
        folder = self._pick_dir(ref)
        job.step(0.2, "지금 자막을 그림으로 만드는 중이에요")
        f = self._still_with(app, p, d, i, folder / f"{k['id']}_0.jpg")
        current = {"label": "지금 자막", "desc": LK.describe_caption(lk["caption"]), "image": f"{PICK_SUB}/{f.name}"}
        options = []
        for n, cap in enumerate(opts, 1):
            job.step(0.2 + 0.25 * n, f"자막 {n}번 후보를 그림으로 만드는 중이에요")
            dd = copy.deepcopy(d)
            dd["caption"] = LK.clean_caption(cap)
            f = self._still_with(app, p, dd, i, folder / f"{k['id']}_{n}.jpg")
            options.append({"label": LK.describe_caption(cap).split(" · ")[0] if aspect == "size" else
                            ("높이 " + LK.describe_caption(cap).split(" · ")[-1]) if aspect == "place" else
                            f"글자 {LK.color_ko(cap['color'])} · 강조 {LK.color_ko(cap['hl']) if cap['hl'] else '채널 색'}",
                            "desc": LK.describe_caption(cap), "image": f"{PICK_SUB}/{f.name}",
                            "value": {"key": json.dumps(LK.clean_caption(cap), sort_keys=True), "caption": LK.clean_caption(cap)}})
        return {"options": options, "current": current}

    # ---------------------------------------------------------------- 한 장면 화면(그림·모션그래픽)
    def _make_scene(self, ref: str, k: dict[str, Any], job: Job) -> dict[str, Any]:
        p = self.state.project(ref)  # type: ignore[attr-defined]
        app = self.app(job)  # type: ignore[attr-defined]
        d = copy.deepcopy(p["direction"])
        i = int(k["scene"])
        sc = (p.get("script") or {}).get("scenes") or []
        cur = d["scenes"][i]
        if FC.footage_scene(cur) and not re.search(r"그림|사진|모션|화면|틀|글자", k.get("want", "")):
            raise StudioError("대표님 영상 장면이에요. 다른 구간을 보여 드리려면 '몇 초부터'라고 말씀해 주세요.")
        job.step(0.1, f"{i + 1}번 장면 화면 후보를 짜는 중이에요")
        templates = list(motion.TEMPLATES) + (list(WEB_TEMPLATES) if V.web_engine(app.cfg) else [])
        ctx = (f"[영상] {(p.get('script') or {}).get('title', '')}\n[{i + 1}번 장면 말] {sc[i].get('say', '') if i < len(sc) else ''}\n"
               f"[화면 글자] {sc[i].get('show', '') if i < len(sc) else ''}\n[지금 화면] visual={cur.get('visual')} "
               f"motion={cur.get('motion')} title={cur.get('title', '')} 그림설명={str(cur.get('image_prompt') or '')[:200]}")
        out = app.brain.ask_json(
            "너는 쇼츠 연출 감독이다. 대표님 바람에 맞게 이 장면 화면 후보 3개를 짠다. 셋은 서로 확실히 다르게. "
            "visual 은 image(AI 사진 그림: image_prompt 에 영어로 글자 없는 실사 사진 묘사) 또는 motion(움직이는 틀: motion 은 "
            f"{', '.join(templates)} 가운데 하나). title·items·number 는 화면 글자(대본에 있는 말만, 강조는 *별표*). why 는 해요체 한 문장.",
            f"[대표님 바람]\n{k.get('want') or '더 눈에 띄게'}\n\n{ctx}", SCENE_PICK_SCHEMA, effort="medium")
        raw = [o for o in out.get("options") or [] if isinstance(o, dict)][:3]
        if not raw:
            raise StudioError("장면 후보를 짜지 못했어요")
        st = V.settings(app.cfg)
        work = P.work_dir(app, p["id"])
        folder = self._pick_dir(ref)
        f = self._still_with(app, p, d, i, folder / f"{k['id']}_0.jpg")
        current = {"label": f"지금 {i + 1}번 장면", "image": f"{PICK_SUB}/{f.name}"}
        key = V.gemini_key()
        options = []
        for n, o in enumerate(raw, 1):
            ch = {kk: o[kk] for kk in ("visual", "motion", "title", "number", "image_prompt") if str(o.get(kk) or "").strip()}
            if o.get("items"):
                ch["items"] = [str(x) for x in o["items"] if str(x).strip()]
            if ch.get("visual") == "image" and not ch.get("motion"):
                ch["motion"] = "none"
            dd, need = V.update_scene(d, i, ch)
            img = ""
            if need:
                if not key:
                    continue                     # 그림을 그릴 수 없으면 그 후보는 뺀다
                job.step(0.2 + 0.25 * n, f"{n}번 후보 그림을 그리는 중이에요")
                name = V.image_name(i, dd["scenes"][i]["image_prompt"], st["style"], V.shape_of(p))
                if not (work / name).exists():
                    from .. import director as D

                    data = V.draw_one(key, D.image_prompt(dd["scenes"][i]["image_prompt"], st["style"], V.shape_of(p)),
                                      V.shape_of(p), st["scene_model"])
                    V._save_image(data, work / name)
                dd["scenes"][i]["image"] = name
                img = name
            job.step(0.25 + 0.25 * n, f"{n}번 후보를 그림으로 만드는 중이에요")
            f = self._still_with(app, p, dd, i, folder / f"{k['id']}_{n}.jpg")
            what = "AI 사진" if ch.get("visual") == "image" else f"움직이는 틀({ch.get('motion', '')})"
            options.append({"label": f"{what}" + (f" · {plain_title(ch.get('title', ''))}" if ch.get("title") else ""),
                            "desc": str(o.get("why") or "").strip(), "image": f"{PICK_SUB}/{f.name}",
                            "value": {"key": json.dumps(ch, sort_keys=True, ensure_ascii=False), "changes": ch, "drawn": img,
                                      "say": str(sc[i].get("say") or "") if i < len(sc) else ""}})
        return {"options": options, "current": current}

    # ---------------------------------------------------------------- 썸네일(새 후보를 실제로 짜고 그려서)
    def _make_thumb(self, ref: str, k: dict[str, Any], job: Job) -> dict[str, Any]:
        """0.7.8(2026-12-13 대표님: 편집실에 '썸네일 다른거 만들어봐'라고 했더니 '아직 못 해요'라고 답했다 → "고쳐줘"):
        연출 감독에게 썸네일 후보만 새로 짜게 하고(장면은 그대로) 실제로 그려서 보여 드린다. 이 영상 썸네일은 대표님이
        고를 때 바꾼다('그대로 둘게요'면 아무것도 안 바뀐다). '다른 후보 보기'는 이미 보여 드린 후보를 빼고 또 새로 짠다.
        0.7.3~0.7.7 에는 이미 만든 후보를 다시 보여 주기만 해서 '다른 후보 보기'를 눌러도 같은 썸네일이 나왔다."""
        p = self.state.project(ref)  # type: ignore[attr-defined]
        app = self.app(job)  # type: ignore[attr-defined]
        th = p.get("thumbs") or {}
        old = [x for x in th.get("items") or [] if isinstance(x, dict) and x.get("file")]
        ci = th.get("chosen") if isinstance(th.get("chosen"), int) else th.get("pick")
        cur = old[ci] if isinstance(ci, int) and 0 <= ci < len(old) else None
        want = " ".join(str(k.get("want") or "").split())[:300] or THUMB_NEW
        seen = [str(x) for x in k.get("exclude") or [] if str(x).strip()]
        job.step(0.1, "썸네일 새 후보를 짜는 중이에요")
        ask = ("썸네일만 새로 짜 줘. 장면은 하나도 바꾸지 마. 지난 연출안의 썸네일 후보와 글·그림이 겹치지 않는 새 후보로"
               + ("" if want == THUMB_NEW else f". 대표님 바람: {want}")
               + (". 이미 보여 드린 후보라 다시 내면 안 되는 것: " + " / ".join(seen[-9:]) if seen else ""))
        d = copy.deepcopy(p["direction"])
        nd = V.plan_direction(app, p["script"], V.shape_of(p), ask, d)
        plan = [t for t in nd.get("thumbs") or [] if isinstance(t, dict)]
        if not plan:
            raise StudioError("썸네일 후보를 짜지 못했어요")
        d["thumbs"], d["pick"], d["pick_why"] = plan, int(nd.get("pick") or 0), str(nd.get("pick_why") or "")
        v = p.get("voice") or {}
        made = V.make_thumbs(app, p, P.work_dir(app, p["id"]), d, [(float(a), float(b)) for a, b in v.get("spans") or []],
                             float(v.get("total") or 0), lambda t: job.step(note=t))
        new = [x for x in made.get("items") or [] if isinstance(x, dict) and x.get("file")]
        errors = [str(e) for e in made.get("errors") or [] if str(e).strip()]
        if not new:
            raise StudioError(" · ".join(errors)[:200] or "썸네일 후보를 만들지 못했어요")
        rec = int(made.get("pick") or 0)
        options = [{"label": f"새 {n + 1}번" + (" (추천)" if n == rec else ""), "desc": _thumb_desc(it, why=True),
                    "image": str(it["file"]), "value": {"key": _thumb_key(it), "index": n, "new": True}}
                   for n, it in enumerate(new)]
        current = ({"label": "지금 고른 썸네일" if isinstance(th.get("chosen"), int) else "지금 쓰는 썸네일(추천)",
                    "desc": _thumb_desc(cur), "image": str(cur["file"])} if cur else None)
        if want != THUMB_NEW and not seen:        # 처음 말씀하신 바람에서만 배운다('다른 후보 보기'는 같은 바람이라)
            self._thumb_learn(app, ref, want, job)
        return {"options": options, "current": current, "note": " · ".join(errors)[:300],
                "made": {"plan": plan, "plan_pick": d["pick"], "pick_why": d["pick_why"], "items": new, "pick": rec}}

    def _thumb_learn(self, app: Any, ref: str, want: str, job: Job) -> None:
        """썸네일 바람에서 '앞으로도' 지킬 취향만 이 채널 썸네일 규칙으로 배운다(0.7.1과 같이). 못 배워도 후보는 그대로."""
        try:
            TS.record_ask(self.paths.data, ref, want)  # type: ignore[attr-defined]
            before = TS.load(self.paths.data)["rules"]  # type: ignore[attr-defined]
            after = TS.learn(app.brain, self.paths.data, want)  # type: ignore[attr-defined]
        except Exception:
            return
        added = [r for r in after if r not in before]
        if added:
            job.step(note="이 채널 썸네일 규칙에 더했어요: " + " · ".join(added[:3]))

    # ================================================================== 고르기
    def pick_choose(self, ref: str, pick_id: str, index: int, targets: list[str] | None = None) -> dict[str, Any]:
        """고른 후보로 바꾸고 영상을 다시 만든다. 돌려주는 값: 고르기 기록."""
        k = self.pick_get(ref, pick_id)
        if k.get("status") != "ready":
            raise StudioError("이미 고른 고르기예요." if k.get("status") == "chosen" else "후보를 만드는 중이에요. 다 되면 골라 주세요.")
        opts = k.get("options") or []
        if not 0 <= int(index) < len(opts):
            raise StudioError("후보 번호가 맞지 않아요.")
        opt = opts[int(index)]
        val = opt.get("value") or {}
        kind = k["kind"]
        mid = k.get("mid") or ""
        lines: list[str] = []
        extra: dict[str, Any] = {}
        if kind == "voice":
            lines = self._choose_voice(k, val, targets)
        else:
            pid = ref
            p = self.state.project(pid)  # type: ignore[attr-defined]
            if not p or P.uploaded(p):
                raise StudioError("이미 예약 업로드했거나 없는 영상이에요.")
            busy = self.jobs.pending(ref=pid)  # type: ignore[attr-defined]
            if kind in ("caption", "music_level", "orig_level", "sfx_level"):
                extra["keep"] = {"pid": pid, "what": kind}
            if busy is not None:
                # 만드는 중인 작업이 끝날 때 연출안을 통째로 저장하므로, 지금 바꾸면 덮어써진다. 끝난 뒤에 바꾼다
                def later(kind: str = kind, val: dict[str, Any] = val, opt: dict[str, Any] = opt) -> None:
                    done = (self._choose_thumb(pid, val, opt, k) if kind == "thumb" else self._choose_look(pid, kind, k, val, opt))
                    self._tell(ref, mid, "\n".join(done), **extra)
                self._then(busy.id, later, pid)  # type: ignore[attr-defined]
                self._pick_put(ref, pick_id, status="chosen", chosen=int(index), chosen_at=now_iso())
                self._tell(ref, mid, f"⏳ '{opt.get('label')}'(으)로 골랐어요. 지금 하던 작업이 끝나면 바로 "
                           + ("바꿔요" if kind == "thumb" else "바꿔서 다시 만들어요"))
                return self.pick_get(ref, pick_id)
            lines = self._choose_thumb(pid, val, opt, k) if kind == "thumb" else self._choose_look(pid, kind, k, val, opt)
        self._pick_put(ref, pick_id, status="chosen", chosen=int(index), chosen_at=now_iso())
        self._tell(ref, mid, "\n".join(lines), **extra)
        return self.pick_get(ref, pick_id)

    def _choose_thumb(self, pid: str, val: dict[str, Any], opt: dict[str, Any],
                      k: dict[str, Any] | None = None) -> list[str]:
        made = (k or {}).get("made") if val.get("new") else None
        if not isinstance(made, dict):           # 0.7.7까지 만든 고르기(이미 있던 후보 가운데서 고르기)
            self.thumb_choose(pid, int(val.get("index") or 0))  # type: ignore[attr-defined]
            return [f"✓ 썸네일을 '{opt.get('label')}'(으)로 골랐어요"]
        # 0.7.8: 새로 만든 후보를 고르면 이 영상 썸네일 후보를 새 후보로 바꾸고 고른 것을 쓴다
        i = int(val.get("index") or 0)
        items = [copy.deepcopy(x) for x in made.get("items") or [] if isinstance(x, dict) and x.get("file")]
        work = self.paths.output / pid  # type: ignore[attr-defined]
        if not 0 <= i < len(items) or not (work / str(items[i]["file"])).is_file():
            raise StudioError("고른 썸네일 파일을 찾지 못했어요. '썸네일 다른 거 만들어 줘'라고 다시 말씀해 주세요.")
        pick = int(made.get("pick") or 0)
        pick = pick if 0 <= pick < len(items) else 0
        why = str(made.get("pick_why") or "")

        def put(q: dict[str, Any]) -> None:
            files = {str(x["file"]) for x in items}
            # 대표님이 넣은 썸네일(회의 그림·붙인 사진)은 남긴다(영상을 다시 만들 때와 같이)
            mine = [copy.deepcopy(x) for x in (q.get("thumbs") or {}).get("items") or []
                    if isinstance(x, dict) and x.get("src") in OWN_THUMB_SRC and str(x.get("file") or "") not in files
                    and (work / str(x.get("file") or "")).is_file()]
            d = q.get("direction")
            if isinstance(d, dict):              # 영상을 다시 만들어도 이 새 후보들로 썸네일을 만든다(고른 것 그대로)
                d["thumbs"] = copy.deepcopy(made.get("plan") or [])
                d["pick"], d["pick_why"] = int(made.get("plan_pick") or 0), why
            q["thumbs"] = {"items": items + mine, "pick": pick, "pick_why": why, "chosen": None, "errors": [],
                           "at": now_iso()}
        self.state.update_project(pid, put)  # type: ignore[attr-defined]
        self.thumb_choose(pid, i)  # type: ignore[attr-defined]
        return [f"✓ 썸네일을 새로 만든 {i + 1}번으로 바꿨어요(검수 칸의 썸네일 후보도 새 후보로 바뀌었어요)"]

    def _rebuild(self, pid: str, need_draw: list[int] | None = None) -> str:
        """바뀐 장면만 다시 만든다. 이 영상에 하던 작업이 있으면 끝난 뒤에. 돌려주는 값: 작업 번호(없으면 빈 글)."""
        p = self.state.project(pid) or {}  # type: ignore[attr-defined]
        if not p.get("video"):
            return ""
        busy = self.jobs.pending(ref=pid)  # type: ignore[attr-defined]
        if busy is not None:
            self._after(busy.id, lambda: self.rerender(pid))  # type: ignore[attr-defined]
            return busy.id
        if need_draw:
            return self._draw_then_render(pid, need_draw)  # type: ignore[attr-defined]
        return str(self.rerender(pid).get("job") or "")  # type: ignore[attr-defined]

    def _choose_look(self, pid: str, kind: str, k: dict[str, Any], val: dict[str, Any], opt: dict[str, Any]) -> list[str]:
        out: list[str] = []
        scene = val.get("scene") if val.get("scene") is not None else k.get("scene")

        def put(q: dict[str, Any]) -> None:
            d = q["direction"]
            if kind == "music":
                E.set_mix(d, {"music": "on", "music_file": str(val.get("music_file") or "")})
            elif kind in ("music_level", "sfx_level") or (kind == "orig_level" and scene is None):
                key = {"music_level": "music_db", "sfx_level": "sfx", "orig_level": "orig"}[kind]
                E.set_mix(d, {key: float(val.get("level") or 0)})
            elif kind == "orig_level":
                E.set_scene_orig(d, [int(scene)], float(val.get("level") or 0))
            elif kind == "caption":
                E.set_caption(d, dict(val.get("caption") or {}))
            elif kind == "scene":
                i = int(k.get("scene") or 0)
                ss = (q.get("script") or {}).get("scenes") or []
                if val.get("say") and (i >= len(ss) or str(ss[i].get("say") or "") != val["say"]):
                    hit = next((j for j, s in enumerate(ss) if str(s.get("say") or "") == val["say"]), None)
                    if hit is None:
                        raise StudioError("그 장면이 바뀌어서 이 후보는 쓸 수 없어요. 다시 말씀해 주세요.")
                    i = hit
                nd, _ = V.update_scene(d, i, dict(val.get("changes") or {}))
                if val.get("drawn"):
                    nd["scenes"][i]["image"] = val["drawn"]
                q["direction"] = nd
                d = nd
            self._mark_changed(q)  # type: ignore[attr-defined]
        self.state.update_project(pid, put)  # type: ignore[attr-defined]
        job = self._rebuild(pid)
        label = str(opt.get("label") or "")
        out.append({"music": f"✓ 배경음악을 '{label}'(으)로 바꿨어요",
                    "music_level": f"✓ {label}(으)로 바꿨어요",
                    "orig_level": f"✓ {label}(으)로 바꿨어요" + (f"({int(scene) + 1}번 장면)" if scene is not None else ""),
                    "sfx_level": f"✓ {label}(으)로 바꿨어요",
                    "caption": f"✓ 자막을 바꿨어요: {opt.get('desc') or label}",
                    "scene": f"✓ {int(k.get('scene') or 0) + 1}번 장면 화면을 바꿨어요: {label}"}[kind])
        out.append("영상을 다시 만들어요(바뀐 장면만)" if job else "다음에 영상을 만들 때 들어가요")
        if kind in ("caption", "music_level", "orig_level", "sfx_level"):
            out.append("앞으로 만드는 영상도 이렇게 하려면 아래 단추를 눌러 주세요")
        return out

    def _choose_voice(self, k: dict[str, Any], val: dict[str, Any], targets: list[str] | None) -> list[str]:
        real = dict(val.get("voice") or {})
        if not real.get("provider"):
            raise StudioError("목소리 정보가 없어요. 다시 말씀해 주세요.")
        before = self._voice_now()
        res = self.voice_use({**real, "id": real.get("elevenlabs_voice_id") or real.get("typecast_voice_id"),  # type: ignore[attr-defined]
                              "mine": True, "name": val.get("name") or real.get("label", ""),
                              "model": real.get("elevenlabs_model") or "eleven_v4"})
        if before:
            self.state.update_settings({"voice_prev": before})  # type: ignore[attr-defined]
        self._cache.pop("auto", None)  # type: ignore[attr-defined]
        self.wake()  # type: ignore[attr-defined]
        lines = [f"✓ 이 채널 목소리를 '{str(res.get('label') or '').replace('일레븐랩스 ', '')}'(으)로 바꿨어요. 앞으로 만드는 영상도 이 목소리예요"]
        allowed = set(k.get("targets") or [])
        todo = [t for t in (targets if targets is not None else list(allowed)) if t in allowed]
        lines += self._revoice(todo)
        return lines

    def _voice_now(self) -> dict[str, Any]:
        """지금 이 채널 목소리 설정(되돌리기에 쓴다)."""
        try:
            cfg = self._cfg(quiet=True)  # type: ignore[attr-defined]
        except Exception:
            return {}
        vc = cfg.get("voice") or {}
        if vc.get("provider") != "elevenlabs" or not vc.get("elevenlabs_voice_id"):
            return {}
        label = str((self.state.settings().get("auto") or {}).get("voice") or "")  # type: ignore[attr-defined]
        return {"provider": "elevenlabs", "elevenlabs_voice_id": str(vc["elevenlabs_voice_id"]),
                "elevenlabs_model": str(vc.get("elevenlabs_model") or "eleven_v4"), "label": label}

    def _revoice(self, pids: list[str]) -> list[str]:
        """새 목소리로 다시 녹음하고 영상까지 다시 만든다(목소리까지 만든 영상만, 하던 작업이 있으면 끝난 뒤에)."""
        out = []
        for pid in pids:
            p = self.state.project(pid) or {}  # type: ignore[attr-defined]
            title = str((p.get("script") or {}).get("title") or p.get("title") or pid)[:30]
            if not p or P.uploaded(p):
                continue
            if not (isinstance(p.get("voice"), dict) and p["stages"]["voice"]["state"] in (READY, APPROVED)):
                out.append(f"· '{title}'은(는) 아직 목소리를 안 만들어서, 만들 때 새 목소리로 읽어요")
                continue
            had_video = bool(p.get("video"))

            def go(pid: str = pid, had_video: bool = had_video) -> None:
                self.run_stage(pid, "voice", feedback="목소리를 바꿔서 다시 녹음", then="edit" if had_video else "")  # type: ignore[attr-defined]
            busy = self.jobs.pending(ref=pid)  # type: ignore[attr-defined]
            try:
                if busy is not None:
                    self._after(busy.id, go)  # type: ignore[attr-defined]
                    out.append(f"· '{title}': 하던 작업이 끝나면 새 목소리로 다시 녹음하고 영상까지 다시 만들어요")
                else:
                    go()
                    out.append(f"· '{title}': 새 목소리로 다시 녹음하고 영상까지 다시 만들어요")
            except StudioError as e:
                out.append(f"· '{title}': 다시 녹음하지 못했어요({e})")
        return out

    def voice_back(self, pids: list[str]) -> list[str]:
        """'아까 목소리로' — 바로 전에 쓰던 목소리로 되돌리고 다시 녹음한다."""
        prev = dict(self.state.settings().get("voice_prev") or {})  # type: ignore[attr-defined]
        if not prev.get("elevenlabs_voice_id"):
            raise StudioError("되돌릴 예전 목소리 기록이 없어요. 바라는 목소리를 말씀해 주시면 후보를 들려 드릴게요.")
        before = self._voice_now()
        res = self.voice_use({"provider": "elevenlabs", "id": prev["elevenlabs_voice_id"], "mine": True,  # type: ignore[attr-defined]
                              "name": prev.get("label", ""), "model": prev.get("elevenlabs_model") or "eleven_v4"})
        if before:
            self.state.update_settings({"voice_prev": before})  # type: ignore[attr-defined]
        self._cache.pop("auto", None)  # type: ignore[attr-defined]
        self.wake()  # type: ignore[attr-defined]
        return ([f"✓ 목소리를 예전 '{str(res.get('label') or '').replace('일레븐랩스 ', '')}'(으)로 되돌렸어요"]
                + self._revoice(pids))

    # ================================================================== 앞으로도 이렇게(채널 기본값)
    def look_keep(self, pid: str, say: bool = True, what: str = "") -> dict[str, Any]:
        """이 영상에서 고른 자막 모양·소리 크기를 앞으로 만드는 영상의 기본값으로 정한다(곡은 영상마다 고른다).
        what: caption·music_level·orig_level·sfx_level 이면 그것만, 비우면 이 영상에서 바꾼 자막·소리 모두."""
        p = self.state.project(pid)  # type: ignore[attr-defined]
        if not p or not p.get("direction"):
            raise StudioError("영상 카드를 찾지 못했어요.")
        d = p["direction"]
        brand = dict(self.state.settings().get("brand") or {})  # type: ignore[attr-defined]
        patch: dict[str, Any] = {}
        cap = LK.clean_caption(d.get("caption")) if what in ("", "caption") else {}
        if cap:
            patch["caption"] = {**LK.clean_caption(brand.get("caption")), **cap}
        mix = LK.clean_mix(d.get("mix"))
        mix.pop("music_file", None)
        only = {"music_level": "music_db", "orig_level": "orig", "sfx_level": "sfx"}.get(what)
        if what == "caption":
            mix = {}
        elif only:
            mix = {only: mix[only]} if only in mix else {}
        if mix:
            patch["mix"] = {**LK.clean_mix(brand.get("mix")), **mix}
        if not patch:
            raise StudioError("이 영상에서 바꾼 자막·소리 모양이 없어요.")
        self.state.update_settings({"brand": patch})  # type: ignore[attr-defined]
        said = []
        if "caption" in patch:
            said.append("자막 " + LK.describe_caption(patch["caption"]))
        if "mix" in patch:
            m = patch["mix"]
            bits = []
            if "music" in m:
                bits.append("배경음악 " + ("끔" if m["music"] == "off" else "켬"))
            if "music_db" in m:
                bits.append(f"배경음악 크기 {m['music_db']:g}dB")
            if "orig" in m:
                bits.append(f"원래 소리 {m['orig']:g}")
            if "sfx" in m:
                bits.append(f"효과음 {m['sfx']:g}")
            said.append(" · ".join(bits))
        line = "✓ 앞으로 만드는 영상도 이렇게 해요: " + " / ".join(x for x in said if x)
        if say:
            self._chat_say(pid, line)
        return {"ok": True, "line": line, "brand": self.state.settings().get("brand")}  # type: ignore[attr-defined]


def plain_title(t: str) -> str:
    return re.sub(r"\*", "", str(t or ""))[:30]
