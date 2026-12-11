"""채널 스튜디오 배포판 만들기(2026-12-11).

두 가지 일을 한다.
  payload : 대표님 원본 폴더(git)에서 배포판에 넣을 파일만 골라 폴더로 만든다(대표님 키·채널·자료·설정은 빼고).
            빠진 것이 있는지, 비밀 값이나 대표님 개인 정보가 들어갔는지 검사하고, 걸리면 멈춘다.
  pack    : 그 폴더를 zip 으로 묶고, 프로그램이 새 판을 확인할 때 읽는 latest.json 을 만든다(깃허브 릴리스에 올릴 것).

  python scripts/build_release.py payload --repo 계정/저장소 --out dist/app
  python scripts/build_release.py pack --app dist/app --repo 계정/저장소 --out dist [--notes-file 바뀐것.txt]

대표님 개인 정보 낱말(검사에 쓰는 것)은 이 파일에 적지 않고 scripts/private_words.txt 에 둔다.
이 파일은 공개 내려받기 저장소(tools/)에도 들어가기 때문이다(거기서는 pack 만 쓴다).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent

# 배포판에 넣는 것(git 이 관리하는 파일 가운데)
INCLUDE_DIRS = ("firstcall/", "assets/fonts/")
INCLUDE_FILES = {"assets/channel-studio.ico", "assets/studio.ico", "requirements.txt", "install.bat", "studio.bat",
                 "scripts/setup.ps1", "scripts/update_after.ps1", "scripts/quit.ps1"}
# firstcall/ 안이라도 넣지 않는 것: 첫콜막콜 사이트(기사님편) 시제품. 스튜디오는 쓰지 않는다
EXCLUDE_DIRS = ("firstcall/site/",)
# 넣으면 안 되는 것(혹시 위 규칙에 걸려도 뺀다)
NEVER = re.compile(r"(^|/)(__pycache__|\.pytest_cache|tests?)(/|$)|\.pyc$|(^|/)\.env|config\.yaml$|(^|/)secrets/|"
                   r"(^|/)(data|bundles|output|logs|backup|update)/")
# 비밀 값 모양(하나라도 있으면 멈춘다)
SECRET_RES = [re.compile(p) for p in (
    r"sk-ant-[A-Za-z0-9_\-]{20,}", r"AIza[0-9A-Za-z_\-]{30,}", r"EAA[A-Za-z0-9]{60,}", r"ghp_[A-Za-z0-9]{30,}",
    r"github_pat_[A-Za-z0-9_]{30,}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"GOCSPX-[A-Za-z0-9_\-]{20,}",
    r"\b[0-9]{9,10}:[A-Za-z0-9_\-]{35}\b",          # 텔레그램 봇 열쇠
)]
# 대표님 개인 정보(전화·주소·회원번호·PC 이름 등). 코드 설명 글에 남아 있어도 배포판에는 넣지 않는다.
# 낱말은 scripts/private_words.txt(비공개 원본 저장소에만 있음)에서 읽는다. 한 줄에 하나, # 뒤는 설명
PRIVATE_FILE = SRC / "scripts" / "private_words.txt"


def private_words(path: Path = PRIVATE_FILE) -> tuple[str, ...]:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return ()
    return tuple(w for w in (ln.split("#", 1)[0].strip() for ln in lines) if w)


PRIVATE = private_words()
RELEASE_README = """채널 스튜디오 (배포판 {version})
==============================
유튜브·인스타그램·페이스북·네이버 블로그 채널을 AI(Claude)와 함께 기획하고, 영상을 만들어 올리는 프로그램이에요.
프로그램은 무료예요. AI·목소리·그림 요금은 각자 넣은 키의 계정에서 쓴 만큼만 나가요.

처음 켜면
---------
  '처음 설정' 화면이 순서대로 안내해요. 화면에 적힌 대로 따라 하면 돼요.
    1. Claude 키(꼭 필요해요: 회의·조사·대본을 Claude가 해요)
    2. 제미니 키(장면 그림·썸네일)
    3. 일레븐랩스 키(자연스러운 목소리, 나중에 넣어도 돼요)
    4. 유튜브 연결(내 구글 클라우드 프로젝트를 만들어 연결해요)
    5. 인스타그램·페이스북 연결(내 메타 앱에서 토큰을 만들어 넣어요, 나중에 해도 돼요)
    6. 첫 채널 이름과 종류
  처음 설정은 나중에 위쪽 '보기' 메뉴의 '처음 설정 다시 보기'에서 다시 볼 수 있어요.

내 자료
-------
  넣은 키와 채널·영상 자료는 이 PC 안에 저장돼요(이 폴더의 data · bundles · output · secrets 폴더와 .env 파일).
  자료는 여러분이 넣은 키로 Claude·제미니·일레븐랩스와, 연결한 유튜브·인스타그램·페이스북·블로그에만 보내요.
  만든 사람에게는 아무것도 보내지 않아요(새 판 확인은 깃허브에서 파일 하나를 읽는 것뿐이에요).
  위 폴더와 파일을 지우면 설정과 영상이 사라지니 조심해 주세요.

새 판
-----
  새 판이 나오면 하던 일이 없을 때 저절로 받아서 바꾸고 다시 켜요. 키와 채널 자료는 그대로예요.
  바꾸기 전 프로그램 파일은 backup 폴더에 남아요.
"""


class BuildError(SystemExit):
    pass


def version() -> str:
    text = (SRC / "firstcall" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"(\d+\.\d+\.\d+)"', text)
    if not m:
        raise BuildError("판 번호를 찾지 못했어요(firstcall/__init__.py).")
    return m.group(1)


def tracked(src: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=src, capture_output=True, check=True).stdout
    return sorted(x for x in out.decode("utf-8").split("\0") if x)


def pick(files: list[str]) -> list[str]:
    out = []
    for f in files:
        if NEVER.search(f):
            continue
        if any(f.startswith(d) for d in EXCLUDE_DIRS):
            continue
        if f in INCLUDE_FILES or any(f.startswith(d) for d in INCLUDE_DIRS):
            out.append(f)
    return out


def scan(root: Path, files: list[str]) -> list[str]:
    """비밀 값·개인 정보가 들어간 파일(줄)을 찾는다."""
    found = []
    for f in files:
        p = root / f
        if p.suffix.lower() in (".otf", ".ttf", ".png", ".ico", ".jpg", ".webp", ".woff2"):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if any(r.search(line) for r in SECRET_RES) or any(w in line for w in PRIVATE):
                found.append(f"{f}:{n}: {line.strip()[:120]}")
    return found


def update_url(repo: str) -> str:
    return f"https://github.com/{repo}/releases/latest/download/latest.json"


def make_payload(out: Path, repo: str, src: Path = SRC) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+", repo or ""):
        raise BuildError("--repo 는 '계정/저장소' 모양으로 적어 주세요.")
    ver = version()
    files = pick(tracked(src))
    missing = [f for f in ("firstcall/__init__.py", "firstcall/release.py", "firstcall/studio/setup.py",
                           "scripts/setup.ps1", "scripts/update_after.ps1", "studio.bat", "requirements.txt") if f not in files]
    if missing:
        raise BuildError("배포판에 꼭 있어야 할 파일이 git 에 없어요: " + ", ".join(missing))
    if not PRIVATE:
        print("주의: scripts/private_words.txt 가 없어서 개인 정보 낱말 검사를 하지 못했어요(비밀 값 모양 검사는 했어요).",
              file=sys.stderr)
    bad = scan(src, files)
    if bad:
        raise BuildError("배포판에 비밀 값이나 개인 정보가 들어갈 뻔했어요. 고친 뒤 다시 만들어 주세요:\n  " + "\n  ".join(bad[:30]))
    if out.exists():
        shutil.rmtree(out)
    for f in files:
        dst = out / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / f, dst)
    info = {"version": ver, "update_url": update_url(repo), "repo": repo, "channel": "public",
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (out / "release.json").write_text(json.dumps(info, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "읽어주세요.txt").write_text(RELEASE_README.format(version=ver), encoding="utf-8-sig")
    return {**info, "files": len(files) + 2}


def pack(app: Path, out: Path, repo: str, notes: str = "") -> dict:
    """app 폴더를 zip 으로 묶고 latest.json 을 쓴다. zip 안의 파일 순서·시각을 고정해서 같은 내용이면 같은 지문이 나온다."""
    info = json.loads((app / "release.json").read_text(encoding="utf-8"))
    ver = str(info.get("version") or "")
    if not re.fullmatch(r"\d+\.\d+\.\d+", ver):
        raise BuildError("release.json 의 판 번호를 읽지 못했어요.")
    out.mkdir(parents=True, exist_ok=True)
    zpath = out / f"ChannelStudio-{ver}.zip"
    files = sorted(p for p in app.rglob("*") if p.is_file() and not NEVER.search(p.relative_to(app).as_posix()))
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in files:
            zi = zipfile.ZipInfo(p.relative_to(app).as_posix(), date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, p.read_bytes())
    data = zpath.read_bytes()
    latest = {"version": ver, "zip": f"https://github.com/{repo}/releases/download/v{ver}/{zpath.name}",
              "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "notes": notes[:4000],
              "files": len(files), "built_at": info.get("built_at", "")}
    (out / "latest.json").write_text(json.dumps(latest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return latest


def main(argv: list[str] | None = None) -> int:
    try:                                    # 윈도우(깃허브 액션)에서 한글을 찍다가 cp1252 로 멈추지 않게
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("payload")
    a.add_argument("--repo", required=True)
    a.add_argument("--out", required=True)
    b = sub.add_parser("pack")
    b.add_argument("--app", required=True)
    b.add_argument("--repo", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--notes", default="")
    b.add_argument("--notes-file", default="", help="바뀐 것을 적은 파일(UTF-8). --notes 대신")
    args = ap.parse_args(argv)
    if args.cmd == "payload":
        res = make_payload(Path(args.out), args.repo)
    else:
        notes = args.notes
        if args.notes_file and Path(args.notes_file).exists():
            notes = Path(args.notes_file).read_text(encoding="utf-8-sig").strip()
        res = pack(Path(args.app), Path(args.out), args.repo, notes)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
