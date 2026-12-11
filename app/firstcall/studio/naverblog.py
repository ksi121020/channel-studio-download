"""네이버 블로그 자동 글쓰기(0.5.2).

네이버 블로그는 공식 글쓰기 API가 없어졌다. 그래서 대표님 PC에서 브라우저(엣지)를 띄워
대표님이 직접 로그인해 둔 창으로 글쓰기 화면(스마트에디터)에 제목·본문·사진·태그를 넣고
임시저장(기본) 또는 발행까지 한다. 영상(0C3nXlwaxIs)에서 AI 브라우저가 하던 일을 스튜디오가 한다.

지키는 것
- 로그인은 대표님이 그 창에서 직접 한다. 비밀번호·인증 번호는 프로그램이 넣지 않는다.
- 로그인 정보(브라우저 기록)는 secrets/<묶음>/naver_browser 에만 둔다.
- 자동화 감지를 피하는 장치는 쓰지 않는다. 네이버가 막으면 '글만 준비'로 돌아가 대표님이 붙여 넣는다.
- 네이버 운영정책은 허락 없는 자동화로 기계적인 글을 반복해 올리는 것을 이용 제한 사유로 본다.
  그래서 기본값은 '임시저장까지'이고, 하루 한두 편 정도로 쓴다.

브라우저 조작은 playwright(파이썬 꾸러미)로 한다. 처음 한 번 '블로그 자동 준비'를 누르면 설치한다
(엣지가 있으면 브라우저는 따로 내려받지 않는다).
"""
from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

PIP_SPEC = "playwright>=1.47,<2"
LOGIN_URL = "https://nid.naver.com/nidlogin.login?mode=form&url=https%3A%2F%2Fblog.naver.com%2F"
WRITE_URLS = ("https://blog.naver.com/{bid}/postwrite", "https://blog.naver.com/{bid}?Redirect=Write&")
MARK = "〔사진{n}〕"                       # 본문에 먼저 적어 두었다가 그 자리에 사진을 넣는 표시
KEEP_HINT = ("로그인은 됐는데 '로그인 상태 유지'가 꺼져 있어서 창을 닫으면 로그인이 풀려요. "
             "'로그인 창 띄우기'를 다시 누르고, 로그인 단추 아래 '로그인 상태 유지'를 체크해서 로그인해 주세요.")
LOGGED_OUT = ("네이버 로그인이 풀려 있어요. 올리기 화면에서 '로그인 창 띄우기'를 눌러 "
              "'로그인 상태 유지'를 체크하고 다시 로그인해 주세요.")
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()

# 글쓰기 화면(스마트에디터 ONE)에서 찾는 자리. 화면이 바뀌어도 하나는 맞게 여러 개를 차례로 본다.
SEL = {
    "editor": [".se-content", ".se-documentTitle", ".se-component"],
    "title": [".se-documentTitle .se-text-paragraph", ".se-title-text .se-text-paragraph", ".se-documentTitle"],
    "body": [".se-component.se-text .se-text-paragraph", ".se-section-text .se-text-paragraph"],
    "resume_cancel": [".se-popup-button-cancel"],
    "help_close": [".se-help-panel-close-button", "button[class*='help'][class*='close']"],
    "photo": ["button.se-image-toolbar-button", "button[data-name='image']", "button[data-log='dot.img']",
              "li.se-toolbar-item-image button"],
    "image": [".se-component.se-image"],
    "save": ["button[class*='save_btn']"],
    "publish": ["button[class*='publish_btn']"],
    "confirm": ["button[class*='confirm_btn']"],
    "category": ["button[class*='selectbox_button']", "[class*='option_category'] button", "[class*='category'] button"],
    "public": ["input#open_public", "label[for='open_public']"],
}


class BlogError(RuntimeError):
    pass


# ---------------------------------------------------------------------- 준비 상태
def installed() -> bool:
    try:
        importlib.invalidate_caches()
        importlib.import_module("playwright.sync_api")
        return True
    except Exception:
        return False


def _edge_or_chrome() -> str:
    """쓸 브라우저(msedge/chrome). 없으면 ""(그때는 playwright 의 크로미움을 내려받는다)."""
    if os.name != "nt":
        return ""
    env = os.environ
    for base in (env.get("ProgramFiles(x86)"), env.get("ProgramFiles"), env.get("LOCALAPPDATA")):
        if base and (Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe").exists():
            return "msedge"
    for base in (env.get("ProgramFiles"), env.get("ProgramFiles(x86)"), env.get("LOCALAPPDATA")):
        if base and (Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe").exists():
            return "chrome"
    return ""


def profile_dir(paths: Any) -> Path:
    return Path(paths.tokens) / "naver_browser"


def _status_file(paths: Any) -> Path:
    return Path(paths.data) / "naver_blog.json"


def read_status(paths: Any) -> dict[str, Any]:
    try:
        d = json.loads(_status_file(paths).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write_status(paths: Any, **kw: Any) -> None:
    f = _status_file(paths)
    cur = read_status(paths)
    cur.update(kw)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def status(paths: Any) -> dict[str, Any]:
    st = read_status(paths)
    return {"installed": installed(), "browser": _edge_or_chrome() or "크로미움",
            "profile": profile_dir(paths).exists(), "logged_in": bool(st.get("logged_in")),
            "checked_at": str(st.get("checked_at") or ""), "last_error": str(st.get("last_error") or ""),
            "busy": _lock(paths).locked()}


def _lock(paths: Any) -> threading.Lock:
    key = str(profile_dir(paths))
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


# ---------------------------------------------------------------------- 설치
def _python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return str(exe.parent / "python.exe")      # 출력을 받으려고(창은 띄우지 않는다)
    return str(exe)


def _run(cmd: list[str], timeout: int) -> tuple[int, str]:
    from .. import media

    try:                                                # 검은 창이 뜨지 않게(pythonw 로 돌 때)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, **media.no_window())
    except subprocess.TimeoutExpired:
        return 1, "시간이 너무 오래 걸려서 멈췄어요."
    except OSError as e:
        return 1, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def install(step: Callable[[float, str], None] | None = None) -> str:
    """playwright 를 설치한다(이미 있으면 건너뛴다). 엣지·크롬이 없을 때만 크로미움을 내려받는다."""
    say = step or (lambda p, t: None)
    if not installed():
        say(0.1, "블로그 자동 글쓰기 도구(playwright)를 설치하는 중이에요(1~3분)")
        code, out = _run([_python(), "-m", "pip", "install", "--disable-pip-version-check", "--no-input", PIP_SPEC], 900)
        if code != 0 or not installed():
            tail = " / ".join([ln for ln in out.strip().splitlines() if ln.strip()][-3:])[:300]
            raise BlogError("설치하지 못했어요. 인터넷 연결을 확인하고 다시 눌러 주세요." + (f" ({tail})" if tail else ""))
    if not _edge_or_chrome():
        say(0.6, "엣지·크롬이 없어서 브라우저(크로미움)를 내려받는 중이에요")
        code, out = _run([_python(), "-m", "playwright", "install", "chromium"], 1200)
        if code != 0:
            raise BlogError("브라우저를 내려받지 못했어요. 엣지나 크롬을 설치한 뒤 다시 눌러 주세요.")
    say(1.0, "준비됐어요")
    return "ok"


# ---------------------------------------------------------------------- 넣을 순서 만들기(시험할 수 있게 브라우저와 떼어 둔다)
def plan(title: str, blocks: list[dict[str, Any]], tags: list[str]) -> dict[str, Any]:
    """블로그 조각을 글쓰기 화면에 넣을 순서로 바꾼다.

    본문 줄: ("line", 글) · ("bold", 글) · ("blank",) · ("photo", n)  — 사진은 표시 글(MARK)로 먼저 적고 나중에 바꾼다.
    """
    lines: list[tuple[Any, ...]] = []
    photos: list[str] = []

    def blank() -> None:
        if lines and lines[-1] != ("blank",):
            lines.append(("blank",))

    for b in blocks:
        t = b.get("type")
        if t == "heading":
            blank()
            lines.append(("bold", "■ " + str(b.get("text") or "").strip()))
        elif t == "text":
            for ln in str(b.get("text") or "").split("\n"):
                if ln.strip():
                    lines.append(("line", ln.strip()))
            blank()
        elif t == "quote":
            rows = [x.strip() for x in str(b.get("text") or "").split("\n") if x.strip()]
            for i, ln in enumerate(rows):
                lines.append(("bold", ln) if i == 0 else ("line", ("✔ " + ln) if not ln[:1] in "✔✅•-" else ln))
            blank()
        elif t == "list":
            for it in b.get("items") or []:
                lines.append(("line", "• " + str(it).strip()))
            blank()
        elif t == "image" and b.get("file"):
            photos.append(str(b["file"]))
            lines.append(("photo", len(photos)))
            blank()
    tag_line = " ".join("#" + re.sub(r"[\s#,]+", "", t) for t in tags if re.sub(r"[\s#,]+", "", t))[:600]
    if tag_line:
        blank()
        lines.append(("tags", tag_line))
    while lines and lines[-1] == ("blank",):
        lines.pop()
    return {"title": str(title or "").strip()[:100], "lines": lines, "photos": photos}


# ---------------------------------------------------------------------- 브라우저 조작
class Writer:
    """한 번 쓰고 닫는다. log(글) 로 한 일을 남긴다."""

    def __init__(self, paths: Any, log: Callable[[str], None] | None = None):
        self.paths = paths
        self.log = log or (lambda t: None)
        self.steps: list[str] = []

    def _say(self, text: str) -> None:
        self.steps.append(text)
        self.log(text)

    def _open(self, pw: Any) -> Any:
        d = profile_dir(self.paths)
        d.mkdir(parents=True, exist_ok=True)
        kw: dict[str, Any] = {"headless": False, "locale": "ko-KR", "viewport": {"width": 1300, "height": 900}}
        ch = _edge_or_chrome()
        if ch:
            kw["channel"] = ch
        try:
            return pw.chromium.launch_persistent_context(str(d), **kw)
        except Exception as e:
            text = str(e)
            if "user data directory is already in use" in text.lower() or "lock" in text.lower():
                raise BlogError("블로그용 브라우저 창이 이미 열려 있어요. 그 창을 닫고 다시 눌러 주세요.") from None
            raise BlogError(f"브라우저를 열지 못했어요: {text[:200]}") from None

    @staticmethod
    def _logged_in(ctx: Any) -> bool:
        try:
            names = {c.get("name") for c in ctx.cookies(["https://www.naver.com", "https://blog.naver.com"])}
        except Exception:
            return False
        return "NID_AUT" in names and "NID_SES" in names

    @staticmethod
    def _kept(ctx: Any) -> bool:
        """'로그인 상태 유지'로 로그인했는지(창을 닫아도 로그인이 남는 쿠키인지). 0.5.2 첫 실행에서 찾은 문제."""
        try:
            cookies = ctx.cookies(["https://www.naver.com"])
        except Exception:
            return False
        return any(c.get("name") == "NID_AUT" and float(c.get("expires") or -1) > time.time() + 86400 for c in cookies)

    # -------------------------------------------------------------- 로그인(대표님이 직접)
    def login(self, wait_seconds: int = 420, step: Callable[[float, str], None] | None = None) -> bool:
        say = step or (lambda p, t: None)
        from playwright.sync_api import sync_playwright   # 설치한 뒤에만 부른다

        lock = _lock(self.paths)
        if not lock.acquire(blocking=False):
            raise BlogError("블로그 창이 이미 일하는 중이에요. 끝난 뒤에 다시 눌러 주세요.")
        try:
            with sync_playwright() as pw:
                ctx = self._open(pw)
                try:
                    if self._logged_in(ctx):
                        _write_status(self.paths, logged_in=True, checked_at=_now(), last_error="")
                        say(1.0, "이미 로그인돼 있어요")
                        return True
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
                    say(0.2, "PC에 뜬 네이버 창에서 '로그인 상태 유지'를 체크하고 직접 로그인해 주세요(아이디·비밀번호는 대표님이 넣어요)")
                    end = time.time() + wait_seconds
                    while time.time() < end:
                        if self._logged_in(ctx):
                            page.wait_for_timeout(1500)
                            if not self._kept(ctx):
                                _write_status(self.paths, logged_in=False, checked_at=_now(), last_error=KEEP_HINT)
                                raise BlogError(KEEP_HINT)
                            _write_status(self.paths, logged_in=True, checked_at=_now(), last_error="")
                            say(1.0, "로그인을 확인했어요(로그인 상태 유지). 이제 블로그 글을 자동으로 넣을 수 있어요")
                            return True
                        if page.is_closed():
                            break
                        page.wait_for_timeout(2000)
                    _write_status(self.paths, logged_in=False, checked_at=_now())
                    return False
                finally:
                    try:
                        ctx.close()
                    except Exception:
                        pass
        finally:
            lock.release()

    # -------------------------------------------------------------- 글쓰기
    def write(self, blog_id: str, title: str, blocks: list[dict[str, Any]], tags: list[str], base: Path,
              mode: str = "draft", step: Callable[[float, str], None] | None = None,
              shot: Path | None = None, category: str = "") -> dict[str, Any]:
        """글을 넣고 임시저장(draft) 또는 발행(publish)한다. {"state": "draft"|"posted", "url", "steps", "missing"}
        category: 발행할 때 고를 카테고리 이름(2026-12-08). 고르지 못하면 발행하지 않고 멈춘다."""
        say = step or (lambda p, t: None)
        if not re.fullmatch(r"[A-Za-z0-9_-]{3,40}", blog_id or ""):
            raise BlogError("네이버 블로그 아이디가 없어요. 올리기 화면의 블로그 칸에 blog.naver.com/ 뒤의 아이디를 적어 주세요.")
        todo = plan(title, blocks, tags)
        from playwright.sync_api import sync_playwright

        lock = _lock(self.paths)
        if not lock.acquire(blocking=False):
            raise BlogError("블로그 창이 이미 일하는 중이에요(로그인 창이 열려 있으면 닫아 주세요).")
        try:
            with sync_playwright() as pw:
                ctx = self._open(pw)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                try:
                    if not self._logged_in(ctx):
                        _write_status(self.paths, logged_in=False, checked_at=_now(), last_error=LOGGED_OUT)
                        raise BlogError(LOGGED_OUT)
                    say(0.08, "글쓰기 화면을 여는 중이에요")
                    fr = self._editor(page, blog_id)
                    self._dismiss(page, fr)
                    say(0.15, "제목을 넣는 중이에요")
                    self._title(page, fr, todo["title"])
                    say(0.22, "본문을 넣는 중이에요")
                    self._body(page, fr, todo["lines"])
                    missing = self._photos(page, fr, todo["photos"], base, say)
                    if mode == "publish":
                        say(0.9, "발행하는 중이에요")
                        url = self._publish(page, fr, category, shot)
                        result = {"state": "posted", "url": url}
                    else:
                        say(0.9, "임시저장하는 중이에요")
                        self._save(page, fr)
                        result = {"state": "draft", "url": ""}
                    _write_status(self.paths, logged_in=True, checked_at=_now(), last_error="")
                    return {**result, "steps": self.steps, "missing": missing}
                except BlogError as e:
                    self._shot(page, shot)
                    _write_status(self.paths, last_error=str(e)[:300], checked_at=_now())
                    raise
                except Exception as e:
                    self._shot(page, shot)
                    text = f"{type(e).__name__}: {str(e)[:200]}"
                    _write_status(self.paths, last_error=text, checked_at=_now())
                    raise BlogError("글쓰기 화면에서 멈췄어요(" + text + "). 네이버 화면이 바뀌었을 수 있어요. "
                                    "'글 복사'로 붙여 넣어 주세요.") from None
                finally:
                    try:
                        ctx.close()
                    except Exception:
                        pass
        finally:
            lock.release()

    # -------------------------------------------------------------- 작은 조각들
    def _shot(self, page: Any, shot: Path | None) -> None:
        if shot is None:
            return
        try:
            shot.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(shot))
        except Exception:
            pass

    def _first(self, fr: Any, key: str, timeout: int = 0) -> Any | None:
        end = time.time() + timeout / 1000
        while True:
            for sel in SEL[key]:
                try:
                    loc = fr.locator(sel)
                    if loc.count():
                        return loc.first
                except Exception:
                    continue
            if time.time() >= end:
                return None
            time.sleep(0.4)

    def _editor(self, page: Any, blog_id: str) -> Any:
        for url in WRITE_URLS:
            page.goto(url.format(bid=blog_id), wait_until="domcontentloaded", timeout=60000)
            if "nidlogin" in page.url:
                raise BlogError("네이버 로그인이 풀려 있어요. '네이버 로그인'을 눌러 다시 로그인해 주세요.")
            end = time.time() + 30
            while time.time() < end:
                for fr in page.frames:
                    try:
                        if any(fr.locator(s).count() for s in SEL["editor"]):
                            self._say("글쓰기 화면을 열었어요")
                            return fr
                    except Exception:
                        continue
                page.wait_for_timeout(700)
        raise BlogError("글쓰기 화면을 찾지 못했어요. 블로그 아이디가 맞는지, 그 아이디로 로그인했는지 확인해 주세요.")

    def _dismiss(self, page: Any, fr: Any) -> None:
        page.wait_for_timeout(1500)
        btn = self._first(fr, "resume_cancel")
        if btn is not None:
            try:
                btn.click(timeout=3000)
                self._say("'작성 중인 글' 안내는 닫고 새 글로 시작했어요")
            except Exception:
                pass
        btn = self._first(fr, "help_close")
        if btn is not None:
            try:
                btn.click(timeout=3000)
            except Exception:
                pass

    def _title(self, page: Any, fr: Any, title: str) -> None:
        box = self._first(fr, "title", 15000)
        if box is None:
            raise BlogError("제목 칸을 찾지 못했어요.")
        box.click(timeout=8000)
        page.keyboard.insert_text(title)
        self._say("제목을 넣었어요")

    def _body(self, page: Any, fr: Any, lines: list[tuple[Any, ...]]) -> None:
        box = self._first(fr, "body", 8000)
        if box is not None:
            box.click(timeout=8000)
        else:                                      # 본문 칸이 안 보이면 제목 끝에서 Enter 로 내려간다
            page.keyboard.press("End")
            page.keyboard.press("Enter")
        first = True
        for item in lines:
            kind = item[0]
            if not first:
                page.keyboard.press("Enter")
            first = False
            if kind == "blank":
                continue
            if kind == "bold":
                page.keyboard.press("Control+B")
                page.keyboard.insert_text(item[1])
                page.keyboard.press("Control+B")
            elif kind == "photo":
                page.keyboard.insert_text(MARK.format(n=item[1]))
            elif kind == "tags":
                for t in str(item[1]).split():           # 본문의 #태그는 띄어쓰기를 쳐야 태그가 된다
                    page.keyboard.insert_text(t)
                    page.keyboard.press("Space")
            else:
                page.keyboard.insert_text(str(item[1]))
            page.wait_for_timeout(30)
        self._say("본문을 넣었어요")

    def _photos(self, page: Any, fr: Any, photos: list[str], base: Path,
                say: Callable[[float, str], None]) -> list[int]:
        missing: list[int] = []
        for n, name in enumerate(photos, 1):
            f = (base / name).resolve()
            say(0.25 + 0.6 * n / max(1, len(photos)), f"사진 {n}/{len(photos)}장을 넣는 중이에요")
            mark = MARK.format(n=n)
            try:
                if not f.is_file():
                    raise FileNotFoundError(name)
                para = fr.locator(".se-text-paragraph", has_text=mark).first
                para.click(timeout=6000)
                page.keyboard.press("End")
                for _ in range(len(mark)):
                    page.keyboard.press("Backspace")
                before = fr.locator(SEL["image"][0]).count()
                btn = self._first(fr, "photo", 5000)
                if btn is None:
                    raise BlogError("사진 단추를 찾지 못했어요")
                with page.expect_file_chooser(timeout=15000) as fc:
                    btn.click(timeout=6000)
                fc.value.set_files(str(f))
                end = time.time() + 45
                while time.time() < end and fr.locator(SEL["image"][0]).count() <= before:
                    page.wait_for_timeout(600)
                if fr.locator(SEL["image"][0]).count() <= before:
                    raise BlogError("사진이 올라가지 않았어요")
                page.wait_for_timeout(800)
            except Exception as e:
                missing.append(n)
                self._say(f"사진 {n}번은 넣지 못했어요({type(e).__name__})")
                try:                                       # 남은 표시 글은 지운다
                    left = fr.locator(".se-text-paragraph", has_text=mark)
                    if left.count():
                        left.first.click(timeout=3000)
                        page.keyboard.press("End")
                        for _ in range(len(mark)):
                            page.keyboard.press("Backspace")
                except Exception:
                    pass
        if photos:
            self._say(f"사진 {len(photos) - len(missing)}/{len(photos)}장을 넣었어요")
        return missing

    def _save(self, page: Any, fr: Any) -> None:
        btn = self._first(fr, "save", 8000)
        if btn is None:
            raise BlogError("임시저장 단추를 찾지 못했어요. 창에서 '저장'을 직접 눌러 주세요.")
        btn.click(timeout=8000)
        page.wait_for_timeout(3000)
        self._say("임시저장했어요(네이버 블로그 앱·글쓰기 화면의 '임시저장 글'에 있어요)")

    def _publish(self, page: Any, fr: Any, category: str = "", shot: Path | None = None) -> str:
        btn = self._first(fr, "publish", 8000)
        if btn is None:
            raise BlogError("발행 단추를 찾지 못했어요.")
        btn.click(timeout=8000)
        page.wait_for_timeout(1500)
        if category:
            self._pick_category(page, fr, category, shot)
        self._open_public(page, fr)
        ok = self._first(fr, "confirm", 8000)
        if ok is None:
            raise BlogError("발행 확인 단추를 찾지 못했어요. 창에서 '발행'을 직접 눌러 주세요.")
        ok.click(timeout=8000)
        end = time.time() + 40
        while time.time() < end:
            url = page.url
            if re.search(r"blog\.naver\.com/[A-Za-z0-9_-]+/\d{6,}|logNo=\d+", url):
                self._say("발행했어요")
                return url
            page.wait_for_timeout(800)
        self._say("발행 단추를 눌렀어요(주소는 확인하지 못했어요)")
        return ""


    # -------------------------------------------------------------- 발행 창: 카테고리 · 공개 설정(2026-12-08)
    def _category_button(self, fr: Any) -> Any | None:
        for sel in SEL["category"]:
            try:
                loc = fr.locator(sel)
                for i in range(loc.count()):
                    if loc.nth(i).is_visible():
                        return loc.nth(i)
            except Exception:
                continue
        return None

    @staticmethod
    def _category_checked(fr: Any, want: str) -> bool:
        q = want.replace("\\", "\\\\").replace("'", "\\'")
        try:
            box = fr.locator(f"input[id$='_{q}']")
            return bool(box.count()) and box.first.is_checked()
        except Exception:
            return False

    @staticmethod
    def _text(loc: Any) -> str:
        try:
            return re.sub(r"\s+", " ", loc.inner_text(timeout=2000) or "").strip()
        except Exception:
            return ""

    def _pick_category(self, page: Any, fr: Any, want: str, shot: Path | None) -> None:
        """발행 창에서 카테고리를 고른다. 고르지 못하면 발행하지 않는다(다른 카테고리로 올라가지 않게)."""
        btn = self._category_button(fr)
        if btn is not None and want in self._text(btn):
            self._say(f"카테고리: {want}")
            return
        if btn is not None:
            try:
                btn.click(timeout=5000)
                page.wait_for_timeout(800)
                # 목록 칸은 <input id="14_퀵이야기"><label for="14_퀵이야기">… 하위 카테고리는 글씨 앞에 숨은 '하위 카테고리'가
                # 붙어 있어서 글씨로 정확히 찾으면 못 찾는다(12/8 마리오퀵 블로그). label 의 for 끝 이름으로 고른다.
                q = want.replace("\\", "\\\\").replace("'", "\\'")
                lab = fr.locator(f"label[for$='_{q}']")
                if lab.count():
                    lab.first.click(timeout=5000)
                else:
                    opts = fr.get_by_text(want, exact=True)
                    for i in range(opts.count()):
                        o = opts.nth(i)
                        if o.is_visible():
                            o.click(timeout=5000)
                            break
                page.wait_for_timeout(800)
            except Exception:
                pass
            if self._category_checked(fr, want):
                self._say(f"카테고리를 '{want}'(으)로 골랐어요")
                return
            btn = self._category_button(fr) or btn
            if want in self._text(btn):
                self._say(f"카테고리를 '{want}'(으)로 골랐어요")
                return
        self._dump(fr, shot)
        raise BlogError(f"발행 창에서 카테고리 '{want}'를 고르지 못해 발행하지 않았어요. "
                        "블로그 카테고리 이름이 맞는지 확인해 주세요.")

    def _open_public(self, page: Any, fr: Any) -> None:
        """공개 설정을 '전체공개'로. 단추를 못 찾으면 네이버 기본값 그대로 두고 알린다."""
        try:
            radio = fr.locator(SEL["public"][0])
            if radio.count():
                if not radio.first.is_checked():
                    lab = fr.locator(SEL["public"][1])
                    (lab.first if lab.count() else radio.first).click(timeout=5000)
                    page.wait_for_timeout(500)
                self._say("공개 설정: 전체공개" if radio.first.is_checked() else "전체공개로 바꾸지 못했어요")
                return
            lab = fr.get_by_text("전체공개", exact=True)
            for i in range(lab.count()):
                if lab.nth(i).is_visible():
                    lab.nth(i).click(timeout=5000)
                    self._say("공개 설정: 전체공개")
                    return
        except Exception:
            pass
        self._say("공개 설정 단추를 찾지 못했어요(네이버 기본값으로 발행)")

    @staticmethod
    def _dump(fr: Any, shot: Path | None) -> None:
        """발행 창을 고치는 데 쓰려고 화면 HTML을 멈춘 화면 사진 옆에 남긴다."""
        if shot is None:
            return
        try:
            shot.parent.mkdir(parents=True, exist_ok=True)
            shot.with_suffix(".html").write_text(fr.content(), encoding="utf-8")
        except Exception:
            pass


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")
