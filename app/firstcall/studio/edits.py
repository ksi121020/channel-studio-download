"""0.7.3 대화로 고치기의 실제 일 가운데 '바로 하는 것'(고를 게 없는 것).

- 장면 빼기·순서 바꾸기: 대본·연출안·목소리 조각(voice_XX.wav)을 같이 옮긴다. 목소리는 다시 읽지 않는다(크레딧 없이).
  대본 전체를 한 번에 이어 읽은 목소리(0.6.2)는 문장 사이 쉼의 가운데에서 잘라 두었으니, 순서를 바꿔 이어 붙여도
  문장 사이 쉼이 그대로 남는다.
- 자막 모양(크기·글자색·강조색·높이)과 소리(배경음악 곡·켜고 끄기·크기, 대표님 영상 원래 소리, 효과음)를 연출안에 적는다.
  실제로 영상에 넣는 일은 렌더러가 한다(look.merged).

여기 있는 함수는 영상 카드(dict)와 작업 폴더만 만진다. 상태 저장·작업 넣기는 jarvis(편집실 대화)가 한다.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .. import look as LK
from .. import media
from . import footclip as FC
from . import visual as V
from .state import StudioError


def order_from(n: int, drop: list[int] | None = None, order: list[int] | None = None) -> list[int]:
    """뺄 장면(drop)과 새 순서(order, 장면 번호 1부터)로 '새 차례대로 늘어놓은 예전 장면 번호(0부터)'를 만든다.

    order 에 빠진 장면은 원래 순서대로 뒤에 붙인다(대표님이 몇 개만 말해도 나머지가 사라지지 않게).
    drop 이 order 보다 앞선다. 바뀐 게 없으면 빈 목록."""
    gone = {int(x) - 1 for x in (drop or []) if isinstance(x, (int, float)) and 1 <= int(x) <= n}
    seq: list[int] = []
    for x in order or []:
        try:
            i = int(x) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < n and i not in gone and i not in seq:
            seq.append(i)
    rest = [i for i in range(n) if i not in gone and i not in seq]
    if seq and rest:
        # 순서를 몇 개만 말했으면(예: '3번을 맨 앞으로') 말한 장면을 그 자리에, 나머지는 원래 순서대로
        first = min(seq)
        out = [i for i in rest if i < first] + seq + [i for i in rest if i > first]
    else:
        out = seq + rest
    if out == list(range(n)):
        return []
    if not out:
        raise StudioError("장면을 모두 뺄 수는 없어요. 한 장면은 남겨 주세요.")
    return out


def describe_order(n: int, out: list[int]) -> str:
    """'3번을 뺐어요 · 순서: 2 → 1 → 4' 처럼."""
    gone = [i + 1 for i in range(n) if i not in out]
    moved = [i for i in out]
    parts = []
    if gone:
        parts.append(", ".join(f"{x}번" for x in gone) + " 장면을 뺐어요")
    kept = [i for i in range(n) if i in out]
    if moved != kept:
        parts.append("순서: " + " → ".join(f"{i + 1}" for i in moved) + "(예전 번호)")
    return " · ".join(parts)


def _move_voice(work: Path, out: list[int], n_old: int) -> None:
    """voice_XX.wav·words.json 을 새 차례로 옮긴다(이름이 겹치지 않게 잠깐 다른 이름을 거친다)."""
    exts = (".wav", ".words.json")
    tmp: list[tuple[Path, Path]] = []
    for j, i in enumerate(out):
        for ext in exts:
            src = work / f"voice_{i:02d}{ext}"
            if src.exists():
                t = work / f"_mv_{j:02d}{ext}"
                src.replace(t)
                tmp.append((t, work / f"voice_{j:02d}{ext}"))
    for i in range(n_old):                       # 뺀 장면 조각과 남은 옛 이름 정리
        for ext in exts:
            f = work / f"voice_{i:02d}{ext}"
            if f.exists():
                f.unlink()
    for t, dst in tmp:
        t.replace(dst)


def restructure(p: dict[str, Any], out: list[int], work: Path, gap: float, lead: float, tail: float) -> dict[str, Any]:
    """영상 카드 p 의 장면을 out(새 차례의 예전 번호) 대로 바꾼다. p 를 고쳐 쓰고, 목소리 조각·voice.wav 도 다시 만든다.
    돌려주는 값: {"map": {예전: 새}, "n_old", "n_new"}."""
    sc = p.get("script") or {}
    scenes = list(sc.get("scenes") or [])
    n_old = len(scenes)
    if not out or any(not 0 <= i < n_old for i in out) or len(set(out)) != len(out):
        raise StudioError("장면 번호가 맞지 않아요.")
    new_of = {old: new for new, old in enumerate(out)}
    v = p.get("voice") if isinstance(p.get("voice"), dict) else None
    if v:
        missing = [i + 1 for i in out if not (work / f"voice_{i:02d}.wav").exists()]
        if missing:
            raise StudioError(f"{', '.join(f'{x}번' for x in missing)} 장면 목소리 파일이 없어서 장면을 옮기지 못했어요. "
                              "목소리를 다시 만든 뒤에 말씀해 주세요.")
    # 1) 대본
    sc["scenes"] = [scenes[i] for i in out]
    chs = sc.get("chapters")
    if isinstance(chs, list):
        keep = []
        for c in chs:
            try:
                j = new_of.get(int(c.get("scene", 0)))
            except (TypeError, ValueError, AttributeError):
                continue
            if j is not None:
                keep.append({**c, "scene": j})
        sc["chapters"] = sorted(keep, key=lambda c: c["scene"])
    p["script"] = sc
    # 2) 연출안
    d = p.get("direction")
    if isinstance(d, dict) and d.get("scenes"):
        ds = list(d["scenes"])
        if len(ds) < n_old:                      # 모자라면 빈 칸으로 채워 같이 옮긴다
            ds += [{} for _ in range(n_old - len(ds))]
        d["scenes"] = [ds[i] for i in out]
        said = d.get("said")
        if isinstance(said, list) and len(said) >= n_old:
            d["said"] = [said[i] for i in out]
        for th in d.get("thumbs") or []:
            if isinstance(th, dict) and isinstance(th.get("scene"), int) and th["scene"] >= 0:
                th["scene"] = new_of.get(th["scene"], 0)
        d["changed"] = sorted({new_of[i] for i in out if new_of[i] != i}
                              | {new_of[i] for i in (d.get("changed") or []) if i in new_of})
        new_sig = V.script_sig(sc)
        d["sig"] = new_sig
        foot = d.get("footage")
        if isinstance(foot, dict) and foot.get("sources"):
            # 대표님 영상 고르기를 다시 하지 않게(장면을 옮겼을 뿐 붙인 영상·말은 그대로다)
            foot["sig"] = FC._sig(new_sig, list(foot["sources"]), work)
        p["direction"] = d
    # 3) 목소리 조각과 voice.wav: 새 voice.wav 를 먼저 만들어 보고(실패하면 아무것도 안 바뀐다) 조각 이름을 옮긴다
    if v:
        gaps = [0.0] * len(out) if v.get("story") else None
        tmp = work / "voice._new.wav"
        spans = media.join_clips([work / f"voice_{i:02d}.wav" for i in out], gap, lead, tail, tmp, gaps=gaps)
        _move_voice(work, out, n_old)
        tmp.replace(work / "voice.wav")
        v["spans"] = [[round(a, 3), round(b, 3)] for a, b in spans]
        v["total"] = round(spans[-1][1] + tail, 3)
        v["clips"] = [f"voice_{j:02d}.wav" for j in range(len(out))]
        p["voice"] = v
    try:
        (work / "대본.json").write_text(json.dumps(sc, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return {"map": new_of, "n_old": n_old, "n_new": len(out)}


# ---------------------------------------------------------------------- 자막·소리 모양(연출안에 적기)
def set_caption(d: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    """이 영상 자막 모양을 바꾼다(change 에 있는 칸만). 돌려주는 값: 새 자막 값."""
    cur = LK.clean_caption(d.get("caption"))
    cur.update(LK.clean_caption(change))
    d["caption"] = cur
    return cur


def set_mix(d: dict[str, Any], change: dict[str, Any]) -> dict[str, Any]:
    cur = LK.clean_mix(d.get("mix"))
    cur.update(LK.clean_mix(change))
    d["mix"] = cur
    return cur


def set_scene_orig(d: dict[str, Any], scenes: list[int], gain: float | None) -> list[int]:
    """장면마다 대표님 영상 원래 소리 크기(None 이면 영상 전체 값으로 되돌린다). 돌려주는 값: 바꾼 장면 번호(0부터)."""
    done = []
    for i in scenes:
        if 0 <= i < len(d.get("scenes") or []) and FC.footage_scene(d["scenes"][i]):
            if gain is None:
                d["scenes"][i].pop("orig_gain", None)
            else:
                d["scenes"][i]["orig_gain"] = round(min(LK.ORIG_MAX, max(0.0, float(gain))), 3)
            done.append(i)
    return done


def foot_scenes(d: dict[str, Any] | None) -> list[int]:
    return [i for i, s in enumerate((d or {}).get("scenes") or []) if FC.footage_scene(s)]


def look_of(cfg_video: dict[str, Any], d: dict[str, Any] | None) -> dict[str, Any]:
    return LK.merged(cfg_video, copy.deepcopy(d or {}))
