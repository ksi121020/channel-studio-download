"""말과 자막을 맞추는 시간표.

- 목소리를 만들 때 일레븐랩스가 글자마다 소리 난 시각을 주면(voice_XX.words.json) 그 시각을 그대로 쓴다.
- 없으면(윈도우 음성·타입캐스트) 그 장면 소리에서 말소리가 나는 구간만 골라 글자 수대로 나눈다.
  쉬는 곳에는 낱말을 놓지 않으니, 예전처럼 장면 길이를 글자 수로만 나눌 때보다 덜 어긋난다.
"""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any

import numpy as np

SR = 44100
_KEEP = re.compile(r"[0-9A-Za-z가-힣]")


def _norm(text: str) -> tuple[str, list[int]]:
    """글자·숫자만 남긴 문자열과, 그 글자가 원래 몇 번째였는지."""
    out, idx = [], []
    for i, ch in enumerate(text):
        if _KEEP.match(ch):
            out.append(ch.lower())
            idx.append(i)
    return "".join(out), idx


def load_align(path: Path) -> dict[str, Any] | None:
    """voice_XX.words.json: {"chars": [...], "t": [...], "e": [...]} (그 장면 소리 파일 기준 초)."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("chars") and len(d["chars"]) == len(d.get("t") or []):
            return d
    except (OSError, ValueError):
        pass
    return None


def voiced(wav: Path, win: float = 0.02) -> list[tuple[float, float]] | None:
    """소리 파일에서 말소리가 나는 구간들(초). 읽지 못하면 None."""
    try:
        from .. import media
        x = media.read_wav(Path(wav)).astype(np.float64)
    except Exception:
        return None
    n = int(win * SR)
    if len(x) < n * 5:
        return None
    k = len(x) // n
    lv = 20 * np.log10(np.maximum(np.sqrt(np.mean(x[:k * n].reshape(k, n) ** 2, axis=1)), 0.5) / 32768.0)
    floor, peak = float(np.percentile(lv, 10)), float(lv.max())
    on = lv > max(floor + 8.0, peak - 38.0)
    segs: list[tuple[float, float]] = []
    i = 0
    while i < k:
        if on[i]:
            j = i
            while j < k and on[j]:
                j += 1
            segs.append((i * win, j * win))
            i = j
        else:
            i += 1
    # 0.12초보다 짧은 쉼은 말이 이어지는 것으로 본다
    merged: list[tuple[float, float]] = []
    for a, b in segs:
        if merged and a - merged[-1][1] < 0.12:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return merged or None


def _spread(n_chars: int, start: float, end: float, segs: list[tuple[float, float]] | None) -> list[float]:
    """글자 n 개의 시작 시각을 말소리 구간에만 고르게 놓는다."""
    if n_chars <= 0:
        return []
    if not segs:
        step = (end - start) / max(1, n_chars)
        return [start + i * step for i in range(n_chars)]
    total = sum(b - a for a, b in segs)
    out = []
    for i in range(n_chars):
        want = total * i / n_chars
        acc = 0.0
        for a, b in segs:
            if acc + (b - a) >= want:
                out.append(start + a + (want - acc))
                break
            acc += b - a
        else:
            out.append(start + segs[-1][1])
    return out


def word_times(say: str, scene_start: float, scene_end: float, align: dict[str, Any] | None,
               wav: Path | None = None) -> tuple[list[tuple[str, float]], bool]:
    """자막에 쓸 낱말(띄어쓰기 단위)과 그 낱말을 말하기 시작한 전체 영상 기준 시각. (낱말들, 정확한 시각인지)."""
    words = [w for w in str(say or "").replace("\n", " ").split(" ") if w.strip()]
    if not words:
        return [], False
    text = " ".join(words)
    starts: list[int] = []
    pos = 0
    for w in words:
        starts.append(pos)
        pos += len(w) + 1
    if align:
        spoken = "".join(align["chars"])
        a_norm, a_idx = _norm(spoken)
        c_norm, c_idx = _norm(text)
        times = [float(x) for x in align["t"]]
        if a_norm and c_norm:
            sm = difflib.SequenceMatcher(None, c_norm, a_norm, autojunk=False)
            mp: dict[int, int] = {}
            for blk in sm.get_matching_blocks():
                for k in range(blk.size):
                    mp[blk.a + k] = blk.b + k
            # 자막 글자 → 말한 글자 위치(못 맞춘 글자는 앞뒤 맞춘 글자 사이에서 비율로)
            c_time: list[float | None] = []
            for ci in range(len(c_norm)):
                ai = mp.get(ci)
                c_time.append(times[a_idx[ai]] if ai is not None and a_idx[ai] < len(times) else None)
            known = [(i, t) for i, t in enumerate(c_time) if t is not None]
            if len(known) >= max(2, len(c_norm) // 5):
                for i in range(len(c_time)):
                    if c_time[i] is None:
                        prev = max((k for k in known if k[0] < i), default=None, key=lambda k: k[0])
                        nxt = min((k for k in known if k[0] > i), default=None, key=lambda k: k[0])
                        if prev and nxt:
                            c_time[i] = prev[1] + (nxt[1] - prev[1]) * (i - prev[0]) / (nxt[0] - prev[0])
                        else:
                            c_time[i] = (prev or nxt)[1]
                # 낱말의 첫 글자 시각
                first_norm: list[int] = []
                for s, w in zip(starts, words):
                    hit = next((k for k, orig in enumerate(c_idx) if orig >= s), len(c_idx) - 1)
                    first_norm.append(max(0, min(len(c_time) - 1, hit)))
                out = []
                last = scene_start
                for w, k in zip(words, first_norm):
                    t = scene_start + float(c_time[k] or 0.0)
                    t = max(last, min(scene_end - 0.05, t))
                    out.append((w, t))
                    last = t
                return out, True
    # 시각 정보가 없으면 말소리 구간에 글자 수대로
    segs = voiced(wav) if wav else None
    span = max(0.3, scene_end - scene_start)
    if segs:
        segs = [(a, min(b, span)) for a, b in segs if a < span]
    char_t = _spread(len(text), scene_start, scene_end, segs)
    return [(w, char_t[min(s, len(char_t) - 1)]) for w, s in zip(words, starts)], False


# ---------------------------------------------------------------------- 자막 덩어리(0.6.3)
# 2026-12-07 대표님: "자막이 한 화면에 다 안 들어가면 다음 화면에 잘려서 들어가는 문제" — 예전에는 글자 수가 차면 아무 데서나
# 잘라 '…기사님만 잡을 / 수 있어요'처럼 말 중간에서 넘어갔다. 이제는 한 문장을 한 화면(두 줄까지)에 담고, 그래도 긴 문장만
# 쉼표·'~고·~는데·~면' 같은 말이 끊기는 자리에서 고르게 나눈다. '잡을 / 수', '할 / 때'처럼 말 중간에서는 자르지 않는다.
_END_CH = ".?!…"
_CLOSERS = "\"'”’」』)]>"
# 이 낱말 뒤에서 끊으면 자연스럽다(연결 어미·쉼)
_GOOD_TAIL = ("고", "며", "면서", "는데", "은데", "인데", "지만", "면", "으면", "니까", "으니까", "서", "아서", "어서", "해서",
              "도록", "려고", "다가", "거나", "든지", "는지", "은지", "인지", "죠", "요", "고요", "는요", "데요")
# 이 낱말 앞에서는 끊지 않는다(앞말에 붙어서 읽히는 말: 의존 명사·보조 용언)
_STUCK_HEAD = {"수", "것", "거", "게", "때", "줄", "데", "뿐", "만큼", "듯", "듯이", "적", "리", "터", "중", "채", "대로", "척",
               "체", "법", "만", "건", "걸", "번", "개", "명", "원", "분", "초", "살", "배", "곳", "쪽", "있어요", "없어요",
               "있는", "없는", "있다", "없다", "있죠", "없죠", "같은", "같아요", "보세요", "드릴게요", "드려요", "주세요", "줘요",
               "싶어요", "봐요", "해요", "돼요", "된", "될", "된다"}
_NUM = re.compile(r"^[0-9][0-9.,~%]*$")
# 이 낱말 뒤에서는 끊지 않는다(뒷말을 꾸미는 말: 수 관형사·지시 관형사·'내/저희' 같은 말) — '두 / 배', '이 / 그림', '저희 / 사무실'
_STUCK_TAIL = {"한", "두", "세", "네", "석", "넉", "다섯", "여섯", "일곱", "여덟", "아홉", "열", "스무", "몇", "한두", "두세", "서너",
               "여러", "이", "그", "저", "이런", "그런", "저런", "어떤", "무슨", "웬", "내", "제", "우리", "저희", "옆", "각", "모든",
               "약", "총", "첫", "새", "헌", "딱", "좀", "더", "덜", "안", "못", "잘", "꼭", "또", "참", "아주", "너무", "가장"}
# 이 말로 시작하는 낱말 앞에서는 끊지 않는다(앞말에 붙는 말) — '절반 / 이상이', '한 시간 / 정도'
_STUCK_PREFIX = ("이상", "이하", "이내", "미만", "초과", "정도", "가량", "남짓", "동안", "때문", "덕분", "이후", "이전", "직후",
                 "직전", "씩", "쯤", "짜리", "어치", "끼리", "마다", "부터", "까지")
# 조사·어미로 끝나는 낱말인지 볼 때 쓰는 마지막 글자(이 글자로 끝나지 않으면 맨 명사라서 뒷말과 붙여 읽힐 수 있다 — '네이버 / 플레이스')
_TAIL_SYL = set("은는이가을를에서로와과도만의고며면요죠다니게지야데까든나랑께냐라자여해히던던든구군네래세")


def _bare(w: str) -> str:
    return w.rstrip(_CLOSERS + _END_CH + ",")


def _ends_sentence(w: str) -> bool:
    t = w.rstrip(_CLOSERS)
    return bool(t) and t[-1] in _END_CH


def _break_cost(ws: list[str], k: int) -> float:
    """ws[k-1] 와 ws[k] 사이에서 끊을 때의 값(작을수록 좋다)."""
    a, b = ws[k - 1], ws[k]
    if sum(x.count("'") + x.count('"') + x.count("‘") + x.count("“") for x in ws[:k]) % 2 == 1:
        return 30.0                             # 따옴표 안에서 끊지 않는다
    if _ends_sentence(a):
        return -14.0                            # 문장이 끝난 자리가 가장 좋다(줄 길이가 조금 달라도)
    if a.rstrip(_CLOSERS).endswith(","):
        return -6.0
    cost = 0.0
    if _bare(b) in _STUCK_HEAD or b in _STUCK_HEAD:
        cost += 40.0
    if _bare(a) in _STUCK_TAIL:
        cost += 25.0                            # '두 / 배', '이 / 그림', '저희 / 사무실'
    if _bare(b).startswith(_STUCK_PREFIX):
        cost += 25.0                            # '절반 / 이상이'
    if _bare(a) and _bare(a)[-1] not in _TAIL_SYL and not _NUM.match(_bare(a)):
        cost += 5.0                             # 맨 명사 뒤('네이버 / 플레이스')는 되도록 피한다
    elif _bare(a).endswith("의"):
        cost += 4.0                             # '나만의 / 거래처'
    if _bare(a) in {"수", "것", "거", "때", "줄", "데", "뿐", "만큼", "중"}:
        cost += 12.0                            # '할 수 / 있어요'처럼 의존 명사 바로 뒤도 어색하다
    if _NUM.match(_bare(a)):
        cost += 20.0                            # '1.5 / 배'
    if any(_bare(a).endswith(t) for t in _GOOD_TAIL):
        cost -= 2.5
    return cost


def _split_even(ws: list[str], limit: int) -> list[int]:
    """낱말 목록을 limit 글자 안쪽 덩어리 여러 개로 나눌 자리(끊는 낱말 번호들). 덩어리 수는 되도록 적게, 길이는 고르게,
    끊는 자리는 자연스럽게."""
    n = len(ws)
    lens = [len(w) for w in ws]

    def width(i: int, j: int) -> int:
        return sum(lens[i:j]) + (j - i - 1)

    total = width(0, n)
    if total <= limit or n <= 1:
        return []
    k_min = max(2, -(-total // max(1, limit)))
    best: tuple[float, list[int]] | None = None
    for k in range(k_min, min(n, k_min + 2) + 1):
        target = total / k
        # dp[j][c] = (값, 끊는 자리) — 앞 j 낱말을 c 덩어리로
        INF = float("inf")
        dp: list[list[tuple[float, list[int]]]] = [[(INF, [])] * (k + 1) for _ in range(n + 1)]
        dp[0][0] = (0.0, [])
        for j in range(1, n + 1):
            for c in range(1, k + 1):
                for i in range(c - 1, j):
                    prev = dp[i][c - 1]
                    if prev[0] == INF:
                        continue
                    w = width(i, j)
                    over = max(0, w - limit)
                    if over and j - i > 1:
                        continue
                    v = prev[0] + ((w - target) / max(4.0, target)) ** 2 * 12 + over * 5
                    if i > 0:
                        v += _break_cost(ws, i)
                    if v < dp[j][c][0]:
                        dp[j][c] = (v, prev[1] + ([i] if i > 0 else []))
        cand = dp[n][k]
        if cand[0] < INF:
            score = cand[0] + (k - k_min) * 8
            if best is None or score < best[0]:
                best = (score, cand[1])
        if best is not None and k > k_min:
            break
    if best is None:                              # 낱말 하나가 너무 길다: 글자 수로만 나눈다
        out, cur = [], 0
        for i in range(1, n):
            cur += lens[i - 1] + 1
            if cur + lens[i] > limit:
                out.append(i)
                cur = 0
        return out
    return best[1]


def _two_lines(ws: list[str], max_chars: int) -> list[str]:
    """한 화면 글을 두 줄로 나눈다(줄 길이는 비슷하게, 끊는 자리는 자연스럽게)."""
    text = " ".join(ws)
    if len(text) <= max_chars or len(ws) < 2:
        return [text]
    best, best_v = None, float("inf")
    for cut in range(1, len(ws)):
        a, b = " ".join(ws[:cut]), " ".join(ws[cut:])
        over = max(0, max(len(a), len(b)) - max_chars)       # 한 줄이 넘치면 화면에서 세 줄이 될 수 있다
        v = abs(len(a) - len(b)) * 0.6 + _break_cost(ws, cut) + over * 8 + (60 if over > 3 else 0)
        if v < best_v:
            best, best_v = (a, b), v
    return list(best) if best else [text]


def chunks(words: list[tuple[str, float]], max_chars: int, max_lines: int, end: float,
           keys: list[str] | None = None) -> list[dict[str, Any]]:
    """낱말들을 자막 덩어리로 나눈다(한 덩어리 = 한 화면, 최대 max_lines 줄 · 한 줄 max_chars 글자 안팎).

    0.6.3: 한 문장은 한 화면에. 한 화면에 안 들어가는 긴 문장만 말이 끊기는 자리에서 고르게 나눈다.
    아주 짧은 문장('아니에요.')은 다음 문장과 한 화면에 같이 둔다(두 줄까지 들어가면)."""
    keys = [k for k in (keys or []) if k]
    limit = max_chars * max(1, max_lines)
    if not words:
        return []
    # 1) 문장으로 나누기
    sents: list[list[tuple[str, float]]] = []
    cur: list[tuple[str, float]] = []
    for w, t in words:
        cur.append((w, t))
        if _ends_sentence(w):
            sents.append(cur)
            cur = []
    if cur:
        sents.append(cur)
    # 2) 문장마다 한 화면(길면 고르게 나눔)
    groups: list[list[tuple[str, float]]] = []
    for sent in sents:
        ws = [w for w, _ in sent]
        cuts = _split_even(ws, limit)
        bounds = [0] + cuts + [len(ws)]
        groups.extend(sent[a:b] for a, b in zip(bounds, bounds[1:]) if b > a)
    # 3) 아주 짧은 덩어리는 이웃과 한 화면에(문장 끝에서 끝난 덩어리끼리만)
    merged: list[list[tuple[str, float]]] = []
    for g in groups:
        if merged:
            prev = merged[-1]
            joined = len(" ".join(w for w, _ in prev + g))
            short = len(" ".join(w for w, _ in prev)) <= 10 or len(" ".join(w for w, _ in g)) <= 6
            if short and _ends_sentence(prev[-1][0]) and joined <= limit:
                merged[-1] = prev + g
                continue
        merged.append(g)
    out: list[dict[str, Any]] = []
    for gi, g in enumerate(merged):
        ws = [w for w, _ in g]
        lines = _two_lines(ws, max_chars) if max_lines > 1 else [" ".join(ws)]
        nxt = merged[gi + 1][0][1] - 0.06 if gi + 1 < len(merged) else end
        wl = [{"w": w, "t": round(t, 3), "hl": any(k in w for k in keys)} for w, t in g]
        out.append({"t0": round(max(0.0, g[0][1] - 0.06), 3), "t1": round(nxt, 3), "text": " ".join(ws), "lines": lines,
                    "words": wl})
    # 앞 덩어리는 다음 덩어리 시작에서 끝난다
    for a, b in zip(out, out[1:]):
        a["t1"] = round(max(a["t0"] + 0.25, b["t0"]), 3)
    return out
