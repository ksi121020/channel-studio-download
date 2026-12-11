"""0.5.0에 더한 일: 회의 정리, 주제 지도(단기·중기·장기), 목소리 오디션.

Studio 가 이 묶음(mixin)을 함께 물려받는다. self.state, self.jobs, self.paths, self.app() 등은 Studio 것을 쓴다.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .. import bundles as B
from .. import gemini as G
from .. import voices as V
from ..config import load_env, secret, set_config_value, write_env_value
from .research import _S, _obj, _strs
from .state import FORMAT_KO, StudioError, now_iso, read_json, write_json

ROADMAP_FILE = "roadmap.json"
LIB_HOURS = 6
AUDITION_MAX = 6
GEMINI_MINUTES = 10           # 제미니 연결 확인은 10분에 한 번까지(키는 모든 묶음이 같이 쓴다)
_GEMINI: dict[str, Any] = {}  # {"sig": 키 지문, "at": 확인한 때, "res": 결과}
_GEMINI_LOCK = threading.Lock()

MINUTES_SCHEMA = _obj({"summary": _S, "decisions": _strs(), "todos": _strs(), "open": _strs(), "notes": _strs()})

ROADMAP_SCHEMA = _obj({
    "short": {"type": "array", "items": _obj({
        "date": _S, "title": _S, "pillar": _S,
        "format": {"type": "string", "enum": list(FORMAT_KO)},
        "hook": _S, "why": _S})},
    "mid": {"type": "array", "items": _obj({"month": _S, "theme": _S, "series": _strs(), "goal": _S})},
    "long": {"type": "array", "items": _obj({"period": _S, "goal": _S, "milestone": _S})},
    "notes": _S,
})

MINUTES_SYSTEM = (
    "너는 회의 서기다. 회의록을 읽고 대표님이 한눈에 볼 수 있게 정리한다. 해요체, 짧게.\n"
    "- summary: 이번 회의 요약 2~3문장\n"
    "- decisions: 확정된 것만(누가 봐도 정해진 것). 대표님이 말한 그대로의 뜻을 살린다\n"
    "- todos: 해야 할 일. 줄 앞에 '스튜디오:' 또는 '대표님:'을 붙인다\n"
    "- open: 아직 안 정해진 것\n"
    "- notes: 회의 중 '[참고]'로 남긴 주의 사항(없으면 빈 목록)"
)

ROADMAP_SYSTEM = (
    "너는 유튜브 쇼츠 채널의 편성 담당이다. 채널 방향서·회의 결정·조사 보고서를 바탕으로 '주제 지도'를 만든다.\n"
    "- short(단기, 앞으로 2주): 주어진 올리는 날짜마다 영상 1편. title(30자 안쪽, 극단적인 대비·반전·궁금증으로 "
    "누르고 싶게. 사실은 지어내지 않는다), pillar(다룰 주제 칸 중 하나), "
    "format(qa/checklist/myth), hook(첫 1~2초에 할 말: 세고 궁금하게, 사람이 말하듯), why(왜 지금 이 주제인지 한 줄).\n"
    "- mid(중기, 앞으로 3달): 달마다 theme(그 달의 큰 주제), series(시리즈 2~4개), goal(그 달 목표).\n"
    "- long(장기, 1년): 분기마다 goal(채널 목표)과 milestone(확인할 숫자·이정표).\n"
    "- 이미 만든 영상 제목과 겹치지 않게. 대표님이 회의에서 정한 방향을 그대로 따른다.\n"
    "- 잘 터지는 쇼츠의 공통점(첫 1~2초의 강한 질문, 의외의 사실, 시리즈로 이어 보기)을 살린다.\n"
    "- notes: 이 지도를 쓸 때 대표님이 알면 좋은 점 한두 줄."
)


def upload_dates(start: date, every_days: int, days: int = 14) -> list[str]:
    every = max(1, min(7, int(every_days or 1)))
    out, d = [], start
    end = start + timedelta(days=days)
    while d < end:
        out.append(d.isoformat())
        d += timedelta(days=every)
    return out


class PlusMixin:
    # ------------------------------------------------------------------ 회의 정리
    def meeting_minutes(self, mid: str) -> Any:
        from .meeting import transcript_tail

        m = self.state.meeting(mid)  # type: ignore[attr-defined]
        if not m:
            raise StudioError("회의를 찾지 못했어요.")
        if not any(x.get("role") == "user" for x in m.get("messages", [])):
            raise StudioError("회의에서 한마디라도 나눈 뒤에 정리할 수 있어요.")
        if self.jobs.pending("minutes"):  # type: ignore[attr-defined]
            raise StudioError("회의를 정리하는 중이에요.")

        def run(job: Any) -> None:
            job.step(0.3, "회의록을 읽고 정리하는 중이에요")
            app = self.app(job)  # type: ignore[attr-defined]
            mm = self.state.meeting(mid) or {}  # type: ignore[attr-defined]
            info: dict[str, Any] = {}
            out = app.brain.ask_json(MINUTES_SYSTEM, "[회의록]\n" + transcript_tail(mm.get("messages") or []),
                                     MINUTES_SCHEMA, effort="low", info=info)
            out["at"] = now_iso()

            def put(x: dict[str, Any]) -> None:
                x["minutes"] = out

            self.state.update_meeting(mid, put)  # type: ignore[attr-defined]
            self.events.add("회의를 정리했어요.", "ok")  # type: ignore[attr-defined]

        return self.jobs.submit("minutes", "회의 정리", run, ref=mid, lane="chat")  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ 주제 지도
    def _roadmap_path(self) -> Path:
        return self.state.dir / ROADMAP_FILE  # type: ignore[attr-defined]

    def roadmap_info(self) -> dict[str, Any]:
        d = read_json(self._roadmap_path())
        if not isinstance(d, dict):
            d = {}
        d.setdefault("every_days", 2 if self.bundle_id == B.FIRST else 1)  # type: ignore[attr-defined]
        d.setdefault("short", [])
        d.setdefault("mid", [])
        d.setdefault("long", [])
        made = {p["title"] for p in self.state.projects(include_archived=True)}  # type: ignore[attr-defined]
        for it in d["short"]:
            it["made"] = it.get("title") in made
        return d

    def roadmap_build(self, every_days: int = 0, start: str = "") -> Any:
        if self.jobs.pending("roadmap"):  # type: ignore[attr-defined]
            raise StudioError("주제 지도를 만드는 중이에요.")
        if not self.connections()["claude"]:  # type: ignore[attr-defined]
            raise StudioError("Claude 키가 없어요. 연결 센터에서 확인해 주세요.")
        cur = self.roadmap_info()
        every = int(every_days or cur.get("every_days") or 1)
        try:
            first = date.fromisoformat(start) if start else date.today() + timedelta(days=1)
        except ValueError:
            raise StudioError("시작 날짜는 2026-12-06 처럼 넣어 주세요.")

        def run(job: Any) -> None:
            from .meeting import direction_text

            job.step(0.2, "방향서·회의·보고서를 모으는 중이에요")
            app = self.app(job)  # type: ignore[attr-defined]
            d = self.state.direction()  # type: ignore[attr-defined]
            rep = self.state.latest_report() or {}  # type: ignore[attr-defined]
            decided: list[str] = []
            for mt in self.state.meetings()[:5]:  # type: ignore[attr-defined]
                full = self.state.meeting(mt["id"]) or {}  # type: ignore[attr-defined]
                decided += list(((full.get("minutes") or {}).get("decisions") or []))[:8]
            titles = [p["title"] for p in self.state.projects(include_archived=True)][-40:]  # type: ignore[attr-defined]
            dates = upload_dates(first, every)
            user = (f"오늘: {date.today().isoformat()}\n올리는 날짜(단기): {', '.join(dates)}\n\n"
                    f"[채널 방향서]\n{direction_text(d.get('body'), self.profile.get('direction_labels'))}\n\n"  # type: ignore[attr-defined]
                    f"[회의에서 정한 것]\n" + ("\n".join(f"- {x}" for x in decided) or "(아직 정리된 회의 없음)")
                    + f"\n\n[조사 보고서 결론]\n{(rep.get('body') or {}).get('headline', '(없음)')}\n\n"
                    f"[이미 만든 영상 제목]\n" + ("\n".join(f"- {t}" for t in titles) or "(없음)")
                    + (f"\n\n[잘 터지는 공식 노트(터진 영상 분석)]\n{app.cfg.get('viral_notes')}\n"
                       "단기 주제는 이 노트에서 근거가 강한 것부터 앞 날짜에 둔다." if app.cfg.get("viral_notes") else ""))
            job.step(0.45, "단기·중기·장기 주제를 짜는 중이에요(1~2분)")
            info: dict[str, Any] = {}
            out = app.brain.ask_json(ROADMAP_SYSTEM, user, ROADMAP_SCHEMA, effort="medium", think=True, info=info)
            old = read_json(self._roadmap_path())
            hist = list((old or {}).get("history") or [])[-5:] if isinstance(old, dict) else []
            if isinstance(old, dict) and old.get("short"):
                hist.append({"at": old.get("at", ""), "short": old.get("short"), "mid": old.get("mid"),
                             "long": old.get("long")})
            out.update(at=now_iso(), every_days=every, start=first.isoformat(), history=hist[-5:])
            write_json(self._roadmap_path(), out)
            self.state.rev += 1  # type: ignore[attr-defined]
            self.events.add("주제 지도를 새로 짰어요.", "ok")  # type: ignore[attr-defined]

        return self.jobs.submit("roadmap", "주제 지도 짜기", run, lane="chat")  # type: ignore[attr-defined]

    def _roadmap_next(self) -> dict[str, Any] | None:
        """자동 제작이 다음에 만들 주제 지도 주제: 오늘이나 그 뒤 날짜 가운데 아직 안 만든 가장 이른 것."""
        try:
            d = self.roadmap_info()
        except Exception:
            return None
        today = date.today().isoformat()
        items = [it for it in d.get("short") or [] if isinstance(it, dict) and str(it.get("title") or "").strip()
                 and not it.get("made") and str(it.get("date") or "") >= today]
        items.sort(key=lambda it: str(it.get("date") or ""))
        return items[0] if items else None

    def roadmap_save(self, b: dict[str, Any]) -> dict[str, Any]:
        d = self.roadmap_info()
        if "every_days" in b:
            try:
                d["every_days"] = max(1, min(7, int(b["every_days"])))
            except (TypeError, ValueError):
                raise StudioError("며칠마다 올릴지는 숫자로 넣어 주세요.")
        if isinstance(b.get("short"), list):
            keep = []
            for it in b["short"][:40]:
                if not isinstance(it, dict) or not str(it.get("title") or "").strip():
                    continue
                keep.append({k: str(it.get(k) or "")[:200] for k in ("date", "title", "pillar", "format", "hook", "why", "note", "pid")
                             if k in ("date", "title", "pillar", "format", "hook", "why") or it.get(k)})   # 0.6.3 업로드 계획의 메모·영상 번호도 남긴다
            d["short"] = keep
        for it in d["short"]:
            it.pop("made", None)
        write_json(self._roadmap_path(), d)
        self.state.rev += 1  # type: ignore[attr-defined]
        return self.roadmap_info()

    def roadmap_to_cards(self, dates: list[str]) -> dict[str, Any]:
        """단기 주제 가운데 고른 날짜의 것을 영상 카드로 만든다(이미 만든 제목은 건너뛴다)."""
        d = self.roadmap_info()
        made = {p["title"] for p in self.state.projects(include_archived=True)}  # type: ignore[attr-defined]
        n = 0
        for it in d["short"]:
            if dates and it.get("date") not in dates:
                continue
            if it.get("title") in made:
                continue
            fmt = it.get("format") if it.get("format") in FORMAT_KO else "qa"
            self.new_project({"title": it["title"], "pillar": it.get("pillar", ""), "format": fmt,  # type: ignore[attr-defined]
                              "memo": f"주제 지도({it.get('date', '')}) · 첫 한마디: {it.get('hook', '')} · 까닭: {it.get('why', '')}"})
            n += 1
        if not n:
            raise StudioError("새로 만들 카드가 없어요(이미 만든 주제이거나 고른 날짜가 없어요).")
        return {"made": n}

    # ------------------------------------------------------------------ 0.5.2 한 달 계획 회의
    def plan_meeting(self, plan: dict[str, Any]) -> dict[str, Any]:
        """한 달 계획을 회의 안건으로 올린다(아직 아무것도 바꾸지 않는다). 대표님이 회의실에서 보고 확정하면 confirm_plan.

        plan["mid"] 가 확정 전 계획 회의면 새 회의를 열지 않고 그 회의의 계획을 바꾼다(바꾼 까닭은 plan["changed"]).
        """
        if not self.auto_allowed():  # type: ignore[attr-defined]
            raise StudioError("첫콜막콜 묶음은 자동 제작을 쓰지 않아요.")
        items = _plan_items(plan.get("items"), alt=True)
        if not items:
            raise StudioError("계획에 주제가 없어요.")
        rest = _plan_items(plan.get("rest"))
        title = " ".join(str(plan.get("title") or "한 달 계획").split())[:60]
        decisions = [" ".join(str(x).split())[:300] for x in plan.get("decisions") or [] if str(x).strip()][:10]
        patches = [plan["direction_patch"]] if isinstance(plan.get("direction_patch"), dict) else []
        patches += [x for x in plan.get("direction_patches") or [] if isinstance(x, dict)]
        patches = [{k: " ".join(str(x.get(k) or "").split())[:400] for k in ("pillar", "why", "share", "note")}
                   for x in patches if str(x.get("pillar") or "").strip()][:8]
        avoid_add = [" ".join(str(x).split())[:200] for x in plan.get("avoid_add") or [] if str(x).strip()][:8]
        relearn = plan.get("relearn") if isinstance(plan.get("relearn"), dict) else {}
        relearn = {"drop": [str(x)[:40] for x in relearn.get("drop") or []][:20], "note": str(relearn.get("note") or "")[:200]}
        body = {"title": title, "items": items, "rest": rest, "decisions": decisions, "direction_patches": patches,
                "avoid_add": avoid_add, "relearn": relearn, "state": "open", "at": now_iso()}
        mid = str(plan.get("mid") or "")
        if mid:
            old = self.state.meeting(mid)  # type: ignore[attr-defined]
            if not old or not old.get("plan"):
                raise StudioError("바꿀 계획 회의를 찾지 못했어요.")
            if (old.get("plan") or {}).get("state") == "confirmed":
                raise StudioError("이미 확정한 계획이에요. 새 계획으로 올려 주세요.")
            why = " ".join(str(plan.get("changed") or "").split())[:400]

            def put_new(x: dict[str, Any]) -> None:
                x["plan"] = body
                x["messages"].append({"role": "assistant", "at": now_iso(),
                                      "text": (f"**계획을 고쳤어요.** {why}\n\n" if why else "**계획을 고쳤어요.**\n\n")
                                      + _plan_opening(title, items, decisions, str(plan.get("intro") or ""))})

            self.state.update_meeting(mid, put_new)  # type: ignore[attr-defined]
            self.events.add(f"'{title}'을 고쳤어요. 회의실에서 보고 확정해 주세요.", "ok")  # type: ignore[attr-defined]
            return self.state.meeting(mid) or {}  # type: ignore[attr-defined]
        rep = self.state.latest_report() or {}  # type: ignore[attr-defined]
        m = self.state.new_meeting(rep.get("id", ""), _plan_opening(title, items, decisions, str(plan.get("intro") or "")))  # type: ignore[attr-defined]

        def put(x: dict[str, Any]) -> None:
            x["plan"] = body

        self.state.update_meeting(m["id"], put)  # type: ignore[attr-defined]
        self.events.add(f"'{title}'을 회의 안건으로 올렸어요. 회의실에서 보고 확정해 주세요.", "ok")  # type: ignore[attr-defined]
        return self.state.meeting(m["id"]) or m  # type: ignore[attr-defined]

    def confirm_plan(self, mid: str, b: dict[str, Any]) -> dict[str, Any]:
        """회의실의 '확정하고 제작 시작'. 주제 지도를 계획대로 바꾸고(나머지는 뒤로), 방향서 고칠 곳을 고치고,
        자동 제작을 켠다(full=전체 자동). 고른 대로 학습 키워드를 정리하고 다시 학습한다."""
        if not self.auto_allowed():  # type: ignore[attr-defined]
            raise StudioError("첫콜막콜 묶음은 자동 제작을 쓰지 않아요.")
        m = self.state.meeting(mid)  # type: ignore[attr-defined]
        plan = (m or {}).get("plan") or {}
        if not plan:
            raise StudioError("한 달 계획 회의가 아니에요.")
        if plan.get("state") == "confirmed":
            raise StudioError("이미 확정한 계획이에요.")
        if self.jobs.pending("finalize"):  # type: ignore[attr-defined]
            raise StudioError("회의 결과를 옮기는 중이에요. 끝난 뒤에 눌러 주세요.")
        skip = {str(x) for x in b.get("skip") or []}
        swap = {str(x) for x in b.get("swap") or []}
        full = bool(b.get("full"))
        lines: list[str] = []
        # 1) 방향서: 회의 전에 대표님이 고르신 것(예: 정품 확인법은 다룬다, 다단계 주제는 지양)
        patches = list(plan.get("direction_patches") or [])
        if isinstance(plan.get("direction_patch"), dict) and plan["direction_patch"].get("pillar"):
            patches.insert(0, plan["direction_patch"])          # 0.5.2 첫 판에서 올린 계획
        d = self.state.direction()  # type: ignore[attr-defined]
        dbody = json.loads(json.dumps(d.get("body") or {}, ensure_ascii=False))
        changed: list[str] = []
        for pt in patches:
            hit = next((x for x in dbody.get("pillars") or [] if isinstance(x, dict) and x.get("name") == pt.get("pillar")), None)
            if hit is None:
                continue
            for key in ("why", "share"):
                if pt.get(key) and hit.get(key) != pt[key]:
                    hit[key] = pt[key]
                    if pt.get("note", "") not in changed:
                        changed.append(pt.get("note") or f"'{pt['pillar']}' 고침")
        avoid = [str(x) for x in dbody.get("avoid") or []]
        for x in plan.get("avoid_add") or []:
            if x not in avoid:
                avoid.append(x)
                changed.append(f"하지 않을 것: {x}")
        dbody["avoid"] = avoid
        if changed:
            perm = self.state.permission()  # type: ignore[attr-defined]
            if d.get("confirmed"):
                self.state.reopen_direction()  # type: ignore[attr-defined]
            self.state.save_direction(dbody, f"{mid} 한 달 계획 회의: " + " · ".join(changed)[:300])  # type: ignore[attr-defined]
            nd = self.confirm_direction()  # type: ignore[attr-defined]
            self.set_permission(True, True if perm["upload"] else None)  # type: ignore[attr-defined]
            lines.append(f"- 방향서 제{nd['version']}판: " + " · ".join(changed))
        # 2) 주제 지도: 계획 주제(뺀 날은 빼고, 바꾼 날은 대신 주제로) + 나머지는 뒤로
        rest = [dict(x) for x in plan.get("rest") or []]
        chosen: list[dict[str, Any]] = []
        for it in plan.get("items") or []:
            if it["date"] in skip:
                continue
            use = it
            if it.get("alt") and it["date"] in swap:
                use = {**it["alt"], "date": it["date"]}
                rest = [x for x in rest if x.get("title") != it["alt"].get("from_rest")]
                back = it.get("to_rest")
                if isinstance(back, dict) and back.get("title"):
                    rest.append({**back})
            chosen.append({"date": it["date"], "title": use["title"], "pillar": use.get("pillar", ""),
                           "format": use.get("format", "qa"), "hook": use.get("hook", ""),
                           "why": (use.get("why", "") + (f" · 썸네일: {use['thumb']}" if use.get("thumb") else ""))[:200]})
        cur = self.roadmap_info()
        hist = list(cur.get("history") or [])[-5:]
        hist.append({"at": cur.get("at", ""), "short": [{k: v for k, v in x.items() if k != "made"} for x in cur.get("short") or []],
                     "mid": cur.get("mid"), "long": cur.get("long")})
        cur["short"] = sorted(chosen + [{k: str(x.get(k) or "")[:200] for k in ("date", "title", "pillar", "format", "hook", "why")}
                                        for x in rest], key=lambda x: x["date"])
        cur.update(at=now_iso(), history=hist[-5:], plan_meeting=mid)
        for it in cur["short"]:
            it.pop("made", None)
        write_json(self._roadmap_path(), cur)
        # 3) 이미 만든 카드도 계획 날짜에 맞춰 올린다
        dates = {x["title"]: x["date"] for x in chosen}
        for p in self.state.projects():  # type: ignore[attr-defined]
            if p["title"] in dates and not (p.get("upload") or {}).get("youtube_id"):
                self.state.update_project(p["id"], lambda q, d=dates[p["title"]]: q.__setitem__("plan_date", d))  # type: ignore[attr-defined]
        # 4) 자동 제작
        self.set_permission(True, None)  # type: ignore[attr-defined]
        self.state.set_auto(on=True, full=full, upload_after_check=True)  # type: ignore[attr-defined]
        # 5) 학습 키워드 정리 · 다시 학습(고른 경우)
        relearn = plan.get("relearn") or {}
        if b.get("relearn") and relearn.get("drop"):
            keep = [k for k in self.state.settings().get("keywords") or [] if k not in relearn["drop"]]  # type: ignore[attr-defined]
            self.state.update_settings({"keywords": keep})  # type: ignore[attr-defined]
            lines.append(f"- 학습 키워드 {len(relearn['drop'])}개를 뺐어요: " + ", ".join(relearn["drop"]))
            try:
                self.start_research()  # type: ignore[attr-defined]
                lines.append("- '터지는 공식' 학습을 다시 시작했어요(조사 화면에서 진행이 보여요).")
            except StudioError as e:
                lines.append(f"- 다시 학습은 시작하지 못했어요: {e}")

        def done(x: dict[str, Any]) -> None:
            x["plan"]["state"] = "confirmed"
            x["plan"]["confirmed_at"] = now_iso()
            x["plan"]["choice"] = {"full": full, "skip": sorted(skip), "swap": sorted(swap), "relearn": bool(b.get("relearn"))}
            n_alt = sum(1 for it in x["plan"]["items"] if it["date"] in swap and it.get("alt"))
            text = [f"**한 달 계획을 확정했어요.** 주제 {len(chosen)}편으로 주제 지도를 바꾸고 자동 제작을 켰어요"
                    f"({'전체 자동' if full else '반자동: 검수 통과만 대표님'})."]
            if n_alt:
                text.append(f"- 대신 주제로 바꾼 날 {n_alt}곳")
            if skip:
                text.append(f"- 뺀 날: {', '.join(sorted(skip))}")
            text += lines
            text += ["", "이제 날짜 순서대로 만들어요: " + " → ".join(f"{c['date'][5:].replace('-', '/')} {c['title'][:14]}" for c in chosen[:3]) + " …",
                     "영상마다 계획한 날 저녁에 공개되게 예약해요(제작이 늦으면 다음 빈 날). 검사를 마치면 ④ 올리기에서 다섯 곳 상태가 보여요."]
            x["messages"].append({"role": "notice", "text": "\n".join(text), "at": now_iso()})

        self.state.update_meeting(mid, done)  # type: ignore[attr-defined]
        self.state.rev += 1  # type: ignore[attr-defined]
        self.events.add(f"한 달 계획을 확정하고 자동 제작을 켰어요({len(chosen)}편).", "ok")  # type: ignore[attr-defined]
        self._cache.pop("auto", None)  # type: ignore[attr-defined]
        self.wake()  # type: ignore[attr-defined]
        return self.state.meeting(mid) or {}  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ 제미니 연결(0.5.0: 확인만)
    def _gemini_key(self) -> tuple[str, str]:
        load_env(self.paths)  # type: ignore[attr-defined]
        for env in G.ENVS:
            val = secret(env)
            if val:
                return env, val
        return "", ""

    def gemini_cached(self) -> dict[str, Any]:
        """화면에 늘 보내는 값. 인터넷을 부르지 않고 마지막 확인 결과만 쓴다."""
        env, key = self._gemini_key()
        if not key:
            return {"has_key": False, "ok": False, "note": "키가 없어요. AI Studio에서 키를 복사해 붙여 넣어 주세요.",
                    "checked": ""}
        sig = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
        with _GEMINI_LOCK:
            if _GEMINI.get("sig") == sig:
                return dict(_GEMINI["res"])
        return {"has_key": True, "ok": None, "note": "키가 있어요. 아직 확인 전이에요('지금 점검').", "checked": ""}

    def gemini_status(self, fresh: bool = False) -> dict[str, Any]:
        """제미니를 실제로 한 번 불러 본다(10분 안에 본 것은 다시 부르지 않는다)."""
        env, key = self._gemini_key()
        if not key:
            return self.gemini_cached()
        sig = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
        with _GEMINI_LOCK:
            if (not fresh and _GEMINI.get("sig") == sig
                    and time.time() - float(_GEMINI.get("at", 0)) < GEMINI_MINUTES * 60):
                return dict(_GEMINI["res"])
        res = {"has_key": True, **G.probe(key), "checked": now_iso(), "env": env}
        with _GEMINI_LOCK:
            _GEMINI.update(sig=sig, at=time.time(), res=res)
        self._cache.pop("conn", None)  # type: ignore[attr-defined]
        return dict(res)

    def gemini_save_key(self, key: str) -> dict[str, Any]:
        """대표님이 화면 칸에 붙여 넣은 키를 확인한 뒤 .env 에 저장한다(틀린 키는 저장하지 않는다)."""
        key = re.sub(r"\s", "", str(key or ""))
        if not G.KEY_RE.fullmatch(key):
            raise StudioError("키 모양이 아니에요. AI Studio의 복사 단추로 복사한 키를 그대로 붙여 넣어 주세요.")
        res = G.probe(key)
        if res.get("ok") is False:
            raise StudioError(res["note"])
        write_env_value("GEMINI_API_KEY", key, self.paths)  # type: ignore[attr-defined]
        with _GEMINI_LOCK:
            _GEMINI.clear()
        self.events.add("제미니 키를 넣었어요.", "ok")  # type: ignore[attr-defined]
        return self.gemini_status(fresh=True)

    # ------------------------------------------------------------------ 목소리 오디션
    def _lib_cache(self, provider: str) -> Path:
        return self.state.dir / f"voice_library_{provider}.json"  # type: ignore[attr-defined]

    def voice_library(self, provider: str, q: str = "", gender: str = "", age: str = "", page: int = 0,
                      fresh: bool = False) -> dict[str, Any]:
        load_env(self.paths)  # type: ignore[attr-defined]
        provider = provider if provider in ("elevenlabs", "typecast") else "elevenlabs"
        key = secret("ELEVENLABS_API_KEY" if provider == "elevenlabs" else "TYPECAST_API_KEY")
        cfg = dict(self._cfg(quiet=True).get("voice") or {})  # type: ignore[attr-defined]
        base = {"provider": provider, "has_key": bool(key), "models": V.ELEVEN_MODELS,
                "current": {"provider": cfg.get("provider", ""), "elevenlabs_voice_id": cfg.get("elevenlabs_voice_id", ""),
                            "elevenlabs_model": cfg.get("elevenlabs_model", ""),
                            "typecast_voice_id": cfg.get("typecast_voice_id", "")}}
        if not key:
            return {**base, "items": [], "mine": [],
                    "note": ("일레븐랩스 키가 없어요. 연결 센터에서 키를 넣어 주세요." if provider == "elevenlabs"
                             else "타입캐스트 키가 없어요. 연결 센터에서 키를 넣어 주세요.")}
        sig = json.dumps([q, gender, age, page], ensure_ascii=False)
        cache = read_json(self._lib_cache(provider))
        if (not fresh and isinstance(cache, dict) and cache.get("sig") == sig
                and time.time() - float(cache.get("t", 0)) < LIB_HOURS * 3600):
            return {**base, **{k: cache.get(k) for k in ("items", "mine", "note")}}
        try:
            if provider == "elevenlabs":
                items = V.eleven_library(key, search=q, gender=gender, age=age, page=page)
                try:
                    mine = V.eleven_mine(key)
                except V.VoiceLibraryError:
                    mine = []
            else:
                items, mine = V.typecast_voices(key), []
                if q:
                    items = [x for x in items if q.lower() in x["name"].lower()]
        except V.VoiceLibraryError as e:
            raise StudioError(str(e))
        note = "" if items else "찾은 목소리가 없어요. 검색어를 바꿔 보세요."
        write_json(self._lib_cache(provider), {"t": time.time(), "sig": sig, "items": items, "mine": mine, "note": note})
        return {**base, "items": items, "mine": mine, "note": note}

    def _ensure_voice(self, cand: dict[str, Any]) -> dict[str, Any]:
        """오디션 후보를 실제로 소리 낼 수 있는 설정으로 바꾼다(일레븐랩스 라이브러리 목소리는 먼저 담는다)."""
        prov = cand.get("provider")
        if prov == "elevenlabs":
            vid = str(cand.get("id") or "")
            if cand.get("owner") and not cand.get("mine"):
                vid = V.eleven_add(secret("ELEVENLABS_API_KEY"), str(cand["owner"]), vid,
                                   f"스튜디오 {cand.get('name', '')}"[:40])
            model = str(cand.get("model") or "eleven_v4")
            if model not in {m["id"] for m in V.ELEVEN_MODELS}:
                model = "eleven_v4"
            return {"provider": "elevenlabs", "elevenlabs_voice_id": vid, "elevenlabs_model": model,
                    "label": f"일레븐랩스 {cand.get('name', '')} · {model}"}
        if prov == "typecast":
            return {"provider": "typecast", "typecast_voice_id": str(cand.get("id") or ""),
                    "typecast_tempo": float(cand.get("tempo") or 1.0), "label": f"타입캐스트 {cand.get('name', '')}"}
        raise StudioError("모르는 목소리예요.")

    def voice_audition(self, cands: list[dict[str, Any]], text: str = "") -> Any:
        """고른 목소리(최대 6개)로 같은 문장을 읽혀 본다. 결과는 목소리 샘플과 같은 자리에 둔다(고르기도 같은 버튼)."""
        from .engine import VOICE_SAMPLE_DIR  # 순환 가져오기 피하기

        cands = [c for c in (cands or []) if isinstance(c, dict)][:AUDITION_MAX]
        if not cands:
            raise StudioError("들어 볼 목소리를 하나 이상 골라 주세요.")
        if self.jobs.pending("voicesample"):  # type: ignore[attr-defined]
            raise StudioError("목소리 샘플을 만드는 중이에요.")
        line = (text or "").strip() or self._audition_line()

        def run(job: Any) -> None:
            load_env(self.paths)  # type: ignore[attr-defined]
            folder = self.paths.output / VOICE_SAMPLE_DIR  # type: ignore[attr-defined]
            for old in folder.glob("voice_sample_*.wav"):
                old.unlink(missing_ok=True)
            items, errors = [], []
            for i, c in enumerate(cands):
                job.step(0.08 + 0.88 * i / len(cands), f"{i + 1}/{len(cands)} {c.get('name', '')} 목소리로 읽는 중")
                try:
                    real = self._ensure_voice(c)
                    name = f"voice_sample_{i + 1}.wav"
                    self._synth_sample(real, line, folder / name)  # type: ignore[attr-defined]
                except Exception as e:
                    errors.append(f"{c.get('name', '')}: {str(e)[:160] or type(e).__name__}")
                    continue
                items.append({**real, "id": f"s{i + 1}", "file": name, "preview": c.get("preview", ""),
                              "name": c.get("name", "")})
            write_json(self.state.dir / "voice_samples.json",  # type: ignore[attr-defined]
                       {"at": now_iso(), "text": line, "items": items, "errors": errors, "audition": True})
            self.state.rev += 1  # type: ignore[attr-defined]
            if not items:
                raise StudioError("목소리를 하나도 만들지 못했어요: " + " / ".join(errors))

        return self.jobs.submit("voicesample", "목소리 오디션", run, lane="chat")  # type: ignore[attr-defined]

    def _audition_line(self) -> str:
        """가장 최근 대본의 첫 두 장면(없으면 시험 문장)으로 들어 본다. 실제 영상과 같은 말로 비교해야 고르기 쉽다."""
        for p in self.state.projects(include_archived=True)[::-1]:  # type: ignore[attr-defined]
            full = self.state.project(p["id"]) or {}  # type: ignore[attr-defined]
            scenes = ((full.get("script") or {}).get("scenes") or [])
            says = [str(s.get("say") or "") for s in scenes[:2] if s.get("say")]
            if says:
                return " ".join(says)[:260]
        return self.profile["test_line"].format(channel=self.bundle_info()["name"])  # type: ignore[attr-defined]

    def voice_use(self, cand: dict[str, Any]) -> dict[str, Any]:
        """오디션 목록에서 바로 이 묶음의 목소리로 정한다(샘플을 안 만들어도)."""
        real = self._ensure_voice(cand)
        todo = [("provider", real["provider"])]
        if real["provider"] == "elevenlabs":
            todo += [("elevenlabs_voice_id", real["elevenlabs_voice_id"]), ("elevenlabs_model", real["elevenlabs_model"])]
        else:
            todo += [("typecast_voice_id", real["typecast_voice_id"])]
        for key, val in todo:
            if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,80}", str(val)):
                raise StudioError("목소리 정보가 이상해서 바꾸지 못했어요.")
            try:
                set_config_value("voice", key, str(val), self.paths)  # type: ignore[attr-defined]
            except KeyError:
                raise StudioError(f"이 묶음의 설정 파일에 voice.{key} 칸이 없어요.") from None
        self._cache.pop("conn", None)  # type: ignore[attr-defined]
        self.state.set_auto(voice_ok=True, voice=real["label"])  # type: ignore[attr-defined]
        self.events.add(f"이 묶음의 목소리를 정했어요: {real['label']}", "ok")  # type: ignore[attr-defined]
        return {"ok": True, "label": real["label"]}


# ---------------------------------------------------------------------- 0.5.2 한 달 계획 회의 도우미
_PLAN_KEYS = ("date", "title", "pillar", "format", "hook", "why", "thumb", "need")


def _plan_items(value: Any, alt: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for it in value if isinstance(value, list) else []:
        if not isinstance(it, dict) or not str(it.get("title") or "").strip():
            continue
        try:
            date.fromisoformat(str(it.get("date") or ""))
        except ValueError:
            continue
        row = {k: " ".join(str(it.get(k) or "").split())[:200] for k in _PLAN_KEYS}
        if row["format"] not in FORMAT_KO:
            row["format"] = "qa"
        if alt and isinstance(it.get("alt"), dict) and str(it["alt"].get("title") or "").strip():
            a = {k: " ".join(str(it["alt"].get(k) or "").split())[:200] for k in _PLAN_KEYS if k != "date"}
            a["format"] = a["format"] if a["format"] in FORMAT_KO else "qa"
            a["from_rest"] = str(it["alt"].get("from_rest") or "")[:200]
            row["alt"] = a
            if isinstance(it.get("to_rest"), dict):
                row["to_rest"] = {k: " ".join(str(it["to_rest"].get(k) or "").split())[:200]
                                  for k in ("date", "title", "pillar", "format", "hook", "why")}
        out.append(row)
    return sorted(out, key=lambda x: x["date"])[:60]


def _plan_opening(title: str, items: list[dict[str, Any]], decisions: list[str], intro: str) -> str:
    days = "월화수목금토일"
    lines = [f"**{title}**", intro or "아래 순서로 만들어 올릴게요. 오른쪽 표에서 뺄 날·바꿀 날을 고르고 '확정'을 누르면 바로 제작을 시작해요.", ""]
    for it in items:
        d = date.fromisoformat(it["date"])
        lines.append(f"- {d.month}/{d.day}({days[d.weekday()]}) {it['title']}" + (f" · 썸네일 '{it['thumb']}'" if it.get("thumb") else "")
                     + (f" · 대신 주제: {it['alt']['title']}" if it.get("alt") else ""))
    if decisions:
        lines += ["", "**확정 전에 보실 것**"] + [f"- {x}" for x in decisions]
    lines += ["", "궁금한 건 여기 회의방에 물어보세요. 확정하기 전에는 아무것도 바뀌지 않아요."]
    return "\n".join(lines)
