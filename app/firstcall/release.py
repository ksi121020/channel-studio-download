"""배포판: 다른 사람이 설치 파일로 받아 각자 쓰는 판(2026-12-11 대표님 지시).

- 대표님 PC 판과 코드는 같다. 프로그램 폴더에 release.json 이 있으면 배포판이고, 없으면 지금까지처럼 대표님 PC 판이다.
- 배포판은 대표님의 키·채널·영상·설정을 하나도 갖고 있지 않다. 처음 켜면 빈 상태에서 '처음 설정'을 화면 순서대로 안내한다
  (자기 키 넣기 → 자기 구글 프로젝트로 유튜브 연결 → 자기 메타 앱으로 인스타·페북 연결 → 채널 만들기).
- 쓰는 비용(Claude·제미니·일레븐랩스)은 각자 자기 키로 낸다. 대표님은 다른 사람이 쓰는 걸 보지 않는다
  (프로그램이 밖으로 보내는 것은 '새 판이 있는지' 묻는 요청 하나뿐이다).
- 새 판은 깃허브 공개 저장소의 릴리스에 올린다. 프로그램은 latest.json 을 보고 새 판이 있으면 받아서,
  하던 일이 없을 때 스스로 바꾸고 다시 켠다. 사용자 자료(data·secrets·bundles·output·.env·config.yaml …)는 건드리지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .config import ROOT

RELEASE_FILE = "release.json"
# 업데이트가 건드리지 않는 사용자 자리(맨 위 이름). release.json 은 새 판 것으로 바꾼다.
USER_TOP = {"data", "secrets", "bundles", "output", "logs", "backup", "update", ".venv", ".env", "config.yaml",
            "topics.csv", "memos.txt", ".git", ".github"}
USER_SUB = ("assets/footage", "assets/bgm")
VERSION_RE = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_ZIP = 400 * 1024 ** 2
FIRST_CHECK = 90            # 초: 켠 뒤 처음 새 판을 보는 때
CHECK_EVERY = 6 * 3600      # 초: 그 뒤로 새 판을 보는 간격
TIMEOUT = (15, 120)


class UpdateError(RuntimeError):
    """화면에 그대로 보여 줄 안내 문구."""


# ---------------------------------------------------------------------- 배포판인지
def info(root: Path | None = None) -> dict[str, Any]:
    """release.json 내용. 대표님 PC 판(파일 없음)이면 빈 dict."""
    p = Path(root or ROOT) / RELEASE_FILE
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def is_release(root: Path | None = None) -> bool:
    return bool(info(root))


def vtuple(v: Any) -> tuple[int, ...]:
    s = str(v or "").strip()
    if not VERSION_RE.fullmatch(s):
        return (0, 0, 0)
    return tuple(int(x) for x in s.split("."))


def newer(a: Any, b: Any) -> bool:
    """a 가 b 보다 새 판인지."""
    return vtuple(a) > vtuple(b)


# ---------------------------------------------------------------------- 처음 깔았을 때 만드는 사용자 파일
def ensure_user_files(root: Path | None = None) -> list[str]:
    """배포판을 처음 켤 때 사용자 파일(설정·주제표·메모)이 없으면 빈 것으로 만든다. 이미 있으면 그대로 둔다.
    첫 채널은 '일반 정보 채널' 틀로 시작하고, 처음 설정 마지막 단계에서 이름과 틀을 고른다."""
    from . import bundles as B

    root = Path(root or ROOT)
    made: list[str] = []
    cfg = root / "config.yaml"
    if not cfg.exists():
        cfg.write_text(B._config_text("내 채널", "general"), encoding="utf-8")
        made.append("config.yaml")
    topics = root / "topics.csv"
    if not topics.exists():
        topics.write_text(B.TOPICS_HEADER, encoding="utf-8")
        made.append("topics.csv")
    memos = root / "memos.txt"
    if not memos.exists():
        memos.write_text(B.MEMOS["general"], encoding="utf-8")
        made.append("memos.txt")
    for sub, note in (("assets/footage", "여기에_세로영상을_넣으세요.txt"), ("assets/bgm", "여기에_배경음악을_넣으세요.txt")):
        d = root / sub
        d.mkdir(parents=True, exist_ok=True)
        if not any(d.iterdir()):
            (d / note).write_text("이 채널 영상에 쓸 파일을 이 폴더에 넣으면 프로그램이 골라 써요.\n", encoding="utf-8")
    return made


# ---------------------------------------------------------------------- 새 판 확인·받기
def _get(url: str, **kw: Any) -> Any:
    import requests

    return requests.get(url, timeout=TIMEOUT, headers={"User-Agent": f"ChannelStudio/{__version__}"}, **kw)


def fetch_latest(url: str) -> dict[str, Any]:
    """latest.json 을 받아 모양을 확인한다. {"version","zip","sha256","size","notes"}"""
    if not str(url or "").startswith("https://"):
        raise UpdateError("새 판을 확인할 주소가 없어요(release.json 의 update_url).")
    try:
        r = _get(url)
    except Exception as e:
        raise UpdateError(f"새 판을 확인하지 못했어요(인터넷 연결: {type(e).__name__}).") from e
    if r.status_code != 200:
        raise UpdateError(f"새 판을 확인하지 못했어요(HTTP {r.status_code}).")
    try:
        data = r.json()
    except ValueError as e:
        raise UpdateError("새 판 정보(latest.json)를 읽지 못했어요.") from e
    ver, zurl, sha = str(data.get("version") or ""), str(data.get("zip") or ""), str(data.get("sha256") or "").lower()
    try:
        size = int(data.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    if not VERSION_RE.fullmatch(ver) or not zurl.startswith("https://") or not SHA_RE.fullmatch(sha) \
            or not (0 < size <= MAX_ZIP):
        raise UpdateError("새 판 정보(latest.json)의 모양이 맞지 않아요.")
    return {"version": ver, "zip": zurl, "sha256": sha, "size": size, "notes": str(data.get("notes") or "")[:4000]}


def download(latest: dict[str, Any], folder: Path, step: Callable[[str], None] | None = None) -> Path:
    """새 판 zip 을 받아 크기와 지문(sha256)을 확인한다. 하나라도 다르면 지우고 멈춘다."""
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"ChannelStudio-{latest['version']}.zip"
    part = out.with_suffix(".part")
    try:
        r = _get(latest["zip"], stream=True)
        if r.status_code != 200:
            raise UpdateError(f"새 판 파일을 받지 못했어요(HTTP {r.status_code}).")
        h = hashlib.sha256()
        got = 0
        with open(part, "wb") as f:
            for chunk in r.iter_content(1024 * 256):
                if not chunk:
                    continue
                got += len(chunk)
                if got > latest["size"]:
                    raise UpdateError("새 판 파일이 알려 준 크기보다 커요. 받지 않았어요.")
                h.update(chunk)
                f.write(chunk)
        if got != latest["size"] or h.hexdigest() != latest["sha256"]:
            raise UpdateError("받은 새 판 파일이 깨졌거나 바뀌었어요(크기·지문이 달라요). 받지 않았어요.")
        part.replace(out)
        if step:
            step(f"새 판 {latest['version']} 파일을 받았어요({got / 1_000_000:.1f}MB)")
        return out
    except UpdateError:
        part.unlink(missing_ok=True)
        raise
    except Exception as e:
        part.unlink(missing_ok=True)
        raise UpdateError(f"새 판 파일을 받지 못했어요({type(e).__name__}).") from e


# ---------------------------------------------------------------------- 바꾸기
def _user_area(rel: str) -> bool:
    top = rel.split("/", 1)[0]
    return top in USER_TOP or any(rel == s or rel.startswith(s + "/") for s in USER_SUB)


def members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """새 판 zip 에서 바꿀 파일. 위험한 이름(절대 경로·.. ·사용자 자리)이 하나라도 있으면 통째로 받지 않는다."""
    out = []
    for zi in zf.infolist():
        name = zi.filename.replace("\\", "/")
        if zi.is_dir():
            continue
        parts = [p for p in name.split("/") if p]
        if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in parts or not parts:
            raise UpdateError(f"새 판 파일 안에 이상한 경로가 있어요: {name[:80]}")
        rel = "/".join(parts)
        if _user_area(rel):
            raise UpdateError(f"새 판 파일이 사용자 자료 자리를 건드리려고 해요: {rel[:80]}")
        out.append(zi)
    names = {"/".join(p for p in zi.filename.replace("\\", "/").split("/") if p) for zi in out}
    if "firstcall/__init__.py" not in names or RELEASE_FILE not in names:
        raise UpdateError("새 판 파일에 프로그램이 들어 있지 않아요.")
    return out


def apply(root: Path, zip_path: Path, step: Callable[[str], None] | None = None) -> dict[str, Any]:
    """받은 새 판으로 프로그램 파일을 바꾼다. 바꾸기 전 파일은 backup/update-<옛 판>-<시각>/ 에 남기고,
    중간에 실패하면 되돌린다. 돌려주는 값: {"version","files","requirements": 부품 목록이 바뀌었는지}"""
    root = Path(root)
    say = step or (lambda _t: None)
    with zipfile.ZipFile(zip_path) as zf:
        items = members(zf)
        new_info = json.loads(zf.read(RELEASE_FILE).decode("utf-8-sig"))
        ver = str(new_info.get("version") or "")
        if not VERSION_RE.fullmatch(ver):
            raise UpdateError("새 판 파일의 판 번호를 읽지 못했어요.")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = root / "backup" / f"update-{__version__}-{stamp}"
        old_req = (root / "requirements.txt").read_bytes() if (root / "requirements.txt").exists() else b""
        done: list[tuple[Path, Path | None]] = []          # (바꾼 파일, 남겨 둔 옛 파일 또는 None=새로 생긴 파일)
        try:
            for zi in items:
                rel = "/".join(p for p in zi.filename.replace("\\", "/").split("/") if p)
                dst = root / rel
                data = zf.read(zi)
                if dst.exists() and dst.read_bytes() == data:
                    continue
                keep = None
                if dst.exists():
                    keep = backup / rel
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, keep)
                dst.parent.mkdir(parents=True, exist_ok=True)
                tmp = dst.with_name(dst.name + ".new")
                tmp.write_bytes(data)
                os.replace(tmp, dst)
                done.append((dst, keep))
        except Exception as e:
            for dst, keep in reversed(done):        # 바꾸던 중에 멈추면 옛 파일로 되돌린다
                try:
                    if keep is not None:
                        shutil.copy2(keep, dst)
                    else:
                        dst.unlink(missing_ok=True)
                except OSError:
                    pass
            raise UpdateError(f"새 판으로 바꾸다가 멈춰서 되돌렸어요({type(e).__name__}: {str(e)[:120]}).") from e
    new_req = (root / "requirements.txt").read_bytes() if (root / "requirements.txt").exists() else b""
    say(f"새 판 {ver}으로 파일 {len(done)}개를 바꿨어요")
    return {"version": ver, "files": len(done), "requirements": old_req != new_req, "backup": str(backup)}


def restart(root: Path, port: int, requirements: bool) -> None:
    """새 판으로 다시 켠다. 부품 목록이 바뀌었으면(requirements) 지금 프로그램이 꺼진 뒤 부품을 깔고 켜는
    도우미(scripts/update_after.ps1)를 띄운다(윈도우는 쓰고 있는 부품 파일을 바꿀 수 없어서)."""
    from .media import no_window

    env = dict(os.environ, FIRSTCALL_TAKEOVER="1", PYTHONUTF8="1")
    if requirements and os.name == "nt":
        helper = root / "scripts" / "update_after.ps1"
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(helper),
                          "-Root", str(root), "-WaitPid", str(os.getpid()), "-Port", str(port)],
                         cwd=str(root), env=env, close_fds=True, **no_window())
        return
    subprocess.Popen([sys.executable, "-m", "firstcall", "studio", "--no-window", "--port", str(port)],
                     cwd=str(root), env=env, close_fds=True, **no_window())


# ---------------------------------------------------------------------- 스튜디오 안에서 도는 업데이트
class Updater:
    """배포판에서만 돈다. 켠 뒤 90초, 그 뒤로 6시간마다 새 판을 보고, 하던 일이 없을 때 바꾸고 다시 켠다."""

    def __init__(self, root: Path, busy: Callable[[], bool], log: Any = None,
                 quit_fn: Callable[[], None] | None = None, port: Callable[[], int] | None = None):
        self.root = Path(root)
        self.busy = busy
        self.log = log
        self.quit_fn = quit_fn
        self.port = port or (lambda: 8765)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.state: dict[str, Any] = {"current": __version__, "latest": "", "notes": "", "status": "idle",
                                      "checked_at": "", "error": "", "auto": True}

    def _say(self, text: str) -> None:
        if self.log:
            try:
                self.log.info("[업데이트] %s", text)
            except Exception:
                pass

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {**self.state, "release": True}

    def check(self) -> dict[str, Any]:
        url = str(info(self.root).get("update_url") or "")
        try:
            latest = fetch_latest(url)
        except UpdateError as e:
            with self._lock:
                self.state.update(status="error", error=str(e), checked_at=datetime.now().isoformat(timespec="seconds"))
            return self.status()
        with self._lock:
            self.state.update(checked_at=datetime.now().isoformat(timespec="seconds"), error="",
                              latest=latest["version"], notes=latest["notes"],
                              status="available" if newer(latest["version"], __version__) else "latest")
            self._latest = latest
        return self.status()

    def install(self, force: bool = False) -> dict[str, Any]:
        """새 판으로 바꾸고 다시 켠다. 하던 일이 있으면 바꾸지 않는다(force 여도 같다)."""
        with self._lock:
            latest = getattr(self, "_latest", None)
            if not latest or not newer(latest["version"], __version__):
                raise UpdateError("바꿀 새 판이 없어요.")
            if self.state.get("status") == "installing":
                raise UpdateError("새 판으로 바꾸는 중이에요.")
            if self.busy():
                raise UpdateError("지금 돌고 있는 일이 있어요. 끝난 뒤에 바꿀게요.")
            self.state.update(status="installing", error="")
        try:
            z = download(latest, self.root / "update", self._say)
            res = apply(self.root, z, self._say)
        except UpdateError as e:
            with self._lock:
                self.state.update(status="error", error=str(e))
            raise
        with self._lock:
            self.state.update(status="restarting")
        self._say(f"{res['version']}(으)로 다시 켜요")
        restart(self.root, int(self.port()), bool(res["requirements"]))
        if res["requirements"] and self.quit_fn:      # 도우미가 부품을 깔고 다시 켠다. 지금 스튜디오는 끈다
            threading.Thread(target=lambda: (time.sleep(1.0), self.quit_fn()), daemon=True).start()
        return self.status()

    def run_forever(self) -> None:
        if self._stop.wait(FIRST_CHECK):
            return
        while not self._stop.is_set():
            st = self.check()
            if st.get("status") == "available" and st.get("auto"):
                try:
                    self.install()
                    return
                except UpdateError as e:
                    self._say(str(e))
            # 새 판이 있는데 일이 돌고 있었으면 10분 뒤에 다시 본다
            wait = 600 if self.status().get("status") in ("available", "error") else CHECK_EVERY
            if self._stop.wait(wait):
                return

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.run_forever, name="updater", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self._stop.set()
