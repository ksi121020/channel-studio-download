"""전체 흐름: 주제 선정 → 조사 → 대본 → 검수 → 음성 → 영상 → 점검 → 승인함 → 예약 게시 → 성과 수집."""
from __future__ import annotations

import json
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import log, media, qa, topics, youtube
from . import script as S
from .board import Board
from . import profile as profmod
from .config import Paths, as_paths, load_config, load_env, secret
from .scheduler import next_slot
from .store import AWAITING, APPROVED, DRAFTED, FAILED, REJECTED, RENDERED, SCHEDULED, TEST, Store
from .studio import gate

RISK_ORDER = {"low": 0, "medium": 1, "high": 2}
LEAD_SECONDS, TAIL_SECONDS = 0.15, 0.7


class PipelineError(RuntimeError):
    pass


class Google:
    """구글 서비스 묶음(처음 쓸 때 연결)."""

    def __init__(self, paths: Paths):
        self.paths = paths
        self._s: dict[str, Any] = {}

    def _get(self, name: str, api: str, version: str, kind: str) -> Any:
        if name not in self._s:
            from . import google_auth

            creds = google_auth.credentials(self.paths, kind)
            self._s[name] = google_auth.build(api, version, creds)
        return self._s[name]

    @property
    def youtube(self) -> Any:
        return self._get("youtube", "youtube", "v3", "youtube")

    @property
    def analytics(self) -> Any:
        return self._get("analytics", "youtubeAnalytics", "v2", "youtube")

    @property
    def sheets(self) -> Any:
        return self._get("sheets", "sheets", "v4", "drive")

    @property
    def drive(self) -> Any:
        return self._get("drive", "drive", "v3", "drive")


class App:
    def __init__(self, root: Path | Paths | None = None, *, brain: Any = None, voice: Any = None,
                 renderer: Any = None, google: Any = None, dry_run: bool = False):
        self.paths = as_paths(root)          # 폴더만 주면 첫 묶음(첫콜막콜), Paths 를 주면 그 묶음
        self.paths.ensure()
        load_env(self.paths)
        self.cfg = load_config(self.paths)
        self.log = log.setup(self.paths.logs)
        self.store = Store(self.paths.state)
        self._brain, self._voice, self._renderer, self._google = brain, voice, renderer, google
        self._board: Board | None = None
        self.dry_run = dry_run
        self.tz = ZoneInfo(self.cfg.get("schedule", {}).get("timezone", "Asia/Seoul"))
        self._apply_direction()

    def _apply_direction(self) -> None:
        """스튜디오에서 확정한 방향이 있으면 조사·대본 지시문에 붙인다.

        스튜디오뿐 아니라 예약 작업과 make_now.bat 로 만들 때도 같은 방향을 따르게 하려는 것이다.
        """
        try:
            data = json.loads(gate.state_file(self.paths.data).read_text(encoding="utf-8"))
            direction = data.get("direction") or {}
            if not direction.get("confirmed"):
                return
            from .studio.meeting import direction_text

            text = direction_text(direction.get("body"), profmod.of(self.cfg).get("direction_labels"))
            if text:
                self.cfg.setdefault("channel", {})["brief_extra"] = text
        except FileNotFoundError:
            return
        except Exception as e:          # 방향 파일이 깨져도 기존 기능은 그대로 돌아가야 한다
            self.log.warning("확정한 방향을 읽지 못했어요: %s", e)

    # ------------------------------------------------------------------ 부품
    @property
    def brain(self) -> Any:
        if self._brain is None:
            from .brain import Brain

            self._brain = Brain(secret("ANTHROPIC_API_KEY"), self.cfg, usage_log=self.paths.data / "usage.jsonl")
        return self._brain

    @property
    def voice(self) -> Any:
        if self._voice is None:
            from .tts import Voice

            self._voice = Voice(self.cfg)
        return self._voice

    @property
    def renderer(self) -> Any:
        if self._renderer is None:
            from .render import Renderer

            self._renderer = Renderer(self.cfg, self.paths.fonts, self.paths.footage, self.paths.bgm)
        return self._renderer

    @property
    def google(self) -> Any:
        if self._google is None:
            self._google = Google(self.paths)
        return self._google

    def board(self) -> Board:
        if self._board is None:
            self._board = Board(self.google.sheets, self.google.drive, self.store.data["meta"])
            self._board.ensure()
            self.store.save()
        return self._board

    # ------------------------------------------------------------------ 보조
    def mark_topic(self, topic_id: int, status: str, memo: str | None = None) -> None:
        """주제표 상태 바꾸기. 엑셀에서 열려 있어 못 바꾸면 기억해 뒀다가 다음 실행 때 반영."""
        try:
            topics.mark(self.paths.topics, topic_id, status, memo)
        except topics.TopicsLocked as e:
            self.log.warning("%s 다음 실행 때 다시 반영할게요.", e)
            self.store.data["meta"].setdefault("pending_marks", []).append([topic_id, status, memo])
            self.store.save()

    def apply_pending_marks(self) -> None:
        pending = self.store.data["meta"].get("pending_marks") or []
        if not pending:
            return
        left = []
        for topic_id, status, memo in pending:
            try:
                topics.mark(self.paths.topics, topic_id, status, memo)
            except topics.TopicsLocked:
                left.append([topic_id, status, memo])
        self.store.data["meta"]["pending_marks"] = left
        self.store.save()

    def taken_topic_ids(self) -> set[int]:
        return {i["topic_id"] for i in self.store.items
                if i.get("status") not in (FAILED, REJECTED, TEST) and i.get("topic_id") is not None}

    def memos(self) -> list[str]:
        p = self.paths.memos
        if not p.exists():
            return []
        lines = [l.strip(" -\t") for l in topics.read_text_any(p).splitlines()]
        return [l for l in lines if l and not l.startswith("#")][:40]

    def recent(self) -> list[dict[str, Any]]:
        items = [i for i in self.store.items if i.get("status") not in (FAILED, TEST)]
        return sorted(items, key=lambda i: i.get("created_at", ""))

    def _needs_review(self, item: dict[str, Any], topic: topics.Topic, banned: list[str],
                      verdict: str, visual_ok: bool) -> tuple[bool, list[str]]:
        ap = self.cfg.get("approval", {})
        safety = self.cfg.get("safety", {})
        reasons: list[str] = []
        mode = ap.get("mode", "risky_only")
        made = len([i for i in self.store.items
                    if i.get("status") in (RENDERED, AWAITING, APPROVED, SCHEDULED) and i is not item])
        if mode == "all":
            reasons.append("모든 영상 확인 설정")
        elif made < int(ap.get("review_first_n", 10)):
            reasons.append(f"처음 {ap.get('review_first_n', 10)}개는 확인")
        if item.get("risk") in ("medium", "high") and mode != "none":
            reasons.append("법·세금·보험 사실이 들어감")
        if topic.needs_review and safety.get("expert_topics_need_review", True):
            reasons.append("감수 필요 주제")
        if banned:
            reasons.append("금지 표현: " + ", ".join(banned))
        if verdict != "pass":
            reasons.append("검수에서 고칠 점이 남음")
        if not visual_ok:
            reasons.append("화면 검수에서 문제 발견")
        return bool(reasons), reasons

    # ------------------------------------------------------------------ 1. 영상 하나 만들기
    def produce_one(self, topic_id: int | None = None) -> dict[str, Any] | None:
        # 차단기: 스튜디오에서 방향을 확정하고 제작 권한을 켜기 전에는 영상을 만들지 않는다
        if not gate.read(self.paths.data)["produce"]:
            raise PipelineError(gate.PRODUCE_LOCKED)
        all_topics = topics.load(self.paths.topics)
        if topic_id is not None:
            topic = next((t for t in all_topics if t.id == topic_id), None)
            if topic is None:
                raise PipelineError(f"주제표에 {topic_id}번 주제가 없어요.")
        else:
            self.apply_pending_marks()
            all_topics = topics.load(self.paths.topics)
            recent = [{"pillar": i.get("pillar"), "format": i.get("format")} for i in self.recent()]
            topic = topics.pick_next(all_topics, recent, self.store.data["meta"].get("pillar_scores"),
                                     exclude=self.taken_topic_ids())
        if topic is None:
            self.log.warning("주제표에 만들 수 있는 주제가 없어요. 주간 실행 때 새 주제를 제안받아요.")
            return None

        item = self.store.add({
            "id": self.store.new_id(), "topic_id": topic.id, "topic": topic.title,
            "pillar": topic.pillar, "format": topic.fmt, "kind": topic.kind, "status": DRAFTED,
        })
        work = self.paths.output / item["id"]
        work.mkdir(parents=True, exist_ok=True)
        self.log.info("[%s] 주제: %s (%s/%s)", item["id"], topic.title, topic.pillar, topic.fmt)
        try:
            research = self.brain.research(topic.title, topic.pillar, topic.kind, self.memos())
            (work / "조사자료.md").write_text(
                research["notes"] + "\n\n" + "\n".join(f"- {c['title']} {c['url']}" for c in research["citations"]),
                encoding="utf-8")
            script, review, spans, total = self._write_and_voice(item, topic, research, work)
            banned = S.banned_hits(script, self.cfg.get("safety", {}).get("banned_phrases", []))
            risk = max(script.get("risk", "low"), review.get("risk", "low"), key=lambda r: RISK_ORDER.get(r, 0))
            if review.get("verdict") == "block":
                self.store.update(item, status=REJECTED, script=script, review=review, risk=risk,
                                  error="검수에서 게시 불가 판정")
                self.mark_topic(topic.id, topics.HOLD, "검수에서 게시 불가 판정: "
                                + "; ".join(i["problem"] for i in review.get("issues", []))[:200])
                self.log.warning("[%s] 검수에서 게시 불가 판정, 주제를 보류로 돌렸어요.", item["id"])
                return item

            info = self.renderer.render(script, spans, total, work / "voice.wav", work / f"{item['id']}.mp4",
                                        key=item["id"])
            problems = qa.check(Path(info["path"]), self.cfg)
            if problems:
                raise PipelineError("영상 점검 실패: " + "; ".join(problems))

            visual_ok, visual_problems = True, []
            if self.cfg.get("brain", {}).get("visual_check", True):
                try:
                    vc = self.brain.visual_check(Path(info["contact_sheet"]))
                    visual_ok, visual_problems = bool(vc.get("ok")), vc.get("problems", [])
                except Exception as e:  # 화면 검수가 안 되면 사람이 보게 한다
                    visual_ok, visual_problems = False, [f"화면 자동 검수를 못 했어요({type(e).__name__})"]

            item.update({"script": script, "review": review, "risk": risk})
            needs, reasons = self._needs_review(item, topic, banned, review.get("verdict", "pass"), visual_ok)
            checks = list(review.get("check_points") or []) + visual_problems
            self.store.update(item, status=TEST if self.dry_run else RENDERED,
                              video=info["path"], contact_sheet=info["contact_sheet"],
                              seconds=info["seconds"], needs_review=needs, review_reasons=reasons,
                              check_points=checks[:5], banned=banned)
            if not self.dry_run:
                self.mark_topic(topic.id, topics.USED)
            self.log.info("[%s] 영상 완성 %.1f초, 승인 필요=%s %s", item["id"], info["seconds"], needs, reasons)
        except Exception as e:  # 한 편이 실패해도 다음 실행은 계속되게
            self.store.update(item, status=FAILED, error=f"{type(e).__name__}: {e}")
            self.log.error("[%s] 실패: %s\n%s", item["id"], e, traceback.format_exc())
            return item
        if not self.dry_run:
            self.route_rendered()
        return item

    def route_rendered(self) -> None:
        """완성된 영상을 승인함에 올린다. 실패하면(구글 연결 끊김 등) 다음 실행 때 다시 한다."""
        for it in self.store.by_status(RENDERED):
            try:
                self._route(it)
                if it.get("route_error"):
                    self.store.update(it, route_error="")
            except Exception as e:
                self.store.update(it, route_error=f"{type(e).__name__}: {e}")
                self.log.error("[%s] 승인함에 올리지 못했어요(다음 실행 때 다시): %s", it["id"], e)
                break

    def _write_and_voice(self, item: dict[str, Any], topic: topics.Topic, research: dict[str, Any],
                         work: Path) -> tuple[dict, dict, list[tuple[float, float]], float]:
        """대본 작성·검수·음성. 형식 문제·중복·길이 초과면 고쳐서 다시 쓴다(최대 3번)."""
        vcfg = self.cfg.get("voice", {})
        max_sec = float(self.cfg.get("video", {}).get("max_seconds", 59))
        limit = float(self.cfg.get("safety", {}).get("similarity_limit", 0.55))
        others = [S.narration(i["script"]) for i in self.store.items
                  if i.get("script") and i is not item and i.get("status") != TEST]
        titles = [i["script"]["title"] for i in self.recent() if i.get("script")]
        feedback: list[str] | None = None
        last_problems: list[str] = []
        for attempt in range(3):
            script = self.brain.write_script(topic.title, topic.pillar, topic.fmt, topic.kind,
                                             research, titles, feedback)
            script["format"] = topic.fmt if script.get("format") not in topics.FORMATS else script["format"]
            problems = S.validate(script)
            sim = S.max_similarity(S.narration(script), others)
            if sim > limit:
                problems.append(f"이전 영상과 내용이 {sim:.0%} 비슷해요. 다른 각도로 써 주세요.")
            if problems:
                feedback, last_problems = problems, problems
                self.log.info("[%s] 대본 다시 쓰기(%d): %s", item["id"], attempt + 1, problems)
                continue
            review = self.brain.review_script(script, research)
            if review.get("verdict") == "fix" and attempt < 2:
                feedback = [f"{x.get('scene')}번 장면: {x.get('problem')} → {x.get('suggestion')}"
                            for x in review.get("issues", [])] or ["검수 지적 사항을 반영해 주세요."]
                last_problems = feedback
                self.log.info("[%s] 검수 지적 반영해 다시 쓰기: %s", item["id"], feedback)
                continue
            # 음성
            clips = [self.voice.synth(sc["say"], work / f"voice_{i:02d}.wav")
                     for i, sc in enumerate(script["scenes"])]
            spans = media.join_clips(clips, float(vcfg.get("gap_seconds", 0.22)), LEAD_SECONDS, TAIL_SECONDS,
                                     work / "voice.wav")
            total = spans[-1][1] + TAIL_SECONDS
            if total > max_sec + 1 and attempt < 2:
                ratio = (max_sec - 3) / total
                target = int(len(S.narration(script)) * ratio)
                feedback = [f"영상이 {total:.0f}초로 길어요. 전체 내레이션을 {target}자 이내로 줄여 주세요."]
                last_problems = feedback
                self.log.info("[%s] 길이 %.1f초, 줄여서 다시 쓰기", item["id"], total)
                continue
            (work / "대본.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
            return script, review, spans, total
        raise PipelineError("대본을 세 번 고쳐도 기준에 못 맞췄어요: " + "; ".join(last_problems))

    def _route(self, item: dict[str, Any]) -> None:
        board = self.board()
        if item.get("needs_review"):
            prev = board.upload_preview(Path(item["video"]), "video/mp4")
            sheet = board.upload_preview(Path(item["contact_sheet"]), "image/png")
            item.update({"preview_link": prev["link"], "preview_id": prev["id"],
                         "sheet_link": sheet["link"], "sheet_file_id": sheet["id"]})
            board.add(item, "대기")
            self.store.update(item, status=AWAITING)
            self.log.info("[%s] 승인함에 올렸어요: %s", item["id"], self.store.data["meta"].get("sheet_url", ""))
        else:
            board.add(item, "승인")
            self.store.update(item, status=APPROVED)

    # ------------------------------------------------------------------ 2. 승인 확인
    def sync_approvals(self) -> dict[str, int]:
        waiting = self.store.by_status(AWAITING)
        if not waiting:
            return {"approved": 0, "rejected": 0}
        rows = self.board().read()
        result = {"approved": 0, "rejected": 0}
        for item in waiting:
            r = rows.get(item["id"])
            if not r:
                continue
            if r["status"] == "승인":
                self.store.update(item, status=APPROVED, approved_at=datetime.now(self.tz).isoformat())
                result["approved"] += 1
            elif r["status"] == "보류":
                self.store.update(item, status=REJECTED, memo=r.get("memo", ""))
                self.mark_topic(item["topic_id"], topics.HOLD,
                                "승인함에서 보류" + (f": {r['memo']}" if r.get("memo") else ""))
                result["rejected"] += 1
        if any(result.values()):
            self.log.info("승인함 확인: 승인 %d, 보류 %d", result["approved"], result["rejected"])
        return result

    # ------------------------------------------------------------------ 3. 예약 게시
    def publish_approved(self) -> list[str]:
        done: list[str] = []
        approved = sorted(self.store.by_status(APPROVED), key=lambda i: i.get("created_at", ""))
        if not approved or self.dry_run:
            return done
        if not gate.read(self.paths.data)["upload"]:
            self.log.info("업로드 권한이 꺼져 있어서 예약 게시는 건너뛰어요(승인된 영상 %d개).", len(approved))
            return done
        sched = self.cfg.get("schedule", {})
        rows = self.board().read()
        for item in approved:
            taken = [datetime.fromisoformat(i["publish_at"]) for i in self.store.by_status(SCHEDULED)
                     if i.get("publish_at")]
            slot = next_slot(datetime.now(self.tz), taken, int(sched.get("publish_every_days", 2)),
                             sched.get("publish_time", "19:00"), sched.get("timezone", "Asia/Seoul"))
            body = youtube.build_body(item["script"], self.cfg, slot)
            try:
                vid = youtube.upload(self.google.youtube, Path(item["video"]), body)
            except Exception as e:
                self.store.update(item, error=f"업로드 실패: {e}")
                self.log.error("[%s] 업로드 실패: %s", item["id"], e)
                if item["id"] in rows:
                    self.board().set(rows[item["id"]]["row"], 메모=f"업로드 실패: {str(e)[:80]}")
                break
            self.store.update(item, status=SCHEDULED, publish_at=slot.isoformat(), youtube_id=vid, error="")
            link = f"https://youtube.com/shorts/{vid}"
            if item["id"] in rows:
                self.board().set(rows[item["id"]]["row"], 상태="예약됨",
                                 **{"게시 예정": slot.strftime("%Y-%m-%d %H:%M"), "유튜브": link})
            self.log.info("[%s] 예약 게시 %s → %s", item["id"], slot.strftime("%m/%d %H:%M"), link)
            done.append(vid)
        return done

    # ------------------------------------------------------------------ 4. 성과 수집
    def collect(self) -> list[dict[str, Any]]:
        published = [i for i in self.store.by_status(SCHEDULED) if i.get("youtube_id")]
        if not published:
            return []
        end = date.today()
        start = end - timedelta(days=90)
        rows = youtube.video_stats(self.google.analytics, start, end)
        by_id = {r.get("video"): r for r in rows}
        out = []
        for it in published:
            r = by_id.get(it["youtube_id"], {})
            stat = {
                "id": it["id"], "youtube_id": it["youtube_id"], "title": it["script"]["title"],
                "pillar": it.get("pillar"), "format": it.get("format"),
                "publish_at": it.get("publish_at", "")[:16].replace("T", " "),
                "views": int(r.get("views", 0) or 0),
                "avg_view_pct": round(float(r.get("averageViewPercentage", 0) or 0), 1),
                "avg_view_sec": int(r.get("averageViewDuration", 0) or 0),
                "subs": int(r.get("subscribersGained", 0) or 0),
                "likes": int(r.get("likes", 0) or 0),
                "shares": int(r.get("shares", 0) or 0),
                "comments": int(r.get("comments", 0) or 0),
            }
            self.store.update(it, stats=stat, stats_at=end.isoformat())
            out.append(stat)
        # 기둥별 점수(평균 조회수 상대값)
        by_pillar: dict[str, list[int]] = {}
        for s in out:
            by_pillar.setdefault(s["pillar"], []).append(s["views"])
        avg = {p: sum(v) / len(v) for p, v in by_pillar.items() if v}
        top = max(avg.values(), default=0) or 1
        self.store.data["meta"]["pillar_scores"] = {p: round(v / top, 3) for p, v in avg.items()}
        self.store.save()
        (self.paths.data / "stats.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        header = ["영상번호", "제목", "기둥", "형식", "게시", "조회수", "평균 시청 비율(%)", "평균 시청(초)",
                  "구독 증가", "좋아요", "공유", "댓글"]
        table = [header] + [[s["id"], s["title"], s["pillar"], s["format"], s["publish_at"], s["views"],
                             s["avg_view_pct"], s["avg_view_sec"], s["subs"], s["likes"], s["shares"],
                             s["comments"]] for s in sorted(out, key=lambda x: x["publish_at"], reverse=True)]
        self.board().write_stats(table)
        self.log.info("성과 수집: 영상 %d개", len(out))
        return out

    def performance_text(self) -> str:
        stats = [i["stats"] for i in self.store.by_status(SCHEDULED) if i.get("stats")]
        if not stats:
            return "아직 게시된 영상의 성과 자료가 없어요."
        lines = [f"- {s['title']} ({s['pillar']}/{s['format']}): 조회 {s['views']}, "
                 f"평균 시청 {s['avg_view_pct']}%, 구독 +{s['subs']}, 공유 {s['shares']}"
                 for s in sorted(stats, key=lambda x: x["views"], reverse=True)[:20]]
        return "\n".join(lines)

    # ------------------------------------------------------------------ 실행 묶음
    def daily(self) -> None:
        self.log.info("===== 매일 실행 시작 =====")
        for name, step in (("승인함 올리기", self.route_rendered), ("승인 확인", self.sync_approvals),
                           ("예약 게시", self.publish_approved), ("성과 수집", self.collect)):
            try:
                step()
            except Exception as e:
                self.log.error("%s 실패: %s", name, e)
        sched = self.cfg.get("schedule", {})
        made = 0
        want = int(sched.get("max_new_per_run", 1))
        if want > 0 and not gate.read(self.paths.data)["produce"]:
            self.log.info("제작 권한이 꺼져 있어서 새 영상은 만들지 않아요.")
            want = 0
        while self.store.ready_count() < int(sched.get("keep_ready", 3)) and made < want:
            item = self.produce_one()
            made += 1
            if item is None:
                break
        try:
            self.publish_approved()
        except Exception as e:
            self.log.error("예약 게시 실패: %s", e)
        self.log.info("===== 매일 실행 끝 =====")

    def hourly(self) -> None:
        try:
            self.route_rendered()
            self.sync_approvals()
            if self.store.by_status(APPROVED):
                self.publish_approved()
        except Exception as e:
            self.log.error("승인 확인 실패: %s", e)

    def weekly(self) -> None:
        self.log.info("===== 주간 실행 시작 =====")
        try:
            self.collect()
        except Exception as e:
            self.log.error("성과 수집 실패: %s", e)
        if not gate.read(self.paths.data)["produce"]:
            # 방향을 정하기 전에는 주제를 혼자 늘리지 않는다. 조사와 보고는 스튜디오에서 한다.
            self.log.info("제작 권한이 꺼져 있어서 주간 리포트와 새 주제 제안은 건너뛰어요.")
            self.log.info("===== 주간 실행 끝 =====")
            return
        perf = self.performance_text()
        try:
            report = self.brain.weekly_report(perf)
            self.board().add_report(date.today().isoformat(), report)
            (self.paths.data / f"report_{date.today():%Y%m%d}.md").write_text(report, encoding="utf-8")
        except Exception as e:
            self.log.error("주간 리포트 실패: %s", e)
        try:
            waiting = [t for t in topics.load(self.paths.topics)
                       if t.status == topics.WAITING and t.kind != topics.EXPERT]
            if len(waiting) < 10:
                existing = [t.title for t in topics.load(self.paths.topics)]
                added = topics.append(self.paths.topics, self.brain.suggest_topics(perf, existing))
                self.log.info("새 주제 %d개를 주제표에 넣었어요.", len(added))
        except Exception as e:
            self.log.error("주제 제안 실패: %s", e)
        self.log.info("===== 주간 실행 끝 =====")

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for i in self.store.items:
            counts[i.get("status", "?")] = counts.get(i.get("status", "?"), 0) + 1
        upcoming = sorted((i for i in self.store.by_status(SCHEDULED)
                           if i.get("publish_at") and datetime.fromisoformat(i["publish_at"]) > datetime.now(self.tz)),
                          key=lambda i: i["publish_at"])
        fails = [i for i in self.store.by_status(FAILED)][-3:]
        return {
            "counts": counts,
            "upcoming": [(i["publish_at"][:16].replace("T", " "), i["script"]["title"]) for i in upcoming],
            "sheet_url": self.store.data["meta"].get("sheet_url", ""),
            "recent_errors": [(i["id"], i.get("error", "")) for i in fails],
        }
