/* 채널 스튜디오 0.6.3 · 회의방(2026-12-07 대표님: "회의방에서는 너하고 나하고 대화만, 자비스처럼")
   왼쪽: 채널별 회의방 · 그 채널 회의 기록 · 그 채널 영상 / 가운데: 대표님과 Claude 의 대화(사진·영상 붙이기)
   오른쪽: 업로드 계획(날짜별 주제 · 그 영상이 지금 어디까지 왔는지).
   '회의 정리 · 최종 확인' 상자와 '결정 v1' 판은 화면에서 뺐다. 방향서·정리는 Claude 가 안 보이는 곳에서 한다.
   주제 넣기·확정한 편 제작·영상 고치기·멈추기는 대화로 시키면 Claude 가 바로 하고, 된 일을 답 아래에 붙인다. */
'use strict';
S.cal = {bid: '', key: '', data: null, loading: false};

async function loadCalendar(force) {
  const st = S.state || {};
  const key = [S.bundle, st.rev, (st.projects || []).map(p => p.id + p.rev).join(',')].join('|');
  if (!force && (S.cal.loading || (S.cal.key === key && S.cal.bid === S.bundle))) return;
  S.cal.loading = true;
  try { const data = await GET('/api/calendar'); S.cal = {bid: S.bundle, key, data, loading: false}; }
  catch (e) { S.cal.loading = false; S.cal.err = e.message; }
  paint();
}

/* 왼쪽 칸: 채널별 회의방 */
const ROOM_LOOK = {ch02: ['#17221D', '#4CC38A', '#1F3A2C', '#8FE0B0', '#8FC9A6'], main: ['#231B15', '#F0A36C', '#2E2118', '#F0A36C', '#D9AE8E']};
function roomStatus(bid) {
  const st = S.st[bid] || {};
  const ms = st.meetings || [];
  if (ms.some(m => m.busy)) return '답을 쓰는 중이에요';
  const making = ((st.projects || []).filter(p => !p.archived && p.stage !== 'done' && !(p.auto || {}).hold)).length;
  if (making) return `만드는 영상 ${making}편`;
  return ms.length ? '이야기 중' : '아직 회의 전';
}
SIDE.meet = () => {
  const ids = bundleIds();
  const ms = (S.state && S.state.meetings) || [];
  const cards = cardsOf(S.bundle);
  const sig = JSON.stringify([S.bundle, S.meetingId, ids.map(b => [b, roomStatus(b)]), ms.map(m => [m.id, m.count, m.busy, m.first]),
    cards.map(c => [c.id, statusOf(c).text, Math.round(progressOf(c) * 100)])]);
  return [sig, () => [
    h('div', {class: 'binhd'}, h('h2', null, '회의방 · 채널마다 따로')),
    ids.map(b => {
      const lk = ROOM_LOOK[b] || ['#1E1E22', bcolor(b), '#2A2A2E', bcolor(b), '#B4B4BB'];
      const on = b === S.bundle;
      const busy = (((S.st[b] || {}).meetings) || []).some(m => m.busy);
      return h('button', {type: 'button', class: 'room' + (on ? ' on' : ''), style: on ? `background:${lk[0]};box-shadow:inset 3px 0 0 ${lk[1]}` : '',
        onclick: () => { if (b !== S.bundle) setScope(b); }},
        h('span', {class: 'av', style: `background:${lk[2]};color:${lk[3]}`}, bname(b).slice(0, 1)),
        h('span', {class: 'tx'}, h('span', {class: 'r1'}, h('strong', null, `${bname(b)}방`),
          busy ? h('span', {class: 'n', style: `background:${bcolor(b)}`}, '…') : null),
          h('span', {class: 's', style: on ? `color:${lk[4]}` : ''}, roomStatus(b))));
    }),
    h('div', {class: 'note3'}, '방마다 조사 자료, 결정, 말투가 따로 저장돼요. 한 방에서 한 말은 다른 채널에 섞이지 않아요.'),
    h('div', {class: 'sub3'}, h('span', null, `${bname(S.bundle)} 회의 기록`),
      h('button', {type: 'button', class: 'btn sm', onclick: newMeeting}, '+ 새 회의')),
    ms.length ? h('div', {class: 'mlist3'}, ms.map(m => h('button', {type: 'button', 'aria-current': String(m.id === S.meetingId),
      onclick: () => { S.meetingId = m.id; S.meeting = null; S.meetingRev = -1; loadMeeting(true); paint(); }},
      h('span', {class: 't'}, m.first || '(아직 말 없음)'), h('span', {class: 'm'}, `${md(m.created_at)} · ${m.count}마디${m.busy ? ' · 답 쓰는 중' : ''}`))))
      : h('div', {class: 'empty', style: 'padding:14px'}, '아직 회의가 없어요.'),
    h('div', {class: 'sub3'}, h('span', null, `${bname(S.bundle)} 영상`)),
    cards.length ? cards.map(c => {
      const s = statusOf(c), p = progressOf(c);
      return h('button', {type: 'button', class: 'mv', onclick: () => openCard(c.id, S.bundle)},
        h('span', {class: 'l1'}, h('span', {style: `color:${ST_COLOR[s.kind]}`}, s.text), h('b', null, pct(p))),
        h('span', {class: 'tt'}, c.script_title || c.title),
        h('span', {class: 'bar3'}, h('i', {style: `width:${pct(p)};background:${c.stage === 'done' ? 'var(--ok)' : s.kind === 'you' ? 'var(--amb)' : 'var(--teal)'}`})));
    }) : h('div', {class: 'empty', style: 'padding:14px'}, '아직 영상이 없어요.')]];
};
FOOT.meet = () => [['말로 시키면 바로 해요: 계획 넣기 · \'12/9 거 제작 들어가자\' · 영상 고치기 · 멈추기', '확정한 편만 만들어요'], '사진·영상은 📎로 붙여요'];

/* 가운데: 대화 */
MOUNT.meet = () => {
  R.mtHead = h('div', {class: 'phd'});
  R.chat = h('div', {class: 'mchat', 'aria-live': 'polite'});
  R.picRef = h('div', {class: 'row small hide', style: 'padding:6px 14px 0'});
  R.sayBox = h('textarea', {rows: '2', 'aria-label': '회의에서 할 말'});
  R.sayBox.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); say(); } });
  R.picBtn = h('button', {type: 'button', class: 'btn', style: 'height:40px', title: '말씀하신 내용을 그림으로 그려 보여 드려요(제미니)', onclick: () => picture()}, '그림으로');
  R.sayBtn = h('button', {type: 'button', class: 'send', 'aria-label': '보내기', onclick: () => say()}, '↑');
  R.att = attachBox(ensureMeeting, () => S.bundle, () => {});
  R.cal = h('section', {class: 'mdec mcal', 'aria-labelledby': 'cal-title'});
  add(R.page, h('div', {class: 'mroom'},
    h('section', {class: 'mcol', 'aria-labelledby': 'chat-title'}, R.mtHead, R.chat, R.picRef, R.att.el,
      h('div', {class: 'cin'}, R.att.input, R.att.button, R.sayBox, R.picBtn, R.sayBtn)),
    R.cal));
  if (!S.meetingId) pickMeeting();
  loadMeeting(true);
  loadCalendar(true);
};
PAINT.meet = () => {
  const ms = (S.state && S.state.meetings) || [];
  if (!S.meetingId && ms.length) { S.meetingId = ms[0].id; S.meetingRev = -1; }
  const row = ms.find(m => m.id === S.meetingId);
  if (row && row.rev !== S.meetingRev) loadMeeting(false);
  const mt = S.meeting && S.meeting.id === S.meetingId ? S.meeting : null;
  const name = bname(S.bundle);
  const other = bundleIds().filter(b => b !== S.bundle).map(bname)[0];
  const delArmed = !!row && S.armed === 'mdel:' + row.id;
  const eff = (S.state && S.state.meeting_effort) || 'high';
  const effs = (S.state && S.state.meeting_efforts) || [];
  once(R.mtHead, JSON.stringify([name, S.meetingId, row && row.count, row && row.busy, mt && mt.report_id, delArmed, eff, effs.length]), () => [
    h('span', {class: 'nb2'}, '2'), h('h1', {id: 'chat-title'}, `${name} 회의방`),
    h('span', {class: 'd'}, row ? `${md(row.created_at)} 시작 · ${row.count}마디` : '아직 회의가 없어요'),
    row && row.busy ? h('span', {class: 'tag teal'}, '답을 쓰는 중') : null,
    h('span', {class: 'r'},
      /* 0.6.4: 생각 깊이. 깊을수록 답이 똑똑해지지만 느려지고 Claude 사용료가 늘어요 */
      effs.length ? h('label', {class: 'small muted', title: '깊을수록 더 오래 생각해서 똑똑하게 답해요. 대신 답이 느려지고 Claude 사용료가 늘어요(최고는 1~3분 걸릴 수 있어요)'},
        '생각 깊이 ', h('select', {class: 'in sm', 'aria-label': '회의방 생각 깊이', onchange: e => setEffort(e.target.value)},
          effs.map(x => h('option', {value: x.id, selected: x.id === eff ? '' : null}, x.name)))) : null,
      mt && mt.report_id ? h('button', {type: 'button', class: 'btn sm ghost', onclick: () => go('research')}, `조사 보고서 ${mt.report_id}`) : null,
      row ? h('button', {type: 'button', class: 'btn sm ' + (delArmed ? 'amb' : 'ghost'), disabled: !!row.busy,
        title: '이 회의를 통째로 지워요(PC의 휴지통 폴더에 남아요). 확정한 방향과 회의로 만든 영상은 그대로예요',
        onclick: () => delMeeting(row.id)}, delArmed ? '한 번 더 누르면 지워요' : '회의 지우기') : null)]);
  R.sayBox.placeholder = `${name}에 대해 말해 주세요` + (other ? ` · ${other} 이야기는 ${other}방에서` : '') + ' (Enter 보내기 · Shift+Enter 줄바꿈)';
  if (S.meetDraft && S.meetDraft.bid === S.bundle) {      // 0.7.5 성과 분석 '회의실로': 안건을 입력 칸에 넣어 둔다(보내기 전에 고칠 수 있게)
    R.sayBox.value = S.meetDraft.text; S.meetDraft = null;
    setTimeout(() => { R.sayBox.focus(); R.sayBox.setSelectionRange(R.sayBox.value.length, R.sayBox.value.length); }, 0);
  }
  const msgs = (mt && mt.messages) || [];
  const atBottom = R.chat.scrollHeight - R.chat.scrollTop - R.chat.clientHeight < 80;
  const last = msgs.length ? msgs[msgs.length - 1] : null;
  const sig = JSON.stringify([S.meetingId, S.meetingRev, msgs.length, mt && mt.busy, ms.length, S.picRef || '',
    last ? [last.at, (last.done || []).length, !!last.working, (last.held || []).length] : 0]);
  const changed = once(R.chat, sig, () => [
    msgs.length ? msgs.map(m => {
      if (m.role !== 'user' && m.role !== 'assistant') return h('div', {class: 'mbub sys'}, m.text);
      if (m.picture) return picMsg(m);
      const lines = String(m.text || '').split('\n');
      const refs = lines.filter(l => l.trim().startsWith('[참고]'));
      const body = lines.filter(l => !l.trim().startsWith('[참고]')).join('\n');
      return h('div', {class: 'mbub ' + (m.role === 'user' ? 'me' : 'ai')},
        m.via === 'jarvis' ? h('span', {class: 'tag teal', style: 'margin-bottom:6px', title: '자비스(대표님 PC의 비서)가 대표님 말을 전해 왔어요'}, '자비스로 전한 말') : null,
        body ? h('div', {html: rich(body)}) : null,
        chatFiles(S.meetingId, S.bundle, m.files), pickButtons(m, S.bundle),
        refs.length ? h('span', {class: 'ref'}, refs.join(' ')) : null,
        m.working ? h('span', {class: 'did run'}, '말씀하신 일을 하는 중이에요…') : null,
        (m.done || []).length ? h('span', {class: 'did'}, m.done.map(x => h('span', null, x))) : null,
        (m.held || []).length ? h('span', {class: 'row', style: 'margin-top:6px'},       /* 0.7.5 자비스로 온 말의 할 일 */
          h('button', {type: 'button', class: 'btn sm pri', disabled: !!(mt && mt.busy), onclick: () => heldRun(m.at, true)}, '이대로 하기'),
          h('button', {type: 'button', class: 'btn sm ghost', onclick: () => heldRun(m.at, false)}, '안 하기')) : null,
        m.role === 'assistant' && (m.effort || m.looked || m.model_note) ? h('span', {class: 'small muted', style: 'display:block;margin-top:6px;font-size:11px'},
          [m.model, m.effort ? `생각 ${m.effort}` : '', m.looked ? `찾아본 것: ${m.looked}` : ''].filter(Boolean).join(' · ')
          + (m.model_note ? ` · ${m.model_note}` : '')) : null);
    }) : h('div', {class: 'mbub sys'}, ms.length ? '회의를 고르면 내용이 보여요.'
      : '아래에 말씀하시면 회의가 시작돼요. 주제·날짜를 정하면 오른쪽 계획에 넣고, \'12/9 거 제작 들어가자\'처럼 말씀하신 편만 만들어요.'),
    mt && mt.busy ? h('div', {class: 'mbub sys'}, '답을 쓰는 중이에요…') : null]);
  if (changed && (atBottom || S.meetScroll !== S.meetingId)) { R.chat.scrollTop = R.chat.scrollHeight; S.meetScroll = S.meetingId; }
  if (changed) autoPick(S.bundle, msgs);   // 0.7.3: 후보가 다 만들어지면 고르기 화면으로 바로
  R.sayBtn.disabled = !!(mt && mt.busy);
  R.picBtn.disabled = !S.meetingId || !!(mt && mt.busy);
  R.picRef.classList.toggle('hide', !S.picRef);
  if (S.picRef) once(R.picRef, 'pic:' + S.picRef, () => [h('span', {class: 'tag teal'}, `${S.picRef} 그림을 고쳐요`),
    h('button', {type: 'button', class: 'btn sm ghost', onclick: () => { S.picRef = ''; paint(); }}, '취소')]);
  paintCalendar();
};
/* 오른쪽: 업로드 계획(날짜별 주제 · 그 영상이 어디까지 왔는지) */
const CAL_TAG = {plan: ['계획', ''], make: ['', 'teal'], check: ['', 'warn'], hold: ['멈춤', 'bad'], done: ['', 'ok']};
function paintCalendar() {
  loadCalendar(false);
  const c = S.cal.bid === S.bundle ? S.cal.data : null;
  const items = (c && c.items) || [];
  const cards = new Map(cardsOf(S.bundle).map(x => [x.id, x]));
  const sig = JSON.stringify([S.bundle, items, [...cards.values()].map(x => [x.id, Math.round(progressOf(x) * 100), statusOf(x).text])]);
  once(R.cal, sig, () => {
    const today = c ? c.today : '';
    const week = d => { const t = new Date(d + 'T00:00:00'); const m = new Date(t); m.setDate(t.getDate() - ((t.getDay() + 6) % 7)); return m.toISOString().slice(0, 10); };
    const thisWeek = today ? week(today) : '';
    const groups = new Map();
    for (const it of items) { const k = week(it.date); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(it); }
    const name = k => { if (k === thisWeek) return '이번 주'; const n = Math.round((new Date(k) - new Date(thisWeek)) / 6048e5); return n === 1 ? '다음 주' : n < 0 ? '지난 주' : `${md(k)} 주`; };
    const upcoming = items.filter(x => x.date >= today && x.state !== 'done').length;
    return [
      h('div', {class: 'hd3'}, h('h2', {id: 'cal-title'}, `${bname(S.bundle)} 업로드 계획`),
        h('span', {class: 'r'}, c ? `앞으로 ${upcoming}편 · 매일 ${c.time}` : '불러오는 중…')),
      items.length ? [...groups.entries()].map(([k, list]) => h('div', {class: 'blk3 calwk'}, h('h3', null, name(k)),
        list.map(it => {
          const card = it.pid ? cards.get(it.pid) : null;
          const [label, cls] = CAL_TAG[it.state] || ['', ''];
          const d = new Date(it.date + 'T00:00:00');
          const pr = card && it.state === 'make' ? progressOf(card) : null;
          return h(it.pid ? 'button' : 'div', {type: it.pid ? 'button' : null, class: 'calrow' + (it.date === today ? ' today' : '') + (it.date < today ? ' past' : ''),
            onclick: it.pid ? () => openCard(it.pid, S.bundle) : null, title: it.pid ? '누르면 편집실에서 열어요' : (it.note || '')},
            h('span', {class: 'dt'}, h('b', null, `${d.getMonth() + 1}/${d.getDate()}`), h('span', null, '일월화수목금토'[d.getDay()])),
            h('span', {class: 'tx'}, h('span', {class: 't'}, it.title),
              it.hook ? h('span', {class: 's'}, `첫 한마디: ${it.hook}`) : null,
              pr !== null ? h('span', {class: 'bar3'}, h('i', {style: `width:${pct(pr)};background:var(--teal)`})) : null),
            h('span', {class: 'tag ' + cls}, label || it.label));
        })))
        : h('div', {class: 'blk3'}, h('span', {class: 'muted small'}, c ? '아직 계획이 없어요. 대화에서 \'12/9에는 강남 이야기 올리자\'처럼 말씀하시면 여기에 넣어요.' : '불러오는 중이에요…')),
      h('div', {class: 'blk3'}, h('span', {class: 'small sub'}, '여기에 있는 편 가운데 대본까지 확정하고 \'제작 들어가자\' 하신 편만 만들어요. 누르면 그 영상을 열어요.'))];
  });
}

/* 예전 회의실의 말하기·그림·새 회의(그대로) */
async function picture() {
  const text = R.sayBox.value.trim();
  if (!text || !S.meetingId) return toast('어떤 그림을 원하시는지 적고 눌러 주세요.', 'bad');
  R.sayBox.value = '';
  const ref = S.picRef || ''; S.picRef = '';
  if (S.meeting) { S.meeting.messages = (S.meeting.messages || []).concat([{role: 'user', text: (ref ? '(그림 고치기) ' : '(그림 요청) ') + text}]); S.meeting.busy = true; }
  const r = await act(() => POST(`/api/meeting/${S.meetingId}/picture`, {text, ref}), '그림을 그리는 중이에요(30초쯤)');
  if (!r) R.sayBox.value = text;
}
function picMsg(m) {
  const cards = ((S.state && S.state.projects) || []).filter(p => !p.archived && p.stage !== 'done');
  const pick = h('select', {class: 'in sm', 'aria-label': '쓸 영상 카드'}, cards.map(c => h('option', {value: c.id}, (c.script_title || c.title).slice(0, 24))));
  const scene = h('input', {class: 'in sm mono', type: 'number', min: '1', value: '1', style: 'width:64px', 'aria-label': '장면 번호'});
  const src = `/files/${S.meetingId}/${m.picture}?b=${encodeURIComponent(S.bundle)}`;
  return h('div', {class: 'mbub ai pic'}, h('div', null, m.text),
    h('a', {href: src, target: '_blank', rel: 'noopener'}, h('img', {alt: '회의에서 그린 그림', loading: 'lazy', src})),
    h('div', {class: 'row small'},
      h('button', {type: 'button', class: 'btn sm', onclick: () => { S.picRef = m.picture; R.sayBox.focus(); R.sayBox.placeholder = '이 그림을 어떻게 고칠지 적고 "그림으로"를 누르세요'; paint(); }}, '이 그림 고치기'),
      cards.length ? [pick,
        h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST(`/api/meeting/${S.meetingId}/picture/use`, {name: m.picture, pid: pick.value, use: 'thumb'}), '그 카드의 썸네일로 넣었어요')}, '썸네일로 쓰기'),
        scene, h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST(`/api/meeting/${S.meetingId}/picture/use`, {name: m.picture, pid: pick.value, use: 'scene', scene: Math.max(0, +scene.value - 1)}), '그 장면 그림으로 넣었어요')}, '장면으로 쓰기')] : null));
}
/* 0.5.9: 회의 통째로 지우기(두 번 눌러 확인). 지운 회의는 PC의 meetings\_deleted 폴더에 남는다 */
async function delMeeting(mid) {
  if (S.armed !== 'mdel:' + mid) {
    S.armed = 'mdel:' + mid; paint();
    setTimeout(() => { if (S.armed === 'mdel:' + mid) { S.armed = ''; paint(); } }, 6000);
    return;
  }
  S.armed = '';
  const r = await act(() => POST(`/api/meeting/${mid}/delete`), '회의를 지웠어요');
  if (!r) return;
  const left = (r.meetings || []).filter(m => m.id !== mid);
  if (S.state) S.state.meetings = left;
  const C = S.chat[S.bundle];
  if (C && C.mid === mid) { C.mid = ''; C.data = null; C.rev = -1; }
  S.meetingId = left.length ? left[0].id : null; S.meeting = null; S.meetingRev = -1;
  await poll();
  if (S.meetingId) loadMeeting(true);
  paint();
}
/* 0.7.5: 자비스로 전해 온 말에 Claude 가 적어 둔 할 일 — 대표님이 '이대로 하기' 또는 '안 하기' */
async function heldRun(at, run) {
  const r = await act(() => POST(`/api/meeting/${S.meetingId}/held`, {at, run}), run ? '말씀하신 일을 시작했어요' : '하지 않기로 했어요');
  if (r) { S.meetingRev = -1; await poll(); loadMeeting(true); }
}
/* 0.6.4: 회의방 생각 깊이 바꾸기(이 채널 회의방에 바로 적용) */
async function setEffort(v) {
  const r = await act(() => POST('/api/settings', {meeting_effort: v}), '생각 깊이를 바꿨어요');
  if (r && S.state) { S.state.meeting_effort = v; paint(); }
}
async function newMeeting() {
  const m = await act(() => POST('/api/meeting/new', {report_id: ''}));
  if (m && m.id) { S.meetingId = m.id; S.meeting = m; S.meetingRev = -1; await poll(); }
}
async function ensureMeeting() {          // 사진을 먼저 붙여도 회의가 없으면 새로 연다
  if (S.meetingId) return S.meetingId;
  const m = await POST('/api/meeting/new', {report_id: ''});
  if (!m || !m.id) throw new Error('회의를 열지 못했어요.');
  S.meetingId = m.id; S.meeting = m; S.meetingRev = -1;
  return m.id;
}
async function say() {
  const text = R.sayBox.value.trim();
  if (R.att.busy()) return toast('파일을 올리는 중이에요. 다 올라가면 보내 주세요.', 'bad');
  if (!text && !R.att.items.some(x => x.file)) return;
  if (!S.meetingId) {
    try { await ensureMeeting(); } catch (e) { return toast(e.message, 'bad'); }
  }
  const files = R.att.take();
  R.sayBox.value = '';
  if (S.meeting) { S.meeting.messages = (S.meeting.messages || []).concat([{role: 'user', text, files}]); S.meeting.busy = true; }
  const r = await act(() => POST(`/api/meeting/${S.meetingId}/say`, {text, files}));
  if (!r) { R.sayBox.value = text; R.att.restore(files); }
}
