"""목소리 오디션(0.5.0): 일레븐랩스·타입캐스트에서 한국어 목소리를 찾아 들어 보고 고른다.

- 일레븐랩스 공유 목소리 라이브러리: GET /v1/shared-voices (language=ko)
  미리듣기 주소(preview_url)는 크레딧 없이 바로 들을 수 있다.
  라이브러리 목소리를 API 로 쓰려면 먼저 '내 목소리'에 담아야 한다: POST /v1/voices/add/{owner}/{voice_id}
- 타입캐스트: GET /v1/voices?model=ssfm-v30
"""
from __future__ import annotations

import re
from typing import Any, Callable

import requests

EL = "https://api.elevenlabs.io"
TC = "https://api.typecast.ai"
ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")

# 일레븐랩스 모델: 사람처럼 들리는 순서(설정에서 고를 수 있게)
ELEVEN_MODELS = [
    {"id": "eleven_v4", "name": "Eleven v4 · 가장 자연스럽고 감정 표현이 풍부(추천)"},
    {"id": "eleven_v3", "name": "Eleven v3 · 감정 표현(웃음·한숨 태그)"},
    {"id": "eleven_multilingual_v2", "name": "Multilingual v2 · 차분하고 안정적"},
]
TAG_MODELS = {"eleven_v3", "eleven_v4"}


class VoiceLibraryError(RuntimeError):
    pass


def _get(http: Any, url: str, headers: dict[str, str], params: dict[str, Any]) -> Any:
    try:
        r = http.get(url, headers=headers, params=params, timeout=30)
    except requests.RequestException as e:
        raise VoiceLibraryError(f"목소리 목록을 받지 못했어요({type(e).__name__}).")
    if r.status_code == 401:
        raise VoiceLibraryError("열쇠(API 키)가 맞지 않아요.")
    if r.status_code != 200:
        raise VoiceLibraryError(f"목소리 목록을 받지 못했어요(HTTP {r.status_code}): {r.text[:160]}")
    try:
        return r.json()
    except ValueError:
        raise VoiceLibraryError("목소리 목록을 읽지 못했어요.")


def eleven_library(key: str, *, search: str = "", gender: str = "", age: str = "", page: int = 0,
                   sort: str = "trending", http: Any = None) -> list[dict[str, Any]]:
    """한국어 공유 목소리. 많이 쓰는 순서. sort 가 안 먹히면 빼고 다시 묻는다."""
    http = http or requests
    params: dict[str, Any] = {"page_size": 30, "language": "ko", "page": max(0, int(page))}
    if search:
        params["search"] = search[:60]
    if gender in ("male", "female", "neutral"):
        params["gender"] = gender
    if age in ("young", "middle_aged", "old"):
        params["age"] = age
    headers = {"xi-api-key": key}
    try:
        data = _get(http, f"{EL}/v1/shared-voices", headers, {**params, "sort": sort} if sort else params)
    except VoiceLibraryError as e:
        if not sort or "HTTP 4" not in str(e):
            raise
        data = _get(http, f"{EL}/v1/shared-voices", headers, params)
    out = []
    for v in (data or {}).get("voices") or []:
        vid, owner = str(v.get("voice_id") or ""), str(v.get("public_owner_id") or "")
        if not ID_RE.fullmatch(vid) or not ID_RE.fullmatch(owner):
            continue
        out.append({
            "provider": "elevenlabs", "id": vid, "owner": owner,
            "name": str(v.get("name") or "")[:60],
            "desc": str(v.get("description") or "")[:220],
            "gender": str(v.get("gender") or ""), "age": str(v.get("age") or ""),
            "accent": str(v.get("accent") or ""), "use_case": str(v.get("use_case") or ""),
            "category": str(v.get("category") or ""),
            "preview": str(v.get("preview_url") or ""),
            "uses": int(v.get("cloned_by_count") or 0),
            "chars_1y": int(v.get("usage_character_count_1y") or 0),
            "free_ok": bool(v.get("free_users_allowed", True)),
        })
    out.sort(key=lambda x: (x["uses"], x["chars_1y"]), reverse=True)
    return out


def eleven_add(key: str, owner: str, voice_id: str, name: str, http: Any = None) -> str:
    """라이브러리 목소리를 '내 목소리'에 담는다(목소리 칸을 쓰지 않는다). 새 voice_id 를 돌려준다."""
    if not ID_RE.fullmatch(owner) or not ID_RE.fullmatch(voice_id):
        raise VoiceLibraryError("목소리 ID 가 이상해요.")
    http = http or requests
    try:
        r = http.post(f"{EL}/v1/voices/add/{owner}/{voice_id}", headers={"xi-api-key": key},
                      json={"new_name": (name or "스튜디오 목소리")[:60]}, timeout=30)
    except requests.RequestException as e:
        raise VoiceLibraryError(f"목소리를 담지 못했어요({type(e).__name__}).")
    if r.status_code != 200:
        msg = r.text[:300]
        low = msg.lower()
        if "already" in low:                  # 이미 담겨 있으면 원래 ID 를 그대로 쓴다
            return voice_id
        if "permission" in low or "missing_permissions" in low or "voices_write" in low:
            raise VoiceLibraryError("일레븐랩스 열쇠에 '음성 작성' 권한이 없어요. 일레븐랩스 → 개발자 → API 키 → 편집에서 "
                                    "'음성'을 '작성'으로 바꿔 주세요.")
        if "limit" in low and "voice" in low:
            raise VoiceLibraryError("일레븐랩스 '내 목소리' 칸이 꽉 찼어요. 일레븐랩스 음성 화면에서 안 쓰는 목소리를 지우면 담을 수 있어요.")
        if r.status_code in (402,) or "subscription" in low or "paid" in low:
            raise VoiceLibraryError("이 목소리는 지금 일레븐랩스 요금제로는 API 로 쓸 수 없어요.")
        raise VoiceLibraryError(f"목소리를 담지 못했어요(HTTP {r.status_code}): {msg[:200]}")
    try:
        return str(r.json().get("voice_id") or voice_id)
    except ValueError:
        return voice_id


def eleven_mine(key: str, http: Any = None) -> list[dict[str, Any]]:
    data = _get(http or requests, f"{EL}/v1/voices", {"xi-api-key": key}, {})
    out = []
    for v in (data or {}).get("voices") or []:
        vid = str(v.get("voice_id") or "")
        if ID_RE.fullmatch(vid):
            labels = v.get("labels") or {}
            out.append({"provider": "elevenlabs", "id": vid, "name": str(v.get("name") or "")[:60],
                        "category": str(v.get("category") or ""), "preview": str(v.get("preview_url") or ""),
                        "gender": str(labels.get("gender") or ""), "age": str(labels.get("age") or ""),
                        "mine": True})
    return out


def typecast_voices(key: str, model: str = "ssfm-v30", http: Any = None) -> list[dict[str, Any]]:
    data = _get(http or requests, f"{TC}/v1/voices", {"X-API-KEY": key}, {"model": model})
    items = data if isinstance(data, list) else (data or {}).get("voices") or (data or {}).get("result") or []
    out = []
    for v in items:
        vid = str(v.get("voice_id") or v.get("id") or "")
        if not ID_RE.fullmatch(vid):
            continue
        out.append({"provider": "typecast", "id": vid, "name": str(v.get("voice_name") or v.get("name") or "")[:60],
                    "emotions": [str(e) for e in (v.get("emotions") or [])][:8],
                    "gender": str(v.get("gender") or ""), "age": str(v.get("age") or ""),
                    "use_case": ", ".join(str(u) for u in (v.get("use_cases") or [])[:3]),
                    "preview": str(v.get("preview_url") or v.get("sample_url") or "")})
    return out


def speech_text(text: str, provider: str, model: str = "") -> str:
    """읽어 줄 글로 바꾼다. 감정 태그([웃음] 같은 것)는 v3·v4 만 알아듣고, 나머지는 소리 내어 읽으므로 뺀다."""
    t = str(text or "")
    if not (provider == "elevenlabs" and model in TAG_MODELS):
        t = re.sub(r"\[[^\[\]]{1,24}\]", "", t)
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def eleven_settings(model: str) -> dict[str, Any]:
    """사람처럼 들리게: 안정성을 너무 높이지 않는다(높으면 단조롭다)."""
    if model in TAG_MODELS:
        return {"stability": 0.5}            # v3·v4 는 안정성만 받는다(0 창의적 · 0.5 자연스러움 · 1 안정)
    return {"stability": 0.42, "similarity_boost": 0.8, "style": 0.18, "use_speaker_boost": True}


Fetch = Callable[..., Any]
