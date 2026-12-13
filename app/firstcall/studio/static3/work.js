/* 채널 스튜디오 0.5.1 · 작업 카드(편집실)·단계별 목록·조사(터지는 공식)·성과·영상 설정.
   app.js 다음에 읽는다(같은 도구 h, S, R, api, act, paint, go 를 쓴다). */
'use strict';
const SHAPE_KO = {short: '세로 쇼츠', long: '가로 롱폼'};
const TEMPLATE_KO = {none: '그림만', keyword: '큰 글자', counter: '숫자 올라가기', chat: '카톡 대화', compare: 'X·O 비교',
  steps: '순서', checklist: '체크리스트', scale: '단계 막대', quiz: '퀴즈', warning: '경고·반전', cta: '마무리(채널)'};
const CAMERA_KO = {zoom_in: '다가가기', zoom_out: '물러나기', pan_left: '왼쪽으로', pan_right: '오른쪽으로', pan_up: '위로', pan_down: '아래로', still: '멈춤'};
const SFX_KO = {whoosh: '휙', pop: '뿅', ding: '띵', boom: '쿵', tick: '딸깍', buzz: '삑(틀림)', riser: '올라가는 소리', none: '없음'};
const MOOD_KO = {bright: '밝고 경쾌', calm: '잔잔', tense: '긴장', warm: '따뜻', dramatic: '반전·웅장'};
const ST_KO = {idle: '대기', running: '만드는 중', ready: '확인 기다림', approved: '좋아요', failed: '멈춤'};
const STAGE_TITLE = {plan: '기획(자료 조사)', script: '대본', voice: '장면·목소리(연출안)', edit: '자동 편집(영상·썸네일)', check: '마무리 검사', schedule: '올리기'};
// 0.7.2 장면 종류 이름: 대표님이 찍은 영상 장면은 '내 영상 0:12'
function clipClock(t) { const s = Math.max(0, Math.round(Number(t) || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }
function isFoot(s) { return !!(s && s.visual === 'footage' && s.clip); }
function sceneWhat(s, short) {
  if (isFoot(s)) return short ? '내 영상' : `내 영상 ${clipClock(s.clip_start)}`;
  if (s && s.visual === 'image') return s.image ? '그림' : '그림(못 그림)';
  return TEMPLATE_KO[(s || {}).motion] || (s || {}).motion || '모션그래픽';
}
const HIDDEN = ['card', 'stage', 'research', 'perf'];
S.card = {id: '', bid: '', data: null, rev: -1, scene: null, open: {}, ticks: {}, thumb: null, preview: null};

function fileUrl(pid, name, bust) {
  return `/files/${pid}/${name}?b=${encodeURIComponent(S.bundle)}` + (bust ? `&t=${encodeURIComponent(bust)}` : '');
}
function cardRow(id) { return ((S.state && S.state.projects) || []).find(p => p.id === id); }
function cardJob(id) { return ((S.state && S.state.jobs) || []).find(j => j.ref === id && ['queued', 'running'].includes(j.status)); }
function openCard(id, bid) {          // bid: 그 영상의 채널(두 채널을 같이 볼 때 다른 채널 영상을 누르면 그 채널로 바꿔서 연다)
  if (!id) return;
  if (bid && bid !== S.bundle) useBundle(bid);
  if (S.scope !== 'all' && S.scope !== S.bundle) { S.scope = S.bundle; store('scope', S.scope); }
  S.card = {id, bid: S.bundle, data: null, rev: -1, scene: null, open: {}, ticks: {}, thumb: null, preview: null};
  go('card'); loadCard(true);
}
async function loadCard(force) {
  const c = S.card; if (!c.id) return;
  const row = cardRow(c.id);
  if (!force && row && row.rev === c.rev && c.data) return;
  try { c.data = await GET('/api/projects/' + c.id); c.rev = row ? row.rev : -1; } catch (e) { toast(e.message, 'bad'); }
  paint();
}
function openStage(s) {               // 0.5.2: 다섯 단계 줄의 칸을 누르면 그 화면으로
  go(s.tab || 'stage');
}
function delBtn(id, bid, label, after) {   // 0.5.2: 영상 카드 지우기(두 번 눌러야 지운다). 지운 카드는 PC의 _deleted 폴더에 남는다
  const key = 'del:' + bid + ':' + id;
  const armed = S.armed === key;
  return h('button', {type: 'button', class: 'btn sm ' + (armed ? 'amb' : 'ghost') + ' delbtn',
    title: '이 영상 카드를 지워요(만드는 중이면 멈춰요). 유튜브에 올린 영상은 못 지워요.',
    onclick: e => {
      e.stopPropagation();
      if (!armed) { S.armed = key; toast('한 번 더 누르면 이 영상 카드를 지워요(만드는 중이면 멈춰요).', 'bad');
        setTimeout(() => { if (S.armed === key) { S.armed = ''; paint(); } }, 6000); paint(); return; }
      S.armed = '';
      act(() => POST(`/api/projects/${id}/delete`, {}, bid).then(() => { if (after) after(); }), '영상 카드를 지웠어요');
    }}, armed ? '한 번 더 누르면 삭제' : (label || '삭제'));
}
function tagFor(state) { return h('span', {class: 'tag ' + ({approved: 'ok', ready: 'warn', failed: 'bad', running: 'teal'}[state] || '')}, ST_KO[state] || state); }
function keepTyping() { const f = document.activeElement; return f && R.page.contains(f) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(f.tagName); }

/* ---------------------------------------------------------------- 단계별 목록(9단계 바에서 누름) */
MOUNT.stage = () => { R.stList = h('div', {class: 'card'}); R.stNew = h('div', {class: 'card'}); add(R.page, R.stList, R.stNew); paintNewCard(); };
PAINT.stage = () => {
  const key = S.stageKey || 'plan';
  const cards = ((S.state && S.state.projects) || []).filter(p => !p.archived && (p.stage === key || (p.states || {})[key] === 'running'));
  clear(R.stList, h('div', {class: 'row'}, h('h2', {'data-en': 'STAGE'}, `${STAGE_TITLE[key] || key} 단계에 있는 영상`), h('span', {class: 'muted small'}, `${cards.length}편`)),
    cards.length ? h('div', {class: 'grid3'}, cards.map(c => cardTile(c))) : h('div', {class: 'empty'}, '이 단계에 있는 영상이 없어요.'));
};
function cardTile(c) {
  return h('button', {type: 'button', class: 'card ctile', onclick: () => openCard(c.id)},
    h('b', null, c.script_title || c.title),
    h('div', {class: 'chips'}, STAGE_KEYS.map(k => h('i', {class: (c.states || {})[k] || '', title: stageName(k)}))),
    h('div', {class: 'row small'}, h('span', {class: 'tag'}, SHAPE_KO[c.shape] || '세로 쇼츠'), h('span', {class: 'muted'}, stageName(c.stage)),
      c.auto && c.auto.hold ? h('span', {class: 'tag bad'}, '멈춤') : c.auto && c.auto.on ? h('span', {class: 'tag teal'}, '자동') : null));
}
function paintNewCard() {
  const t = h('input', {class: 'in', placeholder: '영상 주제(예: 물 하루 2L, 진짜 다 마셔야 할까?)', style: 'flex:1;min-width:220px', 'aria-label': '새 영상 주제'});
  const f = h('select', {class: 'in', 'aria-label': '형식'}, Object.entries({qa: '질문과 답', checklist: '체크리스트', myth: '오해와 사실'}).map(([k, v]) => h('option', {value: k}, v)));
  const main = ((S.state && S.state.settings) || {}).main_shape || 'short';
  const sh = h('select', {class: 'in', 'aria-label': '영상 형태'}, h('option', {value: 'short', selected: main === 'short'}, '세로 쇼츠'), h('option', {value: 'long', selected: main !== 'short'}, '가로 롱폼'));
  clear(R.stNew, h('h2', {'data-en': 'NEW'}, '새 영상 카드'), h('div', {class: 'row'}, t, f, sh,
    h('button', {type: 'button', class: 'btn pri', onclick: async () => {
      if (!t.value.trim()) return toast('주제를 적어 주세요.', 'bad');
      const p = await act(() => POST('/api/projects', {title: t.value.trim(), format: f.value, shape: sh.value}), '카드를 만들었어요');
      if (p && p.id) openCard(p.id);
    }}, '만들기')),
    h('h2', {'data-en': 'MY FOOTAGE', style: 'margin-top:10px'}, '내가 찍은 영상 올리기'),
    h('p', {class: 'muted small'}, '올리면 받아쓰기 → 말 없는 곳·NG·군말 자르기 → 자막 → 전화번호·번호판 흐리게 → 썸네일까지 알아서 해요. 롱폼이면 쇼츠도 뽑아요.'),
    uploadRow());
}
function uploadRow() {
  const t = h('input', {class: 'in', placeholder: '영상 제목(나중에 바꿔도 돼요)', style: 'flex:1;min-width:180px', 'aria-label': '내 영상 제목'});
  const sh = h('select', {class: 'in', 'aria-label': '영상 형태'}, h('option', {value: 'long'}, '가로 롱폼'), h('option', {value: 'short'}, '세로 쇼츠'));
  const f = h('input', {type: 'file', accept: 'video/*', class: 'in', 'aria-label': '영상 파일'});
  const bar = h('div', {class: 'bar hide'}, h('i', {style: 'width:0%'}));
  const btn = h('button', {type: 'button', class: 'btn pri', onclick: async () => {
    const file = f.files && f.files[0];
    if (!file) return toast('영상 파일을 골라 주세요.', 'bad');
    btn.disabled = true;
    const p = await act(() => POST('/api/footage/new', {title: t.value.trim() || file.name.replace(/\.[^.]+$/, ''), shape: sh.value}));
    if (!p || !p.id) { btn.disabled = false; return; }
    bar.classList.remove('hide');
    try { await putFile(p.id, file, x => { bar.firstChild.style.width = pct(x); }); toast('다 올렸어요. 자동 편집을 시작했어요', 'ok'); openCard(p.id); }
    catch (e) { toast(e.message, 'bad'); }
    btn.disabled = false;
  }}, '올리고 자동 편집');
  return h('div', null, h('div', {class: 'row'}, t, sh, f, btn), bar);
}
function putFile(pid, file, onp) {
  return new Promise((ok, no) => {
    const x = new XMLHttpRequest();
    x.open('PUT', `/api/footage/${pid}/file?name=${encodeURIComponent(file.name)}`);
    x.setRequestHeader('X-Studio', '1'); x.setRequestHeader('X-Bundle', S.bundle);
    x.upload.onprogress = e => { if (e.lengthComputable) onp(e.loaded / e.total); };
    x.onload = () => { let d = null; try { d = JSON.parse(x.responseText); } catch (e) { d = null; }
      if (x.status >= 200 && x.status < 300) ok(d); else no(new Error((d && d.error) || `올리기 실패(${x.status})`)); };
    x.onerror = () => no(new Error('올리다가 끊겼어요. 와이파이를 확인하고 다시 올려 주세요.'));
    x.send(file);
  });
}

/* ---------------------------------------------------------------- 작업 카드(편집실) */
MOUNT.card = () => {
  R.cHead = h('div', {class: 'card'}); R.cLive = h('div', {class: 'card livebox hide'}); R.cBody = h('div', {class: 'cbody'});
  add(R.page, R.cHead, R.cLive, R.cBody);
};
PAINT.card = () => {
  const c = S.card;
  const row = cardRow(c.id);
  if (row && row.rev !== c.rev) loadCard(false);
  const p = c.data;
  if (!p) { clear(R.cHead, h('div', {class: 'empty'}, c.id ? '불러오는 중이에요…' : '영상을 골라 주세요.')); clear(R.cBody); return; }
  paintCardHead(p); paintLive(p);
  if (keepTyping()) return;
  clear(R.cBody, STAGE_KEYS.map(k => stageBlock(p, k)), p.direction && c.scene !== null ? sceneEditor(p) : null);
};
function paintCardHead(p) {
  const sc = p.script || {};
  const a = p.auto || {};
  const canShape = !(p.stages.voice.state === 'approved' || p.video);
  const onYoutube = !!((p.upload || {}).youtube_id && !(p.upload || {}).gone);
  clear(R.cHead,
    h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn sm ghost', onclick: () => history.length > 1 && S.prevTab ? go(S.prevTab) : go('live')}, '← 목록'),
      h('h2', {style: 'font-size:16px'}, sc.title || p.title), h('span', {class: 'tag'}, p.id)),
    h('div', {class: 'chips big'}, STAGE_KEYS.map(k => h('button', {type: 'button', class: 'chipbtn ' + (p.stages[k].state || ''),
      onclick: () => { S.card.open[k] = true; paint(); const el = document.getElementById('blk-' + k); if (el) el.scrollIntoView({behavior: 'smooth'}); }},
      h('i', null), stageName(k)))),
    h('div', {class: 'row small'},
      h('span', {class: 'muted'}, '형태'),
      canShape ? h('select', {class: 'in sm', 'aria-label': '영상 형태', onchange: e => act(() => POST(`/api/projects/${p.id}/shape`, {shape: e.target.value}).then(d => { S.card.data = d; }), '형태를 바꿨어요')},
        Object.entries(SHAPE_KO).map(([k, v]) => h('option', {value: k, selected: (p.shape || 'short') === k}, v)))
        : h('span', {class: 'tag'}, SHAPE_KO[p.shape] || '세로 쇼츠'),
      h('span', {class: 'muted'}, '자동 제작'),
      h('button', {type: 'button', class: 'btn sm ' + (a.on ? 'pri' : ''), onclick: () => act(() => POST(`/api/projects/${p.id}/auto`, {on: !a.on}), a.on ? '이 카드의 자동 제작을 껐어요' : '자동으로 이어서 만들어요')}, a.on ? '켜짐' : '꺼짐'),
      a.hold ? h('span', {class: 'tag bad'}, '멈춘 까닭: ' + a.hold) : null,
      p.shape === 'long' && p.script ? h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST(`/api/projects/${p.id}/shorts`), '쇼츠로 뽑을 구간을 고르는 중이에요')}, '쇼츠 뽑기') : null,
      (p.shorts || []).length ? h('span', {class: 'muted'}, `뽑은 쇼츠 ${p.shorts.length}개`) : null,
      h('span', {style: 'margin-left:auto'}),
      onYoutube ? null : h('button', {type: 'button', class: 'btn sm', onclick: () => { S.card.restart = !S.card.restart; paint(); }}, S.card.restart ? '다시 만들기 닫기' : '방향 다시 잡고 새로 제작'),
      onYoutube ? null : h('button', {type: 'button', class: 'btn sm ghost', onclick: () => {
        if (S.armed !== 'del:' + p.id) { S.armed = 'del:' + p.id; toast('한 번 더 누르면 이 영상 카드를 지워요(만드는 중이면 멈춰요).', 'bad'); setTimeout(() => { if (S.armed === 'del:' + p.id) S.armed = ''; }, 6000); return; }
        S.armed = ''; act(() => POST(`/api/projects/${p.id}/delete`).then(() => { S.card = {id: null, data: null, rev: -1, scene: null, open: {}, ticks: {}, thumb: null, preview: null}; go('live'); }), '영상 카드를 지웠어요'); }}, '삭제'),
      h('button', {type: 'button', class: 'btn sm ghost', onclick: () => act(() => POST(`/api/projects/${p.id}/archive`, {archived: !p.archived}), p.archived ? '꺼냈어요' : '보관했어요')}, p.archived ? '꺼내기' : '보관')),
    S.card.restart && !onYoutube ? restartForm(p) : null);
}
function restartForm(p) {
  const title = h('input', {class: 'in', value: p.title || '', 'aria-label': '제목(주제)', style: 'width:100%'});
  const memo = h('textarea', {class: 'in', rows: '3', style: 'width:100%;height:auto;padding:8px', placeholder: '이번 영상의 방향(무엇을, 어떤 각도로, 꼭 넣을 것·뺄 것)'}, p.memo || '');
  const fmt = h('select', {class: 'in sm', 'aria-label': '대본 형식'}, Object.entries({qa: '질문과 답', checklist: '체크리스트', myth: '오해와 사실'}).map(([k, v]) => h('option', {value: k, selected: p.format === k}, v)));
  const shape = h('select', {class: 'in sm', 'aria-label': '영상 형태'}, Object.entries(SHAPE_KO).map(([k, v]) => h('option', {value: k, selected: (p.shape || 'short') === k}, v)));
  const keep = p.meeting_script ? h('input', {type: 'checkbox', 'aria-label': '회의에서 확정한 대본 그대로 쓰기'}) : null;
  return h('div', {class: 'card', style: 'margin-top:8px'},
    h('p', {class: 'small'}, '고친 방향으로 처음(조사)부터 새로 만들어요. 지금까지 만든 것은 지워요(만드는 중이면 멈춰요).'),
    h('div', {class: 'kv'}, h('span', null, '제목'), title, h('span', null, '방향 메모'), memo,
      h('span', null, '형식'), h('span', {class: 'row'}, fmt, shape),
      keep ? h('span', null, '회의 대본') : null, keep ? h('label', {class: 'row small'}, keep, '회의에서 확정한 대본을 그대로 쓰기(끄면 새 방향으로 새로 써요)') : null),
    h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn pri', onclick: () => {
      if (S.armed !== 'restart:' + p.id) { S.armed = 'restart:' + p.id; toast('한 번 더 누르면 지금 만든 것을 지우고 새로 만들어요.', 'bad'); setTimeout(() => { if (S.armed === 'restart:' + p.id) S.armed = ''; }, 6000); return; }
      S.armed = '';
      act(() => POST(`/api/projects/${p.id}/restart`, {title: title.value, memo: memo.value, format: fmt.value, shape: shape.value, keep_script: !!(keep && keep.checked)})
        .then(d => { if (d && d.id) openCard(d.id); }), '새 방향으로 처음부터 만들기 시작했어요'); }}, '이 방향으로 새로 제작')));
}
function paintLive(p) {
  const j = cardJob(p.id);
  if (!j) { R.cLive.classList.add('hide'); clear(R.cLive); return; }
  R.cLive.classList.remove('hide');
  const showImg = j.kind === 'stage' && p.stages.edit.state === 'running';
  const bust = Math.floor(Date.now() / 2500);
  clear(R.cLive, h('div', {class: 'row'}, h('span', {class: 'onair on'}, h('i'), 'ON EDIT'), h('b', null, j.title), h('span', {class: 'pct', style: 'margin-left:auto'}, pct(j.progress))),
    h('div', {class: 'bar'}, h('i', {style: `width:${pct(j.progress)}`})),
    h('div', {class: 'row'}, showImg ? h('img', {class: 'liveimg', alt: '지금 만드는 화면', src: fileUrl(p.id, 'live.jpg', bust), onerror: e => { e.target.style.visibility = 'hidden'; }}) : null,
      h('div', {class: 'muted small', style: 'flex:1'}, j.status === 'queued' ? '차례를 기다려요' : (j.note || '진행 중이에요'))));
}
function stageBlock(p, k) {
  const st = p.stages[k] || {};
  const cur = p.stage === k;
  const open = cur || S.card.open[k];
  const head = h('button', {type: 'button', class: 'bhead', 'aria-expanded': String(!!open), onclick: () => { S.card.open[k] = !open; paint(); }},
    h('b', null, STAGE_TITLE[k]), tagFor(st.state || 'idle'), st.note ? h('span', {class: 'muted small ell'}, st.note) : null,
    st.error ? h('span', {class: 'tag bad ell'}, st.error) : null);
  if (!open) return h('section', {class: 'card blk', id: 'blk-' + k}, head);
  const body = (BLOCK[k] || (() => null))(p, st);
  return h('section', {class: 'card blk ' + (cur ? 'cur' : ''), id: 'blk-' + k}, head, body);
}
function runBtn(p, stage, label, opts) {
  opts = opts || {};
  return h('button', {type: 'button', class: 'btn ' + (opts.pri ? 'pri' : ''), disabled: !!cardJob(p.id),
    onclick: () => act(() => POST(`/api/projects/${p.id}/run`, {stage, feedback: opts.fb ? opts.fb.value : '', mode: opts.mode || 'write', publish_at: opts.at || ''}), `${label}: 시작했어요`)}, label);
}
function okBtn(p, stage, label) {
  return h('button', {type: 'button', class: 'btn pri', disabled: !!cardJob(p.id) || p.stages[stage].state !== 'ready',
    onclick: () => act(() => POST(`/api/projects/${p.id}/approve`, {stage}).then(d => { S.card.data = d; }), '좋아요! 다음 단계로 가요')}, label || '좋아요');
}
function fbBox(ph) { return h('textarea', {class: 'in', rows: '2', placeholder: ph, style: 'width:100%;height:auto;padding:8px'}); }
const BLOCK = {};
BLOCK.plan = (p, st) => {
  const r = p.research || {};
  const fb = fbBox('더 찾아볼 것(예: 최근 1년 통계, 실제 사례)');
  return h('div', {class: 'bb'},
    r.notes ? h('details', null, h('summary', null, `조사 자료 보기 · 근거 ${(r.citations || []).length}개`), h('div', {class: 'pre'}, r.notes),
      h('ul', {class: 'small'}, (r.citations || []).map(c => h('li', null, h('a', {href: c.url, target: '_blank', rel: 'noopener'}, c.title || c.url))))) : h('p', {class: 'muted small'}, '아직 조사 전이에요.'),
    fb, h('div', {class: 'row'}, runBtn(p, 'plan', r.notes ? '다시 조사' : '조사 시작', {fb}), okBtn(p, 'plan')));
};
BLOCK.script = (p, st) => {
  const sc = p.script;
  const fb = fbBox('고칠 점(예: 첫 문장을 더 세게, 3번 장면 숫자 출처 넣기)');
  if (!sc) return h('div', {class: 'bb'}, h('p', {class: 'muted small'}, p.meeting_script ? '회의에서 확정한 대본을 영상 대본으로 옮겨요.' : '대본을 쓰기 전이에요.'),
    h('div', {class: 'row'}, runBtn(p, 'script', '대본 쓰기', {pri: true})));
  const rv = p.review || {};
  const edit = S.card.editScript;
  const inputs = {};
  const field = (key, val, rows) => { const el = rows ? h('textarea', {class: 'in', rows: String(rows), style: 'width:100%;height:auto;padding:8px'}, val || '') : h('input', {class: 'in', value: val || '', style: 'width:100%'}); inputs[key] = el; return el; };
  return h('div', {class: 'bb'},
    edit ? h('div', {class: 'kv'}, h('span', null, '제목'), field('title', sc.title), h('span', null, '첫 화면'), field('hook', sc.hook)) :
      h('div', null, h('div', {class: 'big'}, sc.title), h('div', {class: 'muted'}, '첫 화면: ', sc.hook)),
    h('ol', {class: 'scenes'}, sc.scenes.map((s, i) => h('li', null, h('span', {class: 'tag'}, s.kind),
      edit ? h('div', {style: 'flex:1'}, field('say' + i, s.say, 2), field('show' + i, s.show)) :
        h('div', null, h('div', null, s.say), h('div', {class: 'muted small'}, '화면: ', s.show))))),
    rv.verdict ? h('div', {class: 'row small'}, h('span', {class: 'tag ' + (rv.verdict === 'pass' ? 'ok' : rv.verdict === 'fix' ? 'warn' : 'bad')}, {pass: '검수 통과', fix: '고칠 점 있음', block: '올리면 안 됨'}[rv.verdict] || rv.verdict),
      (rv.issues || []).slice(0, 4).map(x => h('span', {class: 'muted'}, `${x.scene}번: ${x.problem}`))) : null,
    edit ? h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn pri', onclick: () => {
      const ed = {title: inputs.title.value, hook: inputs.hook.value, scenes: sc.scenes.map((s, i) => ({say: inputs['say' + i].value, show: inputs['show' + i].value}))};
      act(() => POST(`/api/projects/${p.id}/script`, {script: ed}).then(d => {
        S.card.data = d; S.card.editScript = false;
        const rb = (d && d.rebuild) || {};
        toast(rb.job ? `고친 장면(${(rb.scenes || []).map(x => x + 1).join('·')}번)만 목소리·화면을 새로 만들고 영상까지 다시 만들어요`
          : d && d.review_stale ? '고친 대본을 저장했어요. 검수를 다시 받아 주세요' : '고친 대본을 저장했어요', 'ok');
      }));
    }}, '저장'), h('button', {type: 'button', class: 'btn ghost', onclick: () => { S.card.editScript = false; paint(); }}, '취소'))
      : h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn', onclick: () => { S.card.editScript = true; paint(); }}, '직접 고치기'),
        p.review_stale ? runBtn(p, 'script', '검수 다시 받기', {mode: 'review', pri: true}) : null),
    fb, h('div', {class: 'row'}, runBtn(p, 'script', '수정 요청으로 다시 쓰기', {fb}), okBtn(p, 'script')));
};
BLOCK.voice = (p, st) => {
  const v = p.voice;
  if (!v) return h('div', {class: 'bb'}, h('p', {class: 'muted small'}, '목소리를 만들고, 장면마다 무엇을 보여 줄지(그림·모션그래픽) 연출안을 짜요.'), speedBox(p), h('div', {class: 'row'}, runBtn(p, 'voice', '목소리·연출안 만들기', {pri: true})));
  return h('div', {class: 'bb'},
    h('audio', {controls: true, preload: 'none', 'data-voice': '1', src: fileUrl(p.id, 'voice.wav', p.stages.voice.at), style: 'width:100%'}),
    speedBox(p),
    storyboard(p),
    fixNote(),
    h('div', {class: 'row'}, okBtn(p, 'voice', '좋아요 → 영상 만들기')));
};
/* 0.6.3: 말로 고치기·목소리 다시 만들기·썸네일 말로 고치기는 편집실 '이 영상 고치기' 대화 하나로 모았다(대표님 요청) */
function fixNote(what) {
  return h('p', {class: 'muted small fixnote'}, `${what || '목소리를 다시 만들거나 말·화면·썸네일을 고치려면'} 편집실 미리 보기 아래 '이 영상 고치기'에 말씀하세요. 사진·영상도 붙일 수 있어요.`);
}
/* 목소리 빠르기(0.5.1): 새 영상은 채널 기본값(영상 설정), 영상마다 편집실에서 바꾼다.
   목소리 원본을 받아 두므로 빠르기만 바꾸면 다시 다듬기만 해서 크레딧이 들지 않는다. 화면·자막도 목소리에 맞춰 같이 빨라진다. */
const SPEEDS = [0.8, 0.9, 1, 1.1, 1.2, 1.3, 1.4, 1.5];
function spdTxt(x) { return `${Number(x || 1).toFixed(2).replace(/0$/, '')}배`; }
function spdSame(a, b) { return Math.abs((+a || 0) - (+b || 0)) < 0.001; }
function spdOpts(pick, now) {
  const list = SPEEDS.slice();
  [pick, now].forEach(x => { if (x && !list.some(y => spdSame(x, y))) list.push(+x); });
  return list.sort((a, b) => a - b).map(x => h('option', {value: String(x), selected: spdSame(x, pick)}, spdTxt(x) + (now && spdSame(x, now) ? ' · 지금' : '')));
}
function spdNow(p) { const sp = p.speed || {}; return sp.now != null ? sp.now : (sp.next || 1); }
function spdPick(p) { return S.card && S.card.id === p.id && S.card.speed ? S.card.speed : spdNow(p); }
function spdPreview(p) {             // 고른 빠르기를 미리 보기 영상·목소리에 바로 적용해서 먼저 들어 본다(목소리 높이는 그대로)
  const sp = p.speed || {};
  const rate = sp.now ? spdPick(p) / sp.now : 1;
  [R.edVideo, ...document.querySelectorAll('audio[data-voice]')].filter(Boolean).forEach(el => {
    try { el.preservesPitch = true; if (Math.abs(el.playbackRate - rate) > 0.001) el.playbackRate = rate; } catch (e) { /* 오래된 브라우저 */ }
  });
}
function spdSelect(p) {
  const sp = p.speed || {};
  const sel = h('select', {class: 'tb spd', 'aria-label': '목소리 빠르기', title: '목소리 빠르기(화면·자막도 같이 빨라져요)', disabled: !!cardJob(p.id)}, spdOpts(spdPick(p), sp.now));
  sel.addEventListener('change', () => {
    const x = +sel.value;
    if (sp.now == null) {            // 목소리를 아직 안 만들었으면 정해 두기만 한다
      act(() => POST(`/api/projects/${p.id}/speed`, {speed: x}).then(d => { if (d && d.project) S.card.data = d.project; }), `목소리를 만들 때 ${spdTxt(x)}로 읽혀요`);
      return;
    }
    S.card.speed = spdSame(x, sp.now) ? null : x;
    spdPreview(p); paint();
  });
  return sel;
}
function spdApply(p) {
  const sp = p.speed || {};
  const x = spdPick(p);
  if (sp.now == null || spdSame(x, sp.now)) return null;
  const miss = sp.paid === false ? 0 : Math.max(0, (sp.lines || 0) - (sp.raw || 0));   // 크레딧이 드는 줄
  return h('button', {type: 'button', class: 'btn pri sm', disabled: !!cardJob(p.id), onclick: () => {
    const key = 'speed:' + p.id;
    if (miss && S.armed !== key) {
      S.armed = key; toast(`받아 둔 목소리 원본이 없는 ${miss}줄은 새로 읽혀서 크레딧이 들어요. 한 번 더 누르면 다시 만들어요.`, 'bad');
      setTimeout(() => { if (S.armed === key) S.armed = ''; }, 6000); return;
    }
    S.armed = '';
    act(() => POST(`/api/projects/${p.id}/speed`, {speed: x}).then(d => { if (d && d.project) S.card.data = d.project; S.card.speed = null; spdPreview(S.card.data || p); }),
      `${spdTxt(x)}로 목소리를 다시 다듬${p.video ? '고 영상도 새로 만들어요' : '어요'}${miss ? '' : '(크레딧 없이)'}`);
  }}, '이 빠르기로 다시 만들기');
}
function speedBox(p) {               // 목소리 칸: 빠르기 설명(고르기는 가운데 미리 보기 아래 '빠르기')
  if (p.footage) return null;
  const sp = p.speed || {};
  const miss = sp.paid === false ? 0 : Math.max(0, (sp.lines || 0) - (sp.raw || 0));   // 크레딧이 드는 줄
  const note = sp.now == null ? `처음 만들 때 ${spdTxt(sp.next)}로 읽혀요(새 영상 기본 ${spdTxt(sp.default)} · 영상 설정에서 바꿔요). 미리 보기 아래 '빠르기'에서 이 영상만 바꿀 수 있어요.`
    : `미리 보기 아래 '빠르기'에서 바꿔요. 고르면 미리 보기가 그 빠르기로 바로 재생되고, '이 빠르기로 다시 만들기'를 누르면 목소리와 영상이 새로 만들어져요. `
      + (miss ? `받아 둔 원본이 없는 ${miss}줄은 새로 읽혀서 크레딧이 들어요.` : '받아 둔 목소리 원본을 다시 다듬어서 크레딧이 들지 않아요.');
  return h('div', {class: 'row small spdrow'}, h('span', {class: 'tag teal'}, `빠르기 ${spdTxt(sp.now != null ? sp.now : sp.next)}`), h('span', {class: 'muted'}, note));
}
function storyboard(p) {
  const d = p.direction; const b = p.board || {};
  if (!d) return h('p', {class: 'muted small'}, '연출안이 아직 없어요(0.5.1 이전에 만든 카드는 편집 때 짜요).');
  const spans = (p.voice && p.voice.spans) || [];
  return h('div', null, h('div', {class: 'row small'}, h('b', null, '연출안'), h('span', {class: 'muted'}, d.style || ''),
      h('span', {class: 'tag'}, '음악: ' + (MOOD_KO[d.music] || d.music || '-')), (d.changed || []).length ? h('span', {class: 'tag warn'}, `바꾼 장면 ${d.changed.length}개`) : null),
    h('div', {class: 'tiles ' + (p.shape === 'long' ? 'wide' : '')}, d.scenes.map((sc, i) => h('button', {type: 'button', class: 'tile ' + (S.card.scene === i ? 'sel' : '') + ((d.changed || []).includes(i) ? ' chg' : ''),
      onclick: () => { S.card.scene = S.card.scene === i ? null : i; paint(); setTimeout(() => { const el = document.getElementById('sced'); if (el) el.scrollIntoView({behavior: 'smooth'}); }, 50); }},
      (b.files || [])[i] ? h('img', {alt: `${i + 1}번 장면 미리 보기`, loading: 'lazy', src: fileUrl(p.id, b.files[i], b.at)}) : h('div', {class: 'ph'}, '미리 보기 없음'),
      h('div', {class: 'tcap'}, h('b', null, i + 1), h('span', null, sceneWhat(sc)),
        spans[i] ? h('span', {class: 'mono muted'}, `${(spans[i][1] - spans[i][0]).toFixed(1)}초`) : null)))));
}
function saveLine(p, i, text) {        // 자막(말) 고치기: 그 장면만 목소리·화면을 새로 만들고 영상까지 다시 만든다
  const t = String(text || '').trim();
  if (!t) return toast('자막이 비어 있어요.', 'bad');
  if (t.split(/\s+/).join(' ') === String(((p.script || {}).scenes || [])[i]?.say || '').trim().split(/\s+/).join(' ')) return toast('바뀐 곳이 없어요.', 'bad');
  act(() => POST(`/api/projects/${p.id}/lines`, {lines: [{i, say: t}]}).then(d => {
    if (d && d.project) S.card.data = d.project;
    toast(d && d.job ? `${i + 1}번 자막을 고쳤어요. 이 장면 목소리·화면을 새로 만들고 영상까지 다시 만들어요` : `${i + 1}번 자막을 고쳤어요`, 'ok');
  }));
}
function sceneEditor(p) {
  const i = S.card.scene; const d = p.direction; const sc = (d.scenes || [])[i];
  if (!sc) return null;
  const sline = ((p.script || {}).scenes || [])[i] || {};
  const sel = (opts, val, label) => h('select', {class: 'in', 'aria-label': label}, Object.entries(opts).map(([k, v]) => h('option', {value: k, selected: k === val}, v)));
  // 0.7.2: 대표님 영상이 들어 있던 장면은 '내 영상'으로 고를 수 있고, 몇 초부터 틀지 고칠 수 있다
  const vis = sel(Object.assign({image: '그림(제미니)', motion: '모션그래픽'}, sc.clip ? {footage: '내 영상'} : {}), sc.visual, '화면 종류');
  const cs = sc.clip ? h('input', {class: 'in', type: 'number', min: '0', step: '0.5', value: String(sc.clip_start || 0), style: 'width:90px', 'aria-label': '영상 시작(초)'}) : null;
  const mo = sel(TEMPLATE_KO, sc.motion, '모션그래픽 틀');
  const title = h('input', {class: 'in', value: sc.title || '', style: 'width:100%', 'aria-label': '화면 큰 글자'});
  const items = h('textarea', {class: 'in', rows: '3', style: 'width:100%;height:auto;padding:8px', 'aria-label': '항목(줄마다 하나)'}, (sc.items || []).join('\n'));
  const num = h('input', {class: 'in', value: sc.number || '', 'aria-label': '숫자·번호'});
  const prompt = h('textarea', {class: 'in', rows: '3', style: 'width:100%;height:auto;padding:8px', 'aria-label': '그림 설명(영어)'}, sc.image_prompt || '');
  const cam = sel(CAMERA_KO, sc.camera, '카메라 움직임');
  const fx = sel(SFX_KO, sc.sfx, '효과음');
  const drop = h('input', {type: 'checkbox', checked: !!sc.drop, 'aria-label': '배경음악 잠깐 멈춤'});
  const say = h('textarea', {class: 'in', id: 'sced-say', rows: '3', style: 'width:100%;height:auto;padding:8px', 'aria-label': '내레이션·자막'}, sline.say || '');
  const b = p.board || {};
  return h('section', {class: 'card ed', id: 'sced'},
    h('div', {class: 'row'}, h('h2', null, `${i + 1}번 장면 고치기`), h('button', {type: 'button', class: 'btn sm ghost', style: 'margin-left:auto', onclick: () => { S.card.scene = null; paint(); }}, '닫기')),
    h('div', {class: 'edgrid'},
      (b.files || [])[i] ? h('img', {class: 'edimg ' + (p.shape === 'long' ? 'wide' : ''), alt: '장면 미리 보기', src: fileUrl(p.id, b.files[i], b.at)}) : h('div', {class: 'ph'}, '미리 보기 없음'),
      h('div', {class: 'kv'},
        h('span', null, '내레이션·자막'), h('div', null, say,
          h('div', {class: 'row small', style: 'margin-top:4px'},
            h('button', {type: 'button', class: 'btn pri sm', disabled: !!cardJob(p.id), onclick: () => saveLine(p, i, say.value)}, '자막 고치기'),
            h('span', {class: 'muted'}, '고친 줄만 목소리를 새로 읽고, 이 장면 화면도 새 말에 맞게 다시 짜서 영상까지 다시 만들어요'))),
        h('span', null, '화면 종류'), h('span', {class: 'row'}, vis, mo),
        cs ? h('span', null, '내 영상') : null,
        cs ? h('span', {class: 'row small'}, cs, h('span', {class: 'muted'}, `초부터 · ${(sc.clip_src || sc.clip || '').split('/').pop()}`
          + (sc.clip_len ? ` (${clipClock(sc.clip_len)})` : '') + (sc.clip_why ? ` · ${sc.clip_why}` : ''))) : null,
        h('span', null, '큰 글자'), title,
        h('span', null, '항목'), items,
        h('span', null, '숫자·번호'), num,
        h('span', null, '그림 설명'), prompt,
        h('span', null, '움직임·소리'), h('span', {class: 'row'}, cam, fx, h('label', {class: 'row small'}, drop, '반전: 음악 잠깐 멈춤')))),
    h('p', {class: 'muted small'}, '화면 글자는 대본에 있는 말만 써요. 그림 설명은 영어가 가장 잘 그려져요(한국어도 돼요).'),
    h('div', {class: 'row'},
      h('button', {type: 'button', class: 'btn pri', disabled: !!cardJob(p.id), onclick: () => act(() => POST(`/api/projects/${p.id}/scene`, {i, changes: Object.assign({
        visual: vis.value, motion: mo.value, title: title.value, items: items.value.split('\n'), number: num.value, image_prompt: prompt.value,
        camera: cam.value, sfx: fx.value, drop: drop.checked}, cs ? {clip_start: Number(cs.value) || 0} : {})}), '바꿨어요. 미리 보기를 새로 만드는 중이에요')}, '이 장면 저장'),
      h('button', {type: 'button', class: 'btn', disabled: !!cardJob(p.id), onclick: () => act(() => POST(`/api/projects/${p.id}/scene/redraw`, {i, prompt: prompt.value}), '그림을 다시 그리는 중이에요')}, '그림 다시 그리기')));
}
BLOCK.edit = (p, st) => {
  if (p.footage) return footageBlock(p, st);
  const v = p.video;
  if (!v) return h('div', {class: 'bb'}, h('p', {class: 'muted small'}, '연출안대로 장면마다 영상 조각을 만들고, 자막·효과음·배경음악을 넣어 이어 붙여요. 썸네일 후보도 2~3개 만들어요.'),
    h('div', {class: 'row'}, runBtn(p, 'edit', '영상 만들기', {pri: true})));
  const d = p.direction || {};
  const changed = (d.changed || []).length;
  return h('div', {class: 'bb'},
    h('div', {class: 'vwrap ' + (v.shape === 'long' ? 'wide' : '')}, h('video', {controls: true, preload: 'metadata', playsinline: true, src: fileUrl(p.id, v.file, v.at || p.stages.edit.at)})),
    h('div', {class: 'row small'}, h('span', {class: 'tag'}, `${Math.round(v.seconds)}초`), h('span', {class: 'tag'}, SHAPE_KO[v.shape] || ''),
      h('a', {class: 'btn sm', href: fileUrl(p.id, v.file, v.at || p.stages.edit.at), download: `${(p.script || {}).title || p.title}.mp4`}, '영상 내려받기 (MP4)'),
      v.music && v.music.title ? h('span', {class: 'tag'}, `음악: ${v.music.title}`) : null, v.ai_images ? h('span', {class: 'tag'}, `AI 그림 ${v.ai_images}장`) : null,
      v.foot_scenes ? h('span', {class: 'tag'}, `내 영상 ${v.foot_scenes}장면`) : null,
      (v.reused || []).length ? h('span', {class: 'muted'}, `다시 만들 때 바뀐 장면 ${(v.made || []).length}개만 새로 만들었어요`) : null,
      (v.problems || []).length ? h('span', {class: 'tag bad'}, v.problems.join(' · ')) : null),
    timeline(p), storyboard(p), fixNote('말·화면·목소리·썸네일을 고치려면'),
    changed ? h('div', {class: 'row'}, h('span', {class: 'tag warn'}, `바꾼 장면 ${changed}개가 아직 영상에 없어요`),
      h('button', {type: 'button', class: 'btn pri', disabled: !!cardJob(p.id), onclick: () => act(() => POST(`/api/projects/${p.id}/rerender`), '바뀐 장면만 새로 만들어요')}, '바뀐 장면 다시 만들기')) : null,
    thumbBox(p),
    h('div', {class: 'row'}, runBtn(p, 'edit', '처음부터 다시 만들기'), okBtn(p, 'edit')));
};
function timeline(p) {
  const v = p.voice || {}; const spans = v.spans || []; const total = v.total || 1; const d = p.direction || {};
  if (!spans.length) return null;
  const starts = spans.map((s, i) => i === 0 ? 0 : s[0]);
  return h('div', {class: 'tl', 'aria-label': '장면 시간표'}, spans.map((s, i) => {
    const end = i + 1 < spans.length ? spans[i + 1][0] : total;
    const sc = (d.scenes || [])[i] || {};
    return h('button', {type: 'button', class: 'seg ' + (isFoot(sc) ? 'ft' : sc.visual === 'image' ? 'img' : 'mo') + (S.card.scene === i ? ' sel' : ''), style: `flex:${Math.max(0.5, end - starts[i]).toFixed(2)}`,
      title: `${i + 1}번 · ${(end - starts[i]).toFixed(1)}초 · ${sceneWhat(sc)}`, onclick: () => { S.card.scene = i; paint(); }}, String(i + 1));
  }));
}
/* pass(0.7.6 검수 칸): {label, off, go(i)} 를 주면 후보마다 '이걸로 통과' 단추를 단다(누르면 그 썸네일로 검수 통과 → 바로 올리기) */
function thumbBox(p, pass) {
  const th = p.thumbs || {};
  const items = th.items || [];
  if (!items.length) return th.errors && th.errors.length ? h('p', {class: 'muted small'}, th.errors.join(' · ')) : null;
  const chosen = Number.isInteger(th.chosen) ? th.chosen : null;
  const cell = (it, i) => {
    const pic = h('button', {type: 'button', class: 'thumb ' + ((chosen ?? th.pick) === i ? 'sel' : ''),
      onclick: () => act(() => POST(`/api/projects/${p.id}/thumb`, {i}).then(d => { S.card.data = d; }), `${i + 1}번 썸네일로 골랐어요`)},
      h('img', {alt: `썸네일 후보 ${i + 1}`, loading: 'lazy', src: fileUrl(p.id, it.file, th.at)}),
      h('div', {class: 'tcap'}, h('b', null, i + 1), i === th.pick ? h('span', {class: 'tag teal'}, '추천') : null, h('span', {class: 'muted small'}, it.src || ''),
        it.design && typeof TS_NAMES !== 'undefined' ? h('span', {class: 'tdz'}, TS_NAMES[it.design] || '') : null));
    return pass ? h('div', {class: 'thumbc'}, pic,
      h('button', {type: 'button', class: 'btn sm pri', disabled: !!pass.off, onclick: () => pass.go(i)}, pass.label)) : pic;
  };
  return h('div', null, h('div', {class: 'row small'}, h('b', null, '썸네일'), h('span', {class: 'muted'}, chosen === null ? `추천은 ${th.pick + 1}번이에요${th.pick_why ? ' · ' + th.pick_why : ''}` : `${chosen + 1}번으로 골랐어요`)),
    h('div', {class: 'thumbs ' + (p.shape === 'long' ? 'wide' : '')}, items.map(cell)),
    h('p', {class: 'muted small'}, "썸네일 글자·배경을 바꾸거나 새로 만들려면 '이 영상 고치기'에 말씀하세요(예: 썸네일 다른 거 만들어 봐 · 썸네일 글 더 세게). " +
      "고르신 디자인과 고쳐 달라고 하신 말은 이 채널 썸네일 규칙으로 배워요(연결 센터 › 썸네일 디자인)."));
}
/* 0.7.6: 쇼츠 맨 앞에 붙일 썸네일 초(채널 설정 · 0 이면 끔). 롱폼은 늘 0 */
function frontLead(p) {
  if (p && p.shape === 'long') return 0;
  const v = (((S.state || {}).settings) || {}).thumb_front;
  return v === undefined || v === null ? 1 : +v;
}
/* 검수(0.5.5): 프로그램이 스스로 보는 항목만. '막힘'(올리면 안 되는 것)만 고쳐야 넘어가고, '참고'는 넘어가는 데 상관없다.
   사람이 체크하는 칸('대표님이 직접 확인할 것')과 '전문가 확인'은 없앴다(자동으로 돌아가야 해서). */
function checkTag(c) { return h('span', {class: 'tag ' + (c.ok ? 'ok' : c.level === 'block' ? 'bad' : 'warn')}, c.ok ? '통과' : c.level === 'block' ? '막힘' : '참고'); }
BLOCK.check = (p, st) => {
  if (!p.checks) return h('div', {class: 'bb'}, h('p', {class: 'muted small'}, '영상 파일·표시·근거·화면 글자를 자동으로 봐요.'),
    h('div', {class: 'row'}, runBtn(p, 'check', '검사 시작', {pri: true})));
  const blocked = p.checks.filter(c => !c.ok && c.level === 'block');
  const after = ((S.state && S.state.auto) || {}).upload_after_check !== false && ((S.state && S.state.permission) || {}).upload;
  /* 0.7.6(대표님: "검수단계에서도 영상만 시청하는게 아니라 썸네일도 확인한뒤에 선택되면 검수통과 바로업로드식으로 가자"):
     썸네일 후보마다 '이걸로 통과' 단추. 누르면 그 썸네일로 검수 통과 → 바로 예약 업로드(쇼츠는 맨 앞에 썸네일을 붙인 영상으로) */
  const lead = frontLead(p);
  const pass = i => act(() => POST(`/api/projects/${p.id}/approve`, {stage: 'check', thumb: i}).then(d => { S.card.data = d; }),
    after ? `${i + 1}번 썸네일로 검수 통과! ${lead ? '맨 앞에 썸네일을 붙여 ' : ''}바로 올리는 중이에요` : `${i + 1}번 썸네일로 검수 통과! 올리기 칸에서 예약 업로드를 눌러 주세요`);
  return h('div', {class: 'bb'},
    h('ul', {class: 'checks'}, p.checks.map(c => h('li', null, checkTag(c), h('b', null, c.name), h('span', {class: 'muted small'}, c.detail)))),
    blocked.length ? h('p', {class: 'small', style: 'color:var(--red2)'}, `막힌 항목(${blocked.map(c => c.name).join(', ')})을 고치면 넘어가요. '참고'는 상관없어요.`)
      : h('p', {class: 'muted small'}, "'참고'는 넘어가는 데 상관없어요. 바로 검수 통과를 누르면 돼요."),
    (p.thumbs || {}).items && p.thumbs.items.length ? h('div', {class: 'thpass'},
      h('b', null, `영상 보고 → 썸네일 고르기 → 검수 통과 → ${after ? '바로 올리기' : '예약 업로드'}`),
      h('p', {class: 'muted small'}, '가운데에서 영상을 보고, 아래 썸네일 가운데 하나의 단추를 누르면 그 썸네일로 검수 통과예요. ' +
        (lead ? `쇼츠는 고른 썸네일을 영상 맨 앞에 ${lead}초 붙여서 올려요(첫 화면 = 썸네일 · 인스타·틱톡도 같은 영상). 유튜브 썸네일로도 같이 올려요.`
          : p.shape === 'long' ? '롱폼은 고른 썸네일을 유튜브 썸네일로 올려요(영상 앞에는 붙이지 않아요).'
            : "고른 썸네일을 유튜브 썸네일로 올려요. 영상 맨 앞에 붙이려면 파일 메뉴 › '영상 설정 · 브랜드 키트'의 '쇼츠 맨 앞 썸네일'을 켜 주세요."))) : null,
    thumbBox(p, {label: after ? '이걸로 통과 · 바로 올리기' : '이걸로 검수 통과', off: !!cardJob(p.id) || st.state !== 'ready' || blocked.length > 0, go: pass}),
    h('div', {class: 'row'}, runBtn(p, 'check', '다시 검사'),
      h('button', {type: 'button', class: 'btn pri', disabled: !!cardJob(p.id) || st.state !== 'ready' || blocked.length > 0, onclick: () => {
        const th = p.thumbs || {};
        act(() => POST(`/api/projects/${p.id}/approve`, {stage: 'check', thumb: Number.isInteger(th.chosen) ? th.chosen : th.pick}).then(d => { S.card.data = d; }),
          after ? '검수 통과! 예약 업로드를 시작했어요' : '검수 통과! 예약 업로드를 눌러 주세요');
      }}, after ? '검수 통과 → 바로 예약 업로드' : '검수 통과')));
};
BLOCK.schedule = (p, st) => {
  const up = p.upload || {};
  const info = (S.state && S.state.launch) || {};
  const fr = (p.video || {}).front;           // 0.7.6: 맨 앞에 썸네일을 붙여 올린 영상
  if (up.youtube_id || up.skipped) {
    const conn = (S.state && S.state.connections) || {};
    const j = cardJob(p.id);
    const fix = (what, msg) => act(() => POST(`/api/projects/${p.id}/upload/fix`, {what}), msg);
    return h('div', {class: 'bb'}, up.url ? h('a', {class: 'btn pri', href: up.url, target: '_blank', rel: 'noopener'}, '유튜브에서 보기') : h('span', {class: 'tag'}, '유튜브 없이 마무리'),
      up.gone ? h('p', {class: 'small'}, h('span', {class: 'tag bad'}, '유튜브에서 지워짐'), ' 이 영상은 유튜브에 없어요(예약 자리에서 뺐어요).') : null,
      up.hold ? h('p', {class: 'small'}, h('span', {class: 'tag warn'}, '첫 공개 대기'), ` 비공개로 올려 뒀어요. ${(info.batch || []).length}/${info.count || 3}개가 모이면 같은 시각에 한꺼번에 공개해요.`) : null,
      /* 0.5.1: 유튜브에 공개 예약·썸네일을 못 걸었으면 크게 알리고 여기서 다시 한다 */
      up.publish_error ? h('div', {class: 'warnbox'}, h('b', null, '⚠ 공개 예약이 유튜브에 안 걸려 있어요'),
        h('p', {class: 'small'}, `${up.publish_at ? `${md(up.publish_at)} ${hm(up.publish_at)} 예약을 걸지 못했어요. ` : ''}${up.publish_error}`),
        h('button', {type: 'button', class: 'btn pri sm', disabled: !!j, onclick: () => fix('publish', '공개 예약을 다시 거는 중이에요')}, '공개 예약 다시 잡기')) : null,
      up.thumb_error ? h('div', {class: 'warnbox'}, h('b', null, '⚠ 썸네일이 유튜브에 안 올라갔어요'), h('p', {class: 'small'}, up.thumb_error)) : null,
      up.youtube_id && !up.gone && conn.youtube_scope === false ? h('p', {class: 'small'}, h('span', {class: 'tag warn'}, '권한'),
        " 유튜브 연결에 '올린 영상 고치기' 권한이 없어요. 연결 화면에서 유튜브 '다시 연결'을 한 번 눌러 주세요.", h('button', {type: 'button', class: 'btn sm ghost', onclick: () => go('conn')}, '연결 화면')) : null,
      up.publish_at && !up.publish_error ? h('p', {class: 'muted small'}, `공개 예약: ${md(up.publish_at)} ${hm(up.publish_at)}${up.launch ? ' (첫 공개 묶음)' : ''}`) : null,
      fr ? h('p', {class: 'muted small'}, h('span', {class: 'tag teal'}, '맨 앞 썸네일'), ` 고른 썸네일을 영상 맨 앞에 ${fr.lead}초 붙인 영상(${Math.round(fr.seconds || 0)}초)으로 올렸어요. 첫 화면이 썸네일이에요.`) : null,
      up.youtube_id && !up.gone ? h('div', {class: 'row small'},
        h('button', {type: 'button', class: 'btn sm' + (up.thumb_error ? ' pri' : ''), disabled: !!j, onclick: () => fix('thumb', '썸네일을 유튜브에 올리는 중이에요')}, '썸네일 다시 올리기'),
        h('span', {class: 'muted'}, up.thumb_at ? `${md(up.thumb_at)} ${hm(up.thumb_at)}에 올렸어요 · ` : '', "다른 썸네일로 바꾸려면 '검사'(마무리 검사) 칸에서 고른 뒤 누르세요",
          fr ? ' · 이미 올린 영상의 맨 앞 화면은 바뀌지 않아요(유튜브는 올린 영상 파일을 바꿀 수 없어요)' : '')) : null,
      (up.notes || []).map(n => h('p', {class: 'muted small'}, n)),
      h('button', {type: 'button', class: 'btn sm pri', onclick: () => { S.upPick = S.bundle + ':' + p.id; go('upload'); }}, '올리기 화면에서 다섯 곳 보기'));
  }
  const pv = S.card.preview;
  const lz = (pv && pv.launch) || null;
  const at = h('input', {class: 'in', type: 'datetime-local', 'aria-label': '공개 시각(비우면 일정대로)'});
  return h('div', {class: 'bb'},
    pv ? h('div', {class: 'kv'}, h('span', null, '제목'), h('b', null, pv.title), h('span', null, '공개'), h('span', null, pv.publish_text || '-'),
      h('span', null, '설명'), h('div', {class: 'pre small'}, pv.description || '')) :
      h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => GET(`/api/projects/${p.id}/preview`).then(d => { S.card.preview = d; }))}, '올라갈 제목·설명 미리 보기'),
    lz ? h('p', {class: 'small'}, h('span', {class: 'tag warn'}, `첫 공개 묶음 ${lz.k}/${lz.count}`),
      lz.final ? ` 이 영상을 올리면 기다리던 영상까지 ${lz.count}개를 같은 시각에 공개해요. 그다음 영상은 ${lz.gap_days}일 뒤예요.` : ' 비공개로 올려 두고 기다려요(혼자 공개되지 않아요).') : null,
    h('div', {class: 'row'}, at, h('button', {type: 'button', class: 'btn pri', disabled: !!cardJob(p.id) || p.stage !== 'schedule',
      onclick: () => act(() => POST(`/api/projects/${p.id}/run`, {stage: 'schedule', publish_at: at.value || ''}), lz && !lz.final ? '비공개로 올리는 중이에요' : '예약 업로드를 시작했어요')},
      lz && !lz.final ? '비공개로 올려 두기' : (lz ? `올리고 ${lz.count}개 한꺼번에 공개 예약` : '예약 업로드'))));
};

/* ---------------------------------------------------------------- 조사 · 터지는 공식 */
MOUNT.research = () => { R.rsTop = h('div', {class: 'card'}); R.rsViral = h('div', {class: 'card'}); R.rsList = h('div', {class: 'card'}); add(R.page, R.rsTop, R.rsViral, R.rsList); loadViral(); };
async function loadViral() { try { S.viral = await GET('/api/viral'); } catch (e) { S.viral = null; } paint(); }
PAINT.research = () => {
  const r = job('research');
  clear(R.rsTop, h('div', {class: 'row'}, h('h2', {'data-en': 'RESEARCH'}, '시장 조사'),
    h('button', {type: 'button', class: 'btn pri', style: 'margin-left:auto', disabled: !!r, onclick: () => act(() => POST('/api/research/start'), '조사를 시작했어요(5~10분)')}, r ? `조사 중 ${pct(r.progress)}` : '지금 조사하기')),
    h('p', {class: 'muted small'}, '유튜브 인기 영상과 지켜보는 채널을 모으고, 구독자에 비해 조회수가 터진 영상을 골라 제미니가 직접 봐요(첫 3초·편집·자막·배경음악). 그걸로 "터지는 공식" 노트를 고쳐서 주제 고르기와 대본에 매번 넣어요.'),
    r ? h('div', {class: 'bar'}, h('i', {style: `width:${pct(r.progress)}`})) : null, r && r.note ? h('p', {class: 'muted small'}, r.note) : null);
  const v = S.viral || {}; const n = v.notes || {};
  const list = (title, arr) => arr && arr.length ? [h('h3', null, title), h('ul', null, arr.map(x => h('li', null, typeof x === 'string' ? x : JSON.stringify(x))))] : [];
  clear(R.rsViral, h('div', {class: 'row'}, h('h2', {'data-en': 'VIRAL NOTES'}, "'터지는 공식' 노트"), v.at ? h('span', {class: 'muted small'}, `${md(v.at)} ${hm(v.at)} 분석`) : null),
    n.summary ? h('p', null, n.summary) : h('p', {class: 'muted small'}, '아직 분석 전이에요. "지금 조사하기"를 누르면 만들어져요.'),
    list('규칙', n.rules), list('첫 문장 틀', n.hooks), list('제목 틀', n.titles), list('화면·편집', n.visual),
    n.music && n.music.length ? [h('h3', null, '배경음악'), h('ul', null, n.music.map(m => h('li', null, `${MOOD_KO[m.mood] || m.mood}: ${m.where}`, m.evidence ? h('span', {class: 'muted small'}, ` · ${m.evidence}`) : null)))] : null,
    list('피할 것', n.avoid),
    n.topics && n.topics.length ? [h('h3', null, '지금 만들면 잘될 주제(점수 순)'), h('ul', {class: 'topics'}, n.topics.map(t => h('li', null, h('span', {class: 'score'}, t.score), h('b', null, t.title),
      h('span', {class: 'muted small'}, ` ${t.why || ''}`), t.evidence ? h('div', {class: 'muted small'}, '근거: ' + t.evidence) : null,
      h('button', {type: 'button', class: 'btn sm', onclick: async () => { const p = await act(() => POST('/api/projects', {title: t.title, format: ['qa', 'checklist', 'myth'].includes(t.format) ? t.format : 'qa', pillar: t.pillar || '', memo: `터지는 공식 점수 ${t.score} · ${t.why || ''}`}), '카드를 만들었어요'); if (p && p.id) openCard(p.id); }}, '카드 만들기'))))] : null,
    (v.videos || []).length ? [h('h3', null, '분석한 터진 영상'), h('ul', {class: 'small'}, v.videos.map(x => h('li', null,
      h('a', {href: `https://www.youtube.com/watch?v=${x.id}`, target: '_blank', rel: 'noopener'}, x.title), ` · ${x.channel} · 조회 ${Number(x.views || 0).toLocaleString('ko-KR')}`,
      x.ratio ? ` · 구독자 대비 ${x.ratio}배` : '', x.analysis && x.analysis.music ? h('span', {class: 'muted'}, ` · 음악 ${x.analysis.music.mood || ''} ${x.analysis.music.tempo || ''}`) : null)))] : null,
    (v.errors || []).length ? h('p', {class: 'muted small'}, '빠진 것: ' + v.errors.join(' · ')) : null);
  const reps = (S.state && S.state.reports) || [];
  clear(R.rsList, h('h2', {'data-en': 'REPORTS'}, '보고서'), reps.length ? h('ul', null, reps.slice(0, 12).map(x => h('li', null, `${md(x.created_at)} · ${x.title}`, x.headline ? h('div', {class: 'muted small'}, x.headline) : null))) : h('div', {class: 'empty'}, '아직 보고서가 없어요.'),
    h('a', {class: 'btn sm', href: '/old'}, '보고서 자세히(예전 화면)'));
};

/* 성과 관리 화면은 stage.js(0.5.2: 다섯 곳 탭) */

/* ---------------------------------------------------------------- 영상 설정 · 브랜드 키트(연결·알림 화면 아래) */
function videoSettingsCard() {
  const st = (S.state && S.state.settings) || {};
  const au = (S.state && S.state.auto) || {};
  const br = st.brand || {};
  const colors = br.colors || {};
  const save = (patch, msg) => act(() => POST('/api/settings', patch), msg || '저장했어요');
  const main = h('select', {class: 'in', 'aria-label': '주력 형식', onchange: e => save({main_shape: e.target.value})},
    Object.entries({short: '세로 쇼츠', long: '가로 롱폼', both: '롱폼 + 쇼츠 뽑기'}).map(([k, v]) => h('option', {value: k, selected: (st.main_shape || 'short') === k}, v)));
  const theme = ((S.state && S.state.bundle) || {}).theme || {};
  const color = (k, label) => { const i = h('input', {type: 'color', value: colors[k] || theme[k] || (k === 'highlight' ? '#FFD84D' : '#000000'), 'aria-label': label, title: label});
    i.addEventListener('change', () => save({brand: {colors: {[k]: i.value}}}, `${label} 색을 바꿨어요`)); return h('label', {class: 'col'}, i, h('span', {class: 'small muted'}, label)); };
  const font = h('select', {class: 'in', 'aria-label': '글꼴', onchange: e => save({brand: {font: e.target.value}})},
    Object.entries({'': '자동(있는 글꼴 가운데 가장 좋은 것)', noto: '본고딕(Noto)', pretendard: '프리텐다드', paperlogy: '페이퍼로지', blackhan: '블랙한산스(제목)'}).map(([k, v]) => h('option', {value: k, selected: (br.font || '') === k}, v)));
  const style = h('textarea', {class: 'in', rows: '2', style: 'width:100%;height:auto;padding:8px', placeholder: '그림 스타일(영어가 가장 잘 그려져요)'}, br.image_style || '');
  const maxi = h('input', {class: 'in mono', type: 'number', min: '0', max: '12', value: br.max_images ?? 5, style: 'width:80px', 'aria-label': '영상 한 편 그림 수'});
  const tog = (on, label, fn) => h('button', {type: 'button', class: 'btn sm ' + (on ? 'pri' : ''), onclick: fn}, on ? '켜짐' : '꺼짐');
  // 2026-12-06: 영상 엔진 3(웹 모션그래픽) — 디자인하는AI 스타일
  const eng = h('select', {class: 'in', 'aria-label': '영상 엔진', onchange: e => save({brand: {engine: e.target.value}}, '영상 엔진을 바꿨어요')},
    [['', '기본(그림 카드)'], ['web', '웹 모션그래픽(유리 카드·흐름도·지도)']].map(([k, v]) => h('option', {value: k, selected: (br.engine || '') === k}, v)));
  const wt = br.web_theme || {};
  const wcolor = (k, label, dflt) => { const i = h('input', {type: 'color', value: wt[k] || dflt, 'aria-label': label, title: label});
    i.addEventListener('change', () => save({brand: {web_theme: {[k]: i.value}}}, `${label} 색을 바꿨어요`)); return h('label', {class: 'col'}, i, h('span', {class: 'small muted'}, label)); };
  return h('div', {class: 'card'}, h('h2', {'data-en': 'VIDEO · BRAND'}, '영상 설정 · 브랜드 키트'),
    h('div', {class: 'kv'},
      h('span', null, '영상 엔진'), h('span', {class: 'row'}, eng, h('span', {class: 'muted small'}, '웹 모션그래픽: 목소리에 맞춰 유리 카드·숫자·흐름도·지도·앱 화면이 움직이는 설명 영상. 새로 만드는 영상부터 적용돼요')),
      br.engine === 'web' ? h('span', null, '웹 모션그래픽 색') : null,
      br.engine === 'web' ? h('span', {class: 'row'}, wcolor('glow1', '왼쪽 빛', '#2E5BB0'), wcolor('glow2', '오른쪽 빛', '#4A81C7'), wcolor('accent', '숫자·강조', '#8EC5FF'), wcolor('title', '빛 글자', '#A9C8FF'), wcolor('bg', '바탕', '#121319')) : null,
      h('span', null, '주력 형식'), h('span', {class: 'row'}, main, h('span', {class: 'muted small'}, '새 카드의 기본 형태. "롱폼 + 쇼츠 뽑기"는 롱폼을 다 만들면 쇼츠를 알아서 뽑아요')),
      h('span', null, '목소리 빠르기'), h('span', {class: 'row'}, chSpeed(st, save), h('span', {class: 'muted small'}, '새로 만드는 영상의 기본 빠르기. 화면·자막도 같이 빨라져요. 영상마다 편집실 \'빠르기\'에서 바꿀 수 있어요')),
      h('span', null, '검수 통과하면 바로 올리기'), h('span', {class: 'row'}, tog(au.upload_after_check !== false, '', () => act(() => POST('/api/auto', {upload_after_check: !(au.upload_after_check !== false)}), '바꿨어요')),
        h('span', {class: 'muted small'}, '영상·썸네일을 보고 "검수 통과"를 누르면 바로 예약 업로드해요')),
      h('span', null, '쇼츠 맨 앞 썸네일'), h('span', {class: 'row'}, frontSel(st, save),
        h('span', {class: 'muted small'}, '검수에서 고른 썸네일을 쇼츠 영상 맨 앞에 붙여서 올려요(첫 화면 = 썸네일 · 인스타·틱톡도 같은 영상). 롱폼은 그대로예요')),
      h('span', null, '첫 공개 묶음'), launchRow(st, save),
      h('span', null, '쇼츠 하루 일정'), shortsRow(st, save),
      h('span', null, '전체 자동'), h('span', {class: 'row'}, tog(!!au.full, '', () => {
        if (!au.full && S.armed !== 'full') { S.armed = 'full'; toast('한 번 더 누르면 전체 자동을 켜요. 검수를 통과시키고 추천 썸네일로 바로 올려요.', 'bad'); setTimeout(() => { S.armed = ''; }, 6000); return; }
        S.armed = ''; act(() => POST('/api/auto', {full: !au.full}), au.full ? '전체 자동을 껐어요' : '전체 자동을 켰어요'); }),
        h('span', {class: 'muted small'}, '켜면 검수·썸네일 고르기·올리기까지 알아서 해요(올리면 안 되는 문제가 남았을 때만 멈추고 알려요)')),
      h('span', null, '브랜드 색'), h('span', {class: 'row'}, color('background', '바탕'), color('background2', '바탕2'), color('accent', '포인트'), color('highlight', '강조 글자'), color('text', '글자'), color('muted', '흐린 글자')),
      h('span', null, '글꼴'), h('span', {class: 'row'}, font, fontFiles()),
      h('span', null, '그림 스타일'), h('div', null, style, h('button', {type: 'button', class: 'btn sm', onclick: () => save({brand: {image_style: style.value}})}, '스타일 저장')),
      h('span', null, '영상 한 편 그림 수'), h('span', {class: 'row'}, maxi, h('button', {type: 'button', class: 'btn sm', onclick: () => save({brand: {max_images: +maxi.value}})}, '저장'), h('span', {class: 'muted small'}, '그림 한 장에 50~200원쯤(제미니)')),
      h('span', null, 'AI 그림 표시'), h('span', {class: 'row'}, tog(br.ai_label !== false, '', () => save({brand: {ai_label: !(br.ai_label !== false)}})),
        h('span', {class: 'muted small'}, '실제처럼 보이는 AI 그림을 쓰면 유튜브에 "합성 콘텐츠"로 표시해요')),
      h('span', null, '맨 밑 AI 문구'), h('span', {class: 'row'}, tog(br.ai_mark !== false, '', () => save({brand: {ai_mark: !(br.ai_mark !== false)}})),
        h('span', {class: 'muted small'}, '새로 만드는 영상 맨 밑 가운데에 작게 "AI 영상입니다"를 넣어요(판매원·광고 표시는 위쪽에 그대로)'))));
}

function frontSel(st, save) {         // 0.7.6: 쇼츠 맨 앞 썸네일(초 · 0 이면 끔)
  const cur = st.thumb_front === undefined || st.thumb_front === null ? 1 : +st.thumb_front;
  const sel = h('select', {class: 'in sm', 'aria-label': '쇼츠 맨 앞 썸네일'},
    [[0, '끔'], [0.5, '0.5초'], [1, '1초'], [1.5, '1.5초'], [2, '2초']].map(([v, t]) => h('option', {value: String(v), selected: Math.abs(cur - v) < 0.01}, t)));
  sel.addEventListener('change', () => save({thumb_front: +sel.value}, +sel.value ? `쇼츠 맨 앞에 썸네일을 ${sel.value}초 붙여서 올려요` : '쇼츠 맨 앞 썸네일을 껐어요'));
  return sel;
}

function chSpeed(st, save) {          // 채널 기본 목소리 빠르기(새 영상)
  const sel = h('select', {class: 'in sm', 'aria-label': '새 영상 목소리 빠르기'}, spdOpts(st.voice_speed || 1.2));
  sel.addEventListener('change', () => save({voice_speed: +sel.value}, `새 영상은 목소리를 ${spdTxt(+sel.value)}로 읽혀요`));
  return sel;
}

function launchRow(st, save) {
  const L = Object.assign({on: false, count: 3, gap_days: 3}, st.launch || {});
  const info = (S.state && S.state.launch) || {};
  const num = (k, lo, hi, label) => { const i = h('input', {class: 'in mono', type: 'number', min: String(lo), max: String(hi), value: L[k], style: 'width:64px', 'aria-label': label});
    i.addEventListener('change', () => save({launch: {[k]: +i.value}}, `${label}: ${i.value}`)); return i; };
  const state = info.fixed ? `공개 시각을 잡았어요: ${md(info.fixed)} ${hm(info.fixed)}` :
    (L.on ? `비공개로 기다리는 영상 ${(info.batch || []).length}/${L.count}개` : '');
  return h('div', null,
    h('span', {class: 'row'}, h('button', {type: 'button', class: 'btn sm ' + (L.on ? 'pri' : ''), onclick: () => save({launch: {on: !L.on}}, L.on ? '첫 공개 묶음을 껐어요' : '첫 공개 묶음을 켰어요')}, L.on ? '켜짐' : '꺼짐'),
      num('count', 2, 5, '한꺼번에 공개할 개수'), h('span', {class: 'small'}, '개 한꺼번에 →'), num('gap_days', 1, 7, '그다음 쉬는 날'), h('span', {class: 'small'}, '일 쉬고 → 원래 간격')),
    h('p', {class: 'muted small'}, '채널 처음에만: 검수 통과한 영상은 비공개로 올려 두고, 다 모이면 같은 시각에 한꺼번에 공개해요.' + (state ? ' 지금: ' + state : '')),
    (L.on && !info.fixed && (info.batch || []).length) ? h('button', {type: 'button', class: 'btn sm', disabled: !!job('launch'), onclick: () => {
      if (S.armed !== 'launch') { S.armed = 'launch'; toast(`한 번 더 누르면 모인 ${(info.batch || []).length}개만 먼저 공개 예약해요.`, 'bad'); setTimeout(() => { S.armed = ''; }, 6000); return; }
      S.armed = ''; act(() => POST('/api/launch/now', {}), '모인 영상의 공개 시각을 잡는 중이에요'); }}, '모인 영상만 먼저 공개 예약') : null);
}

function shortsRow(st, save) {        // 0.6.3 보완: 쇼츠는 묶음에 넣지 않고 하루 정한 시각마다 하나씩
  const Q = Object.assign({on: false, times: ['12:00', '21:00']}, st.shorts_slots || {});
  const times = Q.times || [];
  const inp = h('input', {class: 'in mono', value: times.join(', '), style: 'width:150px', 'aria-label': '쇼츠 올릴 시각(쉼표로)'});
  return h('div', null,
    h('span', {class: 'row'}, h('button', {type: 'button', class: 'btn sm ' + (Q.on ? 'pri' : ''), onclick: () => save({shorts_slots: {on: !Q.on}}, Q.on ? '쇼츠 하루 일정을 껐어요' : '쇼츠 하루 일정을 켰어요')}, Q.on ? '켜짐' : '꺼짐'),
      inp, h('button', {type: 'button', class: 'btn sm', onclick: () => save({shorts_slots: {times: inp.value}}, `쇼츠 올릴 시각: ${inp.value}`)}, '시각 저장')),
    h('p', {class: 'muted small'}, `켜면 쇼츠는 첫 공개 묶음에 넣지 않고 하루 ${times.length}번(${times.join('·')})에 하나씩 공개해요. ` +
      '롱폼에서 뽑은 쇼츠는 그 롱폼이 공개된 뒤에 나가고, 다음 롱폼은 앞 롱폼들의 쇼츠가 다 나간 뒤에 원래 간격대로 나가요.'));
}

function fontFiles() {
  const f = (S.fonts && S.fonts.installed) || null;
  const j = job('fonts');
  if (!S.fonts && !S.fontsAsked) { S.fontsAsked = true; GET('/api/fonts').then(d => { S.fonts = d; paint(); }).catch(() => {}); }
  const all = f && Object.values(f).every(Boolean);
  return h('span', {class: 'row small'}, f ? Object.entries(f).map(([k, v]) => h('span', {class: 'tag ' + (v ? 'ok' : '')}, `${k} ${v ? '있음' : '없음'}`)) : null,
    all ? null : h('button', {type: 'button', class: 'btn sm', disabled: !!j, onclick: () => act(() => POST('/api/fonts/install').then(() => { S.fonts = null; S.fontsAsked = false; }), '글꼴을 받는 중이에요(무료·OFL)')}, j ? '받는 중…' : '좋은 글꼴 받기'));
}

function footageBlock(p, st) {
  const fp = p.footage || {}; const v = p.video;
  const f = h('input', {type: 'file', accept: 'video/*', class: 'in', 'aria-label': '영상 파일'});
  const bar = h('div', {class: 'bar hide'}, h('i', {style: 'width:0%'}));
  const up = h('div', {class: 'row'}, f, h('button', {type: 'button', class: 'btn pri', disabled: !!cardJob(p.id), onclick: async () => {
    const file = f.files && f.files[0]; if (!file) return toast('영상 파일을 골라 주세요.', 'bad');
    bar.classList.remove('hide');
    try { await putFile(p.id, file, x => { bar.firstChild.style.width = pct(x); }); toast('다 올렸어요. 자동 편집을 시작했어요', 'ok'); loadCard(true); } catch (e) { toast(e.message, 'bad'); }
  }}, fp.src ? '다른 영상으로 바꾸기' : '영상 올리고 자동 편집'), bar);
  if (!v) return h('div', {class: 'bb'}, h('p', {class: 'muted small'}, fp.parent ? '롱폼에서 뽑은 쇼츠예요. 곧 자동으로 만들어요.' : '찍은 영상을 올리면 자동으로 편집해요(받아쓰기·자르기·자막·흐리게·썸네일).'),
    fp.parent ? h('button', {type: 'button', class: 'btn', onclick: () => act(() => POST(`/api/footage/${p.id}/start`), '편집을 시작했어요')}, '지금 만들기') : up);
  return h('div', {class: 'bb'},
    h('div', {class: 'vwrap ' + (v.shape === 'long' ? 'wide' : '')}, h('video', {controls: true, preload: 'metadata', playsinline: true, src: fileUrl(p.id, v.file, v.at)})),
    h('div', {class: 'row small'}, h('span', {class: 'tag'}, `${Math.round(v.seconds)}초`), v.cut ? h('span', {class: 'tag'}, `${v.cut}초 잘라 냄`) : null,
      h('a', {class: 'btn sm', href: fileUrl(p.id, v.file, v.at), download: `${p.title}.mp4`}, '영상 내려받기 (MP4)'),
      h('span', {class: 'tag ' + (v.blurred ? 'warn' : '')}, `흐리게 ${v.blurred || 0}곳`), (fp.shorts || []).length ? h('span', {class: 'tag teal'}, `쇼츠 ${fp.shorts.length}개 뽑음`) : null,
      (v.problems || []).length ? h('span', {class: 'tag bad'}, v.problems.join(' · ')) : null),
    (fp.chapters || []).length ? h('details', null, h('summary', null, `장 나누기 ${fp.chapters.length}개`), h('div', {class: 'pre small'}, fp.chapters.join('\n'))) : null,
    thumbBox(p),
    h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn', disabled: !!cardJob(p.id), onclick: () => act(() => POST(`/api/footage/${p.id}/start`), '다시 편집해요')}, '처음부터 다시 편집'), okBtn(p, 'edit')),
    fp.parent ? null : h('details', null, h('summary', null, '다른 영상으로 바꾸기'), up));
}
