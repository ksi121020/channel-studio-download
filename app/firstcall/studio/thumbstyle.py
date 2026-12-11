"""채널 썸네일 디자인·규칙·학습(0.7.1, 2026-12-11 대표님).

채널마다 원하는 썸네일이 달라서, 묶음마다 data/studio/thumb.json 에 아래를 둔다.
  design    고른 디자인(thumbs.DESIGNS 가운데 하나). 비어 있으면 가운데 큰 글자형
  rules     이 채널 썸네일 규칙(한 줄씩). 대표님이 적은 것 + 고치라고 한 말에서 배운 것
  ref_notes 참고 썸네일(다른 채널 사진)을 Claude 가 보고 뽑은 디자인 설명
  refs      올린 참고 썸네일 파일 이름(output/_thumb/ 아래)
  history   고른 기록(어느 디자인을 골랐는지)과 고쳐 달라고 한 말
  suggest   다른 디자인을 계속 고를 때 '바꿀까요?' 물어볼 것
  samples   이 채널 주제로 그린 디자인 견본(output/_thumb/ 아래)
연출 감독(Claude)은 썸네일 후보 3장 가운데 2장을 이 디자인으로, 1장은 다른 디자인으로 짠다.
"""
from __future__ import annotations

import secrets
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import thumbs as T
from .state import StudioError, read_json, write_json

FILE = "thumb.json"
FOLDER = "_thumb"                 # output/_thumb/: 견본·참고 썸네일·디자인 그림(화면에서 /files/_thumb/ 로 본다)
MAX_RULES = 12
MAX_HISTORY = 40
MAX_REFS = 6
SUGGEST_AFTER = 2                 # 최근 3번 가운데 같은 다른 디자인을 2번 고르면 바꿀지 묻는다
_LOCK = threading.Lock()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def path(data_dir: Path) -> Path:
    return Path(data_dir) / "studio" / FILE


def folder(output_dir: Path) -> Path:
    f = Path(output_dir) / FOLDER
    f.mkdir(parents=True, exist_ok=True)
    return f


def blank() -> dict[str, Any]:
    return {"version": 1, "design": "", "rules": [], "ref_notes": "", "refs": [], "history": [], "suggest": None,
            "samples": {}}


def load(data_dir: Path) -> dict[str, Any]:
    d = read_json(path(data_dir), None)
    out = blank()
    if isinstance(d, dict):
        out.update({k: v for k, v in d.items() if k in out})
    out["design"] = out["design"] if out["design"] in T.DESIGNS else ""
    out["rules"] = clean_rules(out.get("rules"))
    out["refs"] = [str(x) for x in out.get("refs") or [] if isinstance(x, str)][:MAX_REFS]
    out["history"] = [x for x in out.get("history") or [] if isinstance(x, dict)][-MAX_HISTORY:]
    if not isinstance(out.get("suggest"), dict) or out["suggest"].get("design") not in T.DESIGNS:
        out["suggest"] = None
    if not isinstance(out.get("samples"), dict):
        out["samples"] = {}
    out["ref_notes"] = str(out.get("ref_notes") or "")[:1500]
    return out


def save(data_dir: Path, d: dict[str, Any]) -> dict[str, Any]:
    write_json(path(data_dir), d)
    return d


def update(data_dir: Path, fn: Any) -> dict[str, Any]:
    """읽고 고치고 쓰기를 한 번에(동시에 고쳐도 한쪽이 사라지지 않게)."""
    with _LOCK:
        d = load(data_dir)
        fn(d)
        return save(data_dir, d)


def design_of(d: dict[str, Any] | None) -> str:
    return T.clean_design((d or {}).get("design"))


def clean_rules(value: Any) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").splitlines()
    out: list[str] = []
    for x in items:
        line = " ".join(str(x or "").replace("•", " ").split()).lstrip("-·* ").strip()
        if line and line not in out:
            out.append(line[:120])
    return out[:MAX_RULES]


def set_design(data_dir: Path, design: str) -> dict[str, Any]:
    if design not in T.DESIGNS:
        raise StudioError("모르는 썸네일 디자인이에요.")

    def fn(d: dict[str, Any]) -> None:
        d["design"] = design
        d["design_at"] = now_iso()
        if (d.get("suggest") or {}).get("design") == design:
            d["suggest"] = None
        d["history"] = (d.get("history") or []) + [{"at": now_iso(), "kind": "design", "design": design}]
        d["history"] = d["history"][-MAX_HISTORY:]
    return update(data_dir, fn)


def set_rules(data_dir: Path, rules: Any) -> dict[str, Any]:
    def fn(d: dict[str, Any]) -> None:
        d["rules"] = clean_rules(rules)
        d["rules_at"] = now_iso()
    return update(data_dir, fn)


def record_pick(data_dir: Path, pid: str, items: list[dict[str, Any]], chosen: int, pick: int) -> dict[str, Any]:
    """영상 카드에서 썸네일을 고른 기록. 다른 디자인을 계속 고르면 '바꿀까요?'를 만든다."""
    if not 0 <= chosen < len(items):
        return load(data_dir)
    got = T.clean_design(items[chosen].get("design"), "")
    rec = T.clean_design(items[pick].get("design"), "") if 0 <= pick < len(items) else ""

    def fn(d: dict[str, Any]) -> None:
        mine = design_of(d) if d.get("design") else T.DEFAULT_DESIGN
        hist = (d.get("history") or []) + [{"at": now_iso(), "kind": "pick", "pid": pid, "design": got,
                                            "rec": rec, "i": chosen, "text": str(items[chosen].get("text") or "")[:60]}]
        d["history"] = hist[-MAX_HISTORY:]
        if not got or got == mine:
            return
        picks = [h for h in d["history"] if h.get("kind") == "pick"][-3:]
        same = sum(1 for h in picks if h.get("design") == got)
        declined = (d.get("declined") or {}).get(got, 0)
        if same >= SUGGEST_AFTER and declined < 2:
            d["suggest"] = {"design": got, "count": same, "at": now_iso()}
    return update(data_dir, fn)


def answer_suggest(data_dir: Path, accept: bool) -> dict[str, Any]:
    d = load(data_dir)
    sug = d.get("suggest") or {}
    if not sug.get("design"):
        raise StudioError("바꿀지 물어본 디자인이 없어요.")
    if accept:
        return set_design(data_dir, sug["design"])

    def fn(x: dict[str, Any]) -> None:
        dec = dict(x.get("declined") or {})
        dec[sug["design"]] = int(dec.get(sug["design"], 0)) + 1
        x["declined"] = dec
        x["suggest"] = None
    return update(data_dir, fn)


def record_ask(data_dir: Path, pid: str, text: str) -> dict[str, Any]:
    """'썸네일 고쳐 줘' 한 말을 남긴다(규칙을 배울 재료)."""
    text = " ".join(str(text or "").split())[:300]
    if not text:
        return load(data_dir)

    def fn(d: dict[str, Any]) -> None:
        d["history"] = ((d.get("history") or []) + [{"at": now_iso(), "kind": "ask", "pid": pid, "text": text}])[-MAX_HISTORY:]
    return update(data_dir, fn)


LEARN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "rules": {"type": "array", "items": {"type": "string"},
                  "description": "이 채널 썸네일에 앞으로도 계속 지킬 규칙(한국어, 한 줄씩, 많아야 8개)"},
        "changed": {"type": "boolean", "description": "규칙이 바뀌었는지"},
    },
    "required": ["rules", "changed"],
    "additionalProperties": False,
}


def learn(brain: Any, data_dir: Path, text: str) -> list[str]:
    """고쳐 달라고 한 말에서 '앞으로도 계속' 지킬 것만 골라 채널 규칙에 더한다. 바뀐 규칙을 돌려준다."""
    d = load(data_dir)
    text = " ".join(str(text or "").split())[:300]
    if not text:
        return d["rules"]
    out = brain.ask_json(
        "너는 유튜브 채널의 썸네일 디자인 규칙을 관리한다. 대표님이 이번 영상 썸네일을 고쳐 달라고 한 말을 보고, "
        "이 채널 썸네일에 앞으로도 계속 적용할 취향만 규칙으로 남긴다.\n"
        "- 이번 영상에만 해당하는 것(이번 글자 내용, 이 영상의 숫자·주제)은 규칙으로 만들지 않는다.\n"
        "- 글자 크기·색·위치, 인물·표정, 꼬리표, 배경, 분위기처럼 디자인 취향은 규칙으로 남긴다.\n"
        "- 지금 규칙과 부딪히면 새 말을 따른다. 같은 뜻은 하나로 합친다. 많아야 8개, 한 줄씩 짧게.",
        f"채널 디자인: {T.name_of(design_of(d))}\n지금 규칙:\n" + ("\n".join(f"- {r}" for r in d["rules"]) or "(없음)")
        + f"\n\n이번에 한 말: {text}",
        LEARN_SCHEMA, effort="low")
    rules = clean_rules(out.get("rules"))[:8]
    if out.get("changed") and rules != d["rules"]:
        set_rules(data_dir, rules)
        return rules
    return d["rules"]


def spec(d: dict[str, Any] | None) -> dict[str, Any]:
    """연출 감독에게 넘길 이 채널 썸네일 설정."""
    d = d or {}
    return {"design": design_of(d), "chosen": bool(d.get("design")), "rules": clean_rules(d.get("rules")),
            "ref_notes": str(d.get("ref_notes") or "")[:1500]}


def ref_target(output_dir: Path, name: str) -> Path:
    ext = Path(name or "").suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        raise StudioError("참고 썸네일은 사진(jpg·png·webp)만 올릴 수 있어요.")
    return folder(output_dir) / f"ref_{datetime.now():%m%d_%H%M%S}_{secrets.token_hex(2)}{'.jpg' if ext == '.jpeg' else ext}"


def add_ref(data_dir: Path, file: Path) -> dict[str, Any]:
    def fn(d: dict[str, Any]) -> None:
        refs = [x for x in d.get("refs") or [] if x != file.name] + [file.name]
        d["refs"] = refs[-MAX_REFS:]
    return update(data_dir, fn)


def remove_ref(data_dir: Path, output_dir: Path, name: str) -> dict[str, Any]:
    name = Path(str(name or "")).name
    if not name.startswith("ref_"):
        raise StudioError("지울 참고 썸네일을 찾지 못했어요.")

    def fn(d: dict[str, Any]) -> None:
        d["refs"] = [x for x in d.get("refs") or [] if x != name]
    out = update(data_dir, fn)
    (folder(output_dir) / name).unlink(missing_ok=True)
    return out


REF_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "notes": {"type": "string", "description": "참고 썸네일들의 공통 디자인(글자 위치·크기·색·테두리, 인물·표정, 꼬리표·카드, 배경·분위기). 한국어 3~6줄"},
        "design": {"type": "string", "enum": list(T.DESIGNS), "description": "가장 가까운 디자인"},
        "rules": {"type": "array", "items": {"type": "string"}, "description": "썸네일을 만들 때 지킬 규칙 3~6개(한국어, 한 줄씩)"},
    },
    "required": ["notes", "design", "rules"],
    "additionalProperties": False,
}


def analyze_refs(brain: Any, data_dir: Path, output_dir: Path) -> dict[str, Any]:
    """올린 참고 썸네일을 Claude 가 보고 디자인을 뽑는다. 가장 가까운 디자인은 '바꿀까요?'로 묻는다."""
    import base64

    from PIL import Image

    d = load(data_dir)
    files = [folder(output_dir) / x for x in d["refs"] if (folder(output_dir) / x).is_file()]
    if not files:
        raise StudioError("참고 썸네일을 먼저 올려 주세요.")
    content: list[dict[str, Any]] = []
    for f in files[:MAX_REFS]:
        try:
            with Image.open(f) as im:
                im = im.convert("RGB")
                im.thumbnail((1024, 1024))
                tmp = f.with_suffix(".look.jpg")
                im.save(tmp, quality=85)
            data = base64.b64encode(tmp.read_bytes()).decode("ascii")
            tmp.unlink(missing_ok=True)
        except Exception:
            continue
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}})
    if not content:
        raise StudioError("참고 썸네일을 읽지 못했어요. 다른 사진으로 올려 주세요.")
    names = "\n".join(f"- {k}: {T.NAMES[k]} — {T.DESCS[k]}" for k in T.DESIGNS)
    content.append({"type": "text", "text": (
        f"위 사진 {len(content)}장은 대표님이 '이런 썸네일이 좋다'며 올린 참고 썸네일이다. 공통 디자인을 뽑아라.\n"
        "글자 내용(무슨 말인지)이 아니라 디자인(글자 위치·크기·색·테두리, 인물·표정, 꼬리표·카드, 배경·분위기)만 본다.\n"
        f"우리 프로그램이 만들 수 있는 디자인:\n{names}")})
    out = brain.ask_json_msgs("너는 유튜브 썸네일 디자이너다. 참고 썸네일의 디자인을 우리 프로그램 규칙으로 옮긴다.",
                              [{"role": "user", "content": content}], REF_SCHEMA, effort="medium")
    notes = " ".join(str(out.get("notes") or "").split())[:1500]
    near = out.get("design") if out.get("design") in T.DESIGNS else ""
    new_rules = clean_rules(out.get("rules"))[:6]

    def fn(x: dict[str, Any]) -> None:
        x["ref_notes"] = notes
        x["ref_at"] = now_iso()
        merged = clean_rules(list(x.get("rules") or []) + new_rules)
        x["rules"] = merged
        if near and near != design_of(x):
            x["suggest"] = {"design": near, "count": 0, "at": now_iso(), "from": "ref"}
    return update(data_dir, fn)


def view(d: dict[str, Any], has_key: bool) -> dict[str, Any]:
    """화면에 보낼 모양."""
    design = design_of(d)
    return {
        "design": design, "chosen": bool(d.get("design")), "name": T.name_of(design),
        "designs": [{"id": k, "name": T.NAMES[k], "desc": T.DESCS[k]} for k in T.DESIGNS],
        "rules": d.get("rules") or [], "ref_notes": d.get("ref_notes") or "", "refs": d.get("refs") or [],
        "suggest": ({**d["suggest"], "name": T.name_of(d["suggest"]["design"])} if d.get("suggest") else None),
        "samples": d.get("samples") or {}, "has_key": has_key, "folder": FOLDER,
        "picks": sum(1 for h in d.get("history") or [] if h.get("kind") == "pick"),
        "asks": [h.get("text") for h in d.get("history") or [] if h.get("kind") == "ask"][-5:],
    }
