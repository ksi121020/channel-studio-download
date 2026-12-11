"""유튜브 업로드(예약 게시)와 통계 읽기."""
from __future__ import annotations

import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import compliance, log
from .scheduler import to_rfc3339_utc
from .script import plain

RETRY_STATUS = {500, 502, 503, 504}


def clock_text(sec: float) -> str:
    s = int(max(0, sec))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def timeline_lines(chapters: list[dict[str, Any]] | None, seconds: float = 0) -> list[str]:
    """0.6.1: 설명란 타임라인('00:00 장 이름'). 유튜브가 구간으로 나눠 주는 조건에 맞을 때만:
    첫 줄 00:00, 3개 이상, 시간 순서대로, 구간마다 10초 이상(맞지 않는 줄은 빼고, 그래도 3개가 안 되면 넣지 않는다)."""
    rows: list[tuple[float, str]] = []
    for c in chapters or []:
        try:
            t, name = float(c.get("t0", 0)), plain(str(c.get("name") or "")).strip()
        except (TypeError, ValueError, AttributeError):
            continue
        if name:
            rows.append((t, name[:60]))
    rows.sort(key=lambda r: r[0])
    if not rows:
        return []
    rows[0] = (0.0, rows[0][1])
    kept = [rows[0]]
    for t, name in rows[1:]:
        if t - kept[-1][0] >= 10:
            kept.append((t, name))
    if seconds and len(kept) > 1 and seconds - kept[-1][0] < 10:
        kept.pop()
    if len(kept) < 3:
        return []
    return [f"{clock_text(t)} {name}" for t, name in kept]


def build_body(script: dict[str, Any], cfg: dict[str, Any], publish_at: datetime | None,
               extra: str = "", hold: bool = False, chapters: list[dict[str, Any]] | None = None,
               seconds: float = 0) -> dict[str, Any]:
    """유튜브에 보낼 제목·설명·설정. publish_at 이 있으면 그 시각에 공개 예약,
    hold=True 면 공개 시각 없이 비공개로 올려 둔다(첫 공개 묶음이 다 모이면 시각을 잡는다)."""
    yt = cfg.get("youtube", {})
    ch = cfg.get("channel", {})
    lines = [plain(script.get("description", "")).strip()]
    notice = compliance.text_line(cfg.get("disclosure"))      # 판매원·광고·AI 음성 표시(켜 둔 묶음만)
    if notice:
        lines = [notice, ""] + lines
    # 0.6.1: 타임라인(대표님 결정, 2026-12-07: 모든 묶음, 영상마다). 설명에 이미 00:00 줄이 있으면(현장 영상 등) 또 넣지 않는다
    tl = timeline_lines(chapters, seconds)
    if tl and not any(x.strip().startswith(("00:00", "0:00")) for x in "\n".join(lines).splitlines()):
        lines += ["", "타임라인"] + tl
    # 0.5.1: 근거 자료(출처 목록·주소)는 설명에 적지 않는다(대표님 결정, 2026-12-05). 근거는 스튜디오 카드에만 남는다
    url = str(ch.get("open_chat_url") or "").strip()
    if url and url not in "\n".join(lines):          # 0.5.6: 대본 설명에 이미 그 주소가 있으면 또 적지 않는다
        name = str(ch.get("open_chat_name") or "").strip()
        label = str(ch.get("contact_label") or "오픈채팅").strip()
        lines.append("")
        lines.append(f"{label} {name}: {url}" if name else f"{label}: {url}")
    if extra.strip():                     # 배경음악 표기처럼 꼭 적어야 하는 글(0.5.1)
        lines.append("")
        lines.append(extra.strip())
    footer = (ch.get("description_footer") or "").strip()
    if footer:
        lines.append("")
        lines.append(footer)
    tags_line = " ".join(h if h.startswith("#") else f"#{h}" for h in script.get("hashtags", [])[:5])
    if tags_line:
        lines.append("")
        lines.append(tags_line)
    description = "\n".join(lines)[:4900]

    title = plain(script.get("title", "")).strip()[:95]
    tags = list(dict.fromkeys((yt.get("tags") or []) + [h.lstrip("#") for h in script.get("hashtags", [])]))[:15]
    status: dict[str, Any] = {
        "selfDeclaredMadeForKids": bool(yt.get("made_for_kids", False)),
        "containsSyntheticMedia": bool(yt.get("synthetic_media", False)),
    }
    if publish_at:
        status["privacyStatus"] = "private"
        status["publishAt"] = to_rfc3339_utc(publish_at)
    elif hold:
        status["privacyStatus"] = "private"
    else:
        status["privacyStatus"] = "public"
    body: dict[str, Any] = {}
    if yt.get("paid_promotion"):          # 유튜브의 '유료 프로모션 포함' 표시
        body["paidProductPlacementDetails"] = {"hasPaidProductPlacement": True}
    return {
        **body,
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": str(yt.get("category_id", "27")),
            "defaultLanguage": yt.get("default_language", "ko"),
            "defaultAudioLanguage": yt.get("default_language", "ko"),
        },
        "status": status,
    }


def upload(service: Any, video: Path, body: dict[str, Any], retries: int = 5) -> str:
    """영상 올리기. 올라간 영상 ID를 돌려준다."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    parts = "snippet,status" + (",paidProductPlacementDetails" if "paidProductPlacementDetails" in body else "")
    request = service.videos().insert(part=parts, body=body, media_body=media)
    response = None
    attempt = 0
    while response is None:
        try:
            _, response = request.next_chunk()
        except HttpError as e:
            if e.resp.status in RETRY_STATUS and attempt < retries:
                attempt += 1
                wait = 2 ** attempt
                log.get().warning("업로드 재시도 %d (%ss 후): %s", attempt, wait, e)
                time.sleep(wait)
                continue
            raise
        except (ConnectionError, TimeoutError, OSError) as e:
            if attempt < retries:
                attempt += 1
                time.sleep(2 ** attempt)
                log.get().warning("업로드 연결 재시도 %d: %s", attempt, e)
                continue
            raise
    if "id" not in response:
        raise RuntimeError(f"업로드 응답에 영상 ID가 없어요: {response}")
    return response["id"]


def upload_with_notes(service: Any, video: Path, body: dict[str, Any]) -> tuple[str, list[str]]:
    """영상을 올리고 (영상 ID, 대표님께 알릴 말)을 돌려준다.

    '유료 프로모션 포함' 표시를 유튜브가 받아 주지 않으면(400) 그 표시만 빼고 한 번 더 올리고, 직접 켜 달라고 알린다.
    """
    if "paidProductPlacementDetails" not in body:
        return upload(service, video, body), []
    try:
        return upload(service, video, body), []
    except Exception as e:
        status = getattr(getattr(e, "resp", None), "status", None)
        if status != 400:
            raise
        log.get().warning("유료 프로모션 표시를 넣은 업로드가 거절돼서 표시를 빼고 다시 올려요: %s", e)
        slim = {k: v for k, v in body.items() if k != "paidProductPlacementDetails"}
        vid = upload(service, video, slim)
        return vid, ["'유료 프로모션 포함' 표시를 프로그램이 넣지 못했어요. 유튜브 스튜디오에서 이 영상의 "
                     "'유료 프로모션' 칸을 직접 켜 주세요."]


def my_channel(service: Any) -> dict[str, Any]:
    res = service.channels().list(part="snippet,statistics", mine=True).execute()
    items = res.get("items") or []
    if not items:
        raise RuntimeError("이 구글 계정에 유튜브 채널이 없어요. 채널이 있는 계정으로 연결해 주세요.")
    return items[0]


def video_stats(analytics: Any, start: date, end: date) -> list[dict[str, Any]]:
    """영상별 통계(유튜브 분석)."""
    metrics = [
        "views", "estimatedMinutesWatched", "averageViewDuration", "averageViewPercentage",
        "subscribersGained", "likes", "shares", "comments",
    ]
    res = analytics.reports().query(
        ids="channel==MINE",
        startDate=start.isoformat(),
        endDate=end.isoformat(),
        metrics=",".join(metrics),
        dimensions="video",
        sort="-views",
        maxResults=200,
    ).execute()
    headers = [h["name"] for h in res.get("columnHeaders", [])]
    return [dict(zip(headers, row)) for row in res.get("rows", []) or []]


def video_titles(service: Any, ids: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(ids), 50):
        res = service.videos().list(part="snippet,status,statistics", id=",".join(ids[i : i + 50])).execute()
        for it in res.get("items", []):
            out[it["id"]] = it
    return out


def set_publish(service: Any, video_id: str, status: dict[str, Any]) -> None:
    """비공개로 올려 둔 영상의 공개 예약 시각을 잡는다(첫 공개 묶음).

    유튜브는 status 를 통째로 바꾸므로, 우리가 정하지 않는 칸(퍼가기·라이선스·통계 공개)은 지금 값을 그대로 보낸다."""
    res = service.videos().list(part="status", id=video_id).execute()
    items = res.get("items") or []
    if not items:
        raise RuntimeError("유튜브에서 이 영상을 찾지 못했어요(지워졌을 수 있어요).")
    cur = items[0].get("status") or {}
    keep = {k: cur[k] for k in ("embeddable", "license", "publicStatsViewable") if k in cur}
    service.videos().update(part="status", body={"id": video_id, "status": {**keep, **status}}).execute()


def existing(service: Any, ids: list[str]) -> set[str]:
    """이 영상 ID 가운데 유튜브에 아직 있는 것(지운 영상은 빠진다)."""
    found: set[str] = set()
    for i in range(0, len(ids), 50):
        res = service.videos().list(part="id", id=",".join(ids[i : i + 50])).execute()
        found.update(it["id"] for it in res.get("items", []) if it.get("id"))
    return found


PROCESS_WAIT = 180          # 초: 쇼츠 썸네일을 달기 전에 유튜브 처리가 끝나기를 기다리는 최대 시간


def wait_processed(service: Any, video_id: str, timeout: float | None = None, sleep: Any = None,
                   every: float = 10.0) -> bool:
    """올린 영상의 유튜브 처리가 끝날 때까지 기다린다. 끝났으면 True.

    2026-12-11: 유튜브 안내에 따르면 쇼츠 썸네일은 처리가 끝난(processingStatus=succeeded) 뒤에 달아야 붙는다.
    처리 정보를 주지 않거나 물어볼 수 없으면 기다리지 않고 False/True 로 바로 돌려준다."""
    import time as _time

    sleep = sleep or _time.sleep
    end = _time.monotonic() + (PROCESS_WAIT if timeout is None else timeout)
    while True:
        try:
            res = service.videos().list(part="processingDetails,status", id=video_id).execute()
        except Exception:
            return False
        items = res.get("items") or []
        if not items:
            return False
        pd, st = items[0].get("processingDetails"), items[0].get("status") or {}
        if not isinstance(pd, dict):
            return True
        state = pd.get("processingStatus")
        if state == "succeeded" or st.get("uploadStatus") == "processed":
            return True
        if state in ("failed", "terminated") or st.get("uploadStatus") in ("failed", "rejected", "deleted"):
            return False
        if _time.monotonic() >= end:
            return False
        sleep(every)


def set_thumbnail(service: Any, video_id: str, path: Path) -> None:
    """올린 영상에 썸네일을 단다(채널이 전화 인증을 마쳐야 된다)."""
    from googleapiclient.http import MediaFileUpload

    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    service.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(path), mimetype=mime)).execute()


SCOPE_HINT = "유튜브 연결 권한이 모자라요. 채널 스튜디오 '연결'에서 유튜브를 한 번 다시 연결해 주세요"


def why(e: Exception) -> str:
    """유튜브 요청이 실패한 까닭을 대표님이 읽을 말로."""
    text = str(e)
    low = text.lower()
    if "insufficient authentication scopes" in low or "insufficientpermissions" in low:
        return SCOPE_HINT
    if "429" in text or "quota" in low:
        return "오늘 쓸 수 있는 유튜브 요청을 다 썼어요. 내일 다시 해 주세요"
    if "videonotfound" in low or "404" in text:
        return "유튜브에서 이 영상을 찾지 못했어요(지워졌을 수 있어요)"
    if "invalidpublishat" in low or "publishat" in low:
        return "공개 예약 시각이 맞지 않아요(지난 시각이면 유튜브 스튜디오에서 바로 공개해 주세요)"
    return type(e).__name__ + ": " + text[:120]


def thumb_reason(e: Exception) -> str:
    text = str(e)
    if "insufficient authentication scopes" in text.lower():
        return SCOPE_HINT
    if "403" in text or "forbidden" in text.lower() or "permission" in text.lower():
        return "채널 전화 인증이 안 됐거나 썸네일 권한이 없어요"
    if "429" in text or "quota" in text.lower():
        return "오늘 쓸 수 있는 유튜브 요청을 다 썼어요"
    return type(e).__name__ + ": " + text[:120]
