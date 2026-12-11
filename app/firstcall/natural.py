"""대본이 'AI가 쓴 것 같지 않게'(0.5.0).

1) 쓸 때: 사람이 말하듯 쓰는 규칙(RULES)을 대본 쓰는 지시에 붙인다.
2) 다 쓴 뒤: 흔한 AI 말투를 찾아(check) 걸린 줄만 다시 고쳐 쓰게 한다.
"""
from __future__ import annotations

import re
from typing import Any

RULES = """
[사람이 말하듯 쓰기 · 꼭 지킬 것]
- 친한 사람에게 실제로 말하듯 쓴다. 글이 아니라 '말'이다. 소리 내어 읽었을 때 어색하면 고친다.
- 한 문장은 짧게(되도록 25자 안팎). 숨 쉬는 자리에서 끊는다. 같은 끝맺음(~요, ~요, ~요)이 세 번 넘게 이어지지 않게 섞는다.
- 첫 1~2초 안에 귀가 쏠리는 말로 시작한다: 질문, 의외의 사실, 구체적인 숫자나 장면. 인사·자기소개로 시작하지 않는다.
- 세게, 궁금하게(대표님 방침): 첫 문장·제목·화면 첫 글자는 극단적인 대비, 반전, 의외의 숫자, 답을 바로 주지 않는
  질문으로 호기심을 확 끌어올린다(예: "다들 반대로 하고 있어요", "이거 모르면 그냥 날려요").
  대신 사실과 숫자는 지어내지 않고, 영상 안에서 그 궁금증을 반드시 풀어 준다(낚시로 끝나면 끝까지 안 본다).
- 뻔한 말은 쓰지 않는다: "오늘은 ~에 대해 알아보겠습니다", "여러분 안녕하세요", "결론적으로", "~하는 것이 중요합니다",
  "다양한", "효과적인", "도움이 되셨길 바랍니다", "그럼 시작해 볼까요", "이상으로", "첫째·둘째·셋째" 같은 나열.
- 추상적인 말 대신 구체적인 것: 실제 상황, 숫자, 사람들이 흔히 하는 말, 듣는 사람이 겪을 법한 장면.
- 가끔 사람 말버릇처럼 짧은 맞장구·되묻기("근데요,", "진짜로요.", "왜 그럴까요?")를 넣되 과하지 않게.
- 단정하기 어려운 건 솔직하게("이건 사람마다 달라요") 말한다. 과장하지 않는다.
""".strip()

TAG_RULE = """
- 목소리 감정 표시: 꼭 필요한 곳에만 대괄호 영어 태그를 쓴다(예: [laughs], [sighs], [whispers], [excited], [curious]).
  한 장면에 많아야 1개. 화면 글자(show)에는 절대 넣지 않는다.
""".strip()

# (정규식, 왜 어색한지)
CLICHES: list[tuple[str, str]] = [
    (r"알아보(겠|도록|자|아\s?보)", "'알아보겠습니다'류의 발표 말투"),
    (r"에\s?대해(서)?\s?(이야기|말씀|설명)", "'~에 대해 이야기하다'는 글 말투"),
    (r"여러분,?\s?안녕하세요", "인사로 시작"),
    (r"결론적으로|요약하자면|정리하자면|마무리하자면", "보고서 말투"),
    (r"것이\s?중요합니다|것이\s?좋습니다|할\s?수\s?있습니다\.?$", "교과서 말투(~하는 것이 중요합니다)"),
    (r"다양한|효과적(인|으로)|매우\s|굉장히\s중요", "뜻이 흐린 꾸밈말"),
    (r"도움이\s?되(셨|었)(길|으면)|시청해\s?주셔서", "끝인사 상투어"),
    (r"그럼\s?(바로\s?)?시작해\s?(볼까요|보겠습니다)", "시작 상투어"),
    (r"^(첫째|둘째|셋째|넷째)", "번호 나열"),
    (r"이상으로", "발표 끝맺음"),
    (r"~?라고\s?할\s?수\s?있(습니다|어요)", "돌려 말하기"),
    (r"(입니다|습니다)\.?$", "딱딱한 합쇼체(해요체로)"),
]
LONG = 48           # 한 문장이 이보다 길면 말하기 어렵다


def sentences(text: str) -> list[str]:
    t = re.sub(r"\[[^\[\]]{1,24}\]", "", str(text or ""))
    parts = re.split(r"(?<=[.!?…])\s+|\n+", t)
    return [p.strip() for p in parts if p.strip()]


def check_line(text: str) -> list[str]:
    """이 줄에서 어색한 곳(까닭)을 돌려준다."""
    why: list[str] = []
    for sent in sentences(text):
        for pat, reason in CLICHES:
            if re.search(pat, sent):
                why.append(reason)
        if len(sent) > LONG:
            why.append(f"문장이 너무 길어요({len(sent)}자)")
    return list(dict.fromkeys(why))


def check_script(script: dict[str, Any]) -> list[dict[str, Any]]:
    """장면마다 say(읽는 말)를 보고 걸린 곳을 모은다. [{"i": 장면번호, "say": ..., "why": [...]}]"""
    out = []
    scenes = script.get("scenes") or []
    endings: list[str] = []
    for i, sc in enumerate(scenes):
        say = str(sc.get("say") or "")
        why = check_line(say)
        sents = sentences(say)
        endings += [s[-2:] for s in sents]
        if why:
            out.append({"i": i, "say": say, "why": why})
    # 같은 끝맺음이 너무 많으면(단조로움) 전체 주의
    if endings:
        top = max(set(endings), key=endings.count)
        if len(endings) >= 6 and endings.count(top) / len(endings) > 0.7:
            out.append({"i": -1, "say": "", "why": [f"문장 끝이 거의 다 '{top}'로 끝나요(단조로워요)"]})
    return out


def score(script: dict[str, Any]) -> int:
    """100점 만점의 '사람 같음' 점수(걸린 곳이 많을수록 낮다)."""
    hits = check_script(script)
    n = sum(len(h["why"]) for h in hits)
    return max(0, 100 - n * 8)


def polish_prompt(script: dict[str, Any], hits: list[dict[str, Any]]) -> str:
    lines = []
    for h in hits:
        if h["i"] >= 0:
            lines.append(f"- 장면 {h['i']}: \"{h['say']}\" → {', '.join(h['why'])}")
        else:
            lines.append(f"- 전체: {', '.join(h['why'])}")
    return ("아래 대본에서 어색하다고 표시한 말(say)만 사람이 실제로 말하듯 고쳐 줘. 뜻과 사실, 숫자, 출처는 바꾸지 마.\n"
            "화면 글자(show)와 나머지 장면은 그대로 둬. 고친 대본 전체를 같은 형식(JSON)으로 돌려줘.\n\n"
            "어색한 곳:\n" + "\n".join(lines))
