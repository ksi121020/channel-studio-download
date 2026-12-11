"""명령어 실행 창구.

  python -m firstcall sample          견본 영상 만들기(연결 없이)
  python -m firstcall connect         Claude·음성·구글 연결하고 예약 실행 등록
  python -m firstcall check           설정·연결 점검
  python -m firstcall make-one        지금 영상 하나 만들기 (--topic 번호, --dry-run)
  python -m firstcall daily           매일 실행(예약 작업이 부름)
  python -m firstcall hourly          승인 확인·예약 게시(예약 작업이 부름)
  python -m firstcall weekly          성과 리포트·새 주제(예약 작업이 부름)
  python -m firstcall status          지금 상태 보기
  python -m firstcall studio          채널 스튜디오(작업 화면) 열기
"""
from __future__ import annotations

import argparse
import copy
import os
import subprocess
import sys
import time
from getpass import getpass
from pathlib import Path

from . import __version__
from .config import ROOT, Paths, load_config, load_env, secret, set_config_value, write_env_value

LOCK_MAX_AGE = 3 * 3600


class Lock:
    """매일 실행과 한 시간 실행이 겹쳐서 상태 파일을 동시에 고치지 않게 한다."""

    def __init__(self, path: Path):
        self.path = path
        self.ok = False

    def __enter__(self) -> "Lock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and time.time() - self.path.stat().st_mtime < LOCK_MAX_AGE:
            return self
        self.path.write_text(str(os.getpid()), encoding="utf-8")
        self.ok = True
        return self

    def __exit__(self, *exc: object) -> None:
        if self.ok:
            self.path.unlink(missing_ok=True)


def _clean_key(text: str) -> str:
    """붙여 넣은 키에서 공백·줄바꿈·제어문자(Ctrl+V 가 남기는 ^V 등)를 뺀다."""
    import re

    return re.sub(r"[\s\x00-\x1f\x7f]", "", text or "")


def _clipboard() -> str:
    """윈도우 클립보드의 글자를 읽는다(복사만 하면 붙여 넣지 않아도 되게)."""
    if os.name != "nt":
        return ""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
        return proc.stdout
    except Exception:
        return ""


def _masked_input(prompt: str) -> str:
    """입력한 글자를 * 로 보여 준다(붙여 넣었는지 눈으로 확인할 수 있게)."""
    if os.name != "nt":
        return getpass(prompt)
    import msvcrt

    print(prompt, end="", flush=True)
    chars: list[str] = []
    while True:
        ch = msvcrt.getwch()
        if ch in ("\r", "\n"):
            print()
            return "".join(chars)
        if ch == "\x03":
            raise KeyboardInterrupt
        if ch == "\x08":
            if chars:
                chars.pop()
                print("\b \b", end="", flush=True)
            continue
        if ch in ("\x00", "\xe0"):
            msvcrt.getwch()   # 방향키 같은 특수키는 무시
            continue
        if ch == "\x16":      # Ctrl+V 가 글자로 들어오는 콘솔이면 클립보드를 직접 읽는다
            pasted = _clean_key(_clipboard())
            chars.extend(pasted)
            print("*" * len(pasted), end="", flush=True)
            continue
        if ch.isprintable():
            chars.append(ch)
            print("*", end="", flush=True)


def _read_key(label: str, prefix: str = "") -> str:
    """키 받기: 웹페이지에서 '복사'만 하고 Enter 를 누르면 클립보드에서 읽는다."""
    print(f"  {label}: 웹페이지에서 키를 복사(복사 버튼 또는 Ctrl+C)한 뒤, 여기서 Enter 만 누르세요.")
    # 여기서 키를 붙여 넣는 경우도 있어서 화면에 보이지 않게 받는다(키가 화면에 찍히지 않게)
    typed = _clean_key(_masked_input("  복사했으면 Enter "))
    if typed and (not prefix or typed.startswith(prefix)):
        key = typed
    else:
        key = _clean_key(_clipboard())
    if not key or (prefix and not key.startswith(prefix)):
        print("  복사된 내용에서 키를 찾지 못했어요. 여기에 붙여 넣어 주세요(마우스 오른쪽 클릭 또는 Ctrl+V).")
        print("  붙여 넣으면 * 표시가 나와요. 그다음 Enter.")
        key = _clean_key(_masked_input("  키: "))
    if key:
        print(f"  받은 키: {key[:7]}…{key[-4:]} ({len(key)}자)")
    return key


def _find_client_secret(paths: Paths) -> bool:
    """구글에서 받은 연결 파일(client_secret_….json)을 찾아 secrets/client_secret.json 으로 넣는다.

    secrets 폴더, 다운로드 폴더, 바탕 화면에서 가장 최근 파일을 찾는다. 이름을 바꿀 필요가 없다.
    """
    import json
    import shutil

    if paths.client_secret.exists():
        return True
    home = Path.home()
    places = [paths.secrets, home / "Downloads", home / "다운로드", home / "Desktop", home / "바탕 화면"]
    found: list[Path] = []
    for d in places:
        if d.exists():
            found += [p for p in d.glob("client_secret*.json") if p.is_file()]
    if not found:
        return False
    newest = max(found, key=lambda p: p.stat().st_mtime)
    try:
        data = json.loads(newest.read_text(encoding="utf-8"))
    except Exception:
        print(f"  {newest.name} 파일을 읽지 못했어요.")
        return False
    if "installed" not in data:
        print(f"  {newest.name} 은 '데스크톱 앱' 연결 파일이 아니에요. 데스크톱 앱용으로 다시 받아 주세요.")
        return False
    paths.secrets.mkdir(parents=True, exist_ok=True)
    shutil.copy2(newest, paths.client_secret)
    print(f"  구글 연결 파일을 찾아서 넣었어요: {newest.name}")
    return True


def _ask(q: str) -> bool:
    return input(f"{q} (y/n): ").strip().lower() in ("y", "yes", "ㅛ", "네", "예")


def _open(path: Path) -> None:
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]


# ---------------------------------------------------------------------- 견본
def cmd_sample(args: argparse.Namespace) -> int:
    from . import media, samples
    from .render import Renderer
    from .tts import TTSError, Voice

    paths = Paths(ROOT)
    paths.ensure()
    cfg = copy.deepcopy(load_config())
    provider = args.voice or ("windows" if os.name == "nt" else "silent")
    load_env()
    cfg["voice"]["provider"] = provider
    out_dir = paths.output / "견본"
    out_dir.mkdir(parents=True, exist_ok=True)
    names = ["checklist", "qa", "myth"] if args.only == "all" else [args.only]
    renderer = Renderer(cfg, paths.fonts, paths.footage, paths.bgm)
    for name in names:
        script = getattr(samples, name)()
        voice = Voice(cfg)
        try:
            clips = [voice.synth(sc["say"], out_dir / f"{name}_{i:02d}.wav") for i, sc in enumerate(script["scenes"])]
        except TTSError as e:
            print(f"음성 만들기 실패({provider}): {e}\n소리 없이 화면만 만들게요.")
            cfg["voice"]["provider"] = "silent"
            voice = Voice(cfg)
            clips = [voice.synth(sc["say"], out_dir / f"{name}_{i:02d}.wav") for i, sc in enumerate(script["scenes"])]
        spans = media.join_clips(clips, float(cfg["voice"].get("gap_seconds", 0.22)), 0.15, 0.7,
                                 out_dir / f"{name}_voice.wav")
        total = spans[-1][1] + 0.7
        info = renderer.render(script, spans, total, out_dir / f"{name}_voice.wav",
                               out_dir / f"견본_{name}.mp4", key=name)
        for c in clips:
            c.unlink(missing_ok=True)
        (out_dir / f"{name}_voice.wav").unlink(missing_ok=True)
        print(f"완성: {info['path']} ({info['seconds']}초)")
    _open(out_dir)
    return 0


# ---------------------------------------------------------------------- 연결
def cmd_connect(args: argparse.Namespace) -> int:
    from . import google_auth, youtube
    from .brain import Brain, BrainError
    from .pipeline import App

    paths = Paths(ROOT)
    paths.ensure()
    load_env()
    cfg = load_config()
    print("\n===== 채널 스튜디오 연결 =====\n")

    # 1. Claude API
    print("[1/4] Claude API (대본을 쓰는 두뇌)")
    if not secret("ANTHROPIC_API_KEY") or _ask("Claude API 키를 새로 넣을까요?"):
        key = _read_key("Claude API 키", prefix="sk-ant-")
        if key:
            write_env_value("ANTHROPIC_API_KEY", key)
    try:
        b = Brain(secret("ANTHROPIC_API_KEY"), cfg)
        b._call(cfg["brain"].get("model_write", "claude-sonnet-5-5"), "짧게 답한다.", "연결 확인. '확인'이라고만 답해.",
                max_tokens=10, retries=1)
        print("  Claude 연결 확인 완료\n")
    except BrainError as e:
        print(f"  Claude 연결 실패: {e}\n  키를 확인하고 connect.bat 을 다시 실행해 주세요.")
        return 1

    # 2. 음성
    print("[2/4] 목소리")
    print("  1) 윈도우 기본 음성 (무료, 기계음)\n  2) 타입캐스트 (유료, 자연스러움)\n  3) 일레븐랩스 (유료)")
    choice = input(f"  번호를 고르세요 (지금: {cfg['voice'].get('provider')}, 그대로면 Enter): ").strip()
    if choice == "1":
        set_config_value("voice", "provider", "windows")
    elif choice == "2":
        set_config_value("voice", "provider", "typecast")
        k = _read_key("타입캐스트 API 키")
        if k:
            write_env_value("TYPECAST_API_KEY", k)
        vid = input("  목소리 ID (tc_ 로 시작): ").strip()
        if vid:
            set_config_value("voice", "typecast_voice_id", vid)
    elif choice == "3":
        set_config_value("voice", "provider", "elevenlabs")
        k = _read_key("일레븐랩스 API 키")
        if k:
            write_env_value("ELEVENLABS_API_KEY", k)
        vid = input("  목소리 ID: ").strip()
        if vid:
            set_config_value("voice", "elevenlabs_voice_id", vid)
    cfg = load_config()
    try:
        from .tts import Voice

        test = paths.output / "목소리_시험.wav"
        Voice(cfg).synth("안녕하세요, 첫콜막콜입니다. 오늘도 첫 콜부터 막 콜까지 안전 운행하세요.", test)
        print(f"  목소리 시험 파일: {test}")
        _open(test)
    except Exception as e:
        print(f"  목소리 시험 실패: {e}")
    print()

    # 3. 구글
    print("[3/4] 구글(유튜브·시트) 연결")
    if not _find_client_secret(paths):
        print("  구글 연결 파일(client_secret_….json)을 다운로드 폴더에서 찾지 못했어요.\n"
              "  구글 클라우드에서 받은 파일을 다운로드 폴더나 secrets 폴더에 두고 connect.bat 을 다시 실행해 주세요.")
        return 1
    print("  ① 유튜브 연결: 브라우저가 열리면 채널을 고르고, 권한을 '모두 선택'한 뒤 '계속'을 누르세요.")
    print("     'Google에서 확인하지 않은 앱' 화면이 나오면 '계속'(또는 '고급' → '…(으)로 이동')을 누르세요.")
    creds = google_auth.credentials(paths, "youtube", interactive=True)
    ch = youtube.my_channel(google_auth.build("youtube", "v3", creds))
    title = ch["snippet"]["title"]
    subs = ch.get("statistics", {}).get("subscriberCount", "?")
    print(f"  연결된 채널: {title} (구독자 {subs}명)")
    if not _ask("  이 채널이 맞나요?"):
        google_auth.token_path(paths, "youtube").unlink(missing_ok=True)
        print("  연결을 취소했어요. 다시 실행해서 맞는 채널을 고르세요.")
        return 1
    print("\n  ② 승인함 시트 연결: 브라우저가 한 번 더 열려요. 같은 구글 계정을 고르고 '계속'을 누르세요.")
    google_auth.credentials(paths, "drive", interactive=True)
    app = App(ROOT)
    app.store.data["meta"].update({"channel_id": ch["id"], "channel_title": title})
    app.store.save()
    info = app.board().ensure()
    print(f"  승인함 시트: {info['sheet_url']}\n  (휴대폰 구글 시트 앱에서 '첫콜막콜 승인함'으로 찾을 수 있어요)\n")

    # 4. 예약 실행
    print("[4/4] 매일 자동 실행 등록")
    return cmd_tasks(args)


def cmd_tasks(args: argparse.Namespace) -> int:
    if os.name != "nt":
        print("예약 실행 등록은 윈도우에서만 해요.")
        return 0
    ps1 = ROOT / "scripts" / "tasks.ps1"
    proc = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
                           "-Root", str(ROOT)], text=True)
    return proc.returncode


# ---------------------------------------------------------------------- 점검·상태
def cmd_check(args: argparse.Namespace) -> int:
    from . import media

    paths = Paths(ROOT)
    load_env()
    cfg = load_config()
    ok = True

    def line(good: bool, text: str) -> None:
        nonlocal ok
        ok = ok and good
        print(("  [정상] " if good else "  [확인] ") + text)

    print(f"채널 스튜디오 {__version__}")
    line(paths.config.exists(), "설정 파일 config.yaml")
    line(paths.topics.exists(), "주제표 topics.csv")
    line((paths.fonts / "NotoSansKR-Black.otf").exists(), "글꼴")
    try:
        media.ffmpeg_exe()
        line(True, "ffmpeg")
    except Exception as e:
        line(False, f"ffmpeg: {e}")
    line(bool(secret("ANTHROPIC_API_KEY")), "Claude API 키")
    vp = cfg.get("voice", {}).get("provider")
    if vp == "typecast":
        line(bool(secret("TYPECAST_API_KEY")), "타입캐스트 키")
    if vp == "elevenlabs":
        line(bool(secret("ELEVENLABS_API_KEY")), "일레븐랩스 키")
    line(paths.client_secret.exists(), "구글 클라이언트 파일 secrets/client_secret.json")
    from . import google_auth

    line(google_auth.token_path(paths, "youtube").exists(), "구글 유튜브 연결")
    line(google_auth.token_path(paths, "drive").exists(), "구글 드라이브·시트 연결")
    return 0 if ok else 1


def cmd_status(args: argparse.Namespace) -> int:
    from .pipeline import App

    s = App(ROOT).summary()
    names = {"drafted": "만드는 중", "rendered": "완성", "awaiting_approval": "승인 대기", "approved": "승인됨",
             "scheduled": "예약·게시됨", "rejected": "보류", "failed": "실패", "test": "시험"}
    print("상태:", ", ".join(f"{names.get(k, k)} {v}" for k, v in s["counts"].items()) or "아직 없음")
    for at, title in s["upcoming"]:
        print(f"  예정 {at}  {title}")
    if s["sheet_url"]:
        print("승인함:", s["sheet_url"])
    for i, err in s["recent_errors"]:
        print(f"  최근 실패 {i}: {err[:120]}")
    return 0


# ---------------------------------------------------------------------- 실행
def _run(method: str, **kw: object) -> int:
    from .pipeline import App, PipelineError

    paths = Paths(ROOT)
    with Lock(paths.data / "run.lock") as lock:
        if not lock.ok:
            print("다른 실행이 진행 중이라 이번에는 건너뛰어요.")
            return 0
        app = App(ROOT, dry_run=bool(kw.pop("dry_run", False)))
        try:
            result = getattr(app, method)(**kw)
        except PipelineError as e:
            print(f"안내: {e}")
            return 1
        if method == "produce_one" and result:
            print(f"결과: {result['id']} {result.get('status')} {result.get('video', '')} {result.get('error', '')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if os.name == "nt":
        try:
            sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass
    p = argparse.ArgumentParser(prog="firstcall", description="채널 스튜디오")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample", help="견본 영상 만들기")
    s.add_argument("--voice", choices=["silent", "windows", "typecast", "elevenlabs"])
    s.add_argument("--only", choices=["all", "checklist", "qa", "myth"], default="all")
    sub.add_parser("connect", help="연결하기")
    sub.add_parser("tasks", help="예약 실행 등록")
    sub.add_parser("check", help="점검")
    sub.add_parser("status", help="상태")
    m = sub.add_parser("make-one", help="지금 영상 하나 만들기")
    m.add_argument("--topic", type=int)
    m.add_argument("--dry-run", action="store_true", help="승인함·업로드 없이 영상 파일만 만들기")
    sub.add_parser("daily")
    sub.add_parser("hourly")
    sub.add_parser("weekly")
    st = sub.add_parser("studio", help="채널 스튜디오(작업 화면) 열기")
    st.add_argument("--port", type=int, default=8765)
    st.add_argument("--no-window", action="store_true", help="창을 열지 않고 서버만 켜기")
    args = p.parse_args(argv)

    if args.cmd == "sample":
        return cmd_sample(args)
    if args.cmd == "connect":
        return cmd_connect(args)
    if args.cmd == "tasks":
        return cmd_tasks(args)
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "make-one":
        return _run("produce_one", topic_id=args.topic, dry_run=args.dry_run)
    if args.cmd in ("daily", "hourly", "weekly"):
        return _run(args.cmd)
    if args.cmd == "studio":
        from .studio.server import main as studio_main

        return studio_main(port=args.port, window=not args.no_window)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
