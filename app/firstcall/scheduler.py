"""게시 시각(슬롯)을 계산한다. 예: 이틀에 한 번 19시."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


def next_slot(
    now: datetime,
    taken: list[datetime],
    every_days: int,
    at: str,
    tz: str = "Asia/Seoul",
    min_lead_minutes: int = 90,
) -> datetime:
    """다음 게시 시각.

    - 이미 잡힌 게시 시각(taken)이 있으면 마지막 것 + every_days 일.
    - 없으면 오늘(또는 내일) 정해진 시각. 단, 지금부터 min_lead_minutes 이상 남아야 한다.
    - 결과는 항상 지금 + min_lead_minutes 이후.
    """
    zone = ZoneInfo(tz)
    now = now.astimezone(zone)
    hh, mm = (int(x) for x in at.split(":"))
    earliest = now + timedelta(minutes=min_lead_minutes)

    if taken:
        last = max(t.astimezone(zone) for t in taken)
        candidate = datetime.combine(last.date() + timedelta(days=every_days), time(hh, mm), zone)
    else:
        candidate = datetime.combine(now.date(), time(hh, mm), zone)

    while candidate < earliest:
        candidate += timedelta(days=1)
    return candidate


def to_rfc3339_utc(dt: datetime) -> str:
    return dt.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z")
