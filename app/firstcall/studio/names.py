"""새 채널 이름 같이 짓기(2026-12-06 대표님 요청).

어떤 채널을 만들고 싶은지 대화로 듣고, 웹을 찾아보며 이름 후보를 추천하고, 중복을 확인한다.
- 우리 스튜디오 채널과 같은 이름인지
- 유튜브 @핸들이 이미 있는지(유튜브 연결이 있는 묶음의 열쇠로 1포인트짜리 조회만)
- 인스타 아이디로 된 프로 계정이 있는지(인스타 연결이 있는 묶음의 열쇠로, 개인 계정은 앱에서 가입할 때 확인)
- 웹 검색에서 겹치는 채널·브랜드·상표가 보이는지(Claude가 찾아본 메모)
비용은 Claude 열쇠를 쓰는 첫 묶음(대표님) 작업으로 잡힌다.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

NAME_SYSTEM = """너는 한국 유튜브·인스타그램 채널 이름을 같이 짓는 브랜드 네이밍 전문가야. 대표님(또는 가족)이 새 채널을 만들려고 해.
대화로 어떤 채널인지 듣고, 이름 후보를 추천해. 해요체로 친근하고 짧게 말해.

좋은 채널 이름 기준(꼭 지켜):
- 한글 2~6글자 또는 짧은 영어. 소리 내어 읽기 쉽고, 한 번 들으면 기억나고, 받아 적기 쉬운 것
- 누구에게 무엇을 주는 채널인지 느낌이 오는 것. '건강'·'다이어트'처럼 너무 넓은 낱말 하나로만 된 이름은 피함
- 띄어쓰기·특수문자·숫자 꾸밈 없이. 유튜브·인스타·페이스북·틱톡·블로그 다섯 곳에서 같은 이름으로 쓸 수 있게
- 회사 이름·상표(예: 피엠, PM, 피엠인터내셔널, 피트라인, 액티바이즈)를 채널 이름에 넣지 않음(회사 규정·상표 문제)
- 효능을 약속하는 말(치료, 완치, 살 빠지는, 기적, 해독)이나 과장(최고, 1등, 무조건)을 넣지 않음
- 유튜브 @핸들·인스타 아이디로 쓸 영문 표기를 같이 줌: 소문자, 3~30자, 영문·숫자·밑줄(_)·마침표(.)만
- 웹 검색으로 후보마다 '유튜브 후보이름', '인스타 후보이름', '후보이름 상표' 정도를 찾아보고,
  같은 이름의 큰 채널·브랜드·상표가 보이면 빼거나 그 사실을 알려 줘(지어내지 말 것)

대화 방법:
- 정보가 부족하면 한두 가지만 짧게 묻되, 그래도 후보는 꼭 5개 줘
- 대표님이 고른 느낌(짧게, 영어로, 귀엽게 등)이 오면 그 느낌으로 다시 5개
- 답 맨 끝에 아래 모양의 JSON 블록을 꼭 붙여(화면이 이 블록으로 후보 단추를 만든다):
```json
{"candidates": [{"name": "채널 이름", "handle": "영문핸들", "why": "왜 좋은지 한 줄", "web": "검색해 보니 겹치는 것(없으면 '겹치는 큰 채널·브랜드를 못 찾았어요')"}],
 "tagline": "한 줄 소개 제안(30자 안)", "audience": "누구를 위한 채널(60자 안)"}
```"""

HANDLE_RE = re.compile(r"[a-z0-9._]{3,30}")
MAX_TURNS = 16


def _norm(name: Any) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", str(name or "").lower())


def clean_handle(h: Any) -> str:
    h = str(h or "").strip().lower().lstrip("@")
    h = re.sub(r"[^a-z0-9._]", "", h)[:30]
    return h if HANDLE_RE.fullmatch(h) else ""


def clean_messages(messages: Any) -> list[dict[str, str]]:
    """화면이 보낸 대화(앞뒤 순서 그대로). 마지막은 대표님 말이어야 한다."""
    out: list[dict[str, str]] = []
    for m in (messages if isinstance(messages, list) else [])[-MAX_TURNS:]:
        if not isinstance(m, dict):
            continue
        role = "assistant" if m.get("role") == "assistant" else "user"
        text = str(m.get("text") or "").strip()[:2000]
        if text:
            out.append({"role": role, "content": text})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def split_reply(text: str) -> tuple[str, dict[str, Any]]:
    """Claude 답에서 맨 끝 JSON 블록을 떼어 낸다(블록이 없거나 깨졌으면 빈 dict)."""
    m = re.search(r"```json\s*(\{.*?\})\s*```\s*$", text or "", flags=re.S) or re.search(r"(\{\s*\"candidates\".*\})\s*$", text or "", flags=re.S)
    if not m:
        return (text or "").strip(), {}
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return (text or "").strip(), {}
    return (text[:m.start()]).strip(), data if isinstance(data, dict) else {}


def check_youtube(yt: Any, handle: str) -> dict[str, Any]:
    """유튜브 @핸들이 이미 있는지(channels.list forHandle, 1포인트)."""
    if not handle:
        return {"state": "skip", "text": "영문 핸들이 없어서 유튜브는 확인 못 했어요"}
    if yt is None:
        return {"state": "unknown", "text": f"유튜브 연결이 없어서 @{handle}은(는) 확인 못 했어요"}
    try:
        res = yt.channels().list(part="snippet", forHandle="@" + handle).execute()
    except Exception as e:                       # 연결이 풀렸거나 한도
        return {"state": "unknown", "text": f"유튜브 @{handle} 확인 못 함({type(e).__name__})"}
    items = res.get("items") or []
    if items:
        title = str(((items[0].get("snippet") or {}).get("title")) or "")
        return {"state": "taken", "text": f"유튜브 @{handle} 이미 있어요" + (f"(채널: {title[:30]})" if title else "")}
    return {"state": "free", "text": f"유튜브 @{handle} 비어 있어요"}


def check_instagram(ig: Any, ig_id: str, handle: str) -> dict[str, Any]:
    """그 아이디로 된 인스타 프로 계정(비즈니스·크리에이터)이 있는지. 개인 계정은 찾을 수 없다."""
    if not handle:
        return {"state": "skip", "text": "영문 아이디가 없어서 인스타는 확인 못 했어요"}
    if ig is None or not ig_id:
        return {"state": "unknown", "text": f"인스타 연결이 없어서 @{handle}은(는) 확인 못 했어요"}
    try:
        data = ig._call("GET", f"{ig._base}/{ig_id}",
                        params={"fields": f"business_discovery.username({handle}){{username,name,followers_count}}"})
    except Exception as e:
        code = getattr(e, "code", None)
        if code in (100, 110):                   # 그 아이디의 프로 계정이 없다
            return {"state": "free", "text": f"인스타 @{handle} 프로 계정은 없어요(개인 계정은 가입할 때 확인돼요)"}
        return {"state": "unknown", "text": f"인스타 @{handle} 확인 못 함"}
    bd = data.get("business_discovery") or {}
    if bd.get("username"):
        n = bd.get("followers_count")
        return {"state": "taken", "text": f"인스타 @{handle} 이미 있어요" + (f"(팔로워 {int(n):,}명)" if isinstance(n, int) else "")}
    return {"state": "free", "text": f"인스타 @{handle} 프로 계정은 없어요(개인 계정은 가입할 때 확인돼요)"}


def suggest(brain: Any, messages: list[dict[str, str]], existing: list[str], *, yt: Any = None, ig: Any = None,
            ig_id: str = "", step: Callable[..., None] | None = None) -> dict[str, Any]:
    """대화 한 차례: Claude 답(글)과 후보(이름·핸들·까닭·중복 확인)."""
    say = step or (lambda *a, **k: None)
    if not messages or messages[-1]["role"] != "user":
        raise ValueError("어떤 채널을 만들고 싶은지 적어 주세요.")
    taken = sorted({str(x) for x in existing if str(x).strip()})
    system = NAME_SYSTEM + ("\n\n이미 스튜디오에 있는 채널 이름(이것과 같거나 헷갈리는 이름은 내지 마): " + ", ".join(taken) if taken else "")
    say(0.15, "어떤 채널인지 읽고 이름 후보를 찾는 중이에요(웹 검색)")
    res = brain.ask_text(system, messages, search_uses=6, max_tokens=4000, think=True)
    reply, data = split_reply(res.get("text") or "")
    names = {_norm(x) for x in taken}
    cands: list[dict[str, Any]] = []
    raw = data.get("candidates") if isinstance(data.get("candidates"), list) else []
    say(0.7, "후보마다 유튜브·인스타에 같은 이름이 있는지 확인하는 중이에요")
    for c in raw[:8]:
        if not isinstance(c, dict):
            continue
        name = re.sub(r"\s+", "", str(c.get("name") or ""))[:20]
        if not name or any(_norm(name) == _norm(x["name"]) for x in cands):
            continue
        handle = clean_handle(c.get("handle"))
        studio = {"state": "taken", "text": "스튜디오에 같은 이름의 채널이 있어요"} if _norm(name) in names \
            else {"state": "free", "text": "우리 채널과 안 겹쳐요"}
        y = check_youtube(yt, handle)
        i = check_instagram(ig, ig_id, handle)
        web = str(c.get("web") or "").strip()[:200]
        bad = studio["state"] == "taken" or y["state"] == "taken" or i["state"] == "taken"
        cands.append({"name": name, "handle": handle, "why": str(c.get("why") or "").strip()[:200],
                      "checks": [studio, y, i] + ([{"state": "note", "text": "웹: " + web}] if web else []),
                      "ok": not bad})
    return {"reply": reply or "후보를 골라 봤어요.", "candidates": cands,
            "tagline": str(data.get("tagline") or "").strip()[:40], "audience": str(data.get("audience") or "").strip()[:120],
            "citations": (res.get("citations") or [])[:8]}
