"""알림: 끊기거나 막히면 PC 화면에 바로 띄우고, 자리에 없으면 텔레그램으로 휴대폰에 보낸다(0.5.0).

순서
  1. PC 화면 오른쪽 아래 알림 + 스튜디오 맨 위 빨간 띠(화면이 /api/alerts 로 읽어 간다)
  2. 자리 비움(마우스·키보드가 N분 멈춤)이면 곧장 텔레그램, 아니면 PC 알림을 N분 안에 안 누를 때 텔레그램
  3. 안 풀리면 30분마다 한 번 더(올리기 1시간 전부터는 15분마다)
  4. 풀리면 "해결됐어요" 한 줄
  5. 밤(기본 23시~7시)에는 급한 것만 바로, 나머지는 아침에 모아서

PC가 아예 꺼지면 스튜디오가 알릴 수 없으므로, 켜져 있는 동안 'PC 지킴이'(healthchecks.io 주소)에 신호를 보낸다.
신호가 끊기면 그쪽이 대표님 텔레그램·메일로 알린다.

비밀값: 텔레그램 봇 열쇠(토큰)는 secrets/telegram.json 에만 둔다(화면에도, 기록에도 다시 보이지 않는다).
"""
from __future__ import annotations

import ctypes
import html
import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import requests

from ..media import no_window

API = "https://api.telegram.org/bot{token}/{method}"
TOKEN_RE = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,80}$")
HC_RE = re.compile(r"^https://(hc-ping\.com|healthchecks\.io)/[A-Za-z0-9/_-]{8,120}$")
DEFAULTS: dict[str, Any] = {
    "idle_minutes": 5,          # 이만큼 마우스·키보드가 멈춰 있으면 자리 비움
    "ack_minutes": 5,           # PC 알림을 이만큼 안 누르면 휴대폰으로
    "repeat_minutes": 30,       # 안 풀리면 다시 알리는 간격
    "urgent_repeat_minutes": 15,
    "quiet_from": "23:00",
    "quiet_to": "07:00",
    "pc_toast": True,
    "phone": True,
    "hc_url": "",               # PC 지킴이(healthchecks.io) 신호 주소. 비밀이 아니라 설정에 둔다
}
LEVELS = ("info", "warn", "urgent")
MAX_REPEATS = 4


class NotifyError(RuntimeError):
    pass


def now_ts() -> float:
    return time.time()


def _iso(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds") if ts else ""


def idle_seconds() -> float:
    """마우스·키보드가 마지막으로 움직인 뒤 지난 시간(윈도우). 다른 OS 에서는 0."""
    if os.name != "nt":
        return 0.0
    try:
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        li = LASTINPUTINFO()
        li.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):  # type: ignore[attr-defined]
            return 0.0
        ticks = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF  # type: ignore[attr-defined]
        return max(0.0, ((ticks - li.dwTime) & 0xFFFFFFFF) / 1000.0)
    except Exception:
        return 0.0


TOAST_PS = r"""
param([string]$Data)
$d = Get-Content -Raw -Encoding UTF8 $Data | ConvertFrom-Json
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml($d.xml)
$t = [Windows.UI.Notifications.ToastNotification]::new($x)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($d.app).Show($t)
"""
TOAST_APP = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"


def pc_toast(title: str, body: str, url: str = "") -> bool:
    """윈도우 오른쪽 아래 알림(소리 포함). 실패해도 조용히 False."""
    if os.name != "nt":
        return False
    esc = lambda s: html.escape(str(s)[:240], quote=True)
    action = f'<actions><action content="지금 처리" activationType="protocol" arguments="{esc(url)}"/></actions>' if url else ""
    xml = (f'<toast scenario="reminder" launch="{esc(url)}" activationType="protocol"><visual><binding template="ToastGeneric">'
           f"<text>{esc(title)}</text><text>{esc(body)}</text></binding></visual>"
           f'<audio src="ms-winsoundevent:Notification.Reminder"/>{action}</toast>')
    try:
        td = Path(tempfile.mkdtemp(prefix="fc_toast_"))
        (td / "t.ps1").write_text(TOAST_PS, encoding="utf-8-sig")
        (td / "t.json").write_text(json.dumps({"xml": xml, "app": TOAST_APP}, ensure_ascii=False), encoding="utf-8")
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(td / "t.ps1"),
                          "-Data", str(td / "t.json")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **no_window())
        return True
    except Exception:
        return False


def _in_quiet(now: datetime, frm: str, to: str) -> bool:
    try:
        f = datetime.strptime(frm, "%H:%M").time()
        t = datetime.strptime(to, "%H:%M").time()
    except ValueError:
        return False
    cur = now.time()
    return (f <= cur or cur < t) if f > t else (f <= cur < t)


def _quiet_end(now: datetime, to: str) -> datetime:
    t = datetime.strptime(to, "%H:%M").time()
    end = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    return end if end > now else end + timedelta(days=1)


class Notifier:
    """알림 상태는 data/notify.json, 텔레그램 열쇠는 secrets/telegram.json."""

    def __init__(self, root: Path, log: Any = None, http: Any = None, toast: Callable[..., bool] | None = None,
                 idle: Callable[[], float] | None = None, clock: Callable[[], float] | None = None):
        self.root = Path(root)
        self.file = self.root / "data" / "notify.json"
        self.secret_file = self.root / "secrets" / "telegram.json"
        self.log = log
        self.http = http or requests
        self.toast = toast or pc_toast
        self.idle = idle or idle_seconds
        self.clock = clock or now_ts
        self.lock = threading.RLock()
        self.handlers: dict[str, Callable[[str], str]] = {}
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.data = self._load()
        self.studio_url = ""

    # ------------------------------------------------------------------ 저장
    def _load(self) -> dict[str, Any]:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        if not isinstance(d, dict):
            d = {}
        d.setdefault("settings", {})
        d["settings"] = {**DEFAULTS, **{k: v for k, v in d["settings"].items() if k in DEFAULTS}}
        d.setdefault("telegram", {"chat_id": None, "bot": "", "name": "", "pair_code": "", "pair_until": 0,
                                  "offset": 0, "linked_at": ""})
        d.setdefault("alerts", {})
        d.setdefault("history", [])
        d.setdefault("hc", {"last_ok": 0, "last_error": ""})
        d.setdefault("conn_seen", {})        # 묶음별로 지난번에 본 연결 상태(끊김을 알아채려고)
        return d

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.file)

    def _token(self) -> str:
        try:
            d = json.loads(self.secret_file.read_text(encoding="utf-8"))
            return str(d.get("token") or "") if isinstance(d, dict) else ""
        except (OSError, ValueError):
            return ""

    def _log(self, msg: str, *a: Any) -> None:
        if self.log:
            try:
                self.log.info("알림: " + msg, *a)
            except Exception:
                pass

    # ------------------------------------------------------------------ 화면용
    def public(self) -> dict[str, Any]:
        with self.lock:
            tg = self.data["telegram"]
            alerts = sorted((a for a in self.data["alerts"].values() if not a.get("resolved")),
                            key=lambda a: (-LEVELS.index(a.get("level", "warn")), -a.get("created", 0)))
            return {
                "settings": dict(self.data["settings"]),
                "telegram": {"has_token": bool(self._token()), "bot": tg.get("bot", ""), "linked": bool(tg.get("chat_id")),
                             "name": tg.get("name", ""), "linked_at": tg.get("linked_at", ""),
                             "pair_link": self._pair_link() if tg.get("pair_until", 0) > self.clock() else ""},
                "hc": {"on": bool(self.data["settings"].get("hc_url")), "last_ok": _iso(self.data["hc"].get("last_ok")),
                       "last_error": self.data["hc"].get("last_error", "")},
                "alerts": [self._view(a) for a in alerts],
                "history": list(self.data["history"][-20:])[::-1],
                "idle_seconds": int(self.idle()),
            }

    @staticmethod
    def _view(a: dict[str, Any]) -> dict[str, Any]:
        return {"key": a["key"], "level": a.get("level", "warn"), "title": a.get("title", ""), "body": a.get("body", ""),
                "fix": a.get("fix", "pc"), "created": _iso(a.get("created")), "acked": bool(a.get("acked")),
                "phone_sent": bool(a.get("phone_at")), "count": a.get("count", 1), "action": a.get("action", "")}

    def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            s = self.data["settings"]
            for k in ("idle_minutes", "ack_minutes", "repeat_minutes", "urgent_repeat_minutes"):
                if k in patch:
                    try:
                        s[k] = max(1, min(240, int(patch[k])))
                    except (TypeError, ValueError):
                        raise NotifyError("숫자로 넣어 주세요.")
            for k in ("quiet_from", "quiet_to"):
                if k in patch:
                    v = str(patch[k] or "").strip()
                    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
                        raise NotifyError("시간은 23:00 처럼 넣어 주세요.")
                    s[k] = v
            for k in ("pc_toast", "phone"):
                if k in patch:
                    s[k] = bool(patch[k])
            if "hc_url" in patch:
                v = str(patch["hc_url"] or "").strip()
                if v and not HC_RE.fullmatch(v):
                    raise NotifyError("PC 지킴이 주소는 https://hc-ping.com/… 처럼 생긴 주소예요.")
                s["hc_url"] = v
            self._save()
            return self.public()

    # ------------------------------------------------------------------ 텔레그램 연결
    def _call(self, method: str, token: str | None = None, **params: Any) -> Any:
        tok = token or self._token()
        if not tok:
            raise NotifyError("텔레그램 봇 열쇠(토큰)가 아직 없어요.")
        try:
            r = self.http.post(API.format(token=tok, method=method), json=params, timeout=35)
        except requests.RequestException as e:
            raise NotifyError(f"텔레그램에 닿지 않았어요: {type(e).__name__}")
        try:
            data = r.json()
        except ValueError:
            raise NotifyError(f"텔레그램 답을 읽지 못했어요(HTTP {getattr(r, 'status_code', '?')}).")
        if not data.get("ok"):
            desc = str(data.get("description") or "")
            if "Unauthorized" in desc or getattr(r, "status_code", 0) == 401:
                raise NotifyError("봇 열쇠가 맞지 않아요. BotFather 에서 받은 열쇠를 다시 넣어 주세요.")
            raise NotifyError(f"텔레그램이 거절했어요: {desc[:120]}")
        return data.get("result")

    def set_token(self, token: str) -> dict[str, Any]:
        token = re.sub(r"\s", "", str(token or ""))
        if not TOKEN_RE.fullmatch(token):
            raise NotifyError("봇 열쇠 모양이 아니에요. BotFather 가 준 '숫자:영문' 열쇠를 그대로 넣어 주세요.")
        me = self._call("getMe", token=token)
        self.secret_file.parent.mkdir(parents=True, exist_ok=True)
        self.secret_file.write_text(json.dumps({"token": token}), encoding="utf-8")
        with self.lock:
            tg = self.data["telegram"]
            new_bot = str(me.get("username") or "")
            if tg.get("bot") and tg.get("bot") != new_bot:      # 다른 봇이면 휴대폰을 다시 이어야 한다
                tg.update(chat_id=None, name="", linked_at="", offset=0)
            tg["bot"] = new_bot
            self._new_pair_code()
            self._save()
        self._log("텔레그램 봇 @%s 연결", tg["bot"])
        return self.public()

    def set_bot_name(self, name: str) -> dict[str, Any]:
        """알림 봇의 보이는 이름을 바꾼다(텔레그램 대화 목록에 보이는 이름. 봇 아이디 @… 는 그대로)."""
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:64]
        if not name:
            raise NotifyError("봇 이름을 적어 주세요.")
        self._call("setMyName", name=name)
        with self.lock:
            self.data["telegram"]["bot_name"] = name
            self._save()
        self._log("텔레그램 봇 이름을 '%s'(으)로 바꿈", name)
        return self.public()

    def _new_pair_code(self) -> None:
        tg = self.data["telegram"]
        tg["pair_code"] = secrets.token_urlsafe(9).replace("-", "a").replace("_", "b")
        tg["pair_until"] = self.clock() + 20 * 60

    def start_pairing(self) -> dict[str, Any]:
        with self.lock:
            if not self._token():
                raise NotifyError("봇 열쇠부터 넣어 주세요.")
            self._new_pair_code()
            self._save()
            return self.public()

    def _pair_link(self) -> str:
        tg = self.data["telegram"]
        return f"https://t.me/{tg.get('bot')}?start={tg.get('pair_code')}" if tg.get("bot") and tg.get("pair_code") else ""

    def unlink(self) -> dict[str, Any]:
        with self.lock:
            self.data["telegram"].update(chat_id=None, name="", linked_at="")
            self._save()
            return self.public()

    def send(self, text: str, buttons: list[list[tuple[str, str]]] | None = None) -> int | None:
        chat = self.data["telegram"].get("chat_id")
        if not chat:
            raise NotifyError("휴대폰(텔레그램)이 아직 이어지지 않았어요.")
        params: dict[str, Any] = {"chat_id": chat, "text": text[:3900], "parse_mode": "HTML",
                                  "disable_web_page_preview": True}
        if buttons:
            params["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d[:60]} for t, d in row]
                                                          for row in buttons]}
        res = self._call("sendMessage", **params)
        return (res or {}).get("message_id")

    def test(self) -> dict[str, Any]:
        self.send("✅ <b>채널 스튜디오 시험 알림</b>\n휴대폰이 울렸다면 연결이 잘 된 거예요.",
                  [[("잘 받았어요", "ok:test")]])
        self._remember("시험 알림을 휴대폰으로 보냈어요.")
        return self.public()

    def poll_once(self, timeout: int = 0) -> int:
        """텔레그램에 온 것(연결 시작, 버튼 누름)을 읽는다. 처리한 개수를 돌려준다."""
        if not self._token():
            return 0
        tg = self.data["telegram"]
        try:
            updates = self._call("getUpdates", offset=int(tg.get("offset") or 0), timeout=timeout,
                                 allowed_updates=["message", "callback_query"]) or []
        except NotifyError:
            return 0
        done = 0
        for u in updates:
            with self.lock:
                tg["offset"] = max(int(tg.get("offset") or 0), int(u.get("update_id", 0)) + 1)
            try:
                if "message" in u:
                    done += self._on_message(u["message"])
                elif "callback_query" in u:
                    done += self._on_button(u["callback_query"])
            except Exception as e:      # 한 건이 이상해도 다음 건은 읽는다
                self._log("텔레그램 처리 오류 %s", e)
        with self.lock:
            self._save()
        return done

    def _on_message(self, m: dict[str, Any]) -> int:
        text = str(m.get("text") or "").strip()
        chat = (m.get("chat") or {}).get("id")
        tg = self.data["telegram"]
        if text.startswith("/start"):
            code = text[6:].strip()
            if tg.get("pair_code") and code == tg.get("pair_code") and tg.get("pair_until", 0) > self.clock():
                frm = m.get("from") or {}
                with self.lock:
                    tg.update(chat_id=chat, name=str(frm.get("first_name") or "대표님")[:40],
                              linked_at=_iso(self.clock()), pair_code="", pair_until=0)
                self._remember("휴대폰(텔레그램)을 이었어요.")
                self.send("🔗 <b>채널 스튜디오와 이어졌어요</b>\n이제 연결이 끊기거나 막히면 여기로 알려 드릴게요.")
                return 1
            if chat != tg.get("chat_id"):
                return 0
        if chat == tg.get("chat_id") and text in ("/status", "상태"):
            open_ = [a for a in self.data["alerts"].values() if not a.get("resolved")]
            msg = "지금 막힌 곳이 없어요 ✅" if not open_ else "\n".join(f"• {a['title']}" for a in open_)
            self.send(f"<b>채널 스튜디오 상태</b>\n{html.escape(msg)}")
            return 1
        return 0

    def _on_button(self, q: dict[str, Any]) -> int:
        chat = ((q.get("message") or {}).get("chat") or {}).get("id")
        if chat != self.data["telegram"].get("chat_id"):
            return 0
        data = str(q.get("data") or "")
        act, _, key = data.partition(":")
        answer = "알겠어요"
        if act == "ok":
            self.ack(key)
            answer = "확인했어요. 다시 알리지 않을게요."
        elif act == "later":
            self.snooze(key, 60)
            answer = "1시간 뒤에 다시 알려 드릴게요."
        elif act in self.handlers:
            try:
                answer = self.handlers[act](key) or "처리했어요"
            except Exception as e:
                answer = f"처리하지 못했어요: {str(e)[:80]}"
        try:
            self._call("answerCallbackQuery", callback_query_id=q.get("id"), text=answer[:190])
        except NotifyError:
            pass
        return 1

    # ------------------------------------------------------------------ 알림
    def raise_alert(self, key: str, title: str, body: str = "", *, level: str = "warn", fix: str = "pc",
                    action: str = "", buttons: list[list[tuple[str, str]]] | None = None, repeat: bool = True) -> None:
        """같은 key 는 한 번만 알린다(이미 열려 있으면 내용만 고친다).

        repeat=False(0.7.4): 휴대폰에는 한 번만 보낸다(안 풀려도 30분마다 다시 보내지 않는다. 미리 알림용)."""
        level = level if level in LEVELS else "warn"
        with self.lock:
            a = self.data["alerts"].get(key)
            if a and not a.get("resolved"):
                if (a.get("title"), a.get("body"), a.get("level"), a.get("fix"), a.get("action"), a.get("repeat", True)) == \
                        (title, body, level, fix, action, bool(repeat)):
                    return                    # 0.7.4: 바뀐 게 없으면 파일을 다시 쓰지 않는다(10분마다 보는 미리 알림)
                a.update(title=title, body=body, level=level, fix=fix, action=action, repeat=bool(repeat))
            else:
                self.data["alerts"][key] = {"key": key, "title": title, "body": body, "level": level, "fix": fix,
                                            "action": action, "buttons": buttons or [], "created": self.clock(),
                                            "pc_at": 0, "phone_at": 0, "repeats": 0, "acked": False,
                                            "resolved": 0, "snooze_until": 0, "count": 1, "repeat": bool(repeat)}
                self._remember(f"알림: {title}")
            self._save()

    def open_keys(self, prefix: str = "") -> list[str]:
        """아직 열려 있는(풀리지 않은) 알림 열쇠 가운데 prefix 로 시작하는 것(0.7.4)."""
        with self.lock:
            return [k for k, a in self.data["alerts"].items() if k.startswith(prefix) and not a.get("resolved")]

    def forget(self, prefixes: tuple[str, ...], days: float = 7) -> int:
        """닫힌 지 days 일이 지난 알림 가운데 prefixes 로 시작하는 것을 지운다. 지운 수를 돌려준다.

        0.7.4: 미리 알림은 날마다 새 열쇠(날짜가 들어감)를 써서, 닫힌 것을 두면 알림 파일에 끝없이 쌓인다."""
        cut = self.clock() - days * 86400
        with self.lock:
            old = [k for k, a in self.data["alerts"].items()
                   if k.startswith(prefixes) and a.get("resolved") and a["resolved"] < cut]
            for k in old:
                del self.data["alerts"][k]
            if old:
                self._save()
        return len(old)

    def resolve(self, key: str, note: str = "", quiet: bool = False) -> bool:
        """알림을 닫는다. 휴대폰으로 보냈던 알림이면 '해결됐어요'를 보낸다.

        quiet=True(0.7.4): 휴대폰에 아무것도 보내지 않고 닫는다(날짜가 지나 필요 없어진 미리 알림 같은 것)."""
        with self.lock:
            a = self.data["alerts"].get(key)
            if not a or a.get("resolved"):
                return False
            a["resolved"] = self.clock()
            phone = bool(a.get("phone_at")) and not quiet
            self._remember(f"{'닫음' if quiet else '해결'}: {a['title']}")
            self._save()
        if phone and self.data["settings"].get("phone"):
            try:
                self.send(f"✅ <b>해결됐어요</b>\n{html.escape(a['title'])}" + (f"\n{html.escape(note)}" if note else ""))
            except NotifyError:
                pass
        return True

    def ack(self, key: str) -> None:
        with self.lock:
            a = self.data["alerts"].get(key)
            if a:
                a["acked"] = True
                self._save()

    def snooze(self, key: str, minutes: int) -> None:
        with self.lock:
            a = self.data["alerts"].get(key)
            if a:
                a["snooze_until"] = self.clock() + minutes * 60
                self._save()

    def seen(self, bid: str) -> dict[str, bool]:
        with self.lock:
            return dict(self.data["conn_seen"].get(bid) or {})

    def remember_seen(self, bid: str, state: dict[str, bool]) -> None:
        with self.lock:
            new = {k: bool(v) for k, v in state.items()}
            if self.data["conn_seen"].get(bid) != new:
                self.data["conn_seen"][bid] = new
                self._save()

    def _remember(self, text: str) -> None:
        h = self.data["history"]
        h.append({"at": _iso(self.clock()), "text": text[:200]})
        del h[:-200]

    def _phone_text(self, a: dict[str, Any], again: bool) -> str:
        icon = {"urgent": "🔴", "warn": "🟠", "info": "🔵"}.get(a.get("level", "warn"), "🟠")
        where = {"phone": "휴대폰에서 바로 할 수 있어요", "pc": "PC에서 해야 해요",
                 "auto": "스튜디오가 다시 해 보는 중이에요"}.get(a.get("fix", "pc"), "")
        lines = [f"{icon} <b>{'아직 안 풀렸어요 · ' if again else ''}{html.escape(a['title'])}</b>"]
        if a.get("body"):
            lines.append(html.escape(a["body"]))
        if a.get("action"):
            lines.append(f"할 일 · {html.escape(a['action'])}")
        if where:
            lines.append(f"<i>{where}</i>")
        return "\n".join(lines)

    def tick(self) -> int:
        """30초마다 부른다. 휴대폰으로 보낸 개수를 돌려준다."""
        now = self.clock()
        s = self.data["settings"]
        sent = 0
        idle = self.idle()
        quiet = _in_quiet(datetime.fromtimestamp(now), s["quiet_from"], s["quiet_to"])
        linked = bool(self.data["telegram"].get("chat_id")) and bool(self._token()) and s.get("phone")
        with self.lock:
            alerts = [a for a in self.data["alerts"].values() if not a.get("resolved") and not a.get("acked")]
        for a in alerts:
            if a.get("snooze_until", 0) > now:
                continue
            if not a.get("pc_at"):
                if s.get("pc_toast"):
                    self.toast(a["title"], a.get("body") or a.get("action") or "", self.studio_url)
                with self.lock:
                    a["pc_at"] = now
                    self._save()
            if not linked:
                continue
            urgent = a.get("level") == "urgent"
            first_due = not a.get("phone_at") and (idle >= s["idle_minutes"] * 60
                                                    or now - a.get("pc_at", now) >= s["ack_minutes"] * 60)
            gap = (s["urgent_repeat_minutes"] if urgent else s["repeat_minutes"]) * 60
            again_due = (bool(a.get("phone_at")) and now - a["phone_at"] >= gap and a.get("repeats", 0) < MAX_REPEATS
                         and a.get("repeat", True))
            if quiet and not (urgent and first_due):      # 밤에는 급한 것의 첫 알림만(다시 알림은 아침부터)
                continue
            if not (first_due or again_due):
                continue
            buttons = a.get("buttons") or []
            buttons = buttons + [[("확인했어요", f"ok:{a['key']}"), ("1시간 뒤에", f"later:{a['key']}")]]
            try:
                self.send(self._phone_text(a, again=again_due), buttons)
            except NotifyError as e:
                self._log("휴대폰으로 보내지 못함 %s", e)
                continue
            with self.lock:
                if again_due:
                    a["repeats"] = a.get("repeats", 0) + 1
                a["phone_at"] = now
                self._save()
            sent += 1
        return sent

    def morning_digest(self) -> bool:
        """조용한 시간에 미뤄 둔 알림을 아침에 한 번에 보낸다."""
        with self.lock:
            waiting = [a for a in self.data["alerts"].values()
                       if not a.get("resolved") and not a.get("acked") and not a.get("phone_at")]
        if (not waiting or not self.data["telegram"].get("chat_id") or not self._token()
                or not self.data["settings"].get("phone")):
            return False
        text = "🌅 <b>밤사이 생긴 일</b>\n" + "\n".join(f"• {html.escape(a['title'])}" for a in waiting)
        try:
            self.send(text)
        except NotifyError:
            return False
        with self.lock:
            for a in waiting:
                a["phone_at"] = self.clock()
            self._save()
        return True

    # ------------------------------------------------------------------ PC 지킴이
    def hc_ping(self) -> bool:
        url = self.data["settings"].get("hc_url") or ""
        if not url:
            return False
        try:
            r = self.http.get(url, timeout=10)
            ok = 200 <= getattr(r, "status_code", 0) < 300
        except requests.RequestException as e:
            ok, err = False, type(e).__name__
        else:
            err = "" if ok else f"HTTP {getattr(r, 'status_code', '?')}"
        with self.lock:
            if ok:
                self.data["hc"]["last_ok"] = self.clock()
                self.data["hc"]["last_error"] = ""
            else:
                self.data["hc"]["last_error"] = err
            self._save()
        return ok

    # ------------------------------------------------------------------ 돌리기
    def start(self, checks: Callable[[], None] | None = None) -> None:
        """알림 돌리기(30초마다), 텔레그램 받기(길게 기다리기), PC 지킴이(5분마다), 연결 점검(10분마다)."""
        def loop_tick() -> None:
            last_hc = last_check = 0.0
            was_quiet = False
            while not self._stop.wait(30):
                try:
                    now = self.clock()
                    if checks and now - last_check >= 600:
                        last_check = now
                        checks()
                    s = self.data["settings"]
                    q = _in_quiet(datetime.fromtimestamp(now), s["quiet_from"], s["quiet_to"])
                    if was_quiet and not q:          # 아침: 밤새 미룬 것을 한 통으로 먼저 보낸 뒤
                        self.morning_digest()
                    was_quiet = q
                    self.tick()                       # 남은 것만 하나씩 알린다
                    if now - last_hc >= 300:
                        last_hc = now
                        self.hc_ping()
                except Exception as e:
                    self._log("알림 돌리기 오류 %s", e)

        def loop_poll() -> None:
            while not self._stop.is_set():
                if not self._token():
                    self._stop.wait(15)
                    continue
                try:
                    self.poll_once(timeout=25)
                except Exception as e:
                    self._log("텔레그램 받기 오류 %s", e)
                    self._stop.wait(10)

        for fn in (loop_tick, loop_poll):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
