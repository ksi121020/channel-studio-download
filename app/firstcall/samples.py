"""연결 없이 화면·음성을 시험하는 견본 대본. 근거가 필요한 숫자·제도는 넣지 않았다."""
from __future__ import annotations

from datetime import date


def checklist() -> dict:
    return {
        "title": "퀵사무실 고를 때 꼭 물어볼 3가지",
        "hook": "사무실 잘못 고르면 *첫 달*이 고생이에요",
        "format": "checklist",
        "scenes": [
            {"kind": "hook", "show": "사무실 잘못 고르면 *첫 달*이 고생이에요",
             "say": "퀵 처음 시작하실 때 사무실 잘못 고르면 첫 달부터 고생하세요. 딱 세 가지만 물어보세요.",
             "source": -1},
            {"kind": "item", "show": "*정산* 날짜와 방법",
             "say": "첫째, 정산을 언제, 어떻게 해 주는지 물어보세요. 바로 분명하게 답하는 곳이 좋아요.",
             "source": -1},
            {"kind": "item", "show": "*취소비·대기비* 기준",
             "say": "둘째, 취소비와 대기비 기준이 정해져 있는지 보세요. 사무실마다 달라서 시작 전에 확인하셔야 해요.",
             "source": -1},
            {"kind": "item", "show": "*사고* 났을 때 도와주는 범위",
             "say": "셋째, 사고가 나면 사무실이 어디까지 도와주는지 물어보세요. 보험 안내라도 해 주는지가 중요해요.",
             "source": -1},
            {"kind": "cta", "show": "물어보기만 해도 *고생 반*이 줄어요",
             "say": "이 세 가지만 물어봐도 고생이 반은 줄어요. 구독하시고 다음 편도 챙겨 보세요.",
             "source": -1},
        ],
        "description": "퀵 일을 처음 시작할 때 사무실에 꼭 물어볼 세 가지를 정리했어요.",
        "hashtags": ["#퀵서비스", "#퀵기사", "#신규기사"],
        "sources": [],
        "as_of": date.today().isoformat(),
        "risk": "low",
        "risk_reasons": [],
    }


def routine() -> dict:
    """판매원 채널(하루 루틴) 견본. 효능·살 빠짐·수입 이야기는 넣지 않았다."""
    return {
        "title": "아침 첫 잔, 저는 이렇게 챙겨요",
        "hook": "아침 *첫 잔*, 이렇게 챙겨요",
        "format": "checklist",
        "scenes": [
            {"kind": "hook", "show": "아침 *첫 잔*, 이렇게 챙겨요",
             "say": "아침마다 바빠서 챙기는 걸 자꾸 잊으시죠? 저는 세 가지만 정해 두고 해요.",
             "source": -1},
            {"kind": "item", "show": "일어나면 *물 한 컵*부터",
             "say": "첫째, 일어나자마자 물 한 컵을 먼저 준비해요. 컵을 전날 밤에 꺼내 두면 잊지 않아요.",
             "source": -1},
            {"kind": "item", "show": "*라벨*에 적힌 양만큼",
             "say": "둘째, 타는 양은 제품 라벨에 적힌 그대로 지켜요. 많이 넣는다고 좋은 게 아니에요.",
             "source": -1},
            {"kind": "item", "show": "매일 *같은 시간*에",
             "say": "셋째, 매일 같은 시간에 마셔요. 저는 출근 준비를 마치고 현관 앞에서 마셔요.",
             "source": -1},
            {"kind": "cta", "show": "오늘 밤, *컵부터* 꺼내 두세요",
             "say": "오늘 밤에 컵부터 꺼내 두세요. 팔로우하시면 점심 루틴도 보여 드릴게요.",
             "source": -1},
        ],
        "description": "아침에 잊지 않고 챙기는 세 가지 순서예요.",
        "hashtags": ["#아침루틴", "#매일세잔", "#생활루틴"],
        "sources": [],
        "as_of": date.today().isoformat(),
        "risk": "low",
        "risk_reasons": [],
    }


def myth() -> dict:
    """화면 배치 시험용(오해·사실 형식). 근거 표시 모양을 보기 위해 출처 칸을 채웠다."""
    return {
        "title": "운임, 오래 미루면 못 받을 수도 있어요",
        "hook": "받을 돈, *미루면* 못 받을 수도 있어요",
        "format": "myth",
        "scenes": [
            {"kind": "hook", "show": "받을 돈, *미루면* 못 받을 수도",
             "say": "받을 운임, 나중에 받아야지 하고 미루고 계세요? 그러다 못 받을 수도 있어요.",
             "source": -1},
            {"kind": "myth", "show": "언제 청구해도 *받을 수 있다*",
             "say": "받을 돈은 언제 달라고 해도 된다고 생각하시는 분이 많아요.",
             "source": -1},
            {"kind": "fact", "show": "청구할 수 있는 *기간*이 정해져 있어요",
             "say": "하지만 돈을 청구할 수 있는 기간은 법으로 정해져 있어요. 그래서 미루면 안 돼요.",
             "source": 0},
            {"kind": "myth", "show": "말로 한 약속이면 *충분하다*",
             "say": "말로 약속받았으니 괜찮다고 생각하시는 분도 많고요.",
             "source": -1},
            {"kind": "fact", "show": "*기록*이 있어야 받기 쉬워요",
             "say": "운행 기록과 문자, 통화 내역처럼 증거를 남겨 두셔야 나중에 받기 쉬워요.",
             "source": -1},
            {"kind": "cta", "show": "받을 돈은 *빨리, 기록하고*",
             "say": "받을 돈은 빨리, 기록해 두고 청구하세요. 구독하시면 받는 방법도 알려 드릴게요.",
             "source": -1},
        ],
        "description": "화면 시험용 견본입니다.",
        "hashtags": ["#미수금", "#퀵기사"],
        "sources": [{"publisher": "국가법령정보센터", "title": "민법·상법 소멸시효", "url": "https://www.law.go.kr"}],
        "as_of": date.today().isoformat(),
        "risk": "high",
        "risk_reasons": ["시효 기간은 거래 종류마다 달라 전문가 확인 필요"],
    }


def qa() -> dict:
    return {
        "title": "콜 잡기 전에 3초만 확인하세요",
        "hook": "콜 잡기 전에 *3초*만 보세요",
        "format": "qa",
        "scenes": [
            {"kind": "hook", "show": "콜 잡기 전에 *3초*만 보세요",
             "say": "콜 뜨자마자 누르시죠? 3초만 보고 누르면 손해가 확 줄어요.",
             "source": -1},
            {"kind": "point", "show": "*착지*가 어디인지",
             "say": "먼저 착지가 어디인지 보세요. 돌아오는 길에 콜이 없는 곳이면 실제로는 손해일 수 있어요.",
             "source": -1},
            {"kind": "point", "show": "*짐* 크기와 무게",
             "say": "다음은 짐이에요. 오토바이에 안 실리는 짐이면 현장에서 취소되고 시간만 버려요.",
             "source": -1},
            {"kind": "point", "show": "*대기* 시간이 있는지",
             "say": "마지막으로 상차 대기가 있는지 보세요. 대기가 길면 그 시간만큼 다른 콜을 놓쳐요.",
             "source": -1},
            {"kind": "cta", "show": "3초 확인이 *하루 매출*을 지켜요",
             "say": "이 3초가 하루 매출을 지켜요. 구독하시고 다음 꿀팁도 받아 가세요.",
             "source": -1},
        ],
        "description": "콜 잡기 전에 확인할 세 가지.",
        "hashtags": ["#퀵서비스", "#꿀팁"],
        "sources": [],
        "as_of": date.today().isoformat(),
        "risk": "low",
        "risk_reasons": [],
    }
