"""인스타그램 릴스 올리기(Instagram Graph API, 페이스북 로그인 방식).

메타 공식 문서 '콘텐츠 게시 > 이어 올리기(resumable upload)' 순서 그대로다. PC에 있는 영상 파일을 바로 올릴 수 있다.

 1) POST graph.facebook.com/{인스타 계정 번호}/media   media_type=REELS, upload_type=resumable, caption
      → {"id": 올릴 자리 번호, "uri": "https://rupload.facebook.com/ig-api-upload/…"}
 2) POST {uri}   헤더 Authorization: OAuth <토큰>, offset: 0, file_size: <바이트 수>   본문: 영상 파일
 3) GET  graph.facebook.com/{올릴 자리 번호}?fields=status_code   → FINISHED 가 될 때까지 기다린다
 4) POST graph.facebook.com/{인스타 계정 번호}/media_publish   creation_id=올릴 자리 번호   → {"id": 게시물 번호}
 5) GET  graph.facebook.com/{게시물 번호}?fields=permalink

준비물: 인스타 프로 계정(비즈니스나 크리에이터), 그 계정과 이어진 페이스북 페이지, 메타 개발자 앱,
권한(instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement)이 들어간 액세스 토큰.
토큰은 대표님이 메타 화면에서 직접 만들어 스튜디오에 붙여 넣는다. 프로그램은 .env 에만 저장하고
화면·기록·오류 문구에는 내보내지 않는다(주소에 붙이지 않고 항상 헤더로 보낸다).
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

import requests

GRAPH = "https://graph.facebook.com"
UPLOAD_HOST = "https://rupload.facebook.com/"
GRAPH_VIDEO = "https://graph-video.facebook.com"
FB_NEED = ("페이스북 페이지에 올리려면 토큰에 pages_manage_posts 권한이 있어야 해요. 메타 개발자 화면(그래프 API 탐색기)에서 "
           "이 권한을 더 체크하고 토큰을 새로 만든 뒤, 연결 센터에서 인스타그램 토큰을 다시 넣어 주세요.")
CAPTION_MAX = 2200
TIMEOUT = (20, 60)
UPLOAD_TIMEOUT = (20, 900)
NEED = ("토큰에 instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement 권한이 있는지, "
        "인스타 계정이 프로 계정이고 페이스북 페이지와 이어져 있는지 확인해 주세요.")
IG_PERMS = ("instagram_basic", "instagram_content_publish", "pages_show_list", "pages_read_engagement")
FB_PERMS = ("pages_manage_posts",)          # 페이스북 페이지에 영상을 올릴 때


class InstagramError(RuntimeError):
    pass


class Client:
    def __init__(self, token: str, *, version: str = "", http: Any = None,
                 sleep: Callable[[float], None] = time.sleep, label: str = "인스타그램"):
        if not token:
            raise InstagramError("인스타그램 토큰이 없어요. 묶음 설정에서 인스타그램을 연결해 주세요.")
        self.label = label                    # 오류 문구에 쓰는 이름(페이스북 페이지에 올릴 때는 '페이스북')
        self._token = token
        self._base = GRAPH + (f"/{version.strip('/')}" if version else "")
        self._http = http or requests
        self._sleep = sleep

    # ------------------------------------------------------------------ 공통
    def _safe(self, text: Any) -> str:
        """오류 문구에 토큰이 섞여 나가지 않게 가린다."""
        return str(text).replace(self._token, "(토큰)")[:300]

    def _call(self, method: str, url: str, *, headers: dict[str, str] | None = None, **kw: Any) -> dict[str, Any]:
        h = {"Authorization": f"Bearer {self._token}", **(headers or {})}
        try:
            resp = self._http.request(method, url, headers=h, timeout=kw.pop("timeout", TIMEOUT), **kw)
        except requests.RequestException as e:
            raise InstagramError(f"인스타그램에 연결하지 못했어요({type(e).__name__}). 인터넷 연결을 확인해 주세요.") from None
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        err = data.get("error") or data.get("debug_info")
        if resp.status_code >= 400 or err:
            err = err if isinstance(err, dict) else {}
            msg = err.get("error_user_msg") or err.get("message") or f"HTTP {resp.status_code}"
            code = err.get("code")
            hint = " 토큰이 만료됐을 수 있어요. 묶음 설정에서 새 토큰으로 다시 연결해 주세요." if code == 190 else ""
            e = InstagramError(f"{self.label}이 요청을 받지 않았어요: {self._safe(msg)}"
                               + (f" (코드 {code})" if code else "") + hint)
            e.code = code                     # type: ignore[attr-defined]
            e.text = self._safe(msg)          # type: ignore[attr-defined]
            raise e
        return data

    # ------------------------------------------------------------------ 토큰 상태(0.6.3)
    def permissions(self) -> set[str]:
        """이 토큰에 대표님이 허락한 권한 이름들(사용자 토큰일 때)."""
        data = self._call("GET", f"{self._base}/me/permissions", params={"limit": "100"})
        return {str(x.get("permission") or "") for x in data.get("data") or [] if x.get("status") == "granted"}

    # ------------------------------------------------------------------ 계정 찾기
    def accounts(self) -> list[dict[str, str]]:
        """이 토큰으로 올릴 수 있는 인스타 프로 계정 목록."""
        data = self._call("GET", f"{self._base}/me/accounts",
                          params={"fields": "name,instagram_business_account{id,username}", "limit": "50"})
        out = []
        for page in data.get("data") or []:
            ig = page.get("instagram_business_account") or {}
            if ig.get("id"):
                out.append({"ig_id": str(ig["id"]), "username": str(ig.get("username") or ""),
                            "page": str(page.get("name") or "")})
        if not out:
            raise InstagramError("이 토큰으로 올릴 수 있는 인스타 프로 계정을 찾지 못했어요. " + NEED)
        return out

    # ------------------------------------------------------------------ 페이스북 페이지(0.5.2)
    def pages(self) -> list[dict[str, str]]:
        """이 토큰으로 다룰 수 있는 페이스북 페이지(번호·이름·페이지 열쇠·이어진 인스타 번호)."""
        data = self._call("GET", f"{self._base}/me/accounts",
                          params={"fields": "id,name,access_token,instagram_business_account{id}", "limit": "50"})
        out = []
        for page in data.get("data") or []:
            if page.get("id"):
                out.append({"id": str(page["id"]), "name": str(page.get("name") or ""),
                            "token": str(page.get("access_token") or ""),
                            "ig_id": str((page.get("instagram_business_account") or {}).get("id") or "")})
        return out

    def page_for(self, ig_id: str) -> dict[str, str]:
        """연결한 인스타 계정과 이어진 페이스북 페이지."""
        pages = self.pages()
        page = next((p for p in pages if p["ig_id"] == str(ig_id)), None) or (pages[0] if len(pages) == 1 else None)
        if not page:
            raise InstagramError("인스타 계정과 이어진 페이스북 페이지를 찾지 못했어요. " + NEED)
        if not page["token"]:
            raise InstagramError("페이스북 페이지 열쇠를 받지 못했어요. " + FB_NEED)
        return page

    def publish_page_video(self, page: dict[str, str], video: Path, text: str, *,
                           step: Callable[[float, str], None] | None = None,
                           thumb: Path | None = None) -> dict[str, Any]:
        """페이스북 페이지에 영상을 올리고 {"id", "url"} 를 돌려준다(페이지 열쇠로).

        thumb: 영상 썸네일 사진(0.7.1). 페이지 영상 올리기의 thumb 칸으로 같이 보낸다."""
        say = step or (lambda p, t: None)
        video = Path(video)
        size = video.stat().st_size
        if size <= 0:
            raise InstagramError("영상 파일이 비어 있어요.")
        say(0.15, f"페이스북 페이지에 영상을 보내는 중이에요({size / 1_000_000:.1f}MB)")
        pc = Client(page["token"], http=self._http, sleep=self._sleep, label="페이스북")
        base = self._base.replace(GRAPH, GRAPH_VIDEO, 1)
        thumb = Path(thumb) if thumb else None
        if thumb is not None and (not thumb.is_file() or thumb.stat().st_size > 10_000_000):
            thumb = None                       # 페이스북 썸네일은 10MB까지
        try:
            with open(video, "rb") as f:
                files: dict[str, Any] = {"source": (video.name, f, "video/mp4")}
                if thumb is None:
                    res = pc._call("POST", f"{base}/{page['id']}/videos", data={"description": text},
                                   files=files, timeout=UPLOAD_TIMEOUT)
                else:
                    with open(thumb, "rb") as ft:
                        mime = "image/png" if thumb.suffix.lower() == ".png" else "image/jpeg"
                        files["thumb"] = (thumb.name, ft, mime)
                        res = pc._call("POST", f"{base}/{page['id']}/videos", data={"description": text},
                                       files=files, timeout=UPLOAD_TIMEOUT)
        except InstagramError as e:
            if getattr(e, "code", None) in (3, 10, 100, 200, 210, 230):
                raise InstagramError(str(e) + " " + FB_NEED) from None
            raise
        vid = str(res.get("id") or "")
        if not vid:
            raise InstagramError("페이스북이 영상 번호를 주지 않았어요. 잠시 뒤 다시 눌러 주세요.")
        say(1.0, "페이스북 페이지에 올렸어요")
        return {"id": vid, "url": f"https://www.facebook.com/{page['id']}/videos/{vid}"}

    def media_stats(self, media_id: str) -> dict[str, Any]:
        """인스타 게시물의 좋아요·댓글 수와 주소(instagram_basic 권한으로 되는 것만)."""
        d = self._call("GET", f"{self._base}/{media_id}", params={"fields": "like_count,comments_count,permalink"})
        return {"likes": d.get("like_count"), "comments": d.get("comments_count"), "url": str(d.get("permalink") or "")}

    # ------------------------------------------------------------------ 진단: 올리기만 하고 게시하지 않기(2026-12-09)
    def upload_only(self, ig_id: str, video: Path, wait_seconds: int = 180) -> dict[str, Any]:
        """올릴 자리를 만들고 영상만 보낸 뒤 처리 상태를 본다. 게시(media_publish)는 하지 않는다(자리는 24시간 뒤 사라진다).
        어느 계정·어느 파일에서 인스타 보내기가 끊기는지 가려내려고 쓴다."""
        video = Path(video)
        size = video.stat().st_size
        box = self._call("POST", f"{self._base}/{ig_id}/media", data={"media_type": "REELS", "upload_type": "resumable"})
        container, uri = str(box.get("id") or ""), str(box.get("uri") or "")
        out: dict[str, Any] = {"bytes": size, "upload_error": "", "status_code": "", "status": ""}
        t0 = time.time()
        try:
            with open(video, "rb") as f:
                self._call("POST", uri, data=f, timeout=UPLOAD_TIMEOUT,
                           headers={"Authorization": f"OAuth {self._token}", "offset": "0", "file_size": str(size)})
        except InstagramError as e:
            out["upload_error"] = getattr(e, "text", "") or str(e)
        out["upload_seconds"] = round(time.time() - t0, 1)
        end = time.time() + wait_seconds
        while True:
            st = self._call("GET", f"{self._base}/{container}", params={"fields": "status_code,status"})
            out["status_code"], out["status"] = str(st.get("status_code") or ""), self._safe(st.get("status") or "")
            if out["status_code"] in ("FINISHED", "ERROR", "EXPIRED", "PUBLISHED") or time.time() > end:
                break
            self._sleep(5)
        out["waited_seconds"] = round(time.time() - t0, 1)
        return out

    # ------------------------------------------------------------------ 릴스 올리기
    def publish_reel(self, ig_id: str, video: Path, caption: str, *, ai_label: bool = False,
                     step: Callable[[float, str], None] | None = None,
                     wait_seconds: int = 600, thumb_offset_ms: int | None = None) -> dict[str, Any]:
        """릴스를 올리고 {"id", "url", "notes"} 를 돌려준다."""
        say = step or (lambda p, t: None)
        video = Path(video)
        size = video.stat().st_size
        if size <= 0:
            raise InstagramError("영상 파일이 비어 있어요.")
        if len(caption) > CAPTION_MAX:
            raise InstagramError(f"인스타 글이 {CAPTION_MAX}자를 넘어요. 줄여 주세요.")
        notes: list[str] = []
        say(0.05, "인스타그램에 올릴 자리를 만드는 중이에요")
        form = {"media_type": "REELS", "upload_type": "resumable", "caption": caption}
        if ai_label:
            form["is_ai_generated"] = "true"
        if thumb_offset_ms is not None:
            form["thumb_offset"] = str(max(0, int(thumb_offset_ms)))   # 2026-12-09: 커버(썸네일)로 쓸 화면 위치(ms)
        try:
            box = self._call("POST", f"{self._base}/{ig_id}/media", data=form)
        except InstagramError as e:
            if not ai_label or "is_ai_generated" not in str(getattr(e, "text", "")):
                raise
            form.pop("is_ai_generated")
            box = self._call("POST", f"{self._base}/{ig_id}/media", data=form)
            notes.append("인스타그램의 AI 표시는 프로그램이 넣지 못했어요. 앱에서 게시물의 'AI 정보' 표시를 직접 켜 주세요.")
        container, uri = str(box.get("id") or ""), str(box.get("uri") or "")
        if not container or not uri.startswith(UPLOAD_HOST):
            raise InstagramError("인스타그램이 올릴 주소를 주지 않았어요. 잠시 뒤 다시 눌러 주세요.")

        say(0.15, f"영상을 인스타그램에 보내는 중이에요({size / 1_000_000:.1f}MB)")
        try:
            with open(video, "rb") as f:
                self._call("POST", uri, data=f, timeout=UPLOAD_TIMEOUT,
                           headers={"Authorization": f"OAuth {self._token}", "offset": "0", "file_size": str(size)})
        except InstagramError as e:
            # 2026-12-08: 'Request processing failed' 만으로는 까닭을 알 수 없어서, 올릴 자리의 상태(인스타가 적은 까닭)를 본다.
            # 12/9 시험: 보내는 데 30초를 넘기면 이 답이 오고 영상은 덜 들어가 처리 중(IN_PROGRESS)에서 멈춘다(10분 기다려도
            # 끝나지 않음). 다 들어간(FINISHED) 때만 이어서 게시하고, 나머지는 실패로 알린다(엔진이 작게 다시 만들어 한 번 더).
            why, code = "", ""
            for _ in range(13):                                  # 12/9: 처리 중이면 1분쯤 더 지켜본다(다 들어갔으면 곧 FINISHED)
                try:
                    st = self._call("GET", f"{self._base}/{container}", params={"fields": "status_code,status"})
                    code = str(st.get("status_code") or "")
                    why = " · ".join(str(x) for x in (st.get("status_code"), st.get("status")) if x)
                except InstagramError as e2:
                    why = getattr(e2, "text", "") or str(e2)
                    break
                if code != "IN_PROGRESS":
                    break
                self._sleep(5)
            if code in ("FINISHED", "PUBLISHED"):
                notes.append("인스타가 보내기 답을 늦게 줬지만 영상은 다 들어가서 게시했어요")
            elif why:
                err = InstagramError(f"{e} [인스타 상태: {self._safe(why)}]")
                err.code = getattr(e, "code", None)             # type: ignore[attr-defined]
                err.text = getattr(e, "text", "")               # type: ignore[attr-defined]
                raise err from None
            else:
                raise

        end = time.time() + wait_seconds
        n = 0
        while True:
            st = self._call("GET", f"{self._base}/{container}", params={"fields": "status_code,status"})
            code = str(st.get("status_code") or "")
            if code in ("FINISHED", "PUBLISHED"):
                break
            if code in ("ERROR", "EXPIRED"):
                raise InstagramError("인스타그램이 영상을 받지 못했어요: " + self._safe(st.get("status") or code))
            if time.time() > end:
                raise InstagramError("인스타그램이 영상을 처리하는 데 너무 오래 걸려요. 인스타 앱에서 올라갔는지 확인한 뒤 다시 눌러 주세요.")
            n += 1
            say(min(0.8, 0.3 + 0.05 * n), "인스타그램이 영상을 처리하는 중이에요")
            self._sleep(5)

        say(0.85, "릴스로 게시하는 중이에요")
        media_id = str(self._call("POST", f"{self._base}/{ig_id}/media_publish",
                                  data={"creation_id": container}).get("id") or "")
        if not media_id:
            raise InstagramError("게시 번호를 받지 못했어요. 인스타 앱에서 올라갔는지 확인해 주세요.")
        url = ""
        try:
            url = str(self._call("GET", f"{self._base}/{media_id}", params={"fields": "permalink"}).get("permalink") or "")
        except InstagramError:
            notes.append("게시물 주소는 가져오지 못했어요. 인스타 앱에서 확인해 주세요.")
        return {"id": media_id, "url": url, "notes": notes}


def token_status(client: Any) -> dict[str, Any]:
    """0.6.3: 토큰을 아직 쓸 수 있는지, 올리는 데 필요한 권한이 다 있는지.

    ok=None 은 확인하지 못한 것(페이지 토큰처럼 권한 목록을 못 보는 토큰) — 이때는 올리기를 막지 않는다."""
    try:
        got = client.permissions()
    except InstagramError as e:
        if getattr(e, "code", None) == 190:
            return {"ok": False, "expired": True, "missing": [],
                    "error": "토큰이 만료됐거나 더 쓸 수 없게 됐어요."}
        return {"ok": None, "expired": False, "missing": [], "error": str(e)[:200]}
    missing = [x for x in IG_PERMS + FB_PERMS if x not in got]
    return {"ok": not missing, "expired": False, "missing": missing, "error": ""}
