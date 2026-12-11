"""0.5.1 영상 연출 도우미: 연출안 짜기, 장면 그림(제미니), 미리 보기, 썸네일, 장면 고치기.

production(단계 실행)과 engine(화면에서 누르는 일)이 함께 쓴다.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image

from .. import director as D
from .. import gemini as G
from .. import motion, picfix, qa, render2, thumbs
from ..config import secret
from . import footclip as FC
from .state import StudioError, now_iso

SHAPES = tuple(render2.SHAPES)


def shape_of(p: dict[str, Any] | None) -> str:
    s = (p or {}).get("shape")
    return s if s in SHAPES else "short"


def aspect(shape: str) -> str:
    return "9:16" if shape == "short" else "16:9"


def bgm_dir(app: Any) -> Path:
    """배경음악 폴더: 묶음 폴더에 곡이 있으면 그것, 없으면 함께 쓰는 assets\\bgm."""
    from .. import sfx

    own = app.paths.bgm
    if sfx.library(own):
        return own
    return Path(app.paths.fonts).parent / "bgm"


def logo_file(app: Any) -> Path | None:
    """영상 왼쪽 위에 넣을 채널 로고: 묶음 폴더의 assets/logo.png(없으면 None, 이름만 넣는다)."""
    f = Path(app.paths.home) / "assets" / "logo.png"
    return f if f.exists() else None


def web_engine(cfg: dict[str, Any]) -> bool:
    """이 채널이 영상 엔진 3(웹 모션그래픽)을 쓰는지. 브랜드 키트의 engine 이 'web' 이면 쓴다."""
    return str((((cfg.get("video") or {}).get("brand") or {}).get("engine") or "")) == "web"


def renderer(app: Any, shape: str, scale: float = 1.0) -> render2.Renderer2:
    if web_engine(app.cfg):
        from ..webscene import WebRenderer
        return WebRenderer(app.cfg, app.paths.fonts, app.paths.footage, bgm_dir(app), shape=shape,
                           logo=logo_file(app), scale=scale)
    return render2.Renderer2(app.cfg, app.paths.fonts, app.paths.footage, bgm_dir(app), shape=shape,
                             logo=logo_file(app))


def thumb_conf(cfg: dict[str, Any]) -> dict[str, Any]:
    """0.7.1: 이 채널 썸네일 설정(디자인·규칙·참고 분석). 작업실이 thumb.json 에서 읽어 cfg['thumb'] 에 넣는다."""
    t = cfg.get("thumb")
    return t if isinstance(t, dict) else {}


def thumb_design(cfg: dict[str, Any]) -> str:
    return thumbs.clean_design(thumb_conf(cfg).get("design"))


def gemini_key() -> str:
    for env in G.ENVS:
        v = secret(env)
        if v:
            return v
    return ""


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """그림 설정: 스타일, 영상 한 편에 그릴 최대 장 수, 모델. 브랜드 키트(video.brand)에서 고칠 수 있다."""
    v = cfg.get("video") or {}
    b = v.get("brand") or {}
    return {
        "style": str(b.get("image_style") or v.get("image_style") or D.DEFAULT_STYLE)[:400],
        "max_images": int(b.get("max_images") or v.get("max_images") or 5),
        "scene_model": str(v.get("scene_model") or G.SCENE_MODEL),
        "thumb_model": str(v.get("thumb_model") or G.THUMB_MODEL),
        "ai_label": bool(b.get("ai_label", True)),
    }


def script_sig(script: dict[str, Any]) -> str:
    keep = {"title": script.get("title"), "hook": script.get("hook"),
            "scenes": [(s.get("kind"), s.get("say"), s.get("show")) for s in script.get("scenes") or []]}
    return hashlib.sha1(json.dumps(keep, ensure_ascii=False).encode()).hexdigest()[:16]


# ---------------------------------------------------------------------- 연출안
def plan_direction(app: Any, script: dict[str, Any], shape: str, feedback: str = "",
                   previous: dict[str, Any] | None = None, notes: str = "") -> dict[str, Any]:
    """연출 감독(Claude)에게 연출안을 받는다. 못 받으면 규칙으로 짠다."""
    st = settings(app.cfg)
    has_images = bool(gemini_key())
    raw: dict[str, Any] | None = None
    why = ""
    try:
        kw: dict[str, Any] = {"notes": notes} if notes else {}
        if web_engine(app.cfg):
            kw["web"] = True
        raw = app.brain.direct(script, shape, st["style"], st["max_images"], has_images, feedback, previous, **kw)
        raw["by"] = "Claude"
    except Exception as e:                      # Claude 가 안 되면 규칙으로(영상은 만들 수 있게)
        why = f"연출 감독에게 답을 받지 못해서 기본 연출로 짰어요({type(e).__name__}: {str(e)[:120]})"
        raw = D.local(script, shape)
    d = D.normalize(raw, script, shape, st["max_images"], has_images, web=web_engine(app.cfg),
                    thumb_design=thumb_design(app.cfg))
    d["sig"] = script_sig(script)
    d["said"] = [_said(s.get("say", "")) for s in script.get("scenes") or []]   # 장면마다 짤 때의 말(넣은 그림 지키기)
    d["shape"] = shape
    d["at"] = now_iso()
    if why:
        d["note"] = why
    if previous:                                 # 그림 프롬프트가 같으면 그린 그림을 그대로 쓴다
        old = previous.get("scenes") or []
        for i, p in enumerate(d["scenes"]):
            if i < len(old) and old[i].get("image") and old[i].get("image_prompt") == p.get("image_prompt"):
                p["image"] = old[i]["image"]
    return d


def ensure_direction(app: Any, p: dict[str, Any], feedback: str = "", force: bool = False) -> dict[str, Any]:
    d = p.get("direction")
    if d and not force and not feedback and d.get("sig") == script_sig(p["script"]) and d.get("shape") == shape_of(p):
        return d
    ms_notes = "\n".join(f"- {x}" for x in ((p.get("meeting_script") or {}).get("notes") or []))
    nd = plan_direction(app, p["script"], shape_of(p), feedback, d if (d and feedback) else None, ms_notes)
    if d and d.get("shape", shape_of(p)) == shape_of(p):
        keep_inserted(d, nd, p["script"])
    for key in ("mix", "caption"):               # 0.7.3: 대표님이 고른 소리·자막 모양은 연출을 다시 짜도 그대로
        if isinstance((d or {}).get(key), dict):
            nd[key] = copy.deepcopy(d[key])
    return nd


def keep_inserted(old: dict[str, Any], new: dict[str, Any], script: dict[str, Any]) -> int:
    """연출을 다시 짜도 대표님이 넣은 그림(붙인 사진·캡처·회의 그림, 설명이 '('로 시작)은 말이 그대로인 장면에 남긴다.
    돌려주는 값: 남긴 장면 수.

    0.6.3 보완(2026-12-08): 연출을 처음부터 다시 짜면서 3편 5번 장면의 대표님 낚싯대 사진이 AI 그림으로 바뀌었다."""
    olds = old.get("scenes") or []
    news = new.get("scenes") or []
    scenes = script.get("scenes") or []
    said = old.get("said") if isinstance(old.get("said"), list) else None
    n = 0
    for i, x in enumerate(olds):
        # 0.7.2: 대표님이 대화로 넣은 영상 장면도 남긴다(자동으로 넣은 영상은 새 연출안에 맞춰 다시 고른다)
        mine = (inserted_picture(x) and x.get("image")) or FC.owner_scene(x)
        if i >= len(news) or i >= len(scenes) or not mine:
            continue
        if said is not None:                      # 그 장면 말이 그대로일 때만(장면이 밀리거나 말을 바꿨으면 남기지 않는다)
            if i >= len(said) or said[i] != _said(scenes[i].get("say", "")):
                continue
        elif len(olds) != len(scenes):            # 예전 연출안(말 기록 없음): 장면 수가 같을 때만
            continue
        news[i] = copy.deepcopy(x)
        n += 1
    return n


def replan_scenes(app: Any, p: dict[str, Any], redo: list[int]) -> dict[str, Any]:
    """말(자막)을 고친 장면만 연출을 새 말에 맞게 다시 짠다(나머지 장면·음악·썸네일은 그대로).

    돌려주는 값: 새 연출안(바뀐 장면은 그림이 새로 필요하면 image 를 비운다). sig 는 부르는 쪽이 맞춘다.
    """
    d = copy.deepcopy(p["direction"])
    script = p["script"]
    shape = shape_of(p)
    redo = sorted({i for i in redo if 0 <= i < min(len(d.get("scenes") or []), len(script.get("scenes") or []))})
    if not redo:
        return d
    names = ", ".join(f"{i + 1}번" for i in redo)
    says = "; ".join(f"{i + 1}번: {script['scenes'][i].get('say', '')}" for i in redo)
    feedback = (f"대표님이 {names} 장면의 말(자막)을 고쳤어({says}). 이 장면들의 화면(title·items·number·motion·"
                "image_prompt)을 새 말에 맞게 다시 짜 줘. 예전 화면 글자는 쓰지 말고, 새 말에 있는 말로만 써. "
                "다른 장면은 하나도 바꾸지 마.")
    ms_notes = "\n".join(f"- {x}" for x in ((p.get("meeting_script") or {}).get("notes") or []))
    nd = plan_direction(app, script, shape, feedback, d, ms_notes)
    for i in redo:
        if i >= len(nd.get("scenes") or []):
            continue
        if FC.footage_scene(d["scenes"][i]):      # 0.7.2: 대표님 영상 장면은 영상을 그대로 두고 큰 글자만 새 말에 맞춘다
            d["scenes"][i]["title"] = str(nd["scenes"][i].get("title") or "") or short_title(
                script["scenes"][i].get("say", ""), 18 if shape == "short" else 24)
            continue
        new = copy.deepcopy(nd["scenes"][i])
        if not str(new.get("title") or "").strip() and new.get("motion") not in ("compare",):
            new["title"] = short_title(script["scenes"][i].get("say", ""), 18 if shape == "short" else 24)
        if new.get("image_prompt") != d["scenes"][i].get("image_prompt"):
            new["image"] = ""                    # 새 그림을 그린다(같은 설명이면 그린 그림을 그대로 쓴다)
        d["scenes"][i] = new
    if nd.get("note"):
        d["note"] = nd["note"]
    d["said"] = [_said(s.get("say", "")) for s in script.get("scenes") or []]
    d["at"] = now_iso()
    return d


def short_title(say: str, limit: int = 26) -> str:
    """말에서 화면 글자로 쓸 첫 마디(limit 자 안쪽, 첫 문장·마디에서 끊고 낱말 중간에서 끊지 않는다).

    대본의 '화면' 칸은 26자(SHOW_MAX), 화면 큰 글자는 쇼츠 18자·롱폼 24자 안쪽."""
    text = " ".join(str(say or "").replace("*", "").split())
    if len(text) <= limit:
        return text
    for mark in ("?", "!", ".", ","):
        k = text.find(mark)
        if 0 < k < limit:
            return text[:k + (1 if mark in "?!" else 0)].strip()
    cut = text[:limit]
    if text[limit] != " " and " " in cut:        # 낱말 중간이면 앞 낱말까지만
        cut = cut.rsplit(" ", 1)[0]
    return cut.strip()


# ---------------------------------------------------------------------- 그림
def _save_image(data: bytes, path: Path) -> Path:
    img = Image.open(io.BytesIO(data))
    img.load()
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, "JPEG", quality=92)
    return path


def _banded_file(path: Path) -> bool:
    """이미 그린 그림에 위·아래 흐린 띠가 붙어 있는지(그렇다면 다시 그린다)."""
    try:
        with Image.open(path) as im:
            im.load()
            return picfix.bands(im) is not None
    except Exception:
        return False


banded = _banded_file


def draw_one(key: str, prompt: str, shape: str, model: str) -> bytes:
    """그림 한 장. 위·아래에 흐린 띠가 붙어 나오면 한 번 더 그린다(그래도 띠가 있으면 쓸 때 잘라 낸다)."""
    data = G.generate_image(key, prompt, aspect=aspect(shape), model=model)
    if picfix.banded_bytes(data):
        try:
            again = G.generate_image(key, prompt + "\n" + D.NO_BANDS, aspect=aspect(shape), model=model)
            if not picfix.banded_bytes(again):
                return again
        except Exception:
            pass
    return data


def image_name(i: int, prompt: str, style: str, shape: str) -> str:
    h = hashlib.sha1(f"{prompt}|{style}|{shape}".encode()).hexdigest()[:10]
    return f"img/s{i:02d}_{h}.jpg"


def inserted_picture(p: dict[str, Any]) -> bool:
    """대표님이 넣은 그림 장면인지(캡처·회의 그림·직접 올린 그림: 그림 설명이 '('로 시작). 이런 장면은 다시 그리지 않는다."""
    return p.get("visual") == "image" and str(p.get("image_prompt") or "").strip().startswith("(")


def _said(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", str(text or "").replace("*", ""))


def reuse_long_pictures(app: Any, state: Any, p: dict[str, Any], d: dict[str, Any], work: Path) -> int:
    """롱폼에서 뽑은 쇼츠: 롱폼 장면에 넣은 그림(캡처·회의 그림·붙인 사진, 설명이 '('로 시작)을 같은 말을 하는 쇼츠
    장면에 그대로 쓴다. 돌려주는 값: 바꾼 장면 수.

    0.6.3 보완(2026-12-08): '여기 파란색 오더 두 개 보이시죠?' 장면에 롱폼의 오더 화면 대신 모션그래픽이 나왔다."""
    lid = (p.get("meeting_script") or {}).get("from_long")
    lp = state.project(lid) if lid else None
    if not lp:
        return 0
    lwork = app.paths.output / lid
    lsc = (lp.get("script") or {}).get("scenes") or []
    pics: list[tuple[str, dict[str, Any], Path]] = []
    for j, x in enumerate((lp.get("direction") or {}).get("scenes") or []):
        if j < len(lsc) and inserted_picture(x) and x.get("image") and (lwork / x["image"]).exists():
            pics.append((_said(lsc[j].get("say", "")), x, lwork / x["image"]))
    n = 0
    for i, s in enumerate((p.get("script") or {}).get("scenes") or []):
        if i >= len(d.get("scenes") or []):
            break
        mine = _said(s.get("say", ""))
        if len(mine) < 8:
            continue
        for said, x, src in pics:
            if len(said) >= 8 and (said in mine or mine in said):
                dst = work / "img" / src.name
                if not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
                d["scenes"][i].update(visual="image", motion="none", title="", items=[], number="",
                                      image=f"img/{src.name}", camera="still",
                                      image_prompt=str(x.get("image_prompt") or "(롱폼 장면 그림)"))
                n += 1
                break
    return n


def draw_images(app: Any, work: Path, d: dict[str, Any], shape: str, step: Any = None,
                only: list[int] | None = None, force: bool = False) -> list[str]:
    """그림 장면마다 제미니로 그림을 그린다(이미 그린 같은 그림은 다시 그리지 않는다). 돌려주는 값: 못 그린 까닭들."""
    key = gemini_key()
    st = settings(app.cfg)
    todo: list[tuple[int, dict[str, Any], str]] = []
    for i, p in enumerate(d.get("scenes") or []):
        if p.get("visual") != "image" or not p.get("image_prompt"):
            continue
        if only is not None and i not in only:
            continue
        if inserted_picture(p):
            # 0.6.2: 대표님이 넣은 그림(캡처·회의 그림, 설명이 '(...)')은 그 파일을 그대로 쓴다. 설명이 '(회의에서 그린 그림)'
            # 뿐이라 제미니로 그리면 엉뚱한 그림이 캡처를 덮는다(2026-12-07 목소리를 다시 만들 때 캡처 4장이 바뀌었다)
            continue
        name = image_name(i, p["image_prompt"], st["style"], shape)
        if (work / name).exists() and not force and not (key and _banded_file(work / name)):
            p["image"] = name
            continue
        todo.append((i, p, name))
    if not todo:
        return []
    if not key:
        for i, p, _ in todo:
            p["image"] = ""
        return ["제미니 키가 없어서 그림 장면을 모션그래픽으로 바꿔 만들어요"]
    errors: list[str] = []
    done = [0]

    def one(job: tuple[int, dict[str, Any], str]) -> tuple[int, str, str]:
        i, p, name = job
        prompt = D.image_prompt(p["image_prompt"], st["style"], shape)
        try:
            data = draw_one(key, prompt, shape, st["scene_model"])
            _save_image(data, work / name)
            return i, name, ""
        except Exception as e:
            return i, "", f"{i + 1}번 장면 그림: {str(e)[:160]}"

    with ThreadPoolExecutor(max_workers=3) as pool:
        for i, name, err in pool.map(one, todo):
            d["scenes"][i]["image"] = name
            done[0] += 1
            if err:
                errors.append(err)
            if step:
                step(f"장면 그림 {done[0]}/{len(todo)}장 그렸어요")
    return errors


# ---------------------------------------------------------------------- 썸네일
def _scene_picture(r: Any, script: dict[str, Any], plans: list[dict[str, Any]], i: int, work: Path,
                   spans: list[tuple[float, float]], total: float) -> tuple[Image.Image | None, str]:
    """장면 i 의 그림(넣은 사진·그린 그림이 있으면 그것, 없으면 장면이 자리 잡은 모습)."""
    if not 0 <= i < len(plans):
        return None, ""
    pl = plans[i]
    if pl.get("image") and (work / pl["image"]).exists():
        im = Image.open(work / pl["image"])
        im.load()
        return im, f"{i + 1}번 장면 그림"
    try:
        return r.still(script, pl, i, work, spans, total, captions=False), f"{i + 1}번 장면"
    except Exception:
        return None, ""


def make_thumbs(app: Any, p: dict[str, Any], work: Path, d: dict[str, Any], spans: list[tuple[float, float]],
                total: float, step: Any = None, only: list[int] | None = None) -> dict[str, Any]:
    """썸네일 후보(보통 3장). 0.7.1: 후보마다 디자인(채널 디자인 2장 + 다른 디자인 1장)대로 그린다."""
    shape = shape_of(p)
    r = renderer(app, shape)
    key = gemini_key()
    st = settings(app.cfg)
    mine = thumb_design(app.cfg)
    old = (p.get("thumbs") or {}).get("items") or []
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    plans = r.plans(p["script"], d)
    for i, t in enumerate(d.get("thumbs") or []):
        if only is not None and i not in only and i < len(old) and (work / old[i]["file"]).exists():
            items.append(old[i])
            continue
        if step:
            step(f"썸네일 {i + 1}번을 만드는 중이에요")
        design = thumbs.clean_design(t.get("design"), mine)
        bg: Image.Image | None = None
        src = ""
        if key and t.get("prompt") and t.get("scene", -1) < 0:
            # 0.6.3 보완(2026-12-08): 같은 설명으로 그린 썸네일 그림은 다시 그리지 않는다. 자막 한 줄만 고쳐도 영상을 다시
            # 만들 때마다 썸네일 그림 세 장을 새로 그려서 제미니 사용량을 날렸다. 0.7.1: 디자인마다 구도가 달라서 디자인도 넣는다
            sig = str(t["prompt"]) + ("" if design == thumbs.DEFAULT_DESIGN else "|" + design)
            kept = work / "thumbs" / f"bg_{hashlib.sha1(sig.encode()).hexdigest()[:12]}.jpg"
            try:
                if kept.is_file():
                    bg = Image.open(kept)
                    bg.load()
                else:
                    data = draw_one(key, D.image_prompt(t["prompt"], st["style"], shape, thumb=True, design=design),
                                    shape, st["thumb_model"])
                    bg = Image.open(io.BytesIO(data))
                    bg.load()
                    try:
                        kept.parent.mkdir(parents=True, exist_ok=True)
                        bg.convert("RGB").save(kept, quality=92)
                    except OSError:
                        pass
                src = "AI 그림"
            except Exception as e:
                errors.append(f"썸네일 {i + 1}번 그림: {str(e)[:120]}")
        if bg is None:
            si = t["scene"] if t.get("scene", -1) >= 0 else 0
            bg, src = _scene_picture(r, p["script"], plans, si, work, spans, total)
            if bg is None:
                errors.append(f"썸네일 {i + 1}번: 바탕으로 쓸 장면을 만들지 못했어요")
                continue
        card = None
        if design in ("card", "versus") and t.get("card_scene", -1) >= 0:
            card, _ = _scene_picture(r, p["script"], plans, int(t["card_scene"]), work, spans, total)
        img = thumbs.compose(bg, t.get("text", ""), t.get("layout", "center"), r.look, shape, design=design,
                             tag=t.get("tag", ""), big=t.get("big", ""), card=card, labels=t.get("labels") or [])
        sig = "|".join([t.get("text", ""), src, t.get("prompt", ""), design, t.get("tag", ""), t.get("big", ""),
                        ",".join(t.get("labels") or []), str(t.get("card_scene", -1))])
        name = f"thumbs/t{i}_{hashlib.sha1(sig.encode()).hexdigest()[:8]}.jpg"
        thumbs.save(img, work / name)
        items.append({"file": name, "text": t.get("text", ""), "layout": t.get("layout", "center"),
                      "why": t.get("why", ""), "src": src, "design": design, "tag": t.get("tag", "")})
    pick = d.get("pick", 0) if 0 <= int(d.get("pick", 0)) < len(items) else 0
    if not items:
        errors.append("썸네일 후보를 하나도 만들지 못했어요")
    return {"items": items, "pick": pick, "pick_why": d.get("pick_why", ""), "chosen": None, "errors": errors,
            "at": now_iso()}


def frame_thumbs(app: Any, p: dict[str, Any], work: Path, video: Path, text: str = "") -> dict[str, Any]:
    """0.7.1: 영상에서 장면 두 개를 뽑아 썸네일을 만든다(그림·연출안이 없거나 썸네일 만들기가 실패했을 때도 썸네일이 꼭 있게)."""
    from .. import media

    shape = shape_of(p)
    r = renderer(app, shape)
    design = thumb_design(app.cfg)
    sc = p.get("script") or {}
    text = text or str(sc.get("hook") or sc.get("title") or p.get("title") or "")
    if "\n" not in text and len(plain_text(text)) > 11:
        text = _two_lines(text)
    seconds = float((p.get("video") or {}).get("seconds") or 0) or 10.0
    items = []
    errors: list[str] = []
    for k, frac in enumerate((0.15, 0.5)):
        fr = work / "thumbs" / f"frame{k}.jpg"
        fr.parent.mkdir(parents=True, exist_ok=True)
        try:
            media.run_ffmpeg(["-ss", f"{seconds * frac:.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "3", str(fr)])
            bg = Image.open(fr)
            bg.load()
        except Exception as e:
            errors.append(f"장면 뽑기 {k + 1}: {str(e)[:100]}")
            continue
        img = thumbs.compose(bg, text, "top" if k == 0 else "bottom", r.look, shape, design=design)
        name = f"thumbs/t{k}_f{hashlib.sha1((text + str(k) + design).encode()).hexdigest()[:6]}.jpg"
        thumbs.save(img, work / name)
        items.append({"file": name, "text": text, "layout": "top" if k == 0 else "bottom", "why": "영상 장면",
                      "src": "영상 장면", "design": design})
    return {"items": items, "pick": 0, "pick_why": "", "chosen": None, "errors": errors, "at": now_iso()}


def plain_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").replace("*", "")).strip()


def _two_lines(text: str) -> str:
    """긴 한 줄을 띄어쓰기에서 두 줄로(썸네일 글자가 너무 작아지지 않게)."""
    words = plain_text(text).split(" ")
    if len(words) < 2:
        return text
    best, cut = 10 ** 9, 1
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if abs(len(a) - len(b)) < best:
            best, cut = abs(len(a) - len(b)), i
    return " ".join(words[:cut]) + "\n" + " ".join(words[cut:])


TIKTOK_COVER = (1080, 1440)       # 틱톡 커버는 3:4(웹 올리기의 '커버 업로드')


def tiktok_cover(work: Path, thumb: Path) -> str:
    """0.7.1: 고른 썸네일로 틱톡 커버(3:4)를 만든다. 썸네일 글자가 잘리지 않게 통째로 넣고 남는 곳은 흐린 그림으로.
    돌려주는 값: output/<카드>/ 아래 상대 경로(이미 있으면 그대로)."""
    from PIL import ImageEnhance, ImageFilter, ImageOps

    st = thumb.stat()
    name = f"thumbs/tt_{hashlib.sha1(f'{thumb.name}|{st.st_size}|{int(st.st_mtime)}'.encode()).hexdigest()[:10]}.jpg"
    out = work / name
    if out.is_file():
        return name
    W, H = TIKTOK_COVER
    with Image.open(thumb) as im:
        src = im.convert("RGB")
    back = ImageOps.fit(src, (W // 6, H // 6), Image.BILINEAR).filter(ImageFilter.GaussianBlur(5)).resize((W, H))
    canvas = ImageEnhance.Brightness(back).enhance(0.5)
    scale = min(W / src.width, H / src.height)
    fw, fh = max(1, int(src.width * scale)), max(1, int(src.height * scale))
    canvas.paste(src.resize((fw, fh), Image.LANCZOS), ((W - fw) // 2, (H - fh) // 2))
    for old in (work / "thumbs").glob("tt_*.jpg"):
        old.unlink(missing_ok=True)
    thumbs.save(canvas, out)
    return name


def ensure_thumbs(app: Any, p: dict[str, Any], work: Path) -> dict[str, Any] | None:
    """0.7.1: 올리기 전에 썸네일이 꼭 있게. 없으면 영상에서 뽑아 만든 썸네일 정보를 돌려준다(있으면 None)."""
    if chosen_thumb(p, work) is not None:
        return None
    v = (p.get("video") or {}).get("file")
    if not v or not (work / v).is_file():
        return None
    th = frame_thumbs(app, p, work, work / v)
    return th if th["items"] else None


def chosen_thumb(p: dict[str, Any], work: Path) -> Path | None:
    th = p.get("thumbs") or {}
    items = th.get("items") or []
    if not items:
        return None
    i = th.get("chosen")
    if not isinstance(i, int) or not 0 <= i < len(items):
        i = th.get("pick", 0) if isinstance(th.get("pick"), int) and 0 <= th.get("pick", 0) < len(items) else 0
    f = work / items[i]["file"]
    return f if f.exists() else None


# ---------------------------------------------------------------------- 검사
def qa_check(path: Path, cfg: dict[str, Any], shape: str) -> list[str]:
    c = copy.deepcopy(cfg)
    v = c.setdefault("video", {})
    v["width"], v["height"] = render2.shape_size(shape)
    problems = qa.check(path, c)
    if shape == "long":
        problems = [x for x in problems if "3분" not in x]
    return problems


# ---------------------------------------------------------------------- 장면 고치기
EDITABLE = ("visual", "motion", "title", "items", "number", "image_prompt", "camera", "sfx", "drop", "clip_start")


def update_scene(d: dict[str, Any], i: int, changes: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """장면 하나의 연출을 바꾼다. 돌려주는 값: (새 연출안, 그림을 새로 그려야 하는지)."""
    d = copy.deepcopy(d)
    scenes = d.get("scenes") or []
    if not 0 <= i < len(scenes):
        raise StudioError("장면 번호가 맞지 않아요.")
    p = scenes[i]
    before = p.get("image_prompt", "")
    was_foot = p.get("visual") == "footage"
    for k in EDITABLE:
        if k not in changes:
            continue
        v = changes[k]
        # 0.7.2: 대표님 영상(clip)이 들어 있던 장면은 '내 영상'으로 되돌릴 수 있다. 영상이 없는 장면은 그림·모션그래픽만
        if k == "visual" and v not in ("image", "motion") and not (v == "footage" and p.get("clip")):
            continue
        if k == "clip_start":
            if not p.get("clip"):
                continue
            try:
                v = round(min(max(0.0, float(v)), max(0.0, float(p.get("clip_len") or 1e9) - 0.3)), 2)
            except (TypeError, ValueError):
                continue
            if v != p.get("clip_start"):
                p["clip_by"] = FC.BY_OWNER                # 대표님이 고른 구간은 자동 고르기가 바꾸지 않는다
            p[k] = v
            continue
        if k == "motion" and v not in motion.TEMPLATES and v not in D.WEB_TEMPLATES and v != "none":
            continue
        if k == "camera" and v not in render2.CAMERAS:
            continue
        if k == "sfx" and v not in render2.SFX_CHOICES:
            continue
        if k == "items":
            # 0.6.1: 카톡 말풍선('나: 말')·전화 화면·앱 목록·막대는 한 줄이 길어도 된다
            wide = (changes.get("motion") or p.get("motion")) in ("chat", "call", "applist", "bars", "ring", "map")
            v = [str(x).strip()[:48 if wide else 24] for x in (v if isinstance(v, list) else str(v).split("\n")) if str(x).strip()][:6]
        elif k == "drop":
            v = bool(v)
        else:
            v = str(v or "").strip()[:1200 if k == "image_prompt" else 60]
        p[k] = v
    if p.get("visual") == "motion" and p.get("motion") == "none":
        p["motion"] = "keyword"
    if p.get("visual") == "footage" and not was_foot:
        p["clip_by"] = FC.BY_OWNER                        # 대표님이 다시 '내 영상'으로 고른 장면
        p["motion"] = "none"
    pre = p.get("_pre") if isinstance(p.get("_pre"), dict) else {}
    if (was_foot and p.get("visual") == "image" and not p.get("image") and pre.get("image")
            and pre.get("image_prompt") == p.get("image_prompt")):
        p["image"] = pre["image"]                         # 영상을 넣기 전에 그려 둔 그림이 있으면 그대로
    need = p.get("visual") == "image" and bool(p.get("image_prompt")) and (
        p.get("image_prompt") != before or not p.get("image"))
    if need:
        p["image"] = ""
    ch = d.setdefault("changed", [])
    if i not in ch:
        ch.append(i)
    return d, need
