"""대본의 형식(스키마)과 자동 점검 규칙."""
from __future__ import annotations

import re
from typing import Any

SCENE_KINDS = ["hook", "point", "item", "myth", "fact", "cta"]
RISKS = ["low", "medium", "high"]

# 화면 글자 수 한도 (강조 표시 * 제외)
SHOW_MAX = 26
HOOK_MAX = 24
SAY_MAX = 95
SAY_MAX_LONG = 320          # 가로 롱폼(0.5.1)은 장면 하나에 1~3문장
TITLE_MAX = 45

SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": f"유튜브 제목, {TITLE_MAX}자 이내, 과장 금지"},
        "hook": {"type": "string", "description": f"첫 화면 큰 글씨, {HOOK_MAX}자 이내, 강조할 단어는 *단어*"},
        "format": {"type": "string", "enum": ["qa", "checklist", "myth"]},
        "scenes": {
            "type": "array",
            "description": "장면 5~9개. 첫 장면은 hook, 마지막 장면은 cta",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": SCENE_KINDS},
                    "say": {"type": "string", "description": f"내레이션 한두 문장, {SAY_MAX}자 이내, 해요체"},
                    "show": {"type": "string", "description": f"화면 핵심 문구, {SHOW_MAX}자 이내, 강조는 *단어*"},
                    "source": {"type": "integer", "description": "근거 자료 번호(sources 배열 위치), 없으면 -1"},
                },
                "required": ["kind", "say", "show", "source"],
                "additionalProperties": False,
            },
        },
        "description": {"type": "string", "description": "영상 설명 3~5줄"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "publisher": {"type": "string"},
                    "title": {"type": "string"},
                    "url": {"type": "string"},
                },
                "required": ["publisher", "title", "url"],
                "additionalProperties": False,
            },
        },
        "as_of": {"type": "string", "description": "정보 기준일 YYYY-MM-DD"},
        "risk": {"type": "string", "enum": RISKS},
        "risk_reasons": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "title", "hook", "format", "scenes", "description",
        "hashtags", "sources", "as_of", "risk", "risk_reasons",
    ],
    "additionalProperties": False,
}

REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "fix", "block"]},
        "risk": {"type": "string", "enum": RISKS},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "scene": {"type": "integer"},
                    "problem": {"type": "string"},
                    "suggestion": {"type": "string"},
                },
                "required": ["scene", "problem", "suggestion"],
                "additionalProperties": False,
            },
        },
        "check_points": {
            "type": "array",
            "items": {"type": "string"},
            "description": "대표님이 승인할 때 확인할 점 1~3개",
        },
    },
    "required": ["verdict", "risk", "issues", "check_points"],
    "additionalProperties": False,
}


def plain(text: str) -> str:
    """강조 표시(*)를 뺀 글자."""
    return text.replace("*", "")


def visible_len(text: str) -> int:
    return len(plain(text).replace("\n", ""))


def script_schema(shape: str = "short") -> dict[str, Any]:
    """영상 형태에 맞는 대본 틀(가로 롱폼은 장면이 많고 내레이션이 길다)."""
    if shape != "long":
        return SCRIPT_SCHEMA
    import copy

    sch = copy.deepcopy(SCRIPT_SCHEMA)
    sch["properties"]["scenes"]["description"] = ("장면 12~40개(6~10분). 첫 장면은 hook, 마지막 장면은 cta. "
                                                  "중간 장면은 point·item·myth·fact 로 이야기를 이어 간다")
    sch["properties"]["scenes"]["items"]["properties"]["say"]["description"] = (
        f"내레이션 1~3문장, {SAY_MAX_LONG}자 이내, 해요체")
    return sch


NO_SOURCES = "확인이 필요한 주제인데 근거 자료가 없어요."   # 0.6.3 보완부터 막지 않는다(아래 validate 참고)


def tidy(script: dict[str, Any], today: str = "") -> dict[str, Any]:
    """기계적으로 고칠 수 있는 형식 문제는 막지 않고 고친다(0.7.2, 2026-12-11 쭉쭉언니).

    회의에서 확정한 대본을 옮기다가 '6번 장면이 없는 근거 자료를 가리켜요'로 세 번 다 실패해서 제작이 멈췄다.
    대표님 방침(2026-12-08): 근거 자료 때문에 막지 않는다. 그래서
    - 주소가 http(s)가 아닌 근거 자료는 빼고, 장면이 가리키는 번호를 맞춘다. 없는 자료를 가리키면 표시만 뗀다(-1).
    - 화면 글자의 강조 표시(*)가 짝이 안 맞으면 표시만 뗀다(글자는 그대로).
    - 기준일 모양이 틀리면 오늘 날짜로.
    말(say)과 화면 글자 내용은 바꾸지 않는다. 고친 같은 대본(dict)을 돌려준다."""
    srcs = script.get("sources") if isinstance(script.get("sources"), list) else []
    keep: list[Any] = []
    remap: dict[int, int] = {}
    for i, s in enumerate(srcs):
        if isinstance(s, dict) and str(s.get("url", "")).startswith(("http://", "https://")):
            remap[i] = len(keep)
            keep.append(s)
    script["sources"] = keep
    for sc in script.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        src = sc.get("source", -1)
        sc["source"] = remap.get(src, -1) if isinstance(src, int) and not isinstance(src, bool) and src >= 0 else -1
        show = sc.get("show")
        if isinstance(show, str) and show.count("*") % 2:
            sc["show"] = show.replace("*", "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(script.get("as_of") or "")):
        from datetime import date

        script["as_of"] = today or date.today().isoformat()
    return script


def validate(script: dict[str, Any], shape: str = "short") -> list[str]:
    """형식 문제 목록. 빈 목록이면 통과."""
    problems: list[str] = []
    scenes = script.get("scenes") or []
    lo, hi = (8, 60) if shape == "long" else (4, 10)
    say_max = SAY_MAX_LONG if shape == "long" else SAY_MAX
    if not lo <= len(scenes) <= hi:
        problems.append(f"장면 수가 {len(scenes)}개예요({lo}~{hi}개).")
    if scenes and scenes[0].get("kind") != "hook":
        problems.append("첫 장면이 hook이 아니에요.")
    if scenes and scenes[-1].get("kind") != "cta":
        problems.append("마지막 장면이 cta가 아니에요.")
    if visible_len(script.get("title", "")) > TITLE_MAX:
        problems.append("제목이 너무 길어요.")
    if visible_len(script.get("hook", "")) > HOOK_MAX:
        problems.append("첫 화면 문구가 너무 길어요.")
    n_sources = len(script.get("sources") or [])
    for i, sc in enumerate(scenes):
        if visible_len(sc.get("show", "")) > SHOW_MAX:
            problems.append(f"{i + 1}번 장면 화면 문구가 {visible_len(sc['show'])}자예요({SHOW_MAX}자 이내).")
        if len(sc.get("say", "")) > say_max:
            problems.append(f"{i + 1}번 장면 내레이션이 너무 길어요.")
        if not sc.get("say", "").strip():
            problems.append(f"{i + 1}번 장면 내레이션이 비어 있어요.")
        src = sc.get("source", -1)
        if src is not None and (not isinstance(src, int) or src >= n_sources):
            problems.append(f"{i + 1}번 장면이 없는 근거 자료를 가리켜요.")
        if (sc.get("show", "").count("*") % 2) != 0:
            problems.append(f"{i + 1}번 장면 강조 표시(*)가 짝이 안 맞아요.")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", script.get("as_of", "")):
        problems.append("기준일 형식이 YYYY-MM-DD가 아니에요.")
    # 0.6.3 보완(2026-12-08 대표님 지시): '근거 자료 없음'으로는 어디서도 막지 않는다(대본 쓰기·회의 대본·편집실 고치기·
    # 대본 칸 수정 모두). 현장 경험 이야기라 붙일 자료가 없을 때가 많다. 영상 점검의 '근거 자료' 칸이 참고로만 알린다
    for s in script.get("sources") or []:
        if not str(s.get("url", "")).startswith(("http://", "https://")):
            problems.append(f"근거 자료 주소가 이상해요: {s.get('url')}")
    return problems


def banned_hits(script: dict[str, Any], phrases: list[str]) -> list[str]:
    text = " ".join(
        [script.get("title", ""), script.get("hook", ""), script.get("description", "")]
        + [sc.get("say", "") + " " + sc.get("show", "") for sc in script.get("scenes", [])]
    )
    flat = plain(text).replace(" ", "")
    hits = []
    for p in phrases:
        if p.replace(" ", "") in flat:
            hits.append(p)
    return hits


def narration(script: dict[str, Any]) -> str:
    return " ".join(sc.get("say", "") for sc in script.get("scenes", []))


def _grams(text: str, n: int = 3) -> set[str]:
    t = re.sub(r"\s+", "", text)
    return {t[i : i + n] for i in range(max(0, len(t) - n + 1))}


def similarity(a: str, b: str) -> float:
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def max_similarity(text: str, others: list[str]) -> float:
    return max((similarity(text, o) for o in others), default=0.0)


def split_highlight(text: str) -> list[tuple[str, bool]]:
    """'*산재*는 70%' → [('산재', True), ('는 70%', False)]"""
    parts: list[tuple[str, bool]] = []
    on = False
    for chunk in text.split("*"):
        if chunk:
            parts.append((chunk, on))
        on = not on
    return parts
