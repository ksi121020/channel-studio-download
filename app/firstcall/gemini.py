"""제미니(구글 AI) 연결(0.5.0: 연결 확인만. 그림·영상 만들기는 0.5.1에서 이 파일에 더한다).

키는 .env 의 GEMINI_API_KEY(없으면 GOOGLE_API_KEY)를 쓴다. 키 값은 화면·기록에 다시 내보내지 않는다.
연결 확인은 모델 목록(GET /v1beta/models)을 한 번 불러 보는 것이라 돈이 들지 않는다.
"""
from __future__ import annotations

import re
from typing import Any

import requests

API = "https://generativelanguage.googleapis.com/v1beta/models"
ENVS = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
KEY_RE = re.compile(r"^[A-Za-z0-9_\-.]{30,120}$")


def probe(key: str, http: Any = None) -> dict[str, Any]:
    """키로 모델 목록을 불러 본다. ok: True(됨) / False(키가 틀림·막힘) / None(인터넷 등으로 확인 못 함)."""
    http = http or requests
    names: list[str] = []
    token = ""
    for _ in range(3):                                   # 모델이 많으면 몇 쪽으로 나눠 온다
        params: dict[str, Any] = {"pageSize": 200}
        if token:
            params["pageToken"] = token
        try:
            r = http.get(API, headers={"x-goog-api-key": key}, params=params, timeout=15)
        except requests.RequestException as e:
            return {"ok": None, "note": f"제미니에 닿지 않았어요({type(e).__name__}). 인터넷을 확인해 주세요."}
        code = getattr(r, "status_code", 0)
        if code in (400, 401, 403):
            return {"ok": False, "note": "키가 맞지 않거나 막혀 있어요. AI Studio에서 키를 다시 복사해 넣어 주세요."}
        if code != 200:
            return {"ok": None, "note": f"제미니가 지금 답을 주지 않아요(HTTP {code}). 잠시 뒤 다시 확인해요."}
        try:
            data = r.json() or {}
        except ValueError:
            return {"ok": None, "note": "제미니 답을 읽지 못했어요."}
        names += [str(m.get("name") or "") for m in data.get("models") or [] if isinstance(m, dict)]
        token = str(data.get("nextPageToken") or "")
        if not token:
            break
    image = sorted(n.split("/", 1)[-1] for n in names if "image" in n)
    video = sorted(n.split("/", 1)[-1] for n in names if "veo" in n)
    note = f"연결됨 · 그림 모델 {len(image)}개 · 영상 모델 {len(video)}개"
    return {"ok": True, "note": note, "models": len(names), "image_models": image[:12], "video_models": video[:12]}


# ---------------------------------------------------------------------- 그림 만들기(0.5.1)
SCENE_MODEL = "gemini-3.1-flash-image"      # 장면 그림: 빠르고 값이 싸다
THUMB_MODEL = "gemini-3-pro-image"          # 썸네일·회의 그림: 가장 잘 그린다
ASPECTS = {"9:16", "16:9", "1:1", "4:5", "3:4", "4:3"}


class GeminiError(RuntimeError):
    pass


def generate_image(key: str, prompt: str, *, aspect: str = "9:16", model: str = SCENE_MODEL,
                   ref_png: bytes | None = None, http: Any = None, timeout: int = 120) -> bytes:
    """글(과 고칠 그림)로 그림 한 장을 만든다. PNG/JPEG 바이트를 돌려준다.

    ref_png 를 주면 그 그림을 바탕으로 고쳐 그린다(회의실 '이렇게 고쳐 줘').
    """
    import base64

    http = http or requests
    if aspect not in ASPECTS:
        aspect = "9:16"
    parts: list[dict[str, Any]] = [{"text": prompt[:4000]}]
    if ref_png:
        parts.append({"inlineData": {"mimeType": "image/png", "data": base64.b64encode(ref_png).decode("ascii")}})
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": aspect}}}
    url = f"{API}/{model}:generateContent"
    last = ""
    for attempt in range(3):
        try:
            r = http.post(url, headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=body,
                          timeout=timeout)
        except requests.RequestException as e:
            last = f"제미니에 닿지 않았어요({type(e).__name__})"
            continue
        code = getattr(r, "status_code", 0)
        if code in (400, 401, 403):
            raise GeminiError(f"제미니가 그림을 거절했어요(HTTP {code}): {_why(r)}")
        if code in (429, 500, 502, 503, 504):
            last = f"제미니가 바빠요(HTTP {code})"
            import time as _t
            _t.sleep(4 * (attempt + 1))
            continue
        if code != 200:
            raise GeminiError(f"제미니 그림 실패(HTTP {code}): {_why(r)}")
        try:
            data = r.json() or {}
        except ValueError:
            raise GeminiError("제미니 답을 읽지 못했어요.")
        for cand in data.get("candidates") or []:
            for part in ((cand.get("content") or {}).get("parts") or []):
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    return base64.b64decode(inline["data"])
        reason = ((data.get("candidates") or [{}])[0].get("finishReason") or
                  (data.get("promptFeedback") or {}).get("blockReason") or "그림이 없어요")
        raise GeminiError(f"제미니가 그림을 주지 않았어요({reason}).")
    raise GeminiError(last or "제미니 그림 실패")


def _why(r: Any) -> str:
    try:
        err = (r.json() or {}).get("error") or {}
        return str(err.get("message") or err.get("status") or "")[:200]
    except ValueError:
        return str(getattr(r, "text", ""))[:200]
