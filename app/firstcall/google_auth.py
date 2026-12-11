"""구글(유튜브·드라이브·시트) 로그인 연결.

권한은 꼭 필요한 것만 받는다. 구글은 유튜브 권한과 드라이브 권한을 한 번에 요청하지 못하게 해서
로그인을 두 번(유튜브용, 드라이브·시트용) 받고 열쇠(토큰)도 따로 저장한다.

유튜브용
- youtube.upload        : 영상 올리기
- youtube.readonly      : 내 채널·영상 정보 읽기
- yt-analytics.readonly : 조회수·시청 시간 같은 통계 읽기
- youtube.force-ssl     : 올려 둔 영상 고치기(0.5.1: 첫 공개 묶음의 공개 예약 시각 잡기, 썸네일 다시 올리기)
  예전에 연결한 열쇠에는 이 권한이 없다. 그래도 올리기는 그대로 되고, '연결'에서 한 번 다시 연결하면 채워진다
드라이브·시트용
- drive.file            : 이 프로그램이 만든 파일(승인함 시트, 미리보기 영상)만 접근
"""
from __future__ import annotations

import json
from typing import Any

from .config import Paths

SCOPES = {
    "youtube": [
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube.readonly",
        "https://www.googleapis.com/auth/yt-analytics.readonly",
        "https://www.googleapis.com/auth/youtube.force-ssl",
    ],
    "drive": [
        "https://www.googleapis.com/auth/drive.file",
    ],
}
PROMPTS = {
    "youtube": "브라우저에서 연결할 유튜브 채널이 있는 계정·채널을 고르고, 모두 선택한 뒤 '계속'을 눌러 주세요.\n{url}",
    "drive": "브라우저에서 같은 구글 계정을 고르고, 모두 선택한 뒤 '계속'을 눌러 주세요.\n{url}",
}
# 스튜디오 화면에서 묶음별로 연결할 때 쓰는 안내(채널 이름을 넣는다)
PROMPT_FOR = "브라우저에서 '{channel}' 채널이 있는 계정·채널을 고르고, 모두 선택한 뒤 '계속'을 눌러 주세요.\n{{url}}"
DONE_PAGE = "연결됐어요. 이 창은 닫고 채널 스튜디오로 돌아가 주세요."


class AuthError(RuntimeError):
    pass


def token_path(paths: Paths, kind: str) -> Any:
    """구글 로그인 열쇠 파일. 묶음마다 따로 둔다(첫 묶음은 예전 자리 그대로)."""
    return paths.tokens / f"google_token_{kind}.json"


def granted(paths: Paths, kind: str = "youtube") -> list[str] | None:
    """저장된 열쇠가 받은 권한. 열쇠가 없거나 읽지 못하면 None."""
    try:
        info = json.loads(token_path(paths, kind).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    sc = info.get("scopes") if isinstance(info, dict) else None
    if isinstance(sc, str):
        sc = sc.split()
    return [str(x) for x in (sc or [])]


def missing(paths: Paths, kind: str = "youtube") -> list[str]:
    """열쇠는 있는데 이 판에서 쓰는 권한 가운데 빠진 것(다시 연결하면 채워진다). 열쇠가 없으면 빈 목록."""
    have = granted(paths, kind)
    if not have:
        return []
    return [s for s in SCOPES[kind] if s not in have]


def credentials(paths: Paths, kind: str = "youtube", interactive: bool = False, *,
                prompt: str = "", done: str = "", timeout: int | None = None, force: bool = False) -> Any:
    """구글 로그인 열쇠를 돌려준다. force=True 면 있는 열쇠를 쓰지 않고 로그인부터 다시 한다(다른 채널로 바꿀 때)."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if kind not in SCOPES:
        raise ValueError(kind)
    scopes = SCOPES[kind]
    tpath = token_path(paths, kind)
    creds = None
    if tpath.exists() and not (force and interactive):
        try:
            # 열쇠가 받은 권한 그대로 읽는다. 이 판에서 권한을 늘려도 예전 열쇠로 올리기는 계속 된다
            # (늘린 권한으로 새로 고치면 구글이 거절해서 연결이 끊긴 것처럼 된다)
            creds = Credentials.from_authorized_user_file(str(tpath), granted(paths, kind) or None)
        except ValueError:
            creds = None
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save(tpath, creds)
            return creds
        except RefreshError:
            creds = None
    if not interactive:
        which = "유튜브" if kind == "youtube" else "드라이브·시트"
        from .release import is_release

        how = ("채널 스튜디오의 '묶음 설정'에서 다시 연결해 주세요." if paths.bundle
               else "채널 스튜디오의 '연결 센터'에서 유튜브 '다시 연결'을 눌러 주세요." if is_release(paths.root)
               else "connect.bat 을 실행해서 다시 연결해 주세요.")
        raise AuthError(f"구글({which}) 연결이 끊겼어요. {how}")
    if not paths.client_secret.exists():
        raise AuthError(
            f"{paths.client_secret} 파일이 없어요. 구글 클라우드에서 받은 OAuth 클라이언트 파일을 "
            "secrets 폴더에 client_secret.json 이름으로 넣어 주세요."
        )
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(paths.client_secret), scopes)
    kw: dict[str, Any] = dict(
        port=0,
        prompt="consent",
        authorization_prompt_message=prompt or PROMPTS[kind],
        success_message=done or "연결됐어요. 이 창은 닫고 검은 창으로 돌아가 주세요.",
        open_browser=True,
    )
    if timeout:
        kw["timeout_seconds"] = int(timeout)     # 브라우저를 그냥 닫아도 끝없이 기다리지 않게
    try:
        creds = flow.run_local_server(**kw)
    except AuthError:
        raise
    except Exception as e:
        if timeout:
            raise AuthError("구글 로그인을 끝내지 못했어요(브라우저에서 '계속'까지 눌러야 해요). "
                            f"다시 눌러 주세요. ({type(e).__name__})") from e
        raise
    _save(tpath, creds)
    return creds


def _save(tpath: Any, creds: Any) -> None:
    tpath.parent.mkdir(parents=True, exist_ok=True)
    tpath.write_text(creds.to_json(), encoding="utf-8")


def build(api: str, version: str, creds: Any) -> Any:
    from googleapiclient.discovery import build as _build

    return _build(api, version, credentials=creds, cache_discovery=False)
