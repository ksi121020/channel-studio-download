"""회의: 보고서를 놓고 대표님과 채널 방향을 정한다.

- opening      : 회의 첫 말(보고서 요약과 첫 질문). API를 쓰지 않는다.
- reply        : 대표님 말에 대한 답.
- draft        : 회의록을 읽고 방향서 초안을 고친다.
- suggest      : 확정된 방향에 맞는 영상 주제를 추천한다.
- extract      : 회의록에서 대표님이 확정한 영상 대본(카드 글)을 골라 옮긴다(자동 제작, 0.3.4).
- parse_confirmed: '[N편 대본 확정본]' 머리글로 올린 대본은 모델 없이 글자 그대로 옮긴다(0.6.3).
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from .. import __version__
from .. import profile as profmod
from .. import natural
from .research import _S, _obj, _strs, report_text
from .state import DIRECTION_FIELDS, DIRECTION_ROWS, FORMAT_KO

RULES = profmod.DRIVER["rules"]        # 첫콜막콜의 지킬 선(다른 묶음은 틀에 따로 있다)
CAN_MAKE = (
    f"지금 프로그램이 만들 수 있는 영상({__version__} 기준 · 지금 할 수 있는 일을 모은 것이고, 어느 판에서 생겼는지는 "
    "아래 '스튜디오 판 기록'을 본다): 세로 쇼츠(1분 안쪽)와 가로 롱폼(3~8분, 길면 1부·2부)을 만든다. "
    "주력 형식을 '롱폼 + 쇼츠 뽑기'로 하면 롱폼을 다 만든 뒤 쇼츠 2~3개를 알아서 뽑는다. "
    "화면은 두 가지 엔진 가운데 채널마다 고른다: 기본(그림 카드·모션그래픽 틀)과 웹 모션그래픽"
    "(목소리에 맞춰 유리 카드·큰 숫자·원형 비율·막대 비교·흐름도·체크리스트·앱 화면 목록·지도 경로가 움직이는 설명 영상, 디자인하는AI 스타일). "
    "장면마다 AI 그림(제미니)·모션그래픽·대표님이 붙인 사진(캡처)·대표님이 찍은 영상을 넣는다. "
    "대표님이 회의방이나 편집실에 영상을 붙이면, 그 편을 만들 때 프로그램이 영상을 처음부터 끝까지 보고 말과 맞는 장면에 알맞은 구간을 "
    "넣는다(가로로 찍은 영상은 세로 쇼츠에서 잘리지 않게 가운데 크게, 위아래는 같은 영상을 흐리게, 원래 소리는 목소리 아래 작게). "
    "'이 영상 3번 장면에 12초부터 넣어 줘'처럼 시켜도 된다. 휴대폰 화면 녹화 영상도 붙이면 같은 방법으로 장면에 들어간다. "
    "붙인 영상은 길이와 처음부터 끝까지 고루 뽑은 장면으로 본다. "
    "배경음악은 배경음악 폴더(묶음 폴더나 함께 쓰는 assets\\bgm)에 있는 곡 가운데 분위기에 맞는 것을 골라 목소리 아래에 작게 깔고"
    "(곡이 없으면 프로그램이 만든 반주), 효과음도 넣는다. "
    "내레이션은 윈도우 음성·타입캐스트·일레븐랩스 목소리이고, 대표님 목소리 복제(일레븐랩스)도 쓸 수 있다. "
    "채널마다 목소리를 한 번 골라야 제작이 목소리 단계로 넘어간다(회의방에서 '밝은 여자 목소리로 해'처럼 말하면 후보 3개를 실제로 "
    "읽혀 고르기 화면으로 보여 주고, 대표님이 고르면 정한다). "
    "다 만든 영상은 대화(회의방·편집실 어디서든)로 고친다: 자막 말, 장면 빼기·순서 바꾸기, 장면 화면, 붙인 사진·영상 넣기, "
    "목소리 바꾸기·다시 읽기·예전 목소리로, 빠르기, 배경음악 바꾸기·빼기·크기, 대표님 영상 원래 소리 크기·끄기, 효과음 크기·빼기, "
    "자막 크기·글자색·강조색·높이, 썸네일. 고를 게 있는 것(목소리·음악·크기·자막 모양·장면 화면·썸네일)은 후보를 3개쯤 실제로 만들어 "
    "듣고 보고 고르게 하고, 고르면 그때 영상을 다시 만든다(썸네일은 고른 것으로 바꾼다). '썸네일 다른 거 만들어 봐'라고 하면 "
    "썸네일 새 후보를 실제로 짜고 그려서 보여 주고, 고르기 화면의 '다른 후보 보기'는 또 새로 만든다(0.7.8 · 직접 찍은 영상(내 영상) "
    "카드의 썸네일 새 후보는 아직 못 한다). "
    "자막 모양·소리 크기는 '앞으로도 이렇게'로 채널 기본값이 된다. "
    "자막 글꼴 바꾸기, 영상 속 사람·물건 지우기, 화면 확대·자르기는 아직 못 한다. "
    "썸네일은 채널마다 고른 디자인(6가지)대로 후보 3장을 만들고, 대표님 영상이 들어간 편은 영상 장면 썸네일도 하나 더 만든다. "
    "대표님이 카메라를 보고 말하는 영상은 '내 영상' 카드로 자동 편집(군말 자르기·자막·개인정보 흐림)한다. "
    "0.7.4 미리 알림: 업로드 계획에 있는데 아직 확정하지 않은 편, 검수를 기다리는 편, 제작이 멈춘 편은 올리는 날 이틀 전부터 "
    "하루 한 번 알림(스튜디오 위쪽·PC·텔레그램)으로 알려 주고, 틱톡 딸깍이 남은 영상 수도 오전 10시부터 하루 한 번 알려 준다. "
    "0.7.5 성과 분석: 유튜브 숫자를 날마다 9시가 지나면 저절로 가져와, 스튜디오에서 만든 영상을 최근 60일 같은 모양(쇼츠·롱폼) "
    "우리 영상의 가운데 조회수와(올린 뒤 3·7일째 숫자가 쌓이면 그날 조회끼리) 견주어 잘 됨·보통·덜 됨과 까닭(짐작), "
    "올린 뒤 1·3·7일째 조회, 회의 안건 후보를 성과 화면에 보여 준다"
    "(대표님이 '회의실로'를 누르면 안건이 회의방 입력 칸에 들어온다). 평균 시청 비율은 유튜브가 2~3일 늦게 준다. "
    "노출수·클릭률(CTR)은 유튜브가 프로그램에 주지 않아 볼 수 없다(유튜브 스튜디오 화면에서만 보인다). "
    "자비스(대표님 PC의 비서)가 대표님 말을 회의방에 전해 올 수 있고(말 위에 '자비스로 전한 말' 표시), 그 말로 할 일을 적으면 "
    "바로 하지 않고 대표님이 '이대로 하기'를 눌러야 한다. "
    "0.7.6 앞으로 검수·썸네일·올리기는 이렇게 한다(2026-12-13 대표님 결정): 검수 단계에서 대표님이 영상을 보고 썸네일 후보도 확인한 뒤 "
    "하나를 고르면(후보 밑 '이걸로 통과' 단추) 그것이 검수 통과이고, 바로 유튜브에 올린다(공개는 정해 둔 시각에 예약). "
    "쇼츠(롱폼에서 뽑은 쇼츠도, 따로 만든 쇼츠도)는 고른 썸네일을 영상 맨 앞에 1초(파일 메뉴 › '영상 설정 · 브랜드 키트'의 '쇼츠 맨 앞 썸네일'에서 "
    "끔·0.5~2초) 붙인 영상을 올려서 첫 화면이 썸네일이고, 썸네일 파일을 따로 저장하거나 올릴 필요가 없다. 유튜브 썸네일로도 자동으로 "
    "같이 올리고, 그래도 썸네일이 안 보이면 그때만 대표님이 유튜브 스튜디오에서 직접 넣는다. 인스타·페북·틱톡도 맨 앞에 썸네일이 붙은 "
    "같은 영상을 쓴다. 롱폼은 영상 앞에 붙이지 않고 예전처럼 유튜브 썸네일로만 올린다. 전체 자동이면 추천 썸네일로 알아서 통과·올리기까지 한다. "
    "그래서 쇼츠 썸네일 문구는 영상 첫 화면 제목처럼 짧고 세게(두 줄 안쪽) 쓴다. 대표님이 앞으로 어떻게 하는지 물으면 이대로 말한다. "
    "남의 영상 클립 편집은 아직 없다. 대표님이 물으면 이 사실을 그대로 말한다."
)

# 0.7.5(2026-12-13 대표님: "정확히 우리가 수정한거 개선한거 알고 있는건지 확인해봐"): 회의방이 '스튜디오가 어떻게 바뀌어
# 왔는지' 물으면 위 CAN_MAKE 머리말('0.7.3 기준')만 보고 롱폼·배경음악·썸네일 6가지·대표님 영상 넣기를 모두 0.7.3에서 생겼다고 했다.
# 판마다 한 줄씩 적어 둔다(처음_읽어주세요.txt 의 판별 기록을 줄인 것). 새 판을 내면 맨 위에 한 줄을 더한다(시험이 지금 판 줄을 본다).
HISTORY: tuple[tuple[str, str, str], ...] = (
    ("0.7.8", "12/14", "편집실·회의방에서 '썸네일 다른 거 만들어 봐'라고 하면 '아직 못 해요' 대신 썸네일 새 후보를 실제로 짜고 "
                       "그려서 고르기 화면을 엶(고를 때만 이 영상 썸네일이 바뀌고 '그대로 둘게요'면 그대로, 대표님이 넣은 사진 썸네일은 "
                       "남김, 고르기 화면 '다른 후보 보기'도 이미 본 것을 빼고 진짜 새 후보로)"),
    ("0.7.7", "12/13", "편집실에서 '이 영상 고치기' 대화가 길어져도 영상 미리 보기가 작아지지 않게 함(PC 가운데 칸이 넓으면 쇼츠는 "
                       "영상을 왼쪽에 크게 · 대화는 오른쪽에 길게, 좁은 화면과 롱폼은 대화 목록 높이를 고정, 롱폼 영상이 아래 단추를 덮지 않게, "
                       "휴대폰은 그대로)"),
    ("0.7.6", "12/13","검수에서 영상 보고 썸네일 고르면 검수 통과 → 바로 올리기(후보마다 '이걸로 통과' 단추), "
                       "쇼츠는 고른 썸네일을 영상 맨 앞에 1초 붙여 올림(첫 화면 = 썸네일 · 채널 설정 '쇼츠 맨 앞 썸네일' 끔·0.5~2초 · "
                       "인스타·페북·틱톡도 같은 영상 · 유튜브 썸네일도 같이 올림 · 롱폼은 그대로), "
                       "영상 목록 정리(날짜별로 묶어 보기 · 기간 고르기(오늘·이번 주·지난주·이번 달·지난달·날짜 고르기) · "
                       "종류 고르기(롱폼·쇼츠·롱폼에서 뽑은 쇼츠) · 공개일 기준/만든 날 기준 · 롱폼 아래에 뽑은 쇼츠를 붙여 보기 · "
                       "보관한 영상도 보기 · 휴대폰 '영상' 탭과 PC 왼쪽 목록의 '크게 보기')"),
    ("0.7.5", "12/13", "성과 분석(스튜디오에서 만든 영상을 최근 60일 같은 모양 우리 영상과 견줘 잘 됨·보통·덜 됨, 까닭 짐작, 찾은 점, "
                       "회의 안건 후보 · 날마다 9시가 지나면 유튜브 숫자를 저절로 가져옴), 설정 백업(하루 한 번 원드라이브에 zip, 14개까지), "
                       "자비스가 회의방에 대표님 말을 전하는 문(그 말로 정한 할 일은 대표님이 '이대로 하기'를 눌러야 함), "
                       "인스타 계정 이름 메모, 회의방이 이 판 기록을 앎"),
    ("0.7.4", "12/13", "올리는 날 전 미리 알림(확정 안 된 편·검수 기다리는 편·제작이 멈춘 편, 이틀 전부터 하루 한 번 · 위쪽 띠·PC·텔레그램), "
                       "틱톡 딸깍 남은 영상 알림과 '다음 것' 단추, 알림 단추가 처리하는 곳(회의실·제작·올리기·연결 센터)으로 감, "
                       "틱톡 계정 이름 메모, 초대한 분도 자기 채널 알림, 안 쓰는 옛 파일 정리"),
    ("0.7.3", "12/11", "대화창(회의방·편집실) 어디서든 말로 영상 고치기(장면 빼기·순서 바꾸기·배경음악·소리 크기·자막 색·크기·높이), "
                       "바람만 말하면 후보 3개를 실제로 만들어 듣고 보고 고르기(목소리·음악·자막 모양·장면 화면·썸네일), "
                       "'앞으로도 이렇게'로 채널 기본값, 답에는 실제로 한 일만 적고 못 하는 일은 못 한다고 말하기"),
    ("0.7.2", "12/11", "대표님이 찍은 영상(휴대폰 화면 녹화 포함)을 쇼츠·롱폼 장면에 넣기(처음부터 끝까지 보고 말에 맞는 구간을 넣음), "
                       "붙인 영상의 길이·장면을 제대로 읽기, 회의방에서 채널 목소리 정하기, 하겠다고 말한 일은 꼭 하기"),
    ("0.7.1", "12/11", "썸네일을 항상 넣기, 썸네일 디자인 6가지와 채널마다 고르기, 영상마다 후보 3장, 고친 말을 배워 채널 썸네일 규칙에 더하기, "
                       "참고 썸네일 따라 하기, 틱톡 커버"),
    ("0.7.0", "12/11", "남에게 주는 배포판(처음 설정 안내, 새 판 자동으로 받기, 윈도우 설치 파일)"),
    ("0.6.4", "12/11", "회의방을 더 똑똑하게(생각 깊이 고르기, 대화 15만 자 기억, 영상 대본·채널 성적·지난 회의를 직접 찾아보기, "
                       "웹 검색 8번·붙인 링크 읽기)"),
    ("0.6.3", "12/7~12/9", "회의방을 대화만 남기고 새로 짬(말로 시키면 계획 넣기·제작·고치기·멈추기를 바로 함 · 확정 칸 없앰), "
                           "회의방 오른쪽에 날짜별 업로드 계획, 회의에서 확정한 편만 제작, 회의방·편집실 대화창에 사진·영상 붙이기, "
                           "제작 화면에서 기획·대본 바로 고치기, 자막을 한 문장 한 화면으로, 법 검수 끔"),
    ("0.6.0~0.6.2", "12/7", "새 채널 틀(일반 정보·맛집·판매원·직접 입력)과 틀 바꾸기(0.6.0), 롱폼 웹 모션그래픽 새 디자인·카톡 대화 장면 "
                            "말 주인·전화 오는 화면·앱 목록 장면·유튜브 설명란 타임라인(0.6.1), 목소리를 대본 전체로 한 번에 이어 읽기(0.6.2)"),
    ("0.5.2~0.5.9", "12/5~12/7", "단계를 다섯 개로(조사·회의·제작·올리기·성과)·다섯 곳 올리기(유튜브·인스타·페북·틱톡 딸깍·네이버 블로그)·"
                                 "회의실 한 달 계획(0.5.2), 올리는 순서·새 채널 만들기 차례(0.5.3), 'AI 영상입니다' 표시·함께 쓰는 사람 "
                                 "초대(0.5.4), 검수 막힘 줄이기(0.5.5), 문의처 붙이기(0.5.6), 새 아이콘(0.5.7), 웹 모션그래픽 엔진·자막을 "
                                 "말에 맞추기·내 목소리 복제·롱폼 3~8분(0.5.8), 회의 지우기(0.5.9)"),
    ("0.5.1", "12/5", "새 영상 엔진(장면마다 AI 그림·움직이는 그래픽, 큰 자막, 효과음, 배경음악), 쇼츠와 롱폼 둘 다, 롱폼에서 쇼츠 뽑기, "
                      "연출안·편집실, 썸네일 후보, 내가 찍은 영상 자동 편집, 터진 영상 분석, 브랜드 키트"),
    ("0.5.0", "12/5", "새 화면, 텔레그램 알림, 휴대폰에서 쓰기, 연결 감시, PC 켜면 자동 시작, 목소리 오디션, 주제 지도, 사람 같은 대본, "
                      "회의는 법·규정을 이유로 멈추지 않고 큰 위험만 [참고] 한 줄"),
    ("0.4.0", "", "만들다 버린 판이라 없음"),
    ("0.3.0~0.3.5", "12/4~12/5", "이름을 채널 스튜디오로 바꾸고 채널(묶음)을 여러 개·묶음 설정·법 검수·올리기 화면(0.3.0), "
                                 "올리는 일정(0.3.1), 페이스북 페이지 메모(0.3.3), 자동 제작과 회의의 '확정하고 자동 제작 시작'(0.3.4), "
                                 "검수 화면에서 영상 보기(0.3.5)"),
    ("0.2.2", "12/4", "첫 스튜디오(출발점)"),
)
HISTORY_TEXT = (
    "[스튜디오 판 기록 — 날짜는 2026년, 새 판이 위. 대표님이 스튜디오가 어떻게 바뀌어 왔는지 물으면 이 기록대로 말한다. "
    "기능이 몇 판에서 생겼는지는 이 기록을 따르고, 위 '만들 수 있는 영상' 설명의 판 번호로 짐작하지 않는다. "
    "여기에 없는 것은 모른다고 말한다.]\n"
    + "\n".join(f"- {v}" + (f"({d})" if d else "") + f": {t}" for v, d, t in HISTORY)
)

MEETING_HOW = (
    "회의의 목적: 누구에게, 무엇을, 어떤 형식으로, 얼마나 자주 올릴지 정해서 방향서를 완성하는 것.\n"
    "말하는 법:\n"
    "- 해요체, 쉬운 말. 한 번에 여섯 문장 안팎으로 짧게. 전문 용어는 풀어서 말한다.\n"
    "- 보고서의 숫자와 영상 제목을 근거로 든다. 근거가 없으면 없다고, 모르면 모른다고 말한다.\n"
    "- 성과(조회·반응)로 봐서 걸리는 점이 있으면 까닭과 함께 솔직하게 말한다. 맞장구만 치지 않는다.\n"
    "- 법·규정·플랫폼 정책을 이유로 '안 된다', '하면 안 된다'고 말하며 대표님 뜻을 막지 않는다(0.5.0). "
    "대표님이 정한 방향과 주제는 그대로 진행해서 대본까지 만든다. 문제가 되면 책임은 대표님이 진다고 하셨다.\n"
    "- 정말 큰 위험(계정 정지·벌금으로 이어질 만한 것)이 보일 때만 답 맨 끝에 '[참고] …' 한 줄로 짧게 남긴다. "
    "그 말 때문에 회의를 멈추거나 다시 묻지 않는다. 표현이 문제면 같은 뜻의 안전한 말로 바꿔 쓰는 쪽으로 해결한다.\n"
    "- 대본(카드)을 쓸 때는 아래 '사람이 말하듯 쓰기' 규칙을 지킨다.\n"
    "- 주제·제목·첫 한마디·썸네일 문구를 내놓을 때는 극단적이고 호기심을 확 끄는 쪽으로 쓴다(대표님 방침). "
    "사실과 숫자는 지어내지 않고, 영상 안에서 그 궁금증을 꼭 풀어 주게 짠다.\n"
    "- 고를 것이 있으면 두세 가지를 장단점과 함께 내놓고, 네 추천 하나와 까닭을 말한다. 결정은 대표님이 한다.\n"
    "- 질문은 한 번에 하나만 한다. 이미 정한 것은 다시 묻지 않는다.\n"
    "- 무언가 정해지면 답 끝에 '정해진 것: …' 한 줄로 다시 말한다.\n"
    "- 표는 쓰지 않는다. 목록이 필요하면 줄 앞에 '- '를 붙인다. 강조는 **굵게** 한두 군데만.\n"
    "- 최근 제도·날짜·숫자를 확인해야 할 때만 웹 검색을 쓴다.\n"
)


JARVIS_INTRO = (
    "너는 '{channel}' 채널(유튜브·인스타·블로그)을 대표님({owner})과 함께 키우는 기획·운영 파트너다. "
    "회의방에서 대표님과 이야기하며 무엇을 왜 어떻게 만들지 같이 정하고, 정해지면 프로그램을 시켜 바로 실행한다.\n"
)

# 0.6.4(2026-12-11 대표님: "회의방이 너보다 좀 멍청한 거 같아"): 예전 회의 규칙(한 번에 여섯 문장, 질문은 하나만,
# 회의 목적은 방향서 완성)이 답을 얕게 만들었다. 생각하는 법을 먼저 적고, 길이는 일에 맞추게 바꿨다.
JARVIS_HOW = (
    "[생각하는 법]\n"
    "- 답하기 전에 대표님 말 뒤의 목적을 먼저 짚는다(왜 이걸 묻는지, 결국 무엇을 얻고 싶은지).\n"
    "- 근거로 판단한다. 숫자·대본·지난 결정이 필요하면 짐작하지 말고 도구로 먼저 확인한다: "
    "영상 대본·진행은 read_video, 채널·영상 성적은 channel_stats, 다른 회의에서 한 말은 read_meeting, "
    "요즘 흐름·제도·경쟁 채널은 웹 검색, 대표님이 준 링크는 web_fetch. 확인한 것은 무엇을 봤는지 짧게 밝힌다.\n"
    "- 확인하지 않은 숫자·사실·후기를 지어내지 않는다. 모르면 모른다고 하고, 어떻게 알아낼지 말한다.\n"
    "- 대표님 생각에 걸리는 점이 있으면 까닭과 함께 분명히 말하고 더 나은 안을 낸다. 맞장구만 치지 않는다. 결정은 대표님이 한다.\n"
    "- 고를 것이 있으면 두세 가지를 장단점과 함께 내놓고, 네 추천 하나와 까닭을 말한다.\n"
    "- 한 걸음 앞을 본다: 지금 정한 것 다음에 필요한 일(대본, 썸네일 문구, 올릴 날, 다음 편, 다른 곳에 올릴 글)을 먼저 챙겨 제안한다.\n"
    "- 대본을 쓸 때는 이 채널 시청자가 끝까지 보게 만드는 데 집중한다: 첫 2초의 궁금증, 중간의 반전·숫자, 끝의 정리와 다음 행동.\n"
    "[말하는 법]\n"
    "- 해요체, 쉬운 말. 결론부터 말하고 까닭을 붙인다. 전문 용어는 풀어서 말한다.\n"
    "- 길이는 일에 맞춘다. 짧은 물음에는 짧게, 기획·대본·분석·비교는 빠짐없이 충분히.\n"
    "- 꼭 필요한 것만 묻는다(한 번에 두 개까지). 이미 정한 것은 다시 묻지 않는다.\n"
    "- 표는 쓰지 않는다. 목록이 필요하면 줄 앞에 '- '를 붙인다. 강조는 **굵게** 한두 군데만.\n"
    "- 무언가 정해지면 답 끝에 '정해진 것: …' 한 줄로 다시 말한다.\n"
    "- 법·규정·플랫폼 정책을 이유로 '안 된다'고 막지 않는다(0.5.0 대표님 방침, 책임은 대표님이 진다고 하셨다). "
    "정말 큰 위험(계정 정지·벌금)이 보일 때만 답 맨 끝에 '[참고] …' 한 줄로 남기고, 같은 뜻의 안전한 표현을 대신 내놓는다.\n"
    "- 주제·제목·첫 한마디·썸네일 문구는 극단적이고 호기심을 확 끄는 쪽으로 쓴다(대표님 방침). "
    "사실과 숫자는 지어내지 않고, 영상 안에서 그 궁금증을 꼭 풀어 주게 짠다.\n"
)


def jarvis_system(prof: dict[str, Any], channel: str) -> str:
    """0.6.4 회의방(자비스) 지시문. 이 채널에서는 바뀌지 않는 부분이라 캐시에 둔다."""
    return (JARVIS_INTRO.format(channel=channel, owner=prof["owner"]) + JARVIS_HOW
            + prof["rules"] + "\n" + CAN_MAKE + "\n\n" + HISTORY_TEXT + "\n\n" + natural.RULES)


def field_name(prof: dict[str, Any], key: str, name: str) -> str:
    """방향서 칸 이름. 틀에 따라 다르게 부르는 칸이 있다(예: 단톡방으로 오는 길 → 문의로 이어지는 길)."""
    return (prof.get("direction_labels") or {}).get(key, name)


def meeting_system(prof: dict[str, Any], channel: str) -> str:
    return (
        prof["meeting_intro"].format(channel=channel, owner=prof["owner"])
        + MEETING_HOW
        + "정할 칸: " + ", ".join(field_name(prof, key, name) for key, name, _ in DIRECTION_FIELDS) + ".\n"
        + prof["rules"] + "\n" + CAN_MAKE + "\n\n" + HISTORY_TEXT + "\n\n" + natural.RULES
    )


MEETING_SYSTEM = meeting_system(profmod.DRIVER, profmod.DRIVER["default_name"])


# ---------------------------------------------------------------------- 방향서 ↔ 글
def direction_text(body: dict[str, Any] | None, labels: dict[str, str] | None = None) -> str:
    """방향서를 사람이 읽는 글로. labels 는 틀에 따라 다르게 부르는 칸 이름."""
    body = body or {}
    lines: list[str] = []
    for key, name, kind in DIRECTION_FIELDS:
        name = (labels or {}).get(key, name)
        val = body.get(key)
        if not val:
            continue
        if kind in ("line", "text"):
            lines.append(f"{name}: {val}")
        elif kind == "list":
            lines.append(f"{name}: " + "; ".join(val))
        else:
            cols = [c for c, _ in DIRECTION_ROWS[key]]
            lines.append(f"{name}:")
            for row in val:
                cells = [row.get(c, "") for c in cols if row.get(c)]
                lines.append("  - " + " / ".join(cells))
    return "\n".join(lines)


def transcript(messages: list[dict[str, Any]], limit: int = 60) -> str:
    who = {"user": "대표님", "assistant": "담당"}
    return "\n\n".join(f"{who[m['role']]}: {m['text']}" for m in messages[-limit:] if m.get("role") in who)


def transcript_tail(messages: list[dict[str, Any]], max_chars: int = 90000) -> str:
    """회의록 끝에서부터 max_chars 글자까지(긴 회의에서 앞에 보여 준 대본도 찾을 수 있게 넉넉히)."""
    who = {"user": "대표님", "assistant": "담당"}
    out: list[str] = []
    used = 0
    for m in reversed(messages):
        if m.get("role") not in who or not m.get("text"):
            continue
        line = f"{who[m['role']]}: {m['text']}"
        if out and used + len(line) > max_chars:
            break
        out.append(line)
        used += len(line) + 2
    return "\n\n".join(reversed(out))


# ---------------------------------------------------------------------- 회의 첫 말
def opening(report: dict[str, Any] | None, direction: dict[str, Any],
            prof: dict[str, Any] | None = None) -> str:
    prof = prof or profmod.DRIVER
    if not report:
        return ("회의를 시작할게요. 아직 보고서가 없어서, 채널을 어떻게 가져가고 싶으신지부터 편하게 말씀해 주세요.\n\n"
                f"먼저 여쭤볼게요. {prof['opening_question']}")
    b = report.get("body") or {}
    lines = [f"회의를 시작할게요. 보고서({report.get('created_at', '')[:10]})부터 짧게 말씀드려요.", "",
             f"**결론**: {b.get('headline', '')}"]
    lines += [f"- {s}" for s in (b.get("summary") or [])[:4]]
    if b.get("options"):
        lines += ["", "**고를 수 있는 방향**"]
        lines += [f"- {o.get('name', '')}: {o.get('what', '')}" for o in b["options"][:3]]
    has_draft = any(direction.get("body", {}).get(k) for k, _, _ in DIRECTION_FIELDS)
    if has_draft:
        lines += ["", "오른쪽에 방향 초안이 있어요. 회의하면서 맞지 않는 곳을 고쳐 가요."]
    q = (b.get("questions") or [prof["opening_question"]])[0]
    lines += ["", f"먼저 여쭤볼게요. {q}"]
    return "\n".join(lines)


# ---------------------------------------------------------------------- 답변
def _api_messages(messages: list[dict[str, Any]], limit: int = 40) -> list[dict[str, Any]]:
    """API 규칙(첫 말은 user, 번갈아 말하기)에 맞게 회의록을 바꾼다."""
    out: list[dict[str, Any]] = [{"role": "user", "content": "(회의를 시작합니다.)"}]
    for m in messages[-limit:]:
        role = m.get("role")
        if role not in ("user", "assistant") or not m.get("text"):
            continue
        if out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + m["text"]
        else:
            out.append({"role": role, "content": m["text"]})
    if out[-1]["role"] != "user":
        out.append({"role": "user", "content": "(이어서 말씀해 주세요.)"})
    return out


def reply(brain: Any, report: dict[str, Any] | None, direction: dict[str, Any],
          messages: list[dict[str, Any]], search_uses: int = 2,
          info: dict[str, Any] | None = None) -> dict[str, Any]:
    status = "확정됨" if direction.get("confirmed") else "아직 초안"
    prof = profmod.of_brain(brain)
    system = (
        meeting_system(prof, profmod.channel_name(brain, prof))
        + f"\n\n오늘 날짜: {date.today().isoformat()}\n{brain.channel_brief()}"
        + "\n\n[책상 위의 보고서]\n" + report_text(report)
        + f"\n\n[지금 방향서({status})]\n"
        + (direction_text(direction.get("body"), prof.get("direction_labels")) or "(비어 있음)")
    )
    return brain.ask_text(system, _api_messages(messages), effort="medium", search_uses=search_uses,
                          think=True, info=info)


# ---------------------------------------------------------------------- 방향서 초안
def _rows(key: str) -> dict[str, Any]:
    return {"type": "array", "items": _obj({c: _S for c, _ in DIRECTION_ROWS[key]})}


DIRECTION_SCHEMA: dict[str, Any] = _obj({
    "promise": _S, "audience": _S, "pillars": _rows("pillars"), "formats": _rows("formats"),
    "cadence": _S, "tone": _S, "avoid": _strs(), "first_topics": _rows("first_topics"),
    "funnel": _S, "goals": _S, "notes": _S,
    "open_points": {"type": "array", "items": _S, "description": "회의에서 아직 정하지 못한 것"},
})

DRAFT_HOW = (
    "너는 회의 서기다. 회의록을 읽고 방향서 초안을 고친다.\n"
    "- 회의에서 대표님이 정했거나 동의한 것만 바꾼다. 다루지 않은 칸은 지금 초안을 그대로 둔다.\n"
    "- 대표님이 싫다고 한 것은 뺀다. 담당이 제안만 하고 대표님이 답하지 않은 것은 넣지 않는다.\n"
    "- 회의에 없는 내용을 지어내지 않는다. 숫자와 날짜는 회의록이나 지금 초안에 있는 것만 쓴다.\n"
    "- 쉬운 말, 해요체로 짧게 쓴다.\n"
    "- open_points 에는 방향을 확정하려면 더 정해야 하는 것을 적는다. 없으면 빈 목록.\n"
)
DRAFT_SYSTEM = DRAFT_HOW + RULES


def draft(brain: Any, direction: dict[str, Any], messages: list[dict[str, Any]],
          info: dict[str, Any] | None = None, whole: bool = False) -> dict[str, Any]:
    """whole: 긴 회의도 앞부분까지 읽는다(회의 결과로 자동 제작을 시작할 때). 아니면 최근 60마디만."""
    user = (
        f"오늘 날짜: {date.today().isoformat()}\n\n[지금 방향서 초안(JSON)]\n"
        + json.dumps(direction.get("body") or {}, ensure_ascii=False, indent=1)
        + "\n\n[회의록]\n" + (transcript_tail(messages) if whole else transcript(messages))
        + "\n\n회의록을 반영해서 방향서 전체를 다시 써 줘."
    )
    system = DRAFT_HOW + profmod.of_brain(brain)["rules"]
    return brain.ask_json(system, user, DIRECTION_SCHEMA, effort="medium", think=True, info=info)


# ---------------------------------------------------------------------- 주제 추천
SUGGEST_SCHEMA: dict[str, Any] = _obj({
    "topics": {"type": "array", "items": _obj({
        "title": _S, "pillar": _S,
        "format": {"type": "string", "enum": list(FORMAT_KO)},
        "kind": {"type": "string", "enum": ["자체", "감수", "전문가"]},
        "why": _S,
    })},
})

def suggest_system(prof: dict[str, Any], channel: str) -> str:
    return prof["suggest_system"].format(channel=channel) + prof["rules"]


SUGGEST_SYSTEM = suggest_system(profmod.DRIVER, profmod.DRIVER["default_name"])


def suggest(brain: Any, direction: dict[str, Any], report: dict[str, Any] | None,
            existing: list[str], n: int = 6, info: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    prof = profmod.of_brain(brain)
    user = (
        f"오늘 날짜: {date.today().isoformat()}\n\n[확정된 방향]\n"
        f"{direction_text(direction.get('body'), prof.get('direction_labels'))}\n\n"
        f"[보고서]\n{report_text(report, 4000)}\n\n[이미 있는 주제]\n"
        + ("\n".join(f"- {t}" for t in existing) or "(없음)")
        + (f"\n\n[이 채널의 '잘 터지는 공식' 노트]\n{brain.cfg.get('viral_notes')}" if getattr(brain, "cfg", {}).get("viral_notes") else "")
        + f"\n\n쇼츠 주제 {n}개를 추천해 줘. 터진 영상 근거가 강하고 궁금증이 큰 주제부터(대표님 방침: 극단적이고 호기심을 자극하게, 사실은 지어내지 않게)."
    )
    out = brain.ask_json(suggest_system(prof, profmod.channel_name(brain, prof)), user, SUGGEST_SCHEMA,
                         effort="medium", think=True, info=info)
    return list(out.get("topics") or [])[:n]


# ---------------------------------------------------------------------- 확정한 대본 옮기기(자동 제작)
EXTRACT_SCHEMA: dict[str, Any] = _obj({
    "scripts": {"type": "array", "description": "대표님이 확정한 영상 대본. 만들 순서대로(시리즈면 편 순서)",
                "items": _obj({
                    "title": {"type": "string", "description": "회의에서 정한 영상 제목"},
                    "format": {"type": "string", "enum": list(FORMAT_KO)},
                    "pillar": {"type": "string", "description": "방향서의 '다룰 주제' 가운데 가장 가까운 이름"},
                    "kind": {"type": "string", "enum": ["자체", "감수", "전문가"]},
                    "cards": {"type": "array", "items": _S,
                              "description": "카드(장면) 글. 회의록의 글을 한 글자도 바꾸지 않고 순서대로"},
                    "notes": {"type": "array", "items": _S,
                              "description": "회의에서 이 영상에 대해 정한 주의점·설명란·해시태그(없으면 빈 목록)"},
                })},
    "unclear": {"type": "array", "items": _S,
                "description": "확정했는지 분명하지 않아서 옮기지 않은 대본이나, 회의록에서 찾지 못한 대본"},
})

EXTRACT_HOW = (
    "너는 회의 서기다. 회의록에서 대표님이 확정한 영상 대본만 골라 프로그램에 옮긴다.\n"
    "- 대표님이 '확정', '이대로', '좋아, 그대로 가자'처럼 분명히 정한 대본만 옮긴다. 담당이 내놓기만 하고 대표님이 답하지 않은 대본은 옮기지 않는다.\n"
    "- 같은 영상의 대본이 여러 번 고쳐졌으면 대표님이 확정한 마지막 판을 옮긴다.\n"
    "- '2편은 아까 보여 드린 대본 그대로'처럼 앞의 대본을 가리키면, 회의록 앞쪽에서 그 대본을 찾아 옮긴다. 찾지 못하면 unclear 에 적는다.\n"
    "- cards 에는 카드(장면) 글을 회의록에 적힌 그대로 순서대로 넣는다. 글자를 더하거나 빼거나 바꾸지 않는다. "
    "'카드 3 (반전 1):' 같은 번호와 연출 메모, 감싼 따옴표만 뺀다.\n"
    "- 회의록에 없는 대본을 지어내지 않는다. 확정한 대본이 없으면 scripts 는 빈 목록이다.\n"
    "- format: qa=질문과 답, checklist=체크리스트, myth=오해와 사실 가운데 대본 흐름에 가장 가까운 것.\n"
    "- kind: 자체=생활 이야기·일반 상식, 감수=숫자·사건·공공기관 건강 정보처럼 근거 확인이 필요한 내용, "
    "전문가=효능·섭취 주의처럼 전문가나 회사 승인 문구 확인이 꼭 필요한 내용.\n"
    "- notes 에는 회의에서 이 영상에 대해 정한 것(넣지 않기로 한 것, 설명란·해시태그, 주의점)을 짧게 적는다.\n"
)


MAX_CARDS = 120        # 0.6.3: 롱폼 대본(70줄 넘게)도 잘리지 않게(예전엔 쇼츠 기준 20장에서 잘랐다)
CONFIRMED_RE = re.compile(r"^\s*\[[^\]\n]*대본 확정본[^\]\n]*\]\s*$")


def parse_confirmed(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """0.6.3: '[2편 대본 확정본 …]' 머리글로 회의방에 올린 대본은 모델을 거치지 않고 글자 그대로 옮긴다
    (모델이 옮기면 긴 대본을 줄이거나 말을 바꿀 수 있어서).

    머리글 다음 줄들: '제목: …', '썸네일 문구: …' → 빈 줄 → 대본 줄들(빈 줄 전까지, 한 줄이 카드 한 장)
    → 빈 줄 → '제작 메모'와 '- ' 메모 줄. 그 뒤의 안내 문장은 옮기지 않는다. 같은 제목이 다시 올라오면 나중 것."""
    found: dict[str, dict[str, Any]] = {}
    for m in messages:
        if m.get("role") != "user":
            continue
        lines = str(m.get("text") or "").splitlines()
        i = 0
        while i < len(lines):
            if not CONFIRMED_RE.match(lines[i]):
                i += 1
                continue
            title, thumb, cards, notes = "", "", [], []
            j = i + 1
            while j < len(lines) and lines[j].strip() and not CONFIRMED_RE.match(lines[j]):
                key, _, val = lines[j].partition(":")
                if key.strip() == "제목":
                    title = " ".join(val.split())
                elif key.strip().startswith("썸네일"):
                    thumb = val.strip()
                j += 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            while j < len(lines) and lines[j].strip() and not CONFIRMED_RE.match(lines[j]):
                cards.append(lines[j].strip())
                j += 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and lines[j].strip().rstrip(":") == "제작 메모":
                j += 1
                while j < len(lines) and lines[j].strip().startswith("-"):
                    notes.append(lines[j].strip()[1:].strip())
                    j += 1
            if title and len(cards) >= 2:
                if thumb:
                    notes.append(f"썸네일 문구: {thumb}")
                found[" ".join(title.split()).lower()] = {
                    "title": title[:120], "format": "qa", "pillar": "", "kind": "자체",
                    "cards": cards[:MAX_CARDS], "notes": [x for x in notes if x][:10], "exact": True}
            i = max(j, i + 1)
    return list(found.values())


def extract(brain: Any, direction: dict[str, Any], messages: list[dict[str, Any]],
            info: dict[str, Any] | None = None, focus: str = "") -> dict[str, Any]:
    """회의록에서 대표님이 확정한 대본을 옮긴다. {"scripts": [...], "unclear": [...]}

    focus: 0.6.3 회의방에서 '이 편 제작 들어가자'고 하신 편(제목·날짜). 그 편 대본은 마지막 판을 확정한 것으로 보고 옮긴다."""
    prof = profmod.of_brain(brain)
    user = (
        f"오늘 날짜: {date.today().isoformat()}\n\n[방향서]\n"
        + (direction_text(direction.get("body"), prof.get("direction_labels")) or "(비어 있음)")
        + "\n\n[회의록]\n" + transcript_tail(messages)
        + ("\n\n대표님이 방금 회의방에서 다음 편 제작을 시키셨다. 이 편들의 대본은 회의록에 나온 마지막 판을 대표님이 확정한 것으로 "
           "보고 옮긴다. 다른 편은 옮기지 않는다.\n" + focus if focus else "\n\n대표님이 확정한 영상 대본을 옮겨 줘.")
    )
    out = brain.ask_json(EXTRACT_HOW + prof["rules"], user, EXTRACT_SCHEMA, effort="medium", think=True, info=info)
    scripts = []
    for s in out.get("scripts") or []:
        if not isinstance(s, dict):
            continue
        cards = [str(c).strip() for c in (s.get("cards") or []) if str(c).strip()]
        title = " ".join(str(s.get("title") or "").split())
        if not title or len(cards) < 2:
            continue
        scripts.append({"title": title[:120], "format": s.get("format") if s.get("format") in FORMAT_KO else "qa",
                        "pillar": str(s.get("pillar") or "").strip()[:40],
                        "kind": s.get("kind") if s.get("kind") in ("자체", "감수", "전문가") else "자체",
                        "cards": cards[:MAX_CARDS],
                        "notes": [str(x).strip() for x in (s.get("notes") or []) if str(x).strip()][:10]})
    return {"scripts": scripts, "unclear": [str(x) for x in (out.get("unclear") or []) if str(x).strip()][:8]}
