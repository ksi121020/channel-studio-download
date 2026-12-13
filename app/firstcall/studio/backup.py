"""0.7.5 설정 백업(대표님 2026-12-13: "설정백업은 어디에 둬야해?" → 원드라이브에 날마다).

하루 한 번, 채널 설정·주제표·메모·채널 묶음 목록·회의 기록·영상 카드 기록·방향서·업로드 계획·성과 숫자를 zip 하나로 묶어
백업 폴더에 둔다. 14개까지 두고, 그보다 오래된 것은 지운다(이 프로그램이 만든 이름의 zip 만 지운다).

- 백업 폴더: 원드라이브가 있으면 원드라이브\\채널스튜디오_백업(PC가 고장 나도 클라우드에 남는다), 없으면 문서\\채널스튜디오_백업.
  연결 센터 '설정 백업'에서 다른 폴더로 바꿀 수 있다(스튜디오 폴더 안은 안 된다 — PC가 고장 나면 같이 없어지니까).
- 넣지 않는 것: 열쇠·토큰·로그인(.env, secrets 폴더), 휴대폰 출입증(devices.json), 알림 연결(notify.json),
  켜진 스튜디오 정보(session.json), 만든 영상·그림(output — 크고 다시 만들 수 있다), 목소리 목록 임시 파일, 사용료 기록.
- 실패하면 한 시간 뒤에 다시 하고, 사흘 넘게 못 했으면 알림을 하나 띄운다(휴대폰에는 한 번만).
"""
from __future__ import annotations

import json
import os
import re
import threading
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

FOLDER_NAME = "채널스튜디오_백업"
PREFIX = "채널스튜디오_설정백업_"
NAME_RE = re.compile(re.escape(PREFIX) + r"\d{8}-\d{4}\.zip")
GUIDE_NAME = "되돌리는_법.txt"
KEEP = 14
MAX_FILE = 20 * 1024 * 1024           # 한 파일이 20MB 를 넘으면 넣지 않는다(설정·기록은 훨씬 작다)
RETRY_SECONDS = 3600                  # 실패하면 한 시간 뒤에 다시
ALERT_DAYS = 3                        # 사흘 넘게 못 하면 알림
TOP_FILES = ("config.yaml", "memos.txt", "topics.csv")
DENY_NAMES = {"session.json", "devices.json", "notify.json", "backup.json", ".env", "naver_blog.json"}
DENY_WORDS = ("token", "secret", "cookie", "password", "credential", "session", "apikey", "api_key")
DENY_PARTS = {"secrets", "output", "logs", ".venv", "assets", "browser", "profile"}
INSIDE = "스튜디오 폴더 안에는 백업을 둘 수 없어요(PC가 고장 나면 같이 없어져요). 원드라이브나 다른 드라이브 폴더를 골라 주세요."
_lock = threading.RLock()


class BackupError(Exception):
    """화면에 그대로 보여 줄 수 있는 쉬운 말 오류."""


# ---------------------------------------------------------------------- 설정 파일(data\backup.json)
def settings_path(root: Path) -> Path:
    return Path(root) / "data" / "backup.json"


def load(root: Path) -> dict[str, Any]:
    try:
        d = json.loads(settings_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


def save(root: Path, d: dict[str, Any]) -> None:
    p = settings_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def default_folder() -> tuple[Path, str]:
    """(기본 백업 폴더, 어떤 곳인지). 원드라이브가 있으면 그 안, 없으면 문서 폴더."""
    for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        v = os.environ.get(env) or ""
        if v and Path(v).is_dir():
            return Path(v) / FOLDER_NAME, "원드라이브"
    docs = Path.home() / "Documents"
    return (docs if docs.is_dir() else Path.home()) / FOLDER_NAME, "문서 폴더"


def folder(root: Path, cfg: dict[str, Any] | None = None) -> Path:
    cfg = load(root) if cfg is None else cfg
    f = str(cfg.get("folder") or "").strip()
    return Path(f) if f else default_folder()[0]


def _inside(p: Path, root: Path) -> bool:
    try:
        return Path(p).resolve().is_relative_to(Path(root).resolve())
    except OSError:
        return False


def _cloud(p: Path) -> bool:
    low = str(p).lower()
    return any(w in low for w in ("onedrive", "google drive", "googledrive", "dropbox", "내 드라이브"))


def _parse(text: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(text or ""))
    except ValueError:
        return None
    return d.replace(tzinfo=None)


# ---------------------------------------------------------------------- 무엇을 넣나
def _ok(p: Path, root: Path) -> bool:
    name = p.name.lower()
    if name in DENY_NAMES or name.startswith("voice_library") or any(w in name for w in DENY_WORDS):
        return False
    try:
        rel = p.relative_to(root)
    except ValueError:
        return False
    if any(part.lower() in DENY_PARTS for part in rel.parts[:-1]):
        return False
    try:
        return p.is_file() and p.stat().st_size <= MAX_FILE
    except OSError:
        return False


def files(root: Path, ids: list[str]) -> list[tuple[Path, str]]:
    """백업에 넣을 파일과 zip 안의 이름(스튜디오 폴더 기준). 정해 둔 자리의 파일만 넣는다."""
    root = Path(root)
    out: list[tuple[Path, str]] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        if _ok(p, root):
            rel = p.relative_to(root).as_posix()
            if rel not in seen:
                seen.add(rel)
                out.append((p, rel))

    add(root / "bundles" / "bundles.json")
    homes = [root] + [root / "bundles" / b for b in ids if re.fullmatch(r"ch\d{2}", str(b))]
    for h in homes:
        for n in TOP_FILES:
            add(h / n)
        add(h / "data" / "state.json")
        sd = h / "data" / "studio"
        if sd.is_dir():
            for p in sorted(sd.rglob("*.json")):
                add(p)
    return out


def guide(now: datetime, count: int) -> str:
    return (
        f"채널 스튜디오 설정 백업 · {now:%Y-%m-%d %H:%M} · 파일 {count}개\n\n"
        "들어 있는 것: 채널 설정(config.yaml)·메모·주제표, 채널 묶음 목록, 회의 기록, 영상 카드 기록(대본·올린 기록), "
        "방향서, 업로드 계획, 썸네일 디자인, 성과 숫자.\n"
        "들어 있지 않은 것: 열쇠·토큰·로그인 정보(.env, secrets 폴더), 휴대폰 등록·알림 연결 정보, "
        "만든 영상·그림 파일(output 폴더 — 크고 다시 만들 수 있어요).\n\n"
        "되돌리는 법(PC를 바꿨거나 자료가 망가졌을 때)\n"
        "1. 스튜디오를 끕니다(잘 모르겠으면 Claude에게 부탁하세요).\n"
        "2. 지금 스튜디오 폴더의 data 폴더와 bundles 폴더를 다른 곳에 복사해 둡니다(혹시 몰라서).\n"
        "3. 이 zip을 풀어 나온 파일·폴더를 스튜디오 폴더(config.yaml 이 있는 폴더)에 같은 자리로 덮어씁니다.\n"
        "4. 스튜디오를 다시 켭니다. 열쇠·로그인은 연결 센터에서 다시 넣어야 할 수 있어요(대표님이 직접).\n"
        "잘 모르겠으면 Claude(스튜디오 방)에게 '설정 백업에서 되돌려 줘'라고 하세요.\n"
    )


# ---------------------------------------------------------------------- 만들기
def _zip_time(p: Path) -> tuple[int, int, int, int, int, int]:
    try:
        t = datetime.fromtimestamp(p.stat().st_mtime)
    except (OSError, ValueError, OverflowError):
        t = datetime.now()
    return (max(1980, t.year), t.month, t.day, t.hour, t.minute, t.second)


def _prune(dest: Path, keep: int) -> list[str]:
    """이 프로그램이 만든 이름의 zip 만, 최근 keep 개를 남기고 지운다. 하루 넘은 반쪽 파일(.part)도 치운다."""
    try:
        names = [p for p in dest.iterdir() if p.is_file()]
    except OSError:
        return []
    zips = sorted([p for p in names if NAME_RE.fullmatch(p.name)], key=lambda p: p.name)
    gone = []
    for p in zips[:-keep] if keep > 0 else []:
        try:
            p.unlink()
            gone.append(p.name)
        except OSError:
            pass
    old = datetime.now().timestamp() - 86400
    for p in names:
        if p.name.startswith(PREFIX) and p.name.endswith(".zip.part"):
            try:
                if p.stat().st_mtime < old:
                    p.unlink()
            except OSError:
                pass
    return gone


def _write(root: Path, ids: list[str], dest: Path, now: datetime, keep: int) -> dict[str, Any]:
    if _inside(dest, root):
        raise BackupError(INSIDE)
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise BackupError(f"백업 폴더를 만들 수 없어요({dest}). 연결 센터 → 설정 백업에서 폴더를 바꿔 주세요.") from e
    items = files(root, ids)
    name = f"{PREFIX}{now:%Y%m%d-%H%M}.zip"
    target, part = dest / name, dest / (name + ".part")
    count = 0
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            for p, rel in items:
                try:
                    data = p.read_bytes()        # 한 번에 읽고 바로 놓는다(스튜디오가 그 파일을 쓰는 것을 막지 않게)
                except OSError:
                    continue                    # 그 사이 지워졌거나 잠깐 잠긴 파일은 건너뛴다
                info = zipfile.ZipInfo(rel, date_time=_zip_time(p))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data)
                count += 1
            info = zipfile.ZipInfo(GUIDE_NAME, date_time=(now.year, now.month, now.day, now.hour, now.minute, now.second))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, guide(now, count))
        os.replace(part, target)
    except OSError as e:
        try:
            part.unlink()
        except OSError:
            pass
        raise BackupError(f"백업 파일을 쓰지 못했어요({type(e).__name__}). 백업 폴더({dest})가 있는지, 디스크가 꽉 차지 않았는지 "
                          "봐 주세요.") from e
    _prune(dest, keep)
    return {"at": now.isoformat(timespec="seconds"), "file": str(target), "name": name,
            "size": target.stat().st_size, "count": count}


def make(root: Path, ids: list[str], now: datetime | None = None) -> dict[str, Any]:
    """지금 백업한다. 실패하면 BackupError(까닭은 backup.json 에도 남겨 화면에 보인다)."""
    now = now or datetime.now()
    with _lock:
        cfg = load(root)
        stamp = now.isoformat(timespec="seconds")
        cfg["tried_at"] = stamp
        try:
            last = _write(Path(root), ids, folder(root, cfg), now, int(cfg.get("keep") or KEEP))
        except Exception as e:
            msg = str(e) if isinstance(e, BackupError) else f"백업을 만들지 못했어요({type(e).__name__}: {str(e)[:160]})"
            cfg["error"], cfg["error_at"] = msg, stamp
            cfg.setdefault("error_since", stamp)
            save(root, cfg)
            raise BackupError(msg) from e
        cfg["last"] = last
        for k in ("error", "error_at", "error_since"):
            cfg.pop(k, None)
        save(root, cfg)
        return last


def daily(root: Path, ids: list[str], notify: Any = None, now: datetime | None = None) -> dict[str, Any] | None:
    """오늘 아직 안 했으면 백업한다(10분마다 부른다). 한 것이 있으면 그 결과, 안 했으면 None."""
    now = now or datetime.now()
    cfg = load(root)
    if cfg.get("on", True) is False:
        return None
    last = str((cfg.get("last") or {}).get("at") or "")
    if last[:10] == now.date().isoformat():
        return None
    tried = _parse(cfg.get("tried_at"))
    if cfg.get("error") and tried and timedelta(0) <= now - tried < timedelta(seconds=RETRY_SECONDS):
        return None
    try:
        res = make(root, ids, now=now)
    except BackupError as e:
        since = _parse(last) or _parse(load(root).get("error_since"))
        if notify is not None and since is not None and now - since >= timedelta(days=ALERT_DAYS):
            notify.raise_alert("backup:fail", f"설정 백업을 {(now - since).days}일째 못 했어요", str(e), level="warn", fix="pc",
                               action="연결 센터 → 설정 백업에서 폴더를 확인하고 '지금 백업'을 눌러 주세요.", repeat=False)
        return None
    if notify is not None:
        notify.resolve("backup:fail", "설정 백업이 다시 됐어요.")
    return res


# ---------------------------------------------------------------------- 화면
def public(root: Path) -> dict[str, Any]:
    cfg = load(root)
    dflt, kind = default_folder()
    custom = bool(str(cfg.get("folder") or "").strip())
    f = folder(root, cfg)
    try:
        zips = sorted([p for p in f.iterdir() if NAME_RE.fullmatch(p.name)], key=lambda p: p.name, reverse=True)
        listed = [{"name": p.name, "size": p.stat().st_size} for p in zips[:KEEP]]
    except OSError:
        listed = []
    return {"on": cfg.get("on", True) is not False, "folder": str(f), "custom": custom, "default": str(dflt),
            "where": "직접 고른 폴더" if custom else kind, "cloud": _cloud(f),
            "keep": int(cfg.get("keep") or KEEP), "last": cfg.get("last") or {},
            "error": str(cfg.get("error") or ""), "error_at": str(cfg.get("error_at") or ""), "files": listed}


def configure(root: Path, folder_text: Any = None, on: Any = None) -> dict[str, Any]:
    """백업 폴더 바꾸기(빈 글이면 기본 폴더로) · 켜고 끄기."""
    with _lock:
        cfg = load(root)
        if on is not None:
            cfg["on"] = bool(on)
        if folder_text is not None:
            t = str(folder_text or "").strip().strip('"').strip()
            if t:
                p = Path(os.path.expandvars(t)).expanduser()
                if not p.is_absolute():
                    raise BackupError("폴더 주소는 C:\\ 처럼 드라이브부터 적어 주세요.")
                if _inside(p, root):
                    raise BackupError(INSIDE)
                try:
                    p.mkdir(parents=True, exist_ok=True)
                except OSError as e:
                    raise BackupError(f"그 폴더를 만들 수 없어요({type(e).__name__}). 주소를 확인해 주세요.") from e
                cfg["folder"] = str(p)
            else:
                cfg.pop("folder", None)
            cfg.pop("error", None)
            cfg.pop("tried_at", None)
        save(root, cfg)
    return public(root)


def open_folder(root: Path) -> dict[str, Any]:
    """백업 폴더를 탐색기로 연다(대표님 PC에서만)."""
    f = folder(root)
    try:
        f.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise BackupError(f"백업 폴더를 만들 수 없어요({type(e).__name__}).") from e
    if os.name == "nt":
        os.startfile(str(f))  # type: ignore[attr-defined]
    return {"path": str(f)}
