"""휴대폰 같은 다른 기기를 스튜디오에 등록한다(0.5.0).

PC 화면에서 '휴대폰 등록'을 누르면 6자리 숫자가 10분 동안 뜬다. 휴대폰에서 그 숫자를 넣으면
그 기기에만 1년짜리 출입증(쿠키)을 준다. 출입증 원본은 저장하지 않고 해시만 남긴다.

0.5.3(2026-12-06 대표님 요청): 사람마다 볼 수 있는 채널을 나눈다.
- 대표님(메인): PC 화면과 대표님이 등록한 기기. 모든 채널을 본다.
- 초대한 사람(예: 와이프): 대표님이 그 사람 몫으로 받은 6자리 숫자로 등록한 기기. 정해 준 채널만 보고 쓴다.
  그 사람이 새로 만든 채널은 저절로 그 사람 몫이 된다. 사람을 빼면 그 사람의 기기도 같이 빠진다.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

COOKIE = "fc_device"
CODE_MINUTES = 10
MAX_TRIES = 6
DAYS = 365


def _h(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _iso(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds") if ts else ""


class Devices:
    def __init__(self, root: Path, clock: Any = None):
        self.file = Path(root) / "data" / "devices.json"
        self.clock = clock or time.time
        self.lock = threading.RLock()
        self.data = self._load()

    def _load(self) -> dict[str, Any]:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        if not isinstance(d, dict):
            d = {}
        d.setdefault("devices", [])
        d.setdefault("pending", {})
        d.setdefault("people", [])
        return d

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.file)

    def start(self, person: str = "") -> dict[str, Any]:
        """PC 화면에서 부른다. 새 숫자를 만든다(전 숫자는 버린다). person 이 있으면 그 사람 몫의 기기로 등록된다."""
        with self.lock:
            if person and not self.person(person):
                raise ValueError("그 사람을 찾지 못했어요.")
            code = f"{secrets.randbelow(1_000_000):06d}"
            self.data["pending"] = {"code_hash": _h(code), "until": self.clock() + CODE_MINUTES * 60, "tries": 0,
                                    "person": person}
            self._save()
            who = (self.person(person) or {}).get("name", "") if person else ""
            return {"code": code, "until": _iso(self.data["pending"]["until"]), "minutes": CODE_MINUTES,
                    "person": person, "person_name": who}

    def finish(self, code: str, name: str = "", agent: str = "") -> str:
        """휴대폰이 부른다. 맞으면 출입증(원본)을 돌려준다. 틀리면 ValueError."""
        code = "".join(ch for ch in str(code or "") if ch.isdigit())
        with self.lock:
            p = self.data.get("pending") or {}
            if not p or p.get("until", 0) < self.clock():
                raise ValueError("숫자가 없거나 시간이 지났어요. PC 화면에서 '휴대폰 등록'을 다시 눌러 주세요.")
            p["tries"] = p.get("tries", 0) + 1
            if p["tries"] > MAX_TRIES:
                self.data["pending"] = {}
                self._save()
                raise ValueError("여러 번 틀려서 숫자를 지웠어요. PC 화면에서 다시 받아 주세요.")
            if not secrets.compare_digest(_h(code), p.get("code_hash", "")):
                self._save()
                raise ValueError("숫자가 맞지 않아요.")
            token = secrets.token_urlsafe(32)
            person = str(p.get("person") or "")
            if person and not self.person(person):            # 숫자를 받은 뒤에 그 사람을 뺐다
                self.data["pending"] = {}
                self._save()
                raise ValueError("초대가 취소됐어요. 대표님께 새 숫자를 받아 주세요.")
            dev = {"id": secrets.token_hex(4), "name": (name or self._guess(agent))[:40], "hash": _h(token),
                   "created": _iso(self.clock()), "last_seen": _iso(self.clock()), "agent": str(agent or "")[:160],
                   "person": person}
            self.data["devices"].append(dev)
            self.data["pending"] = {}
            self._save()
            return token

    @staticmethod
    def _guess(agent: str) -> str:
        a = (agent or "").lower()
        if "iphone" in a:
            return "아이폰"
        if "android" in a:
            return "안드로이드 휴대폰"
        if "ipad" in a:
            return "아이패드"
        return "다른 기기"

    def identify(self, token: str) -> dict[str, str] | None:
        """출입증의 기기. 맞으면 {"id": 기기 번호, "person": 사람 번호(대표님 기기는 빈 글)}."""
        if not token:
            return None
        h = _h(token)
        with self.lock:
            for d in self.data["devices"]:
                if secrets.compare_digest(d.get("hash", ""), h):
                    now = self.clock()
                    try:
                        seen = datetime.fromisoformat(d.get("last_seen") or "").timestamp()
                    except ValueError:
                        seen = 0
                    if now - seen > 300:          # 너무 자주 쓰지 않게 5분에 한 번만 적는다
                        d["last_seen"] = _iso(now)
                        self._save()
                    return {"id": str(d.get("id") or ""), "person": str(d.get("person") or "")}
        return None

    def check(self, token: str) -> bool:
        return self.identify(token) is not None

    def public(self) -> dict[str, Any]:
        with self.lock:
            p = self.data.get("pending") or {}
            names = {x["id"]: x.get("name", "") for x in self.data["people"]}
            return {"devices": [{**{k: d.get(k, "") for k in ("id", "name", "created", "last_seen")},
                                 "person": d.get("person", ""), "person_name": names.get(d.get("person", ""), "")}
                                for d in self.data["devices"]],
                    "people": [dict(x) for x in self.data["people"]],
                    "pairing": bool(p and p.get("until", 0) > self.clock()), "pair_until": _iso(p.get("until")),
                    "pair_person": str(p.get("person") or "") if p else ""}

    def revoke(self, dev_id: str) -> dict[str, Any]:
        with self.lock:
            before = len(self.data["devices"])
            self.data["devices"] = [d for d in self.data["devices"] if d.get("id") != dev_id]
            if len(self.data["devices"]) == before:
                raise ValueError("그 기기를 찾지 못했어요.")
            self._save()
        return self.public()

    # ------------------------------------------------------------------ 사람(0.5.3): 와이프처럼 자기 채널만 쓰는 사람
    def person(self, pid: str) -> dict[str, Any] | None:
        with self.lock:
            return next((dict(x) for x in self.data["people"] if x.get("id") == pid), None)

    @staticmethod
    def _clean_name(name: Any) -> str:
        return " ".join(str(name or "").split())[:20]

    def add_person(self, name: Any, bundles: list[str]) -> dict[str, Any]:
        name = self._clean_name(name)
        if not name:
            raise ValueError("이름을 적어 주세요(예: 와이프).")
        with self.lock:
            if any(x.get("name") == name for x in self.data["people"]):
                raise ValueError("같은 이름의 사람이 이미 있어요.")
            if len(self.data["people"]) >= 20:
                raise ValueError("사람은 20명까지 둘 수 있어요.")
            person = {"id": "p" + secrets.token_hex(3), "name": name, "bundles": list(dict.fromkeys(bundles)),
                      "created": _iso(self.clock())}
            self.data["people"].append(person)
            self._save()
            return dict(person)

    def update_person(self, pid: str, name: Any = None, bundles: list[str] | None = None) -> dict[str, Any]:
        with self.lock:
            p = next((x for x in self.data["people"] if x.get("id") == pid), None)
            if p is None:
                raise ValueError("그 사람을 찾지 못했어요.")
            if name is not None:
                n = self._clean_name(name)
                if not n:
                    raise ValueError("이름을 적어 주세요.")
                if any(x.get("name") == n and x is not p for x in self.data["people"]):
                    raise ValueError("같은 이름의 사람이 이미 있어요.")
                p["name"] = n
            if bundles is not None:
                p["bundles"] = list(dict.fromkeys(bundles))
            self._save()
            return dict(p)

    def grant(self, pid: str, bid: str) -> None:
        """그 사람이 만든 채널을 그 사람 몫으로."""
        with self.lock:
            p = next((x for x in self.data["people"] if x.get("id") == pid), None)
            if p is not None and bid not in p["bundles"]:
                p["bundles"].append(bid)
                self._save()

    def remove_person(self, pid: str) -> dict[str, Any]:
        """사람을 빼면 그 사람의 기기도 같이 빠진다(그 기기로는 더 들어오지 못한다). 채널과 영상은 그대로."""
        with self.lock:
            before = len(self.data["people"])
            self.data["people"] = [x for x in self.data["people"] if x.get("id") != pid]
            if len(self.data["people"]) == before:
                raise ValueError("그 사람을 찾지 못했어요.")
            self.data["devices"] = [d for d in self.data["devices"] if d.get("person", "") != pid]
            if (self.data.get("pending") or {}).get("person") == pid:
                self.data["pending"] = {}
            self._save()
        return self.public()
