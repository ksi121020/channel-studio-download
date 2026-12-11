"""배포판 '처음 설정'(2026-12-11 대표님: "프로그램이 첫 실행 때 화면 순서대로 따라 하게 안내").

순서: ① Claude 키(꼭) → ② 제미니 키(그림) → ③ 일레븐랩스 키(목소리, 건너뛰어도 됨)
      → ④ 유튜브(자기 구글 클라우드 프로젝트의 '데스크톱 앱' 연결 파일 → 구글 로그인)
      → ⑤ 인스타·페북(자기 메타 앱에서 만든 토큰, 건너뛰어도 됨) → ⑥ 첫 채널(이름·틀).
키는 각자 자기 것을 넣는다(쓰는 비용도 각자 낸다). 넣은 키는 이 PC 의 .env 에만 남고 화면·기록에 다시 나오지 않는다.
키가 맞는지는 돈이 들지 않는 요청(모델 목록·목소리 목록)으로 확인하고, 틀린 키는 저장하지 않는다.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from .. import bundles as B
from .. import gemini as G
from .. import profile as profmod
from .. import release
from ..config import load_env, secret, write_env_value
from .state import StudioError, read_json, write_json

KEY_RE = {
    "claude": re.compile(r"^sk-ant-[A-Za-z0-9_\-]{20,300}$"),
    "elevenlabs": re.compile(r"^[A-Za-z0-9_\-]{20,120}$"),
}
ENV = {"claude": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY"}
STEPS = ("claude", "gemini", "elevenlabs", "youtube", "meta", "channel")
CLIENT_ID_RE = re.compile(r"^[0-9]{6,20}-[0-9a-z]{10,64}\.apps\.googleusercontent\.com$")


def _file(root: Path) -> Path:
    return Path(root) / "data" / "setup.json"


def load(root: Path) -> dict[str, Any]:
    d = read_json(_file(root))
    return d if isinstance(d, dict) else {}


def _save(root: Path, **kw: Any) -> dict[str, Any]:
    d = load(root)
    d.update(kw, updated_at=datetime.now().isoformat(timespec="seconds"))
    write_json(_file(root), d)
    return d


# ---------------------------------------------------------------------- 키 확인(돈이 들지 않는 요청)
def probe_claude(key: str, http: Any = None) -> dict[str, Any]:
    http = http or requests
    try:
        r = http.get("https://api.anthropic.com/v1/models", timeout=15,
                     headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
    except requests.RequestException as e:
        return {"ok": None, "note": f"Claude에 닿지 않았어요({type(e).__name__}). 인터넷을 확인해 주세요."}
    code = getattr(r, "status_code", 0)
    if code == 200:
        return {"ok": True, "note": "연결됨"}
    kind = _err_type(r)
    if code == 401 or kind == "authentication_error":
        return {"ok": False, "note": "키가 맞지 않아요. Claude 콘솔에서 키를 새로 만들어 그대로 붙여 넣어 주세요."}
    if code == 403 and kind == "permission_error":
        return {"ok": False, "note": "이 키로는 Claude를 쓸 수 없어요(권한). Claude 콘솔에서 결제·키 권한을 확인해 주세요."}
    if code in (403, 407):       # 회사·학교 인터넷이 막은 것(Claude가 준 답이 아니다)
        return {"ok": None, "note": "이 PC의 인터넷에서 Claude에 닿지 않아요(막혀 있어요). 다른 인터넷에서 다시 해 주세요."}
    return {"ok": None, "note": f"Claude가 지금 답을 주지 않아요(HTTP {code}). 잠시 뒤 다시 눌러 주세요."}


def _err_type(r: Any) -> str:
    """Claude API 가 준 오류 종류(authentication_error 등). Claude 답이 아니면 빈 글."""
    try:
        data = r.json()
    except Exception:
        return ""
    err = data.get("error") if isinstance(data, dict) else None
    return str(err.get("type") or "") if isinstance(err, dict) else ""


def probe_elevenlabs(key: str, http: Any = None) -> dict[str, Any]:
    http = http or requests
    try:
        r = http.get("https://api.elevenlabs.io/v1/voices", timeout=15, headers={"xi-api-key": key})
    except requests.RequestException as e:
        return {"ok": None, "note": f"일레븐랩스에 닿지 않았어요({type(e).__name__}). 인터넷을 확인해 주세요."}
    code = getattr(r, "status_code", 0)
    if code == 401:
        return {"ok": False, "note": "키가 맞지 않거나, 키를 만들 때 '목소리 읽기(Voices: Read)' 권한을 끄셨어요. "
                                     "권한을 켜고 다시 만들어 붙여 넣어 주세요."}
    if code != 200:
        return {"ok": None, "note": f"일레븐랩스가 지금 답을 주지 않아요(HTTP {code}). 잠시 뒤 다시 눌러 주세요."}
    return {"ok": True, "note": "연결됨"}


def check_client_json(text: str) -> dict[str, Any]:
    """구글 클라우드에서 받은 OAuth 클라이언트 파일(JSON)이 '데스크톱 앱' 것인지 본다. 맞으면 그 내용을 돌려준다."""
    try:
        data = json.loads(str(text or "").strip().lstrip("﻿"))
    except ValueError:
        raise StudioError("구글에서 내려받은 JSON 파일 내용이 아니에요. 파일을 그대로 골라 주세요.")
    if not isinstance(data, dict):
        raise StudioError("구글에서 내려받은 JSON 파일 내용이 아니에요.")
    if "web" in data and "installed" not in data:
        raise StudioError("'웹 애플리케이션'으로 만든 파일이에요. 클라이언트를 만들 때 유형을 '데스크톱 앱'으로 골라 다시 만들어 주세요.")
    inst = data.get("installed")
    if not isinstance(inst, dict) or not CLIENT_ID_RE.fullmatch(str(inst.get("client_id") or "")) \
            or not str(inst.get("client_secret") or "").strip():
        raise StudioError("OAuth 클라이언트 파일 모양이 아니에요. '사용자 인증 정보 → OAuth 클라이언트 ID(데스크톱 앱)'에서 "
                          "내려받은 JSON 파일을 골라 주세요.")
    return data


# ---------------------------------------------------------------------- 처음 설정
class Setup:
    """관리실(Hub)에 붙는 처음 설정. 배포판에서만 화면에 나온다(대표님 PC 판은 그대로)."""

    def __init__(self, hub: Any):
        self.hub = hub
        self.root = Path(hub.root)

    def status(self) -> dict[str, Any]:
        load_env(self.root)
        first = self.hub.first
        conn = first.connections()
        d = load(self.root)
        info = first.bundle_info()
        gem = conn.get("gemini") or {}
        steps = {
            "claude": bool(secret(ENV["claude"])),
            "gemini": bool(gem.get("has_key")) and gem.get("ok") is not False,
            "elevenlabs": bool(secret(ENV["elevenlabs"])),
            "youtube": bool(conn.get("youtube")),
            "meta": bool(conn.get("instagram")),
            "channel": bool(d.get("channel")),
        }
        return {
            "release": release.is_release(self.root), "done": bool(d.get("done")),
            "skipped": list(d.get("skipped") or []), "steps": steps,
            "client_secret": bool(conn.get("client_secret")), "youtube_channel": str(conn.get("channel") or ""),
            "channel": {"name": info["name"], "template": info["template"], "template_name": info["template_name"]},
            "templates": B.templates(), "version": release.info(self.root).get("version", ""),
        }

    def show(self) -> bool:
        """처음 설정 화면을 띄울지(배포판이고 아직 끝내지 않았을 때)."""
        return release.is_release(self.root) and not load(self.root).get("done")

    # ---- ①②③ 키
    def save_key(self, which: str, value: Any) -> dict[str, Any]:
        which = str(which or "")
        key = re.sub(r"[\s\x00-\x1f\x7f]", "", str(value or ""))
        if which == "gemini":
            self.hub.first.gemini_save_key(key)            # 모양 확인·연결 확인·저장을 그대로 쓴다
            return self.status()
        if which not in KEY_RE:
            raise StudioError("모르는 키예요.")
        if not KEY_RE[which].fullmatch(key):
            raise StudioError({"claude": "Claude 키 모양이 아니에요. 'sk-ant-'로 시작하는 키를 그대로 붙여 넣어 주세요.",
                               "elevenlabs": "일레븐랩스 키 모양이 아니에요. 복사 단추로 복사한 키를 그대로 붙여 넣어 주세요."}[which])
        res = (probe_claude if which == "claude" else probe_elevenlabs)(key)
        if res["ok"] is False:
            raise StudioError(res["note"])
        if res["ok"] is None:
            raise StudioError(res["note"] + " 키는 아직 저장하지 않았어요.")
        write_env_value(ENV[which], key, self.root)
        for s in list(self.hub._studios.values()):          # 열려 있는 채널들이 새 키를 바로 보게
            s._cache.pop("conn", None)
        if which == "elevenlabs":
            self._voice_provider("elevenlabs")
        return self.status()

    def _voice_provider(self, prov: str) -> None:
        """일레븐랩스 키를 넣었으면 첫 채널의 목소리 방식을 일레븐랩스로(목소리는 '목소리' 화면에서 고른다)."""
        from ..config import load_config, set_config_value

        paths = self.hub.first.paths
        try:
            if (load_config(paths).get("voice") or {}).get("provider") in ("windows", "silent", None):
                set_config_value("voice", "provider", prov, paths)
        except (KeyError, OSError, ValueError):
            pass

    # ---- ④ 유튜브
    def save_google_client(self, text: Any) -> dict[str, Any]:
        data = check_client_json(str(text or ""))
        target = self.hub.first.paths.client_secret
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        self.hub.first._cache.pop("conn", None)
        return self.status()

    # ---- ⑥ 첫 채널
    def name_channel(self, name: Any, template: Any, kind: Any = "") -> dict[str, Any]:
        if not release.is_release(self.root):
            raise StudioError("배포판에서만 쓰는 기능이에요.")
        first = self.hub.first
        name = B.clean_text(name, B.NAME_MAX)
        if not name:
            raise StudioError("채널 이름을 적어 주세요.")
        template = str(template or "")
        if template not in profmod.NEW_TEMPLATES:
            raise StudioError("채널 틀을 골라 주세요.")
        if template != first.profile["id"] or (template == "custom" and profmod.clean_kind(kind) != first.profile.get("kind")):
            first.change_template(template, kind)
        first.save_bundle({"name": name})
        _save(self.root, channel=True)
        return self.status()

    # ---- 건너뛰기·끝내기
    def skip(self, step: Any) -> dict[str, Any]:
        step = str(step or "")
        if step not in ("elevenlabs", "meta", "gemini"):
            raise StudioError("이 단계는 건너뛸 수 없어요.")
        d = load(self.root)
        skipped = sorted(set(d.get("skipped") or []) | {step})
        _save(self.root, skipped=skipped)
        return self.status()

    def finish(self) -> dict[str, Any]:
        st = self.status()
        if not st["steps"]["claude"]:
            raise StudioError("Claude 키는 꼭 있어야 해요(회의·대본·조사를 Claude가 해요).")
        if not st["steps"]["channel"]:
            raise StudioError("마지막으로 첫 채널 이름과 틀을 정해 주세요.")
        _save(self.root, done=True)
        return self.status()

    def reopen(self) -> dict[str, Any]:
        _save(self.root, done=False)
        return self.status()
