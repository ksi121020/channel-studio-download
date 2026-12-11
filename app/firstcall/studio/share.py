"""다른 곳에도 올리기: 다 만든 영상 하나를 인스타그램·페이스북·틱톡·네이버 블로그에 올릴 글로 바꾼다.

- 인스타그램 : 릴스 글과 해시태그(인스타는 2025년 12월부터 게시물마다 해시태그 5개까지). 프로그램이 올린다.
- 페이스북   : 페이지 글과 해시태그 1~3개. 토큰에 페이지 글쓰기 권한이 있으면 프로그램이 올린다.
- 틱톡       : 짧은 글과 해시태그. 올리기는 대표님이 딸깍(글 복사 · 영상 받기 · 틱톡 열기).
               틱톡은 다단계 홍보 영상을 내리는 규정이 있어서 다단계·수당·사업 주제는 틱톡에 올리지 않는다.
- 네이버 블로그: 제목·키워드·본문·태그와 사진. PC 스튜디오가 글쓰기 화면에 넣어 임시저장(또는 발행)한다.

글 규칙은 '파워블로그·AI 브리핑 분석'(0.5.2, 2026-12-05)을 따른다(BLOG_RULES).
글은 Claude가 대본을 바탕으로 쓰고, 묶음의 법 검수 규칙으로 다시 본다. 판매원·광고 표시는 프로그램이 맨 앞에 붙인다.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .. import compliance
from .. import profile as profmod
from .research import _S, _obj, _strs
from .state import PLATFORM_KO, SHARE_PLATFORMS, StudioError

LIMITS = {"caption": 2000, "facebook": 2000, "tiktok": 1000, "title": 100, "body": 9000, "tags": 30,
          "keyword": 40}
WHERE = {"instagram": "인스타", "facebook": "페북", "tiktok": "틱톡", "blog": "블로그"}
IG_TAGS_MAX = 5                 # 인스타 해시태그는 게시물마다 5개까지(2025년 12월부터)
BLOG_PHOTOS_MAX = 8

# 화면 '블로그 글쓰기 기준'과 점검표가 같이 쓴다. (이름, 기준, 왜)
BLOG_RULES: list[tuple[str, str, str]] = [
    ("제목", "22~28자 · 검색어를 앞쪽에 · 질문형이나 숫자형", "휴대폰 검색 결과에서 잘리지 않는 길이"),
    ("글자 수", "1,500~2,200자(공백 포함)", "체류 시간과 정보량을 같이 챙기는 길이"),
    ("검색어", "제목 1번 · 첫 3줄 1번 · 본문 3~5번", "억지 반복은 오히려 누락 원인"),
    ("구조", "결론 먼저 → 3줄 요약 → 질문형 소제목 3~4개", "AI 브리핑이 가져가기 쉬운 모양"),
    ("사진", "6~8장 · 소제목마다 한 장씩 글 사이에", "사진을 한곳에 몰지 않고 글과 번갈아"),
    ("이모티콘", "소제목·강조 줄에 1~2개씩", "줄마다 붙이면 가벼워 보여요"),
    ("태그", "8~10개 · 검색어+세부 검색어+주제어", "매번 같은 묶음 반복은 피하기"),
    ("링크", "본문에 주소 없음 · 끝에 내 영상 하나만", "외부 주소가 많으면 누락될 수 있어요"),
]

_TIKTOK_RISK = re.compile(r"다단계|네트워크\s*마케팅|수당|직급|리크루팅|사업\s*설명|부업|수익\s*구조|판매원\s*(모집|되|하는)|"
                          r"후원\s*방문|공정위|방문판매법|피라미드")
_URL = re.compile(r"https?://|www\.", re.I)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐⬆↔-↪✅❌✔✨]")


def schema(platforms: list[str]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for k in ("instagram", "facebook", "tiktok"):
        if k in platforms:
            props[k] = _obj({"caption": _S, "hashtags": _strs()})
    if "blog" in platforms:
        props["blog"] = _obj({"title": _S, "keyword": _S, "body": _S, "tags": _strs()})
    return _obj(props)


def system(brain: Any, platforms: list[str]) -> str:
    prof = profmod.of_brain(brain)
    lines = [prof["share_role"], brain.channel_brief(), "", "규칙:", prof["share_rules"].rstrip("\n"),
             "- 영상(대본)에 없는 사실을 새로 만들지 않는다. 영상을 본 사람이 읽어도 어긋나지 않게 쓴다.",
             "- 딱딱한 설명문이 아니라 옆에서 말해 주듯 편한 해요체로, 이모티콘을 알맞게 섞는다(모든 줄에 붙이지 않는다).",
             "- 처음 한 줄은 스크롤을 멈추게 하는 말로 시작한다(과장·낚시·공포 조장은 하지 않는다).",
             "- 다단계·네트워크 마케팅·후원수당·직급·사업 기회·판매원 모집 이야기는 꺼내지 않는다(대표님 결정 2026-12-06)."]
    if "instagram" in platforms:
        lines.append("- instagram.caption: 첫 줄은 영상의 핵심을 궁금하게 만드는 한 줄(이모티콘 1개). 이어서 짧은 줄 3~6개"
                     "(줄마다 이모티콘 0~1개, 숫자·기준은 줄 맨 앞에 ✅·💧·👉 같은 표시). 마지막 줄은 저장·공유·댓글을 부르는 말. "
                     "300자 안쪽. 해시태그는 caption 에 넣지 말고 hashtags 에 3~5개(# 포함, 인스타는 5개까지만 된다).")
    if "facebook" in platforms:
        lines.append("- facebook.caption: 페이스북 페이지 글. 2~4문단, 400자 안쪽. 첫 문단은 공감 한 줄, 다음은 영상 핵심, "
                     "마지막은 생각을 묻는 질문 하나. 이모티콘 1~3개. hashtags 에 1~3개(# 포함).")
    if "tiktok" in platforms:
        lines.append("- tiktok.caption: 첫 줄 훅 + 이모티콘, 한두 줄, 100자 안쪽. hashtags 에 3~5개(# 포함). "
                     "다단계·수당·사업 권유·판매원 모집으로 읽힐 말은 쓰지 않는다.")
    if "blog" in platforms:
        lines += [
            "- 네이버 블로그(파워블로그·AI 브리핑 기준):",
            "  · blog.keyword: 사람들이 네이버에 실제로 검색할 짧은 말 하나(2~3단어, 예: '피엠주스 부작용', '물 섭취량'). 영상 주제에서 고른다.",
            "  · blog.title: 22~28자. keyword 를 제목 앞쪽에 넣고 궁금증이 생기는 질문형이나 숫자형으로. 과장·낚시 금지.",
            "  · blog.body: 1,500~2,200자(공백 포함). 다음 모양을 지킨다.",
            "    1) 첫 2~3줄: 공감 한 줄 + keyword 를 넣은 결론 먼저(두괄식).",
            "    2) '> ' 로 시작하는 줄 3개로 '✅ 3줄 요약'(첫 줄은 '> ✅ 3줄 요약').",
            "    3) 소제목 3~4개. 줄 맨 앞에 '■ ' 를 붙이고 질문형으로, 끝에 이모티콘 하나(예: '■ 하루에 몇 잔이 적당할까요? 💧').",
            "       소제목 바로 다음 줄에 '[사진]' 한 줄, 그다음 첫 문장에 답부터 쓰고 2~4줄로 풀어 준다.",
            "       숫자·기준·조건은 문장에 묻지 말고 '- ' 로 시작하는 목록으로 뺀다.",
            "    4) 마무리: 직접 해 본 사람처럼 짧은 한마디 + 댓글로 물어볼 질문 하나.",
            "  · 문단은 1~2문장. 한 줄이 30~40자를 넘으면 줄을 바꿔 휴대폰에서 읽기 쉽게.",
            "  · keyword 는 제목 1번, 첫 3줄 안에 1번, 본문 전체 3~5번(억지 반복 금지). 비슷한 검색어 2~3개를 자연스럽게 섞는다.",
            "  · 이모티콘은 소제목 끝과 강조 줄에만 1~2개씩(✅💧☕📌👉😊 같은 것).",
            "  · 주소(URL)와 출처 목록은 쓰지 않는다. 공식 자료는 '식약처 자료에 따르면'처럼 이름만 쓴다.",
            "  · blog.tags: 8~10개(# 없이). keyword, 세부 검색어 3~4개, 주제어, 채널 이름. 매번 똑같은 묶음으로 쓰지 않는다.",
        ]
    return "\n".join(lines)


def generate(brain: Any, project: dict[str, Any], platforms: list[str]) -> dict[str, Any]:
    sc = project.get("script") or {}
    slim = {"title": sc.get("title"), "hook": sc.get("hook"), "description": sc.get("description"),
            "scenes": [{"say": s.get("say"), "show": s.get("show")} for s in sc.get("scenes") or []],
            "sources": [{"publisher": s.get("publisher"), "title": s.get("title")} for s in sc.get("sources") or []]}
    notes = str((project.get("research") or {}).get("notes") or "")[:3000]
    user = (f"주제: {project.get('title', '')}\n\n영상 대본(JSON):\n{json.dumps(slim, ensure_ascii=False, indent=1)}\n\n"
            f"조사 자료(요약):\n{notes or '(없음)'}\n\n이 영상을 알리는 글을 써 줘.")
    out = clean(brain.ask_json(system(brain, platforms), user, schema(platforms), effort="medium"), platforms)
    if "blog" in platforms:
        out["blog"] = revise_blog(brain, system(brain, ["blog"]), user, out["blog"])
    return out


REVISE_KEYS = ("제목 글자 수", "제목에 검색어", "본문 글자 수", "첫 3줄에 검색어", "본문 검색어 횟수", "질문형 소제목", "태그", "본문 주소")


def revise_blog(brain: Any, sys_text: str, user: str, blog: dict[str, Any]) -> dict[str, Any]:
    """블로그 글이 점검표의 큰 기준(글자 수·검색어·소제목·태그)에 못 미치면 한 번 고쳐 쓰게 한다(나아진 쪽을 쓴다)."""
    miss = [c for c in blog_check(blog, BLOG_PHOTOS_MAX) if c["name"] in REVISE_KEYS and not c["ok"]]
    if not miss:
        return blog
    ask = (user + "\n\n[먼저 쓴 블로그 글]\n" + json.dumps(blog, ensure_ascii=False)
           + "\n\n[점검표에서 못 미친 것]\n" + "\n".join(f"- {c['name']}: 지금 {c['value']} → 기준 {c['want']}" for c in miss)
           + "\n\n못 미친 것만 고쳐서 blog 를 다시 써 줘. 글자 수가 모자라면 대본·조사 자료에 있는 내용을 더 풀어 쓴다"
             "(왜 그런지, 어떻게 하면 되는지, 자주 하는 실수, 한 줄 정리). 새 사실·숫자를 지어내지 않는다. 나머지 규칙은 그대로 지킨다.")
    try:
        new = clean(brain.ask_json(sys_text, ask, schema(["blog"]), effort="medium"), ["blog"]).get("blog") or {}
    except Exception:
        return blog
    score = lambda b: sum(1 for c in blog_check(b, BLOG_PHOTOS_MAX) if c["name"] in REVISE_KEYS and c["ok"])
    return new if new.get("body") and score(new) > score(blog) else blog


def _line(v: Any, limit: int) -> str:
    return re.sub(r"[ \t]+", " ", str(v or "")).strip()[:limit]


def _block(v: Any, limit: int) -> str:
    text = str(v or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:limit]


def _tags(v: Any, hash_: bool, most: int | None = None) -> list[str]:
    if isinstance(v, str):
        v = re.split(r"[\s,]+", v)
    out: list[str] = []
    for x in v if isinstance(v, list) else []:
        x = re.sub(r"[\s#,]+", "", str(x))[:30]
        if x and x not in out:
            out.append(x)
    out = out[:most or LIMITS["tags"]]
    return [("#" + x) for x in out] if hash_ else out


def clean(texts: Any, platforms: list[str]) -> dict[str, Any]:
    """Claude가 쓴 글이나 화면에서 고친 글을 정해진 모양으로."""
    texts = texts if isinstance(texts, dict) else {}
    out: dict[str, Any] = {}
    for k in ("instagram", "facebook", "tiktok"):
        if k in platforms:
            v = texts.get(k) if isinstance(texts.get(k), dict) else {}
            limit = LIMITS["caption" if k == "instagram" else k]
            out[k] = {"caption": _block(v.get("caption"), limit),
                      "hashtags": _tags(v.get("hashtags"), True, IG_TAGS_MAX if k == "instagram" else None)}
    if "blog" in platforms:
        v = texts.get("blog") if isinstance(texts.get("blog"), dict) else {}
        out["blog"] = {"title": _line(v.get("title"), LIMITS["title"]), "keyword": _line(v.get("keyword"), LIMITS["keyword"]),
                       "body": _block(v.get("body"), LIMITS["body"]), "tags": _tags(v.get("tags"), False)}
    return out


def parts(texts: dict[str, Any]) -> list[tuple[str, str]]:
    """법 검수에서 볼 글 조각(어디, 글)."""
    out: list[tuple[str, str]] = []
    for k in ("instagram", "facebook", "tiktok"):
        v = texts.get(k)
        if v:
            out += [(f"{WHERE[k]} 글", v.get("caption", "")), (f"{WHERE[k]} 해시태그", " ".join(v.get("hashtags") or []))]
    b = texts.get("blog")
    if b:
        out += [("블로그 제목", b.get("title", "")), ("블로그 본문", b.get("body", "")),
                ("블로그 태그", " ".join(b.get("tags") or []))]
    return [(w, t) for w, t in out if str(t or "").strip()]


def hits_for(platform: str, hits: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [h for h in hits or [] if str(h.get("where", "")).startswith(WHERE[platform])]


def contact_line(cfg: dict[str, Any]) -> tuple[str, str]:
    """문의처 한 줄(카톡 1:1 같은 곳)과 그 주소. 채널 정보에 문의처 주소가 없으면 ("", "")."""
    ch = cfg.get("channel") or {}
    url = str(ch.get("open_chat_url") or "").strip()
    if not url:
        return "", ""
    label = str(ch.get("contact_label") or "오픈채팅").strip()
    name = str(ch.get("open_chat_name") or "").strip()
    return (f"{label} {name}: {url}" if name else f"{label}: {url}"), url


def final(platform: str, texts: dict[str, Any], script: dict[str, Any] | None, cfg: dict[str, Any],
          video_url: str = "") -> dict[str, str]:
    """그대로 붙여 넣을 글. 판매원·광고 표시를 맨 앞에 붙이고, 문의처(카톡 1:1 같은 곳)를 끝에 붙인다.

    0.5.6: 문의처는 블로그뿐 아니라 인스타·페북·틱톡 글에도 붙인다(해시태그 앞). 글에 이미 그 주소가 있으면 또 붙이지 않는다.
    근거 자료(출처 목록·주소)는 붙이지 않는다(0.5.1, 대표님 결정 2026-12-05). 블로그 끝에는 올린 영상 주소 하나만."""
    d = cfg.get("disclosure")
    v = texts.get(platform) or {}
    contact, url = contact_line(cfg)
    if platform in ("instagram", "facebook", "tiktok"):
        if platform == "tiktok":
            # 0.6.3: 틱톡 글은 본문 → 광고·AI 표시 → 문의처 → 해시태그 순서(대표님 요청 2026-12-07). 영상 위에도 '광고' 표시가 떠 있다
            line = compliance.text_line(d)
            body = str(v.get("caption", "") or "").strip()
            if line and body.startswith(line):
                body = body[len(line):].strip()
            if line and line not in body:
                body = (body + "\n\n" + line) if body else line
        else:
            body = compliance.with_line(v.get("caption", ""), d)
        if contact and url not in body:
            body = body.rstrip() + "\n\n💬 " + contact
        tags = " ".join(v.get("hashtags") or [])
        return {"text": body + ("\n\n" + tags if tags else "")}
    lines = [compliance.with_line(v.get("body", ""), d)]
    if video_url:
        lines += ["", f"🎬 영상으로 보기: {video_url}"]
    ch = cfg.get("channel") or {}
    if contact and url not in lines[0]:
        lines += ["", "💬 " + contact]
    footer = str(ch.get("description_footer") or "").strip()
    if footer:
        lines += ["", footer]
    return {"title": v.get("title", ""), "text": "\n".join(lines), "tags": ", ".join(v.get("tags") or []),
            "keyword": v.get("keyword", "")}


# ---------------------------------------------------------------------- 블로그 모양과 점검
def blog_blocks(text: str, photos: list[str]) -> list[dict[str, Any]]:
    """블로그 글(최종 글)을 글쓰기 화면에 넣을 조각으로 나눈다. 미리보기와 자동 글쓰기가 같이 쓴다.

    '■ ' 소제목 · '> ' 인용(요약 상자) · '- ' 목록 · '[사진]' 사진 자리 · 빈 줄 = 문단 나눔.
    사진은 글 순서대로: 맨 위 대표 사진 → '[사진]' 자리(없으면 소제목마다 아래) → 남으면 소제목 구간 끝마다 한 장.
    """
    photos = [p for p in photos if p][:BLOG_PHOTOS_MAX]
    raw = str(text or "").replace("\r\n", "\n").split("\n")
    marks = ("[사진]", "[사진 ]", "［사진］")
    slots = sum(1 for ln in raw if ln.strip() in marks)
    blocks: list[dict[str, Any]] = []
    if photos and slots < len(photos):
        blocks.append({"type": "image"})          # 대표 사진은 맨 위에
    buf: list[str] = []
    quote: list[str] = []
    items: list[str] = []

    def flush() -> None:
        nonlocal buf, quote, items
        if buf:
            blocks.append({"type": "text", "text": "\n".join(buf)})
        if quote:
            blocks.append({"type": "quote", "text": "\n".join(quote)})
        if items:
            blocks.append({"type": "list", "items": list(items)})
        buf, quote, items = [], [], []

    for ln in raw:
        s = ln.strip()
        if not s:
            flush()
        elif s in marks:
            flush()
            blocks.append({"type": "image"})
        elif s.startswith("■"):
            flush()
            blocks.append({"type": "heading", "text": s.lstrip("■").strip()})
            if not slots:
                blocks.append({"type": "image"})
        elif s.startswith(">"):
            if buf or items:
                flush()
            quote.append(s.lstrip(">").strip())
        elif re.match(r"^[-•·]\s+", s):
            if buf or quote:
                flush()
            items.append(re.sub(r"^[-•·]\s+", "", s))
        else:
            if quote or items:
                flush()
            buf.append(s)
    flush()
    extra = len(photos) - sum(1 for x in blocks if x["type"] == "image")
    if extra > 0:                                 # 남는 사진: 소제목 구간 끝(다음 소제목 바로 앞)에 한 장씩
        ends = [i for i in range(1, len(blocks)) if blocks[i]["type"] == "heading" and blocks[i - 1]["type"] != "image"]
        last = len(blocks) - 1
        if last > 0 and blocks[last]["type"] != "image":
            ends.append(last)                      # 마무리 글 앞
        for i in reversed(ends[:extra]):
            blocks.insert(i, {"type": "image"})
    left = list(photos)
    out: list[dict[str, Any]] = []
    for x in blocks:
        if x["type"] == "image":
            if left:
                out.append({"type": "image", "file": left.pop(0)})
        else:
            out.append(x)
    return out


def _count(hay: str, needle: str) -> int:
    needle = re.sub(r"\s+", "", needle or "")
    if not needle:
        return 0
    return len(re.findall(re.escape(needle), re.sub(r"\s+", "", hay or "")))


def blog_check(v: dict[str, Any], photos: int) -> list[dict[str, Any]]:
    """블로그 글 점검표(기준은 BLOG_RULES). ok=True/False, 못 재면 None."""
    v = v or {}
    title, body, kw = str(v.get("title") or ""), str(v.get("body") or ""), str(v.get("keyword") or "")
    tags = v.get("tags") or []
    plain = "\n".join(ln for ln in body.split("\n") if ln.strip() not in ("[사진]",))
    n_all = len(plain.replace("\n", ""))
    n_nos = len(re.sub(r"\s+", "", plain))
    heads = sum(1 for ln in body.split("\n") if ln.strip().startswith("■"))
    first3 = "\n".join([ln for ln in body.split("\n") if ln.strip()][:3])
    t_len = len(title)
    in_body = _count(plain, kw)
    emo = len(_EMOJI.findall(plain))
    per_k = emo / max(1, n_all / 1000)
    out = [
        {"name": "제목 글자 수", "value": f"{t_len}자", "want": "22~28자", "ok": 18 <= t_len <= 30},
        {"name": "제목에 검색어", "value": ("앞쪽에 있어요" if kw and re.sub(r"\s+", "", kw) in re.sub(r"\s+", "", title[:16])
                                         else ("뒤쪽에 있어요" if _count(title, kw) else "없어요")) if kw else "검색어 없음",
         "want": "앞쪽에", "ok": bool(kw) and _count(title, kw) > 0},
        {"name": "본문 글자 수", "value": f"{n_all:,}자(공백 빼면 {n_nos:,}자)", "want": "1,500~2,200자",
         "ok": 1400 <= n_all <= 2600},
        {"name": "첫 3줄에 검색어", "value": "있어요" if _count(first3, kw) else "없어요", "want": "1번", "ok": _count(first3, kw) > 0},
        {"name": "본문 검색어 횟수", "value": f"{in_body}번", "want": "3~5번", "ok": 2 <= in_body <= 7},
        {"name": "질문형 소제목", "value": f"{heads}개", "want": "3~4개", "ok": 3 <= heads <= 5},
        {"name": "사진", "value": f"{photos}장", "want": "6~8장", "ok": photos >= 5},
        {"name": "이모티콘", "value": f"{emo}개", "want": "소제목·강조 줄에만", "ok": 3 <= emo and per_k <= 14},
        {"name": "태그", "value": f"{len(tags)}개", "want": "8~10개", "ok": 6 <= len(tags) <= 12},
        {"name": "본문 주소", "value": "없어요" if not _URL.search(body) else "있어요", "want": "없게", "ok": not _URL.search(body)},
    ]
    return out


def tiktok_risky(project: dict[str, Any]) -> str:
    """틱톡에 올리면 안 되는 주제(다단계 홍보로 읽힐 수 있는 것)면 그 까닭을, 아니면 ""."""
    sc = project.get("script") or {}
    hay = " ".join([str(project.get("title") or ""), str(sc.get("title") or ""), str(sc.get("hook") or "")]
                   + [str(s.get("say") or "") for s in sc.get("scenes") or []][:4])
    m = _TIKTOK_RISK.search(hay)
    if not m:
        return ""
    return (f"'{m.group(0)}' 이야기가 들어 있어요. 틱톡은 다단계 홍보 영상을 내리는 규정이 있어서 "
            "이 영상은 틱톡에 올리지 않는 걸 권해요(계정 경고를 피하려고).")


def need(platform: str) -> None:
    if platform not in SHARE_PLATFORMS:
        raise StudioError("여기서 다루지 않는 곳이에요.")


def name(platform: str) -> str:
    return PLATFORM_KO.get(platform, platform)
