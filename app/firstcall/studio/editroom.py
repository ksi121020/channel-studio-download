"""0.5.1 편집실: 장면 고치기, 말로 고치기, 썸네일 고르기·다시 만들기, 롱폼에서 쇼츠 뽑기, 회의 그림.

Studio(engine.py)에 섞어 쓰는 기능 묶음이다. 오래 걸리는 일은 작업(job)으로 돌린다.
"""
from __future__ import annotations

import copy
import io
import json
import re
import shutil
from pathlib import Path
from typing import Any

from .. import director as D
from .. import gemini as G
from .. import thumbs as T
from . import footclip as FC
from . import production as P
from . import thumbstyle as TS
from . import visual as V
from .jobs import Job
from .state import APPROVED, READY, StudioError, current_stage, now_iso

PIC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string", "description": "제미니에 보낼 영어 그림 설명"},
        "caption": {"type": "string", "description": "대표님께 보여 줄 한국어 설명 한두 문장"},
        "aspect": {"type": "string", "enum": ["9:16", "16:9", "1:1"]},
    },
    "required": ["prompt", "caption", "aspect"],
    "additionalProperties": False,
}
PIC_SYSTEM = (
    "너는 유튜브 채널의 그림 담당이다. 회의 대화와 대표님 요청을 보고, 제미니(그림 AI)가 그릴 그림 설명을 영어로 쓴다.\n"
    "- 대표님이 설명한 것을 구체적인 장면으로 옮긴다(피사체, 구도, 빛, 색, 분위기).\n"
    "- 글자는 대표님이 글자를 넣어 달라고 할 때만 넣고, 넣을 때는 그 글자를 따옴표로 정확히 적는다.\n"
    "- 실제 유명인, 특정 회사 로고·포장은 그리지 않는다.\n"
    "- 고칠 그림이 함께 오면 그 그림을 바탕으로 요청한 곳만 고치라고 쓴다.\n"
    "- aspect: 쇼츠·썸네일 시안은 9:16, 롱폼 화면은 16:9, 그 밖에는 1:1."
)
CLIPS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "description": "쇼츠로 뽑을 구간 1~3개",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "쇼츠 제목(45자 이내)"},
                    "hook": {"type": "string", "description": "쇼츠 맨 앞에 새로 붙이는 첫 문장(40자 이내). 고른 장면의 "
                             "문장을 그대로 쓰거나 말만 바꿔 되풀이하지 않는다. 구간 첫 장면이 그대로 첫 문장으로 세면 빈 문자열"},
                    "scenes": {"type": "array", "items": {"type": "integer"}, "description": "이어지는 장면 번호(0부터)"},
                    "why": {"type": "string"},
                },
                "required": ["title", "hook", "scenes", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["clips"],
    "additionalProperties": False,
}


HOOK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "hooks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer", "description": "받은 구간 번호"},
                    "hook": {"type": "string", "description": "새 첫 문장(40자 이내). 되풀이 없이 못 쓰겠으면 빈 문자열"},
                },
                "required": ["n", "hook"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["hooks"],
    "additionalProperties": False,
}
SHORT_CTA = "자세한 이야기는 긴 영상에서 이어 보세요. 구독하고 다음 편도 챙겨 보세요."
# 쇼츠 첫 장면 맨 앞의 이음말(앞 이야기가 없으니 떼어 낸다). '이렇게'·'또'는 뜻이 바뀌어서 그대로 둔다
LEAD_JOINER = re.compile(r"^\s*(그래서|그런데|근데|그러니까|그리고|하지만|그러면|그럼|자)\s*[,，]?\s+")


def _letters(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", str(text or ""))


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.?!…])\s+|\n+", str(text or "")) if _letters(x)]


def _pairs(t: str) -> set[str]:
    return {t[i:i + 2] for i in range(len(t) - 1)}


def hook_repeats(hook: str, lines: list[str]) -> str:
    """쇼츠 첫 문장(hook)이 뽑은 구간의 장면 글을 되풀이하는지. 되풀이하면 겹치는 문장을, 아니면 ''.

    0.6.3 보완(2026-12-08): 첫 문장을 장면 글에서 그대로 따 와서 쇼츠 맨 앞에서 같은 말이 두 번 나왔다."""
    h = _letters(hook)
    if len(h) < 4:
        return ""
    hp = _pairs(h)
    for line in lines:
        whole = _letters(line)
        # 한 장면 글 여러 문장에 흩어진 말을 한 문장으로 줄여 온 것도 되풀이다
        # ('오더는 눈앞에 보이는데, 누르면 못 잡아요' ↔ '오더는 올라와요. 눈앞에 보여요. 그런데 누르면 … 못 잡아요')
        if h in whole or len(hp & _pairs(whole)) / len(hp) >= 0.6:
            return line
        for sent in _sentences(line):
            t = _letters(sent)
            if len(t) < 4:
                continue
            tp = _pairs(t)
            both = len(hp & tp)
            if both / len(hp) >= 0.5 or both / max(1, len(tp)) >= 0.8 or (len(t) >= 6 and t in h):
                return sent
    return ""


def first_line(text: str) -> str:
    """쇼츠 첫 장면 글: 맨 앞 이음말('그래서', '그런데' 등)을 뗀다(롱폼 중간에서 잘라 와서 앞 이야기가 없다)."""
    out = LEAD_JOINER.sub("", str(text or ""), count=1).strip()
    return out if _letters(out) else str(text or "").strip()


def short_research(p: dict[str, Any]) -> dict[str, Any]:
    """롱폼 카드의 조사 자료(인용 목록이 비었으면 롱폼 대본의 근거 자료로 채운다)."""
    r = copy.deepcopy(p.get("research") or {"notes": "", "citations": []})
    if not r.get("citations"):
        srcs = (p.get("script") or {}).get("sources") or []
        r["citations"] = [{"title": str(x.get("title") or x.get("publisher") or ""), "url": str(x.get("url"))}
                          for x in srcs if str(x.get("url") or "").startswith(("http://", "https://"))]
    return r


def short_cards(hook: str, lines: list[str]) -> list[str]:
    body = [first_line(lines[0])] + list(lines[1:]) if lines else []
    return [c for c in ([hook.strip()] if hook and hook.strip() else []) + body + [SHORT_CTA] if c]


class EditRoomMixin:
    # ------------------------------------------------------------------ 공통
    def _editable(self, pid: str) -> dict[str, Any]:
        p = self.state.project(pid)  # type: ignore[attr-defined]
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        if P.uploaded(p):
            raise StudioError("이미 올린 영상이에요.")
        if self.jobs.pending(ref=pid):  # type: ignore[attr-defined]
            raise StudioError("이 영상은 지금 작업 중이에요. 끝난 뒤에 눌러 주세요.")
        if not p.get("direction"):
            raise StudioError("연출안이 아직 없어요. 목소리 단계를 먼저 만들어 주세요.")
        return p

    @staticmethod
    def _mark_changed(p: dict[str, Any]) -> None:
        """장면을 바꾸면 영상을 다시 만들어야 한다(검수까지 갔으면 편집 단계로 돌린다)."""
        if current_stage(p) in ("check", "schedule") and p["stages"]["edit"]["state"] == APPROVED:
            p["stages"]["edit"]["state"] = READY
            P.reset_after(p, "edit")
        if p["stages"]["edit"]["state"] in (READY, APPROVED):
            p["stages"]["edit"]["note"] = "장면을 바꿨어요. '바뀐 장면 다시 만들기'를 누르면 바뀐 장면만 새로 만들어요."

    def _visual_job(self, pid: str, title: str, only: list[int] | None, draw: bool, force: bool = False,
                    talk: str = "", thumbs_only: str | None = None) -> Job:
        """그림 그리기·미리 보기 새로 만들기(말로 고치기면 연출안부터 다시)."""
        def run(job: Job) -> None:
            app = self.app(job)  # type: ignore[attr-defined]
            p = self.state.project(pid)  # type: ignore[attr-defined]
            work = P.work_dir(app, pid)
            shape = V.shape_of(p)
            d = copy.deepcopy(p["direction"])
            changed: list[int] = list(only or [])
            do_draw = draw
            if thumbs_only is not None:
                job.step(0.1, "썸네일 글을 고치는 중이에요")
                if thumbs_only.strip():
                    nd = V.plan_direction(app, p["script"], shape, "썸네일만 고쳐 줘(장면은 그대로): " + thumbs_only, d)
                    d["thumbs"], d["pick"], d["pick_why"] = nd["thumbs"], nd["pick"], nd.get("pick_why", "")
                v = p.get("voice") or {}
                spans = [(float(a), float(b)) for a, b in v.get("spans") or []]
                th = V.make_thumbs(app, p, work, d, spans, float(v.get("total") or 0),
                                   lambda t: job.step(note=t))

                def save_th(q: dict[str, Any]) -> None:
                    q["direction"]["thumbs"], q["direction"]["pick"] = d["thumbs"], d["pick"]
                    q["direction"]["pick_why"] = d.get("pick_why", "")
                    q["thumbs"] = th
                self.state.update_project(pid, save_th)  # type: ignore[attr-defined]
                if thumbs_only.strip():
                    # 0.7.1: 고쳐 달라고 한 말에서 '앞으로도' 지킬 취향을 이 채널 썸네일 규칙으로 배운다
                    TS.record_ask(self.paths.data, pid, thumbs_only)  # type: ignore[attr-defined]
                    before = TS.load(self.paths.data)["rules"]  # type: ignore[attr-defined]
                    try:
                        after = TS.learn(app.brain, self.paths.data, thumbs_only)  # type: ignore[attr-defined]
                    except Exception:
                        after = before
                    new = [r for r in after if r not in before]
                    if new:
                        job.step(note="이 채널 썸네일 규칙에 더했어요: " + " · ".join(new[:3]))
                return
            if talk:
                job.step(0.1, "말씀하신 대로 연출안을 고치는 중이에요")
                nd = V.plan_direction(app, p["script"], shape, talk, d)
                for i, sc in enumerate(d["scenes"]):    # 0.7.2: 말씀에 없는 장면의 대표님 영상은 그대로 둔다
                    if (FC.footage_scene(sc) and i < len(nd["scenes"])
                            and not re.search(rf"(?<!\d){i + 1}\s*번", talk)):
                        nd["scenes"][i] = copy.deepcopy(sc)
                if isinstance(d.get("footage"), dict):
                    nd["footage"] = copy.deepcopy(d["footage"])
                for key in ("mix", "caption"):       # 0.7.3: 고른 소리·자막 모양은 그대로
                    if isinstance(d.get(key), dict):
                        nd[key] = copy.deepcopy(d[key])
                changed = [i for i, (a, b) in enumerate(zip(d["scenes"], nd["scenes"]))
                           if {k: a.get(k) for k in V.EDITABLE} != {k: b.get(k) for k in V.EDITABLE}]
                for i in changed:
                    if nd["scenes"][i].get("image_prompt") != d["scenes"][i].get("image_prompt"):
                        nd["scenes"][i]["image"] = ""
                nd["changed"] = sorted(set((d.get("changed") or []) + changed))
                d = nd
                do_draw = True
            errs: list[str] = []
            if do_draw:
                job.step(0.3, "장면 그림을 그리는 중이에요")
                errs = V.draw_images(app, work, d, shape, lambda t: job.step(note=t),
                                     only=changed if (talk or only) else None, force=force)
            job.step(0.8, "미리 보기를 새로 만드는 중이에요")
            r = V.renderer(app, shape)
            v = p.get("voice") or {}
            spans = [(float(a), float(b)) for a, b in v.get("spans") or []] or None
            total = float(v.get("total") or 0) or None
            names = r.board(p["script"], r.plans(p["script"], d), work, spans, total,
                            only=changed if changed else None)

            def fn(q: dict[str, Any]) -> None:
                q["direction"] = d
                q["board"] = {"files": names, "at": now_iso()}
                if changed or talk:
                    self._mark_changed(q)
            self.state.update_project(pid, fn)  # type: ignore[attr-defined]
            if talk and not changed:
                job.step(note="바꿀 곳을 찾지 못했어요. 장면 번호와 바꿀 내용을 조금 더 자세히 적어 주세요.")
            if errs:
                job.step(note="못 그린 그림: " + "; ".join(errs[:3]))

        return self.jobs.submit("visual", title, run, ref=pid)  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ 장면 고치기
    def scene_edit(self, pid: str, i: int, changes: dict[str, Any]) -> dict[str, Any]:
        self._need("produce")  # type: ignore[attr-defined]
        p = self._editable(pid)
        d, need = V.update_scene(p["direction"], int(i), changes or {})

        def fn(q: dict[str, Any]) -> None:
            q["direction"] = d
            self._mark_changed(q)
        self.state.update_project(pid, fn)  # type: ignore[attr-defined]
        job = self._visual_job(pid, f"{int(i) + 1}번 장면 고치기", [int(i)], draw=need)
        return {"job": job.id}

    def scene_redraw(self, pid: str, i: int, prompt: str = "") -> dict[str, Any]:
        self._need("produce")  # type: ignore[attr-defined]
        p = self._editable(pid)
        i = int(i)
        changes: dict[str, Any] = {"visual": "image"}
        cur = p["direction"]["scenes"][i] if i < len(p["direction"]["scenes"]) else {}
        if prompt.strip():
            changes["image_prompt"] = prompt.strip()
        elif not cur.get("image_prompt"):
            raise StudioError("그림 설명이 없어요. 어떤 그림을 원하시는지 적어 주세요.")
        elif V.inserted_picture(cur):
            raise StudioError("직접 넣은 그림(캡처) 장면이에요. 새로 그리려면 어떤 그림을 원하시는지 적어 주세요.")
        d, _ = V.update_scene(p["direction"], i, changes)
        d["scenes"][i]["image"] = ""

        def fn(q: dict[str, Any]) -> None:
            q["direction"] = d
            self._mark_changed(q)
        self.state.update_project(pid, fn)  # type: ignore[attr-defined]
        job = self._visual_job(pid, f"{i + 1}번 장면 그림 다시", [i], draw=True, force=True)
        return {"job": job.id}

    def direction_talk(self, pid: str, text: str, scene: int | None = None) -> dict[str, Any]:
        self._need("produce")  # type: ignore[attr-defined]
        self._editable(pid)
        text = (text or "").strip()
        if not text:
            raise StudioError("어떻게 고칠지 적어 주세요.")
        if scene is not None:
            text = f"{int(scene) + 1}번 장면: {text}"
        job = self._visual_job(pid, "말로 고치기", None, draw=True, talk=text[:1500])
        return {"job": job.id}

    def rerender(self, pid: str) -> dict[str, Any]:
        """바뀐 장면만 새로 만들어 영상을 다시 만든다(편집 단계 다시 실행)."""
        job = self.run_stage(pid, "edit")  # type: ignore[attr-defined]
        return {"job": job.id}

    def set_shape(self, pid: str, shape: str) -> dict[str, Any]:
        """세로 쇼츠·가로 롱폼 바꾸기(목소리 단계 전까지만)."""
        if shape not in V.SHAPES:
            raise StudioError("세로 쇼츠나 가로 롱폼 가운데 골라 주세요.")

        def fn(p: dict[str, Any]) -> None:
            if p["stages"]["voice"]["state"] == APPROVED or p.get("video"):
                raise StudioError("영상을 만든 뒤에는 형태를 바꿀 수 없어요. 새 카드로 만들어 주세요.")
            p["shape"] = shape
            p.pop("direction", None)
            p.pop("board", None)
        self.state.update_project(pid, fn)  # type: ignore[attr-defined]
        return self.project_detail(pid)  # type: ignore[attr-defined]

    def install_fonts(self) -> Job:
        """좋은 글꼴(프리텐다드·페이퍼로지·블랙한산스, 모두 OFL)을 받아 assets/fonts 에 넣는다."""
        if self.jobs.pending("fonts"):  # type: ignore[attr-defined]
            raise StudioError("글꼴을 받는 중이에요.")

        def run(job: Job) -> None:
            from . import fonts_dl

            out = fonts_dl.install(self.paths.fonts, lambda t: job.step(note=t))  # type: ignore[attr-defined]
            if out["errors"]:
                job.step(note="못 받은 글꼴: " + "; ".join(out["errors"]))
            self.events.add("글꼴: " + (", ".join(out["done"]) or "없음") + " 준비됐어요"  # type: ignore[attr-defined]
                            + (f" (못 받음 {len(out['errors'])}개)" if out["errors"] else ""), "ok" if not out["errors"] else "warn")

        return self.jobs.submit("fonts", "글꼴 받기", run)  # type: ignore[attr-defined]

    def fonts_info(self) -> dict[str, Any]:
        from . import fonts_dl

        return {"installed": fonts_dl.installed(self.paths.fonts)}  # type: ignore[attr-defined]

    def set_auto_options(self, b: dict[str, Any]) -> dict[str, Any]:
        kw = {k: bool(b[k]) for k in ("full", "upload_after_check") if k in b}
        before = bool((self.state.settings().get("auto") or {}).get("full"))  # type: ignore[attr-defined]
        self.state.set_auto(**kw)  # type: ignore[attr-defined]
        if kw.get("full") and not before:
            self.events.add("전체 자동으로 바꿨어요. 검수·썸네일 고르기·예약 업로드까지 알아서 해요. "  # type: ignore[attr-defined]
                            "프로그램이 고쳐도 남은 '올리면 안 되는 문제'(영상 파일 깨짐, 법에 걸리는 표현 같은 것)가 있을 때만 멈추고 알려요.", "warn")
        elif "full" in kw and not kw["full"] and before:
            self.events.add("반자동으로 바꿨어요. 검수 통과는 대표님이 눌러요.", "ok")  # type: ignore[attr-defined]
        self._cache.pop("auto", None)  # type: ignore[attr-defined]
        return self.auto_status()  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ 썸네일
    def thumb_choose(self, pid: str, i: int) -> dict[str, Any]:
        def fn(p: dict[str, Any]) -> None:
            # 0.5.1: 올린 뒤에도 고를 수 있다('썸네일 다시 올리기'로 유튜브에 올린다)
            th = p.get("thumbs") or {}
            if not 0 <= int(i) < len(th.get("items") or []):
                raise StudioError("썸네일 번호가 맞지 않아요.")
            th["chosen"] = int(i)
            p["thumbs"] = th
        p = self.state.update_project(pid, fn)  # type: ignore[attr-defined]
        # 0.7.1: 고른 디자인을 배운다. 다른 디자인을 계속 고르면 채널 디자인을 바꿀지 묻는다
        th = p.get("thumbs") or {}
        before = (TS.load(self.paths.data).get("suggest") or {}).get("design")  # type: ignore[attr-defined]
        d = TS.record_pick(self.paths.data, pid, th.get("items") or [], int(i), int(th.get("pick") or 0))  # type: ignore[attr-defined]
        sug = (d.get("suggest") or {}).get("design")
        if sug and sug != before:
            self.events.add(f"썸네일을 '{T.name_of(sug)}'으로 계속 고르셨어요. 이 채널 썸네일 디자인을 바꿀까요? "  # type: ignore[attr-defined]
                            "영상 설정 · 브랜드 키트의 '썸네일 디자인'에서 [바꾸기]를 누르면 다음 영상부터 그렇게 만들어요.", "warn")
        return self.project_detail(pid)  # type: ignore[attr-defined]

    def thumbs_remake(self, pid: str, text: str = "") -> dict[str, Any]:
        self._need("produce")  # type: ignore[attr-defined]
        p = self._editable(pid)
        if not p.get("video"):
            raise StudioError("영상을 먼저 만들어 주세요.")
        job = self._visual_job(pid, "썸네일 다시 만들기", None, draw=False, thumbs_only=(text or "")[:800])
        return {"job": job.id}

    # ------------------------------------------------------------------ 롱폼 → 쇼츠
    def _settle_hooks(self, app: Any, title: str, items: list[dict[str, Any]], job: Job | None = None) -> list[str]:
        """쇼츠마다 첫 문장을 정한다. 장면 글을 되풀이하면 한 번 새로 쓰게 하고, 그래도 겹치면 첫 문장 없이
        구간 첫 장면부터 시작한다(2026-12-08: 쇼츠 맨 앞에서 같은 말이 두 번 나왔다)."""
        hooks = [" ".join(str(it.get("hook") or "").split())[:60] for it in items]
        bad = [k for k, it in enumerate(items) if hooks[k] and hook_repeats(hooks[k], it["lines"])]
        if not bad:
            return hooks
        if job is not None:
            job.step(note=f"첫 문장이 장면 글과 겹친 쇼츠 {len(bad)}개의 첫 문장을 새로 쓰는 중이에요")
        ask = [{"n": k, "지난 첫 문장(겹침)": hooks[k], "구간 장면 글": items[k]["lines"]} for k in bad]
        try:
            out = app.brain.ask_json(
                "너는 쇼츠 첫 문장을 쓰는 편집자다. 구간마다 쇼츠 맨 앞에 새로 붙일 첫 문장(hook)을 쓴다.\n"
                "- '구간 장면 글'에 있는 문장을 그대로 쓰거나 말만 바꿔 되풀이하면 안 된다(같은 말이 두 번 들리면 넘긴다).\n"
                "- 구간 글에 있는 사실만 쓰고 새 사실·숫자를 만들지 않는다. 궁금증을 남기는 질문이나 한마디로 40자 이내.\n"
                "- 되풀이하지 않고는 쓸 수 없으면 빈 문자열.",
                f"롱폼 제목: {title}\n구간:\n{json.dumps(ask, ensure_ascii=False)}", HOOK_SCHEMA, effort="medium")
            for x in out.get("hooks") or []:
                k = x.get("n")
                if isinstance(k, int) and k in bad:
                    hooks[k] = " ".join(str(x.get("hook") or "").split())[:60]
        except Exception:
            pass
        for k in bad:
            if hooks[k] and hook_repeats(hooks[k], items[k]["lines"]):
                hooks[k] = ""
        return hooks

    def shorts_from_long(self, pid: str, redo: bool = False) -> dict[str, Any]:
        """롱폼에서 쇼츠 카드를 뽑는다. redo=True: 이미 뽑은 쇼츠 카드(올리지 않은 것)를 같은 구간으로 두고
        첫 문장만 다시 정해서 대본부터 다시 만든다(카드는 지우지 않는다)."""
        self._need("produce")  # type: ignore[attr-defined]
        p = self.state.project(pid)  # type: ignore[attr-defined]
        if not p or not p.get("script"):
            raise StudioError("대본이 있는 카드에서만 쇼츠를 뽑을 수 있어요.")
        if V.shape_of(p) != "long":
            raise StudioError("가로 롱폼 카드에서만 쇼츠를 뽑아요.")
        if self.jobs.pending(kind="shorts", ref=pid):  # type: ignore[attr-defined]
            raise StudioError("쇼츠를 뽑는 중이에요.")
        olds: list[dict[str, Any]] = []
        if redo:
            olds = [q for q in (self.state.project(x) for x in p.get("shorts") or [])  # type: ignore[attr-defined]
                    if q and not P.uploaded(q) and (q.get("meeting_script") or {}).get("from_long") == pid]
            if not olds:
                raise StudioError("다시 만들 쇼츠 카드가 없어요(올리지 않은 쇼츠가 없거나 아직 뽑지 않았어요).")
            for q in olds:
                for j in self.jobs.cancel(q["id"]):  # type: ignore[attr-defined]
                    j.note = "쇼츠를 다시 만들어서 멈췄어요"

        def seed_into(x: dict[str, Any], hook: str, lines: list[str], idx: list[int], why: str) -> None:
            x["meeting_script"] = {"cards": short_cards(hook, lines), "notes": ["롱폼에서 뽑은 구간이에요."],
                                   "from_long": pid, "hook": hook, "lines": list(lines), "long_scenes": list(idx)}
            x["research"] = short_research(p)
            x["stages"]["plan"].update(state=APPROVED, at=now_iso(), note=why)

        def run(job: Job) -> None:
            app = self.app(job)  # type: ignore[attr-defined]
            sc = p["script"]
            if redo:
                job.step(0.2, "뽑아 둔 쇼츠의 첫 문장을 살피는 중이에요")
                items = []
                for q in olds:
                    ms = q.get("meeting_script") or {}
                    if "lines" in ms:
                        hook, lines = str(ms.get("hook") or ""), list(ms.get("lines") or [])
                    else:                             # 예전 카드: [첫 문장] + 장면 글 + [끝 인사]
                        cards = list(ms.get("cards") or [])
                        hook, lines = (cards[0], cards[1:]) if cards else ("", [])
                        if lines and lines[-1] == SHORT_CTA:
                            lines = lines[:-1]
                    items.append({"q": q, "hook": hook, "lines": [x for x in lines if x],
                                  "idx": list(ms.get("long_scenes") or [])})
                items = [it for it in items if it["lines"]]
                hooks = self._settle_hooks(app, sc.get("title", ""), items, job)
                redone = 0
                for it, hook in zip(items, hooks):
                    same = short_cards(hook, it["lines"]) == list((it["q"].get("meeting_script") or {}).get("cards") or [])
                    if same and it["q"].get("video"):
                        continue                    # 지금 규칙으로 이미 만든 쇼츠는 그대로 둔다(다시 만들지 않는다)

                    def reseed(x: dict[str, Any], it: dict[str, Any] = it, hook: str = hook) -> None:
                        seed_into(x, hook, it["lines"], it["idx"], "롱폼 카드의 조사 자료를 그대로 써요")
                        P.reset_after(x, "plan")
                        x["auto"] = {"on": True, "hold": "", "by": "long"}
                    self.state.update_project(it["q"]["id"], reseed)  # type: ignore[attr-defined]
                    redone += 1
                self.events.add(f"쇼츠 {redone}개를 첫 문장부터 다시 만들어요"  # type: ignore[attr-defined]
                                f"({sc.get('title', '')[:24]}, 그대로 둔 쇼츠 {len(items) - redone}개)", "ok")
                self._cache.pop("auto", None)  # type: ignore[attr-defined]
                self.wake()  # type: ignore[attr-defined]
                job.step(1.0, f"쇼츠 {redone}개를 다시 만들어요")
                return
            rows = [{"i": i, "kind": s.get("kind"), "say": s.get("say", "")} for i, s in enumerate(sc["scenes"])]
            job.step(0.2, "쇼츠로 뽑을 구간을 고르는 중이에요")
            notes = str(app.cfg.get("viral_notes") or "")
            out = app.brain.ask_json(
                "너는 롱폼 영상에서 쇼츠로 터질 구간을 고르는 편집자다. 이어지는 장면 3~8개(읽으면 30~55초)를 고른다. "
                "구간 첫 장면은 되도록 앞 이야기 없이도 뜻이 통하는 장면으로 고른다.\n"
                "hook 은 쇼츠 맨 앞에 새로 붙이는 첫 문장이다. 고른 장면의 문장을 그대로 쓰거나 말만 바꿔 되풀이하지 않는다"
                "(같은 말이 두 번 들린다). 구간에 있는 사실만으로 궁금하게 쓰고, 새 사실·숫자를 만들지 않는다. "
                "구간 첫 장면이 그대로 첫 문장으로 충분히 세면 hook 은 빈 문자열로 둔다."
                + (f"\n잘 터지는 공식(참고):\n{notes}" if notes else ""),
                f"롱폼 제목: {sc.get('title', '')}\n장면:\n{json.dumps(rows, ensure_ascii=False)}",
                CLIPS_SCHEMA, effort="medium")
            clips: list[dict[str, Any]] = []
            for c in (out.get("clips") or [])[:3]:
                idx = sorted({i for i in c.get("scenes") or [] if isinstance(i, int) and 0 <= i < len(sc["scenes"])})
                if len(idx) < 2:
                    continue
                clips.append({"c": c, "idx": idx, "hook": str(c.get("hook") or ""),
                              "lines": [sc["scenes"][i]["say"] for i in idx if sc["scenes"][i].get("say")]})
            hooks = self._settle_hooks(app, sc.get("title", ""), clips, job)
            made: list[str] = []
            for it, hook in zip(clips, hooks):
                c = it["c"]
                q = self.state.new_project(str(c.get("title") or sc.get("title", ""))[:80],  # type: ignore[attr-defined]
                                           p.get("pillar", ""), p.get("format", "qa"), p.get("kind", "자체"),
                                           f"롱폼 '{sc.get('title', '')}'에서 뽑은 쇼츠 · {c.get('why', '')}",
                                           "롱폼에서 뽑기", shape="short")

                def seed(x: dict[str, Any], it: dict[str, Any] = it, hook: str = hook) -> None:
                    seed_into(x, hook, it["lines"], it["idx"], "롱폼 카드의 조사 자료를 그대로 써요")
                    if (p.get("auto") or {}).get("on"):
                        x["auto"] = {"on": True, "hold": "", "by": "long"}
                self.state.update_project(q["id"], seed)  # type: ignore[attr-defined]
                made.append(q["id"])
            self.state.update_project(pid, lambda x: x.__setitem__("shorts", made))  # type: ignore[attr-defined]
            self.events.add(f"롱폼에서 쇼츠 카드 {len(made)}개를 만들었어요({sc.get('title', '')[:24]})", "ok")  # type: ignore[attr-defined]
            job.step(1.0, f"쇼츠 카드 {len(made)}개를 만들었어요")

        label = "쇼츠 다시 만들기" if redo else "쇼츠 뽑기"
        job = self.jobs.submit("shorts", f"{label}: {p['title'][:20]}", run, ref=pid)  # type: ignore[attr-defined]
        return {"job": job.id}

    # ------------------------------------------------------------------ 회의 그림
    def meeting_picture(self, mid: str, text: str, ref: str = "") -> Job:
        text = (text or "").strip()
        if not text:
            raise StudioError("어떤 그림을 원하시는지 적어 주세요.")
        key = V.gemini_key()
        if not key:
            raise StudioError("제미니 키가 없어요. 설정 화면에서 제미니를 연결해 주세요.")
        out_dir = self.paths.output / mid  # type: ignore[attr-defined]
        ref_path = out_dir / ref if ref else None
        if ref and (not ref_path or not ref_path.exists() or "/" in ref or "\\" in ref):
            raise StudioError("고칠 그림을 찾지 못했어요.")

        def add(m: dict[str, Any]) -> None:
            if m.get("busy"):
                raise StudioError("답을 쓰는 중이에요. 잠시만 기다려 주세요.")
            m["messages"].append({"role": "user", "text": ("(그림 고치기) " if ref else "(그림 요청) ") + text[:2000],
                                  "at": now_iso()})
            m["busy"] = True
        self.state.update_meeting(mid, add)  # type: ignore[attr-defined]

        def run(job: Job) -> None:
            try:
                m = self.state.meeting(mid) or {}  # type: ignore[attr-defined]
                app = self.app(job)  # type: ignore[attr-defined]
                from . import meeting as M

                job.step(0.2, "그릴 그림을 정리하는 중이에요")
                plan = app.brain.ask_json(PIC_SYSTEM, "[회의 대화(최근)]\n" + M.transcript(m.get("messages", []), 16)
                                          + f"\n\n[대표님 요청]\n{text}" + ("\n(고칠 그림이 함께 가요)" if ref else ""),
                                          PIC_SCHEMA, effort="low")
                job.step(0.5, "제미니가 그리는 중이에요(30초쯤)")
                data = G.generate_image(key, plan["prompt"], aspect=plan.get("aspect") or "9:16",
                                        model=V.settings(app.cfg)["thumb_model"],
                                        ref_png=ref_path.read_bytes() if ref_path else None)
                out_dir.mkdir(parents=True, exist_ok=True)
                n = len(list(out_dir.glob("pic_*.jpg"))) + 1
                name = f"pic_{n:02d}.jpg"
                V._save_image(data, out_dir / name)
                msg = {"role": "assistant", "text": "그림으로 그려 봤어요. " + str(plan.get("caption") or ""),
                       "picture": name, "prompt": plan["prompt"], "aspect": plan.get("aspect"), "at": now_iso()}
            except Exception as e:
                msg = {"role": "notice", "at": now_iso(),
                       "text": f"그림을 그리지 못했어요({str(e)[:200] or type(e).__name__}). 다시 말씀해 주세요."}
                self.state.update_meeting(mid, lambda m: (m["messages"].append(msg), m.__setitem__("busy", False)))  # type: ignore[attr-defined]
                raise
            self.state.update_meeting(mid, lambda m: (m["messages"].append(msg), m.__setitem__("busy", False)))  # type: ignore[attr-defined]

        return self.jobs.submit("meeting", "회의 그림", run, ref=mid, lane="chat")  # type: ignore[attr-defined]

    def meeting_picture_use(self, mid: str, name: str, pid: str, use: str, scene: int = 0) -> dict[str, Any]:
        """회의 그림을 영상 카드의 썸네일이나 장면 그림으로 쓴다."""
        src = self.paths.output / mid / name  # type: ignore[attr-defined]
        if "/" in name or "\\" in name or not src.exists():
            raise StudioError("그림을 찾지 못했어요.")
        p = self.state.project(pid)  # type: ignore[attr-defined]
        if not p:
            raise StudioError("영상 카드를 찾지 못했어요.")
        if P.uploaded(p):
            raise StudioError("이미 올린 영상이에요.")
        work = self.paths.output / pid  # type: ignore[attr-defined]
        if use == "thumb":
            from PIL import Image

            from .. import thumbs as T

            dst = work / "thumbs" / f"m_{mid}_{name}"
            T.save(Image.open(src).convert("RGB"), dst)

            def fn(q: dict[str, Any]) -> None:
                th = q.get("thumbs") or {"items": [], "pick": 0, "chosen": None}
                th.setdefault("items", []).append({"file": f"thumbs/{dst.name}", "text": "", "layout": "center",
                                                   "why": "회의에서 그린 그림", "src": "회의 그림"})
                th["chosen"] = len(th["items"]) - 1
                q["thumbs"] = th
            self.state.update_project(pid, fn)  # type: ignore[attr-defined]
            return self.project_detail(pid)  # type: ignore[attr-defined]
        if use == "scene":
            if not p.get("direction"):
                raise StudioError("연출안이 아직 없어요. 목소리 단계를 먼저 만들어 주세요.")
            dst = work / "img" / f"m_{mid}_{name}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            # 0.6.1: 넣은 그림이 그대로 보이게(움직이는 틀을 얹으면 그림이 흐린 바탕으로 깔려 가려진다) — 틀은 빼고,
            # 캡처 화면 가장자리 글자가 잘리지 않게 카메라는 멈춤
            d, _ = V.update_scene(p["direction"], int(scene), {"visual": "image", "image_prompt": "(회의에서 그린 그림)",
                                                               "motion": "none", "camera": "still"})
            d["scenes"][int(scene)]["image"] = f"img/{dst.name}"

            def fn2(q: dict[str, Any]) -> None:
                q["direction"] = d
                self._mark_changed(q)
            self.state.update_project(pid, fn2)  # type: ignore[attr-defined]
            self._visual_job(pid, "회의 그림을 장면에 넣기", [int(scene)], draw=False)
            return self.project_detail(pid)  # type: ignore[attr-defined]
        raise StudioError("썸네일이나 장면 가운데 골라 주세요.")


def picture_bytes(path: Path) -> bytes:
    return io.BytesIO(path.read_bytes()).getvalue()
