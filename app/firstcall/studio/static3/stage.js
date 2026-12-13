/* 채널 스튜디오 0.5.2 · ③ 제작 화면과 ⑤ 성과 관리(다섯 곳 탭)
   제작: 기획 → 대본 → 장면·목소리 → 편집 → 검사를 한 화면에서. 지금 만드는 영상 하나를 크게(만드는 모습 그대로) +
        그 영상이 어느 칸에 있는지 + 지금 AI가 하는 일 + 목소리 + 만드는 영상들 + 새 영상 카드.
        단계 칸(기획·대본·장면·목소리·편집·검사)을 누르면 그 칸에서 만든 것(기획안·조사 자료·대본·장면·영상·검사 결과)을
        미리 보기 자리에 펼쳐 본다. 한 번 더 누르거나 '닫기'를 누르면 만드는 모습으로 돌아간다.
   0.6.3: 기획·대본 칸에서 바로 고치기 — '고치기'를 누르면 그 영상 제작을 멈추고(하던 작업도), '진행'을 누르면 고친 내용으로
        멈춘 곳부터 이어서 만든다(2026-12-07 대표님 요청). 법 검수 표시는 뺐다.
   성과 관리: 유튜브 · 인스타그램 · 페이스북 · 틱톡 · 블로그를 탭으로 따로. work.js·live.js 다음에 읽는다. */
'use strict';
SCREENS.stage.flush = true;
SCREENS.stage.multi = true;
SCREENS.perf.flush = true;

/* ---------------------------------------------------------------- 제작 화면 */
function stageCards() {
  const out = [];
  for (const bid of scopeIds()) {
    const L = S.live[bid];
    const live = new Map(((L && L.cards) || []).map(c => [c.id, c]));
    for (const c of cardsOf(bid)) {
      if (!MAKE_KEYS.includes(c.stage)) continue;
      const lc = live.get(c.id);
      out.push(lc ? {...lc, bid, voiceLabel: L.voice_label || '', queue: L.queue || []}
        : {...c, bid, job: cardJobIn(bid, c.id) || null, lines: [], imgs: [], scenes: [], board: [], live: 0, voice: {}, queue: []});
    }
  }
  const rank = c => c.job && c.job.status === 'running' ? 0 : c.job ? 1 : (c.states[c.stage] === 'ready' ? 2 : 3);
  return out.sort((a, b) => rank(a) - rank(b));
}
function subFlow(c) {                 // 기획 → 대본 → 장면·목소리 → 편집 → 검사: 그 영상이 지금 어느 칸인지(누르면 그 칸에서 만든 것을 본다)
  const cls = {approved: 'd', running: 'r', ready: 'y', failed: 'x'};
  const run = c && c.job && c.job.status === 'running';
  return h('ol', {class: 'subflow', 'aria-label': '제작 안쪽 단계 · 누르면 그 단계에서 만든 것을 봐요'}, MAKE_KEYS.map((k, i) => {
    const st = c ? (c.states || {})[k] : '';
    const k2 = c && c.stage === k && run ? 'r' : cls[st] || '';
    const on = !!c && S.stView === k;
    return h('li', {class: k2 + (c && c.stage === k ? ' cur' : '') + (on ? ' on' : '')},
      h('button', {type: 'button', disabled: !c, 'aria-pressed': String(on), title: !c ? SUB_WHAT[k] : on ? '한 번 더 누르면 닫아요' : `눌러서 ${SUB_KO[k]} 보기`,
        onclick: () => { if (stBusyEdit()) return; S.stView = on ? '' : k; if (S.stDoc && S.stDoc.err) S.stDoc = null; paint(); }},
        h('span', {class: 'n'}, k2 === 'd' ? '✓' : i + 1),
        h('span', {class: 'tx'}, h('b', null, SUB_KO[k], c ? h('em', {class: 'see'}, on ? '보는 중' : '보기') : null), h('span', null, SUB_WHAT[k]))));
  }));
}
function voiceStrip(c) {              // 장면·목소리: 지금 쓰는 목소리와 바꾸기(목소리 오디션 화면)
  const bid = (c && c.bid) || S.bundle;
  const L = S.live[bid] || {};
  const label = (c && c.voiceLabel) || L.voice_label || '';
  return h('div', {class: 'vstrip'},
    h('span', {class: 'ic', 'aria-hidden': 'true'}, '🎙'),
    h('span', {class: 'tx'}, h('b', null, `${bname(bid)} 목소리`), h('span', null, label || '정해 둔 목소리(목소리 화면에서 확인)')),
    h('button', {type: 'button', class: 'btn sm', onclick: () => { if (bid !== S.bundle) setScope(bid); go('voice'); }}, '들어 보기 · 바꾸기'));
}
MOUNT.stage = () => {
  R.stHead = h('div', {class: 'phd'});
  R.stAuto = h('section', {class: 'stauto', 'aria-label': '자동 제작 켜기·멈추기·방식'});
  R.stFlow = h('section', {class: 'stflow', 'aria-label': '제작 단계'});
  R.stPrev = h('section', {class: 'stprev', 'aria-label': '미리 보기'});
  R.stTodo = h('section', {class: 'sttodo', 'aria-labelledby': 'todo-title'});
  R.stCards = h('section', {class: 'stcards'});
  R.stNew = h('div', {class: 'card'});
  R.stNewNote = h('p', {class: 'small sub', style: 'margin:0 0 8px'});
  add(R.page, R.stHead, R.stAuto, R.stFlow, h('div', {class: 'strow'}, R.stPrev, R.stTodo), R.stCards, h('div', {class: 'stnew', id: 'stnew'}, R.stNewNote, R.stNew));
  S.stView = S.stEdit ? S.stEdit.key : '';   // 제작 화면을 열면 늘 만드는 모습부터(기획·대본을 고치던 중이면 그 칸)
  if (S.stEdit) S.stageFocus = S.stEdit.ck;
  paintNewCard();
  pollLive();
};
PAINT.stage = () => {
  const cards = stageCards();
  let c = cards.find(x => x.bid + ':' + x.id === S.stageFocus) || cards[0] || null;
  if (c) S.stageFocus = c.bid + ':' + c.id;
  const j = c && c.job, run = j && j.status === 'running';
  once(R.stHead, JSON.stringify([c && [c.bid, c.id, c.script_title || c.title], run && [Math.round(j.progress * 100), remaining(j)], cards.length, S.armed]), () => [
    h('span', {class: 'nb2', style: 'background:var(--teal);color:#062B27'}, '3'), h('h1', null, '제작'),
    c ? [h('span', {class: 'muted'}, '·'), h('span', {class: 'd'}, `${bname(c.bid)} · ${c.script_title || c.title}`)]
      : h('span', {class: 'd'}, '기획 · 대본 · 장면·목소리 · 편집 · 검사를 이 화면 하나에서 봐요'),
    h('span', {class: 'r'}, run ? h('span', {class: 'mono', style: 'color:var(--teal-t)'}, `${pct(j.progress)}${remaining(j) ? ' · ' + remaining(j).replace('남은 시간 ', '') + ' 남음' : ''}`) : null,
      c ? h('button', {type: 'button', class: 'btn sm', onclick: () => openCard(c.id, c.bid)}, '편집실에서 열기') : null,
      c ? delBtn(c.id, c.bid, '이 영상 지우기', () => { S.stageFocus = ''; }) : null)]);
  paintAutoBar();
  once(R.stFlow, JSON.stringify([c && [c.bid, c.id, c.stage, c.states, run], S.stView]), () => [subFlow(c)]);
  const view = c && MAKE_KEYS.includes(S.stView) ? S.stView : '';
  if (S.stEdit && (!c || S.stEdit.ck !== c.bid + ':' + c.id || S.stEdit.key !== view)) S.stEdit = null;
  R.stPrev.classList.toggle('doc', !!view);
  if (!c) {
    R.stPrev._pv = '';
    const conf = scopeStates().some(st => (st.direction || {}).confirmed);
    const auto = scopeStates().some(st => ((st.settings || {}).auto || {}).on);
    once(R.stPrev, 'none:' + conf + auto, () => h('div', {class: 'empty', style: 'margin:auto;max-width:420px'},
      h('b', null, '지금 만드는 영상이 없어요.'), h('br'),
      conf && auto ? '자동 제작이 켜져 있어서, 다음 주제가 정해지면 여기서 저절로 만들어져요.'
        : '회의실에서 한 달 계획을 확정하면 그 주제들이 여기서 자동으로 만들어져요.',
      h('div', {class: 'row', style: 'justify-content:center;margin-top:12px'},
        h('button', {type: 'button', class: 'btn pri sm', onclick: () => go('meet')}, '회의실로 가기'),
        h('button', {type: 'button', class: 'btn sm', onclick: () => { const el = document.getElementById('stnew'); if (el) el.scrollIntoView({behavior: 'smooth'}); }}, '새 영상 카드 직접 만들기'))));
    once(R.stTodo, 'none', () => [h('div', {class: 'hd4'}, h('h2', {id: 'todo-title'}, '제작 안에서 자동으로 지나가는 일')),
      h('ol', {class: 'todo'}, MAKE_KEYS.map(k => todoLi([SUB_KO[k], SUB_WHAT[k], '']))),
      h('p', {class: 'small sub', style: 'padding:0 16px 12px'}, '자동 제작이면 대표님이 볼 칸은 없어요. 고치고 싶을 때만 편집실에서 열어요.'),
      h('div', {style: 'padding:0 16px 14px'}, voiceStrip(null))]);
  } else {
    if (view) {                        // 단계 칸을 눌렀으면 그 칸에서 만든 것(바뀐 내용이 있을 때만 다시 그린다)
      stDocLoad(c);
      const d = S.stDoc || {};
      const sig = stEditing(view, c) ? 'edit:' + JSON.stringify([view, c.bid, c.id, !!d.data])     // 고치는 동안은 그대로(적던 글이 지워지지 않게)
        : 'doc:' + JSON.stringify([view, c.bid, c.id, c.stage, (c.states || {})[view], j && j.status, c.stage === view && run ? String(j.note || '') : '',
          c.publish_at, !!d.data, d.data ? '' : d.err || '', !!(c.auto && c.auto.hold)]) + docSig(view, d.data);
      if (R.stPrev._pv !== sig) { R.stPrev._pv = sig; R.stPrev._parts = {}; clear(R.stPrev, stDocView(view, c)); }
    } else {
    const pv = pvModel(c);
    if (R.stPrev._pv !== c.bid + c.id + pv.sig) {
      R.stPrev._pv = c.bid + c.id + pv.sig; R.stPrev._parts = {};
      clear(R.stPrev, h('div', {class: 'lv stagepv'}, h('div', {class: 'stage'}, pv.build(R.stPrev._parts))),
        h('div', {class: 'stcap'}, h('span', null, statusOf(c).text), h('span', {class: 'mono'}, run ? `${dur(j.seconds)}째` : '')));
    } else if (pv.update) pv.update(R.stPrev._parts);
    }
    const key = c.stage;
    const evs = ((S.ev[c.bid]) || []).filter(e => j && e.job === j.id).slice(-6).reverse();
    const todo = stageTodo(key, c);
    const done = todo.filter(t => t[2] === 'd').length;
    once(R.stTodo, JSON.stringify([key, c.bid, c.id, todo, j && [j.cost_krw, j.status], evs.map(e => e.seq), c.voiceLabel]), () => [
      h('div', {class: 'hd4'}, h('h2', {id: 'todo-title'}, `지금 하는 일 · ${SUB_KO[key]}`), h('span', null, `${todo.length}개 중 ${done}개 끝`)),
      h('p', {class: 'small sub', style: 'margin:0;padding:0 16px'}, SUB_WHAT[key]),
      h('ol', {class: 'todo'}, todo.map(todoLi)),
      h('div', {class: 'stfoot'},
        voiceStrip(c),
        j && j.cost_krw ? h('div', {class: 'cost'}, h('span', null, '이 일에 쓴 돈 · Claude'), h('span', {class: 'mono'}, won(j.cost_krw))) : null,
        evs.length ? h('ol', {class: 'alog'}, evs.map(e => h('li', null, h('span', {class: 't'}, hms(e.t)), h('span', {class: 'm' + (e.level === 'error' ? ' err' : e.level === 'ok' ? ' ok' : '')}, e.text)))) : null,
        stageAction(key, c))]);
  }
  R.stNewNote.textContent = `새 영상 카드와 내 영상은 ${bname(S.bundle)}에 만들어요` + (bundleIds().length > 1 ? ' · 다른 채널은 위 채널 탭에서 골라요' : '');
  once(R.stCards, JSON.stringify([cards.map(x => [x.bid, x.id, x.rev, statusOf(x).text, Math.round(progressOf(x) * 100), x.thumb]), S.stageFocus, S.armed]), () => [
    h('div', {class: 'hh'}, h('h2', null, '만드는 영상'), h('span', null, `${cards.length}편 · 누르면 위에 크게, 두 번 누르면 편집실`)),
    cards.length ? h('div', {class: 'stgrid'}, cards.map(x => {
      const st = statusOf(x), pr = progressOf(x);
      return h('div', {class: 'stcw'}, h('button', {type: 'button', class: 'vi stc' + (S.stageFocus === x.bid + ':' + x.id ? ' on' : ''),
        onclick: () => { if (S.stageFocus !== x.bid + ':' + x.id && stBusyEdit()) return; S.stageFocus = x.bid + ':' + x.id; paint(); }, ondblclick: () => openCard(x.id, x.bid)},
        h('span', {class: 'th' + (x.shape === 'long' ? ' wide' : ''), style: `color:${bcolor(x.bid)}`}, x.thumb ? h('img', {alt: '', loading: 'lazy', src: fileOf(x.bid, x.id, x.thumb, x.thumb_at)}) : bname(x.bid).slice(0, 1)),
        h('span', {class: 'tx'}, h('span', {class: 'l1'}, h('span', {class: 'dot', style: `background:${bcolor(x.bid)}`}), bname(x.bid), h('b', null, pct(pr))),
          h('span', {class: 'tt'}, x.script_title || x.title),
          h('span', {class: 'chips'}, MAKE_KEYS.map(k => h('i', {class: (x.states || {})[k] || '', title: SUB_KO[k]}))),
          h('span', {class: 'st', style: `color:${ST_COLOR[st.kind]}`}, st.text))),
        delBtn(x.id, x.bid, '삭제', () => { if (S.stageFocus === x.bid + ':' + x.id) S.stageFocus = ''; }));
    })) : h('p', {class: 'small sub'}, '지금 만드는 영상이 없어요. 검사를 마친 영상은 ④ 올리기 화면에 있어요.')]);
};
/* 자동 제작 켜기·멈추기·방식(2026-12-06 대표님 요청). 채널마다 한 줄(첫콜막콜은 매일 10시 예약 작업이라 빠진다) */
function paintAutoBar() {
  const rows = scopeIds().map(bid => [bid, (S.st[bid] || {}).auto]).filter(([, a]) => a && a.allowed);
  R.stAuto.classList.toggle('hide', !rows.length);
  const run = bid => jobsOf(bid).find(j => ['stage', 'shorts'].includes(j.kind) && j.status === 'running');
  once(R.stAuto, JSON.stringify([rows.map(([bid, a]) => [bid, a.on, !!a.full, a.mode, a.text, (run(bid) || {}).title]), S.armed]),
    () => rows.map(([bid, a]) => autoRow(bid, a, run(bid))));
}
function autoRow(bid, a, running) {
  const stopKey = 'autostop:' + bid, fullKey = 'autofull:' + bid;
  const arm = (key, msg) => { S.armed = key; toast(msg, 'bad'); setTimeout(() => { if (S.armed === key) { S.armed = ''; paint(); } }, 6000); paint(); };
  const stop = () => {
    if (S.armed !== stopKey) return arm(stopKey, running ? `한 번 더 누르면 자동 제작을 멈춰요. 지금 하던 '${running.title}'도 멈춰요(다시 켜면 그 단계부터).` : '한 번 더 누르면 자동 제작을 멈춰요.');
    S.armed = ''; act(() => POST('/api/auto/stop', {now: true}, bid), `${bname(bid)} 자동 제작을 멈췄어요`);
  };
  const setFull = full => {
    if (full === !!a.full) return;
    if (full && S.armed !== fullKey) return arm(fullKey, '한 번 더 누르면 전체 자동으로 바꿔요. 검수 통과·썸네일·예약 업로드까지 알아서 해요. 프로그램이 고쳐도 남은 \'올리면 안 되는 문제\'(영상 파일 깨짐 같은 것)가 있을 때만 멈추고 알려요.');
    S.armed = ''; act(() => POST('/api/auto', {full}, bid), full ? '전체 자동으로 바꿨어요' : '반자동으로 바꿨어요');
  };
  return h('div', {class: 'arow' + (a.on ? ' on' : '')},
    h('span', {class: 'ast'}, h('i', {'aria-hidden': 'true'}), h('b', null, `${bname(bid)} 자동 제작`), h('span', {class: 'tag ' + (a.on ? 'ok' : '')}, a.on ? '켜짐' : '꺼짐')),
    h('span', {class: 'seg', role: 'group', 'aria-label': '자동 방식'},
      h('button', {type: 'button', 'aria-pressed': String(!a.full), class: a.full ? '' : 'on', onclick: () => setFull(false)}, '반자동', h('small', null, '검수 통과는 대표님')),
      h('button', {type: 'button', 'aria-pressed': String(!!a.full), class: (a.full ? 'on' : '') + (S.armed === fullKey ? ' armed' : ''), onclick: () => setFull(true)},
        S.armed === fullKey ? '한 번 더 누르면 바꿔요' : '전체 자동', h('small', null, '검수·올리기까지 알아서'))),
    h('span', {class: 'atx'}, a.text || ''),
    a.on ? h('button', {type: 'button', class: 'btn sm' + (S.armed === stopKey ? ' amb' : ''), onclick: stop}, S.armed === stopKey ? '한 번 더 누르면 멈춰요' : '■ 자동 제작 멈추기')
      : h('button', {type: 'button', class: 'btn sm pri', onclick: () => act(() => POST('/api/auto', {on: true}, bid), `${bname(bid)} 자동 제작을 켰어요`)}, '▶ 자동 제작 켜기'));
}
function todoLi([name, detail, k]) {
  return h('li', null,
    h('span', {class: 'ic ' + k, 'aria-hidden': 'true'}, k === 'd' ? '✓' : k === 'r' ? '●' : k === 'y' ? '!' : k === 'x' ? '×' : '○'),
    h('span', {class: 'tx'}, h('span', null, name), detail ? h('span', null, detail) : null),
    h('span', {class: 'st ' + k}, {d: '끝', r: '하는 중', y: '대표님', x: '멈춤'}[k] || '대기'));
}
function stageTodo(key, c) {
  const j = c && c.job, run = j && j.status === 'running';
  const note = run ? String(j.note || '') : '';
  const st = c ? (c.states || {})[key] : '';
  const fin = st === 'approved' || st === 'ready';
  const k = (on, doneIf) => doneIf ? 'd' : on ? 'r' : '';
  if (key === 'plan') return [['자료 찾기', '웹 검색 · 근거 모으기', k(run && !/정리/.test(note), fin || (run && /정리/.test(note)))], ['조사 정리', '대본에 쓸 사실만 골라요', k(run && /정리/.test(note), fin)],
    ['다음 단계로', st === 'ready' ? '대표님 확인을 기다려요' : '자동이면 바로 대본으로', st === 'ready' ? 'y' : st === 'approved' ? 'd' : '']];
  if (key === 'script') return [[c && c.from_meeting ? '회의 대본 옮기기' : '대본 쓰기', '회의에서 정한 말투로', k(run && !/검수/.test(note), fin || (run && /검수/.test(note)))],
    ['사실·표현 검수', '사실 · 근거 · 표현', k(run && /검수/.test(note), fin)], ['다음 단계로', st === 'ready' ? '대표님 확인을 기다려요' : '', st === 'ready' ? 'y' : st === 'approved' ? 'd' : '']];
  if (key === 'voice') {
    const m = /(\d+)번 장면 목소리/.exec(note), n = c ? (c.lines || []).length : 0;
    const pm = /장면 그림 (\d+)\/(\d+)/.exec(note);
    const drawing = run && !m && /그림/.test(note), board = run && /미리 보기/.test(note), plan = run && /연출안/.test(note);
    return [[`목소리 만들기${n ? ` · ${n}줄` : ''}`, (c && c.voiceLabel) || '정해 둔 목소리', m ? 'r' : (fin || plan || drawing || board) ? 'd' : ''],
      ['연출안 짜기', '장면마다 그림·모션그래픽', plan ? 'r' : (fin || drawing || board) ? 'd' : ''],
      ['장면 그림 그리기', pm ? `${pm[1]}/${pm[2]}장 끝 · 제미니` : '제미니', drawing ? 'r' : (fin || board) ? 'd' : ''],
      ['미리 보기 만들기', '장면 그림 모아 보기', board ? 'r' : fin ? 'd' : '']];
  }
  if (key === 'edit') {
    const p = run ? j.progress : 0, n = c ? ((c.scenes || []).length || (c.lines || []).length) : 0;
    const cur = curScene(note);
    return [[`장면 조각 만들기${n ? ` · ${n}개` : ''}`, cur >= 0 && p < 0.7 ? `${cur + 1}번 장면 만드는 중` : '자막·효과음·움직임', run && p < 0.7 ? 'r' : (fin || p >= 0.7) ? 'd' : ''],
      ['이어 붙이기 · 소리', '배경음악 · 효과음 · 목소리', run && p >= 0.7 && p < 0.82 ? 'r' : (fin || p >= 0.82) ? 'd' : ''],
      ['영상 점검', '길이 · 소리 크기', run && p >= 0.82 && p < 0.86 ? 'r' : (fin || p >= 0.86) ? 'd' : ''],
      ['썸네일 후보', '2~3개 · 추천 하나', run && p >= 0.86 ? 'r' : fin ? 'd' : '']];
  }
  if (key === 'check') {
    const ch = c && c.checks;
    return [['자동 검사', ch ? `통과 ${ch.ok} · 확인 ${ch.warn} · 막힘 ${ch.block}` : '파일 · 표시 · 화면 글자', run ? 'r' : ch ? (ch.block ? 'x' : 'd') : ''],
      ['대표님이 볼 것', '자막 · 개인정보 · 제목', st === 'ready' ? 'y' : st === 'approved' ? 'd' : ''],
      ['검수 통과 → 예약 업로드', '편집실 검사 칸에서 눌러요', st === 'approved' ? 'd' : '']];
  }
  if (key === 'schedule') {
    const posts = Object.entries((c && c.posts) || {});
    return [['유튜브 올리기', c && c.youtube_url ? '올렸어요' : c && c.launch_hold ? '비공개로 올려 둠 · 첫 공개 묶음' : '정한 시각으로 예약', c && (c.youtube_url || c.launch_hold) ? 'd' : run ? 'r' : ''],
      ['공개 시각', c && c.publish_at ? `${md(c.publish_at)} ${hm(c.publish_at)}` : '일정대로', c && c.publish_at ? 'd' : ''],
      ...posts.map(([pf, v]) => [({instagram: '인스타그램', tiktok: '틱톡', facebook: '페이스북', blog: '네이버 블로그', youtube: '유튜브'})[pf] || pf, v.state || '', v.state === 'posted' ? 'd' : v.state === 'failed' ? 'x' : ''])];
  }
  return [];
}
function stageAction(key, c) {
  if (!c) return null;
  const st = (c.states || {})[key];
  if (key === 'check' && st === 'ready') return h('button', {type: 'button', class: 'btn amb', onclick: () => { openCard(c.id, c.bid); S.card.tab = 'check'; }}, '편집실에서 검수하기');
  if (st === 'ready') return h('button', {type: 'button', class: 'btn pri', onclick: () => { openCard(c.id, c.bid); S.card.tab = key; }}, '편집실에서 확인하기');
  if (key === 'schedule' && !c.job) return h('button', {type: 'button', class: 'btn pri', onclick: () => { openCard(c.id, c.bid); S.card.tab = 'schedule'; }}, '올리기 열기');
  return null;
}
FOOT.stage = () => [['다음: 4 올리기', '검사를 통과하면 유튜브 예약 · 인스타·페북 자동 · 블로그 임시저장'], '바꾸고 싶으면 편집실에서'];

/* ---------------------------------------------------------------- 단계 칸을 눌러서 보기(기획안·대본·장면·영상·검사) */
const SCENE_KO = {hook: '첫 장면', point: '요점', item: '항목', myth: '오해', fact: '사실', cta: '마무리'};
const VERDICT_KO = {pass: ['검수 통과', 'ok'], fix: ['고칠 점 있음', 'warn'], block: ['올리면 안 됨', 'bad'], meeting: ['회의에서 확정한 대본', 'ok']};
const DOC_RUN = {
  plan: ['자료를 찾는 중이에요', '다 찾으면 여기에 조사한 내용과 근거가 보여요.'],
  script: ['대본을 쓰는 중이에요', '다 쓰면 여기에 장면마다 할 말과 화면 글자가 보여요.'],
  voice: ['목소리와 장면 그림을 만드는 중이에요', '다 만들면 여기에서 목소리를 듣고 장면을 볼 수 있어요.'],
  edit: ['영상을 만드는 중이에요', '다 만들면 여기에서 영상과 썸네일 후보를 볼 수 있어요.'],
  check: ['마무리 검사 중이에요', '끝나면 여기에 검사 결과가 보여요.'],
};
const DOC_BEFORE = {
  plan: '아직 기획(자료 조사) 전이에요. 자동 제작 차례가 오면 자료부터 찾아요.',
  script: '아직 대본 전이에요. 기획(자료 조사)이 끝나면 대본을 써요.',
  voice: '아직 목소리·장면 전이에요. 대본이 끝나면 만들어요.',
  edit: '아직 영상 전이에요. 목소리와 장면 그림이 끝나면 만들어요.',
  check: '아직 검사 전이에요. 영상이 다 만들어지면 검사해요.',
};
S.stView = ''; S.stDoc = null; S.stOpen = new Set();
function stDocLoad(c) {               // 그 영상 카드 전체를 받아 둔다(카드가 바뀌었을 때만 다시 받는다)
  const key = c.bid + ':' + c.id, d = S.stDoc;
  if (d && d.key === key && (d.loading || d.rev === c.rev)) return;
  S.stDoc = {key, rev: c.rev, data: d && d.key === key ? d.data : null, loading: true, err: ''};   // 새로 받는 동안 보던 것은 그대로
  GET('/api/projects/' + c.id, c.bid)
    .then(p => { if (S.stDoc && S.stDoc.key === key) Object.assign(S.stDoc, {data: p, err: ''}); })
    .catch(e => { if (S.stDoc && S.stDoc.key === key) S.stDoc.err = e.message || String(e); })
    .finally(() => { if (S.stDoc && S.stDoc.key === key) S.stDoc.loading = false; if (S.tab === 'stage') paint(); });
}
function docSig(key, p) {             // 보이는 내용이 바뀌었는지(같으면 다시 그리지 않아서 읽던 자리·재생이 그대로)
  if (!p) return '';
  const s = p.stages || {};
  return JSON.stringify({plan: [p.title, p.memo, p.plan_date, p.pillar, p.format, p.source, p.research],
    script: [p.title, p.script, p.review, p.review_stale, p.meeting_script, (s.script || {}).error],
    voice: [p.voice && p.voice.total, (s.voice || {}).at, p.direction, p.board, p.shape, ((p.script || {}).scenes || []).map(x => x.say)],
    edit: [p.video, p.thumbs, p.shape],
    check: [p.checks, (s.check || {}).state]}[key] || null);
}
function stDocView(key, c) {
  const d = S.stDoc || {}, p = d.data;
  const j = c.job, run = c.stage === key && j && j.status === 'running';
  const editing = stEditing(key, c) && !!p;
  const held = !!(c.auto && c.auto.hold);
  const head = h('div', {class: 'sdh'},
    h('h2', null, STAGE_TITLE[key] || SUB_KO[key]),
    editing ? h('span', {class: 'tag warn'}, '제작 멈춤 · 고치는 중') : tagFor(run ? 'running' : (c.states || {})[key] || 'idle'),
    !editing && held ? h('span', {class: 'tag bad'}, '멈춤') : null,
    editing ? null : h('span', {class: 'r'},
      held ? h('button', {type: 'button', class: 'btn sm pri', onclick: () => stResume(c)}, '▶ 이어서 만들기') : null,
      stCanEdit(key, p, c) ? h('button', {type: 'button', class: 'btn sm' + (held ? '' : ' pri'), onclick: () => stEditStart(key, c)}, key === 'plan' ? '기획 고치기' : '대본 고치기') : null,
      h('button', {type: 'button', class: 'btn sm', onclick: () => { openCard(c.id, c.bid); S.card.tab = key; }}, '편집실에서 고치기'),
      h('button', {type: 'button', class: 'btn sm ghost', onclick: () => { S.stView = ''; paint(); }}, '닫기 · 만드는 모습')));
  let body;
  if (!p) body = d.err ? h('div', {class: 'sdwait'}, h('b', null, '불러오지 못했어요'), h('span', null, d.err)) : h('div', {class: 'sdwait'}, h('span', null, '불러오는 중이에요…'));
  else if (editing) body = key === 'plan' ? planForm(p, c) : scriptForm(p, c);
  else body = {plan: docPlan, script: docScript, voice: docVoice, edit: docEdit, check: docCheck}[key](p, c);
  return h('div', {class: 'sdoc'}, head, body);
}

/* ---------------------------------------------------------------- 0.6.3 기획·대본 고치기(멈추고 고친 뒤 '진행') */
S.stEdit = null;                       // {key: 'plan'|'script', ck: 'bid:id', was: 원래 자동으로 만들던 카드였는지, saved}
function stEditing(key, c) { return !!(S.stEdit && c && S.stEdit.key === key && S.stEdit.ck === c.bid + ':' + c.id); }
function stBusyEdit() {
  if (!S.stEdit) return false;
  toast("기획·대본을 고치는 중이에요. 아래 '진행'이나 '취소'를 먼저 눌러 주세요.", 'bad');
  return true;
}
function stCanEdit(key, p, c) {
  if (!p || !['plan', 'script'].includes(key)) return false;
  const up = p.upload || {};
  if ((up.youtube_id && !up.gone) || up.skipped) return false;          // 올린 영상은 고치지 않는다
  if (c && c.stage === 'schedule' && c.job) return false;              // 올리는 중
  return key === 'plan' || !!(p.script && (p.script.scenes || []).length);
}
async function stEditStart(key, c) {
  const p = (S.stDoc || {}).data;
  if (!p || S.stEdit) return;
  const was = !!(p.auto || {}).on || !!c.job;
  const d = await act(() => POST(`/api/projects/${c.id}/pause`, {why: '대표님이 기획·대본을 고치는 중이에요'}, c.bid),
    "이 영상 제작을 멈췄어요. 다 고치고 '진행'을 누르면 이어서 만들어요");
  if (!d) return;
  if (S.stDoc && S.stDoc.key === c.bid + ':' + c.id) S.stDoc.data = d;
  S.stEdit = {key, ck: c.bid + ':' + c.id, was, saved: false};
  R.stPrev._pv = '';
  paint();
}
function stResume(c) {
  act(() => POST(`/api/projects/${c.id}/resume`, {start: true}, c.bid).then(d => { if (S.stDoc && S.stDoc.key === c.bid + ':' + c.id) S.stDoc.data = d; }),
    '멈춘 곳부터 이어서 만들어요');
}
/* 진행(save 있음 · start=true) · 바뀐 곳 없이 진행(save 없음 · start=true) · 취소(save 없음 · start=원래대로) */
async function stEditEnd(c, btns, save, start, okText) {
  const e = S.stEdit;
  if (!e || e.busy) return;
  e.busy = true;
  btns.forEach(b => { b.disabled = true; });
  try {
    let d = null;
    if (save && !e.saved) { d = await save(); e.saved = true; }
    const r = await POST(`/api/projects/${c.id}/resume`, {start}, c.bid);
    S.stEdit = null;
    if (S.stDoc && S.stDoc.key === c.bid + ':' + c.id) S.stDoc.data = r;
    R.stPrev._pv = '';
    const rb = (d && d.rebuild) || {};
    toast(rb.job ? `고친 장면(${(rb.scenes || []).map(x => x + 1).join('·')}번)을 새로 만들고 이어서 만들어요` : okText, 'ok');
  } catch (err) {
    e.busy = false;
    btns.forEach(b => { b.disabled = false; });
    toast(err.message || String(err), 'bad');
  }
  paint();
}
function editBar(c, onGo, goText) {
  const go = h('button', {type: 'button', class: 'btn pri'}, goText);
  const no = h('button', {type: 'button', class: 'btn ghost'}, '취소 · 고치지 않고 이어서');
  go.addEventListener('click', () => onGo([go, no]));
  no.addEventListener('click', () => { const e = S.stEdit || {}; stEditEnd(c, [go, no], null, !!e.was, e.was ? '고치지 않고 이어서 만들어요' : '멈춤을 풀었어요'); });
  return h('div', {class: 'bar'}, go, no, h('span', {class: 'small sub'}, '고치는 동안 이 영상 제작은 멈춰 있어요'));
}
function planForm(p, c) {
  const m = memoParts(p.memo);
  const F = {
    title: h('input', {class: 'in', value: p.title || '', 'aria-label': '제목(주제)'}),
    plan_date: h('input', {class: 'in', type: 'date', value: p.plan_date || '', 'aria-label': '올릴 날'}),
    hook: h('textarea', {class: 'in', rows: '2', 'aria-label': '첫 한마디'}, m.hook || ''),
    why: h('textarea', {class: 'in', rows: '2', 'aria-label': '왜 이 주제'}, m.why || ''),
    thumb: h('input', {class: 'in', value: m.thumb || '', 'aria-label': '썸네일 글'}),
    memo: h('textarea', {class: 'in', rows: '3', 'aria-label': '메모', placeholder: '꼭 넣을 것 · 뺄 것 · 방향'}, m.rest.join(' · ')),
  };
  const hasScript = !!(p.script && (p.script.scenes || []).length);
  const onGo = btns => {
    if (!F.title.value.trim()) return toast('제목을 적어 주세요.', 'bad');
    stEditEnd(c, btns, () => POST(`/api/projects/${c.id}/plan_edit`, {title: F.title.value, plan_date: F.plan_date.value, hook: F.hook.value,
      why: F.why.value, thumb: F.thumb.value, memo: F.memo.value}, c.bid), true, '고친 기획으로 이어서 만들어요');
  };
  return h('div', {class: 'sdbody sdedit'},
    h('p', {class: 'small sub'}, "이 영상 제작을 멈췄어요. 고친 뒤 '진행'을 누르면 멈춘 곳부터 이어서 만들어요. " +
      (hasScript ? '이미 쓴 대본은 그대로예요(대본도 바꾸려면 대본 칸에서 고쳐 주세요).' : '대본은 고친 기획대로 써요.')),
    h('div', {class: 'row2'}, [['제목', F.title], ['올릴 날', F.plan_date], ['첫 한마디', F.hook], ['왜 이 주제', F.why], ['썸네일 글', F.thumb], ['메모', F.memo]]
      .map(([k, el]) => [h('span', null, k), el])),
    editBar(c, onGo, '진행 · 고친 기획으로 이어서 만들기'));
}
function scriptForm(p, c) {
  const sc = p.script;
  const F = {title: h('input', {class: 'in', value: sc.title || '', 'aria-label': '영상 제목'}),
    hook: h('input', {class: 'in', value: sc.hook || '', 'aria-label': '첫 화면 글자'})};
  const says = [], shows = [];
  const list = h('ol', {class: 'scn'}, sc.scenes.map((s, i) => {
    says[i] = h('textarea', {class: 'in', rows: '3', 'aria-label': `${i + 1}번 장면 말(자막)`}, s.say || '');
    shows[i] = h('input', {class: 'in', value: s.show || '', 'aria-label': `${i + 1}번 장면 화면 글자`});
    return h('li', null, h('span', {class: 'no'}, i + 1), h('div', {class: 'tx', style: 'flex:1'},
      h('span', {class: 'k'}, `${SCENE_KO[s.kind] || s.kind || ''} · 말(자막)`), says[i], h('span', {class: 'k'}, '화면 글자'), shows[i]));
  }));
  const same = (a, b) => String(a || '').trim() === String(b || '').trim();
  const onGo = btns => {
    const ed = {title: F.title.value, hook: F.hook.value, scenes: sc.scenes.map((s, i) => ({say: says[i].value, show: shows[i].value}))};
    if (ed.scenes.some(x => !x.say.trim())) return toast('비어 있는 장면 말이 있어요.', 'bad');
    const changed = !same(ed.title, sc.title) || !same(ed.hook, sc.hook) || ed.scenes.some((x, i) => !same(x.say, sc.scenes[i].say) || !same(x.show, sc.scenes[i].show));
    stEditEnd(c, btns, changed ? () => POST(`/api/projects/${c.id}/script`, {script: ed}, c.bid) : null, true,
      changed ? '고친 대본으로 이어서 만들어요' : '바뀐 곳이 없어서 그대로 이어서 만들어요');
  };
  return h('div', {class: 'sdbody sdedit'},
    h('p', {class: 'small sub'}, "이 영상 제작을 멈췄어요. 고친 뒤 '진행'을 누르면 고친 대본으로 멈춘 곳부터 이어서 만들어요." +
      (p.voice ? ' 목소리까지 만든 영상은 말이 바뀐 장면만 화면을 새로 짜고, 목소리도 이어서 다시 읽어요.' : '')),
    h('div', {class: 'row2'}, h('span', null, '제목'), F.title, h('span', null, '첫 화면 글자'), F.hook),
    list, editBar(c, onGo, '진행 · 고친 대본으로 이어서 만들기'));
}
function docNow(key, p, c) {          // 그 칸이 지금 만드는 중 · 차례 기다림 · 멈춤이면 그 표시(아니면 없음)
  const j = c.job, st = ((p.stages || {})[key]) || {};
  if (c.stage === key && j && j.status === 'running') return h('div', {class: 'sdwait run'}, h('b', null, DOC_RUN[key][0]), h('span', null, DOC_RUN[key][1]), j.note ? h('span', {class: 'muted small'}, j.note) : null);
  if (c.stage === key && j) return h('div', {class: 'sdwait'}, h('b', null, '차례를 기다려요'), h('span', null, DOC_RUN[key][1]));
  if (st.state === 'failed') return h('div', {class: 'sdwait bad'}, h('b', null, '멈췄어요'), h('span', null, st.error || '편집실에서 다시 해 주세요.'));
  return null;
}
function docWait(key, p, c) {         // 아직 없을 때: 만드는 중 · 차례 기다림 · 멈춤 · 아직 전
  return docNow(key, p, c) || h('div', {class: 'sdwait'}, h('span', null, DOC_BEFORE[key]));
}
function memoParts(memo) {            // '주제 지도(날짜) · 첫 한마디: … · 까닭: … · 썸네일: …' → 칸별로
  const out = {rest: []};
  for (const part of String(memo || '').split(/ · (?=(?:첫 한마디|까닭|썸네일): )/)) {
    const m = /^(첫 한마디|까닭|썸네일): ([\s\S]*)$/.exec(part.trim());
    if (m) out[{'첫 한마디': 'hook', '까닭': 'why', '썸네일': 'thumb'}[m[1]]] = m[2].trim();
    else if (part.trim() && !/^주제 지도\([^)]*\)$/.test(part.trim())) out.rest.push(part.trim());
  }
  return out;
}
function dayKo(ymd) {                 // '2026-12-09' → '12/9(수)'
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(ymd || ''));
  if (!m) return '';
  return `${+m[2]}/${+m[3]}(${'일월화수목금토'[new Date(+m[1], +m[2] - 1, +m[3]).getDay()]})`;
}
function mdLite(text) {               // 조사 자료: # 제목 · **굵게** · - 목록만 살린다(나머지는 글자 그대로)
  return esc(text).replace(/^#{1,6}[ \t]*(.+)$/gm, '<b class="mh">$1</b>').replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/^([ \t]*)[-*] /gm, '$1• ');
}
function emph(text) { return esc(text).replace(/\*([^*\n]+)\*/g, '<b>$1</b>'); }   // 대본 화면 글자의 *강조*
function linkList(items) {            // 근거: 웹 주소(http·https)만 누를 수 있게
  return h('ol', {class: 'sdlinks'}, (items || []).map(x => {
    const name = [x.publisher, x.title].filter(Boolean).join(' · ') || x.url || '';
    return h('li', null, /^https?:\/\//i.test(String(x.url || '')) ? h('a', {href: x.url, target: '_blank', rel: 'noopener noreferrer'}, name) : name);
  }));
}
function docFold(name, title, ...kids) {  // 접어 둔 칸(다시 그려도 펼친 채로)
  return h('details', {class: 'sdfold', open: S.stOpen.has(name), ontoggle: e => { if (e.target.open) S.stOpen.add(name); else S.stOpen.delete(name); }},
    h('summary', null, title), kids);
}
function docPlan(p, c) {
  const m = memoParts(p.memo), r = p.research || {};
  const notes = String(r.notes || '').trim(), cites = r.citations || [];
  const pt = ((S.st[c.bid] || {}).bundle || {}).publish_time || '';
  const when = c.publish_at ? `${md(c.publish_at)} ${hm(c.publish_at)} 공개 예약됨` : p.plan_date ? `${dayKo(p.plan_date)} ${pt} 공개 예정`.trim() : '정한 날 없음(만든 차례대로 올려요)';
  const from = {'주제 지도': '회의에서 확정한 계획(주제 지도)', '자동 추천': '확정한 방향에 맞춰 자동으로 고른 주제'}[p.source] || p.source || '직접 만든 카드';
  const rows = [['올릴 날', when], ['주제 기둥', p.pillar], ['형식', KO_FORMAT[p.format] || p.format], ['첫 한마디', m.hook],
    ['왜 이 주제', m.why], ['썸네일 글', m.thumb ? h('span', {html: rich(m.thumb)}) : ''], ['메모', m.rest.join(' · ')], ['어디서 온 주제', from]].filter(x => x[1]);
  return h('div', {class: 'sdbody'},
    h('div', {class: 'big'}, p.title),
    h('div', {class: 'kv'}, rows.map(([k, v]) => [h('span', null, k), h('span', null, v)])),
    h('div', {class: 'sdsec'}, h('h3', null, notes ? `조사한 내용 · 근거 ${cites.length}개` : '조사한 내용'),
      notes ? [h('div', {class: 'md', html: mdLite(notes)}), cites.length ? docFold('cites', `근거 ${cites.length}개 보기`, linkList(cites)) : null] : docWait('plan', p, c)));
}
function docScript(p, c) {
  const sc = p.script;
  if (!sc || !(sc.scenes || []).length) {
    const cards = ((p.meeting_script || {}).cards) || [];
    if (!cards.length) return docWait('script', p, c);
    return h('div', {class: 'sdbody'}, h('div', {class: 'big'}, p.title),
      h('p', {class: 'muted small'}, '회의에서 확정한 대본이에요. 영상 대본으로 옮기면 장면마다 화면 글자까지 보여요.'),
      h('ol', {class: 'scn'}, cards.map((t, i) => h('li', null, h('span', {class: 'no'}, i + 1), h('div', {class: 'tx'}, h('div', {class: 'say'}, String(t)))))),
      docNow('script', p, c));
  }
  const rv = p.review || {}, vd = VERDICT_KO[rv.verdict];
  const tags = (sc.hashtags || []).map(String);
  return h('div', {class: 'sdbody'},
    h('div', {class: 'big'}, sc.title || p.title),
    sc.hook ? h('div', {class: 'hookt'}, h('span', {class: 'muted'}, '첫 화면 글자 '), h('span', {html: emph(sc.hook)})) : null,
    h('div', {class: 'row small'}, h('span', {class: 'tag'}, `장면 ${sc.scenes.length}개`),
      KO_FORMAT[sc.format || p.format] ? h('span', {class: 'tag'}, KO_FORMAT[sc.format || p.format]) : null,
      vd ? h('span', {class: 'tag ' + vd[1]}, vd[0]) : null,
      p.review_stale ? h('span', {class: 'tag warn'}, '고친 뒤 검수를 다시 받아야 해요') : null,
      sc.as_of ? h('span', {class: 'muted'}, `${sc.as_of} 기준`) : null),
    h('ol', {class: 'scn'}, sc.scenes.map((s, i) => h('li', null, h('span', {class: 'no'}, i + 1),
      h('div', {class: 'tx'}, SCENE_KO[s.kind] || s.kind ? h('span', {class: 'k'}, SCENE_KO[s.kind] || s.kind) : null,
        h('div', {class: 'say'}, s.say || ''),
        s.show ? h('div', {class: 'show'}, h('span', {class: 'muted'}, '화면 '), h('span', {html: emph(s.show)})) : null)))),
    (rv.issues || []).length ? h('div', {class: 'sdsec'}, h('h3', null, '검수에서 짚은 점'),
      h('ul', {class: 'sdiss'}, rv.issues.map(x => h('li', null, x.scene ? h('b', null, `${x.scene}번 장면 `) : null, x.problem || '',
        x.suggestion ? h('div', {class: 'muted small'}, '→ ' + x.suggestion) : null)))) : null,
    (rv.check_points || []).length ? h('div', {class: 'sdsec'}, h('h3', null, '검수 메모(참고)'), h('ul', {class: 'sdiss'}, rv.check_points.map(t => h('li', null, String(t))))) : null,
    sc.description || tags.length ? docFold('desc', '설명란 · 해시태그 보기', sc.description ? h('div', {class: 'pre'}, sc.description) : null, tags.length ? h('p', {class: 'small sub'}, tags.join(' ')) : null) : null,
    (sc.sources || []).length ? docFold('src', `대본 근거 ${sc.sources.length}개 보기`, linkList(sc.sources)) : null);
}
function docVoice(p, c) {
  const d = p.direction, v = p.voice, b = p.board || {}, st = (p.stages || {}).voice || {};
  if (!v && !(d && (d.scenes || []).length)) return docWait('voice', p, c);
  const says = ((p.script || {}).scenes || []).map(s => s.say || '');
  const wide = p.shape === 'long' ? ' wide' : '';
  return h('div', {class: 'sdbody'},
    v ? h('div', {class: 'sdsec'}, h('h3', null, `목소리${v.total ? ' · ' + dur(v.total) : ''}`),
      h('audio', {controls: true, preload: 'none', src: fileOf(c.bid, c.id, 'voice.wav', st.at), style: 'width:100%'})) : null,
    d && (d.scenes || []).length ? h('div', {class: 'sdsec'}, h('h3', null, `장면 ${d.scenes.length}개${d.style ? ' · ' + d.style : ''}${d.music ? ' · 음악 ' + (MOOD_KO[d.music] || d.music) : ''}`),
      h('div', {class: 'sdtiles' + wide}, d.scenes.map((s, i) => {
        const f = (b.files || [])[i] || s.image || '';
        const what = isFoot(s) ? sceneWhat(s) : s.visual === 'image' ? '그림' : TEMPLATE_KO[s.motion] || s.motion || '모션그래픽';
        return h('figure', {class: 'sdt'}, f ? h('img', {alt: `${i + 1}번 장면`, loading: 'lazy', src: fileOf(c.bid, c.id, f, (b.files || [])[i] ? b.at : st.at)})
          : h('div', {class: 'ph'}, s.visual === 'image' ? '그림 아직' : what),
          h('figcaption', null, h('b', null, `${i + 1} `), what, says[i] ? h('span', null, says[i]) : null));
      }))) : docWait('voice', p, c));
}
function docEdit(p, c) {
  const v = p.video, th = p.thumbs || {};
  if (!v || !v.file) return docWait('edit', p, c);
  const pick = Number.isInteger(th.chosen) ? th.chosen : th.pick;
  const wide = p.shape === 'long' ? ' wide' : '';
  return h('div', {class: 'sdbody'},
    h('video', {class: 'sdvid' + wide, controls: true, playsinline: true, preload: 'metadata', src: fileOf(c.bid, c.id, v.file, v.at)}),
    h('div', {class: 'row small'}, v.seconds ? h('span', {class: 'tag'}, `${Math.round(v.seconds)}초`) : null,
      v.music && v.music.title ? h('span', {class: 'tag'}, `음악: ${v.music.title}`) : null,
      v.ai_images ? h('span', {class: 'tag'}, `AI 그림 ${v.ai_images}장`) : null,
      (v.problems || []).length ? h('span', {class: 'tag bad'}, v.problems.join(' · ')) : null),
    (th.items || []).length ? h('div', {class: 'sdsec'}, h('h3', null, Number.isInteger(th.chosen) ? `썸네일 · ${th.chosen + 1}번으로 골랐어요` : `썸네일 후보 ${th.items.length}개 · 추천 ${(th.pick || 0) + 1}번`),
      h('div', {class: 'sdtiles th' + wide}, th.items.map((it, i) => h('figure', {class: 'sdt' + (i === pick ? ' on' : '')},
        h('img', {alt: `썸네일 후보 ${i + 1}`, loading: 'lazy', src: fileOf(c.bid, c.id, it.file, th.at)}),
        h('figcaption', null, h('b', null, `${i + 1} `), i === pick ? (Number.isInteger(th.chosen) ? '고름' : '추천') : '',
          it.design && typeof TS_NAMES !== 'undefined' && TS_NAMES[it.design] ? h('span', null, TS_NAMES[it.design]) : null))))) : null);
}
function docCheck(p, c) {
  const ch = p.checks;
  if (!ch) return docWait('check', p, c);
  const n = k => ch.filter(x => k === 'ok' ? x.ok : !x.ok && x.level === k).length;
  const st = ((p.stages || {}).check || {}).state;
  return h('div', {class: 'sdbody'},
    h('div', {class: 'row small'}, h('span', {class: 'tag ok'}, `통과 ${n('ok')}`), h('span', {class: 'tag warn'}, `참고 ${n('warn')}`), h('span', {class: 'tag bad'}, `막힘 ${n('block')}`)),
    h('ul', {class: 'checks'}, ch.map(x => h('li', null, h('span', {class: 'tag ' + (x.ok ? 'ok' : x.level === 'block' ? 'bad' : 'warn')}, x.ok ? '통과' : x.level === 'block' ? '막힘' : '참고'),
      h('b', null, x.name || ''), x.detail ? h('span', {class: 'muted small'}, x.detail) : null))),
    st === 'ready' ? h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn amb', onclick: () => { openCard(c.id, c.bid); S.card.tab = 'check'; }}, '편집실에서 검수하기')) : null);
}

/* ---------------------------------------------------------------- 성과 관리(다섯 곳 탭) */
const PF_TABS = [['youtube', '유튜브'], ['instagram', '인스타그램'], ['facebook', '페이스북'], ['tiktok', '틱톡'], ['blog', '블로그']];
const POST_KO = {posted: '올림', draft: '임시저장', failed: '실패', ready: '준비됨', '': '남음'};
MOUNT.perf = () => {
  R.pfHead = h('div', {class: 'phd'});
  R.pfTabs = h('div', {class: 'pftabs', role: 'tablist', 'aria-label': '올린 곳 고르기'});
  R.pfBody = h('div', {class: 'pfbody'});
  add(R.page, R.pfHead, R.pfTabs, R.pfBody);
  S.pfTab = S.pfTab || 'youtube';
  loadPerf();
};
async function loadPerf() { try { S.perf = {bid: S.bundle, ...(await GET('/api/performance'))}; } catch (e) { S.perf = {bid: S.bundle, error: e.message}; } paint(); }
function pfCount(rows, key) {
  const c = {posted: 0, draft: 0, failed: 0, left: 0};
  for (const r of rows) {
    if (key === 'youtube') { if (r.youtube.state === 'done') c.posted++; else c.left++; continue; }
    const x = r.share[key] || {};
    if (!x.on || (key === 'tiktok' && x.risky)) continue;
    if (x.state === 'posted') c.posted++; else if (x.state === 'draft') c.draft++; else if (x.state === 'failed') c.failed++; else c.left++;
  }
  return c;
}
PAINT.perf = () => {
  const pf = S.perf && S.perf.bid === S.bundle ? S.perf : null;
  if (!pf) { loadPerf(); return; }
  const posts = pf.posts || {rows: [], platforms: []};
  const rows = posts.rows || [];
  const jb = job('performance');
  if (S.perfJob && !jb) { S.perfJob = false; loadPerf(); }
  if (jb) S.perfJob = true;
  const tab = S.pfTab || 'youtube';
  once(R.pfHead, JSON.stringify([S.bundle, (pf.data || {}).at, jb && Math.round(jb.progress * 100)]), () => [
    h('span', {class: 'nb2'}, '5'), h('h1', null, '성과 관리'), h('span', {class: 'd'}, `${bname(S.bundle)}${(pf.data || {}).at ? ` · ${md(pf.data.at)} ${hm(pf.data.at)}에 가져온 숫자` : ' · 아직 숫자를 가져오지 않았어요'}`),
    h('span', {class: 'r'}, h('button', {type: 'button', class: 'btn pri sm', disabled: !!jb, onclick: () => act(() => POST('/api/performance/refresh'), '유튜브·인스타 숫자를 가져오는 중이에요')},
      jb ? `가져오는 중 ${pct(jb.progress)}` : '숫자 새로 가져오기'))]);
  once(R.pfTabs, JSON.stringify([tab, rows.map(r => [r.id, r.youtube.state, Object.values(r.share).map(x => x.state)])]), () => PF_TABS.map(([k, name]) => {
    const c = pfCount(rows, k);
    const plat = (posts.platforms || []).find(x => x.key === k);
    const off = k !== 'youtube' && plat && !plat.on;
    return h('button', {type: 'button', role: 'tab', 'aria-selected': String(tab === k), class: off ? 'off' : '', onclick: () => { S.pfTab = k; paint(); }},
      h('b', null, name), h('span', null, off ? '안 씀' : `올림 ${c.posted}${c.draft ? ` · 임시 ${c.draft}` : ''}${c.left ? ` · 남음 ${c.left}` : ''}${c.failed ? ` · 실패 ${c.failed}` : ''}`));
  }));
  once(R.pfBody, JSON.stringify([tab, S.bundle, pf.data && pf.data.at, rows, (pf.snapshots || []).length]), () => tab === 'youtube' ? pfYoutube(pf) : pfPlatform(tab, posts));
};
function pfYoutube(pf) {
  const ch = ((pf.data || {}).channel) || null;
  const snaps = (pf.snapshots || []).slice(-30);
  const l28 = (ch && ch.last28) || null;
  const num = (label, v, sub) => h('div', {class: 'pfn'}, h('span', null, label), h('strong', {class: 'mono'}, v === null || v === undefined ? '—' : Number(v).toLocaleString('ko-KR')), sub ? h('span', {class: 's'}, sub) : null);
  const first = snaps[0], last = snaps[snaps.length - 1];
  const delta = first && last && first !== last && last.subs !== undefined && first.subs !== undefined ? `${snaps.length}일 동안 ${last.subs - first.subs >= 0 ? '+' : ''}${last.subs - first.subs}` : '';
  const up = cardsOf(S.bundle).filter(p => p.youtube_url || p.launch_hold);
  const rec = (ch && ch.recent) || [];
  return [
    h('section', {class: 'pfnums'}, ch ? [num('구독자', ch.subs, delta), num('전체 조회수', ch.views), num('올린 영상', ch.videos),
      l28 ? num('최근 28일 조회수', l28.views) : null, l28 ? num('최근 28일 시청 시간(분)', l28.minutes) : null,
      l28 ? num('최근 28일 구독', (l28.subs_gained || 0) - (l28.subs_lost || 0), `+${l28.subs_gained || 0} · -${l28.subs_lost || 0}`) : null]
      : h('p', {class: 'small sub', style: 'padding:4px 0'}, pf.error || "아직 숫자가 없어요. '숫자 새로 가져오기'를 누르면 우리 채널 숫자와 최근 영상 성적을 가져와요.")),
    pfAnalysis(pf),
    h('div', {class: 'algrid'},
      h('div', {class: 'alcol'}, h('section', {class: 'alsec'}, h('h2', null, '우리가 올린 영상'),
        up.length ? up.slice().reverse().map(p => h('div', {class: 'lgi', style: 'background:var(--panel);border-color:var(--line)'},
          h('span', null, h('b', null, p.script_title || p.title), h('br'), h('span', {class: 'small sub'}, p.youtube_gone ? '유튜브에서 지워짐' : p.launch_hold ? '비공개로 올려 둠 · 첫 공개 묶음 기다림' : p.publish_at ? `공개 ${md(p.publish_at)} ${hm(p.publish_at)}` : '')),
          h('span', {class: 'row'}, p.youtube_url ? h('a', {class: 'btn sm', href: p.youtube_url, target: '_blank', rel: 'noopener'}, '보기') : null,
            h('button', {type: 'button', class: 'btn sm ghost', onclick: () => openCard(p.id, S.bundle)}, '편집실'))))
          : h('p', {class: 'small sub'}, '아직 올린 영상이 없어요.'))),
      h('div', {class: 'alcol'}, h('section', {class: 'alsec'}, h('h2', null, '유튜브 최근 영상 성적'),
        rec.length ? h('div', {class: 'ctbl'}, h('div', {class: 'th pft'}, h('span', null, '영상'), h('span', null, '올린 날'), h('span', null, '조회'), h('span', null, '좋아요 · 댓글')),
          rec.slice(0, 20).map(v => h('div', {class: 'tr pft'}, h('a', {href: `https://www.youtube.com/watch?v=${v.id}`, target: '_blank', rel: 'noopener', class: 'who'}, h('strong', null, v.title), h('span', null, v.short ? '쇼츠' : '롱폼')),
            h('span', {class: 'mono'}, v.published), h('span', {class: 'mono'}, Number(v.views || 0).toLocaleString('ko-KR')), h('span', {class: 'mono'}, `${v.likes || 0} · ${v.comments || 0}`))))
          : h('p', {class: 'small sub'}, '숫자를 가져오면 여기에 영상마다 조회·좋아요·댓글이 나와요.'))))];
}
/* 0.7.5 성과 분석: 우리가 만든 영상을 같은 모양(쇼츠·롱폼) 우리 채널 영상과 견주어 잘 된 편·덜 된 편·까닭(짐작)·회의 안건 */
const PFA_TAG = {top: 'ok', mid: '', low: 'bad', young: 'teal', wait: '', few: ''};
function pfAnalysis(pf) {
  const an = pf.analysis;
  if (!an) return null;
  const ours = an.ours || [];
  const cards = new Map(cardsOf(S.bundle).map(c => [c.id, c]));
  const num = v => v === null || v === undefined ? '—' : Number(v).toLocaleString('ko-KR');
  const days = x => [['첫날', x.d1], ['3일', x.d3], ['7일', x.d7]].filter(([, v]) => v !== null && v !== undefined).map(([k, v]) => `${k} ${num(v)}`).join(' · ');
  const age = x => x.mark === 'wait' ? '공개 전' : x.age === null || x.age === undefined ? '' : x.age === 0 ? '오늘 공개' : `올린 지 ${x.age}일`;
  return h('section', {class: 'alsec pfa', 'aria-labelledby': 'pfa-title'},
    h('div', {class: 'hh'}, h('h2', {id: 'pfa-title'}, '성과 분석 — 우리가 만든 영상'),
      h('span', null, an.at ? `${md(an.at)} ${hm(an.at)} 숫자 · 날마다 9시가 지나면 저절로 새로 가져와요` : '날마다 9시가 지나면 숫자를 저절로 가져와요')),
    an.wait ? h('p', {class: 'small sub'}, an.wait) : null,
    (an.notes || []).length ? h('ul', {class: 'pfnotes'}, an.notes.map(n => h('li', null, n))) : null,
    (an.agenda || []).length ? h('div', {class: 'pfagenda'},
      h('p', {class: 'small sub'}, '다음 회의 안건 — 회의실로를 누르면 회의방 입력 칸에 넣어 드려요(보내기 전에 고칠 수 있어요)'),
      an.agenda.map(a => h('div', {class: 'lgi'},
        h('span', null, h('b', null, a.title), h('br'), h('span', {class: 'small sub'}, String(a.text || '').replace('[성과 분석 안건] ', ''))),
        h('button', {type: 'button', class: 'btn sm pri', onclick: () => toMeeting(a.text)}, '회의실로')))) : null,
    ours.length ? h('div', {class: 'ctbl'},
      h('div', {class: 'th pfa'}, h('span', null, ''), h('span', null, '영상'), h('span', null, '조회'), h('span', null, '같은 모양 대비'),
        h('span', null, '평균 시청'), h('span', null, '좋아요 · 댓글'), h('span', null, '올린 뒤 조회'), h('span', null, '짐작')),
      ours.map(x => {
        const c = cards.get(x.pid);
        return h('div', {class: 'tr pfa'},
          c && c.thumb ? h('button', {type: 'button', class: 'pfth', title: '편집실에서 열기', onclick: () => openCard(c.id, S.bundle)},
            h('img', {alt: '', loading: 'lazy', src: fileOf(S.bundle, c.id, c.thumb, c.thumb_at)})) : h('span', {class: 'pfth'}),
          h('a', {class: 'who', href: `https://www.youtube.com/watch?v=${x.id}`, target: '_blank', rel: 'noopener'},
            h('strong', null, x.title), h('span', null, `${x.short ? '쇼츠' : '롱폼'} · ${age(x)}`)),
          h('span', {class: 'mono'}, num(x.views)),
          h('span', null, h('span', {class: 'tag ' + (PFA_TAG[x.mark] || ''), title: x.basis ? `올린 뒤 ${x.basis}일째 조회끼리 견줬어요` : ''},
            x.vs !== null && x.vs !== undefined ? `${x.basis ? x.basis + '일째 ' : ''}${x.vs.toFixed(1)}배 · ${x.mark_ko}` : x.mark_ko)),
          h('span', {class: 'mono'}, x.avg_pct !== null && x.avg_pct !== undefined ? `${x.avg_pct}%` : '—'),
          h('span', {class: 'mono'}, `${num(x.likes)} · ${num(x.comments)}`),
          h('span', {class: 'small'}, days(x) || '—'),
          h('span', {class: 'small sub'}, (x.why || []).join(' / ') || '—'));
      })) : null,
    ours.length && !an.stats_ok ? h('p', {class: 'small sub'}, (an.stats_note ? an.stats_note + ' ' : '') + "평균 시청 비율은 유튜브가 2~3일 뒤에 줘요. 다음에 숫자를 가져올 때 채워져요.") : null,
    ours.length ? h('p', {class: 'small sub'}, '같은 모양 대비: 올린 지 3~60일 된 우리 채널 같은 모양(쇼츠·롱폼) 영상의 가운데 조회수와 견준 값이에요(몇 년 된 영상은 조회가 오래 쌓여서 빼요). '
      + "올린 뒤 3일째·7일째 숫자가 쌓이면 같은 날 조회끼리 견줘요('7일째'로 보여요). 1.5배 이상이면 잘 됨, 0.6배 이하면 덜 됨. 짐작은 숫자로 본 추측이라 회의에서 같이 확인해요.") : null);
}
function toMeeting(text) {          // 0.7.5 '회의실로': 안건을 회의방 입력 칸에 넣어 둔다(대표님이 보고 고친 뒤 보낸다)
  S.meetDraft = {bid: S.bundle, text};
  go('meet');
}
function pfPlatform(k, posts) {
  const name = PF_TABS.find(x => x[0] === k)[1];
  const plat = (posts.platforms || []).find(x => x.key === k) || {};
  const rows = posts.rows || [];
  const c = pfCount(rows, k);
  const meta = posts.meta || {};
  const blog = posts.blog || {};
  const conn = k === 'instagram' ? (meta.linked ? `@${meta.username} 연결됨` : '연결 안 됨 · 연결 센터에서 토큰 넣기')
    : k === 'facebook' ? (meta.linked ? `${meta.page || '페이지'} (메타 연결 같이 씀)` : '연결 안 됨 · 인스타 연결과 같이 써요')
    : k === 'tiktok' ? '틱톡은 대표님이 딸깍 한 번(글 복사 · 영상 받기 · 틱톡 열기)'
    : `${(posts.settings || {}).blog_id ? `blog.naver.com/${posts.settings.blog_id}` : '블로그 아이디 없음'} · ${blog.installed ? (blog.logged_in ? '로그인됨' : '로그인 필요') : '자동 준비 전'}`;
  const how = {auto: '자동(유튜브 공개 시각에)', manual: '대표님이 직접', draft: '임시저장까지 자동', publish: '발행까지 자동'}[plat.mode] || '';
  const list = rows.filter(r => (r.share[k] || {}).on);
  return [
    h('section', {class: 'pfnums'},
      h('div', {class: 'pfn'}, h('span', null, '올림'), h('strong', {class: 'mono'}, c.posted)),
      k === 'blog' ? h('div', {class: 'pfn'}, h('span', null, '임시저장'), h('strong', {class: 'mono'}, c.draft)) : null,
      h('div', {class: 'pfn'}, h('span', null, '남음'), h('strong', {class: 'mono'}, c.left)),
      h('div', {class: 'pfn'}, h('span', null, '실패'), h('strong', {class: 'mono'}, c.failed)),
      h('div', {class: 'pfn wide'}, h('span', null, '연결 · 올리는 방식'), h('strong', null, plat.on ? how : '이 채널은 안 써요'), h('span', {class: 's'}, conn))),
    !plat.on ? h('p', {class: 'small sub', style: 'padding:12px 16px'}, `${name}은(는) 꺼져 있어요. ④ 올리기 화면 위쪽에서 켤 수 있어요.`,
      h('button', {type: 'button', class: 'btn sm', style: 'margin-left:8px', onclick: () => go('upload')}, '올리기 화면')) :
    h('div', {class: 'ctbl pfrows'},
      h('div', {class: 'th pfr'}, h('span', null, '영상'), h('span', null, '상태'), h('span', null, '언제'), h('span', null, k === 'instagram' ? '좋아요 · 댓글' : '주소')),
      list.length ? list.map(r => {
        const x = r.share[k] || {};
        const wait = k === 'blog' && plat.mode === 'draft' ? ' · 임시저장 차례' : k === 'blog' && plat.mode === 'manual' ? ' · 대표님 차례' : r.live ? ' · 올릴 차례' : ' · 유튜브 공개 뒤';
        const state = k === 'tiktok' && x.risky ? '틱톡 제외(다단계 주제)' : x.state === 'failed' ? `실패 · ${x.error || ''}` : POST_KO[x.state || ''] + (x.state ? '' : wait);
        const st = x.stats || {};
        return h('div', {class: 'tr pfr'},
          h('button', {type: 'button', class: 'who linkish', onclick: () => { S.upPick = S.bundle + ':' + r.id; go('upload'); }}, h('strong', null, r.title)),
          h('span', {class: x.state === 'failed' ? 'bad' : x.state === 'posted' ? 'ok' : ''}, state),
          h('span', {class: 'mono'}, x.at ? `${md(x.at)} ${hm(x.at)}` : '—'),
          k === 'instagram' && (st.likes !== undefined && st.likes !== null) ? h('span', {class: 'mono'}, `${st.likes} · ${st.comments ?? 0}`)
            : x.url ? h('a', {href: x.url, target: '_blank', rel: 'noopener'}, '열기') : h('span', {class: 'muted'}, '—'));
      }) : h('p', {class: 'small sub', style: 'padding:10px'}, '검사를 마친 영상이 아직 없어요.'))];
}
FOOT.perf = () => [['유튜브 숫자는 날마다 9시가 지나면 저절로 가져와요', '틱톡·블로그는 올린 기록과 주소를 모아요'], '잘 된 편·덜 된 편은 회의실로 보내 다음 안건으로'];
