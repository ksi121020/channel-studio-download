"""설정 파일(config.yaml)과 비밀 값(.env)을 읽는다."""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


BUNDLE_RE = re.compile(r"^[a-z][a-z0-9]{1,23}$")
_ENV_LOCK = threading.Lock()      # 0.6.3: 여러 채널이 같은 .env 를 고칠 때 한 줄이 다른 줄을 덮지 않게(읽고-고치고-쓰기를 한 번에 하나씩)


@dataclass(frozen=True)
class Paths:
    """파일이 놓이는 자리.

    bundle 이 빈 값이면 첫 묶음(첫콜막콜)이고, 예전부터 쓰던 자리(프로그램 폴더 바로 아래)를 그대로 쓴다.
    그 밖의 묶음은 bundles/<묶음 번호>/ 아래에 설정·주제표·자료·결과물을 따로 둔다.
    Claude·목소리 키(.env), 구글 클라이언트 파일, 글꼴, 실행 기록은 모든 묶음이 같이 쓴다.
    구글 로그인 열쇠(토큰)는 묶음마다 따로 둔다(채널이 섞이지 않게).
    """

    root: Path
    bundle: str = ""

    def __post_init__(self) -> None:
        if self.bundle and not BUNDLE_RE.match(self.bundle):
            raise ValueError(f"묶음 번호가 올바르지 않아요: {self.bundle!r}")

    @property
    def home(self) -> Path:
        """이 묶음의 설정·자료가 사는 폴더."""
        return self.root / "bundles" / self.bundle if self.bundle else self.root

    @property
    def config(self) -> Path:
        return self.home / "config.yaml"

    @property
    def topics(self) -> Path:
        return self.home / "topics.csv"

    @property
    def memos(self) -> Path:
        return self.home / "memos.txt"

    @property
    def env(self) -> Path:
        return self.root / ".env"

    @property
    def secrets(self) -> Path:
        return self.root / "secrets"

    @property
    def client_secret(self) -> Path:
        return self.secrets / "client_secret.json"

    @property
    def tokens(self) -> Path:
        """구글 로그인 열쇠를 두는 곳(묶음마다 따로)."""
        return self.secrets / self.bundle if self.bundle else self.secrets

    @property
    def data(self) -> Path:
        return self.home / "data"

    @property
    def state(self) -> Path:
        return self.data / "state.json"

    @property
    def output(self) -> Path:
        return self.home / "output"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def fonts(self) -> Path:
        return self.root / "assets" / "fonts"

    @property
    def footage(self) -> Path:
        return self.home / "assets" / "footage"

    @property
    def bgm(self) -> Path:
        return self.home / "assets" / "bgm"

    def ensure(self) -> None:
        for p in (self.secrets, self.data, self.output, self.logs, self.footage, self.bgm):
            p.mkdir(parents=True, exist_ok=True)


def as_paths(where: "Path | Paths | None" = None) -> Paths:
    """폴더(Path)나 Paths 어느 쪽을 받아도 Paths 로 돌려준다. 폴더만 주면 첫 묶음이다."""
    return where if isinstance(where, Paths) else Paths(where or ROOT)


def load_config(root: Path | Paths | None = None) -> dict[str, Any]:
    paths = as_paths(root)
    raw = paths.config.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949")
    cfg = yaml.safe_load(text) or {}
    return cfg


def load_env(root: Path | Paths | None = None) -> None:
    """.env 파일의 KEY=VALUE 를 환경변수로 올린다. 이미 있는 값은 덮어쓰지 않는다."""
    paths = as_paths(root)
    if not paths.env.exists():
        return
    for raw in paths.env.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def write_env_value(key: str, value: str, root: Path | Paths | None = None) -> None:
    """.env 에 값을 저장(있으면 교체). 값은 화면에 출력하지 않는다."""
    paths = as_paths(root)
    with _ENV_LOCK:
        lines: list[str] = []
        if paths.env.exists():
            lines = paths.env.read_text(encoding="utf-8-sig").splitlines()
        replaced = False
        for i, line in enumerate(lines):
            if line.split("=", 1)[0].strip() == key:
                lines[i] = f"{key}={value}"
                replaced = True
        if not replaced:
            lines.append(f"{key}={value}")
        paths.env.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.environ[key] = value


def secret(key: str) -> str:
    return os.environ.get(key, "").strip()


def remove_env_value(key: str, root: Path | Paths | None = None) -> None:
    """.env 에서 값을 지운다(연결을 끊을 때)."""
    paths = as_paths(root)
    with _ENV_LOCK:
        if paths.env.exists():
            lines = [x for x in paths.env.read_text(encoding="utf-8-sig").splitlines()
                     if x.split("=", 1)[0].strip() != key]
            paths.env.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        os.environ.pop(key, None)


def set_config_value(section: str, key: str, value: str, root: Path | Paths | None = None, *,
                     comment: str | None = None) -> None:
    """config.yaml 의 주석을 지키면서 한 값만 바꾼다. (예: voice.provider)

    comment 를 주면 그 줄 끝의 설명도 같이 바꾼다(값은 3인데 설명은 '이틀에 1개'로 남는 일이 없게).
    """
    paths = as_paths(root)
    lines = paths.config.read_text(encoding="utf-8").splitlines()
    in_section = False
    for i, line in enumerate(lines):
        if re.match(rf"^{re.escape(section)}:\s*(#.*)?$", line):
            in_section = True
            continue
        if in_section and re.match(r"^\S", line):
            break
        m = re.match(rf"^(\s+){re.escape(key)}:\s*(\"[^\"]*\"|[^#\s]*)(\s*#.*)?$", line) if in_section else None
        if m:
            indent, tail = m.group(1), m.group(3) or ""
            if comment is not None:
                gap = tail[:len(tail) - len(tail.lstrip())] or "  "
                tail = f"{gap}# {comment}" if comment else ""
            lines[i] = f'{indent}{key}: "{value}"{tail}'
            paths.config.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return
    raise KeyError(f"{section}.{key} 를 config.yaml 에서 찾지 못했어요")
