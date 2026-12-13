"""시장 조사: 유튜브 인기 영상, 지켜보는 채널, 우리 채널, 최근 소식을 모아 보고서를 쓴다.

유튜브 자료는 연결해 둔 구글 계정(읽기 권한)으로 가져오고, 최근 소식은 Claude 웹 검색으로 확인한다.
한 부분이 실패해도 나머지로 보고서를 쓰고, 무엇을 못 가져왔는지 보고서에 적는다.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from .. import profile as profmod

DURATION_RE = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")
Step = Callable[[str], None]


# ---------------------------------------------------------------------- 작은 도구
def iso_seconds(text: str) -> int:
    """유튜브 길이 표기(PT1M5S) → 초."""
    m = DURATION_RE.fullmatch(text or "")
    if not m:
        return 0
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def _int(x: Any) -> int:
    try:
        return int(x or 0)
    except (TypeError, ValueError):
        return 0


def ko_num(n: int | None) -> str:
    """12345 → 1.2만 (사람이 읽기 쉬운 숫자)."""
    if n is None:
        return "비공개"
    if n >= 100_000_000:
        return f"{n / 100_000_000:.1f}억".replace(".0억", "억")
    if n >= 10_000:
        return f"{n / 10_000:.1f}만".replace(".0만", "만")
    if n >= 1_000:
        return f"{n / 1_000:.1f}천".replace(".0천", "천")
    return str(n)


def clock(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def video_row(item: dict[str, Any]) -> dict[str, Any]:
    sn, st, cd = item.get("snippet", {}), item.get("statistics", {}), item.get("contentDetails", {})
    secs = iso_seconds(cd.get("duration", ""))
    return {
        "id": item.get("id", ""), "title": sn.get("title", ""), "channel": sn.get("channelTitle", ""),
        "channel_id": sn.get("channelId", ""), "published": (sn.get("publishedAt") or "")[:10],
        "views": _int(st.get("viewCount")), "likes": _int(st.get("likeCount")),
        "comments": _int(st.get("commentCount")), "seconds": secs, "short": 0 < secs <= 180,
    }


def videos_by_id(yt: Any, ids: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in range(0, len(ids), 50):
        res = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50])).execute()
        out += [video_row(it) for it in res.get("items", [])]
    return out


# ---------------------------------------------------------------------- 1. 유튜브 인기 영상
def market(yt: Any, keywords: list[str], days: int, per_keyword: int = 8,
           step: Step | None = None) -> list[dict[str, Any]]:
    """검색어마다 최근 days일 동안 올라온 영상 가운데 조회수가 높은 것."""
    after = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for kw in keywords:
        if step:
            step(f"유튜브 검색: {kw}")
        res = yt.search().list(part="id", q=kw, type="video", order="viewCount", publishedAfter=after,
                               regionCode="KR", relevanceLanguage="ko", maxResults=per_keyword).execute()
        ids = [x["id"]["videoId"] for x in res.get("items", []) if (x.get("id") or {}).get("videoId")]
        rows = sorted(videos_by_id(yt, ids), key=lambda r: r["views"], reverse=True) if ids else []
        out.append({"keyword": kw, "videos": rows})
    return out


# ---------------------------------------------------------------------- 2. 지켜보는 채널
def _channel_query(handle: str) -> dict[str, str]:
    from urllib.parse import unquote

    h = unquote(handle.strip())
    m = re.search(r"youtube\.com/(?:channel/(UC[\w-]{22})|(@[^/?\s]+))", h)
    if m:
        h = m.group(1) or m.group(2)
    if re.fullmatch(r"UC[\w-]{22}", h):
        return {"id": h}
    return {"forHandle": h if h.startswith("@") else "@" + h}


def channel_info(yt: Any, query: dict[str, Any], recent: int = 8) -> dict[str, Any] | None:
    res = yt.channels().list(part="snippet,statistics,contentDetails", **query).execute()
    items = res.get("items") or []
    if not items:
        return None
    ch = items[0]
    st = ch.get("statistics", {})
    uploads = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads", "")
    vids: list[dict[str, Any]] = []
    if uploads and recent > 0:
        pl = yt.playlistItems().list(part="contentDetails", playlistId=uploads,
                                     maxResults=min(50, recent)).execute()
        ids = [x["contentDetails"]["videoId"] for x in pl.get("items", [])
               if (x.get("contentDetails") or {}).get("videoId")]
        vids = videos_by_id(yt, ids) if ids else []
        vids.sort(key=lambda r: r["published"], reverse=True)
    return {
        "id": ch.get("id", ""), "title": (ch.get("snippet") or {}).get("title", ""),
        "subs": None if st.get("hiddenSubscriberCount") else _int(st.get("subscriberCount")),
        "views": _int(st.get("viewCount")), "videos": _int(st.get("videoCount")), "recent": vids,
    }


def watch(yt: Any, handles: list[str], recent: int = 8, step: Step | None = None) -> list[dict[str, Any]]:
    out = []
    for h in handles:
        if step:
            step(f"채널 확인: {h}")
        try:
            info = channel_info(yt, _channel_query(h), recent)
        except Exception as e:  # 한 채널이 안 돼도 나머지는 계속
            out.append({"handle": h, "error": f"가져오지 못했어요({type(e).__name__})"})
            continue
        out.append({"handle": h, **info} if info else {"handle": h, "error": "채널을 찾지 못했어요"})
    return out


def add_changes(channels: list[dict[str, Any]], before: list[dict[str, Any]] | None,
                before_at: str = "") -> None:
    """지난 조사 때와 비교한 변화(구독자·조회·영상 수)를 붙인다."""
    old = {c.get("id"): c for c in (before or []) if c.get("id")}
    for c in channels:
        o = old.get(c.get("id"))
        if not o:
            continue
        c["since"] = before_at[:10]
        if c.get("subs") is not None and o.get("subs") is not None:
            c["d_subs"] = c["subs"] - o["subs"]
        c["d_views"] = c.get("views", 0) - o.get("views", 0)
        c["d_videos"] = c.get("videos", 0) - o.get("videos", 0)


# ---------------------------------------------------------------------- 3. 우리 채널
def own(yt: Any, analytics: Any = None, recent: int = 30) -> dict[str, Any]:
    info = channel_info(yt, {"mine": True}, recent)
    if not info:
        raise RuntimeError("연결된 구글 계정에서 유튜브 채널을 찾지 못했어요.")
    info["last28"] = None
    if analytics is not None:
        try:
            end = date.today()
            res = analytics.reports().query(
                ids="channel==MINE", startDate=(end - timedelta(days=28)).isoformat(), endDate=end.isoformat(),
                metrics="views,estimatedMinutesWatched,subscribersGained,subscribersLost").execute()
            row = (res.get("rows") or [[0, 0, 0, 0]])[0]
            info["last28"] = {"views": _int(row[0]), "minutes": _int(row[1]),
                              "subs_gained": _int(row[2]), "subs_lost": _int(row[3])}
        except Exception as e:
            info["last28_error"] = f"최근 28일 통계를 가져오지 못했어요({type(e).__name__})"
        try:                                # 0.7.5 성과 분석: 영상마다 평균 시청 비율·구독 증가
            info["video_stats"] = own_videos(analytics)
        except Exception as e:
            info["video_stats_error"] = f"영상마다 시청 비율을 가져오지 못했어요({type(e).__name__})"
    return info


def own_videos(analytics: Any, days: int = 90) -> dict[str, dict[str, Any]]:
    """0.7.5: 우리 채널 영상마다 평균 시청 비율·평균 시청 시간·구독 증가(최근 days 일, 조회 많은 순 50편).
    유튜브 분석 숫자는 2~3일 늦게 나와서, 막 올린 영상은 아직 없을 수 있다."""
    end = date.today()
    res = analytics.reports().query(
        ids="channel==MINE", startDate=(end - timedelta(days=days)).isoformat(), endDate=end.isoformat(),
        metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained",
        dimensions="video", sort="-views", maxResults=50).execute()
    cols = [str((c or {}).get("name") or "") for c in res.get("columnHeaders") or []]
    out: dict[str, dict[str, Any]] = {}
    for row in res.get("rows") or []:
        r = dict(zip(cols, row))
        vid = str(r.get("video") or "")
        if not vid:
            continue
        try:
            pct = round(float(r.get("averageViewPercentage") or 0), 1)
        except (TypeError, ValueError):
            pct = 0.0
        out[vid] = {"views": _int(r.get("views")), "minutes": _int(r.get("estimatedMinutesWatched")),
                    "avg_sec": _int(r.get("averageViewDuration")), "avg_pct": pct,
                    "subs": _int(r.get("subscribersGained"))}
    return out


# ---------------------------------------------------------------------- 4. 최근 소식
NEWS_SYSTEM = profmod.DRIVER["news_system"]      # 첫콜막콜 값(다른 묶음은 틀에 따로 있다)


def news(brain: Any, days: int, max_uses: int = 6) -> dict[str, Any]:
    prof = profmod.of_brain(brain)
    user = (
        f"오늘 날짜: {date.today().isoformat()}\n{brain.channel_brief()}\n\n"
        + prof["news_ask"].format(days=days)
    )
    out = brain.ask_text(prof["news_system"], [{"role": "user", "content": user}], effort="medium",
                         search_uses=max_uses)
    return {"notes": out["text"], "citations": list(out.get("citations") or [])}


# ---------------------------------------------------------------------- 5. 보고서
def _strs() -> dict[str, Any]:
    return {"type": "array", "items": {"type": "string"}}


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_S = {"type": "string"}
REPORT_SCHEMA: dict[str, Any] = _obj({
    "headline": {"type": "string", "description": "이번 조사의 결론 한 문장"},
    "summary": {"type": "array", "items": _S, "description": "핵심 3~5문장. 숫자 근거를 넣는다"},
    "hot_topics": {"type": "array", "description": "지금 조회가 몰리는 주제 3~6개",
                   "items": _obj({"topic": _S, "evidence": _strs(), "takeaway": _S})},
    "formats": {"type": "array", "description": "형식(쇼츠·롱폼·사연·따라 하기 등)별로 본 것 2~4개",
                "items": _obj({"name": _S, "evidence": _S, "takeaway": _S})},
    "competitors": {"type": "array", "description": "지켜보는 채널의 움직임",
                    "items": _obj({"channel": _S, "what": _S, "note": _S})},
    "our_channel": _obj({"status": _S, "strengths": _strs(), "weaknesses": _strs()}),
    "calendar": {"type": "array", "description": "앞으로 챙길 날짜와 제도 변화",
                 "items": _obj({"when": _S, "what": _S, "why": _S})},
    "options": {"type": "array", "description": "회의에서 고를 방향 선택지 2~3개",
                "items": _obj({"name": _S, "what": _S, "pros": _S, "cons": _S})},
    "questions": {"type": "array", "items": _S, "description": "회의에서 대표님께 물을 질문 3~5개"},
    "topic_candidates": {"type": "array", "description": "만들 만한 영상 주제 5~8개(터질 가능성 점수 높은 순)",
                         "items": _obj({"title": _S, "format": _S, "pillar": _S, "why": _S,
                                        "score": {"type": "integer", "description": "터질 가능성 0~100"},
                                        "evidence": {"type": "string", "description": "비슷한 터진 영상 근거"}})},
    "caveats": {"type": "array", "items": _S, "description": "이 보고서를 볼 때 조심할 점, 확인 못 한 점"},
})

def report_system(prof: dict[str, Any], channel: str) -> str:
    return (
        prof["report_intro"].format(channel=channel, owner_short=prof["owner_short"])
        + "규칙:\n"
        "- 자료에 있는 숫자와 제목만 근거로 쓴다. 자료에 없는 숫자를 만들지 않는다. 추정은 '추정'이라고 밝힌다.\n"
        "- 검색어와 상관없는 영상(연예, 게임, 다른 업종)은 무시한다.\n"
        "- 조회수가 큰 영상은 구독자가 많은 채널 것일 수 있다. 작은 채널에서도 통한 사례를 따로 본다.\n"
        "- 방향은 네가 정하지 않는다. 선택지와 장단점을 주고, 회의에서 대표님이 정하게 질문을 준비한다.\n"
        + prof["report_rule"]
        + "- evidence 에는 '영상 제목 (채널, 조회수)'처럼 자료에서 그대로 가져온 근거를 적는다.\n"
        "- 자료가 비어 있는 부분은 지어내지 말고 caveats 에 적는다."
    )


REPORT_SYSTEM = report_system(profmod.DRIVER, profmod.DRIVER["default_name"])


def _video_line(v: dict[str, Any]) -> str:
    kind = "쇼츠" if v.get("short") else f"롱폼 {clock(v.get('seconds', 0))}"
    return f"- {v.get('title', '')} | {v.get('channel', '')} | 조회 {ko_num(v.get('views', 0))} | {v.get('published', '')} | {kind}"


def data_text(data: dict[str, Any], days: int) -> str:
    """보고서 작성용으로 모은 자료를 글로 푼다."""
    parts: list[str] = []
    mk = data.get("market") or []
    if mk:
        parts.append(f"[유튜브 인기 영상: 최근 {days}일 동안 올라온 것, 검색어별 조회수 순]")
        for group in mk:
            parts.append(f"# 검색어: {group['keyword']}")
            parts += [_video_line(v) for v in group.get("videos", [])[:8]] or ["- (결과 없음)"]
    chs = [c for c in data.get("channels") or [] if not c.get("error")]
    if chs:
        parts.append("\n[지켜보는 채널]")
        for c in chs:
            delta = ""
            if "d_views" in c:
                ds = f"구독자 {c['d_subs']:+d}, " if "d_subs" in c else ""
                delta = f" / {c.get('since', '')} 조사 뒤 변화: {ds}조회 {c['d_views']:+d}, 영상 {c['d_videos']:+d}개"
            parts.append(f"# {c['title']}: 구독자 {ko_num(c.get('subs'))}, 누적 조회 {ko_num(c.get('views', 0))}, "
                         f"영상 {c.get('videos', 0)}개{delta}")
            parts += [_video_line(v) for v in c.get("recent", [])[:6]]
    o = data.get("own")
    if o and not o.get("error"):
        parts.append("\n[우리 채널]")
        parts.append(f"# {o['title']}: 구독자 {ko_num(o.get('subs'))}, 누적 조회 {ko_num(o.get('views', 0))}, "
                     f"영상 {o.get('videos', 0)}개")
        if o.get("last28"):
            l = o["last28"]
            parts.append(f"최근 28일: 조회 {l['views']}, 시청 {l['minutes']}분, 구독 +{l['subs_gained']} / -{l['subs_lost']}")
        parts += [_video_line(v) for v in sorted(o.get("recent", []), key=lambda v: v["views"], reverse=True)[:12]]
    n = data.get("news")
    if n and n.get("notes"):
        parts.append("\n[최근 소식(웹 검색으로 확인)]")
        parts.append(n["notes"])
    try:
        from .viral import data_section       # 0.5.1: 터진 영상과 '터지는 공식' 노트

        sec = data_section(data.get("viral"))
        if sec:
            parts.append(sec)
    except Exception:
        pass
    errs = data.get("errors") or []
    if errs:
        parts.append("\n[가져오지 못한 자료]")
        parts += [f"- {e}" for e in errs]
    return "\n".join(parts)


def report_effort(brain: Any) -> str:
    """보고서를 쓸 때의 추론 단계.

    Sonnet 은 한 단계 올려(high) 쓴다. Opus 5.5 는 기본 단계(medium)에서도 충분히 길게 생각하고,
    단계를 더 올리면 답이 나오기까지 너무 오래 걸릴 수 있다.
    """
    model = str(getattr(brain, "think_model", lambda: "")())
    return "high" if "sonnet" in model else "medium"


def write_report(brain: Any, data: dict[str, Any], days: int, direction_text: str = "",
                 prev_headline: str = "", info: dict[str, Any] | None = None) -> dict[str, Any]:
    user = (
        f"오늘 날짜: {date.today().isoformat()}\n{brain.channel_brief()}\n\n"
        + (f"지금 방향 초안:\n{direction_text}\n\n" if direction_text else "")
        + (f"지난 보고서의 결론: {prev_headline}\n\n" if prev_headline else "")
        + "조사 자료:\n" + data_text(data, days)
        + "\n\n이 자료로 보고서를 써 줘."
    )
    prof = profmod.of_brain(brain)
    return brain.ask_json(report_system(prof, profmod.channel_name(brain, prof)), user, REPORT_SCHEMA,
                          effort=report_effort(brain), think=True, info=info)


# ---------------------------------------------------------------------- 보고서 → 글
def report_text(report: dict[str, Any] | None, limit: int = 6000) -> str:
    """회의나 기획에서 Claude에게 보여 줄 보고서 요약."""
    if not report:
        return "(아직 보고서가 없어요)"
    b = report.get("body") or {}
    lines = [f"보고서 {report.get('id', '')} ({report.get('created_at', '')[:10]}): {b.get('headline', '')}"]
    lines += [f"- {s}" for s in b.get("summary", [])]
    if b.get("hot_topics"):
        lines.append("뜨는 주제:")
        for t in b["hot_topics"]:
            ev = "; ".join(t.get("evidence", [])[:3])
            lines.append(f"- {t.get('topic', '')}: {t.get('takeaway', '')} (근거: {ev})")
    if b.get("formats"):
        lines.append("형식:")
        lines += [f"- {f.get('name', '')}: {f.get('takeaway', '')} ({f.get('evidence', '')})" for f in b["formats"]]
    if b.get("competitors"):
        lines.append("다른 채널:")
        lines += [f"- {c.get('channel', '')}: {c.get('what', '')} {c.get('note', '')}" for c in b["competitors"]]
    oc = b.get("our_channel") or {}
    if oc.get("status"):
        lines.append(f"우리 채널: {oc['status']} / 강점: {', '.join(oc.get('strengths', []))} / "
                     f"약점: {', '.join(oc.get('weaknesses', []))}")
    if b.get("calendar"):
        lines.append("챙길 날짜:")
        lines += [f"- {c.get('when', '')}: {c.get('what', '')} ({c.get('why', '')})" for c in b["calendar"]]
    if b.get("options"):
        lines.append("방향 선택지:")
        lines += [f"- {o.get('name', '')}: {o.get('what', '')} / 좋은 점: {o.get('pros', '')} / 걸리는 점: {o.get('cons', '')}"
                  for o in b["options"]]
    if b.get("topic_candidates"):
        lines.append("주제 후보:")
        lines += [f"- {t.get('title', '')} ({t.get('format', '')}, {t.get('pillar', '')}): {t.get('why', '')}"
                  for t in b["topic_candidates"]]
    if b.get("caveats"):
        lines.append("조심할 점:")
        lines += [f"- {c}" for c in b["caveats"]]
    return "\n".join(lines)[:limit]
