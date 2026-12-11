"""영상 엔진 3(웹 장면, 2026-12-06): 디자인하는AI 같은 '목소리 + 코드로 그린 모션그래픽' 설명 영상.

- 장면을 웹페이지(engine.html)로 그리고 브라우저로 한 장씩 찍어 장면 조각(mp4)을 만든다. 바뀐 장면만 다시 찍는다.
- 자막은 목소리와 낱말 단위로 맞춘다(timing.py). 롱폼은 아래에 장 카드(목차)가 흐르고, 장면 사이는 카메라가 옆으로 흐른다.
- 목소리·효과음·배경음악 섞기, 음량(-15 LUFS)은 엔진 2 와 같다. 채널 이름·판매원 표시·AI 표시는 웹페이지 안에 그린다.
- 엔진 2(render2) 는 그대로 둔다. 채널 브랜드 키트에서 engine 을 'web' 으로 고른 채널만 이 엔진을 쓴다.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from PIL import Image

from .. import look as LK
from .. import media, render2, sfx
from ..script import plain
from . import capture, timing

ENGINE = "web-1"
WEB_TPL = {"keyword": "title", "counter": "stat", "chat": "chat", "compare": "compare", "steps": "flow",
           "checklist": "checklist", "scale": "scale", "quiz": "quiz", "warning": "alert", "cta": "cta",
           # 엔진 3 에만 있는 틀(연출 감독이 고를 수 있게 director 에 알려 준다)
           "ring": "ring", "bars": "bars", "applist": "applist", "map": "map", "flow": "flow", "stat": "stat",
           "title": "title", "call": "call", "cards": "cards"}
DEFAULT_THEME = {"bg": "#121319", "glow1": "#2E5BB0", "glow2": "#4A81C7", "edge": "#1E3774", "top": "#1A2B4E",
                 "accent": "#8EC5FF", "title": "#A9C8FF", "text": "#F2F5FF", "sub": "#9AA6C2",
                 "hl": "#FFD400"}        # 0.6.1: 롱폼 강조 글자(노란색)
THEME_KEYS = tuple(DEFAULT_THEME)
Progress = Callable[[float, str], None]


# 0.6.1: 장 이름에 쓰지 않는 꾸밈 기호(✘✔·화살표·따옴표 등). 화면 글자 '✘ 개인화물 / ✔ 신당동용달' 이 '✗ 개인화물 ✓' 처럼 나오지 않게
_CH_SYMBOLS = re.compile(r"[✘✔✗✓❌⭕○●◯×▶◀►◄•→←↑↓⇒⇨➜➔\"'“”‘’「」『』《》〈〉\[\]{}()<>#*_~^]+")


def chapter_name(text: str, limit: int = 20) -> str:
    """장 이름: 꾸밈 기호를 빼고, ' / '·'→'·'|' 로 이어진 화면 글자는 앞 토막만 쓴다."""
    t = plain(str(text or ""))
    for sep in (" / ", "→", "|", " ／ "):
        if sep in t:
            head = t.split(sep)[0]
            if len(_CH_SYMBOLS.sub(" ", head).strip()) >= 4:
                t = head
                break
    t = _CH_SYMBOLS.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip(" ,.·:-=")
    t = short_name(t, limit)
    return re.sub(r"(\s+(vs|VS|및|와|과|·|-|=))+$", "", t).strip()


def korean_today() -> str:
    """카카오톡 대화방 날짜 줄에 쓰는 오늘 날짜('2026년 12월 7일 월요일')."""
    import datetime as _dt
    d = _dt.date.today()
    return f"{d.year}년 {d.month}월 {d.day}일 {'월화수목금토일'[d.weekday()]}요일"


def short_name(text: str, limit: int) -> str:
    """띄어쓰기에서 끊어 limit 글자 안쪽으로(낱말 가운데서 자르지 않는다)."""
    t = re.sub(r"\s+", " ", plain(str(text or ""))).strip(" ,.·")
    if len(t) <= limit:
        return t
    cut = t[:limit + 1].rsplit(" ", 1)[0].strip(" ,.·")
    return cut if len(cut) >= 4 else t[:limit]


def clean_theme(value: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(value, dict):
        for k, v in value.items():
            if k in THEME_KEYS and re.fullmatch(r"#[0-9A-Fa-f]{6}", str(v or "").strip()):
                out[k] = str(v).strip().upper()
    return out


class WebRenderer(render2.Renderer2):
    engine = "web"

    def __init__(self, cfg: dict[str, Any], fonts_dir: Path, footage_dir: Path | None = None,
                 bgm_dir: Path | None = None, shape: str = "short", logo: Path | None = None, scale: float = 1.0):
        super().__init__(cfg, fonts_dir, footage_dir, bgm_dir, shape=shape, logo=logo)
        b = ((cfg.get("video") or {}).get("brand") or {})
        self.web_theme = {**DEFAULT_THEME, **clean_theme(b.get("web_theme"))}
        self.scale = max(0.25, min(1.0, float(scale or 1.0)))
        self.long = self.shape != "short"
        self.td = 0.8 if self.long else 0.6
        self.dark_video = True

    # ------------------------------------------------------------------ 글꼴
    def font_faces(self) -> list[dict[str, Any]]:
        fd = Path(self.fonts_dir)

        def pick(*names: str) -> Path | None:
            for n in names:
                p = fd / n
                if p.exists():
                    return p
            return None
        title = pick("Pretendard-ExtraBold.otf", "Pretendard-Black.otf", "NotoSansKR-Black.otf")
        body = pick("Pretendard-SemiBold.otf", "Pretendard-Bold.otf", "NotoSansKR-Bold.otf")
        black = pick("Pretendard-Black.otf", "Pretendard-ExtraBold.otf", "NotoSansKR-Black.otf")    # 0.6.1 큰 제목
        out = []
        if black:
            out.append({"family": "WS Black", "src": black.resolve().as_uri(), "weight": 900})
        if title:
            out.append({"family": "WS Title", "src": title.resolve().as_uri(), "weight": 900})
        if body:
            out.append({"family": "WS Body", "src": body.resolve().as_uri(), "weight": 700})
        return out

    def plans(self, script: dict[str, Any], direction: dict[str, Any] | None) -> list[dict[str, Any]]:
        """엔진 2 와 같이 다듬되, 엔진 3 에만 있는 틀(ring·bars·applist·map 등)은 지우지 않고 남긴다."""
        out = super().plans(script, direction)
        raw = list((direction or {}).get("scenes") or [])
        for i, p in enumerate(out):
            r = raw[i] if i < len(raw) and isinstance(raw[i], dict) else {}
            m = r.get("motion")
            if m in WEB_TPL and p.get("visual") != "footage":
                p["motion"] = m
                # 엔진 3 틀은 항목을 '이름 | 값 | 꼬리표' 처럼 길게 쓸 수 있다
                items = [str(x).strip()[:60] for x in (r.get("items") or []) if str(x).strip()][:8]
                if items:
                    p["items"] = items
        return out

    # ------------------------------------------------------------------ 장면 정보(웹페이지에 넘길 것)
    def _contain(self, plan: dict[str, Any], img: Path) -> bool:
        """넣은 그림(캡처·회의 그림·붙인 사진)이 그림 틀과 비율이 많이 다르면 자르지 않고 통째로 보인다(뒤에는 흐린 그림).
        0.6.3 보완(2026-12-08): 롱폼용 16:9 캡처를 쇼츠 틀(960x1060)에 꽉 채우면 양옆이 절반 가까이 잘렸다.
        제미니가 그린 그림은 예전처럼 틀을 꽉 채운다."""
        if not str(plan.get("image_prompt") or "").strip().startswith("("):
            return False
        try:
            with Image.open(img) as im:
                w, h = im.size
        except Exception:
            return False
        fw, fh = (1424, 801) if self.long else (960, 1060)
        return w > 0 and h > 0 and abs(math.log((w / h) / (fw / fh))) > 0.3

    def _tpl(self, plan: dict[str, Any]) -> str:
        return WEB_TPL.get(str(plan.get("motion") or ""), "title")

    def _cues(self, items: list[str], words: list[tuple[str, float]], t0: float, t1: float) -> list[float | None]:
        """항목(목록·단계)이 말에 나올 때 화면에도 뜨게: 항목의 앞 글자가 처음 나오는 낱말의 시각."""
        out: list[float | None] = []
        last = t0
        for it in items:
            head = plain(str(it).split("|")[0])
            head = re.sub(r"^[^:：]{1,14}[:：]\s*", "", head)          # 0.6.1: 카톡 말풍선 '나: 말' 은 말 부분으로
            key = re.sub(r"[^0-9A-Za-z가-힣]", "", head)[:3]
            hit = None
            if len(key) >= 2:
                for w, t in words:
                    if t >= last and key[:2] in re.sub(r"[^0-9A-Za-z가-힣]", "", w):
                        hit = max(t0 + 0.35, t - 0.15)
                        break
            out.append(hit)
            if hit is not None:
                last = hit
        # 앞뒤가 뒤바뀐 시각은 버린다(그때는 고르게 나눈 시각을 쓴다)
        good = [x for x in out if x is not None]
        if good != sorted(good) or len(good) < max(1, len(items) // 2):
            return [None] * len(items)
        return out

    def comp(self, script: dict[str, Any], plans: list[dict[str, Any]], spans: list[tuple[float, float]],
             total: float, work: Path) -> dict[str, Any]:
        scenes = script["scenes"]
        ranges = self.frames_of(script, spans, total)
        fps = self.fps
        out_sc: list[dict[str, Any]] = []
        caps: list[dict[str, Any]] = []
        aligned = 0
        for i, (k0, k1) in enumerate(ranges):
            plan, sc = plans[i], scenes[i]
            t0, t1 = k0 / fps, k1 / fps
            a, b = spans[i]
            nxt = spans[i + 1][0] if i + 1 < len(spans) else total
            al = timing.load_align(work / f"voice_{i:02d}.words.json")
            words, exact = timing.word_times(plain(sc.get("say", "")), a, b, al, work / f"voice_{i:02d}.wav")
            aligned += 1 if exact else 0
            keys = render2.highlights(sc.get("show", ""), plan.get("title", ""))
            # 0.7.3: 자막을 키우면 한 줄에 들어가는 글자 수를 그만큼 줄인다(작게 하면 늘린다)
            scale = float(self.look_now["caption"]["scale"])
            if self.long:
                # 0.6.3: 한 문장은 한 화면에(두 줄까지). 예전에는 한 줄 34자에서 잘려 다음 화면으로 넘어갔다
                caps += timing.chunks(words, max(12, round(32 / scale)), 2, nxt, keys)
            else:
                caps += timing.chunks(words, max(6, round(13 / scale)), 2, nxt, keys)
            tpl = self._tpl(plan)
            data: dict[str, Any] = {"title": plan.get("title", ""), "items": list(plan.get("items") or []),
                                    "number": plan.get("number", ""), "camera": plan.get("camera", "zoom_in")}
            img = work / plan["image"] if plan.get("image") else None
            if plan.get("visual") == "image" and img is not None and img.exists():
                if plan.get("motion") in (None, "", "none"):
                    tpl = "image"
                    data["src"] = img.resolve().as_uri()
                    if self._contain(plan, img):
                        data["fit"] = "contain"
                else:
                    data["bgimg"] = img.resolve().as_uri()
                data["_sig"] = render2.file_sig(img)
            elif plan.get("visual") == "footage" and plan.get("clip"):
                clip = work / str(plan["clip"])        # 0.7.2 대표님이 찍은 영상(몇 초부터)
                if clip.exists():
                    tpl = "footage"
                    data["src"] = clip.resolve().as_uri()
                    data["offset"] = round(float(plan.get("clip_start") or 0), 2)
                    data["user"] = True
                    if self.foot_fit(clip) == "contain":
                        data["fit"] = "contain"
                    data["_sig"] = render2.file_sig(clip)
            elif plan.get("visual") == "footage":
                foot = self.pick_footage(f"{i}:{plan.get('title', '')}")
                if foot is not None:
                    tpl = "footage"
                    data["src"] = Path(foot).resolve().as_uri()
                    data["offset"] = round((i * 3.7) % 20, 2)
                    data["_sig"] = render2.file_sig(Path(foot))
            elif plan.get("_backdrop") and (work / plan["_backdrop"]).exists():
                data["bgimg"] = (work / plan["_backdrop"]).resolve().as_uri()
                data["_sig"] = render2.file_sig(work / plan["_backdrop"])
            if tpl in ("flow", "checklist", "chat", "applist", "cards") and data["items"]:
                data["cues"] = self._cues(data["items"], words, t0, t1)
            if tpl == "cta" and not data["title"]:
                data["title"] = plain(sc.get("show", ""))[:24]
            tr = "pan"
            if tpl in ("image", "footage"):
                tr = "zoom"
            elif tpl == "cta":
                tr = "fade"
            elif not self.long and i % 2 == 0:
                tr = "rise"
            out_sc.append({"t0": round(t0, 4), "t1": round(t1, 4), "tpl": tpl, "data": data, "tr": tr, "td": self.td})
        comp = {"W": self.W, "H": self.H, "fps": fps, "dur": round(total, 3), "scenes": out_sc, "captions": caps,
                "theme": dict(self.web_theme), "fonts": self.font_faces(),
                "brand": {"name": self.channel_name, "logo": self.logo.resolve().as_uri() if self.logo else "",
                          **self._contact()},
                "disclosure": self.disclosure, "ai_mark": self.ai_mark,
                "cap": dict(self.look_now["caption"]),     # 0.7.3 자막 크기·글자색·강조색·높이
                "chapters": self.chapters(script, plans, out_sc, total) if self.long else [],
                "today": korean_today(),
                "aligned": aligned, "n_scenes": len(out_sc)}
        return comp

    def _contact(self) -> dict[str, str]:
        """마무리 장면에 띄울 문의처(묶음 설정의 문의처 이름·주소). 주소가 없으면 띄우지 않는다."""
        ch = (getattr(self, "cfg", None) or {}).get("channel") or {}
        if not str(ch.get("open_chat_url") or "").strip():
            return {"contact": "", "contact_label": ""}
        return {"contact": str(ch.get("open_chat_name") or "").strip()[:30],
                "contact_label": str(ch.get("contact_label") or "오픈채팅").strip()[:12]}

    def chapters(self, script: dict[str, Any], plans: list[dict[str, Any]], scenes: list[dict[str, Any]],
                 total: float) -> list[dict[str, Any]]:
        """롱폼 아래 장 카드. 대본에 chapters 가 있으면 그대로, 없으면 길이를 보고 3~5장으로 나눈다."""
        given = script.get("chapters")
        if isinstance(given, list) and given:
            out = []
            for c in given[:6]:
                try:
                    i = max(0, min(len(scenes) - 1, int(c.get("scene", 0))))
                except (TypeError, ValueError, AttributeError):
                    continue
                out.append({"name": chapter_name(str(c.get("name", "")), 20), "t0": scenes[i]["t0"]})
            return sorted(out, key=lambda x: x["t0"])
        n = len(scenes)
        if n < 4:
            return []
        k = max(2, min(5, round(total / 50)))
        k = min(k, n // 2)
        bounds = [0]
        for j in range(1, k):
            want = total * j / k
            # 큰 글자 장면(구역 제목)에서 끊기는 게 좋다. 0.6.2: 넣은 캡처 장면은 앞 장면에 이어 보여 주는 화면이라
            # 장이 시작되는 자리로 고르지 않는다(장 이름이 '누르면 계산서 오더입니다' 같은 캡처 설명이 됐다)
            def cost(i: int) -> float:
                pl = plans[i] if i < len(plans) else {}
                inserted = pl.get("visual") == "image" and str(pl.get("image_prompt") or "").strip().startswith("(")
                return abs(scenes[i]["t0"] - want) - (4 if scenes[i]["tpl"] == "title" else 0) + (8 if inserted else 0)
            cand = min(range(1, n), key=cost)
            if cand not in bounds and cand > bounds[-1]:
                bounds.append(cand)
        out = []
        for j, i in enumerate(bounds):
            out.append({"name": chapter_name(script["scenes"][i].get("show") or plans[i].get("title") or "", 20) or f"{j + 1}장",
                        "t0": scenes[i]["t0"]})
        return out

    # ------------------------------------------------------------------ 만들기
    def _seg_key(self, comp: dict[str, Any], i: int, n: int) -> str:
        sc = comp["scenes"]
        t0, t1 = sc[i]["t0"], sc[i]["t1"]
        caps = [c for c in comp["captions"] if c["t1"] > t0 - 0.01 and c["t0"] < t1]
        blob = {"engine": ENGINE, "html": render2.file_sig(capture.ENGINE), "W": self.W, "H": self.H, "fps": self.fps,
                "scale": self.scale, "crf": self.crf, "n": n, "scene": sc[i], "prev": sc[i - 1] if i else None,
                "caps": caps, "chap": comp.get("chapters"), "theme": comp["theme"], "fonts": comp["fonts"],
                "brand": comp["brand"], "disc": comp["disclosure"], "ai": comp["ai_mark"],
                "dur": comp["dur"] if i == len(sc) - 1 else None}
        if comp.get("cap") and not LK.caption_is_default(comp["cap"]):
            blob["cap"] = comp["cap"]             # 0.7.3 자막 모양을 바꾼 영상만(예전 조각 열쇠는 그대로)
        return hashlib.sha1(json.dumps(blob, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()

    def _encode_jpegs(self, frames: Iterable[bytes], n: int, out: Path) -> None:
        tmp = out.with_name(out.stem + ".part.mp4")
        W, H = int(round(self.W * self.scale)), int(round(self.H * self.scale))
        W, H = W - W % 2, H - H % 2
        cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(self.fps),
               "-c:v", "mjpeg", "-i", "pipe:0", "-vf", f"scale={W}:{H}:flags=bicubic,format=yuv420p", "-frames:v", str(n),
               "-c:v", "libx264", "-preset", self.preset, "-crf", str(self.crf), "-r", str(self.fps),
               "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(tmp)]
        with tempfile.TemporaryFile() as err:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, **media.no_window())
            assert proc.stdin is not None
            try:
                for b in frames:
                    proc.stdin.write(b)
            except BrokenPipeError:
                pass
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                code = proc.wait()
            if code != 0:
                err.seek(0)
                raise RuntimeError("장면 영상 만들기 실패: " + err.read().decode("utf-8", "replace")[:600])
        tmp.replace(out)

    def render(self, script: dict[str, Any], direction: dict[str, Any] | None, spans: list[tuple[float, float]],
               total: float, voice_wav: Path, out_mp4: Path, work: Path, key: str,
               progress: Progress | None = None) -> dict[str, Any]:
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        seg_dir = work / ("segments_web" if self.scale >= 0.999 else "segments_web_preview")
        seg_dir.mkdir(parents=True, exist_ok=True)
        plans = self.plans(script, direction)
        comp = self.comp(script, plans, spans, total, work)
        ranges = self.frames_of(script, spans, total)
        n_total = ranges[-1][1]
        say = progress or (lambda f, t: None)
        files: list[Path] = []
        made, reused = [], []
        cues: list[tuple[float, str]] = []
        drops: list[float] = []
        todo: list[tuple[int, int, int, Path]] = []
        foot_audio: list[tuple[Any, ...]] = []      # 0.7.2 대표님 영상의 원래 소리(작게) · 0.7.3 장면마다 크기
        for i, (k0, k1) in enumerate(ranges):
            plan = plans[i]
            t0 = k0 / self.fps
            if plan.get("visual") == "footage" and plan.get("clip") and (work / str(plan["clip"])).exists():
                foot_audio.append((t0, (k1 - k0) / self.fps, work / str(plan["clip"]),
                                   float(plan.get("clip_start") or 0), plan.get("orig_gain", self.orig_gain)))
            fx = str(plan.get("sfx") or "none")
            if fx == "ding":                      # 음이 있는 소리는 쓰지 않는다(편집 규칙)
                fx = "pop"
            if fx != "none":
                cues.append((t0 if i else 0.02, fx))
            if plan.get("drop") or comp["scenes"][i]["tpl"] == "alert":
                drops.append(t0)
            seg = seg_dir / f"w{i:02d}_{self._seg_key(comp, i, k1 - k0)[:12]}.mp4"
            files.append(seg)
            if seg.exists() and seg.stat().st_size > 1000:
                reused.append(i)
            else:
                todo.append((i, k0, k1, seg))
        if todo:
            live = work / "live.jpg"
            last_live = [0.0]
            done_frames = sum(ranges[i][1] - ranges[i][0] for i in reused)
            with capture.Page(self.W, self.H, scale=self.scale) as pg:
                pg.load(comp)
                for i, k0, k1, seg in todo:
                    say(done_frames / n_total * 0.85, f"{i + 1}번 장면을 찍는 중이에요")

                    def frames(i: int = i, k0: int = k0, k1: int = k1, base: int = done_frames):
                        for k in range(k0, k1):
                            b = pg.shot(k / self.fps)
                            now = time.time()
                            if now - last_live[0] > 0.8:
                                last_live[0] = now
                                try:
                                    live.write_bytes(b)
                                except OSError:
                                    pass
                                say((base + k - k0) / n_total * 0.85, f"{i + 1}번 장면을 찍는 중이에요({(k - k0) * 100 // max(1, k1 - k0)}%)")
                            yield b
                    self._encode_jpegs(frames(), k1 - k0, seg)
                    made.append(i)
                    done_frames += k1 - k0
            try:
                live.unlink()
            except OSError:
                pass
        keep = {f.name for f in files}
        for old in seg_dir.glob("w*_*.mp4"):
            if old.name not in keep:
                try:
                    old.unlink()
                except OSError:
                    pass
        say(0.88, "조각을 이어 붙이고 소리를 넣는 중이에요")
        mood = str((direction or {}).get("music") or "calm")
        music_info = self._assemble_web(files, total, n_total, voice_wav, cues, drops, mood, key, out_mp4,
                                        foot_audio=foot_audio)
        sheet = out_mp4.with_name(out_mp4.stem + "_장면.png")
        try:
            self.sheet(script, plans, work, spans, total, sheet, comp=comp)
        except Exception:
            sheet = out_mp4.with_name(out_mp4.stem + "_장면.png")
        return {"path": str(out_mp4), "seconds": round(total, 2), "frames": n_total, "contact_sheet": str(sheet),
                "made": made, "reused": reused, "music": music_info,
                "footage": any(p["visual"] == "footage" for p in plans), "bgm": bool(music_info),
                "ai_images": sum(1 for p in plans if p["visual"] == "image" and p.get("image") and (work / p["image"]).exists()),
                "shape": self.shape, "engine": "web", "aligned": comp["aligned"], "scenes": comp["n_scenes"],
                "chapters": [{"name": c["name"], "t0": round(float(c["t0"]), 2)} for c in comp.get("chapters") or []]}

    def _assemble_web(self, files: list[Path], total: float, n_frames: int, voice_wav: Path,
                      cues: list[tuple[float, str]], drops: list[float], mood: str, key: str, out_mp4: Path,
                      foot_audio: list[tuple[Any, ...]] | None = None) -> dict[str, Any]:
        fps = self.fps
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            lst = tdp / "list.txt"
            lst.write_text("".join("file '" + f.resolve().as_posix().replace("'", "'\\''") + "'\n" for f in files), encoding="utf-8")
            fx = sfx.write_stereo(tdp / "sfx.wav", sfx.track(cues, total))
            music_info: dict[str, Any] = {}
            bgm_wav = None
            if self.music_on:
                bed, music_info = sfx.music_bed(total, mood, key, self.bgm_dir, drops, self.music_db,
                                                prefer=self.music_file)
                bgm_wav = sfx.write_stereo(tdp / "bgm.wav", bed)
            orig = render2.footage_sound(foot_audio or [], total, self.orig_gain)
            orig_wav = sfx.write_stereo(tdp / "orig.wav", orig) if orig is not None else None
            cmd = [media.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                   "-i", str(voice_wav), "-i", str(fx)]
            if bgm_wav:
                cmd += ["-i", str(bgm_wav)]
            if orig_wav:
                cmd += ["-i", str(orig_wav)]
            vf = f"[0:v]setsar=1,fps={fps},format=yuv420p[v]"
            af = render2.mix_audio(1, 2, 3 if bgm_wav else None, (4 if bgm_wav else 3) if orig_wav else None,
                                   self.sfx_volume)
            cmd += ["-filter_complex", f"{vf};{af}", "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
                    "-c:v", "libx264", "-preset", self.preset, "-crf", str(self.crf), "-r", str(fps), "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart", str(out_mp4)]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **media.no_window())
            if proc.returncode != 0:
                raise RuntimeError("영상 합치기 실패: " + proc.stderr.strip()[:700])
        return music_info

    # ------------------------------------------------------------------ 미리 보기 그림
    def _stills(self, comp: dict[str, Any], times: list[float]) -> list[Image.Image]:
        import io
        out = []
        with capture.Page(self.W, self.H, scale=1.0, quality=90) as pg:
            pg.load(comp)
            for t in times:
                out.append(Image.open(io.BytesIO(pg.shot(t))).convert("RGB"))
        return out

    def _settle_times(self, comp: dict[str, Any]) -> list[float]:
        out = []
        for s in comp["scenes"]:
            t0, t1 = s["t0"], s["t1"]
            out.append(min(t1 - 0.05, t0 + max(1.6, (t1 - t0) * 0.7)))
        return out

    def _fake_spans(self, script: dict[str, Any]) -> tuple[list[tuple[float, float]], float]:
        spans, t = [], 0.3
        for sc in script["scenes"]:
            d = max(2.5, len(plain(sc.get("say", ""))) * 0.135)
            spans.append((t, t + d))
            t += d + 0.25
        return spans, t + 0.4

    def still(self, script: dict[str, Any], plan: dict[str, Any], i: int, work: Path,
              spans: list[tuple[float, float]] | None = None, total: float | None = None,
              captions: bool = True) -> Image.Image:
        if not (spans and total):
            spans, total = self._fake_spans(script)
        plans = self.plans(script, None)
        plans[i] = plan
        comp = self.comp(script, plans, spans, total, work)
        if not captions:
            comp["captions"] = []
        return self._stills(comp, [self._settle_times(comp)[i]])[0]

    def board(self, script: dict[str, Any], plans: list[dict[str, Any]], work: Path,
              spans: list[tuple[float, float]] | None = None, total: float | None = None,
              only: list[int] | None = None) -> list[str]:
        d = work / "board"
        d.mkdir(parents=True, exist_ok=True)
        if not (spans and total):
            spans, total = self._fake_spans(script)
        comp = self.comp(script, plans, spans, total, work)
        times = self._settle_times(comp)
        names = [f"board/b{i:02d}.jpg" for i in range(len(plans))]
        want = [i for i in range(len(plans)) if only is None or i in only or not (work / names[i]).exists()]
        size = (432, 768) if self.shape == "short" else (768, 432)
        if want:
            for i, img in zip(want, self._stills(comp, [times[i] for i in want])):
                img.resize(size, Image.LANCZOS).save(work / names[i], quality=86)
        return names

    def sheet(self, script: dict[str, Any], plans: list[dict[str, Any]], work: Path, spans: list[tuple[float, float]],
              total: float, out: Path, comp: dict[str, Any] | None = None) -> Path:
        comp = comp or self.comp(script, plans, spans, total, work)
        imgs = self._stills(comp, self._settle_times(comp))
        tw_, th_ = (360, 640) if self.shape == "short" else (640, 360)
        thumbs = [im.resize((tw_, th_), Image.LANCZOS) for im in imgs]
        cols = 4 if self.shape == "short" else 3
        rows = (len(thumbs) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * tw_ + (cols + 1) * 12, rows * th_ + (rows + 1) * 12), (24, 24, 24))
        for i, t in enumerate(thumbs):
            r, c = divmod(i, cols)
            sheet.paste(t, (12 + c * (tw_ + 12), 12 + r * (th_ + 12)))
        sheet.save(out)
        return out

    def frame_at(self, script: dict[str, Any], direction: dict[str, Any] | None, i: int, work: Path,
                 spans: list[tuple[float, float]], total: float) -> Image.Image:
        plans = self.plans(script, direction)
        comp = self.comp(script, plans, spans, total, work)
        comp["captions"] = []
        return self._stills(comp, [self._settle_times(comp)[i]])[0]

    # ------------------------------------------------------------------ 점검(이 PC 에서 웹 장면을 찍을 수 있는지)
    def selftest(self, out_mp4: Path) -> dict[str, Any]:
        """3장면 짜리 시험 영상(목소리 없음)을 만들어 본다. 걸린 시간과 초당 틀 수를 돌려준다."""
        script = {"title": "점검", "scenes": [
            {"say": "같은 승용차로 퀵을 하는데, 왜 매출이 1.5배나 차이 날까요?", "show": "매출 1.5배"},
            {"say": "계산서 오더를 잡는 순서는 이렇게 세 단계예요.", "show": "세 단계"},
            {"say": "의정부에서 부산까지 이렇게 이어서 가요.", "show": "경로"}]}
        d = {"scenes": [
            {"visual": "motion", "motion": "keyword", "title": "같은 승용차 퀵인데 매출이 *1.5배*?", "sfx": "none"},
            {"visual": "motion", "motion": "steps", "title": "계산서 오더 잡는 순서", "items": ["내 승용차", "사업자 등록", "계산서 오더"]},
            {"visual": "motion", "motion": "map", "title": "장거리 *합배송*", "items": ["의정부", "대구", "부산"]}]}
        work = out_mp4.parent
        work.mkdir(parents=True, exist_ok=True)
        spans, total = self._fake_spans(script)
        plans = self.plans(script, d)
        comp = self.comp(script, plans, spans, total, work)
        n = int(round(total * self.fps))
        t0 = time.time()
        with capture.Page(self.W, self.H, scale=self.scale) as pg:
            pg.load(comp)
            self._encode_jpegs((pg.shot(k / self.fps) for k in range(n)), n, out_mp4)
        sec = time.time() - t0
        return {"ok": out_mp4.exists() and out_mp4.stat().st_size > 1000, "seconds": round(sec, 1),
                "frames": n, "fps": round(n / max(0.01, sec), 1), "file": out_mp4.name}

