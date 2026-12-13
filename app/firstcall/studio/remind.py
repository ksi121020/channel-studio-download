"""0.7.4 미리 알림: 대표님 손이 필요한 일을 올리는 날 전에 알린다(스튜디오 위쪽 알림 띠 · PC 알림 · 텔레그램).

2026-12-13 대표님 "개선해야할건 니 추천대로 다 개선해주고" — 스튜디오 방 오늘 정리 ③-2(확정이 필요한 편 미리 알림),
③-3(틱톡 딸깍 밀림 알림).

1. 올리는 날이 다가오는데(오늘부터 모레까지) 대표님 손이 필요한 편 — 채널마다, 종류마다 하루 한 번 묶어서 알린다
   - confirm 확정 전: 업로드 계획에는 있는데 회의실에서 확정하지 않아 영상 카드가 없다(0.6.3부터 확정한 편만 만든다)
   - check 검수 기다림: 반자동이라 대표님이 '검수 통과'를 눌러야 올라간다(전체 자동이면 프로그램이 누르니 알리지 않는다)
   - hold 멈춤: 자동 제작이 멈춰 있다
   올리기 권한이 켜진 채널만 본다. 그날 올리는 시각이 지난 편은 목록에서 뺀다.
2. 틱톡 딸깍이 남은 영상('올릴 차례' 알림은 나갔는데 '올렸어요' 기록이 없다) — 채널마다 하루 한 번(오전 10시부터).

- 휴대폰(텔레그램)에는 알림마다 한 번만 보낸다(안 풀려도 다시 보내지 않는다). 닫을 때도 휴대폰에 따로 보내지 않는다.
- 밤 조용한 시간(기본 23시~7시)에는 아무것도 바꾸지 않는다(아침에 그날 알림으로 바꾼다).
- 알림 열쇠: due:<묶음>:<알린 날>:<confirm|check|hold> · tiktok:<묶음>:<알린 날>
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

DUE_DAYS = 2                 # 오늘부터 모레까지
TIKTOK_HOUR = 10             # 틱톡 딸깍 알림은 이 시각부터
KINDS = ("confirm", "check", "hold")
DAY_WORD = {0: "오늘", 1: "내일", 2: "모레"}
SHOW = 4                     # 알림 글에 제목을 적는 편 수(나머지는 '외 N편')
FORGET_DAYS = 7              # 닫힌 미리 알림은 이만큼 지나면 알림 파일에서 지운다


def md(day: str) -> str:
    """'2026-12-13' → '12/13'."""
    try:
        d = date.fromisoformat(str(day))
    except ValueError:
        return str(day)
    return f"{d.month}/{d.day}"


def hhmm(text: Any) -> tuple[int, int]:
    """'19:00' → (19, 0). 이상하면 저녁 7시."""
    try:
        hh, mm = (int(x) for x in str(text or "19:00").split(":")[:2])
    except ValueError:
        return 19, 0
    return (hh, mm) if 0 <= hh < 24 and 0 <= mm < 60 else (19, 0)


def passed(day: str, now: datetime, publish_time: Any = "19:00") -> bool:
    """그 날짜에 올리는 시각이 이미 지났는지(지난 날짜면 True)."""
    try:
        d = date.fromisoformat(str(day))
    except ValueError:
        return True
    if d != now.date():
        return d < now.date()
    return (now.hour, now.minute) >= hhmm(publish_time)


def plan_needs(rows: list[dict[str, Any]], *, now: datetime, publish_time: Any = "19:00", days: int = DUE_DAYS,
               full_auto: bool = False) -> list[dict[str, Any]]:
    """업로드 계획 줄(calendar()['items'])에서 대표님 손이 필요한 편. 줄에 held·why 가 있으면 멈춘 편으로 본다."""
    today = now.date()
    out = []
    for r in rows:
        day = str(r.get("date") or "")
        try:
            ahead = (date.fromisoformat(day) - today).days
        except ValueError:
            continue
        if ahead < 0 or ahead > days or passed(day, now, publish_time):
            continue
        state = r.get("state")
        if state == "plan":
            kind = "confirm"
        elif state == "hold" or (state == "check" and r.get("label") == "검수 기다림" and r.get("held")):
            kind = "hold"                     # 전체 자동이 검수에서 막혀 멈춘 것도 '멈춤'
        elif state == "check" and r.get("label") == "검수 기다림" and not full_auto:
            kind = "check"
        else:
            continue
        out.append({"date": day, "ahead": ahead, "kind": kind, "pid": str(r.get("pid") or ""),
                    "title": " ".join(str(r.get("title") or "").split())[:60], "why": str(r.get("why") or "")})
    out.sort(key=lambda x: (x["date"], KINDS.index(x["kind"]), x["title"]))
    return out


def studio_needs(st: Any, *, now: datetime, days: int = DUE_DAYS) -> tuple[list[dict[str, Any]], str]:
    """한 채널(작업실)의 '손이 필요한 편'과 올리는 시각. 올리기 권한이 꺼진 채널은 보지 않는다."""
    if not st.state.permission().get("upload"):
        return [], ""
    cal = st.calendar()
    when = str(cal.get("time") or "19:00")
    auto = st.state.settings().get("auto") or {}
    today = now.date()
    rows = []
    for r in cal.get("items") or []:
        r = dict(r)
        try:
            near = 0 <= (date.fromisoformat(str(r.get("date") or "")) - today).days <= days
        except ValueError:
            near = False
        if near and r.get("pid") and r.get("state") in ("check", "hold"):
            p = st.state.project(r["pid"]) or {}
            why = " ".join(str((p.get("auto") or {}).get("hold") or "").split())
            r["held"], r["why"] = bool(why), why[:140]
        rows.append(r)
    return plan_needs(rows, now=now, publish_time=when, days=days,
                      full_auto=bool(auto.get("on") and auto.get("full"))), when


def _when(n: dict[str, Any]) -> str:
    w = DAY_WORD.get(n["ahead"])
    return f"{md(n['date'])}({w})" if w else md(n["date"])


def _list(items: list[dict[str, Any]]) -> str:
    names = [f"{_when(n)} '{n['title']}'" for n in items[:SHOW]]
    return ", ".join(names) + (f" 외 {len(items) - SHOW}편" if len(items) > SHOW else "")


def due_alert(name: str, kind: str, items: list[dict[str, Any]], publish_time: Any = "19:00") -> dict[str, Any]:
    """알림 띠·PC 알림·텔레그램에 보일 글(같은 종류는 한 알림으로 묶는다)."""
    hh, mm = hhmm(publish_time)
    at = f"{hh:02d}:{mm:02d}"
    first, n = _when(items[0]), len(items)
    if kind == "confirm":
        title = f"{name} {first} 편, 아직 확정 전이에요" if n == 1 else f"{name} 확정 전인 편 {n}개 · 가장 빠른 날 {first}"
        body = f"{_list(items)} — 확정해야 만들기 시작해요(올리는 시각 {at})."
        action = "회의실에서 그 편 대본을 보고 '제작 들어가자'라고 하면 확정돼요. 안 올릴 편이면 '계획에서 빼 줘'라고 말해 주세요."
    elif kind == "check":
        title = f"{name} {first} 편, 검수를 기다려요" if n == 1 else f"{name} 검수 기다리는 편 {n}개 · 가장 빠른 날 {first}"
        body = f"{_list(items)} — '검수 통과'를 눌러야 {at}에 올라가요."
        action = "③ 제작 화면에서 영상을 보고, 편집실 검사 칸에서 '검수 통과'를 눌러 주세요."
    else:
        why = next((x["why"] for x in items if x.get("why")), "")
        title = f"{name} {first} 편, 제작이 멈췄어요" if n == 1 else f"{name} 제작이 멈춘 편 {n}개 · 가장 빠른 날 {first}"
        body = _list(items) + (f" — 멈춘 까닭: {why}" if why else "")
        action = "③ 제작 화면에서 멈춘 까닭을 보고 고친 뒤 '▶ 이어서 만들기'를 눌러 주세요."
    soon = min(x["ahead"] for x in items) <= 1
    return {"title": title, "body": body, "action": action, "level": "warn" if soon else "info", "fix": "phone",
            "repeat": False}


def tiktok_alert(name: str, waiting: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(waiting)
    titles = [" ".join(str(w.get("title") or "").split())[:30] for w in waiting[:3]]
    body = ", ".join(f"'{t}'" for t in titles) + (f" 외 {n - 3}편" if n > 3 else "")
    return {"title": f"{name} 틱톡 딸깍 {n}편이 남았어요", "body": body,
            "action": f"④ 올리기 화면 위쪽 '틱톡 딸깍 남은 {n}편' 단추를 누르면 다음 영상이 열려요. 틱톡에 올린 뒤 '올렸어요'를 눌러 주세요.",
            "level": "info", "fix": "phone", "repeat": False}


def check(hub: Any, now: datetime | None = None) -> dict[str, Any]:
    """관리실이 10분마다(연결 점검 다음에) 부른다. 필요한 알림은 띄우고, 필요 없어진 것은 조용히 닫는다.

    한 일을 돌려준다(시험·기록용): {"raised": [열쇠…], "closed": [열쇠…]}."""
    from .notify import _in_quiet

    now = now or datetime.now()
    out: dict[str, Any] = {"raised": [], "closed": []}
    s = hub.notify.data["settings"]
    if _in_quiet(now, s.get("quiet_from", "23:00"), s.get("quiet_to", "07:00")):
        return out                            # 밤에는 아무것도 바꾸지 않는다(아침 첫 점검 때 그날 알림으로 바꾼다)
    today = now.date().isoformat()
    keep: set[str] = set()                    # 지금도 필요한 알림
    skip: set[str] = set()                    # 이번에 보지 못한 묶음(오류) — 그 묶음 알림은 건드리지 않는다

    def raise_(key: str, a: dict[str, Any]) -> None:
        hub.notify.raise_alert(key, a["title"], a["body"], level=a["level"], fix=a["fix"], action=a["action"],
                               repeat=a["repeat"])
        keep.add(key)
        out["raised"].append(key)

    for bid in hub.ids():
        try:
            st = hub.studio(bid)
            if not st.state.permission().get("upload"):
                continue                      # 올리기 권한을 끈 채널은 알리지 않는다(열린 알림은 아래에서 닫는다)
            name = st.bundle_info().get("name", bid)
            needs, when = studio_needs(st, now=now)
            waiting = st.tiktok_waiting()
        except Exception as e:                # 한 묶음에서 막혀도 다른 묶음은 본다
            skip.add(bid)
            try:
                hub.log.info("미리 알림 점검 실패 %s: %s", bid, e)
            except Exception:
                pass
            continue
        for kind in KINDS:
            items = [x for x in needs if x["kind"] == kind]
            if items:
                raise_(f"due:{bid}:{today}:{kind}", due_alert(name, kind, items, when))
        tkey = f"tiktok:{bid}:{today}"
        if waiting and (now.hour >= TIKTOK_HOUR or tkey in hub.notify.open_keys(tkey)):
            raise_(tkey, tiktok_alert(name, waiting))
        elif waiting:                         # 아직 오늘 알릴 때(10시)가 아니면 어제 알림은 그대로 둔다
            keep.update(hub.notify.open_keys(f"tiktok:{bid}:"))
    for key in hub.notify.open_keys("due:") + hub.notify.open_keys("tiktok:"):
        parts = key.split(":")
        if key in keep or (len(parts) > 1 and parts[1] in skip):
            continue
        if hub.notify.resolve(key, quiet=True):
            out["closed"].append(key)
    hub.notify.forget(("due:", "tiktok:"), days=FORGET_DAYS)   # 닫힌 지 오래된 미리 알림은 지운다(파일이 쌓이지 않게)
    return out
