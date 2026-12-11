"""0.5.1 잘 터진 영상 찾기와 '터지는 공식' 노트.

1. 시장조사로 모은 영상 가운데 '터진 영상'을 고른다:
   - 구독자 수에 비해 조회수가 몇 배인지(배수), 올린 뒤 하루 평균 조회수, 그 채널 평소 조회수에 비해 몇 배인지
2. 고른 영상을 제미니가 직접 본다(유튜브 주소): 첫 3초, 구성, 편집 속도, 자막, 화면 재료, 배경음악·효과음, 감정
3. Claude 가 분석을 모아 이 채널에 맞는 '터지는 공식' 노트를 쓴다(주제 고르기 규칙, 첫 문장 틀, 제목 틀,
   음악·화면 연출, 피할 것, 점수를 매긴 주제 후보). 노트는 대본·연출·주제 고르기에 매번 들어간다.
남의 문장·음악을 베끼지 않는다. 구조와 방법만 배운다.
"""
from __future__ import annotations

import json
import statistics
from datetime import date, datetime
from typing import Any, Callable

import requests

from .. import gemini as G
from .research import _S, _obj, _strs, ko_num

Step = Callable[[str], None]
ANALYSIS_MODELS = ("gemini-3-flash", "gemini-3-flash-preview", "gemini-2.5-flash", "gemini-2.5-pro")

VIDEO_PROMPT = """이 유튜브 영상을 처음부터 끝까지 보고, 왜 조회수가 잘 나왔는지 우리 채널이 배울 점을 분석해 줘.
남의 문장을 그대로 옮기지 말고 '방법'으로 정리해. 아래 JSON 으로만 답해(한국어).
{
 "hook": "첫 3초에 보이는 화면과 말(요약)",
 "hook_type": "질문 / 충격 사실 / 반전 / 경고 / 숫자 / 비교 / 사연 / 시연 가운데",
 "structure": ["0~3초: ...", "3~10초: ...", "..."],
 "pace": "화면이 바뀌는 간격(예: 1.5초마다)",
 "visuals": "실사·AI 그림·모션그래픽·얼굴 출연·자료 화면 중 무엇을 어떻게",
 "captions": "자막 위치·크기·색·강조 방법",
 "music": {"genre": "장르", "tempo": "느림/보통/빠름(대략 BPM)", "mood": "bright/calm/tense/warm/dramatic 가운데",
           "where": "어디서 깔고 어디서 멈추거나 바뀌는지", "volume": "목소리에 비해 크기"},
 "sfx": "효과음을 어디에 어떻게",
 "emotion": "건드리는 감정(호기심, 걱정, 손해, 놀람 등)",
 "why": "잘 된 까닭 3가지 이내",
 "steal": ["우리 채널에 가져올 방법 2~4개(문장 베끼기 아님)"],
 "avoid": "따라 하면 안 되는 것(과장, 허위, 저작권)"
}"""

NOTES_SCHEMA: dict[str, Any] = _obj({
    "summary": {"type": "string", "description": "이번 분석에서 찾은 핵심 한 문단"},
    "rules": {"type": "array", "items": _S, "description": "주제 고르기·대본 쓰기에 바로 쓸 규칙 5~10개"},
    "hooks": {"type": "array", "items": _S, "description": "첫 문장 틀 4~8개(빈칸은 □)"},
    "titles": {"type": "array", "items": _S, "description": "제목 틀 4~8개"},
    "visual": {"type": "array", "items": _S, "description": "화면·자막·편집 규칙 3~6개"},
    "music": {"type": "array", "description": "배경음악 쓰는 법 2~5개",
              "items": _obj({"mood": {"type": "string", "enum": ["bright", "calm", "tense", "warm", "dramatic"]},
                             "where": _S, "evidence": _S})},
    "avoid": {"type": "array", "items": _S, "description": "피할 것 3~6개"},
    "topics": {"type": "array", "description": "지금 만들면 잘될 주제 6~10개(점수 높은 순)",
               "items": _obj({"title": _S, "format": _S, "pillar": _S, "score": {"type": "integer"},
                              "why": _S, "evidence": _S})},
    "caveats": {"type": "array", "items": _S},
})

NOTES_SYSTEM = (
    "너는 유튜브 채널 성장 분석가다. 같은 분야에서 '터진 영상'의 숫자와 영상 분석을 보고, 이 채널이 조회수를 내는 "
    "'터지는 공식' 노트를 쓴다.\n"
    "- 근거는 자료에 있는 영상·숫자만 쓴다. 지어내지 않는다. evidence 에는 '제목(채널, 조회수, 구독자 대비 n배)'처럼 적는다.\n"
    "- 규칙은 바로 따라 할 수 있게 구체적으로(예: '첫 문장에 손해 금액을 숫자로', '3초 안에 반전 예고').\n"
    "- 대표님 방침: 주제·제목·썸네일·대본은 극단적이고 호기심을 자극하게. 단, 사실은 지어내지 않고 영상에서 꼭 답을 준다.\n"
    "- 건강·돈·법 주제는 과장·효능 단정·허위가 되지 않게 avoid 에 적는다.\n"
    "- topics 의 score 는 0~100: 비슷한 터진 영상의 배수·조회수, 지금 관심(최근성), 우리 채널이 다룰 수 있는지로 매긴다.\n"
    "- 지난 노트가 있으면 이번 자료로 고칠 곳만 고치고, 근거가 약해진 규칙은 뺀다."
)


# ---------------------------------------------------------------------- 1. 터진 영상 고르기
def channel_subs(yt: Any, ids: list[str]) -> dict[str, int | None]:
    out: dict[str, int | None] = {}
    ids = [i for i in dict.fromkeys(ids) if i]
    for k in range(0, len(ids), 50):
        res = yt.channels().list(part="statistics", id=",".join(ids[k:k + 50])).execute()
        for it in res.get("items") or []:
            st = it.get("statistics") or {}
            out[it.get("id", "")] = None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount") or 0)
    return out


def _age_days(published: str, today: date) -> int:
    try:
        return max(1, (today - datetime.strptime(published[:10], "%Y-%m-%d").date()).days)
    except ValueError:
        return 30


def outliers(data: dict[str, Any], subs: dict[str, int | None], today: date | None = None,
             limit: int = 12) -> list[dict[str, Any]]:
    """시장조사 자료에서 터진 영상을 고른다(배수·하루 조회수가 높은 순)."""
    today = today or date.today()
    rows: dict[str, dict[str, Any]] = {}
    for g in data.get("market") or []:
        for v in g.get("videos") or []:
            rows.setdefault(v["id"], {**v, "keyword": g.get("keyword", "")})
    for c in data.get("channels") or []:
        if c.get("error"):
            continue
        recent = c.get("recent") or []
        med = statistics.median([x["views"] for x in recent]) if recent else 0
        for v in recent:
            r = rows.setdefault(v["id"], {**v, "channel_id": c.get("id", ""), "keyword": "(지켜보는 채널)"})
            r["channel_median"] = med
            subs.setdefault(c.get("id", ""), c.get("subs"))
    out = []
    for r in rows.values():
        s = subs.get(r.get("channel_id", ""))
        r["subs"] = s
        r["ratio"] = round(r["views"] / max(s or 0, 1000), 1) if s is not None else None
        r["per_day"] = int(r["views"] / _age_days(r.get("published", ""), today))
        med = r.get("channel_median") or 0
        r["vs_median"] = round(r["views"] / med, 1) if med else None
        score = (r["ratio"] or 0) * 2 + (r["vs_median"] or 0) * 2 + min(r["per_day"] / 2000, 10)
        r["score"] = round(score, 1)
        if r["views"] >= 5000 and ((r["ratio"] or 0) >= 2 or (r["vs_median"] or 0) >= 2.5 or r["per_day"] >= 3000):
            out.append(r)
    out.sort(key=lambda r: r["score"], reverse=True)
    return out[:limit]


def comments(yt: Any, video_id: str, n: int = 5) -> list[str]:
    try:
        res = yt.commentThreads().list(part="snippet", videoId=video_id, order="relevance", maxResults=n,
                                       textFormat="plainText").execute()
    except Exception:
        return []
    out = []
    for it in res.get("items") or []:
        top = ((it.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
        t = str(top.get("textDisplay") or "").strip().replace("\n", " ")
        if t:
            out.append(t[:160])
    return out


# ---------------------------------------------------------------------- 2. 제미니가 영상 보기
def _pick_model(key: str) -> list[str]:
    try:
        r = requests.get(G.API, headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=15)
        names = [str(m.get("name", "")).split("/", 1)[-1] for m in (r.json() or {}).get("models") or []]
    except Exception:
        names = []
    have = [m for m in ANALYSIS_MODELS if m in names]
    return have or list(ANALYSIS_MODELS)


def watch_video(key: str, video_id: str, models: list[str], http: Any = None) -> dict[str, Any]:
    """제미니에게 유튜브 영상을 보여 주고 분석을 받는다."""
    http = http or requests
    body = {"contents": [{"parts": [{"file_data": {"file_uri": f"https://www.youtube.com/watch?v={video_id}"}},
                                    {"text": VIDEO_PROMPT}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4}}
    last = ""
    for model in models:
        try:
            r = http.post(f"{G.API}/{model}:generateContent", json=body, timeout=180,
                          headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        except requests.RequestException as e:
            last = type(e).__name__
            continue
        if r.status_code == 404:
            last = f"{model} 없음"
            continue
        if r.status_code != 200:
            last = f"HTTP {r.status_code}: {G._why(r)}"
            continue
        try:
            data = r.json() or {}
            text = "".join(p.get("text", "") for c in data.get("candidates") or []
                           for p in (c.get("content") or {}).get("parts") or [])
            out = json.loads(text[text.find("{"): text.rfind("}") + 1])
            out["model"] = model
            return out
        except (ValueError, KeyError):
            last = "답을 읽지 못했어요"
    raise G.GeminiError(last or "영상 분석 실패")


# ---------------------------------------------------------------------- 3. 노트
def evidence_line(v: dict[str, Any]) -> str:
    kind = "쇼츠" if v.get("short") else "롱폼"
    bits = [f"조회 {ko_num(v.get('views', 0))}"]
    if v.get("subs") is not None:
        bits.append(f"구독자 {ko_num(v.get('subs'))}")
    if v.get("ratio"):
        bits.append(f"구독자 대비 {v['ratio']}배")
    if v.get("vs_median"):
        bits.append(f"채널 평소의 {v['vs_median']}배")
    bits.append(f"하루 {ko_num(v.get('per_day', 0))}회")
    return f"{v.get('title', '')} ({v.get('channel', '')}, {kind}, {', '.join(bits)}, {v.get('published', '')})"


def notes_input(found: list[dict[str, Any]], own: dict[str, Any] | None, prev: dict[str, Any] | None) -> str:
    parts = ["[터진 영상]"]
    for v in found:
        parts.append("- " + evidence_line(v) + f" / 검색어: {v.get('keyword', '')}")
        a = v.get("analysis")
        if a:
            parts.append("  분석: " + json.dumps({k: a.get(k) for k in ("hook", "hook_type", "structure", "pace",
                                                                       "visuals", "captions", "music", "sfx",
                                                                       "emotion", "why", "steal", "avoid")
                                                 if a.get(k)}, ensure_ascii=False)[:1800])
        said = v.get("top_comments") if isinstance(v.get("top_comments"), list) else \
            (v.get("comments") if isinstance(v.get("comments"), list) else [])     # 0.5.2: comments 는 댓글 수(숫자)일 수 있다
        if said:
            parts.append("  댓글: " + " / ".join(str(x) for x in said[:4]))
    if own and not own.get("error"):
        top = sorted(own.get("recent") or [], key=lambda x: x.get("views", 0), reverse=True)[:6]
        parts.append("\n[우리 채널 최근 영상]")
        parts += ["- " + f"{x.get('title', '')} (조회 {ko_num(x.get('views', 0))}, {x.get('published', '')})" for x in top]
    if prev and prev.get("notes"):
        parts.append("\n[지난 노트]\n" + json.dumps(prev["notes"], ensure_ascii=False)[:4000])
    return "\n".join(parts)


def notes_text(v: dict[str, Any] | None, limit: int = 2600) -> str:
    """대본·연출·주제 고르기에 넣을 짧은 글."""
    n = (v or {}).get("notes") or {}
    if not n:
        return ""
    lines: list[str] = []
    if n.get("summary"):
        lines.append(f"요약: {n['summary']}")
    for key, label in (("rules", "규칙"), ("hooks", "첫 문장 틀"), ("titles", "제목 틀"), ("visual", "화면"),
                       ("avoid", "피할 것")):
        if n.get(key):
            lines.append(f"{label}: " + " / ".join(str(x) for x in n[key][:8]))
    if n.get("music"):
        lines.append("배경음악: " + " / ".join(f"{m.get('mood')}: {m.get('where')}" for m in n["music"][:4]))
    text = "\n".join(lines)
    return text[:limit]


def run(app: Any, yt: Any, data: dict[str, Any], prev: dict[str, Any] | None, step: Step,
        gemini_key: str = "", max_videos: int = 8) -> dict[str, Any]:
    """터진 영상을 고르고(숫자), 제미니로 영상을 보고, Claude 로 노트를 쓴다. 실패한 부분은 errors 에 남긴다."""
    errors: list[str] = []
    ids = [v.get("channel_id", "") for g in data.get("market") or [] for v in g.get("videos") or []]
    subs: dict[str, int | None] = {}
    if yt is not None and ids:
        try:
            subs = channel_subs(yt, ids)
        except Exception as e:
            errors.append(f"채널 구독자 수를 가져오지 못했어요({type(e).__name__})")
    found = outliers(data, subs)
    step(f"터진 영상 {len(found)}개를 찾았어요")
    if yt is not None:
        for v in found[:max_videos]:
            try:
                v["top_comments"] = comments(yt, v["id"])      # 댓글 글(댓글 수인 comments 와 따로 둔다)
            except Exception:
                v["top_comments"] = []
    if gemini_key and found:
        models = _pick_model(gemini_key)
        for k, v in enumerate(found[:max_videos]):
            step(f"제미니가 터진 영상을 보는 중이에요({k + 1}/{min(len(found), max_videos)})")
            try:
                v["analysis"] = watch_video(gemini_key, v["id"], models)
            except Exception as e:
                errors.append(f"영상 분석 실패: {v.get('title', '')[:30]}({str(e)[:80]})")
    elif not gemini_key:
        errors.append("제미니 키가 없어서 영상 내용 분석(첫 3초·음악·편집)은 빠졌어요")
    notes: dict[str, Any] = {}
    if found:
        step("'터지는 공식' 노트를 쓰는 중이에요")
        try:
            notes = app.brain.ask_json(NOTES_SYSTEM, f"오늘 날짜: {date.today().isoformat()}\n{app.brain.channel_brief()}\n\n"
                                       + notes_input(found, data.get("own"), prev), NOTES_SCHEMA,
                                       effort="medium", think=True)
        except Exception as e:
            errors.append(f"노트를 쓰지 못했어요({str(e)[:120]})")
    keep = [{k: v.get(k) for k in ("id", "title", "channel", "views", "subs", "ratio", "vs_median", "per_day",
                                   "published", "short", "keyword", "score", "analysis", "comments", "top_comments")} for v in found]
    out = {"at": datetime.now().isoformat(timespec="seconds"), "videos": keep, "errors": errors,
           "notes": notes or (prev or {}).get("notes") or {}}
    if not notes and prev and prev.get("notes"):
        out["stale"] = True
    return out


def data_section(v: dict[str, Any] | None) -> str:
    """시장조사 보고서 자료에 붙일 글."""
    if not v or not v.get("videos"):
        return ""
    parts = ["\n[터진 영상(구독자 대비 조회수·하루 조회수로 고른 것)]"]
    for x in v["videos"][:10]:
        parts.append("- " + evidence_line(x))
        a = x.get("analysis") or {}
        if a.get("why"):
            parts.append(f"  잘 된 까닭(제미니 분석): {json.dumps(a.get('why'), ensure_ascii=False)[:300]}")
    t = notes_text(v)
    if t:
        parts.append("\n['터지는 공식' 노트]\n" + t)
    return "\n".join(parts)
