"""법 검수: 올리면 안 되는 표현을 글자 규칙으로 걸러낸다.

보는 곳: 대본(제목, 첫 화면 문구, 장면의 말과 화면 글자, 설명, 해시태그), 유튜브 설명란,
다른 곳(인스타·틱톡·블로그)에 올릴 글.

- block   : 못 올려요. 고치기 전에는 검수 단계에 '좋아요'를 누를 수 없다.
- confirm : 근거나 회사 승인 문구가 있을 때만 쓸 수 있는 말. 대표님이 확인했다고 표시해야 넘어간다.

글자 규칙은 단어만 본다. 영상 전체가 주는 인상은 Claude 검수(review)가 따로 본다. 둘 다 통과해야 한다.
규칙의 단어 목록은 묶음 설정 화면에서 고칠 수 있고, 회사가 승인한 문구는 '승인 문구'에 넣으면 걸리지 않는다.
"""
from __future__ import annotations

import copy
import re
from typing import Any

BLOCK, CONFIRM = "block", "confirm"
LEVEL_KO = {BLOCK: "못 올려요", CONFIRM: "확인이 필요해요"}
MAX_WORDS, MAX_WORD_LEN, MAX_ALLOWED = 200, 40, 200

# 차량 번호판에 쓰는 글자(다른 글자는 번호판이 아니다: '30대 2026' 같은 말에 걸리지 않게)
_PLATE = "가나다라마거너더러머버서어저고노도로모보소오조구누두루무부수우주아바사자허하호배"

# ---------------------------------------------------------------------- 규칙
# 모든 묶음이 같이 쓰는 규칙: 개인 정보
COMMON_RULES: list[dict[str, Any]] = [
    {"id": "idnum", "name": "주민등록번호", "level": BLOCK, "words": [],
     "patterns": [r"(?<!\d)\d{6}\s?-\s?[1-4]\d{6}(?!\d)"],
     "why": "주민등록번호처럼 보이는 숫자가 있어요.", "fix": "지워 주세요."},
    {"id": "phone", "name": "전화번호", "level": CONFIRM, "words": [],
     "patterns": [r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)", r"(?<!\d)0\d{1,2}[-.\s]\d{3,4}[-.\s]\d{4}(?!\d)"],
     "why": "전화번호가 영상이나 글에 드러나요.", "fix": "남의 번호면 지우고, 공개해도 되는 번호일 때만 확인 표시를 해 주세요."},
    {"id": "plate", "name": "차량번호", "level": CONFIRM, "words": [],
     "patterns": [rf"(?<!\d)\d{{2,3}}\s?[{_PLATE}]\s?\d{{4}}(?!\d)"],
     "why": "차량번호처럼 보이는 글자가 있어요.", "fix": "실제 차량번호면 지워 주세요."},
]

# 건강식품 판매원 채널 규칙(식품 등의 표시·광고에 관한 법률 제8조, 방문판매법, 추천·보증 심사지침)
SELLER_RULES: list[dict[str, Any]] = [
    {"id": "disease", "name": "질병·치료처럼 들리는 말", "level": BLOCK,
     "words": ["치료", "완치", "치유", "낫는", "나았", "고친다", "예방된다", "예방해", "예방 효과",
               "감기 예방", "항암", "항염", "염증을 없", "염증 제거", "당뇨", "고혈압", "치매", "관절염", "아토피", "비염",
               "불면증", "우울증", "암 환자", "암 예방", "병원 안 가", "병원에 안 가"],
     "patterns": [],
     "why": "식품(건강기능식품 포함)이 질병을 예방하거나 치료하는 것처럼 알리면 안 돼요(식품표시광고법 제8조).",
     "fix": "질병 이름과 치료·예방 이야기를 빼고, 내가 챙기는 방법(루틴)만 말해 주세요."},
    {"id": "drug", "name": "의약품처럼 보이는 말", "level": BLOCK,
     "words": ["처방", "의약품", "치료제", "위고비", "삭센다", "마운자로", "GLP-1", "GLP1", "주사 대신",
               "부작용 없", "부작용이 없", "의학적으로 입증", "임상으로 입증"],
     "patterns": [r"(?<![가-힣])약\s?(?:보다|대신)", r"(?<![가-힣])약효"],
     "why": "식품을 의약품처럼 보이게 하면 안 돼요(식품표시광고법 제8조).",
     "fix": "약·처방·치료제와 견주는 말을 빼 주세요."},
    {"id": "weight", "name": "살 빠짐·몸 변화를 단정하는 말", "level": BLOCK,
     "words": ["살 빠", "살이 빠", "살을 빼", "살 빼", "감량", "요요", "붓기", "부기가 빠", "부기 빠", "디톡스", "해독", "독소",
               "체지방", "뱃살", "지방 분해", "지방 연소", "지방을 태", "다이어트 효과", "날씬해", "몸무게가 줄", "체중이 줄",
               "체중 감소", "사이즈가 줄"],
     "patterns": [r"\d+(?:\.\d+)?\s?(?:kg|KG|Kg|킬로|키로)"],
     "why": "살이 빠진다거나 몸이 바뀐다고 단정하는 말은 식품 광고에 쓸 수 없어요. 올해 단속에서 가장 많이 걸린 표현이에요.",
     "fix": "몸의 변화 이야기를 빼고, 언제 어떻게 챙기는지만 말해 주세요."},
    {"id": "income", "name": "수입·모집 약속", "level": BLOCK,
     "words": ["월천", "월 천만", "수익 인증", "수입 인증", "부업", "투잡", "누구나 쉽게", "누구나 할 수", "경제적 자유", "억대",
               "연봉", "수당", "직급", "사업 설명회", "사업설명회", "사업 기회", "사업 문의", "파트너 모집", "팀원 모집",
               "함께 일하실", "돈 버는", "돈을 벌", "돈 벌", "소득", "파이프라인", "불로소득", "자동 수익"],
     "patterns": [r"월\s?\d[\d,]*\s?(?:만|천|백)\s?원?", r"\d[\d,]*\s?만\s?원\s?(?:을\s?)?(?:벌|수익|수입|소득)"],
     "why": "수입을 약속하거나 판매원을 모으는 말은 방문판매법과 플랫폼 규정(유튜브 스팸·사기, 메타 광고)에 걸려요.",
     "fix": "수입과 사업 이야기는 영상에서 빼고, 문의가 오면 1:1에서 공정위 정보공개 자료와 함께 설명해 주세요."},
    {"id": "disparage", "name": "남을 깎아내리는 말", "level": BLOCK,
     "words": ["가짜", "짝퉁", "효과 없", "효과가 없", "다른 데는", "다른 제품은", "다른 회사", "싸구려"],
     "patterns": [r"(?<![가-힣])타사", r"사기(?:꾼|예요|입니다|야|\s?당|를\s?당|치는|\s?제품|\s?업체)"],
     "why": "다른 회사나 제품을 근거 없이 깎아내리면 비방 광고가 돼요.",
     "fix": "다른 곳과 견주지 말고 내 이야기만 해 주세요."},
    {"id": "persona", "name": "전문가인 척하는 말", "level": BLOCK,
     "words": ["의사입니다", "약사입니다", "전문의입니다", "한의사입니다", "간호사입니다", "의사예요", "약사예요",
               "의사로서", "약사로서"],
     "patterns": [r"(?:저는|제가|나는|전)\s?(?:현직\s?)?(?:의사|약사|한의사|간호사|전문의|영양사)"],
     "why": "의사·약사 같은 전문가가 추천하는 것처럼 보이게 하면 안 돼요. AI로 만든 가상 전문가도 금지예요.",
     "fix": "판매원으로서 내 이야기만 해 주세요."},
    {"id": "boast", "name": "근거가 필요한 자랑", "level": CONFIRM,
     "words": ["특허", "노벨", "국가대표", "선수들이", "선수가", "연예인", "의사 추천", "약사 추천",
               "의사가 추천", "약사가 추천", "전문가 추천", "임상", "논문", "연구 결과", "FDA", "식약처 인증", "인증받",
               "세계 최초", "유일한", "후기"],
     "patterns": [r"(?<!\d)1\s?위", r"수상(?![한하쩍])"],
     "why": "1위·특허·추천·후기 같은 말은 공식 근거가 있을 때만 쓸 수 있어요. 후기는 실제로 받은 것만 써요.",
     "fix": "근거 자료(회사 공식 자료, 공공기관 자료)를 확인한 뒤 확인 표시를 해 주세요. 없으면 빼 주세요."},
    {"id": "claims", "name": "기능을 말하는 표현(회사 승인 문구만)", "level": CONFIRM,
     "words": ["면역", "혈당", "혈압", "콜레스테롤", "항산화", "피로 회복", "피로 개선", "피로가 풀", "장 건강", "간 건강",
               "관절", "다이어트", "효능", "효과", "도움을 줄 수", "흡수율", "복용", "개선"],
     # '약'이 혼자 쓰였을 때만(계약·예약·약속은 아님, '약 30분'의 약도 아님)
     "patterns": [r"(?<![가-힣])약(?:을|이|은|도|처럼|같은|같이|입니다|이에요|이야)?(?![가-힣])(?!\s?\d)"],
     "why": "기능을 말하는 표현은 그 제품이 인정받은 문구(회사 승인 문구)일 때만 쓸 수 있어요.",
     "fix": "회사가 준 승인 문구와 같은지 확인하고, 같으면 묶음 설정의 '승인 문구'에 넣어 주세요. 다르면 빼 주세요."},
]

CUSTOM_RULE: dict[str, Any] = {
    "id": "custom", "name": "직접 넣은 금지 표현", "level": BLOCK, "words": [], "patterns": [],
    "why": "묶음 설정에서 직접 넣은 금지 표현이에요.", "fix": "빼거나 다른 말로 바꿔 주세요."}

_BY_ID = {r["id"]: r for r in COMMON_RULES + SELLER_RULES + [CUSTOM_RULE]}


def default_rules(template: str) -> list[dict[str, Any]]:
    """틀에 따른 기본 규칙(화면에서 고칠 수 있는 모양: id, name, level, words)."""
    rules = list(COMMON_RULES)
    if template == "seller":
        rules += SELLER_RULES
    rules.append(CUSTOM_RULE)
    return [{"id": r["id"], "name": r["name"], "level": r["level"], "words": list(r["words"])} for r in rules]


# 건강기능식품 광고에 꼭 넣는 문구라서 처음부터 승인 문구에 넣어 둔다
NOT_MEDICINE = "질병의 예방 및 치료를 위한 의약품이 아닙니다"


def default_settings(template: str) -> dict[str, Any]:
    return {"rules": default_rules(template), "allowed": [NOT_MEDICINE] if template == "seller" else []}


def _words(items: Any, limit: int) -> list[str]:
    if isinstance(items, str):
        items = re.split(r"[\n,]", items)
    out: list[str] = []
    for x in items if isinstance(items, list) else []:
        x = re.sub(r"\s+", " ", str(x)).strip()[:MAX_WORD_LEN]
        if len(x) >= 2 and x not in out:        # 한 글자짜리는 아무 데나 걸려서 받지 않는다
            out.append(x)
    return out[:limit]


def clean_settings(value: Any, template: str) -> dict[str, Any]:
    """화면에서 온 값을 안전한 모양으로. 기본 규칙의 이름과 처리는 바꿀 수 없고 단어 목록만 바뀐다."""
    value = value if isinstance(value, dict) else {}
    given = {str(r.get("id")): r for r in value.get("rules") or [] if isinstance(r, dict)}
    rules = []
    for base in default_rules(template):
        cur = given.get(base["id"])
        words = _words(cur.get("words"), MAX_WORDS) if cur is not None and "words" in cur else base["words"]
        rules.append({**base, "words": words})
    allowed = _words(value.get("allowed"), MAX_ALLOWED) if "allowed" in value else default_settings(template)["allowed"]
    return {"rules": rules, "allowed": allowed}


# ---------------------------------------------------------------------- 찾기
def _word_re(word: str) -> "re.Pattern[str]":
    """단어 사이 띄어쓰기는 있어도 없어도 걸리게(살 빠 → 살빠, 살 빠, 살  빠)."""
    parts = [re.escape(p) for p in word.split(" ") if p]
    return re.compile(r"\s*".join(parts), re.IGNORECASE)


def _mask(text: str, allowed: list[str]) -> str:
    """승인 문구가 있는 자리는 같은 길이의 빈칸으로 가려서 규칙에 걸리지 않게 한다."""
    for phrase in sorted(allowed, key=len, reverse=True):
        text = _word_re(phrase).sub(lambda m: "　" * len(m.group(0)), text)
    return text


def _excerpt(text: str, start: int, end: int, pad: int = 14) -> str:
    a, b = max(0, start - pad), min(len(text), end + pad)
    return ("…" if a > 0 else "") + text[a:b].replace("\n", " ") + ("…" if b < len(text) else "")


# 0.6.3: 법 검수는 뺐다(2026-12-07 대표님: "법 검수는 하지 마, 기능 빼"). 대본·자막 고치기·마무리 검사·다른 곳에 올리기
# 어디에서도 걸린 표현을 찾지 않고 막지 않는다. 규칙 목록은 남겨 두었다(다시 켜려면 REVIEW_ON = True).
REVIEW_ON = False


def scan(parts: list[tuple[str, str]], settings: dict[str, Any] | None) -> list[dict[str, Any]]:
    """parts: [(어디, 글)]. 걸린 곳 목록을 돌려준다(같은 곳의 같은 단어는 한 번만). 법 검수를 끈 동안은 늘 빈 목록."""
    if not REVIEW_ON:
        return []
    settings = settings or {}
    allowed = [a for a in settings.get("allowed") or [] if isinstance(a, str) and a.strip()]
    hits: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for rule in settings.get("rules") or []:
        base = _BY_ID.get(rule.get("id"), CUSTOM_RULE)
        finders = [_word_re(w) for w in rule.get("words") or [] if isinstance(w, str) and w.strip()]
        finders += [re.compile(p) for p in base.get("patterns") or []]
        if not finders:
            continue
        for where, raw in parts:
            text = str(raw or "").replace("*", "")       # 대본의 *강조* 표시는 빼고 본다
            masked = _mask(text, allowed)
            for f in finders:
                for m in f.finditer(masked):
                    word = text[m.start():m.end()].strip()
                    key = (rule["id"], where, word)
                    if not word or key in seen:
                        continue
                    seen.add(key)
                    hits.append({"rule": rule["id"], "name": rule.get("name", base["name"]),
                                 "level": base["level"], "word": word, "where": where,
                                 "excerpt": _excerpt(text, m.start(), m.end()),
                                 "why": base["why"], "fix": base["fix"]})
    return hits


def script_parts(script: dict[str, Any] | None) -> list[tuple[str, str]]:
    sc = script or {}
    parts = [("제목", sc.get("title", "")), ("첫 화면 문구", sc.get("hook", ""))]
    for i, s in enumerate(sc.get("scenes") or []):
        parts.append((f"{i + 1}번 장면의 말", s.get("say", "")))
        parts.append((f"{i + 1}번 장면의 화면 글자", s.get("show", "")))
    parts.append(("설명", sc.get("description", "")))
    parts.append(("해시태그", " ".join(str(h) for h in sc.get("hashtags") or [])))
    return [(w, t) for w, t in parts if str(t or "").strip()]


def scan_script(script: dict[str, Any] | None, settings: dict[str, Any] | None,
                extra: list[tuple[str, str]] | None = None) -> list[dict[str, Any]]:
    return scan(script_parts(script) + [(w, t) for w, t in (extra or []) if str(t or "").strip()], settings)


def blocked(hits: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if not REVIEW_ON:                     # 예전에 저장해 둔 걸린 표현이 있어도 막지 않는다
        return []
    return [h for h in hits or [] if h.get("level") == BLOCK]


def to_confirm(hits: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if not REVIEW_ON:
        return []
    return [h for h in hits or [] if h.get("level") == CONFIRM]


def brief(hits: list[dict[str, Any]], limit: int = 4) -> str:
    """'살이 빠져요'(3번 장면의 말) 식으로 짧게."""
    out = [f"'{h['word']}'({h['where']})" for h in hits[:limit]]
    return ", ".join(out) + (f" 외 {len(hits) - limit}곳" if len(hits) > limit else "")


def rewrite_requests(hits: list[dict[str, Any]]) -> list[str]:
    """대본을 다시 쓰게 할 때 Claude에게 넘길 고칠 점."""
    return [f"{h['where']}에 쓰면 안 되는 표현 '{h['word']}'({h['name']})이 있어요. {h['fix']}" for h in hits[:8]]


# ---------------------------------------------------------------------- 판매원·광고·AI 음성 표시
def default_disclosure(template: str, channel: str = "") -> dict[str, Any]:
    if template == "seller":
        return {"on": True, "required": True, "label": "광고 · 피엠인터내셔널 판매원", "ai_on": True,
                "ai_label": "AI 음성",
                "line": "피엠인터내셔널 팀파트너(판매원)가 직접 만든 광고예요. 목소리는 AI 음성이에요.",
                "comment": "이 채널은 피엠인터내셔널 팀파트너(판매원)가 운영해요. 영상은 광고이고, 목소리는 AI 음성이에요. "
                           "본 제품은 " + NOT_MEDICINE + "."}
    return {"on": False, "required": False, "label": "", "ai_on": False, "ai_label": "AI 음성", "line": "",
            "comment": ""}


def clean_disclosure(value: Any, template: str, current: dict[str, Any] | None = None) -> dict[str, Any]:
    base = {**default_disclosure(template), **(current or {})}
    value = value if isinstance(value, dict) else {}
    out = dict(base)
    for key, limit in (("label", 30), ("ai_label", 12), ("line", 200), ("comment", 400)):
        if key in value:
            out[key] = re.sub(r"\s+", " ", str(value[key] or "")).strip()[:limit]
    for key in ("on", "ai_on"):
        if key in value:
            out[key] = bool(value[key])
    out["required"] = bool(default_disclosure(template)["required"])
    if out["required"]:
        out["on"] = True
    return out


def disclosure_problem(d: dict[str, Any] | None) -> str:
    """표시를 넣을 수 없는 상태면 까닭을 돌려준다. 괜찮으면 빈 글."""
    d = d or {}
    if d.get("required") and not (d.get("label") or "").strip():
        return "판매원 표시 문구가 비어 있어요. 묶음 설정에서 적어 주세요."
    if d.get("required") and not (d.get("line") or "").strip():
        return "설명란에 넣을 판매원 표시 문장이 비어 있어요. 묶음 설정에서 적어 주세요."
    if d.get("on") and not ((d.get("label") or "").strip() or (d.get("ai_on") and (d.get("ai_label") or "").strip())):
        return "표시를 켰는데 문구가 비어 있어요. 묶음 설정에서 적어 주세요."
    return ""


AI_MARK = "AI 영상입니다"     # 모든 영상 맨 밑에 작게(2026-12-06 대표님 결정)


def screen_text(d: dict[str, Any] | None) -> str:
    """영상 위쪽에 처음부터 끝까지 보이는 판매원·광고 표시 글(없으면 빈 글).

    2026-12-06: AI 표시는 여기서 빼고 영상 맨 밑의 작은 'AI 영상입니다'(AI_MARK)로 따로 넣는다.
    판매원·광고 표시는 추천·보증 심사지침대로 영상 처음부터 끝까지 잘 보이게 그대로 둔다."""
    d = d or {}
    if not d.get("on"):
        return ""
    return str(d.get("label") or "").strip()


def text_line(d: dict[str, Any] | None) -> str:
    """설명란·캡션·블로그 글 맨 앞에 넣는 표시 문장(없으면 빈 글)."""
    d = d or {}
    if not d.get("on"):
        return ""
    return str(d.get("line") or "").strip() or screen_text(d)


def with_line(text: str, d: dict[str, Any] | None) -> str:
    """글 맨 앞에 표시 문장을 붙인다(이미 붙어 있으면 그대로)."""
    line = text_line(d)
    text = str(text or "").strip()
    if not line or text.startswith(line):
        return text
    return line + ("\n\n" + text if text else "")
