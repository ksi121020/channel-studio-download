"""영상 한 편을 단계별로 만든다: 기획 → 대본 → 목소리 → 편집 → 검수 → 예약.

단계마다 결과를 저장하고 대표님의 '좋아요'를 기다린다. 앞 단계를 다시 만들면 뒤 단계 결과는 지운다.
"""
from __future__ import annotations

import copy
import json
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path
from typing import Any

from .. import compliance, media, qa, render2, youtube
from . import footclip as FC
from . import visual as V
from .. import script as S
from ..scheduler import next_slot
from ..store import FAILED as LEGACY_FAILED
from ..store import SCHEDULED, TEST, Store
from .state import (APPROVED, DEFAULT_VOICE_SPEED, FORMATS, IDLE, LAUNCH_DEFAULT, READY, RUNNING, STAGE_KO, STAGES,
                    THUMB_FRONT_DEFAULT, StudioError, StudioState, clean_speed, clean_thumb_front, now_iso)

LEAD_SECONDS, TAIL_SECONDS = 0.15, 0.7
SHORTS_LIMIT = 179
RISK_ORDER = {"low": 0, "medium": 1, "high": 2}
# 0.5.5: '대표님이 직접 확인할 것'(손으로 체크하는 칸)과 '전문가 확인'은 없앴다. 자동으로 돌아가야 해서
#        검수는 프로그램이 스스로 보는 항목만 남기고, 올리면 안 되는 것(block)만 멈춘다(2026-12-06 대표님 요청)
# 단계마다 만들어 내는 자료(앞 단계를 다시 하면 지운다)
DERIVED = {"plan": ["research"], "script": ["script", "review", "risk", "banned", "review_stale", "law"],
           "voice": ["voice", "direction", "board"], "edit": ["video", "thumbs"],
           "check": ["checks", "ticks", "disclosure"], "schedule": []}


# ---------------------------------------------------------------------- 공통
def ko_time(dt: datetime, year: bool = False) -> str:
    """2026년 12월 1일 19:00 (앞자리 0 없이)."""
    text = f"{dt.month}월 {dt.day}일 {dt:%H:%M}"
    return f"{dt.year}년 {text}" if year else text


def mark(p: dict[str, Any], stage: str, state: str, **kw: Any) -> None:
    p["stages"][stage].update(state=state, at=now_iso(), **kw)


def reset_after(p: dict[str, Any], stage: str) -> None:
    """stage 뒤 단계를 처음으로 돌리고 그 결과물을 지운다."""
    for s in STAGES[STAGES.index(stage) + 1:]:
        p["stages"][s].update(state=IDLE, error="", note="")
        for key in DERIVED[s]:
            p.pop(key, None)


def uploaded(p: dict[str, Any]) -> bool:
    """예약 단계를 마쳤는지(유튜브에 올렸거나, 유튜브를 쓰지 않는 묶음에서 마무리했거나)."""
    up = p.get("upload") or {}
    return bool(up.get("youtube_id") or up.get("skipped"))


def law_extra(cfg: dict[str, Any]) -> list[tuple[str, str]]:
    """대본 말고도 게시물에 함께 나가는 글(설명란 끝 문구, 문의처 이름)."""
    ch = cfg.get("channel") or {}
    return [("설명란 끝 문구", str(ch.get("description_footer") or "")),
            ("문의처 이름", str(ch.get("open_chat_name") or "") if ch.get("open_chat_url") else "")]


MEETING_OK = "meeting"          # 검수 판정 자리에 쓰는 값: 대표님이 대본 회의에서 확정한 대본


def confirmed(p: dict[str, Any]) -> bool:
    """대표님이 확정한 대본인지(회의에서 확정한 대본을 그대로 옮겼거나, 그 대본을 대표님이 직접 고쳤다).
    이런 대본은 중간 검수 없이 바로 만든다(2026-12-05 대표님 요청)."""
    return (p.get("review") or {}).get("verdict") == MEETING_OK


def _meeting_review(sc: dict[str, Any]) -> dict[str, Any]:
    return {"verdict": MEETING_OK, "risk": sc.get("risk", "low"), "issues": [],
            "summary": "대본 회의에서 대표님이 확정한 대본이라 중간 검수 없이 바로 만들어요"}


def work_dir(app: Any, pid: str) -> Path:
    d = app.paths.output / pid
    d.mkdir(parents=True, exist_ok=True)
    return d


def _others(app: Any, state: StudioState, pid: str) -> tuple[list[str], list[str]]:
    """다른 영상들의 내레이션(중복 검사용)과 제목(겹치지 않게)."""
    narrs: list[str] = []
    titles: list[str] = []
    for it in Store(app.paths.state).items:
        if it.get("script") and it.get("status") not in (TEST, LEGACY_FAILED) and it.get("id") != pid:
            narrs.append(S.narration(it["script"]))
            titles.append(it["script"].get("title", ""))
    for q in state.projects():
        if q["id"] != pid and q.get("script"):
            narrs.append(S.narration(q["script"]))
            titles.append(q["script"].get("title", ""))
    return narrs, titles


# ---------------------------------------------------------------------- 1. 기획(자료 조사)
def plan(app: Any, state: StudioState, pid: str, job: Any, **_: Any) -> None:
    p = state.project(pid)
    work = work_dir(app, pid)
    memos = app.memos() + ([p["memo"]] if p.get("memo") else [])
    request = "\n".join(p["stages"]["plan"].get("feedback") or [])
    job.step(0.15, "자료를 찾는 중이에요(웹 검색, 1~2분)")
    res = app.brain.research(p["title"], p.get("pillar", ""), p.get("kind", "자체"), memos, request)
    cites = list(res.get("citations") or [])
    (work / "조사자료.md").write_text(
        res["notes"] + "\n\n" + "\n".join(f"- {c.get('title', '')} {c.get('url', '')}" for c in cites),
        encoding="utf-8")

    def done(p: dict[str, Any]) -> None:
        p["research"] = {"notes": res["notes"], "citations": cites}
        mark(p, "plan", READY, error="", note=f"근거 자료 {len(cites)}개")

    state.update_project(pid, done)


# ---------------------------------------------------------------------- 2. 대본
def _letters(text: str) -> str:
    """글자와 숫자만 남긴다(띄어쓰기·문장부호·화면 기호를 빼고 견주려고)."""
    import re

    return re.sub(r"[^0-9A-Za-z가-힣]", "", S.plain(text or ""))


CARD_TAG = __import__("re").compile(r"\[\s*(화면|자막|말|내레이션|나레이션|대사)\s*\]\s*")


def split_card(card: str) -> tuple[str, str]:
    """회의 카드 '[화면] 물 0방울 [말] 물 한 모금…' → (읽을 말, 화면 글자). 표시가 없으면 (카드 전체, '')."""
    parts = CARD_TAG.split(card or "")
    if len(parts) == 1:
        return (card or "").strip(), ""
    say, show = [], []
    if parts[0].strip():
        say.append(parts[0].strip())
    for tag, text in zip(parts[1::2], parts[2::2]):
        (show if tag in ("화면", "자막") else say).append(text.strip())
    return " ".join(x for x in say if x), " / ".join(x for x in show if x)


def verbatim_problems(sc: dict[str, Any], cards: list[str]) -> list[str]:
    """회의에서 확정한 카드 글이 내레이션(say)에 그대로 들어갔는지. 다르면 고칠 점을 돌려준다."""
    want, got = _letters("".join(cards)), _letters("".join(s.get("say", "") for s in sc.get("scenes") or []))
    if want == got:
        return []
    for i, c in enumerate(cards):                  # 처음 어긋난 카드를 짚어 준다
        piece = _letters(c)
        if piece and piece not in got:
            return [f"{i + 1}번 카드 글이 바뀌었거나 빠졌어요. 카드 글을 그대로 say 에 넣어 주세요: {c[:80]}"]
    return ["카드에 없는 말이 say 에 들어갔어요. 카드 글만 그대로 넣어 주세요."]


def adopt(app: Any, state: StudioState, pid: str, job: Any, research: dict[str, Any]) -> dict[str, Any]:
    """회의에서 확정한 카드 대본을 영상 대본 틀에 옮긴다(글은 바꾸지 않는다). 틀에 맞을 때까지 세 번까지."""
    p = state.project(pid)
    ms = p.get("meeting_script") or {}
    merged: list[list[Any]] = []          # [읽을 말, [화면 글자…]] — 화면만 있는 카드는 앞 카드에 붙인다
    for say, sh in (split_card(c) for c in ms.get("cards") or []):
        if say:
            merged.append([say, [sh] if sh else []])
        elif sh and merged:
            merged[-1][1].append(sh)
    cards, notes = [m[0] for m in merged], list(ms.get("notes") or [])
    shows = [(i, " / ".join(m[1])) for i, m in enumerate(merged) if m[1]]
    if shows:          # 카드에 [화면]·[말] 표시가 있으면 말은 say 에, 화면 글자는 show 에
        notes.append("카드별 화면 글자(그 장면 show 에 쓴다. 26자를 넘으면 뜻을 지키며 줄인다): "
                     + "; ".join(f"{i + 1}번 카드: {sh}" for i, sh in shows))
    fb: list[str] | None = None
    previous: dict[str, Any] | None = None
    problems: list[str] = []
    for attempt in range(3):
        job.step(0.1 + 0.25 * attempt, "회의에서 확정한 대본을 영상 대본으로 옮기는 중이에요" if attempt == 0
                 else f"틀에 맞게 다시 옮기는 중이에요({attempt + 1}번째)")
        sc = app.brain.adopt_script(p["title"], p["format"], cards, notes, research, fb, previous, shape=V.shape_of(p))
        if sc.get("format") not in FORMATS:
            sc["format"] = p["format"]
        S.tidy(sc)          # 0.7.2: 없는 근거 자료 번호·짝 안 맞는 강조 표시 같은 것은 고쳐서 넘어간다(멈추지 않는다)
        # 0.6.3 보완(2026-12-08): 대표님이 확정한 대본은 '근거 자료 없음'으로 멈추지 않는다. 현장 경험 이야기라 붙일
        # 자료가 없을 때가 많고(3편·쇼츠가 세 번 다 이걸로 멈췄다), 영상 점검의 '근거 자료' 칸이 참고로 다시 알린다
        problems = [x for x in S.validate(sc, V.shape_of(p)) if x != S.NO_SOURCES] + verbatim_problems(sc, cards)
        if not problems:
            return sc
        fb, previous = problems, sc
    raise StudioError("회의에서 확정한 대본을 영상 대본 틀에 세 번 맞춰 봤지만 안 됐어요: " + "; ".join(problems[:4])
                      + " 대본 단계에서 '수정 요청'으로 다시 쓰게 하거나, 회의에서 대본을 줄여 주세요.")


def script(app: Any, state: StudioState, pid: str, job: Any, mode: str = "write", **_: Any) -> None:
    p = state.project(pid)
    research = p.get("research") or {"notes": "", "citations": []}
    banned_list = app.cfg.get("safety", {}).get("banned_phrases", [])
    rules = app.cfg.get("compliance")            # 묶음의 법 검수 규칙
    user_fb = [x for x in (p["stages"]["script"].get("feedback") or []) if x][-1:]

    adopted = mode == "write" and bool(p.get("meeting_script")) and not user_fb
    if adopted:
        # 회의에서 확정한 대본: 새로 쓰지 않고 그대로 옮긴다. 대표님이 확정한 대본이라 중간 검수 없이 바로 만든다.
        # 대표님이 '수정 요청'을 적으면 그때부터는 다른 카드처럼 고쳐 쓰고 검수도 받는다
        sc = adopt(app, state, pid, job, research)
        review = _meeting_review(sc)      # 대표님이 회의에서 확정한 대본: 중간 검수 없이 바로 만든다
    elif mode == "review":       # 직접 고친 대본을 다시 검수만 받는다
        if not p.get("script"):
            raise StudioError("대본이 아직 없어요.")
        job.step(0.3, "고친 대본의 사실과 표현을 검수하는 중이에요")
        sc = p["script"]
        review = app.brain.review_script(sc, research)
    else:
        previous = p.get("script") if user_fb else None
        if user_fb and previous is None and p.get("meeting_script"):
            # 회의에서 확정한 대본을 옮기지 못한 카드에 수정 요청을 하면, 그 대본을 지난 초안으로 보여 주고 고쳐 쓰게 한다
            previous = {"title": p["title"], "scenes": [{"say": c} for c in p["meeting_script"].get("cards") or []]}
        limit = float(app.cfg.get("safety", {}).get("similarity_limit", 0.55))
        others, titles = _others(app, state, pid)
        fb: list[str] | None = user_fb or None
        problems: list[str] = []
        sc, review = {}, {}
        for attempt in range(3):
            job.step(0.1 + 0.27 * attempt, "대본을 쓰는 중이에요" if attempt == 0
                     else f"고칠 점을 반영해서 다시 쓰는 중이에요({attempt + 1}번째)")
            sc = app.brain.write_script(p["title"], p.get("pillar", ""), p["format"], p.get("kind", "자체"),
                                        research, titles, fb, previous=previous,
                                        **({"shape": "long"} if V.shape_of(p) == "long" else {}))
            if sc.get("format") not in FORMATS:
                sc["format"] = p["format"]
            S.tidy(sc)      # 0.7.2: 기계적으로 고칠 수 있는 형식 문제는 고쳐서 넘어간다
            problems = S.validate(sc, V.shape_of(p))
            sim = S.max_similarity(S.narration(sc), others)
            if sim > limit:
                problems.append(f"이전 영상과 내용이 {sim:.0%} 비슷해요. 다른 각도로 써 주세요.")
            if problems:
                fb, previous = user_fb + problems, sc
                continue
            hard = compliance.blocked(compliance.scan_script(sc, rules))
            if hard and attempt < 2:        # 올리면 안 되는 표현이 있으면 그 자리를 짚어서 다시 쓰게 한다
                job.step(note="쓰면 안 되는 표현이 있어서 다시 쓰는 중이에요: " + compliance.brief(hard, 2))
                fb, previous = user_fb + compliance.rewrite_requests(hard), sc
                continue
            words = S.banned_hits(sc, banned_list)
            if words and attempt < 2:       # 0.5.5: 채널에서 막아 둔 표현도 검수 단계까지 가지 않게 여기서 다시 쓴다
                job.step(note="쓰지 않기로 한 표현이 있어서 다시 쓰는 중이에요: " + ", ".join(words[:3]))
                fb, previous = user_fb + [f"다음 표현은 빼고 다른 말로 써 주세요: {', '.join(words)}"], sc
                continue
            job.step(note="사실과 표현을 검수하는 중이에요")
            review = app.brain.review_script(sc, research)
            if review.get("verdict") in ("fix", "block") and attempt < 2:
                # 0.5.5: '올리면 안 됨' 판정도 사람을 기다리지 않고 지적한 곳을 고쳐서 다시 쓴다
                problems = [f"{x.get('scene')}번 장면: {x.get('problem')} → {x.get('suggestion')}"
                            for x in review.get("issues", [])] or (
                    ["검수에서 올리면 안 된다고 했어요. 문제가 된 내용을 빼거나 사실대로 고쳐서 다시 써 주세요."]
                    if review.get("verdict") == "block" else ["검수 지적 사항을 반영해 주세요."])
                fb, previous = user_fb + problems, sc
                continue
            break
        else:
            raise StudioError("대본을 세 번 고쳐도 기준에 못 맞췄어요: " + "; ".join(problems))

    banned = S.banned_hits(sc, banned_list)
    law = compliance.scan_script(sc, rules, law_extra(app.cfg))
    risk = max(sc.get("risk", "low"), review.get("risk", "low"), key=lambda r: RISK_ORDER.get(r, 0))
    (work_dir(app, pid) / "대본.json").write_text(json.dumps(sc, ensure_ascii=False, indent=2), encoding="utf-8")
    note = {"pass": "검수 통과", "fix": "검수에서 고칠 점이 남았어요",
            "block": "검수에서 '올리면 안 됨' 판정이 나왔어요"}.get(review.get("verdict", ""), "")
    if compliance.blocked(law):
        note = "법 검수에 걸린 표현이 있어요: " + compliance.brief(compliance.blocked(law), 3)
    if adopted:
        note = ("회의에서 확정한 대본을 그대로 옮겼어요. 검수 없이 바로 만들어요. " + note).strip()

    def done(p: dict[str, Any]) -> None:
        p.update(script=sc, review=review, risk=risk, banned=banned, review_stale=False, law=law)
        p.pop("expert", None)                     # 0.5.5: 전문가 확인은 없앴다(예전 카드에 남은 값도 지운다)
        mark(p, "script", READY, error="", note=note)

    state.update_project(pid, done)


def clean_hashtags(value: Any, limit: int = 5) -> list[str]:
    """화면에서 고친 해시태그를 #이 붙은 목록으로(띄어쓰기나 쉼표로 나눈다)."""
    import re

    items = value if isinstance(value, list) else re.split(r"[\s,]+", str(value or ""))
    out: list[str] = []
    for x in items:
        x = re.sub(r"[\s#,]+", "", str(x))[:30]
        if x and "#" + x not in out:
            out.append("#" + x)
    return out[:limit]


def save_script(state: StudioState, cfg: dict[str, Any], pid: str, edited: dict[str, Any]) -> dict[str, Any]:
    """대표님이 화면에서 직접 고친 글자를 반영한다(제목, 첫 화면 문구, 장면의 말·화면 글자, 설명, 해시태그)."""
    def fn(p: dict[str, Any]) -> None:
        if uploaded(p):
            raise StudioError("이미 예약 업로드한 영상이에요.")
        cur = p.get("script")
        if not cur:
            raise StudioError("대본이 아직 없어요.")
        new = copy.deepcopy(cur)
        for key in ("title", "hook", "description"):
            if isinstance(edited.get(key), str):
                new[key] = edited[key].strip()
        if isinstance(edited.get("hashtags"), (list, str)):
            new["hashtags"] = clean_hashtags(edited["hashtags"])
        scenes = edited.get("scenes")
        if isinstance(scenes, list):
            if len(scenes) != len(new["scenes"]):
                raise StudioError("장면 수는 여기서 바꿀 수 없어요. 수정 요청으로 다시 써 주세요.")
            for old, e in zip(new["scenes"], scenes):
                for key in ("say", "show"):
                    if isinstance((e or {}).get(key), str):
                        old[key] = e[key].strip()
        S.tidy(new)
        problems = S.validate(new, V.shape_of(p))
        if problems:
            raise StudioError("고친 대본에 문제가 있어요: " + " ".join(problems))
        if new == cur:
            return
        p["script"] = new
        p["banned"] = S.banned_hits(new, cfg.get("safety", {}).get("banned_phrases", []))
        p["law"] = compliance.scan_script(new, cfg.get("compliance"), law_extra(cfg))
        if confirmed(p):                 # 대표님이 확정한 대본을 대표님이 고쳤다: 다시 검수하지 않는다
            p["review_stale"] = False
            mark(p, "script", READY, error="", note="직접 고쳤어요. 검수 없이 이대로 만들어요.")
        else:
            p["review_stale"] = True
            mark(p, "script", READY, error="", note="직접 고쳤어요. 검수를 다시 받아 주세요.")
        reset_after(p, "script")

    return state.update_project(pid, fn)


def edit_lines(state: StudioState, cfg: dict[str, Any], pid: str, lines: list[dict[str, Any]],
               force: list[int] | None = None, extra: dict[str, Any] | None = None) -> tuple[dict[str, Any], list[int], list[int]]:
    """편집실·대본 칸에서 고친 장면의 말(자막)·화면 글자를 대본에 넣는다. 목소리·연출안·영상은 지우지 않는다.

    lines: [{"i": 장면 번호(0부터), "say": 새 말, "show": 새 화면 글자}] — 하나만 있어도 된다
    force: 말은 그대로여도 화면을 지금 말에 맞게 다시 짤 장면
    extra: 대본 칸에서 함께 고친 제목·첫 화면 문구·설명·해시태그
    돌려주는 값: (카드, 말이 바뀐 장면, 화면을 다시 짤 장면). 목소리까지 만든 카드에서 다시 짤 장면이 있으면
    목소리 단계부터 '만드는 중'으로 두고(부르는 쪽이 바로 작업을 시작한다), 없으면 고친 글자만 남긴다.
    """
    out: dict[str, list[int]] = {"said": [], "redo": []}

    def fn(p: dict[str, Any]) -> None:
        if uploaded(p):
            raise StudioError("이미 예약 업로드한 영상이에요.")
        cur = p.get("script")
        if not cur:
            raise StudioError("대본이 아직 없어요.")
        new = copy.deepcopy(cur)
        n = len(new["scenes"])
        said: list[int] = []
        shown: list[int] = []
        for e in lines or []:
            try:
                i = int((e or {}).get("i"))
            except (TypeError, ValueError):
                raise StudioError("장면 번호가 맞지 않아요.") from None
            if not 0 <= i < n:
                raise StudioError("장면 번호가 맞지 않아요.")
            sc = new["scenes"][i]
            if isinstance(e.get("say"), str) and " ".join(e["say"].split()) != " ".join(str(sc.get("say") or "").split()):
                sc["say"] = e["say"].strip()
                said.append(i)
            if isinstance(e.get("show"), str) and e["show"].strip() != str(sc.get("show") or "").strip():
                sc["show"] = e["show"].strip()
                shown.append(i)
        ex = extra or {}
        for key in ("title", "hook", "description"):
            if isinstance(ex.get(key), str):
                new[key] = ex[key].strip()
        if isinstance(ex.get("hashtags"), (list, str)):
            new["hashtags"] = clean_hashtags(ex["hashtags"])
        forced = [i for i in (force or []) if isinstance(i, int) and 0 <= i < n]
        redo = sorted(set(said) | set(shown) | set(forced) | ({0} if new.get("hook") != cur.get("hook") else set()))
        for i in set(said) | set(forced):
            if i not in shown:                   # 예전 화면 글자는 새 말과 맞지 않는다: 새 말의 첫 마디로 바꾸고 연출 감독이 다시 짠다
                new["scenes"][i]["show"] = V.short_title(new["scenes"][i].get("say", ""), S.SHOW_MAX)
        S.tidy(new)
        problems = S.validate(new, V.shape_of(p))
        if problems:
            raise StudioError("고친 대본에 문제가 있어요: " + " ".join(problems))
        if new == cur and not redo:
            return
        law = compliance.scan_script(new, cfg.get("compliance"), law_extra(cfg))
        hard = compliance.blocked(law)
        p["script"] = new
        p["banned"] = S.banned_hits(new, cfg.get("safety", {}).get("banned_phrases", []))
        p["law"] = law
        built = isinstance(p.get("voice"), dict) and bool(p.get("direction")) and "footage" not in p \
            and (p["stages"]["voice"]["state"] in (READY, APPROVED) or bool(p.get("pending_redo")))
        if not built:                            # 목소리를 만들기 전이면 예전처럼: 뒤 단계는 처음부터 만든다
            if confirmed(p):
                p["review_stale"] = False
                mark(p, "script", READY, error="", note="직접 고쳤어요. 검수 없이 이대로 만들어요.")
            else:
                p["review_stale"] = True
                mark(p, "script", READY, error="", note="직접 고쳤어요. 검수를 다시 받아 주세요.")
            reset_after(p, "script")
            return
        # 목소리까지 만든 카드: 다시 만들 장면을 모아 둔다(법 검수에 걸려 멈췄다가 고쳐도 앞에 고친 장면까지 함께 만든다)
        pend_said = sorted(set(p.get("pending_said") or []) | set(said))
        pend_redo = sorted(set(p.get("pending_redo") or []) | set(redo))
        if not pend_redo:                        # 제목·설명만 고쳤다: 영상은 그대로
            # 0.6.3 보완(2026-12-08): 연출안 표식도 새 대본에 맞춘다. 안 맞추면 다음에 목소리·영상 단계를 돌릴 때
            # '대본이 바뀌었다'며 연출을 처음부터 다시 짜서, 넣어 둔 사진이 빠지고 그림을 전부 새로 그렸다
            if isinstance(p.get("direction"), dict) and p["direction"].get("sig") == V.script_sig(cur):
                p["direction"]["sig"] = V.script_sig(new)
            return
        p["pending_said"], p["pending_redo"] = pend_said, pend_redo
        for s in STAGES[STAGES.index("voice"):]:
            p["stages"][s].update(state=IDLE, error="", note="")
        for s in ("check", "schedule"):
            for key in DERIVED[s]:
                p.pop(key, None)
        if hard:                                 # 걸린 표현을 고칠 때까지 다시 만들지 않는다(자동 제작도 여기서 멈춘다)
            p["review_stale"] = not confirmed(p)
            mark(p, "script", READY, error="", note="법 검수에 걸린 표현이 있어요: " + compliance.brief(hard, 3)
                 + ". 고치면 고친 장면을 이어서 만들어요.")
            return
        if confirmed(p):
            p["review_stale"] = False
            mark(p, "script", APPROVED, error="", note="대표님이 자막을 고쳤어요. 확정한 대본이라 검수 없이 이어서 만들어요.")
        else:
            p["review_stale"] = True
            mark(p, "script", READY, error="", note="대표님이 자막을 고쳤어요. 고친 대본을 검수하고 이어서 만들어요.")
        mark(p, "voice", RUNNING, error="", note="")
        out["said"], out["redo"] = pend_said, pend_redo

    p = state.update_project(pid, fn)
    return p, out["said"], out["redo"]


# ---------------------------------------------------------------------- 3. 목소리
def speed_of(p: dict[str, Any], settings: dict[str, Any] | None = None) -> float:
    """이 영상의 목소리 빠르기(배).

    편집실에서 이 영상에 정한 값 → 이미 만든 목소리의 빠르기(0.5.1 앞에 만든 목소리는 1배) → 채널 기본값(처음 만들 때).
    """
    sp = clean_speed(p.get("voice_speed"))
    if sp:
        return sp
    if isinstance(p.get("voice"), dict):
        return clean_speed(p["voice"].get("speed", 1.0)) or 1.0
    return clean_speed((settings or {}).get("voice_speed")) or DEFAULT_VOICE_SPEED


def voice(app: Any, state: StudioState, pid: str, job: Any, scene: int | None = None, mode: str = "write",
          only: list[int] | None = None, **_: Any) -> None:
    """목소리를 만든다. 0.6.2: 일레븐랩스는 대본 전체를 한 번에 이어 읽고 장면마다 자른다(Voice.story).
    그 밖의 목소리는 장면마다 읽어 이어 붙인다. only: 자막을 고친 줄(이어 읽기는 그 줄이 든 묶음을 통째로 새로 읽고,
    장면마다 읽기는 그 줄만 새로 읽는다)."""
    p = state.project(pid)
    sc = p["script"]
    work = work_dir(app, pid)
    vcfg = app.cfg.get("voice", {})
    scenes = sc["scenes"]
    clips: list[Path] = []
    fresh = mode == "fresh"                      # '목소리 다시 만들기'에 요청을 적었으면 모두 새로 읽힌다
    speed = speed_of(p, state.settings())
    prev = p.get("voice") if isinstance(p.get("voice"), dict) else None
    # 빠르기를 바꿨으면 한 장면만 고칠 때도 모든 줄을 같은 빠르기로 다시 다듬는다(한 영상 안에서 빠르기가 섞이지 않게)
    redo_all = prev is not None and abs((clean_speed(prev.get("speed", 1.0)) or 1.0) - speed) > 1e-6
    kept = made = 0
    gap = float(vcfg.get("gap_seconds", 0.22)) / speed
    gaps: list[float] | None = None
    story_note = ""
    # 0.6.2: 대본 전체를 한 번에 이어 읽고 장면마다 자른다(장면마다 따로 읽으면 문장마다 높낮이·빠르기가 달라 AI처럼 들린다).
    #        말을 고친 줄·다시 읽을 장면이 있으면 그 줄이 든 묶음을 통째로 새로 읽는다(한 줄만 목소리가 달라지지 않게)
    story = getattr(app.voice, "story", None)
    if story is not None and getattr(app.voice, "can_story", False) and scenes:
        redo = [scene] if scene is not None else (list(only) if only else None)
        res = story([s["say"] for s in scenes], work, speed, redo=redo, fresh=fresh,
                    progress=lambda f, t: job.step(0.05 + 0.6 * f, t))
        if res:
            clips = list(res["clips"])
            ends = set(res.get("ends") or [])
            gaps = [gap if i in ends else 0.0 for i in range(len(clips))]
            n_groups = int(res.get("groups") or 1)
            story_note = (" · 대본 전체를 한 번에 이어 읽었어요" + (f"({n_groups}번에 나눠)" if n_groups > 1 else "")
                          + (f" · 새로 읽은 글자 {int(res['chars']):,}자" if res.get("chars") else " · 받아 둔 목소리를 다시 다듬어 썼어요(크레딧 없이)"))
            if only is not None and not res.get("chars"):
                story_note += " · 목소리는 그대로예요"
        else:
            story_note = " · 이어 읽기를 못 해서 장면마다 읽었어요"
    for i, s in enumerate(scenes if gaps is None else []):
        f = work / f"voice_{i:02d}.wav"
        todo = (scene is None and only is None) or scene == i or (only is not None and i in only)
        if todo or redo_all or not f.exists():
            reuse = getattr(app.voice, "reuse", None)
            if not fresh and scene != i and reuse is not None and reuse(s["say"], f, speed):
                kept += 1                         # 대사가 그대로인 줄은 받아 둔 원본을 다시 다듬어 쓴다(크레딧을 아낀다)
                job.step(0.05 + 0.85 * i / len(scenes), f"{i + 1}번 장면 목소리는 받아 둔 것을 다시 다듬어 써요")
            else:
                made += 1
                job.step(0.05 + 0.85 * i / len(scenes), f"{i + 1}번 장면 목소리를 만드는 중이에요")
                app.voice.synth(s["say"], f, speed)
        clips.append(f)
    # 문장 사이 쉬는 시간도 같은 빠르기로 줄인다(앞뒤 여백은 그대로). 이어 읽기는 쉼이 소리 안에 있어서 묶음 사이에만 둔다
    spans = media.join_clips(clips, gap, LEAD_SECONDS, TAIL_SECONDS, work / "voice.wav", gaps=gaps)
    total = spans[-1][1] + TAIL_SECONDS
    shape = V.shape_of(p)
    max_sec = float(app.cfg.get("video", {}).get("max_seconds", 59)) if shape == "short" else 3600.0
    note = f"전체 {total:.0f}초 · 빠르기 {speed:g}배" + (f" · {kept}줄은 받아 둔 목소리를 다시 다듬어 썼어요(크레딧 없이)"
                                                        if kept else "")
    if gaps is not None:
        note += story_note
    elif only is not None:
        note += f" · 자막을 고친 {made}줄만 새로 읽었어요" if made else " · 목소리는 그대로예요"
        note += story_note
    else:
        note += story_note
    if total > max_sec + 1:
        note += f". 기준 {max_sec:.0f}초를 넘었어요. 대본을 줄이면 좋아요"
    min_sec = float(app.cfg.get("video", {}).get("min_seconds", 20))
    if total < min_sec:                         # 영상 점검에서 '너무 짧아요'로 막히기 전에 미리 알린다
        note += f". 기준 {min_sec:.0f}초보다 짧아요. 대본을 늘리거나 빠르기를 낮춰 주세요"

    # 연출안(0.5.1): 장면마다 무엇을 보여 줄지 정하고, 그림 장면은 제미니로 그린 뒤 미리 보기를 만든다
    job.step(0.72, "장면마다 무엇을 보여 줄지(연출안) 짜는 중이에요")
    d = V.ensure_direction(app, p)
    reused = V.reuse_long_pictures(app, state, p, d, work)      # 롱폼에서 뽑은 쇼츠: 롱폼에 넣은 캡처를 그대로
    # 0.7.2: 대표님이 찍은 영상(이 카드·확정한 회의에 붙인 영상)이 있으면 말과 맞는 장면에 넣는다(그 장면은 그림을 안 그린다).
    #        이미 영상까지 만든 예전 카드는 목소리만 다시 만들 때 장면이 갑자기 바뀌지 않게 건드리지 않는다
    foot_note = ""
    if FC.should_apply(p, d, replanned=d is not p.get("direction")):
        foot_note = FC.apply(app, p, d, work, spans, total, V.script_sig(sc), lambda t: job.step(note=t))
    errs = V.draw_images(app, work, d, shape, lambda t: job.step(note=t))
    job.step(0.92, "연출안 미리 보기를 만드는 중이에요")
    rend = V.renderer(app, shape)
    try:
        board = rend.board(sc, rend.plans(sc, d), work, spans, total)
    except Exception as e:
        if getattr(rend, "engine", "") != "web":
            raise
        # 웹 엔진 미리 보기를 못 만들면(브라우저 문제) 기본 엔진으로 미리 보기를 만든다
        note_web = f" · 웹 모션그래픽 미리 보기를 못 만들어 기본 모양으로 보여 줘요({str(e)[:80]})"
        rend = render2.Renderer2(app.cfg, app.paths.fonts, app.paths.footage, V.bgm_dir(app), shape=shape,
                                 logo=V.logo_file(app))
        board = rend.board(sc, rend.plans(sc, d), work, spans, total)
        note += note_web
    n_img = sum(1 for x in d["scenes"] if x.get("visual") == "image" and x.get("image"))
    n_foot = sum(1 for x in d["scenes"] if FC.footage_scene(x))
    note += (f" · 연출안: 그림 {n_img}장" + (f", 대표님 영상 {n_foot}장면" if n_foot else "")
             + f", 모션그래픽 {len(d['scenes']) - n_img - n_foot}장면")
    if foot_note:
        note += f" · {foot_note}"
    if reused:
        note += f" · 롱폼에 넣은 그림 {reused}장을 같은 장면에 그대로 썼어요"
    if d.get("note"):
        note += f" · {d['note']}"
    if errs:
        note += " · 못 그린 그림은 모션그래픽으로 바꿨어요: " + "; ".join(errs[:2])

    def done(p: dict[str, Any]) -> None:
        p["voice"] = {"provider": getattr(app.voice, "provider", ""), "total": round(total, 2),
                      "spans": [[round(a, 3), round(b, 3)] for a, b in spans],
                      "clips": [c.name for c in clips], "speed": speed, "story": gaps is not None}
        d.pop("changed", None)
        p["direction"] = d
        p["board"] = {"files": board, "at": now_iso()}
        mark(p, "voice", READY, error="", note=note)

    state.update_project(pid, done)


# ---------------------------------------------------------------------- 4. 편집(영상 만들기)
def edit(app: Any, state: StudioState, pid: str, job: Any, **_: Any) -> None:
    p = state.project(pid)
    v = p["voice"]
    work = work_dir(app, pid)
    shape = V.shape_of(p)
    spans = [(float(a), float(b)) for a, b in v["spans"]]
    total = float(v["total"])
    d = p.get("direction")
    replanned = False
    if not d or d.get("sig") != V.script_sig(p["script"]):      # 0.5.1 앞에 만든 카드나 대본이 바뀐 카드
        job.step(0.03, "연출안을 짜는 중이에요")
        d = V.ensure_direction(app, p, force=True)
        V.reuse_long_pictures(app, state, p, d, work)
        replanned = True
    # 0.7.2: 대표님 영상을 넣는다(목소리 단계 뒤에 붙인 영상도). 이미 고른 그대로면 아무것도 안 한다
    foot_note = ""
    if FC.should_apply(p, d, replanned):
        foot_note = FC.apply(app, p, d, work, spans, total, V.script_sig(p["script"]), lambda t: job.step(note=t))
    can_draw = bool(V.gemini_key())
    missing = [i for i, x in enumerate(d["scenes"]) if x.get("visual") == "image" and x.get("image_prompt")
               and not V.inserted_picture(x)                              # 0.6.2: 넣은 그림(캡처)은 다시 그리지 않는다
               and (not (x.get("image") and (work / x["image"]).exists())
                    or (can_draw and V.banded(work / x["image"])))]       # 흐린 띠가 붙은 그림은 다시 그린다
    errs: list[str] = []
    if missing:
        job.step(0.05, "장면 그림을 그리는 중이에요")
        errs = V.draw_images(app, work, d, shape, lambda t: job.step(note=t), only=missing)
    r = V.renderer(app, shape)
    job.step(0.08, "영상을 만드는 중이에요(장면마다 따로 만들어요)")
    engine = "web" if getattr(r, "engine", "") == "web" else "2"
    web_note = ""
    try:
        try:
            info = r.render(p["script"], d, spans, total, work / "voice.wav", work / f"{pid}.mp4", work, key=pid,
                            progress=lambda f, t: job.step(0.08 + 0.72 * f, t))
        except Exception as e:
            if engine != "web":
                raise
            # 웹 모션그래픽 엔진이 실패하면 기본 엔진(2)으로 만든다(영상은 나오게)
            web_note = f" · 웹 모션그래픽을 못 만들어 기본 모양으로 만들었어요({str(e)[:100]})"
            job.step(0.3, "웹 모션그래픽이 실패해서 기본 엔진으로 만들어요")
            r = render2.Renderer2(app.cfg, app.paths.fonts, app.paths.footage, V.bgm_dir(app), shape=shape,
                                  logo=V.logo_file(app))
            engine = "2"
            info = r.render(p["script"], d, spans, total, work / "voice.wav", work / f"{pid}.mp4", work, key=pid,
                            progress=lambda f, t: job.step(0.3 + 0.5 * f, t))
    except Exception as e:
        if shape != "short":
            raise
        # 새 엔진이 실패하면 예전 방식(글자 카드)으로라도 만든다
        job.step(0.5, f"새 영상 엔진이 실패해서 예전 방식으로 만들어요({str(e)[:80]})")
        info = app.renderer.render(p["script"], spans, total, work / "voice.wav", work / f"{pid}.mp4", key=pid)
        engine = "1"
    job.step(0.82, "영상 파일을 점검하는 중이에요")
    problems = V.qa_check(Path(info["path"]), app.cfg, shape)
    board: list[str] = []
    if engine in ("2", "web"):           # 연출안 미리 보기도 완성 영상과 같은 모습으로 맞춘다
        try:
            board = r.board(p["script"], r.plans(p["script"], d), work, spans, total)
        except Exception:
            board = []
    th: dict[str, Any] = {}
    if engine in ("2", "web"):
        job.step(0.86, "썸네일 후보를 만드는 중이에요")
        try:
            th = V.make_thumbs(app, p, work, d, spans, total, lambda t: job.step(note=t))
        except Exception as e:
            th = {"items": [], "pick": 0, "errors": [f"썸네일을 만들지 못했어요: {str(e)[:160]}"]}
    if not (th.get("items") or []):
        # 0.7.1(대표님: 롱폼이든 쇼츠든 썸네일은 항상): 예전 방식으로 만들었거나 썸네일 만들기가 실패해도
        # 영상의 장면 두 개로 썸네일을 꼭 만든다
        job.step(0.88, "영상 장면으로 썸네일을 만드는 중이에요")
        try:
            fr = V.frame_thumbs(app, p, work, Path(info["path"]))
            fr["errors"] = list(th.get("errors") or []) + list(fr.get("errors") or [])
            th = fr
        except Exception as e:
            th = {"items": [], "pick": 0, "errors": list(th.get("errors") or []) + [f"장면 썸네일도 만들지 못했어요: {str(e)[:120]}"]}
    made, reused = info.get("made") or [], info.get("reused") or []
    note = ("문제: " + "; ".join(problems)) if problems else f"{info['seconds']:.0f}초 영상 완성"
    if engine in ("2", "web") and reused:
        note += f" · 바뀐 장면 {len(made)}개만 새로 만들었어요"
    if engine == "web":
        n_sc, n_al = int(info.get("scenes") or 0), int(info.get("aligned") or 0)
        note += (f" · 웹 모션그래픽 · 자막 말 맞춤 {n_al}/{n_sc}장면" if n_sc else " · 웹 모션그래픽")
    note += web_note
    n_foot = sum(1 for x in d.get("scenes") or [] if FC.footage_scene(x))
    if n_foot and engine in ("2", "web"):
        note += f" · 대표님 영상 {n_foot}장면"
    if foot_note:
        note += f" · {foot_note}"
    if errs:
        note += " · 못 그린 그림은 모션그래픽으로: " + "; ".join(errs[:2])

    def done(p: dict[str, Any]) -> None:
        music = info.get("music") or {}
        p["video"] = {"file": Path(info["path"]).name, "sheet": Path(info["contact_sheet"]).name,
                      "seconds": info["seconds"], "problems": problems,
                      "footage": bool(info.get("footage")), "bgm": bool(info.get("bgm")),
                      "foot_scenes": n_foot if engine in ("2", "web") else 0,
                      "disclosure": str(getattr(r, "disclosure", "") or ""), "engine": engine, "shape": shape,
                      "music": {k: music.get(k) for k in ("title", "mood", "source", "credit", "made") if k in music},
                      "ai_images": int(info.get("ai_images") or 0), "made": made, "reused": reused,
                      "chapters": list(info.get("chapters") or []),       # 0.6.1: 설명란 타임라인
                      "at": now_iso()}
        d.pop("changed", None)
        p["direction"] = d
        if board:
            p["board"] = {"files": board, "at": now_iso()}
        if th:
            old_th = p.get("thumbs") or {}
            old_items = [x for x in old_th.get("items") or [] if isinstance(x, dict)]
            old = old_th.get("chosen")
            # 0.6.3: 대표님이 넣은 썸네일(회의 그림·붙인 사진)은 영상을 다시 만들어도 후보에 남기고, 골라 둔 것이면 그대로 고른다
            new_files = {str(x.get("file") or "") for x in th.get("items") or []}
            mine = [x for x in old_items if x.get("src") in ("회의 그림", "붙인 사진") and str(x.get("file") or "") not in new_files
                    and (work / str(x.get("file") or "")).is_file()]
            th["items"] = list(th.get("items") or []) + mine
            p["thumbs"] = th
            if isinstance(old, int) and 0 <= old < len(old_items):
                was = str(old_items[old].get("file") or "")
                hit = next((i for i, x in enumerate(th["items"]) if str(x.get("file") or "") == was), None)
                if hit is not None:
                    p["thumbs"]["chosen"] = hit
                elif old < len(th["items"]):
                    p["thumbs"]["chosen"] = old
        mark(p, "edit", READY, error="", note=note)

    state.update_project(pid, done)


# ---------------------------------------------------------------------- 5. 검수
def auto_checks(p: dict[str, Any]) -> list[dict[str, Any]]:
    """프로그램이 스스로 보는 항목.

    level: block=올리면 안 되는 것(영상 파일이 깨짐, 법에 걸리는 표현, 판매원 표시가 다름 같은 것)이라 고쳐야 넘어감,
           warn=참고(넘어가는 데 상관없음. 0.5.5부터 사람이 따로 확인 표시를 하지 않는다).
    """
    out: list[dict[str, Any]] = []
    v = p.get("video") or {}
    out.append({"key": "file", "name": "영상 파일", "ok": not v.get("problems"), "level": "block",
                "detail": "; ".join(v.get("problems") or []) or f"{v.get('seconds', 0):.0f}초, 화면과 소리 정상"})
    banned = p.get("banned") or []
    out.append({"key": "banned", "name": "쓰면 안 되는 표현", "ok": not banned, "level": "block",
                "detail": ", ".join(banned) or "없어요"})
    if compliance.REVIEW_ON:              # 0.6.3: 법 검수는 꺼 두었다(대표님 요청). 다시 켜면 이 칸도 다시 생긴다
        law = p.get("law") or []
        hard, soft = compliance.blocked(law), compliance.to_confirm(law)
        detail = compliance.brief(hard) if hard else compliance.brief(soft)
        if hard and soft:
            detail += " / 확인이 필요한 표현: " + compliance.brief(soft)
        out.append({"key": "law", "name": "법 검수", "ok": not law,
                    "level": "block" if hard or not law else "warn",
                    "detail": detail or "광고·개인정보 규칙에 걸린 표현이 없어요", "hits": law})
    disc = p.get("disclosure") or {}
    if disc.get("text") or disc.get("problem"):
        shown = v.get("disclosure", "")
        ok = not disc.get("problem") and shown == disc.get("text")
        out.append({"key": "disclosure", "name": "판매원·광고 표시", "ok": ok, "level": "block",
                    "detail": disc.get("problem") or (
                        f"영상 화면에 처음부터 끝까지 보이고, 설명란 맨 앞에도 들어가요: {shown}" if ok else
                        "영상에 들어간 표시가 지금 설정과 달라요. 편집 단계에서 '다시 만들기'를 눌러 주세요")})
    th = p.get("thumbs") or {}
    if th.get("items"):
        ch = th.get("chosen")
        pick = th.get("pick", 0)
        out.append({"key": "thumb", "name": "썸네일", "ok": True, "level": "warn",
                    "detail": (f"{ch + 1}번으로 골랐어요" if isinstance(ch, int) else
                               f"추천은 {pick + 1}번이에요. 검수 화면에서 바꿀 수 있어요")})
    n_src = len((p.get("script") or {}).get("sources") or [])
    risky = p.get("risk") in ("medium", "high")
    out.append({"key": "sources", "name": "근거 자료", "ok": n_src > 0 or not risky, "level": "warn",
                "detail": f"{n_src}개" if (n_src or not risky) else
                "제도·숫자가 들어간 영상인데 근거 자료가 없어요(참고)"})
    verdict = (p.get("review") or {}).get("verdict", "")
    stale = bool(p.get("review_stale"))
    if "footage" in p:                    # 대표님이 찍은 영상: 대본을 쓰지 않아서 대본 검수가 없다
        out.append({"key": "review", "name": "사실·표현 검수", "ok": True, "level": "warn",
                    "detail": "대표님이 찍은 영상이라 대본 검수는 건너뛰어요"})
    elif verdict == MEETING_OK:
        out.append({"key": "review", "name": "사실·표현 검수", "ok": True, "level": "warn",
                    "detail": "대본 회의에서 대표님이 확정한 대본이에요(중간 검수 없이 만들었어요)"})
    else:
        detail = "대본을 고친 뒤 검수를 다시 받지 않았어요" if stale else {
            "pass": "통과", "fix": "고칠 점이 남아 있어요: " + "; ".join(
                str(x.get("problem", "")) for x in (p.get("review") or {}).get("issues", [])[:3]),
            "block": "올리면 안 된다는 판정이에요"}.get(verdict, "검수 기록이 없어요")
        out.append({"key": "review", "name": "사실·표현 검수", "ok": verdict == "pass" and not stale,
                    "level": "warn" if (verdict == "fix" and not stale) else "block", "detail": detail})
    return out


def merged_checks(p: dict[str, Any]) -> list[dict[str, Any]]:
    """지금 상태로 다시 본 자동 항목 + 저장해 둔 화면 검수 결과."""
    visual = [c for c in (p.get("checks") or []) if c.get("key") == "visual"]
    return auto_checks(p) + visual


def check(app: Any, state: StudioState, pid: str, job: Any, **_: Any) -> None:
    p = state.project(pid)
    work = work_dir(app, pid)
    visual: list[dict[str, Any]] = []
    if app.cfg.get("brain", {}).get("visual_check", True):
        job.step(0.4, "화면에 글자가 잘리거나 겹친 곳이 없는지 보는 중이에요")
        try:
            vc = app.brain.visual_check(work / p["video"]["sheet"])
            ok, detail = bool(vc.get("ok")), "; ".join(vc.get("problems") or []) or "문제를 찾지 못했어요"
        except Exception as e:  # 자동 검수가 안 되면 사람이 보게 한다
            ok, detail = False, f"화면 자동 검수를 못 했어요({type(e).__name__}). 장면 그림을 직접 봐 주세요."
        visual = [{"key": "visual", "name": "화면 글자 잘림·겹침", "ok": ok, "level": "warn", "detail": detail}]

    d = app.cfg.get("disclosure")
    law = compliance.scan_script(p.get("script"), app.cfg.get("compliance"), law_extra(app.cfg))

    def done(p: dict[str, Any]) -> None:
        p["law"] = law                    # 규칙을 고친 뒤일 수 있어서 지금 규칙으로 다시 본다
        p["disclosure"] = {"text": compliance.screen_text(d), "problem": compliance.disclosure_problem(d)}
        p["checks"] = auto_checks(p) + visual
        p.pop("ticks", None)
        mark(p, "check", READY, error="", note=check_note(p["checks"]))

    state.update_project(pid, done)


def blocked_checks(checks: list[dict[str, Any]]) -> list[str]:
    """올리면 안 돼서 멈춰야 하는 항목 이름(참고 항목은 넣지 않는다)."""
    return [c["name"] for c in checks if not c.get("ok") and c.get("level") == "block"]


def check_note(checks: list[dict[str, Any]]) -> str:
    bad = blocked_checks(checks)
    if bad:
        return "막힌 항목: " + ", ".join(bad)
    soft = sum(1 for c in checks if not c.get("ok"))
    return "자동 점검 통과" + (f" · 참고 {soft}개" if soft else "")


# ---------------------------------------------------------------------- '좋아요'(다음 단계로)
def approve(state: StudioState, pid: str, stage: str, ticks: dict[str, Any] | None = None,
            thumb: int | None = None) -> dict[str, Any]:
    """ticks: 예전 화면이 보내던 체크 표시(0.5.5부터 쓰지 않는다. 보내도 상관없다)."""

    def fn(p: dict[str, Any]) -> None:
        if stage not in STAGES:
            raise StudioError("모르는 단계예요.")
        if stage == "schedule":
            raise StudioError("예약은 '예약 업로드' 버튼으로 해요.")
        if p["stages"][stage]["state"] != READY:
            raise StudioError(f"{STAGE_KO[stage]} 단계 결과가 아직 없어요.")
        if stage == "script":
            if p.get("review_stale"):
                raise StudioError("고친 대본은 검수를 다시 받아야 해요. '검수 다시 받기'를 눌러 주세요.")
            if (p.get("review") or {}).get("verdict") == "block":
                raise StudioError("검수에서 '올리면 안 됨' 판정이 나온 대본이에요. 수정 요청으로 다시 써 주세요.")
            hard = compliance.blocked(p.get("law"))
            if hard:
                raise StudioError("법 검수에 걸린 표현이 있어요: " + compliance.brief(hard)
                                  + ". 고친 뒤에 '좋아요'를 눌러 주세요.")
            if p.get("banned"):             # 0.5.5: 검수 단계에서 막히기 전에(목소리·영상 비용을 쓰기 전에) 여기서 멈춘다
                raise StudioError("쓰지 않기로 한 표현이 있어요: " + ", ".join(p["banned"][:5])
                                  + ". 고친 뒤에 '좋아요'를 눌러 주세요.")
        if stage == "voice" and V.shape_of(p) == "short" and float(p["voice"]["total"]) > SHORTS_LIMIT:
            raise StudioError("3분이 넘어서 쇼츠로 올릴 수 없어요. 대본을 줄이거나 '가로 롱폼'으로 바꿔 주세요.")
        if stage == "edit" and p["video"].get("problems"):
            raise StudioError("영상 파일에 문제가 있어요: " + "; ".join(p["video"]["problems"]))
        if stage == "edit" and (p.get("direction") or {}).get("changed"):
            raise StudioError("바꾼 장면이 아직 영상에 들어가지 않았어요. '바뀐 장면 다시 만들기'를 눌러 주세요.")
        if stage == "check":
            checks = merged_checks(p)
            blocked = blocked_checks(checks)
            if blocked:
                raise StudioError("아직 막힌 항목이 있어요: " + ", ".join(blocked))
            p["checks"] = checks             # 0.5.5: 손으로 체크하는 칸은 없다. 참고 항목은 넘어가는 데 상관없다
            p.pop("ticks", None)
            th = p.get("thumbs") or {}
            if th.get("items"):
                n = len(th["items"])
                if isinstance(thumb, int) and 0 <= thumb < n:
                    th["chosen"] = thumb
                elif not isinstance(th.get("chosen"), int):
                    th["chosen"] = th.get("pick", 0) if 0 <= int(th.get("pick", 0)) < n else 0
        mark(p, stage, APPROVED)

    return state.update_project(pid, fn)


# ---------------------------------------------------------------------- 6. 예약 업로드
def _asked_time(app: Any, publish_at: str) -> datetime:
    """대표님이 고른 공개 시각(30분 뒤보다 늦어야 한다)."""
    tz = app.tz
    try:
        when = datetime.fromisoformat(publish_at)
    except ValueError:
        raise StudioError("공개 시각을 읽지 못했어요.")
    when = when.replace(tzinfo=tz) if when.tzinfo is None else when.astimezone(tz)
    if when < datetime.now(tz) + timedelta(minutes=30):
        raise StudioError("공개 시각은 지금부터 30분 뒤보다 늦어야 해요.")
    return when


def _slot(app: Any, state: StudioState, pid: str, publish_at: str = "") -> datetime:
    tz = app.tz
    now = datetime.now(tz)
    if publish_at:
        return _asked_time(app, publish_at)
    projects = state.projects(include_archived=True)
    gone = {(q.get("upload") or {}).get("youtube_id") for q in projects if (q.get("upload") or {}).get("gone")}
    gone.discard(None)
    split = bool(shorts_slots(state))  # 쇼츠 하루 일정을 켜면 롱폼 간격은 롱폼끼리만 센다
    taken = [datetime.fromisoformat(i["publish_at"]) for i in Store(app.paths.state).by_status(SCHEDULED)
             if i.get("publish_at") and i.get("youtube_id") not in gone]
    taken += [datetime.fromisoformat(q["upload"]["publish_at"]) for q in projects
              if q["id"] != pid and (q.get("upload") or {}).get("publish_at") and not q["upload"].get("gone")
              and not (split and V.shape_of(q) == "short")]
    sched = app.cfg.get("schedule", {})
    at, zone = sched.get("publish_time", "19:00"), sched.get("timezone", "Asia/Seoul")
    slot = _regular_slot(state, pid, now, taken, at, zone, int(sched.get("publish_every_days", 2)))
    end = _shorts_end(app, state, pid) if split else None
    if end is not None and slot <= end:
        # 0.6.3 보완(2026-12-08 대표님 요청): 앞 롱폼들에서 뽑은 쇼츠가 다 나간 뒤에 다음 롱폼(그 뒤로는 원래 간격)
        slot = next_slot(end, [], 1, at, zone)
        while any(abs((t - slot).total_seconds()) < 3600 for t in taken):
            slot += timedelta(days=1)
    return slot


def _regular_slot(state: StudioState, pid: str, now: datetime, taken: list[datetime], at: str, zone: str,
                  every: int) -> datetime:
    planned = _planned_slot(state.project(pid) or {}, at, zone, now, taken)
    if planned is not None:            # 0.5.2: 한 달 계획(회의에서 확정)에 적힌 날 저녁에 올린다(늦으면 아래 규칙대로)
        return planned
    L = launch_info(state, pid)
    if L["fixed"]:                     # 첫 공개 묶음 바로 다음 영상은 gap_days 뒤(그 뒤로는 원래 간격)
        first = datetime.fromisoformat(L["fixed"])
        if not any(t > first for t in taken):
            return next_slot(now, [first], L["gap_days"], at, zone)
    return next_slot(now, taken, every, at, zone)


# ---------------------------------------------------------------------- 6-0. 쇼츠 하루 일정(0.6.3 보완)
def shorts_slots(state: StudioState) -> dict[str, Any] | None:
    """쇼츠 하루 일정이 켜져 있으면 그 설정({"on", "times"}), 아니면 None.

    켜면: 쇼츠는 첫 공개 묶음에 넣지 않고 하루 정한 시각(기본 12:00·21:00)마다 하나씩, 롱폼에서 뽑은 쇼츠는
    그 롱폼이 공개된 뒤에 나간다. 다음 롱폼은 앞 롱폼들의 쇼츠가 다 나간 뒤에 원래 간격대로."""
    s = state.settings().get("shorts_slots") or {}
    return s if s.get("on") and s.get("times") else None


def _split_short(state: StudioState, p: dict[str, Any]) -> bool:
    return bool(shorts_slots(state)) and V.shape_of(p) == "short"


def _parent_of(p: dict[str, Any]) -> str:
    return str((p.get("meeting_script") or {}).get("from_long") or (p.get("footage") or {}).get("parent") or "")


def _long_time(state: StudioState, p: dict[str, Any]) -> tuple[str, datetime | None]:
    """쇼츠를 뽑은 롱폼의 공개 시각. ('at', 시각) · ('wait', None): 롱폼 공개 시각이 아직 없음 ·
    ('free', None): 롱폼에서 뽑지 않았거나 롱폼이 없어짐."""
    lid = _parent_of(p)
    lp = state.project(lid) if lid else None
    if not lp or lp.get("archived"):
        return "free", None
    up = lp.get("upload") or {}
    if up.get("gone") or up.get("skipped"):
        return "free", None
    if up.get("publish_at") and not up.get("hold"):
        return "at", datetime.fromisoformat(str(up["publish_at"]))
    return "wait", None


def _short_taken(state: StudioState, skip: str = "") -> list[datetime]:
    out: list[datetime] = []
    for q in state.projects(include_archived=True):
        up = q.get("upload") or {}
        if q["id"] != skip and V.shape_of(q) == "short" and up.get("publish_at") and not up.get("gone"):
            out.append(datetime.fromisoformat(str(up["publish_at"])))
    return out


def _free_short_slot(app: Any, times: list[str], base: datetime | None, taken: list[datetime],
                     now: datetime | None = None) -> datetime:
    """정한 시각들 가운데 비어 있는 가장 이른 자리(지금부터 90분 뒤, 롱폼 공개 1시간 뒤부터)."""
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(app.cfg.get("schedule", {}).get("timezone", "Asia/Seoul"))
    now = (now or datetime.now(zone)).astimezone(zone)
    earliest = now + timedelta(minutes=90)
    if base is not None:
        earliest = max(earliest, base.astimezone(zone) + timedelta(minutes=60))
    day = earliest.date()
    for _ in range(800):
        for t in times:
            hh, mm = (int(x) for x in t.split(":"))
            cand = datetime.combine(day, dtime(hh, mm), zone)
            if cand >= earliest and not any(abs((x - cand).total_seconds()) < 1800 for x in taken):
                return cand
        day += timedelta(days=1)
    raise StudioError("쇼츠를 올릴 빈 시각을 찾지 못했어요.")


def short_slot(app: Any, state: StudioState, p: dict[str, Any], taken: list[datetime] | None = None,
               base: datetime | None = None) -> datetime | None:
    """쇼츠 하루 일정에서 이 쇼츠의 공개 시각. None: 롱폼(또는 첫 공개 묶음) 공개 시각이 잡힐 때까지 기다린다."""
    cfg = shorts_slots(state)
    if not cfg:
        return None
    kind, at = _long_time(state, p)
    if kind == "wait" and base is None:
        return None
    if kind == "free":
        L = launch_info(state)
        if L["active"] and L["batch"]:
            return None                   # 첫 공개 묶음 시각이 잡힌 뒤에
        at = datetime.fromisoformat(L["fixed"]) if L["fixed"] else None
    if base is not None:
        at = base if at is None else max(at, base)
    return _free_short_slot(app, cfg["times"], at, _short_taken(state, skip=p["id"]) if taken is None else taken)


def _shorts_end(app: Any, state: StudioState, pid: str) -> datetime | None:
    """다른 롱폼(유튜브에 올렸거나 묶음에서 기다리는 것)에서 뽑은 쇼츠가 다 공개되는 때. 아직 시각을 안 잡은
    쇼츠는 앞으로 잡힐 자리로 센다(대표님이 쇼츠 검수를 나중에 해도 다음 롱폼이 쇼츠 사이에 끼지 않게)."""
    cfg = shorts_slots(state)
    if not cfg:
        return None
    projects = state.projects()
    now = datetime.now(app.tz)

    def recent(q: dict[str, Any]) -> bool:     # 공개한 지 사흘이 넘은 롱폼의 쇼츠는 세지 않는다(안 올리기로 한 쇼츠가 막지 않게)
        up = q.get("upload") or {}
        if not up.get("youtube_id") or up.get("gone"):
            return False
        return not up.get("publish_at") or datetime.fromisoformat(str(up["publish_at"])) >= now - timedelta(days=3)
    longs = {q["id"]: q for q in projects if V.shape_of(q) != "short" and q["id"] != pid and recent(q)}
    if not longs:
        return None
    sim = _short_taken(state)
    L = launch_info(state)
    launch_at = launch_slot(app) if L["active"] else None

    def key(q: dict[str, Any]) -> tuple[str, str, str]:
        lp = longs[_parent_of(q)]
        return (str((lp.get("upload") or {}).get("publish_at") or "~"), lp["id"], q["id"])
    pending = sorted((q for q in projects if V.shape_of(q) == "short" and _parent_of(q) in longs
                      and not (q.get("upload") or {}).get("publish_at") and not (q.get("upload") or {}).get("gone")),
                     key=key)
    for q in pending:
        kind, at = _long_time(state, q)
        sim.append(_free_short_slot(app, cfg["times"], at if kind == "at" else launch_at, sim))
    future = [t for t in sim if t > now]
    return max(future) if future else None


def _fix_shorts(app: Any, state: StudioState) -> list[str]:
    """롱폼 공개 시각을 기다리며 비공개로 올려 둔 쇼츠에 하루 일정대로 공개 시각을 잡는다. 돌려주는 값: 알릴 말."""
    if not shorts_slots(state):
        return []
    notes: list[str] = []
    waiting = [q for q in state.projects(include_archived=True) if V.shape_of(q) == "short"
               and (q.get("upload") or {}).get("shorts_wait") and q["upload"].get("youtube_id")
               and not q["upload"].get("gone") and not q["upload"].get("publish_at")]

    def key(q: dict[str, Any]) -> tuple[str, str, str]:
        kind, at = _long_time(state, q)
        return (at.isoformat() if at else "~", _parent_of(q), q["id"])
    for q in sorted(waiting, key=key):
        slot = short_slot(app, state, state.project(q["id"]) or q)
        if slot is None:
            continue
        up = q["upload"]
        try:
            youtube.set_publish(app.google.youtube, up["youtube_id"], upload_body(app, q, slot)["status"])
            err = why = ""
        except Exception as e:
            err, why = str(e)[:160], youtube.why(e)
            notes.append(f"쇼츠 '{(q.get('script') or {}).get('title', q['title'])[:24]}'의 공개 시각을 잡지 못했어요"
                         f"({why}). 카드 '올리기'에서 '공개 예약 다시 잡기'를 누르거나 유튜브 스튜디오에서 "
                         f"{ko_time(slot)}로 예약해 주세요.")

        def fn(p: dict[str, Any], err: str = err, why: str = why, slot: datetime = slot) -> None:
            u = p["upload"]
            u["publish_at"] = slot.isoformat()
            u["hold"] = False
            u.pop("shorts_wait", None)
            if err:
                u["error"] = err
                u["publish_error"] = why
                u.pop("warned_publish", None)
                mark(p, "schedule", APPROVED, error="",
                     note=f"⚠ {ko_time(slot)} 공개 예약을 유튜브에 걸지 못했어요. '공개 예약 다시 잡기'를 눌러 주세요")
            else:
                u.pop("publish_error", None)
                mark(p, "schedule", APPROVED, error="", note=f"{ko_time(slot)} 공개 예약(쇼츠 하루 일정)")
        state.update_project(q["id"], fn)
        try:
            _legacy_time(app.paths, q["id"], slot)
        except Exception:
            pass
    return notes


def _planned_slot(p: dict[str, Any], at: str, zone: str, now: datetime, taken: list[datetime]) -> datetime | None:
    """카드에 계획 날짜(plan_date)가 있으면 그날 정한 시각. 이미 지났거나(1시간 반 안 남음) 같은 시각에 다른 영상이 있으면 None."""
    from zoneinfo import ZoneInfo

    try:
        day = date.fromisoformat(str(p.get("plan_date") or ""))
        hh, mm = (int(x) for x in str(at).split(":"))
        cand = datetime.combine(day, dtime(hh, mm), ZoneInfo(zone))
    except (ValueError, TypeError):
        return None
    if cand < now + timedelta(minutes=90):
        return None
    if any(abs((t - cand).total_seconds()) < 3600 for t in taken):
        return None
    return cand


# ---------------------------------------------------------------------- 6-1. 첫 공개 묶음(0.5.1)
def launch_info(state: StudioState, pid: str | None = None) -> dict[str, Any]:
    """채널 첫 공개: 처음 count 개(기본 3)를 같은 시각에 한꺼번에 공개하고, 그다음 영상은 gap_days(기본 3) 일 뒤에.

    batch   묶음으로 비공개로 올려 둔 카드(공개 시각을 아직 안 잡았거나, 같이 잡은 카드)
    fixed   묶음의 공개 시각을 잡았으면 그 시각(ISO). 잡은 뒤로는 묶음이 끝난 것
    active  다음에 올릴 카드가 묶음에 들어가는지(켜져 있고 아직 시각을 안 잡았을 때)
    """
    L = {**LAUNCH_DEFAULT, **(state.settings().get("launch") or {})}
    batch: list[str] = []
    fixed = ""
    split = bool(shorts_slots(state))          # 쇼츠 하루 일정을 켜면 묶음은 롱폼만
    for q in state.projects(include_archived=True):
        if split and V.shape_of(q) == "short":
            continue
        up = q.get("upload") or {}
        if up.get("launch") and up.get("youtube_id") and not up.get("gone"):
            batch.append(q["id"])
            if up.get("publish_at") and not up.get("hold"):
                fixed = max(fixed, str(up["publish_at"]))
    count = int(L.get("count") or 3)
    held = [x for x in batch if x != pid]
    return {"on": bool(L.get("on")), "count": count, "gap_days": int(L.get("gap_days") or 3), "batch": batch,
            "fixed": fixed, "active": bool(L.get("on")) and not fixed, "k": len(held) + 1,
            "final": len(held) + 1 >= count}


def launch_slot(app: Any, publish_at: str = "") -> datetime:
    """묶음 공개 시각: 고른 시각, 없으면 정해 둔 공개 시각(19시) 가운데 가장 가까운 때(90분 넘게 남은)."""
    if publish_at:
        return _asked_time(app, publish_at)
    sched = app.cfg.get("schedule", {})
    return next_slot(datetime.now(app.tz), [], 1, sched.get("publish_time", "19:00"), sched.get("timezone", "Asia/Seoul"))


def prune_gone(app: Any, state: StudioState) -> list[str]:
    """올렸던 영상이 유튜브에서 지워졌으면 카드에 표시한다(예약 자리·첫 공개 묶음에서 빠진다). 돌려주는 값: 표시한 카드."""
    ups = [(q["id"], q["upload"]["youtube_id"]) for q in state.projects(include_archived=True)
           if (q.get("upload") or {}).get("youtube_id") and not q["upload"].get("gone")]
    if not ups:
        return []
    try:
        alive = youtube.existing(app.google.youtube, [v for _, v in ups])
    except Exception:
        return []                       # 확인을 못 하면 아무것도 바꾸지 않는다
    marked: list[str] = []
    for pid, vid in ups:
        if vid in alive:
            continue

        def fn(p: dict[str, Any]) -> None:
            p["upload"]["gone"] = True
            p["upload"].setdefault("notes", []).append("유튜브에서 지워진 영상이에요(예약 자리에서 뺐어요)")

        state.update_project(pid, fn)
        marked.append(pid)
    return marked


def _fix_batch(app: Any, state: StudioState, slot: datetime, skip: str = "") -> list[str]:
    """비공개로 기다리던 묶음 카드들에 같은 공개 시각을 잡는다. 돌려주는 값: 알릴 말."""
    notes: list[str] = []
    for q in state.projects(include_archived=True):
        up = q.get("upload") or {}
        if q["id"] == skip or not (up.get("launch") and up.get("hold") and up.get("youtube_id")) or up.get("gone"):
            continue
        status = upload_body(app, q, slot)["status"]
        try:
            youtube.set_publish(app.google.youtube, up["youtube_id"], status)
            err = why = ""
        except Exception as e:
            err, why = str(e)[:160], youtube.why(e)
            notes.append(f"'{(q.get('script') or {}).get('title', q['title'])[:24]}'의 공개 시각을 잡지 못했어요"
                         f"({why}). 카드 '올리기'에서 '공개 예약 다시 잡기'를 누르거나 유튜브 스튜디오에서 "
                         f"{ko_time(slot)}로 예약해 주세요.")

        def fn(p: dict[str, Any], err: str = err, why: str = why) -> None:
            u = p["upload"]
            u["publish_at"] = slot.isoformat()
            u["hold"] = False
            if err:                          # 0.5.1: 실패하면 잘된 것처럼 적지 않는다(카드·작업판에 크게 보인다)
                u["error"] = err
                u["publish_error"] = why
                u.pop("warned_publish", None)
                mark(p, "schedule", APPROVED, error="",
                     note=f"⚠ {ko_time(slot)} 공개 예약을 유튜브에 걸지 못했어요. '공개 예약 다시 잡기'를 눌러 주세요")
            else:
                u.pop("publish_error", None)
                mark(p, "schedule", APPROVED, error="", note=f"{ko_time(slot)} 첫 공개(묶음으로 한꺼번에)")

        state.update_project(q["id"], fn)
        try:
            _legacy_time(app.paths, q["id"], slot)
        except Exception:
            pass
    return notes


def _legacy_time(paths: Any, pid: str, slot: datetime) -> None:
    """기존 기록(data/state.json)의 공개 시각도 맞춘다."""
    store = Store(paths.state)
    item = store.get(pid)
    if item is not None:
        store.update(item, publish_at=slot.isoformat())


def launch_now(app: Any, state: StudioState, publish_at: str = "") -> dict[str, Any]:
    """묶음이 다 모이기 전에, 비공개로 올려 둔 영상만으로 첫 공개 시각을 잡는다(대표님이 누를 때)."""
    L = launch_info(state)
    if not L["active"]:
        raise StudioError("첫 공개 묶음이 꺼져 있거나 이미 공개 시각을 잡았어요.")
    if not L["batch"]:
        raise StudioError("아직 비공개로 올려 둔 영상이 없어요.")
    slot = launch_slot(app, publish_at)
    notes = _fix_batch(app, state, slot)
    notes += _fix_shorts(app, state)
    return {"publish_at": slot.isoformat(), "publish_text": ko_time(slot, year=True), "count": len(L["batch"]),
            "notes": notes}


def youtube_on(cfg: dict[str, Any]) -> bool:
    """이 묶음이 유튜브를 쓰는지(설정이 없으면 쓴다)."""
    return bool(((cfg.get("platforms") or {}).get("youtube") or {}).get("on", True))


def preview(app: Any, state: StudioState, pid: str, publish_at: str = "") -> dict[str, Any]:
    """유튜브에 올라갈 제목·설명·공개 시각 미리 보기(올리지는 않는다)."""
    p = state.project(pid)
    if not p or not p.get("script"):
        raise StudioError("대본이 아직 없어요.")
    if not youtube_on(app.cfg):
        return {"skip": True, "title": p["script"].get("title", ""), "description": "", "tags": [],
                "publish_at": "", "publish_text": ""}
    L = launch_info(state, pid)
    launch: dict[str, Any] | None = None
    wait_text = ""
    waiting = False
    if _split_short(state, p):
        cfg = shorts_slots(state) or {}
        got = _asked_time(app, publish_at) if publish_at else short_slot(app, state, p)
        slot = got or datetime.now(app.tz)
        waiting = got is None
        daily = f"쇼츠 하루 {len(cfg.get('times') or [])}개({'·'.join(cfg.get('times') or [])})"
        wait_text = (f"비공개로 올려 두고, 롱폼 공개 시각이 잡히면 {daily} 순서에 맞춰 공개해요" if got is None
                     else f"{ko_time(slot, year=True)} · {daily} 순서")
    elif L["active"]:
        slot = launch_slot(app, publish_at)
        launch = {"k": L["k"], "count": L["count"], "final": L["final"], "gap_days": L["gap_days"]}
    else:
        slot = _slot(app, state, pid, publish_at)
    body = upload_body(app, p, slot)
    text = wait_text or ko_time(slot, year=True)
    if launch and not launch["final"]:
        text = (f"첫 공개 묶음 {launch['k']}/{launch['count']}: 비공개로 올려 두고, {launch['count']}개가 모이면 "
                f"같은 시각에 한꺼번에 공개해요(지금 다 모이면 {ko_time(slot)})")
    elif launch:
        text = f"{text} · 첫 공개 묶음 {launch['count']}개를 이 시각에 한꺼번에 공개해요"
    return {"title": body["snippet"]["title"], "description": body["snippet"]["description"],
            "tags": body["snippet"]["tags"], "publish_at": "" if waiting else slot.isoformat(timespec="minutes"),
            "publish_text": text, "launch": launch,
            "paid": "paidProductPlacementDetails" in body,
            "synthetic": bool(body["status"].get("containsSyntheticMedia"))}


def upload_body(app: Any, p: dict[str, Any], slot: datetime | None, hold: bool = False) -> dict[str, Any]:
    """유튜브에 보낼 제목·설명·설정(0.5.1: 배경음악 표기, AI 그림 '합성 콘텐츠' 표시).
    hold=True 면 공개 시각 없이 비공개로(첫 공개 묶음이 다 모이기를 기다린다)."""
    v = p.get("video") or {}
    credit = str((v.get("music") or {}).get("credit") or "")
    body = youtube.build_body(p["script"], app.cfg, slot, extra=credit, hold=hold,
                              chapters=v.get("chapters"), seconds=float(v.get("seconds") or 0))
    if int(v.get("ai_images") or 0) > 0 and V.settings(app.cfg)["ai_label"]:
        body["status"]["containsSyntheticMedia"] = True
    return body


# ---------------------------------------------------------------------- 6-1. 쇼츠 맨 앞 썸네일(0.7.6)
# 2026-12-13 대표님: "검수단계에서 썸네일 선택하기 만들어주고 선택되면 영상젤앞에 썸네일 추가해주고 올릴때 젤 앞화면 썸네일화면이
# 나오게 해주면 좋겠어 … 모든지 자동화가 우선". 쇼츠를 올리기 바로 앞에, 고른 썸네일을 영상 맨 앞에 (채널 설정) 초만큼 붙인 판을
# 만들어 그 판을 올린다. 원래 영상은 그대로 둔다(편집실에서 다시 고칠 때 쓴다). 유튜브 썸네일 올리기(API)도 예전처럼 같이 한다.
FRONT_SUFFIX = "_front.mp4"


def thumb_front(settings: dict[str, Any] | None) -> float:
    """채널 설정의 '쇼츠 맨 앞 썸네일' 초(0 이면 붙이지 않는다)."""
    v = clean_thumb_front((settings or {}).get("thumb_front"))
    return THUMB_FRONT_DEFAULT if v is None else v


def front_still(thumb: Path, w: int, h: int) -> Any:
    """썸네일을 영상 크기(w×h) 한 장으로. 비율이 거의 같으면(쇼츠 썸네일 1080×1920) 꽉 채우고,
    다르면(가로 사진 같은 것) 글자가 잘리지 않게 통째로 가운데에 놓고 남는 곳은 같은 그림을 흐리게 깐다."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    with Image.open(thumb) as im:
        src = im.convert("RGB")
    if abs(src.width / src.height - w / h) <= 0.04 * (w / h):
        return ImageOps.fit(src, (w, h), Image.LANCZOS)
    back = ImageOps.fit(src, (max(1, w // 8), max(1, h // 8)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(3))
    canvas = ImageEnhance.Brightness(back.resize((w, h), Image.BILINEAR)).enhance(0.55)
    scale = min(w / src.width, h / src.height)
    fw, fh = max(1, int(src.width * scale)), max(1, int(src.height * scale))
    canvas.paste(src.resize((fw, fh), Image.LANCZOS), ((w - fw) // 2, (h - fh) // 2))
    return canvas


def make_front(video: Path, thumb: Path, dst: Path, lead: float, crf: int = 18, preset: str = "veryfast") -> float:
    """video 맨 앞에 thumb 를 lead 초 붙인 영상을 dst 에 만든다(그동안 소리는 조용히). 화면 크기·초당 화면 수는 원래 영상대로.
    돌려주는 값: 새 영상 길이(초)."""
    info = media.probe(video)
    if not info["w"] or not info["h"] or not info["seconds"]:
        raise StudioError("영상 파일을 읽지 못했어요")
    w, h = info["w"] - info["w"] % 2, info["h"] - info["h"] % 2
    fps = f"{(info['fps'] if 10 <= info['fps'] <= 120 else 30.0):.3f}".rstrip("0").rstrip(".")
    sr = media.SAMPLE_RATE
    still = dst.with_name(dst.stem + "_still.jpg")
    front_still(thumb, w, h).save(still, quality=95)
    tmp = dst.with_name(dst.stem + ".part.mp4")
    look = f"scale={w}:{h},setsar=1,fps={fps},format=yuv420p"
    args = ["-loop", "1", "-framerate", fps, "-t", f"{lead:.3f}", "-i", str(still), "-i", str(video)]
    graph = f"[0:v]{look}[v0];[1:v]{look}[v1];"
    if info["audio"]:
        args += ["-f", "lavfi", "-t", f"{lead:.3f}", "-i", f"anullsrc=r={sr}:cl=stereo"]
        graph += (f"[2:a]aformat=sample_rates={sr}:channel_layouts=stereo[a0];"
                  f"[1:a]aresample={sr},aformat=sample_rates={sr}:channel_layouts=stereo[a1];"
                  "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]")
        maps = ["-map", "[v]", "-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", str(sr)]
    else:
        graph += "[v0][v1]concat=n=2:v=1:a=0[v]"
        maps = ["-map", "[v]"]
    try:
        media.run_ffmpeg([*args, "-filter_complex", graph, *maps, "-c:v", "libx264", "-preset", preset,
                          "-crf", str(crf), "-r", fps, "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp)])
        tmp.replace(dst)
    finally:
        still.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    return media.probe(dst)["seconds"] or info["seconds"] + lead


def front_video(app: Any, state: StudioState, pid: str, work: Path, step: Any = None) -> tuple[Path, str]:
    """올릴 영상 파일과 알릴 말. 쇼츠는 고른 썸네일을 맨 앞에 붙인 판(같은 썸네일로 이미 만들었으면 그대로 쓴다).
    롱폼 · 설정이 '끔' · 썸네일이 없으면 원래 영상. 만들다 실패해도 원래 영상으로 올린다(까닭을 알린다)."""
    p = state.project(pid) or {}
    v = p.get("video") or {}
    plain = work / str(v.get("file") or "")
    if V.shape_of(p) != "short" or not v.get("file"):
        return plain, ""
    lead = thumb_front(state.settings())
    thumb = V.chosen_thumb(p, work)
    if lead <= 0 or thumb is None:
        return plain, ""
    if float(v.get("seconds") or 0) + lead > SHORTS_LIMIT:
        return plain, "영상이 3분에 가까워서 맨 앞 썸네일은 붙이지 않았어요(붙이면 3분이 넘어 쇼츠로 올라가지 않아요)"
    st = thumb.stat()
    sig = f"{v.get('file')}|{v.get('at')}|{thumb.name}|{st.st_size}|{int(st.st_mtime)}|{lead:g}"
    dst = work / f"{pid}{FRONT_SUFFIX}"
    if (v.get("front") or {}).get("sig") == sig and dst.is_file() and dst.stat().st_size > 0:
        return dst, f"고른 썸네일을 맨 앞에 {lead:g}초 붙인 영상으로 올려요(첫 화면이 썸네일이에요)"
    if step:
        step(f"고른 썸네일을 영상 맨 앞에 {lead:g}초 붙이는 중이에요")
    try:
        total = make_front(plain, thumb, dst, lead, preset=str((app.cfg.get("video") or {}).get("preset") or "veryfast"))
        info = {"file": dst.name, "thumb": _rel(thumb, work), "lead": lead, "seconds": round(total, 2),
                "sig": sig, "at": now_iso()}
    except Exception as e:
        return plain, f"맨 앞 썸네일을 붙이지 못해서 원래 영상으로 올려요({str(e)[:160]})"

    def keep(q: dict[str, Any]) -> None:
        qv = q.get("video")
        if isinstance(qv, dict) and qv.get("file") == v.get("file") and qv.get("at") == v.get("at"):
            qv["front"] = info              # 그 사이에 영상을 다시 만들었으면 남기지 않는다

    state.update_project(pid, keep)
    return dst, f"고른 썸네일을 영상 맨 앞에 {lead:g}초 붙였어요(첫 화면이 썸네일이에요)"


def upload_file(p: dict[str, Any], work: Path) -> tuple[Path, float]:
    """다른 곳(인스타·페북·틱톡)에 올릴 영상과 맨 앞에 붙인 초. 지금 고른 썸네일로 만든 맨 앞 썸네일판이 있으면 그것,
    없으면(롱폼·끔·아직 안 만듦·그 뒤에 다른 썸네일을 고름) 원래 영상과 0."""
    v = p.get("video") or {}
    plain = work / str(v.get("file") or "")
    fr = v.get("front") or {}
    f = work / str(fr.get("file") or "")
    thumb = V.chosen_thumb(p, work)
    same_video = str(fr.get("sig") or "").startswith(f"{v.get('file')}|{v.get('at')}|")   # 그 뒤에 영상을 다시 만들지 않았다
    if (V.shape_of(p) == "short" and fr.get("file") and f.is_file() and thumb is not None and same_video
            and fr.get("thumb") == _rel(thumb, work)):
        return f, float(fr.get("lead") or 0)
    return plain, 0.0


def _rel(path: Path, work: Path) -> str:
    """작업 폴더 안 파일은 'thumbs/t0.jpg' 처럼, 아니면 전체 경로(비교에만 쓴다)."""
    try:
        return path.relative_to(work).as_posix()
    except ValueError:
        return path.as_posix()


def schedule(app: Any, state: StudioState, pid: str, job: Any, publish_at: str = "", **_: Any) -> None:
    p = state.project(pid)
    if uploaded(p):
        raise StudioError("이미 예약 업로드한 영상이에요.")
    if compliance.blocked(p.get("law")):
        raise StudioError("법 검수에 걸린 표현이 남아 있어요. 대본을 고친 뒤에 올려 주세요.")
    work = work_dir(app, pid)
    if not youtube_on(app.cfg):          # 유튜브를 쓰지 않는 묶음: 올리지 않고 영상만 마무리한다
        note = "유튜브 없이 마무리했어요"
        try:                             # 0.7.6: 인스타·페북·틱톡에도 맨 앞 썸네일판이 가게 여기서 만들어 둔다
            made = V.ensure_thumbs(app, p, work)
            if made:
                state.update_project(pid, lambda q: q.update(thumbs=made))
            _, front_note = front_video(app, state, pid, work, lambda t: job.step(0.3, t))
            if front_note:
                note += " · " + front_note
        except Exception:
            if getattr(job, "cancelled", False):
                raise                    # 대표님이 멈췄으면 마무리하지 않고 멈춘다

        def skip(p: dict[str, Any]) -> None:
            p["upload"] = {"skipped": True, "at": now_iso()}
            mark(p, "schedule", APPROVED, error="", note=note)
        state.update_project(pid, skip)
        return
    prune_gone(app, state)              # 지운 영상은 예약 자리와 첫 공개 묶음에서 뺀다
    split = _split_short(state, p)      # 쇼츠 하루 일정: 쇼츠는 묶음에 넣지 않고 하루 정한 시각마다
    L = launch_info(state, pid)
    if split:
        L = {**L, "active": False}
        got = _asked_time(app, publish_at) if publish_at else short_slot(app, state, p)
        hold = got is None
        slot = got or datetime.now(app.tz)
    else:
        hold = L["active"] and not L["final"]
        if L["active"]:
            slot = launch_slot(app, publish_at)
        else:
            slot = _slot(app, state, pid, publish_at)
    made = V.ensure_thumbs(app, p, work)      # 0.7.1: 썸네일 없이 올리지 않는다(없으면 영상 장면으로 만든다)
    if made:
        state.update_project(pid, lambda q: q.update(thumbs=made))
        p = state.project(pid)
        job.step(note="썸네일이 없어서 영상 장면으로 썸네일을 만들었어요")
    # 0.7.6: 쇼츠는 고른 썸네일을 맨 앞에 붙인 판을 올린다(못 만들면 원래 영상 · 알림은 아래 notes 로 한 번만)
    video, front_note = front_video(app, state, pid, work, lambda t: job.step(0.1, t))
    body = upload_body(app, p, None if hold else slot, hold=hold)
    if split and hold:
        job.step(0.2, "쇼츠: 롱폼 공개 시각이 잡힐 때까지 비공개로 올려 두는 중이에요")
    elif hold:
        job.step(0.2, f"첫 공개 묶음 {L['k']}/{L['count']}: 비공개로 올려 두는 중이에요")
    else:
        job.step(0.2, f"유튜브에 올리는 중이에요. 공개 예약: {ko_time(slot)}")
    vid, notes = youtube.upload_with_notes(app.google.youtube, video, body)
    notes = [front_note, *notes] if front_note else list(notes)
    thumb = V.chosen_thumb(p, work)
    thumb_error = ""
    if thumb is not None and V.shape_of(p) == "short":
        # 2026-12-11: 쇼츠 썸네일은 유튜브 처리가 끝난 뒤에 달아야 붙는다(유튜브 안내). 길어야 3분 기다린다
        job.step(0.86, "쇼츠는 유튜브가 영상 처리를 끝낸 뒤에 썸네일을 달아야 해서 기다리는 중이에요(1~3분)")
        if not youtube.wait_processed(app.google.youtube, vid):
            notes.append("유튜브 처리가 늦어서 처리 중에 썸네일을 달았어요. 쇼츠에 안 보이면 '썸네일 다시 올리기'를 눌러 주세요.")
    if thumb is not None:
        job.step(0.9, "썸네일을 올리는 중이에요")
        try:
            youtube.set_thumbnail(app.google.youtube, vid, thumb)
            notes.append("고른 썸네일을 올렸어요")
        except Exception as e:
            thumb_error = youtube.thumb_reason(e)
            notes.append("썸네일은 올리지 못했어요(" + thumb_error + "). 카드 '올리기'에서 '썸네일 다시 올리기'를 눌러 주세요.")
    for text in notes:
        job.step(note=text)

    if L["active"] and not hold:        # 묶음 마지막 영상: 기다리던 영상들도 같은 시각으로
        job.step(0.95, f"첫 공개 묶음 {L['count']}개를 {ko_time(slot)}에 한꺼번에 공개하도록 잡는 중이에요")
        more = _fix_batch(app, state, slot, skip=pid)
        for text in more:
            job.step(note=text)
        notes += more

    def done(p: dict[str, Any]) -> None:
        url = f"https://youtube.com/shorts/{vid}" if V.shape_of(p) == "short" else f"https://youtu.be/{vid}"
        p["upload"] = {"youtube_id": vid, "publish_at": "" if hold else slot.isoformat(), "at": now_iso(),
                       "url": url, "notes": notes}
        if thumb_error:
            p["upload"]["thumb_error"] = thumb_error
        if L["active"]:
            p["upload"].update(launch=True, hold=hold)
        if split and hold:
            p["upload"].update(hold=True, shorts_wait=True)
            note = "비공개로 올려 뒀어요. 롱폼 공개 시각이 잡히면 쇼츠 하루 일정에 맞춰 공개 시각을 잡아요"
        elif split:
            note = f"{ko_time(slot)} 공개 예약(쇼츠 하루 일정)"
        elif hold:
            note = (f"첫 공개 묶음 {L['k']}/{L['count']}: 비공개로 올려 뒀어요. "
                    f"{L['count']}개가 모이면 같은 시각에 한꺼번에 공개해요")
        elif L["active"]:
            note = f"{ko_time(slot)} 첫 공개(묶음 {L['count']}개 한꺼번에)"
        else:
            note = f"{ko_time(slot)} 공개 예약"
        mark(p, "schedule", APPROVED, error="", note=note)

    p = state.update_project(pid, done)
    if not split and not hold:         # 롱폼 공개 시각이 잡혔으면 기다리던 쇼츠도 하루 일정에 맞춰 잡는다
        for text in _fix_shorts(app, state):
            job.step(note=text)
    try:
        record_legacy(app.paths, p)
    except Exception:
        pass        # 예약 작업과 겹쳐서 못 남겼으면 스튜디오를 다음에 켤 때 다시 맞춘다


# ---------------------------------------------------------------------- 6-2. 올린 영상 다시 맞추기(0.5.1)
def _uploaded_id(p: dict[str, Any] | None) -> str:
    up = (p or {}).get("upload") or {}
    if not up.get("youtube_id"):
        raise StudioError("아직 유튜브에 올리지 않은 영상이에요.")
    if up.get("gone"):
        raise StudioError("유튜브에서 지워진 영상이에요.")
    return str(up["youtube_id"])


def fix_publish(app: Any, state: StudioState, pid: str) -> str:
    """정해 둔 공개 시각을 유튜브에 다시 건다(첫 공개 묶음에서 예약을 못 걸었을 때). 돌려주는 값: 알릴 말."""
    p = state.project(pid)
    vid = _uploaded_id(p)
    up = p["upload"]
    if up.get("hold") or not up.get("publish_at"):
        if up.get("shorts_wait"):
            raise StudioError("아직 공개 시각을 정하지 않았어요(롱폼 공개 시각이 잡히면 쇼츠 하루 일정에 맞춰 잡아요).")
        raise StudioError("아직 공개 시각을 정하지 않았어요(첫 공개 묶음이 다 모이면 같이 잡아요).")
    slot = datetime.fromisoformat(str(up["publish_at"]))
    if slot <= datetime.now(slot.tzinfo) + timedelta(minutes=5):
        raise StudioError("공개 예약 시각이 이미 지났어요. 유튜브 스튜디오에서 바로 공개하거나 새 시각으로 예약해 주세요.")
    youtube.set_publish(app.google.youtube, vid, upload_body(app, p, slot)["status"])

    def fn(q: dict[str, Any]) -> None:
        u = q["upload"]
        for key in ("publish_error", "error", "warned_publish"):
            u.pop(key, None)
        mark(q, "schedule", APPROVED, error="",
             note=f"{ko_time(slot)} 첫 공개(묶음으로 한꺼번에)" if u.get("launch") else f"{ko_time(slot)} 공개 예약")
    state.update_project(pid, fn)
    return f"{ko_time(slot)} 공개 예약을 유튜브에 걸었어요"


def fix_thumb(app: Any, state: StudioState, pid: str) -> str:
    """고른 썸네일을 유튜브에 다시 올린다(올릴 때 못 올렸거나, 올린 뒤에 다른 썸네일을 골랐을 때)."""
    p = state.project(pid)
    vid = _uploaded_id(p)
    made = V.ensure_thumbs(app, p, work_dir(app, pid))      # 0.7.1: 없으면 영상 장면으로 만든다
    if made:
        p = state.update_project(pid, lambda q: q.update(thumbs=made))
    thumb = V.chosen_thumb(p, work_dir(app, pid))
    if thumb is None:
        raise StudioError("올릴 썸네일이 없어요. 썸네일을 먼저 만들어 주세요.")
    youtube.set_thumbnail(app.google.youtube, vid, thumb)

    def fn(q: dict[str, Any]) -> None:
        u = q["upload"]
        for key in ("thumb_error", "warned_thumb"):
            u.pop(key, None)
        u["thumb_at"] = now_iso()
        u["thumb_file"] = thumb.name
    state.update_project(pid, fn)
    return "고른 썸네일을 유튜브에 올렸어요"


def record_legacy(paths: Any, p: dict[str, Any]) -> bool:
    """스튜디오에서 올린 영상을 기존 기록(data/state.json)에도 남긴다. 남겼으면 True.

    예약 작업의 성과 수집과 다음 공개 시각 계산이 이 영상도 보게 하려는 것이다. 이미 있으면 그대로 둔다.
    """
    up = p.get("upload") or {}
    if not up.get("youtube_id") or not p.get("script"):
        return False                    # 유튜브 없이 마무리한 영상은 기존 기록에 남기지 않는다
    store = Store(paths.state)
    if store.get(p["id"]):
        return False
    store.add({
        "id": p["id"], "topic_id": None, "topic": p["title"], "pillar": p.get("pillar", ""),
        "format": p.get("format", ""), "kind": p.get("kind", ""), "status": SCHEDULED,
        "script": p["script"], "risk": p.get("risk", ""),
        "video": str(paths.output / p["id"] / (p.get("video") or {}).get("file", "")),
        "publish_at": up.get("publish_at", ""), "youtube_id": up["youtube_id"], "studio": True,
    })
    return True


RUNNERS = {"plan": plan, "script": script, "voice": voice, "edit": edit, "check": check, "schedule": schedule}
