"""연출안(0.5.1): 대본의 장면마다 무엇을 보여 줄지 정한다.

연출 감독(Claude)이 장면마다 그림(제미니가 그릴 것)·모션그래픽 틀·화면 글자·카메라 움직임·효과음,
영상 전체의 배경음악 분위기, 썸네일 후보 2~3개와 추천을 정한다. 화면 글자는 대본에 있는 말만 쓴다.
Claude 를 부를 수 없으면 local() 이 규칙으로 짠다(그림 없이 모션그래픽만).
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any

from . import motion, sfx
from . import thumbs as TH
from .render2 import CAMERAS, SFX_CHOICES
from .script import plain

LAYOUTS = ("top", "bottom", "center", "left")
DEFAULT_STYLE = ("cinematic photo, soft natural light, shallow depth of field, rich but clean colors, "
                 "modern Korean everyday setting")

TEMPLATE_GUIDE = """- keyword: 큰 글자가 한 단어씩 튀어나온다(훅·결론·한마디). title 에 짧은 문장
- counter: 숫자가 0에서 올라간다. number 에 대본에 있는 숫자+단위(예: 2L, 7일, 30%), title 에 무엇의 숫자인지
- chat: 카카오톡 대화방처럼 말풍선이 하나씩 뜬다(대화 재연). items 는 '보낸 사람: 말' 형식으로 한 줄씩. 기사님(영상 속 '나')의 말은 '나: 말', 상대는 '사장님: 말'·'손님: 말'처럼 역할 이름. 누가 한 말인지는 대본 그대로 지킨다(예: '언제든 불러 주세요'를 기사님이 했으면 '나:'). 말풍선 말은 실제 대화처럼 자연스럽게. number 에 대화방 이름(상대 이름, 예: 신당동 인쇄소 사장님), title 에 옆에 크게 띄울 한마디
- compare: 왼쪽 X·오른쪽 O 비교. items 두 개 [흔한 생각, 맞는 것], title 에 질문
- steps: 1→2→3 순서. items 에 단계
- checklist: 체크 표시가 하나씩. items 에 항목(앞 장면에서 이어지면 앞 항목까지 모두)
- scale: 단계 막대 위 표시가 한 칸을 가리킨다(색 단계, 위험도). items 에 단계 이름, number 에 가리킬 번호(1부터)
- quiz: 보기 2~4개 가운데 정답이 켜진다. items 에 보기, number 에 정답 번호(1부터), title 에 질문
- warning: 경고 표시가 깜빡이며 반전을 알린다. title 에 반전 한마디, number 에 작은 설명(없으면 빈칸)
- cta: 마무리(채널 이름·한마디·단추). 마지막 장면 전용"""

# 영상 엔진 3(웹 장면)에만 있는 틀. 채널이 엔진 3 을 쓸 때만 연출 감독에게 알려 준다.
WEB_TEMPLATES = ("ring", "bars", "applist", "map", "call", "cards")
WEB_GUIDE = """- ring: 원이 차오르며 비율을 보여 준다. number 에 대본에 있는 비율(예: 60%), title 에 무엇의 비율인지, items 한 개에 기준(예: 대표님 경험)
- bars: 막대 2~4개로 크기를 비교한다. items 에 '이름 | 값'(예: '사업자 없음 | 1.0배'). 값은 대본에 있는 숫자만
- applist: 앱 화면처럼 목록이 뜬다(오더 목록·요금표·설정 화면). items 에 '이름 | 값 | 꼬리표'(꼬리표는 없어도 됨), title 에 화면 이름, number 에 옆에 띄울 한마디
- map: 지도 위에 도시를 잇는 경로가 그려진다. items 에 지나는 도시 이름을 순서대로(예: 의정부, 대구, 부산), title 에 경로 설명, number 에 한마디
- call: 휴대폰에 전화가 걸려 오는 화면(손님·거래처가 전화하는 장면). items 에 [거는 사람(번호나 이름, 예: 010-2814-****), 어디서 온 전화인지 짧게(예: 네이버 플레이스 보고 건 전화)], title 에 옆에 띄울 큰 말, number 에 그 아래 한마디
- cards: 명함처럼 이름 카드 2~4장이 펼쳐진다(상호 예시·이름 비교). items 에 이름(강조할 부분은 *말*, 예: '*신당동*용달'), number 에 카드 아래 작은 설명(예: 화물·용달 전문 · 신당동), title 에 위 큰 말
- 롱폼은 '실제 화면처럼' 보여 주는 틀을 적극적으로 쓴다: 대화는 chat(카카오톡), 손님 전화는 call, 앱 화면·요금표는 applist(휴대폰 앱 화면), 상호·이름 예시는 cards(명함). applist 는 실제 앱 목록일 때만 쓴다
- 이 채널은 웹 모션그래픽 엔진을 쓴다. steps 는 상자와 선으로 잇는 흐름도로 그린다(가입 절차·오더 흐름처럼 순서가 있는 것)"""

DIRECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "style": {"type": "string", "description": "영상 전체 연출 방향 한두 문장(한국어)"},
        "music": {"type": "string", "enum": list(sfx.MOODS), "description": "배경음악 분위기"},
        "scenes": {
            "type": "array",
            "description": "대본 장면 수와 똑같은 개수, 같은 순서",
            "items": {
                "type": "object",
                "properties": {
                    "visual": {"type": "string", "enum": ["image", "motion"]},
                    "motion": {"type": "string", "enum": list(motion.TEMPLATES) + ["none"]},
                    "title": {"type": "string", "description": "화면 큰 글자. 대본에 있는 말만, 강조는 *말*"},
                    "items": {"type": "array", "items": {"type": "string"}},
                    "number": {"type": "string"},
                    "image_prompt": {"type": "string", "description": "그림 장면이면 영어 그림 설명, 아니면 빈칸"},
                    "camera": {"type": "string", "enum": list(CAMERAS)},
                    "sfx": {"type": "string", "enum": list(SFX_CHOICES)},
                    "drop": {"type": "boolean", "description": "반전에서 배경음악을 잠깐 멈출지"},
                    "why": {"type": "string", "description": "이렇게 보여 주는 까닭 한 줄"},
                },
                "required": ["visual", "motion", "title", "items", "number", "image_prompt", "camera", "sfx",
                             "drop", "why"],
                "additionalProperties": False,
            },
        },
        "thumbs": {
            "type": "array",
            "description": "썸네일 후보 3개",
            "items": {
                "type": "object",
                "properties": {
                    "design": {"type": "string", "enum": list(TH.DESIGNS), "description": "이 후보의 디자인"},
                    "text": {"type": "string", "description": "썸네일 글자 1~2줄(줄바꿈은 \\n), 한 줄 9자 안팎"},
                    "tag": {"type": "string", "description": "꼬리표: 누구·무엇 이야기인지 8자 안팎(예: 플렉스 기사님). 없으면 빈칸"},
                    "big": {"type": "string", "description": "큰 숫자형·비교형에 크게 쓸 숫자(대본에 있는 것만, 예: 1.5배). 없으면 빈칸"},
                    "labels": {"type": "array", "items": {"type": "string"},
                               "description": "비교형의 [왼쪽, 오른쪽] 이름표(각 8자 안팎). 비교형이 아니면 빈 목록"},
                    "card_scene": {"type": "integer",
                                   "description": "화면 카드(인물·화면 카드형)나 비교형 왼쪽에 쓸 장면 번호(0부터). 없으면 -1"},
                    "prompt": {"type": "string", "description": "영어 그림 설명(글자 없이)"},
                    "layout": {"type": "string", "enum": list(LAYOUTS)},
                    "scene": {"type": "integer", "description": "그림 대신 영상 장면을 바탕으로 쓸 때 장면 번호(0부터), 아니면 -1"},
                    "why": {"type": "string"},
                },
                "required": ["design", "text", "tag", "big", "labels", "card_scene", "prompt", "layout", "scene", "why"],
                "additionalProperties": False,
            },
        },
        "pick": {"type": "integer", "description": "가장 잘될 썸네일 번호(0부터)"},
        "pick_why": {"type": "string"},
    },
    "required": ["style", "music", "scenes", "thumbs", "pick", "pick_why"],
    "additionalProperties": False,
}


def schema(web: bool = False) -> dict[str, Any]:
    """연출안 모양. 엔진 3 채널이면 웹 전용 틀까지 고를 수 있게 한다."""
    if not web:
        return DIRECTION_SCHEMA
    sc = copy.deepcopy(DIRECTION_SCHEMA)
    sc["properties"]["scenes"]["items"]["properties"]["motion"]["enum"] = list(motion.TEMPLATES) + list(WEB_TEMPLATES) + ["none"]
    return sc


def thumb_text(thumb: dict[str, Any] | None) -> str:
    """연출 감독에게 줄 이 채널 썸네일 설정(디자인·규칙·참고 분석)."""
    thumb = thumb or {}
    mine = TH.clean_design(thumb.get("design"))
    others = "\n".join(f"  - {k}: {TH.NAMES[k]} — {TH.DESCS[k]}" for k in TH.DESIGNS)
    rules = [str(r) for r in thumb.get("rules") or [] if str(r).strip()]
    out = (f"이 채널 썸네일 디자인: {mine}({TH.NAMES[mine]}) — {TH.DESCS[mine]}\n"
           f"- 후보 3개 가운데 2개는 이 디자인({mine})으로, 1개는 이 영상에 어울리는 다른 디자인으로 짠다"
           "(대표님이 다른 디자인을 고르면 그걸 배운다).\n"
           f"- 고를 수 있는 디자인:\n{others}\n")
    if rules:
        out += "- 이 채널 썸네일 규칙(대표님이 정한 것·고르면서 배운 것, 꼭 지킬 것):\n" + "\n".join(f"  - {r}" for r in rules) + "\n"
    if thumb.get("ref_notes"):
        out += f"- 대표님이 좋다고 올린 참고 썸네일의 디자인(따라 할 것):\n  {thumb['ref_notes']}\n"
    return out


def system(brief: str, shape: str, style: str, max_images: int, has_images: bool, notes: str = "",
           web: bool = False, thumb: dict[str, Any] | None = None) -> str:
    kind = "세로 쇼츠(9:16)" if shape == "short" else "가로 롱폼(16:9)"
    img_rule = (f"- 그림 장면은 영상 전체의 40~60%, 많아야 {max_images}장. 첫 장면(훅)은 되도록 강한 그림으로.\n"
                + ("- 롱폼은 모션그래픽 장면 뒤에 실사 사진이 흐리게 깔린다(가까운 앞 그림 장면의 사진). 같은 사진이 너무 오래 깔리지 않게 "
                   "5~6장면마다 한 번은 image 장면(그림만, 또는 그림 + motion 틀)을 넣고, 그 장면 내용에 맞는 실사 사진을 그린다.\n"
                   if shape != "short" else "")
                if has_images else "- 지금은 그림을 그릴 수 없다. 모든 장면을 motion 으로 정한다.\n")
    return (
        f"너는 조회수가 잘 나오는 유튜브 {kind} 연출 감독이다. 대본의 장면마다 화면에 무엇을 보여 줄지 정한다.\n"
        f"{brief}\n\n"
        "목표: 첫 1초에 손가락을 멈추게 하고, 장면마다 새로운 볼거리로 끝까지 보게 만든다. "
        "글씨만 가득한 화면은 피하고 그림과 움직이는 그래픽을 섞는다.\n\n"
        "화면 재료:\n"
        "- image: 제미니가 그릴 그림 한 장 + 카메라 움직임(camera). image_prompt 는 영어로 구체적으로"
        "(피사체, 구도, 빛, 색, 감정, 렌즈). 그림 안에 글자·숫자·로고·상표·워터마크를 넣지 않는다(no text). "
        "실제 유명인이나 특정 회사 제품 포장·로고를 그리지 않는다. 사람은 손·옆모습·뒷모습 위주로. "
        f"그림 스타일: {style}\n"
        "- image 에 motion 틀까지 고르면 그림을 어둡게 깔고 그 위에 틀을 그린다(숫자·비교를 사진 위에서 강조할 때). "
        "그림만 보여 줄 때는 motion 을 none 으로 하고 title 에 짧은 큰 글자를 넣는다.\n"
        "- motion: 아래 틀 가운데 하나.\n" + TEMPLATE_GUIDE + ("\n" + WEB_GUIDE if web else "") + "\n\n"
        "글자 규칙(꼭 지킬 것):\n"
        "- title·items·number 는 그 장면의 say·show 에 있는 말만 줄여 쓴다. 새 사실·숫자·효능을 만들지 않는다.\n"
        f"- title 은 {18 if shape == 'short' else 24}자 이내, items 는 하나에 14자 이내(| 로 나눈 칸은 칸마다 14자). 강조할 말은 *말*.\n"
        "- 화면 글자(title·items·number)는 뉴스 헤드라인처럼 짧고 단정하게. '~해요·~죠·~드려요' 같은 말꼬리와 군더더기는 빼고 "
        "핵심 명사·숫자 위주로(예: '꿀팁 더 알려 드려요'→'현장 꿀팁 제공', '궁금하면 1:1 채팅방으로'→'문의: 1:1 채팅방'). "
        "가볍거나 유치한 말(~하쥬, ㅋㅋ, 이모티콘)은 쓰지 않는다. 다만 chat 의 말풍선은 실제 대화처럼 자연스러운 말투로.\n"
        "- 숫자가 없는 장면에 counter·scale 을 쓰지 않는다.\n"
        "- 마지막 장면(cta)은 visual motion, motion cta.\n\n"
        "움직임 규칙:\n" + img_rule +
        "- 같은 틀이나 같은 카메라를 두 장면 연달아 쓰지 않는다.\n"
        "- sfx: 장면이 바뀔 때 소리. 훅은 boom 이나 whoosh, 반전은 boom, 정답·결론은 ding, 나머지는 대부분 whoosh 나 none.\n"
        "- drop: 반전·충격 장면에서만 true(영상에 1~2번).\n"
        "- music: 영상 전체 분위기(bright 밝고 경쾌, calm 잔잔, tense 긴장, warm 따뜻, dramatic 반전·웅장).\n\n"
        "썸네일(후보 3개):\n" + thumb_text(thumb) +
        "- text 는 극단적이고 궁금하게(대표님 방침). 그러나 영상 내용과 맞고 사실만. 1~2줄, 한 줄 9자 안팎, 강조는 *말*.\n"
        "- tag(꼬리표)는 누구·무엇 이야기인지 8자 안팎(인물·화면 카드형은 꼭, 뉴스형은 띠 글자). big 은 대본에 있는 숫자만"
        "(큰 숫자형은 꼭). labels 는 비교형일 때만 [왼쪽, 오른쪽].\n"
        "- card_scene: 인물·화면 카드형은 화면 카드로 얹을 장면(대표님이 넣은 캡처·앱 화면·카톡·전화 화면 장면이 가장 좋다), "
        "비교형은 왼쪽(전·흔한 생각)에 쓸 장면. 없으면 -1.\n"
        "- prompt 는 영어 그림 설명: 큰 피사체 하나, 강한 대비, 감정이 보이게, 글자 없이. 인물·화면 카드형은 감정이 보이는 실제 같은 한국 사람"
        "(유명인 아님), 감성 일상형은 따뜻하고 자연스러운 일상 사진.\n"
        "- 후보끼리 각도를 다르게(충격형·질문형·비교형 등). pick 에 가장 잘될 번호와 까닭.\n"
        + (f"\n지금까지 분석한 '잘 터지는 공식'(참고):\n{notes}\n" if notes else "")
    )


def user_text(script: dict[str, Any], shape: str, feedback: str = "", previous: dict[str, Any] | None = None) -> str:
    rows = []
    for i, sc in enumerate(script.get("scenes") or []):
        rows.append({"i": i, "kind": sc.get("kind"), "say": sc.get("say", ""), "show": sc.get("show", "")})
    text = (f"영상 형태: {'세로 쇼츠' if shape == 'short' else '가로 롱폼'}\n"
            f"제목: {script.get('title', '')}\n첫 화면 문구: {script.get('hook', '')}\n형식: {script.get('format', '')}\n"
            f"장면({len(rows)}개):\n{json.dumps(rows, ensure_ascii=False)}\n")
    if previous:
        text += "\n지난 연출안(JSON). 아래 요청한 곳만 고치고 나머지는 그대로 둬:\n" + json.dumps(previous, ensure_ascii=False)
    if feedback:
        text += f"\n\n대표님 요청(꼭 반영): {feedback}"
    return text


# ---------------------------------------------------------------------- 규칙으로 짜기(예비)
NUM_RE = re.compile(r"\d[\d,.]*\s*(?:%|퍼센트|L|ml|mL|리터|잔|컵|번|일|시간|분|초|개|가지|원|만원|kg|g|배|명|살|년|달|주)?")


def local(script: dict[str, Any], shape: str = "short", design: str = TH.DEFAULT_DESIGN) -> dict[str, Any]:
    """Claude 없이 규칙으로 짠 연출안(모션그래픽만)."""
    scenes = script.get("scenes") or []
    out: list[dict[str, Any]] = []
    items_so_far: list[str] = []
    prev_myth = ""
    last = ""
    for i, sc in enumerate(scenes):
        kind = sc.get("kind")
        show = sc.get("show", "")
        p: dict[str, Any] = {"visual": "motion", "motion": "keyword", "title": show, "items": [], "number": "",
                             "image_prompt": "", "camera": "zoom_in", "sfx": "whoosh", "drop": False, "why": "규칙"}
        if i == 0:
            p.update(title=script.get("hook") or show, sfx="boom")
        elif kind == "cta":
            p.update(motion="cta", sfx="none")
        elif kind == "item":
            items_so_far.append(plain(show)[:14])
            p.update(motion="checklist", title=plain(script.get("title", ""))[:18], items=list(items_so_far))
        elif kind == "myth":
            prev_myth = plain(show)
            p.update(motion="warning", title=show, number="흔한 오해", sfx="boom", drop=True)
        elif kind == "fact" and prev_myth:
            p.update(motion="compare", title="", items=[prev_myth[:14], plain(show)[:14]], sfx="ding")
        else:
            m = NUM_RE.search(plain(show))
            if m and m.group(0).strip() and last != "counter":
                p.update(motion="counter", number=m.group(0).strip(), title=show)
        last = p["motion"]
        out.append(p)
    hook = plain(script.get("hook") or "")
    return {"style": "규칙으로 짠 기본 연출", "music": "calm", "scenes": out,
            "thumbs": [{"design": TH.clean_design(design), "text": hook[:18], "tag": "", "big": "", "labels": [],
                        "card_scene": -1, "prompt": "", "layout": "center", "scene": 0, "why": "첫 장면"}],
            "pick": 0, "pick_why": "후보가 하나예요", "by": "규칙"}


# ---------------------------------------------------------------------- 다듬기
def normalize(d: dict[str, Any] | None, script: dict[str, Any], shape: str, max_images: int,
              has_images: bool, web: bool = False, thumb_design: str = TH.DEFAULT_DESIGN) -> dict[str, Any]:
    """연출안을 안전한 모양으로: 장면 수 맞추기, 그림 수 제한, 목록 이어 보이기, 썸네일 번호 확인."""
    base = local(script, shape, thumb_design)
    d = copy.deepcopy(d) if isinstance(d, dict) else {}
    scenes = list(d.get("scenes") or [])
    n = len(script.get("scenes") or [])
    fixed: list[dict[str, Any]] = []
    for i in range(n):
        p = scenes[i] if i < len(scenes) and isinstance(scenes[i], dict) else base["scenes"][i]
        p = dict(p)
        if p.get("visual") not in ("image", "motion"):
            p["visual"] = "motion"
        allowed = tuple(motion.TEMPLATES) + (WEB_TEMPLATES if web else ())
        if p.get("motion") not in allowed and p.get("motion") != "none":
            p["motion"] = "keyword"
        if p["visual"] == "motion" and p["motion"] == "none":
            p["motion"] = "keyword"
        if p["visual"] == "image" and not str(p.get("image_prompt") or "").strip():
            p["visual"] = "motion"
            p["motion"] = p["motion"] if p["motion"] != "none" else "keyword"
        wide = web and (p.get("motion") in WEB_TEMPLATES or p.get("motion") == "chat")   # 0.6.1: 카톡 말풍선·전화 화면은 길게
        p["items"] = [str(x)[:48 if wide else 24] for x in (p.get("items") or []) if str(x).strip()][:8 if wide else 6]
        p.setdefault("title", "")
        p.setdefault("number", "")
        p.setdefault("camera", "zoom_in")
        p.setdefault("sfx", "whoosh")
        p["drop"] = bool(p.get("drop"))
        fixed.append(p)
    if n and (script["scenes"][-1].get("kind") == "cta"):
        fixed[-1].update(visual="motion", motion="cta")
    imgs = [i for i, p in enumerate(fixed) if p["visual"] == "image"]
    for k, i in enumerate(imgs):
        if not has_images or k >= max_images:
            p = fixed[i]
            p["visual"] = "motion"
            if p["motion"] == "none":
                p["motion"] = "keyword"
    # 체크리스트·순서가 앞 장면에서 이어지면 앞 줄은 처음부터 보이게
    for i in range(1, n):
        a, b = fixed[i - 1], fixed[i]
        if a["motion"] == b["motion"] and b["motion"] in ("checklist", "steps"):
            ia, ib = a["items"], b["items"]
            if len(ib) > len(ia) and ib[:len(ia)] == ia:
                b["start"] = len(ia)
    thumbs = [t for t in (d.get("thumbs") or []) if isinstance(t, dict) and str(t.get("text") or "").strip()][:3]
    if not thumbs:
        thumbs = base["thumbs"]
    for t in thumbs:
        t["design"] = TH.clean_design(t.get("design"), TH.clean_design(thumb_design))
        t["layout"] = t.get("layout") if t.get("layout") in LAYOUTS else "center"
        sc_i = t.get("scene")
        t["scene"] = sc_i if isinstance(sc_i, int) and 0 <= sc_i < n else -1
        c_i = t.get("card_scene")
        t["card_scene"] = c_i if isinstance(c_i, int) and 0 <= c_i < n else -1
        t["text"] = str(t.get("text") or "")[:40]
        t["tag"] = plain(str(t.get("tag") or "")).strip()[:14]
        t["big"] = plain(str(t.get("big") or "")).strip()[:10]
        t["labels"] = [plain(str(x)).strip()[:12] for x in (t.get("labels") or []) if str(x or "").strip()][:2] \
            if isinstance(t.get("labels"), list) else []
        t["prompt"] = str(t.get("prompt") or "")[:1200]
        if not has_images and t["scene"] < 0:
            t["scene"] = 0
    pick = d.get("pick")
    music = d.get("music") if d.get("music") in sfx.MOODS else "calm"
    return {"style": str(d.get("style") or base["style"])[:300], "music": music, "scenes": fixed,
            "thumbs": thumbs, "pick": pick if isinstance(pick, int) and 0 <= pick < len(thumbs) else 0,
            "pick_why": str(d.get("pick_why") or "")[:300], "by": d.get("by") or "Claude"}


NO_BANDS = ("IMPORTANT: the photo must fill the entire frame from the very top edge to the very bottom edge. "
            "Do not add blurred copies, bars, frames or bands above or below the subject.")


def image_prompt(prompt: str, style: str, shape: str, thumb: bool = False, design: str = "") -> str:
    """제미니에 보낼 그림 설명(글자 없이, 자막 자리 비우기)."""
    if shape == "short":
        frame = ("Vertical 9:16 frame. One single continuous photograph that fills the whole frame edge to edge. "
                 "Keep the main subject around the middle; the upper and lower parts of the same scene should be "
                 "simple and uncluttered (plain wall, sky, floor, table), because captions sit there.")
    else:
        frame = ("Horizontal 16:9 frame. One single continuous photograph that fills the whole frame edge to edge. "
                 "Keep the main subject slightly right of center; keep the lower third simple.")
    frame += (" No borders, no frames, no letterbox bars, no blurred bands at the top or bottom, no split screen, "
              "no collage, no picture-in-picture.")
    if thumb and design in TH.PROMPT_HINT:
        frame = ("YouTube thumbnail background photo. " + TH.PROMPT_HINT[design]["short" if shape == "short" else "long"]
                 + " " + frame)
    elif thumb:
        frame = ("YouTube thumbnail background photo, one big clear subject, strong contrast, dramatic light. "
                 "Put the subject in the middle or lower half; the upper part of the same photo should be a plain, "
                 "uncluttered background (wall, sky) where big title text will be placed later. " + frame)
    return (f"{prompt.strip()}\nStyle: {style}.\n{frame}\n"
            "Absolutely no text, no letters, no numbers, no captions, no logos, no brand names, no watermark. "
            "No real celebrities. Natural, believable details.")
