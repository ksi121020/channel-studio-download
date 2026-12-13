"""0.7.5 성과 분석(대표님 2026-12-13: "성과분석은 니가 알아서 추천해서 만들어줘").

우리가 만든 영상(스튜디오 카드로 올린 영상)의 숫자를 같은 모양(쇼츠·롱폼)의 우리 채널 영상과 견주어
- 잘 된 편·덜 된 편과 그 까닭(짐작)을 찾고,
- 올린 뒤 7일 동안 날마다 조회수를 모으고(하루 한 번 저절로 숫자를 가져온다 — hub.check_perf),
- 다음 회의에서 이야기할 안건을 만든다(성과 화면 '회의실로' 단추 · 회의방 Claude 도 같은 내용을 본다).

AI 를 부르지 않는 규칙 계산이라 돈이 들지 않고, 같은 숫자면 늘 같은 답이 나온다.
숫자가 적을 때는 억지로 결론을 내지 않는다(견줄 영상이 같은 모양으로 3편은 있어야 한다).

견주는 법(같은 시기끼리 — 몇 년 된 영상은 조회가 오래 쌓여서 며칠 된 영상과 견주면 늘 '덜 됨'이 된다):
- 올린 뒤 7일째(없으면 3일째) 조회가 같은 모양 영상 3편 이상에 쌓여 있으면 그 날짜끼리 견준다.
- 아니면 올린 지 3~60일 된 같은 모양 영상의 지금 조회수 가운데 값과 견준다.
"""
from __future__ import annotations

import re
import statistics
from datetime import date, datetime
from typing import Any, Callable

YOUNG_DAYS = 3            # 올린 지 3일이 안 된 영상은 '아직 이르다'(중간값과 견주지 않는다)
TRACK_DAYS = 30           # 올린 지 30일까지 날마다 조회수를 적어 둔다
KEEP_POINTS = 31          # 영상마다 남기는 날짜 수
MIN_POOL = 3              # 같은 모양 영상이 3편은 있어야 중간값을 쓴다
POOL_DAYS = 60            # 지금 조회수로 견줄 때는 올린 지 60일 안의 영상만(몇 년 된 영상은 조회가 오래 쌓였다)
TOP = 1.5                # 중간값의 1.5배 이상이면 '잘 됨'
LOW = 0.6                 # 0.6배 이하이면 '덜 됨'
RATE_MIN_VIEWS = 30       # 좋아요 비율은 조회가 30회는 넘어야 본다
AUTO_HOUR = 9             # 하루 한 번, 이 시각이 지나면 숫자를 저절로 가져온다
RETRY_SECONDS = 6 * 3600  # 저절로 가져오기가 실패하면 6시간 뒤에 다시
MARK_KO = {"top": "잘 됨", "mid": "보통", "low": "덜 됨", "young": "아직 이름", "wait": "공개 전", "few": "견줄 영상 부족"}


def _day(text: Any) -> date | None:
    try:
        return date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


def _median(xs: list[Any]) -> float | None:
    vals = [float(x) for x in xs if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return statistics.median(vals) if vals else None


def _fmt(short: bool) -> str:
    return "쇼츠" if short else "롱폼"


def _g(x: float | None) -> str:
    """12.0 → 12, 12.34 → 12.3 (사람이 읽는 숫자)."""
    if x is None:
        return "—"
    return f"{x:.1f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------------- 날마다 가져오기
def due(data: dict[str, Any] | None, now: datetime) -> bool:
    """오늘 아직 숫자를 안 가져왔고 9시가 지났으면 True(가져온 적이 없어도 True)."""
    if now.hour < AUTO_HOUR:
        return False
    at = _day((data or {}).get("at"))
    return at is None or at < now.date()


def track(days: Any, recent: list[dict[str, Any]], today: str) -> dict[str, list[list[Any]]]:
    """올린 지 30일이 안 된 영상마다 [날짜, 조회수]를 하루 하나씩 적는다(같은 날 다시 가져오면 그날 값을 고친다).
    30일이 지난 영상과 목록에서 빠진 영상은 지운다(파일이 끝없이 커지지 않게)."""
    old = days if isinstance(days, dict) else {}
    t = _day(today)
    out: dict[str, list[list[Any]]] = {}
    if t is None:
        return out
    for r in recent or []:
        vid = str(r.get("id") or "")
        pub = _day(r.get("published"))
        if not vid or pub is None or (t - pub).days > TRACK_DAYS:
            continue
        pts = [p for p in (old.get(vid) or [])
               if isinstance(p, list) and len(p) == 2 and _day(p[0]) is not None and str(p[0]) != today]
        pts.append([today, int(r.get("views") or 0)])
        out[vid] = sorted(pts, key=lambda p: str(p[0]))[-KEEP_POINTS:]
    return out


def day_value(pts: Any, pub: date | None, n: int) -> int | None:
    """올린 날부터 n일째 조회수(그날 숫자가 없으면 하루 늦은 것까지만 쓴다. 더 늦으면 없다고 본다)."""
    if pub is None:
        return None
    for p in pts or []:
        d = _day(p[0]) if isinstance(p, list) and len(p) == 2 else None
        if d is None:
            continue
        gap = (d - pub).days
        if n <= gap <= n + 1:
            return int(p[1] or 0)
        if gap > n + 1:
            return None
    return None


# ---------------------------------------------------------------------- 분석
FEATURES: list[tuple[str, str, Callable[[str], bool]]] = [
    ("num", "제목에 숫자가 들어간 영상", lambda t: bool(re.search(r"\d", t))),
    ("ask", "질문으로 끝나는 제목", lambda t: t.rstrip().endswith(("?", "？", "까", "까요", "나요", "죠", "을까", "할까"))),
    ("vs", "비교(vs·차이) 제목", lambda t: bool(re.search(r"(?i)\bvs\b|비교|차이", t))),
]


def growth(snapshots: list[dict[str, Any]] | None, today: date) -> dict[str, Any]:
    """지난 7일(기록이 그보다 짧으면 있는 만큼) 구독자·총 조회 변화."""
    snaps = sorted([s for s in snapshots or [] if _day(s.get("at")) is not None], key=lambda s: str(s.get("at")))
    if len(snaps) < 2:
        return {}
    last = snaps[-1]
    end = _day(last.get("at"))
    base = snaps[0]
    for s in snaps:
        d = _day(s.get("at"))
        if d is not None and end is not None and (end - d).days >= 7:
            base = s
    start = _day(base.get("at"))
    if end is None or start is None or (end - start).days < 1:
        return {}
    out: dict[str, Any] = {"days": (end - start).days, "since": start.isoformat()}
    if isinstance(last.get("subs"), int) and isinstance(base.get("subs"), int):
        out["subs"] = last["subs"] - base["subs"]
    out["views"] = int(last.get("views") or 0) - int(base.get("views") or 0)
    return out


def _row(r: dict[str, Any], c: dict[str, Any] | None, stats: dict[str, Any], days: dict[str, Any], today: date) -> dict[str, Any]:
    pub_text = str((c or {}).get("publish_at") or "")[:10] or str(r.get("published") or "")[:10]
    pub = _day(pub_text)
    st = stats.get(r["id"]) if isinstance(stats.get(r["id"]), dict) else {}
    views = int(r.get("views") or 0)
    likes = int(r.get("likes") or 0)
    pts = days.get(r["id"]) or []
    return {
        "id": r["id"], "pid": str((c or {}).get("pid") or ""), "ours": c is not None,
        "title": str(r.get("title") or (c or {}).get("title") or ""), "short": bool(r.get("short")),
        "seconds": int(r.get("seconds") or 0), "published": pub_text,
        "age": (today - pub).days if pub else None,
        "views": views, "likes": likes, "comments": int(r.get("comments") or 0),
        "like_rate": round(likes / views * 100, 1) if views >= RATE_MIN_VIEWS else None,
        "avg_pct": st.get("avg_pct") if isinstance(st.get("avg_pct"), (int, float)) else None,
        "avg_sec": st.get("avg_sec") if isinstance(st.get("avg_sec"), (int, float)) else None,
        "subs": st.get("subs") if isinstance(st.get("subs"), int) else None,
        "d1": day_value(pts, pub, 1), "d3": day_value(pts, pub, 3), "d7": day_value(pts, pub, 7),
        "hook": str((c or {}).get("hook") or ""),
    }


def _pool(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """같은 모양(쇼츠·롱폼)끼리, 올린 지 3~60일 된 우리 채널 영상의 중간값."""
    out: dict[str, dict[str, Any]] = {}
    for short in (True, False):
        grp = [x for x in rows if x["short"] == short and x["age"] is not None and YOUNG_DAYS <= x["age"] <= POOL_DAYS]
        if len(grp) < MIN_POOL:
            continue
        aps = [x["avg_pct"] for x in grp if x["avg_pct"] is not None]
        lrs = [x["like_rate"] for x in grp if x["like_rate"] is not None]
        out["short" if short else "long"] = {
            "n": len(grp), "views": _median([x["views"] for x in grp]),
            "avg_pct": _median(aps) if len(aps) >= MIN_POOL else None,
            "like_rate": _median(lrs) if len(lrs) >= MIN_POOL else None}
    return out


def _same_day(x: dict[str, Any], rows: list[dict[str, Any]]) -> tuple[int, int, float] | None:
    """올린 뒤 7일째(없으면 3일째) 조회를 같은 모양 영상들의 같은 날 조회 가운데 값과 견준다.
    날마다 숫자를 모은 영상이 같은 모양으로 3편 이상 있을 때만. (며칠째, 이 영상 값, 가운데 값)"""
    for n in (7, 3):
        mine = x.get(f"d{n}")
        if mine is None:
            continue
        vals = [y[f"d{n}"] for y in rows if y["short"] == x["short"] and y.get(f"d{n}") is not None]
        med = _median(vals)
        if len(vals) >= MIN_POOL and med:
            return n, int(mine), med
    return None


def vs_text(x: dict[str, Any]) -> str:
    """무엇과 견줬는지 한 마디(안건·회의방 글). 예: '최근 60일 같은 쇼츠 영상 중간값의 1.8배'."""
    if x.get("vs") is None:
        return ""
    if x.get("basis"):
        return f"올린 뒤 {x['basis']}일째 조회가 같은 {_fmt(x['short'])} 영상 중간값의 {x['vs']:.1f}배"
    return f"최근 {POOL_DAYS}일 같은 {_fmt(x['short'])} 영상 중간값의 {x['vs']:.1f}배"


def _seen(x: dict[str, Any]) -> str:
    """안건에 적는 조회수(날짜끼리 견줬으면 그날 조회도)."""
    now = f"조회 {x['views']:,}회"
    n = x.get("basis")
    return f"{n}일째 조회 {x[f'd{n}']:,}회 · 지금 {now}" if n and x.get(f"d{n}") is not None else now


def reasons(x: dict[str, Any], p: dict[str, Any] | None) -> list[str]:
    """잘 됐거나 덜 된 까닭(짐작). 숫자가 있는 것만 말한다."""
    out: list[str] = []
    if not p or x.get("mark") not in ("top", "low"):
        return out
    ap, pap = x.get("avg_pct"), p.get("avg_pct")
    lr, plr = x.get("like_rate"), p.get("like_rate")
    if x["mark"] == "low":
        if ap is not None and pap:
            if ap < pap * 0.85:
                out.append(f"끝까지 보는 비율이 낮아요(평균 시청 {_g(ap)}% · 보통 {_g(pap)}%) — 첫 문장·앞 3초를 더 세게")
            else:
                out.append(f"본 사람은 끝까지 봤어요(평균 시청 {_g(ap)}% · 보통 {_g(pap)}%) — 제목·첫 화면(썸네일)이 덜 끌렸을 수 있어요")
        if lr is not None and plr and lr >= plr * 1.3:
            out.append(f"좋아요 비율은 높아요({_g(lr)}% · 보통 {_g(plr)}%) — 내용은 좋으니 더 많은 사람에게 닿게 제목·썸네일을 바꿔 볼 만해요")
        if not out:
            out.append("평균 시청 비율이 아직 없어서 까닭을 짐작하기 어려워요(유튜브가 2~3일 뒤에 줘요)" if ap is None
                       else "시청 비율·좋아요 비율은 보통이에요 — 주제 자체가 덜 끌렸을 수 있어요")
    else:
        if ap is not None and pap and ap >= pap * 1.1:
            out.append(f"끝까지 보는 비율도 높아요(평균 시청 {_g(ap)}% · 보통 {_g(pap)}%)")
        if lr is not None and plr and lr >= plr * 1.3:
            out.append(f"좋아요 비율도 높아요({_g(lr)}% · 보통 {_g(plr)}%)")
        if (x.get("subs") or 0) >= 3:
            out.append(f"이 영상으로 구독 +{x['subs']}")
    return out


def title_notes(ours: list[dict[str, Any]]) -> list[str]:
    """잘 된 영상과 나머지의 제목이 눈에 띄게 다를 때만(잘 된 편·나머지가 각각 2편 이상, 차이 50%p 이상)."""
    judged = [x for x in ours if x.get("mark") in ("top", "mid", "low")]
    top = [x for x in judged if x["mark"] == "top"]
    rest = [x for x in judged if x["mark"] != "top"]
    if len(top) < 2 or len(rest) < 2:
        return []
    out = []
    for _key, label, fn in FEATURES:
        a = sum(1 for x in top if fn(x["title"]))
        b = sum(1 for x in rest if fn(x["title"]))
        if a / len(top) - b / len(rest) >= 0.5:
            out.append(f"잘 된 영상 {len(top)}편 중 {a}편이 {label}이에요(나머지는 {len(rest)}편 중 {b}편)")
        elif b / len(rest) - a / len(top) >= 0.5:
            out.append(f"{label}은 오히려 덜 됐어요(잘 된 영상 {len(top)}편 중 {a}편 · 나머지 {len(rest)}편 중 {b}편)")
    return out


def length_note(ours: list[dict[str, Any]]) -> str:
    top = [x["seconds"] for x in ours if x.get("mark") == "top" and x["short"] and x["seconds"]]
    low = [x["seconds"] for x in ours if x.get("mark") == "low" and x["short"] and x["seconds"]]
    if len(top) < 2 or len(low) < 2:
        return ""
    a, b = statistics.median(top), statistics.median(low)
    if a <= b * 0.75:
        return f"잘 된 쇼츠가 더 짧아요(가운데 길이 {a:.0f}초 · 덜 된 쇼츠 {b:.0f}초)"
    if a >= b * 1.33:
        return f"잘 된 쇼츠가 더 길어요(가운데 길이 {a:.0f}초 · 덜 된 쇼츠 {b:.0f}초)"
    return ""


def format_note(pool: dict[str, dict[str, Any]]) -> str:
    ps, pl = pool.get("short"), pool.get("long")
    if not ps or not pl or not ps["views"] or not pl["views"]:
        return ""
    r = ps["views"] / pl["views"]
    if r >= 2:
        return f"최근 {POOL_DAYS}일 영상은 쇼츠가 롱폼보다 {r:.1f}배 많이 봐요(중간값 {ps['views']:,.0f}회 · {pl['views']:,.0f}회)"
    if r <= 0.5:
        return f"최근 {POOL_DAYS}일 영상은 롱폼이 쇼츠보다 {1 / r:.1f}배 많이 봐요(중간값 {pl['views']:,.0f}회 · {ps['views']:,.0f}회)"
    return ""


def _agenda(ours: list[dict[str, Any]], tnotes: list[str], fnote: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    tops = sorted([x for x in ours if x.get("mark") == "top"], key=lambda x: -x["vs"])
    lows = sorted([x for x in ours if x.get("mark") == "low"], key=lambda x: x["vs"])
    if tops:
        x = tops[0]
        extra = f", 평균 시청 {_g(x['avg_pct'])}%" if x["avg_pct"] is not None else ""
        out.append({"kind": "top", "title": "잘 된 편에서 배우기", "pid": x["pid"], "video": x["id"],
                    "text": f"[성과 분석 안건] '{x['title']}' 영상은 {vs_text(x)}로 잘 됐어요"
                            f"({_seen(x)}{extra}). 무엇이 먹혔는지(주제·제목·첫 문장·썸네일) 같이 짚어 보고, "
                            "다음 편에 어떻게 살릴지 정해 줘."})
    if lows:
        x = lows[0]
        why = f" 짐작: {x['why'][0]}." if x.get("why") else ""
        out.append({"kind": "low", "title": "덜 된 편 손보기", "pid": x["pid"], "video": x["id"],
                    "text": f"[성과 분석 안건] '{x['title']}' 영상은 {vs_text(x)}로 덜 됐어요"
                            f"({_seen(x)}).{why} 왜 그랬을지 같이 보고, 제목이나 썸네일을 바꿔 볼지, 다음 편에서 무엇을 "
                            "바꿀지 정해 줘."})
    if tnotes:
        out.append({"kind": "title", "title": "제목 실험",
                    "text": f"[성과 분석 안건] {tnotes[0]}. 다음 2~3편 제목을 이렇게 맞춰 보고 숫자를 견줘 볼까?"})
    if fnote:
        out.append({"kind": "format", "title": "쇼츠·롱폼 비중",
                    "text": f"[성과 분석 안건] {fnote}. 앞으로 쇼츠·롱폼 비중을 어떻게 할지 정해 줘."})
    return out[:4]


def analyze(data: dict[str, Any] | None, cards: list[dict[str, Any]], snapshots: list[dict[str, Any]] | None = None,
            today: date | None = None) -> dict[str, Any]:
    """성과 화면과 회의방이 보는 분석.

    data: performance.json(유튜브 숫자), cards: 스튜디오 카드 가운데 유튜브에 올린 것
    ([{pid, title, youtube_id, hook, publish_at, shape}]), snapshots: 날마다 남긴 채널 숫자."""
    today = today or date.today()
    data = data if isinstance(data, dict) else {}
    ch = data.get("channel") if isinstance(data.get("channel"), dict) else {}
    recent = [r for r in ch.get("recent") or [] if isinstance(r, dict) and r.get("id")]
    stats = ch.get("video_stats") if isinstance(ch.get("video_stats"), dict) else {}
    days = data.get("days") if isinstance(data.get("days"), dict) else {}
    out: dict[str, Any] = {"at": str(data.get("at") or ""), "auto": bool(data.get("auto")), "ready": False,
                           "ours": [], "pool": {}, "notes": [], "agenda": [], "growth": growth(snapshots, today),
                           "stats_ok": bool(stats), "stats_note": str(ch.get("video_stats_error") or ""), "wait": ""}
    if not recent:
        out["wait"] = ("유튜브 채널에 올린 영상이 아직 없어요. 영상을 올리면 날마다 숫자를 모아 견줘 드려요." if data.get("at") and ch
                       else "아직 유튜브 숫자를 가져오지 않았어요. 유튜브가 연결된 채널은 날마다 9시가 지나면 저절로 가져와요"
                            "('숫자 새로 가져오기'로 바로 가져올 수도 있어요).")
        return out
    card_of = {str(c.get("youtube_id")): c for c in cards or [] if c.get("youtube_id")}
    rows = [_row(r, card_of.get(r["id"]), stats, days, today) for r in recent]
    pool = _pool(rows)
    ours: list[dict[str, Any]] = []
    for x in rows:
        if not x["ours"]:
            continue
        p = pool.get("short" if x["short"] else "long")
        x["vs"], x["basis"] = None, 0          # basis: 0 = 지금 조회수(최근 60일 영상과), 3·7 = 올린 뒤 그날 조회끼리
        same = _same_day(x, rows) if x["age"] is not None and x["age"] >= YOUNG_DAYS else None
        if x["age"] is None or x["age"] < 0:
            x["mark"] = "wait"
        elif x["age"] < YOUNG_DAYS:
            x["mark"] = "young"
        elif same:
            x["basis"], x["vs"] = same[0], round(same[1] / same[2], 2)
        elif p and p["views"]:
            x["vs"] = round(x["views"] / p["views"], 2)
        else:
            x["mark"] = "few"
        if x["vs"] is not None:
            x["mark"] = "top" if x["vs"] >= TOP else "low" if x["vs"] <= LOW else "mid"
        x["mark_ko"] = MARK_KO[x["mark"]]
        x["why"] = reasons(x, p)
        ours.append(x)
    out["ours"] = ours
    out["pool"] = pool
    out["ready"] = any(x["vs"] is not None for x in ours)
    tnotes = title_notes(ours)
    fnote = format_note(pool)
    lnote = length_note(ours)
    notes = ([fnote] if fnote else []) + tnotes + ([lnote] if lnote else [])
    g = out["growth"]
    if g:
        subs = f"구독 {g['subs']:+,}명 · " if "subs" in g else ""
        notes.append(f"지난 {g['days']}일 동안 {subs}조회 {g['views']:+,}회")
    out["notes"] = notes
    out["agenda"] = _agenda(ours, tnotes, fnote)
    if not out["ready"]:
        out["wait"] = (f"올린 지 3일이 지난 우리 영상을 최근 {POOL_DAYS}일 안에 올린 같은 모양 영상 3편 이상과 견줄 수 있게 되면, "
                       "잘 된 편·덜 된 편과 회의 안건을 찾아 드려요." if ours else "스튜디오에서 만들어 유튜브에 올린 영상이 아직 없어요(채널의 다른 영상 숫자는 아래 표에 있어요).")
    return out


def brief_lines(an: dict[str, Any], limit: int = 8) -> list[str]:
    """회의방 Claude 에게 주는 성과 분석 몇 줄(대표님이 '성과 어때?' 하면 바로 답할 수 있게)."""
    out: list[str] = []
    judged = sorted([x for x in an.get("ours") or [] if x.get("vs") is not None], key=lambda x: -x["vs"])
    if judged:
        out.append(f"우리가 만든 영상(최근 {POOL_DAYS}일 같은 모양 영상 중간값 대비 · 'N일째'는 올린 뒤 그날 조회끼리 견줌): " + " / ".join(
            f"{x['title'][:26]} {str(x['basis']) + '일째 ' if x.get('basis') else ''}{x['vs']:.1f}배({x['mark_ko']})"
            for x in judged[:6]))
    for x in judged:
        if x.get("why") and x["mark"] in ("top", "low"):
            out.append(f"'{x['title'][:26]}' {x['mark_ko']} — {x['why'][0]}")
    young = [x for x in an.get("ours") or [] if x.get("mark") == "young"]
    if young:
        out.append("올린 지 3일이 안 돼 아직 이른 영상: " + ", ".join(x["title"][:20] for x in young[:4]))
    out += [f"찾은 점: {n}" for n in (an.get("notes") or [])[:3]]
    out += [f"회의 안건 후보: {a['title']}" for a in (an.get("agenda") or [])]
    return out[:limit]
