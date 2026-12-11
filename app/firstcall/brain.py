"""Claude API로 조사·대본 작성·검수·주제 제안·주간 리포트를 한다.

requests 로 Messages API를 직접 호출한다(별도 SDK 불필요).
"""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable

import requests

from . import log
from . import profile as profmod
from .script import REVIEW_SCHEMA, SCRIPT_SCHEMA, script_schema

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
WEB_SEARCH_TOOL = "web_search_20250305"
# 0.6.4: 대표님이 회의방에 붙인 링크(기사·블로그·영상 설명)를 Claude 가 직접 열어 읽는 도구.
# 대화에 나온 주소만 열 수 있다(공식 문서: 시스템 지시에만 있는 주소는 못 연다).
WEB_FETCH_TOOL = "web_fetch_20250910"
DEFAULT_MODEL = "claude-sonnet-5-5"
# 0.6.4: 같은 앞부분(지시문·지난 대화)을 다시 보낼 때 값을 10분의 1 아래로 내는 '캐시' 표시(5분 동안 유지)
CACHE = {"type": "ephemeral"}
TOOL_ROUNDS = 8           # 0.6.4: 한 번 답할 때 프로그램 자료를 찾아보는 횟수 한도(회의방)
# 답 길이 한도(max_tokens)에는 답을 쓰기 전의 '생각'도 들어간다.
# 2026-12-01에 실제로 재 보니 Sonnet 5.5가 보고서 한 편을 쓰면서 생각에만 15,000~19,000 토큰을 썼고,
# 한도 16,000과 20,000에서 두 번 다 본문을 쓰기 전에 잘렸다. 그래서 한도는 공식 문서가 권하는 64,000으로 잡는다.
# 한도는 상한일 뿐이고, 돈은 실제로 쓴 만큼만 든다.
MAX_TOKENS = 64000
CONNECT_TIMEOUT = 20      # 초: 서버에 닿기까지 기다리는 시간
READ_TIMEOUT = 600        # 초: 답을 기다리는 시간. 서버도 10분 안에 답을 시작하지 못하면 끊는다
SLOW_SECONDS = 150        # 이보다 오래 기다린 끝에 실패한 요청은 같은 요청을 되풀이하지 않는다
RETRY_STATUS = (429, 500, 502, 503, 504, 529)
# 생각 없이 바로 답하게 하는 설정(Sonnet 5.5는 thinking 끄기(disabled)를 받지 않는다)
NO_THINKING = {"type": "between_tools"}


class BrainError(RuntimeError):
    pass


class Brain:
    def __init__(
        self,
        api_key: str,
        cfg: dict[str, Any],
        usage_log: Path | None = None,
        post: Callable[..., requests.Response] | None = None,
    ):
        if not api_key:
            raise BrainError("Claude API 키가 없어요. connect.bat 으로 키를 넣어 주세요.")
        self.api_key = api_key
        self.cfg = cfg
        self.brain_cfg = cfg.get("brain", {})
        self.profile = profmod.of(cfg)       # 묶음의 틀(채널 성격에 따라 달라지는 지시문)
        self.usage_log = usage_log
        self._post = post or requests.post

    # ------------------------------------------------------------------ 공통 호출
    def _call(
        self,
        model: str,
        system: str | list[dict[str, Any]],
        user: str | list[dict[str, Any]],
        *,
        max_tokens: int = MAX_TOKENS,
        tools: list[dict] | None = None,
        schema: dict | None = None,
        effort: str | None = None,
        thinking: dict | None = None,
        retries: int = 4,
        messages: list[dict[str, Any]] | None = None,
        tool_choice: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages or [{"role": "user", "content": user}],
        }
        if tools:
            body["tools"] = tools
            if tool_choice:
                body["tool_choice"] = tool_choice
        output_config: dict[str, Any] = {}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        if effort:
            output_config["effort"] = effort
        if output_config:
            body["output_config"] = output_config
        if thinking:
            body["thinking"] = thinking
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }
        delay = 5.0
        last_err = ""
        attempt = 0
        while True:
            started = time.monotonic()
            slow = False
            try:
                resp = self._post(API_URL, headers=headers, json=body, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
            except requests.RequestException as e:  # 네트워크 오류
                last_err = str(e) or type(e).__name__
                slow = isinstance(e, requests.exceptions.ReadTimeout) or time.monotonic() - started > SLOW_SECONDS
            else:
                if resp.status_code == 200:
                    data = resp.json()
                    self._record_usage(model, data.get("usage", {}))
                    if data.get("stop_reason") == "max_tokens" and body["max_tokens"] < MAX_TOKENS:
                        body["max_tokens"] = MAX_TOKENS       # 작게 잡은 한도에서 잘렸으면 넉넉한 한도로 한 번만 더
                        log.get().warning("답이 잘려서 한도를 %d로 늘려 다시 물어봐요.", body["max_tokens"])
                        continue
                    return data
                last_err = f"HTTP {resp.status_code}: {resp.text[:300]}"
                # 생각 설정이나 effort를 이 모델이 받지 않으면 그 설정을 빼고 한 번 더 시도한다
                if resp.status_code == 400 and ("thinking" in body or "effort" in output_config):
                    text = resp.text.lower()
                    changed = False
                    if "thinking" in body and "thinking" in text:
                        body.pop("thinking")
                        changed = True
                    if "effort" in output_config and "effort" in text:
                        output_config.pop("effort")
                        if output_config:
                            body["output_config"] = output_config
                        else:
                            body.pop("output_config", None)
                        changed = True
                    if changed:
                        log.get().warning("모델이 일부 설정을 받지 않아 빼고 다시 물어봐요: %s", last_err)
                        continue
                if resp.status_code not in RETRY_STATUS:
                    break
                slow = time.monotonic() - started > SLOW_SECONDS
            if slow:
                # 몇 분을 기다린 끝에 끊긴 요청은 다시 해도 같은 자리에서 끊기기 쉽고, 그때마다 시간과 돈이 든다
                waited = int(time.monotonic() - started)
                raise BrainError(f"Claude가 답하는 데 너무 오래 걸려서 멈췄어요({waited}초 기다림): {last_err}")
            if attempt >= retries:
                break
            attempt += 1
            log.get().warning("Claude API 재시도 %d: %s", attempt, last_err)
            time.sleep(delay)
            delay *= 2
        raise BrainError(f"Claude API 호출 실패: {last_err}")

    def _effort(self, job: str, default: str) -> str:
        return str(self.brain_cfg.get(f"effort_{job}", default))

    def _record_usage(self, model: str, usage: dict[str, Any]) -> None:
        if not self.usage_log:
            return
        self.usage_log.parent.mkdir(parents=True, exist_ok=True)
        row = {"date": date.today().isoformat(), "model": model, **usage}
        with open(self.usage_log, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    @staticmethod
    def _text(data: dict[str, Any]) -> str:
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")

    @staticmethod
    def _json(data: dict[str, Any]) -> dict[str, Any]:
        if data.get("stop_reason") == "refusal":
            raise BrainError("Claude가 이 요청에 답하지 않았어요(refusal).")
        if data.get("stop_reason") == "max_tokens":
            raise BrainError("답이 길어서 잘렸어요(max_tokens).")
        text = Brain._text(data).strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise BrainError(f"JSON 해석 실패: {e}: {text[:200]}") from e

    @staticmethod
    def _citations(data: dict[str, Any]) -> list[dict[str, str]]:
        seen: dict[str, dict[str, str]] = {}
        for b in data.get("content", []):
            for c in b.get("citations") or []:
                url = c.get("url")
                if url and url not in seen:
                    seen[url] = {"url": url, "title": c.get("title", "")}
            # 0.6.4: 링크를 직접 열어 읽은 것(web_fetch)도 출처로 남긴다
            if b.get("type") == "web_fetch_tool_result":
                res = b.get("content") if isinstance(b.get("content"), dict) else {}
                url = str(res.get("url") or "")
                doc = res.get("content") if isinstance(res.get("content"), dict) else {}
                if url and url not in seen and res.get("type") == "web_fetch_result":
                    seen[url] = {"url": url, "title": str(doc.get("title") or "")}
        return list(seen.values())

    @staticmethod
    def _cache_tail(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """0.6.4: 마지막 대표님 말 바로 앞의 Claude 말 끝에 캐시 표시를 단다.
        다음 번에 같은 앞부분(지난 대화)을 보낼 때 그만큼 싸고 빠르게 읽는다(값은 보통 입력의 5%)."""
        msgs = [dict(m) for m in messages]
        for i in range(len(msgs) - 2, -1, -1):
            if msgs[i].get("role") != "assistant":
                continue
            c = msgs[i].get("content")
            blocks = [{"type": "text", "text": c}] if isinstance(c, str) else [dict(b) for b in (c or [])]
            if blocks and blocks[-1].get("type") == "text" and str(blocks[-1].get("text") or "").strip():
                blocks[-1]["cache_control"] = CACHE
                msgs[i] = {**msgs[i], "content": blocks}
            break
        return msgs

    @staticmethod
    def _system_blocks(system: str | list[dict[str, Any]], cache: bool) -> str | list[dict[str, Any]]:
        """지시문. cache 면 끝에 캐시 표시를 단다(이미 블록으로 받았으면 그 표시를 그대로 둔다)."""
        if isinstance(system, list):
            return [dict(b) for b in system]
        if not cache:
            return system
        return [{"type": "text", "text": system, "cache_control": CACHE}]

    # ------------------------------------------------------------------ 공통 지침
    def channel_brief(self) -> str:
        ch = self.cfg.get("channel", {})
        brief = (
            f"채널 이름: {ch.get('name')} ({ch.get('tagline')})\n"
            + self.profile["host_line"].format(host_name=ch.get("host_name")) + "\n"
            f"시청자: {ch.get('audience')}\n"
            + self.profile["goal_line"]
        )
        extra = str(ch.get("brief_extra") or "").strip()   # 스튜디오에서 확정한 방향
        return brief + ("\n\n대표님과 회의로 확정한 채널 방향(꼭 따를 것):\n" + extra if extra else "")

    # ------------------------------------------------------------------ 스튜디오용 공통 호출
    def _search_tool(self, max_uses: int) -> dict[str, Any]:
        return {
            "type": WEB_SEARCH_TOOL,
            "name": "web_search",
            "max_uses": int(max_uses),
            "user_location": {"type": "approximate", "country": "KR", "timezone": "Asia/Seoul"},
        }

    def think_model(self) -> str:
        """판단이 필요한 일(보고서 쓰기, 회의, 방향서 정리, 주제 추천)에 쓰는 모델.

        스튜디오 설정에서 고른 값이 brain.model_think 로 들어온다. 없으면 대본 쓰는 모델을 그대로 쓴다.
        """
        return str(self.brain_cfg.get("model_think") or self.base_model())

    def base_model(self) -> str:
        return str(self.brain_cfg.get("model_write") or DEFAULT_MODEL)

    def _with_fallback(self, run: Callable[[str], Any], model: str | None, think: bool,
                       info: dict[str, Any] | None) -> Any:
        """think=True 면 생각 모델로 묻고, 그 모델로 답을 받지 못하면 기본 모델로 한 번 더 묻는다.

        실제로 쓴 모델과 대신 쓴 까닭을 info 에 적어 준다(화면에 알리려고).
        """
        base = self.base_model()
        first = model or (self.think_model() if think else base)
        why = ""
        try:
            out, used = run(first), first
        except BrainError as e:
            if not think or first == base:
                raise
            why = str(e)
            log.get().warning("%s 로는 답을 받지 못해서 %s 로 다시 물어봐요: %s", first, base, why)
            out, used = run(base), base
        if info is not None:
            info.update(model=used, wanted=first, fallback=why)
        return out

    def _fetch_tool(self, max_uses: int) -> dict[str, Any]:
        return {"type": WEB_FETCH_TOOL, "name": "web_fetch", "max_uses": int(max_uses),
                "citations": {"enabled": True}, "max_content_tokens": 40000}

    def ask_text(self, system: str | list[dict[str, Any]], messages: list[dict[str, Any]], *,
                 max_tokens: int = MAX_TOKENS, effort: str = "medium", search_uses: int = 0,
                 model: str | None = None, think: bool = False, info: dict[str, Any] | None = None,
                 fetch_uses: int = 0, tools_extra: list[dict[str, Any]] | None = None,
                 on_tool: Callable[[str, dict[str, Any]], str] | None = None,
                 cache: bool = False) -> dict[str, Any]:
        """글로 답을 받는다. search_uses 가 0보다 크면 그 횟수까지 웹 검색을 쓸 수 있다.

        0.6.4(회의방):
        - fetch_uses: 대화에 나온 링크를 직접 열어 읽는 횟수.
        - tools_extra + on_tool: 답하기 전에 프로그램 자료(영상 대본·채널 성적·지난 회의)를 찾아볼 수 있게 한다.
          Claude 가 찾아보겠다고 하면 on_tool(이름, 입력) 으로 받아 글로 돌려주고, 그걸 보고 이어서 답하게 한다.
        - cache: 지시문과 지난 대화 끝에 캐시 표시를 단다(같은 앞부분을 다시 보낼 때 싸고 빠르다).

        돌려주는 값: {"text": 답, "citations": [{"url", "title"}], "cut": 잘렸는지, "looked": 찾아본 것}
        """
        tools: list[dict[str, Any]] = list(tools_extra or []) if on_tool else []
        if search_uses > 0:
            tools.append(self._search_tool(search_uses))
        if fetch_uses > 0:
            tools.append(self._fetch_tool(fetch_uses))
        sys_x = self._system_blocks(system, cache)
        base_msgs = self._cache_tail(messages) if cache else list(messages)

        def run(m: str) -> dict[str, Any]:
            msgs = list(base_msgs)
            looked: list[str] = []

            def call(**kw: Any) -> dict[str, Any]:
                return self._call(m, sys_x, "", max_tokens=max_tokens, tools=tools or None, effort=effort,
                                  messages=msgs, **kw)

            data = call()
            every = list(data.get("content", []))      # 출처를 모을 때 쓰는 모든 블록
            final = list(data.get("content", []))      # 대표님께 보일 글(마지막으로 자료를 본 뒤의 글)
            pauses = rounds = 0
            while True:
                stop = data.get("stop_reason")
                if stop == "pause_turn" and pauses < 4:
                    # 검색이 길어지면 API가 중간에 멈추고(pause_turn) 이어서 하라고 한다
                    pauses += 1
                    msgs = msgs + [{"role": "assistant", "content": data.get("content", [])}]
                    data = call()
                    final += data.get("content", [])
                elif stop == "tool_use" and on_tool:
                    uses = [b for b in data.get("content", []) if b.get("type") == "tool_use"]
                    if not uses:
                        break
                    rounds += 1
                    results = []
                    for u in uses:
                        inp = u.get("input") if isinstance(u.get("input"), dict) else {}
                        try:
                            out, err = str(on_tool(str(u.get("name") or ""), inp)), False
                        except Exception as e:   # 찾지 못한 것도 Claude 에게 그대로 알려서 다른 길을 찾게 한다
                            out, err = f"하지 못했어요: {str(e)[:300] or type(e).__name__}", True
                        looked.append(str(u.get("name") or ""))
                        res = {"type": "tool_result", "tool_use_id": u.get("id"), "content": out[:60000] or "(없음)"}
                        if err:
                            res["is_error"] = True
                        results.append(res)
                    msgs = msgs + [{"role": "assistant", "content": data.get("content", [])},
                                   {"role": "user", "content": results}]
                    # 한도까지 찾아봤으면 더 찾지 말고 지금까지 본 것으로 답하게 한다
                    data = call(tool_choice={"type": "none"}) if rounds >= TOOL_ROUNDS else call()
                    final = list(data.get("content", []))
                else:
                    break
                every += data.get("content", [])
            if data.get("stop_reason") == "refusal":
                raise BrainError("Claude가 이 요청에 답하지 않았어요(refusal).")
            text = self._text({"content": final}).strip()
            if not text:
                raise BrainError("답이 비어 있어요.")
            searched = sum(1 for b in every if b.get("type") == "server_tool_use" and b.get("name") == "web_search")
            fetched = sum(1 for b in every if b.get("type") == "server_tool_use" and b.get("name") == "web_fetch")
            looked += ["web_search"] * searched + ["web_fetch"] * fetched
            return {"text": text, "citations": self._citations({"content": every}),
                    "cut": data.get("stop_reason") == "max_tokens", "looked": looked}

        out = self._with_fallback(run, model, think, info)
        if info is not None:
            info["effort"] = effort
            info["looked"] = list(out.get("looked") or [])
        return out

    def ask_json(self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int = MAX_TOKENS,
                 effort: str = "medium", model: str | None = None,
                 think: bool = False, info: dict[str, Any] | None = None) -> dict[str, Any]:
        """정해진 틀(JSON)로 답을 받는다."""
        def run(m: str) -> dict[str, Any]:
            return self._json(self._call(m, system, user, max_tokens=max_tokens, schema=schema, effort=effort))

        return self._with_fallback(run, model, think, info)

    def ask_json_msgs(self, system: str, messages: list[dict[str, Any]], schema: dict[str, Any], *,
                      max_tokens: int = MAX_TOKENS, effort: str = "medium", model: str | None = None,
                      think: bool = False, info: dict[str, Any] | None = None) -> dict[str, Any]:
        """0.6.3: 대화(사진 포함)를 보고 정해진 틀(JSON)로 답을 받는다(편집실 고치기 대화)."""
        def run(m: str) -> dict[str, Any]:
            return self._json(self._call(m, system, "", max_tokens=max_tokens, schema=schema, effort=effort,
                                         messages=messages))

        return self._with_fallback(run, model, think, info)

    # ------------------------------------------------------------------ 1. 조사
    def research(self, topic: str, pillar: str, kind: str, memos: list[str],
                 request: str = "") -> dict[str, Any]:
        prefer = ", ".join(self.brain_cfg.get("prefer_domains", []))
        system = self.profile["research_system"].format(prefer=prefer)
        memo_text = "\n".join(f"- {m}" for m in memos) if memos else "(없음)"
        user = (
            f"오늘 날짜: {date.today().isoformat()}\n{self.channel_brief()}\n\n"
            f"주제: {topic}\n기둥: {pillar}\n구분: {kind}\n"
            f"{self.profile['memo_label']}:\n{memo_text}\n\n"
            + self.profile["research_ask"]
            + (f"\n\n대표님이 따로 부탁한 것(꼭 반영):\n{request}" if request else "")
        )
        tools = [{
            "type": WEB_SEARCH_TOOL,
            "name": "web_search",
            "max_uses": int(self.brain_cfg.get("web_search_max_uses_plan", 10)),
            "user_location": {"type": "approximate", "country": "KR", "timezone": "Asia/Seoul"},
        }]
        # 0.5.1: 조회수가 나는 각도까지 찾게 한다(대표님 방침: 극단적이고 궁금하게, 사실은 지어내지 않게)
        user += ("\n\n추가로 꼭 찾을 것(출처가 있는 것만):\n"
                 "- 이 주제에서 사람들이 가장 놀라거나 손해 볼까 걱정할 사실·숫자·흔한 오해 3가지 이상\n"
                 "- 같은 주제로 조회수가 잘 나온 영상·글이 무엇으로 통했는지(첫 문장 방식, 구성, 반전 위치). "
                 "문장은 베끼지 말고 방법만\n"
                 "- 첫 3초에 쓸 수 있는 가장 센 사실 한 줄과 그 근거")
        notes = str(self.cfg.get("viral_notes") or "")
        if notes:
            user += "\n\n이 채널의 '잘 터지는 공식' 노트(참고):\n" + notes
        model = self.base_model()
        messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
        effort = self._effort("research", "medium")
        data = self._call(model, system, user, tools=tools, effort=effort, messages=messages)
        blocks = list(data.get("content", []))
        # 검색이 길어지면 API가 중간에 멈추고(pause_turn) 이어서 하라고 한다
        for _ in range(3):
            if data.get("stop_reason") != "pause_turn":
                break
            messages = messages + [{"role": "assistant", "content": data.get("content", [])}]
            data = self._call(model, system, user, tools=tools, effort=effort, messages=messages)
            blocks += data.get("content", [])
        merged = {"content": blocks}
        notes = self._text(merged).strip()
        if not notes:
            raise BrainError("조사 결과가 비어 있어요.")
        return {"notes": notes, "citations": self._citations(merged)}

    # ------------------------------------------------------------------ 2. 대본
    def write_script(
        self,
        topic: str,
        pillar: str,
        fmt: str,
        kind: str,
        research: dict[str, Any],
        recent_titles: list[str],
        feedback: list[str] | None = None,
        previous: dict[str, Any] | None = None,
        shape: str = "short",
    ) -> dict[str, Any]:
        ch = self.cfg.get("channel", {})
        if ch.get("open_chat_url"):
            cta = self.profile["cta_chat"].format(open_chat_name=ch.get("open_chat_name"))
        else:
            cta = self.profile["cta_plain"]
        fmt_rule = {
            "qa": "형식 qa: hook(질문) → point 3~5개(답과 이유) → cta.",
            "checklist": "형식 checklist: hook → item 3~4개(각 item의 show는 짧은 항목 이름, 번호는 프로그램이 붙임) → cta.",
            "myth": "형식 myth: hook → (myth: 흔한 오해 → fact: 사실) 2~3쌍 → cta. myth 장면의 show는 오해 문장, fact 장면의 show는 사실.",
        }[fmt]
        system = (
            self.profile["writer_role"] + "\n"
            f"{self.channel_brief()}\n\n"
            "규칙:\n"
            + self.profile["writer_rules"].format(fmt_rule=fmt_rule, cta=cta, today=date.today().isoformat())
            + "\n\n" + self.natural_rules()
            + self._viral_rules(shape)
        )
        sources_list = "\n".join(
            f"[{i}] {c.get('title','')} - {c['url']}" for i, c in enumerate(research.get("citations", []))
        ) or "(인용된 자료 없음)"
        recent = "\n".join(f"- {t}" for t in recent_titles[-15:]) or "(없음)"
        fb = ("\n\n지난 초안의 문제(꼭 고칠 것):\n" + "\n".join(f"- {x}" for x in feedback)) if feedback else ""
        if previous:   # 고쳐 쓸 때는 지난 초안을 보여 주고, 지적받지 않은 곳은 그대로 두게 한다
            fb += ("\n\n지난 초안(JSON). 위에서 지적한 곳만 고치고 나머지는 되도록 그대로 둬:\n"
                   + json.dumps(previous, ensure_ascii=False))
        user = (
            f"주제: {topic}\n기둥: {pillar}\n구분: {kind}\n형식: {fmt}\n\n"
            f"조사 자료:\n{research.get('notes','')}\n\n인용된 자료 목록:\n{sources_list}\n\n"
            f"최근 올린 영상 제목(겹치지 않게):\n{recent}{fb}"
        )
        data = self._call(self.base_model(), system, user,
                          schema=script_schema(shape), effort=self._effort("write", "high"))
        return self.polish(self._json(data), system, shape)

    def _viral_rules(self, shape: str) -> str:
        """0.5.1: 조회수가 나는 대본 규칙 + 이 채널의 '터지는 공식' 노트 + 롱폼 규칙."""
        text = ("\n\n조회수 규칙(대표님 방침: 극단적이고 궁금하게, 단 사실은 지어내지 않고 영상에서 꼭 답을 준다):\n"
                "- 첫 문장(1~2초)은 손해·반전·충격 숫자·금기처럼 손가락을 멈추게 하는 말로 시작한다. 인사·자기소개 금지.\n"
                "- 첫 장면 끝에 '끝까지 봐야 답이 나오는' 궁금증(열린 고리)을 하나 건다. 마지막 전에 그 답을 준다.\n"
                "- 장면마다 새 정보 하나. 같은 말 되풀이 금지. 중간에 한 번 '그런데'로 반전을 준다.\n"
                "- 숫자·기준·이름처럼 구체적인 말을 쓴다. 두루뭉술한 말 금지.\n"
                "- 제목은 결과·손해·반전을 먼저 말하고 궁금증을 남긴다(낚시·허위 금지).")
        if shape == "long":
            text += ("\n\n가로 롱폼 규칙:\n- 장면 10~32개, 읽으면 3~8분. 30초 안에 '오늘 알려 드릴 것'을 약속한다.\n"
                     "- 8분을 넘길 내용이면 1부로 끊고, 마지막 장면에서 '2부에서 이어집니다'라고 다음 편을 예고한다.\n"
                     "- 2~3분마다 다음에 나올 더 센 내용을 예고해서 이탈을 막는다.\n"
                     "- 장(章)마다 질문 → 답 → 예시 → 정리 순서로 쉽게.")
        notes = str(self.cfg.get("viral_notes") or "")
        if notes:
            text += "\n\n이 채널의 '잘 터지는 공식' 노트(분석 결과, 참고):\n" + notes
        return text

    def natural_rules(self) -> str:
        """사람이 말하듯 쓰는 규칙. 목소리가 감정 태그를 알아들으면(일레븐랩스 v3·v4) 태그 규칙도 붙인다."""
        from . import natural
        from .voices import TAG_MODELS

        v = self.cfg.get("voice", {}) or {}
        tags = v.get("provider") == "elevenlabs" and str(v.get("elevenlabs_model") or "eleven_v4") in TAG_MODELS
        return natural.RULES + ("\n" + natural.TAG_RULE if tags else "")

    def polish(self, script: dict[str, Any], system: str, shape: str = "short") -> dict[str, Any]:
        """다 쓴 대본에서 AI 말투가 걸린 장면만 한 번 더 사람 말처럼 고친다(실패하면 원래 대본)."""
        from . import natural

        hits = natural.check_script(script)
        if not hits:
            return script
        try:
            data = self._call(self.base_model(), system,
                              natural.polish_prompt(script, hits) + "\n\n대본(JSON):\n" + json.dumps(script, ensure_ascii=False),
                              schema=script_schema(shape), effort=self._effort("polish", "low"))
            fixed = self._json(data)
        except Exception:
            return script
        if not isinstance(fixed, dict) or len(fixed.get("scenes") or []) != len(script.get("scenes") or []):
            return script
        return fixed if natural.score(fixed) >= natural.score(script) else script

    # ------------------------------------------------------------------ 2-1. 회의에서 확정한 대본 옮기기(자동 제작)
    def adopt_script(self, title: str, fmt: str, cards: list[str], notes: list[str],
                     research: dict[str, Any], feedback: list[str] | None = None,
                     previous: dict[str, Any] | None = None, shape: str = "short") -> dict[str, Any]:
        """대표님이 회의에서 확정한 카드 글을 영상 대본 틀(JSON)에 그대로 옮긴다. 새로 쓰지 않는다.

        0.6.3: 가로 롱폼(shape='long')은 장면 8~60개·장면 말 SAY_MAX_LONG 자까지(예전엔 쇼츠 틀로만 옮겨서 긴 대본이 안 맞았다)."""
        from .script import HOOK_MAX, SAY_MAX, SAY_MAX_LONG, SHOW_MAX, TITLE_MAX, script_schema

        long = shape == "long"
        say_max = SAY_MAX_LONG if long else SAY_MAX
        scenes_rule = (f"- 장면은 8~60개. 카드 한 장을 한 장면으로 옮긴다. 카드가 60장보다 많으면 이어지는 짧은 카드를 "
                       f"한 장면으로 합친다(합친 say 는 {say_max}자 이내). "
                       if long else
                       f"- 장면은 4~10개. 카드가 10장보다 많으면 이어지는 짧은 카드를 한 장면으로 합친다(합친 say 는 {SAY_MAX}자 이내). ")

        system = (
            self.profile["writer_role"] + "\n" + f"{self.channel_brief()}\n\n"
            "지금 할 일: 대표님이 회의에서 확정한 카드 대본을 영상 대본 틀(JSON)로 옮긴다. 새로 쓰는 일이 아니다.\n"
            "규칙:\n"
            f"- say 에는 카드 글을 순서대로 넣는다. 글자를 더하거나 빼거나 바꾸지 않는다. "
            "다만 ▮▯ 같은 화면용 기호는 읽지 않으니 say 에서 빼고 show 에만 쓴다.\n"
            + scenes_rule
            + f"카드 한 장이 {say_max}자를 넘으면 문장이 끝나는 곳에서 두 장면으로 나눈다. 카드를 빼거나 줄이지 않는다.\n"
            "- 첫 장면 kind 는 hook, 마지막 장면 kind 는 cta, 나머지는 형식에 맞게 point/item/myth/fact.\n"
            f"- show 는 그 장면의 핵심을 {SHOW_MAX}자 이내로 줄인 화면 문구. 카드 글에 있는 말로 만들고, 강조할 단어 하나만 *단어*로 감싼다.\n"
            f"- hook 은 첫 카드에서 뽑은 {HOOK_MAX}자 이내 첫 화면 문구.\n"
            f"- title 은 회의에서 정한 제목. {TITLE_MAX}자를 넘으면 뜻을 지키며 줄인다.\n"
            "- sources 에는 아래 '인용된 자료 목록'에서 대본의 숫자·사건·제도를 뒷받침하는 것만 넣고, 그 장면 source 에 번호를 적는다. "
            "근거가 없는 장면은 -1. 목록에 없는 주소를 만들지 않는다.\n"
            "- risk: low=생활 이야기·일반 상식, medium=숫자·사건·공공기관 건강 정보가 들어감, "
            "high=틀리면 시청자가 손해를 보거나 광고 규정에 걸릴 수 있는 내용.\n"
            f"- as_of 는 {date.today().isoformat()}.\n"
            "- description 은 대본에 있는 사실만으로 3~5줄. hashtags 는 회의에서 정했으면 그대로, 아니면 3~5개(#포함). "
            "제목·설명·해시태그에 효능·질병·살 빠짐·수입 단어를 쓰지 않는다.\n"
            "- 회의에서 정한 것(아래)을 지킨다."
        )
        sources_list = "\n".join(
            f"[{i}] {c.get('title','')} - {c['url']}" for i, c in enumerate(research.get("citations", []))
        ) or "(인용된 자료 없음)"
        fb = ("\n\n지난번에 옮긴 결과의 문제(꼭 고칠 것):\n" + "\n".join(f"- {x}" for x in feedback)) if feedback else ""
        if previous:
            fb += "\n\n지난번 결과(JSON):\n" + json.dumps(previous, ensure_ascii=False)
        user = (
            f"제목: {title}\n형식: {fmt}\n\n[확정한 카드 대본]\n"
            + "\n".join(f"{i + 1}. {c}" for i, c in enumerate(cards))
            + "\n\n[회의에서 정한 것]\n" + ("\n".join(f"- {n}" for n in notes) or "(없음)")
            + f"\n\n조사 자료:\n{research.get('notes','')}\n\n인용된 자료 목록:\n{sources_list}{fb}"
        )
        schema = SCRIPT_SCHEMA
        if long:
            import copy

            schema = copy.deepcopy(script_schema("long"))
            schema["properties"]["scenes"]["description"] = (
                "장면 8~60개. 카드 한 장이 한 장면(카드가 60장보다 많으면 이어지는 짧은 카드를 합친다). "
                "첫 장면은 hook, 마지막 장면은 cta")
        data = self._call(self.base_model(), system, user, schema=schema, effort=self._effort("adopt", "medium"))
        return self._json(data)

    # ------------------------------------------------------------------ 3. 검수
    def review_script(self, script: dict[str, Any], research: dict[str, Any]) -> dict[str, Any]:
        system = self.profile["review_system"]
        user = (
            f"오늘 날짜: {date.today().isoformat()}\n\n조사 자료:\n{research.get('notes','')}\n\n"
            f"대본(JSON):\n{json.dumps(script, ensure_ascii=False, indent=1)}"
        )
        data = self._call(self.brain_cfg.get("model_review", DEFAULT_MODEL), system, user,
                          schema=REVIEW_SCHEMA, effort=self._effort("review", "medium"))
        return self._json(data)

    # ------------------------------------------------------------------ 3-1. 화면 검수
    def direct(self, script: dict[str, Any], shape: str, style: str, max_images: int, has_images: bool,
               feedback: str = "", previous: dict[str, Any] | None = None, notes: str = "",
               web: bool = False) -> dict[str, Any]:
        """연출 감독: 장면마다 그림·모션그래픽·화면 글자·소리와 썸네일 후보를 정한다(0.5.1). web: 엔진 3 채널."""
        from . import director as D

        viral = str(self.cfg.get("viral_notes") or "")
        thumb = self.cfg.get("thumb") if isinstance(self.cfg.get("thumb"), dict) else None   # 0.7.1: 채널 썸네일 디자인·규칙
        system = D.system(self.channel_brief(), shape, style, max_images, has_images, viral, web=web, thumb=thumb)
        user = D.user_text(script, shape, feedback, previous)
        if notes:       # 회의에서 이 영상에 대해 정한 것(썸네일 문구, 넣지 않을 것 등)
            # 0.7.1: 예전에는 이 notes 를 '잘 터지는 공식'으로 덮어써서 회의에서 정한 것이 빠지고 공식이 두 번 들어갔다
            user += "\n\n회의에서 정한 것(꼭 지킬 것):\n" + notes
        return self.ask_json(system, user, D.schema(web), effort=self._effort("direct", "medium"))

    def visual_check(self, contact_sheet: Path) -> dict[str, Any]:
        """장면 그림을 보고 글자 잘림·겹침·오타를 찾는다(사람 눈 대신)."""
        import base64

        schema = {
            "type": "object",
            "properties": {
                "ok": {"type": "boolean"},
                "problems": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["ok", "problems"],
            "additionalProperties": False,
        }
        data_b64 = base64.b64encode(contact_sheet.read_bytes()).decode("ascii")
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data_b64}},
            {"type": "text", "text": (
                "세로 쇼츠 영상의 장면별 화면이다(왼쪽 위부터 순서대로). "
                "글자가 잘리거나 화면 밖으로 나간 곳, 글자끼리 겹친 곳, 맞춤법 오류, 읽기 어려운 곳이 있으면 적어라. "
                "디자인 취향은 평가하지 말고 문제만 적는다. 문제가 없으면 ok=true."
            )},
        ]
        data = self._call(self.brain_cfg.get("model_review", DEFAULT_MODEL),
                          "너는 영상 화면 검수 담당이다.", content, schema=schema,
                          effort="low", thinking=NO_THINKING)
        return self._json(data)

    # ------------------------------------------------------------------ 4. 주제 제안
    def suggest_topics(self, performance: str, existing: list[str], n: int = 10) -> list[dict[str, Any]]:
        schema = {
            "type": "object",
            "properties": {
                "topics": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "pillar": {"type": "string", "enum": list(self.profile["pillars"])},
                            "kind": {"type": "string", "enum": ["자체", "감수", "전문가"]},
                            "format": {"type": "string", "enum": ["qa", "checklist", "myth"]},
                            "priority": {"type": "integer"},
                            "memo": {"type": "string"},
                        },
                        "required": ["title", "pillar", "kind", "format", "priority", "memo"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["topics"],
            "additionalProperties": False,
        }
        system = self.profile["plan_system"]
        user = (
            f"오늘 날짜: {date.today().isoformat()}\n{self.channel_brief()}\n\n"
            f"최근 성과 요약:\n{performance}\n\n기존 주제:\n" + "\n".join(f"- {t}" for t in existing)
            + f"\n\n새 주제 {n}개를 제안해 줘."
        )
        data = self._call(self.base_model(), system, user,
                          schema=schema, effort=self._effort("plan", "medium"))
        return self._json(data).get("topics", [])

    # ------------------------------------------------------------------ 5. 주간 리포트
    def weekly_report(self, performance: str) -> str:
        system = (
            "너는 유튜브 채널 운영 분석가다. 숫자를 근거로 짧고 구체적으로 쓴다. "
            "추측은 추측이라고 밝힌다. 한국어 해요체."
        )
        user = (
            f"{self.channel_brief()}\n\n지난 기간 성과:\n{performance}\n\n"
            "다음 형식으로 10줄 이내로 써 줘.\n"
            "1) 잘된 영상과 이유(추정) 2) 안 된 영상과 이유(추정) 3) 다음 주에 바꿀 것 2~3개"
        )
        data = self._call(self.brain_cfg.get("model_review", DEFAULT_MODEL), system, user,
                          effort=self._effort("plan", "medium"))
        if data.get("stop_reason") == "max_tokens":
            raise BrainError("주간 리포트가 길어서 잘렸어요(max_tokens).")
        return self._text(data).strip()
