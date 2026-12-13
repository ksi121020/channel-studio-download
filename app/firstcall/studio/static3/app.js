/* 채널 스튜디오 0.5.2 · 3안 편집 프로그램형 화면(시안 '채널 스튜디오 새 화면 예상' 3안). PC·휴대폰 같이 쓴다.
   - 머리 줄(메뉴·채널 탭·자동 운영 상태) · 5단계 줄(조사·회의·제작·올리기·성과) · 왼쪽 영상 목록 · 가운데 화면 · 아래 상태 줄
   - 0.5.2: 9단계를 5단계로 줄였다. 기획·대본·장면·목소리·편집·검사는 '제작' 한 칸 안에서 자동으로 지나간다(STAGE_KEYS 그대로)
   - 시작 화면은 '자동화 지도', 만드는 모습은 '제작 라이브'(live.js), 작업 카드·편집실은 work.js
   - 예전 화면은 /old 에 그대로 있다(기능을 빼지 않았다). */
'use strict';
const BUILD = '0.7.5';

/* ---------------------------------------------------------------- 작은 도구 */
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style') el.style.cssText = v;
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k === 'html') el.innerHTML = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  add(el, kids);
  return el;
}
function add(el, ...kids) {
  for (const k of kids.flat(9)) {
    if (k === null || k === undefined || k === false) continue;
    el.appendChild(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return el;
}
function clear(el, ...kids) { el.replaceChildren(); return add(el, kids); }
function once(el, sig, build) { if (el._sig === sig) return false; el._sig = sig; clear(el, build()); return true; }   // 바뀐 것이 있을 때만 다시 그린다
const $ = (sel, el) => (el || document).querySelector(sel);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const pct = x => `${Math.max(0, Math.min(100, Math.round((x || 0) * 100)))}%`;
const sleep = ms => new Promise(r => setTimeout(r, ms));
function store(k, v) { try { if (v === undefined) return localStorage.getItem('studio.' + k); localStorage.setItem('studio.' + k, v); } catch (e) { return null; } }
function hm(iso) { if (!iso) return ''; const d = new Date(iso); return isNaN(d) ? String(iso).slice(11, 16) : `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; }
function hms(t) { const d = new Date(t * 1000); return [d.getHours(), d.getMinutes(), d.getSeconds()].map(x => String(x).padStart(2, '0')).join(':'); }
function md(iso) { if (!iso) return ''; const d = new Date(iso); return isNaN(d) ? String(iso).slice(5, 10) : `${d.getMonth() + 1}/${d.getDate()}`; }
function won(n) { return '₩' + Math.round(n || 0).toLocaleString('ko-KR'); }
function dur(sec) { sec = Math.max(0, Math.round(sec)); const m = Math.floor(sec / 60), s = sec % 60; return m ? `${m}분${s ? ` ${s}초` : ''}` : `${s}초`; }
function rich(text) {           // **굵게**, '- ' 목록만 살린다(나머지는 글자 그대로)
  return esc(text).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/^- /gm, '• ');
}

/* ---------------------------------------------------------------- 상태 */
const S = {
  bundle: store('bundle') || 'main', scope: store('scope') || 'all', tab: 'start',
  state: null, bundles: [], events: [], st: {}, ev: {}, live: {}, chat: {}, chatBid: store('chatBid') || '',
  notify: null, devices: null, autostart: null, pair: null, offline: '', menu: '',
  meetingId: null, meeting: null, meetingRev: -1, armed: '',
  roadmap: null, picks: new Set(),
  voice: {provider: 'elevenlabs', q: '', gender: '', model: store('model') || 'eleven_v4', lib: null, picked: new Map(),
          samples: null, loading: false},
  jobsSeen: new Map(), mounted: '',
};
/* 화면: multi = 두 채널을 같이 보여 줄 수 있는 화면, stage = 9단계 줄에서 불이 들어오는 칸 */
const SCREENS = {
  start: {name: '자동화 지도', multi: true, noStage: true, noSide: true, flush: true},
  live: {name: '제작 라이브', multi: true, flush: true},
  list: {name: '영상 목록', multi: true},
  meet: {name: '회의실', stage: 2, flush: true},
  research: {name: '조사 · 터지는 공식', stage: 1},
  map: {name: '주제 지도'},
  stage: {name: '제작', stage: 3},
  upload: {name: '올리기', stage: 4, flush: true},
  voice: {name: '목소리 고르기'},
  perf: {name: '성과 관리', stage: 5},
  conn: {name: '연결 센터', multi: true, flush: true},
  alert: {name: '알림', multi: true, flush: true},
  card: {name: '편집실', keep: true},
  setup: {name: '처음 설정', multi: true, noStage: true, noSide: true, flush: true},     // 배포판(2026-12-11)
};
/* 0.5.2: 대표님이 보는 단계는 다섯 개. 제작 안쪽 단계(기획~검사)는 STAGE_KEYS 로 그대로 돈다 */
const STAGE9 = [
  {no: 1, name: '조사', tab: 'research'}, {no: 2, name: '회의', tab: 'meet'},
  {no: 3, name: '제작', key: 'make', tab: 'stage', sub: ['plan', 'script', 'voice', 'edit', 'check']},
  {no: 4, name: '올리기', tab: 'upload', sub: ['schedule']}, {no: 5, name: '성과', tab: 'perf'},
];
const STAGE_KEYS = ['plan', 'script', 'voice', 'edit', 'check', 'schedule'];
const MAKE_KEYS = ['plan', 'script', 'voice', 'edit', 'check'];
const STAGE_NO = {plan: 3, script: 3, voice: 3, edit: 3, check: 3, schedule: 4, done: 5};
const SUB_KO = {plan: '기획', script: '대본', voice: '장면·목소리', edit: '편집', check: '검사', schedule: '올리기'};
const SUB_WHAT = {
  plan: '주제에 맞는 자료를 찾고 대본에 쓸 사실만 골라요',
  script: '회의에서 정한 말투로 대사를 쓰고 법·사실 검수를 해요',
  voice: '정해 둔 목소리로 읽고, 장면 그림(제미니)을 그려요',
  edit: '자막·효과음·음악을 붙여 영상과 썸네일 후보를 만들어요',
  check: '가림 영역·소리·글자 수를 자동으로 봐요(전체 자동이면 통과까지)',
  schedule: '유튜브 예약 · 인스타·페북 자동 · 틱톡 딸깍 · 블로그 임시저장',
};
const DOT = {main: '#F0A36C', ch02: '#4CC38A'};
const DOT_MORE = ['#7FB4F5', '#D79BF0', '#F07C9B', '#E8D36B'];

/* 채널(묶음) 도우미 */
function bundleIds() {
  const ids = S.bundles.length ? S.bundles.map(b => b.id) : [S.bundle];
  return ids.slice().sort((a, b) => (a === 'main') - (b === 'main'));      // 시안 순서: 매일세잔 → 첫콜막콜
}
function bname(bid) {
  const b = S.bundles.find(x => x.id === bid);
  return (b && b.name) || ((S.st[bid] || {}).bundle || {}).name || '채널';
}
function bcolor(bid) {
  if (DOT[bid]) return DOT[bid];
  const i = bundleIds().indexOf(bid);
  return DOT_MORE[(i < 0 ? 0 : i) % DOT_MORE.length];
}
function scopeIds() { return S.scope === 'all' ? bundleIds() : [S.scope]; }
function scopeStates() { return scopeIds().map(b => S.st[b]).filter(Boolean); }
function cardsOf(bid) { return (((S.st[bid] || {}).projects) || []).filter(p => !p.archived).map(p => ({...p, bid})); }
function jobsOf(bid) { return ((S.st[bid] || {}).jobs) || []; }
function cardJobIn(bid, id) { return jobsOf(bid).find(j => j.ref === id && ['queued', 'running'].includes(j.status)); }

/* ---------------------------------------------------------------- 서버와 말하기 */
async function api(method, path, body, bundle) {
  const opt = {method, credentials: 'same-origin', headers: {'X-Studio': '1', 'X-Bundle': bundle || S.bundle}};
  if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  let r;
  try { r = await fetch(path, opt); } catch (e) { throw new Error('PC 스튜디오에 닿지 않아요. PC가 켜져 있는지 봐 주세요.'); }
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (r.status === 401) throw new Error('출입이 끊겼어요. PC에서 스튜디오를 다시 열거나 이 기기를 다시 등록해 주세요.');
  if (!r.ok) throw new Error((data && data.error) || `요청이 실패했어요(${r.status}).`);
  return data;
}
const GET = (p, b) => api('GET', p, undefined, b);
const POST = (p, body, b) => api('POST', p, body || {}, b);
function toast(text, kind) {
  const t = h('div', {class: 'toast ' + (kind || '')}, text);
  $('#toasts').appendChild(t);
  setTimeout(() => t.remove(), kind === 'bad' ? 7000 : 3500);
}
async function act(fn, okText) {
  try { const r = await fn(); if (okText) toast(okText, 'ok'); return r; }
  catch (e) { toast(e.message || String(e), 'bad'); return null; }
  finally { paint(); }
}
function newVersion(v) {             // 0.5.2: PC에 새 판이 깔리면 열려 있던 화면(휴대폰 포함)도 바로 새 화면으로
  if (!v || v === BUILD) return;
  let done = '';
  try { done = sessionStorage.getItem('studio.reloadFor') || ''; } catch (e) { /* */ }
  if (done === v) return;                // 한 번 새로 불렀는데도 다르면 더 부르지 않는다
  try { sessionStorage.setItem('studio.reloadFor', v); } catch (e) { /* */ }
  location.reload();
}
function job(kind) { return ((S.state && S.state.jobs) || []).find(j => j.kind === kind && ['queued', 'running'].includes(j.status)); }

/* ---------------------------------------------------------------- 불러오기 */
let polling = false;
async function poll() {
  if (polling) return; polling = true;
  try {
    await Promise.all(bundleIds().map(async bid => {
      const prev = S.st[bid];
      try {
        const st = await GET('/api/state?since=' + (prev ? (prev.last_event || 0) : 0), bid);
        if (prev && prev.bundle && st.bundle && prev.bundle.id !== st.bundle.id) S.ev[bid] = [];
        S.ev[bid] = (S.ev[bid] || []).concat((st.events || []).map(e => ({...e, bid}))).slice(-150);
        S.st[bid] = st;
        newVersion(st.version);
        if (st.bundles && st.bundles.length) S.bundles = st.bundles;
        watchJobs(bid, st.jobs || []);
        if (bid === S.bundle) S.offline = '';
      } catch (e) { if (bid === S.bundle) S.offline = e.message; }
    }));
    if (!bundleIds().includes(S.bundle) && S.bundles.length) useBundle(bundleIds()[0]);
    if (S.scope !== 'all' && !bundleIds().includes(S.scope)) S.scope = 'all';
    S.state = S.st[S.bundle] || null;
    S.events = S.ev[S.bundle] || [];
  } finally { polling = false; }
  paint();
}
async function pollNotify() {
  try { S.notify = await GET('/api/notify'); } catch (e) { /* 화면만 그대로 */ }
  paint();
}
function watchJobs(bid, jobs) {       // 일이 끝나면 그 일과 관련된 자료를 새로 받는다
  const ready = S.jobsReady || (S.jobsReady = {});
  const first = !ready[bid]; ready[bid] = true;
  for (const j of jobs) {
    const key = bid + ':' + j.id;
    const was = S.jobsSeen.get(key);
    S.jobsSeen.set(key, j.status);
    if (first || was === j.status || !['done', 'failed'].includes(j.status)) continue;
    if (j.status === 'failed') toast(`${bundleIds().length > 1 ? `[${bname(bid)}] ` : ''}${j.title}: ${j.error || '실패했어요'}`, 'bad');
    if (['meeting', 'minutes', 'finalize', 'draft', 'picture'].includes(j.kind) && S.chat[bid]) S.chat[bid].rev = -1;
    if (bid !== S.bundle) continue;
    if (j.kind === 'roadmap') loadRoadmap();
    if (j.kind === 'voicesample') loadSamples();
    if (['meeting', 'minutes', 'finalize', 'draft'].includes(j.kind)) S.meetingRev = -1;
    if (S.card && S.card.id && j.ref === S.card.id) loadCard(true);
    if (j.kind === 'research' && S.tab === 'research') loadViral();
  }
}
async function loadMeeting(force, tried) {
  if (!S.meetingId) return;
  const row = ((S.state && S.state.meetings) || []).find(m => m.id === S.meetingId);
  if (!force && row && row.rev === S.meetingRev && S.meeting) return;
  try { S.meeting = await GET('/api/meeting/' + S.meetingId); S.meetingRev = row ? row.rev : -1; }
  catch (e) {
    if (!/회의를 찾지 못했어요/.test(String(e.message || ''))) toast(e.message, 'bad');
    else {                                 // 0.5.9: 다른 기기에서 지운 회의면 남은 회의로 조용히 넘어간다
      const skip = new Set(tried || []); skip.add(S.meetingId);
      if (S.state && S.state.meetings) S.state.meetings = S.state.meetings.filter(m => !skip.has(m.id));   // 다음 새로 받기 전까지 다시 고르지 않게
      const next = ((S.state && S.state.meetings) || []).find(m => !skip.has(m.id));
      S.meetingId = next ? next.id : null; S.meeting = null; S.meetingRev = -1;
      if (next) return loadMeeting(true, [...skip]);
    }
  }
  paint();
}
async function loadRoadmap() { try { S.roadmap = await GET('/api/roadmap'); } catch (e) { toast(e.message, 'bad'); } paint(); }
async function loadLibrary(fresh) {
  const v = S.voice; v.loading = true; paint();
  try {
    const q = new URLSearchParams({provider: v.provider, q: v.q, gender: v.gender, fresh: fresh ? '1' : ''});
    v.lib = await GET('/api/voice/library?' + q);
  } catch (e) { toast(e.message, 'bad'); }
  v.loading = false; paint();
}
async function loadSamples() { try { S.voice.samples = await GET('/api/voice/samples'); } catch (e) { /* 없으면 그대로 */ } paint(); }
async function loadConn() {
  if (isMember()) { paint(); return; }      // PC 전체 설정(기기·자동 시작·제미니 키)은 대표님만
  try { S.devices = await GET('/api/devices'); } catch (e) { /* */ }
  try { S.autostart = await GET('/api/autostart'); } catch (e) { /* */ }
  try { S.gemini = await GET('/api/gemini'); } catch (e) { /* */ }      // 10분 안에 본 결과면 다시 부르지 않는다
  try { S.people = await GET('/api/people'); } catch (e) { /* */ }
  paint();
}
/* 0.5.3: 누구인지(대표님은 모든 채널, 초대한 사람은 정해 준 채널만). 초대한 사람이면 채널 목록을 그 사람 것으로 */
async function whoAmI() {
  try { S.me = await GET('/api/me'); } catch (e) { S.me = null; }
  if (S.me && !S.me.owner) {
    S.bundles = S.me.bundles || [];
    const ids = S.bundles.map(b => b.id);
    if (ids.length && !ids.includes(S.bundle)) { S.bundle = ids[0]; store('bundle', S.bundle); }
    if (S.scope !== 'all' && !ids.includes(S.scope)) { S.scope = 'all'; store('scope', 'all'); }
  }
}
function isMember() { return !!(S.me && S.me.owner === false); }

/* ---------------------------------------------------------------- 뼈대 */
let R = {};
function mount() {
  const app = $('#app');
  R = {
    app,
    hd: h('header', {class: 'hd'}),
    sg: h('nav', {class: 'sg', 'aria-label': '제작 9단계'}),
    alert: h('div', {class: 'alertbar hide', role: 'alert'}),
    bin: h('aside', {class: 'bin', 'aria-label': '영상 목록'}),
    page: h('section', {class: 'page'}),
    ft: h('footer', {class: 'ft'}),
    bnav: h('nav', {class: 'bnav', role: 'tablist', 'aria-label': '화면 고르기'}),
  };
  R.mn = h('main', {class: 'mn'}, R.page);
  clear(app, R.hd, R.sg, R.alert, h('div', {class: 'bd'}, R.bin, R.mn), R.ft, R.bnav);
}
function go(tab) {
  if (!SCREENS[tab]) tab = 'live';
  if (S.tab !== tab && S.tab !== 'card') S.prevTab = S.tab;
  const sc = SCREENS[tab];
  if (!sc.multi && !sc.keep && S.scope === 'all') { S.scope = S.bundle; store('scope', S.scope); }   // 한 채널 화면은 그 채널 탭에 불을 켠다
  S.tab = tab; store('tab', tab); S.mounted = ''; S.menu = '';
  if (tab === 'card' && S.card && S.card.id) { store('card', S.card.id); store('cardBid', S.bundle); }
  if (tab === 'meet' && !S.meetingId) pickMeeting();
  if (tab === 'map' && !S.roadmap) loadRoadmap();
  if (tab === 'voice') { if (!S.voice.lib) loadLibrary(); if (!S.voice.samples) loadSamples(); }
  if (tab === 'conn' || tab === 'alert') loadConn();
  paint();
  window.scrollTo(0, 0);
}
function useBundle(bid) {             // 일하는 채널을 바꾼다(회의실·작업 카드 같은 한 채널 화면이 쓰는 채널)
  if (!bid || bid === S.bundle) return;
  S.bundle = bid; store('bundle', bid);
  S.state = S.st[bid] || null; S.events = S.ev[bid] || [];
  S.meetingId = null; S.meeting = null; S.meetingRev = -1; S.roadmap = null; S.viral = null; S.picks.clear();
  S.voice.lib = null; S.voice.samples = null; S.voice.picked.clear(); S.gemini = null; S.fonts = null; S.fontsAsked = false;
  S.mounted = '';
}
function setScope(scope) {
  if (scope !== 'all' && !bundleIds().includes(scope)) return;
  S.scope = scope; store('scope', scope);
  if (scope !== 'all') useBundle(scope);
  const sc = SCREENS[S.tab] || {};
  if (scope === 'all' && !sc.multi) S.tab = 'live';     // 한 채널 화면에서 '전체'를 누르면 제작 라이브로
  if (S.tab === 'card' && S.card && S.card.bid && S.card.bid !== S.bundle) S.tab = 'live';
  go(S.tab);
}
function setBundle(id) { setScope(id); }               // 예전 이름(work.js·예전 화면 호환)
function pickMeeting() {
  const ms = (S.state && S.state.meetings) || [];
  if (ms.length) { S.meetingId = ms[0].id; S.meetingRev = -1; loadMeeting(true); }
}

/* ---------------------------------------------------------------- 그리기 */
function paint() {
  if (!R.hd) mount();
  const sc = SCREENS[S.tab] || {};
  R.app.classList.toggle('nostage', !!sc.noStage);
  R.app.classList.toggle('noside', !!sc.noSide);
  paintTop(); paintStages(); paintAlert(); paintSide(); paintFoot(); paintBnav();
  const key = S.tab + ':' + S.bundle + ':' + (sc.multi ? S.scope : '');
  if (S.mounted !== key) {
    S.mounted = key; clear(R.page); R.page.className = 'page' + (sc.flush ? ' flush' : '');
    MOUNT[S.tab] && MOUNT[S.tab]();
  }
  PAINT[S.tab] && PAINT[S.tab]();
}

/* 머리 줄: 이름 · 메뉴(파일·편집·보기·도움말) · 채널 탭 · 자동 운영 상태 */
const MENUS = [
  {id: 'file', name: '파일', items: () => [
    ['새 영상 카드 만들기', () => go('stage')],
    ['내가 찍은 영상 올리기', () => go('stage')],
    ['영상 설정 · 브랜드 키트', () => go('conn')],
    ['새 채널 만들기(차례대로)', () => { S.nw.want = 'name'; S.nw.creating = true; go('newch'); }, 'newch'],
    '-',
    isMember() ? null : [S.armed === 'restart' ? '한 번 더 누르면 다시 켜요' : '스튜디오 다시 켜기', restartStudio],
  ]},
  {id: 'edit', name: '편집', items: () => [
    ['편집실 · 열던 영상', () => { const id = store('card'); if (id) openCard(id, store('cardBid') || S.bundle); else { toast('영상 목록에서 고칠 영상을 눌러 주세요.'); go('live'); } }],
    ['목소리 고르기', () => go('voice')],
    ['영상 설정 · 브랜드 키트', () => go('conn')],
  ]},
  {id: 'view', name: '보기', items: () => [
    ['제작 라이브', () => go('live'), 'live'],
    ['1 조사 · 터지는 공식', () => go('research'), 'research'],
    ['2 회의실', () => go('meet'), 'meet'],
    ['3 제작 (기획·대본·장면·목소리·편집·검사)', () => go('stage'), 'stage'],
    ['4 올리기 (유튜브·인스타·페북·틱톡·블로그)', () => go('upload'), 'upload'],
    ['5 성과 관리', () => go('perf'), 'perf'],
    ['주제 지도', () => go('map'), 'map'],
    ['목소리 고르기', () => go('voice'), 'voice'],
    '-',
    ['연결 센터', () => go('conn'), 'conn'],
    ['알림', () => go('alert'), 'alert'],
    S.setup && S.setup.release ? ['처음 설정 다시 보기', () => go('setup'), 'setup'] : null,
  ]},
  {id: 'help', name: '도움말', items: () => [
    ['자동화 지도 (시작 화면)', () => go('start'), 'start'],
    ['예전 화면 (문제 있을 때만)', () => { location.href = '/old'; }],
  ]},
];
function curKey() { return S.tab; }
function menuDrop(items) {
  return h('div', {class: 'mdrop', role: 'menu'}, items.filter(Boolean).map(it => it === '-' ? h('hr') :
    h('button', {type: 'button', role: 'menuitem', 'aria-current': String(!!it[2] && it[2] === curKey()),
      onclick: e => { e.stopPropagation(); S.menu = ''; it[1](); paint(); }}, it[0])));
}
async function restartStudio() {
  if (S.armed !== 'restart') { S.armed = 'restart'; S.menu = 'file'; setTimeout(() => { if (S.armed === 'restart') { S.armed = ''; paint(); } }, 6000); return; }
  S.armed = '';
  const r = await act(() => POST('/api/restart'));
  if (r) { toast(r.note || '다시 켜는 중이에요.', 'ok'); setTimeout(() => location.reload(), 9000); }
}
function autoMode() {             // 두 채널의 자동 제작 상태를 한 줄로(엔진이 알려 주는 mode 그대로)
  const sts = scopeStates();
  const modes = sts.map(st => (st.auto || {}).mode || 'none');
  const tip = sts.map(st => `${(st.bundle || {}).name || ''}: ${(st.auto || {}).text || '자동 제작 준비 전'}`).join('\n');
  if (!modes.length) return {cls: 'off', text: '연결 중…', tip: ''};
  const need = {approval: '검수 기다림', voice: '목소리 정하기 기다림', held: '멈춘 영상 있음', blocked: '멈춤 · 확인 필요'};
  const wait = modes.filter(m => need[m]);
  const fulls = sts.filter(st => (st.auto || {}).on).map(st => !!(st.auto || {}).full);
  const kind = fulls.length && fulls.every(Boolean) ? '전체 자동' : fulls.some(Boolean) ? '자동' : '반자동';
  if (modes.some(m => m === 'working' || m === 'idle'))
    return {cls: '', text: `${kind} 운영 중` + (wait.length ? ` · 확인 ${wait.length}곳` : ''), tip};
  if (modes.includes('blocked')) return {cls: 'stop', text: '자동 멈춤 · 확인 필요', tip};
  if (wait.length) return {cls: 'stop', text: `자동 운영 중 · ${need[wait[0]]}`, tip};
  if (modes.includes('off')) return {cls: 'off', text: '자동 제작 꺼짐', tip};
  return {cls: 'off', text: '자동 제작 준비 전', tip};
}
function connCount() {
  let ok = 0, all = 0;
  for (const st of scopeStates()) {
    const c = st.connections || {};
    const list = [!!c.claude, !!c.youtube, !!c.instagram, !!(c.voice && c.voice.ok), !!(c.gemini && c.gemini.ok)];
    ok += list.filter(Boolean).length; all += list.length;
  }
  return {ok, all};
}
function paintTop() {
  const start = S.tab === 'start';
  const am = autoMode();
  const cc = connCount();
  const alerts = (S.notify && S.notify.alerts) || [];
  const making = scopeIds().flatMap(cardsOf).filter(c => c.stage !== 'done');
  const avg = making.length ? making.reduce((a, c) => a + progressOf(c), 0) / making.length : 0;
  const cost = scopeStates().reduce((a, st) => a + (((st.cost || {}).today_krw) || 0), 0);
  const counts = Object.fromEntries(bundleIds().map(b => [b, cardsOf(b).length]));
  const sig = JSON.stringify([S.tab, S.menu, S.scope, S.armed === 'restart', am, cc, alerts.length, Math.round(avg * 100), cost, counts, S.offline,
    S.bundles.map(b => b.name), S.stageKey]);
  once(R.hd, sig, () => [
    h('strong', {class: 'appname'}, '채널 스튜디오'),
    h('nav', {class: 'menu', 'aria-label': '메뉴'},
      MENUS.map(m => h('span', {style: 'position:relative'},
        h('button', {type: 'button', class: 'mbtn' + (start && m.id === 'help' ? ' on' : ''), 'aria-haspopup': 'menu', 'aria-expanded': String(S.menu === m.id),
          onclick: e => { e.stopPropagation(); S.menu = S.menu === m.id ? '' : m.id; paint(); }}, m.name),
        S.menu === m.id ? menuDrop(m.items()) : null)),
      h('span', {style: 'position:relative'},
        h('button', {type: 'button', class: 'mbtn all', 'aria-haspopup': 'menu', 'aria-expanded': String(S.menu === 'all'),
          'aria-label': '메뉴', onclick: e => { e.stopPropagation(); S.menu = S.menu === 'all' ? '' : 'all'; paint(); }}, '☰'),
        S.menu === 'all' ? menuDrop([...MENUS[2].items(), '-', ...MENUS[0].items(), '-', ...MENUS[1].items().slice(1), '-', MENUS[3].items()[0]]) : null)),
    start ? null : h('div', {class: 'chtabs', role: 'tablist', 'aria-label': '채널 고르기'},
      h('button', {type: 'button', role: 'tab', 'aria-selected': String(S.scope === 'all'), onclick: () => setScope('all')},
        `전체 ${Object.values(counts).reduce((a, b) => a + b, 0)}`),
      bundleIds().map(b => h('button', {type: 'button', role: 'tab', 'aria-selected': String(S.scope === b), onclick: () => setScope(b)},
        h('span', {class: 'dot', style: `background:${bcolor(b)}`, 'aria-hidden': 'true'}), `${bname(b)} ${counts[b] || 0}`)),
      h('button', {type: 'button', class: 'addch', title: '새 채널을 차례대로 만들어요(이름 → 올릴 곳 → 정보 → 계정 → 목소리 → 방향)',
        onclick: () => { S.nw.want = 'name'; S.nw.creating = true; go('newch'); }}, '+ 새 채널')),
    h('div', {class: 'hst'},
      S.offline ? h('span', {class: 'hpill bad', title: S.offline}, h('span', {class: 'dot'}), 'PC와 끊김') : null,
      h('button', {type: 'button', class: 'auto ' + am.cls, title: am.tip + '\n\n누르면 자동 제작 켜기·멈추기·방식(반자동/전체 자동)을 바꿔요', onclick: () => go('stage')},
        h('i', {class: 'live' + (am.cls === 'stop' ? ' amb' : ''), 'aria-hidden': 'true'}), h('span', null, am.text)),
      start ? null : h('span', {class: 'prog', title: '만드는 중인 영상의 평균 진행률'}, '진행 ', h('strong', null, `${Math.round(avg * 100)}%`)),
      start ? null : h('button', {type: 'button', class: 'hpill ' + (cc.ok < cc.all ? 'warn' : 'ok'), onclick: () => go('conn')},
        h('span', {class: 'dot', 'aria-hidden': 'true'}), `연결 ${cc.ok}/${cc.all}`, cc.ok < cc.all ? h('span', {class: 'more'}, ` · 확인 ${cc.all - cc.ok}곳`) : null),
      !start && alerts.length ? h('button', {type: 'button', class: 'hpill bad', onclick: () => go('alert')}, h('span', {class: 'dot ring'}), `알림 ${alerts.length}`) : null,
      start ? null : h('span', {class: 'cost', title: 'Claude 사용료 기준 오늘 쓴 돈'}, '오늘 ', h('strong', null, won(cost))))]);
}

/* 5단계 줄 */
function stageInfo(states) {
  const cards = states.flatMap(st => ((st.projects || []).filter(p => !p.archived)));
  const jobs = states.flatMap(st => st.jobs || []);
  const running = j => ['queued', 'running'].includes(j.status);
  return STAGE9.map(sg => {
    let kind = 'wait', note = '', count = '', prog = 0;
    if (sg.no === 1) {
      const r = jobs.find(j => j.kind === 'research' && running(j));
      const reps = states.flatMap(st => st.reports || []);
      count = reps.length ? `${reps.length}` : '';
      if (r) { kind = 'run'; prog = r.progress; note = r.note || '조사 중'; }
      else if (reps.length) { kind = 'done'; prog = 1; const last = reps.map(x => x.created_at || '').sort().pop(); note = `최근 ${md(last)}`; }
      else note = '아직 없음';
    } else if (sg.no === 2) {
      const busy = states.some(st => (st.meetings || []).some(m => m.busy));
      const conf = states.filter(st => (st.direction || {}).confirmed);
      const n = states.reduce((a, st) => a + (st.meetings || []).length, 0);
      count = n ? `${n}` : '';
      if (busy) { kind = 'run'; prog = 0.5; note = '답을 쓰는 중'; }
      else if (conf.length && conf.length === states.length) { kind = 'done'; prog = 1; note = states.length === 1 ? '방향 확정' : '모두 확정'; }   // 0.6.3: 판 번호(v1)는 화면에 보이지 않게
      else if (n) { kind = 'you'; prog = conf.length / states.length; note = conf.length ? `${conf.length}/${states.length} 확정` : '확정 기다림'; }
      else note = '회의 전';
    } else if (sg.no === 3) {
      const here = [], runJobs = [];
      for (const st of states) {
        const mine = (st.projects || []).filter(p => !p.archived && MAKE_KEYS.includes(p.stage));
        here.push(...mine);
        runJobs.push(...(st.jobs || []).filter(j => j.status === 'running' && mine.some(c => c.id === j.ref)));
      }
      count = here.length ? `${here.length}편` : '';
      const you = here.filter(c => c.states[c.stage] === 'ready' && (c.stage === 'check' || !(c.auto && c.auto.on)));
      const bad = here.filter(c => c.states[c.stage] === 'failed' || (c.auto && c.auto.hold));
      prog = here.length ? here.reduce((a, c) => a + Math.min(1, MAKE_KEYS.indexOf(c.stage) / 5), 0) / here.length : 0;
      if (bad.length) { kind = 'you'; note = `멈춘 영상 ${bad.length}편`; }
      else if (runJobs.length) { kind = 'run'; const j = runJobs[0]; note = `${SUB_KO[(here.find(c => c.id === j.ref) || {}).stage] || ''} ${pct(j.progress)}`.trim(); }
      else if (you.length) { kind = 'you'; note = you.some(c => c.stage === 'check') ? '검수 통과 기다림' : '확인 기다림'; }
      else if (here.length) note = '차례 기다림';
      else { note = cards.length ? '만드는 영상 없음' : '회의 확정 뒤 시작'; }
    } else if (sg.no === 4) {
      const ready = cards.filter(c => c.states && c.states.check === 'approved');
      const left = ready.filter(c => !c.youtube_url && !c.skipped_youtube || Object.values(c.posts || {}).some(v => !v.state || v.state === 'failed'));
      const up = jobs.find(j => running(j) && ['stage', 'post', 'blog'].includes(j.kind) && ready.some(c => c.id === j.ref) && (j.kind !== 'stage' || /예약|올리/.test(j.title || '')));
      count = ready.length ? `${ready.length}편` : '';
      prog = ready.length ? (ready.length - left.length) / ready.length : 0;
      if (up) { kind = 'run'; note = up.note || '올리는 중'; prog = up.progress; }
      else if (left.length) { kind = 'you'; note = `남은 곳 있는 영상 ${left.length}편`; }
      else if (ready.length) { kind = 'done'; prog = 1; note = '모두 올림'; }
      else note = '검사 끝난 영상 없음';
    } else {
      const up = cards.filter(c => c.youtube_url);
      count = up.length ? `${up.length}편` : ''; kind = up.length ? 'done' : 'wait'; prog = up.length ? 1 : 0;
      note = up.length ? `올린 영상 ${up.length}편` : '올린 뒤 7일';
    }
    return {...sg, kind, note, count, prog};
  });
}
function curStageNo() {
  const sc = SCREENS[S.tab] || {};
  if (sc.stage) return sc.stage;
  if (S.tab === 'card' && S.card && S.card.data) return STAGE_NO[S.card.data.stage] || 0;
  return 0;
}
function paintStages() {
  if (S.tab === 'start') return;
  const info = stageInfo(scopeStates());
  const cur = curStageNo();
  const color = {done: 'var(--ok)', run: 'var(--teal)', you: 'var(--amb)', wait: 'var(--dim)'};
  once(R.sg, JSON.stringify([info.map(s => [s.kind, s.note, s.count, Math.round(s.prog * 100)]), cur]), () =>
    h('ol', null, info.map(s => h('li', {class: s.kind + (cur === s.no ? ' cur' + (s.kind === 'wait' ? ' run' : '') : '')},
      h('button', {type: 'button', 'aria-current': cur === s.no ? 'page' : null, 'aria-label': `${s.no}단계 ${s.name}: ${s.note}`, onclick: () => openStage(s)},
        h('div', {class: 'r1'}, h('span', {class: 'badge ' + (s.kind === 'wait' ? '' : s.kind)}, s.no), h('strong', null, s.name), h('span', {class: 'cnt'}, s.count)),
        h('div', {class: 'r2'}, h('span', {class: 'note'}, s.note), h('span', {class: 'pc'}, s.kind === 'wait' ? '—' : pct(s.prog))),
        h('span', {class: 'track'}, h('i', {style: `width:${pct(s.prog)};background:${color[s.kind]}`})))))));
}
function paintAlert() {
  // 0.7.4: '확인'을 누른 미리 알림(due:·tiktok:)은 위쪽 띠에서 내린다(알림 화면에는 처리할 때까지 남는다)
  const alerts = ((S.notify && S.notify.alerts) || []).filter(a => !(a.acked && /^(due|tiktok):/.test(a.key)));
  if (!alerts.length || S.tab === 'start') { R.alert.classList.add('hide'); return; }
  const a = alerts[0];
  R.alert.classList.remove('hide');
  once(R.alert, JSON.stringify([a.key, a.title, alerts.length]), () => [h('span', {class: 'dot ring', style: 'background:var(--red)'}), h('strong', null, a.title),
    h('span', {class: 'sub'}, [a.action || a.body, alerts.length > 1 ? ` · 외 ${alerts.length - 1}건` : ''].join('')),
    h('span', {class: 'acts'},
      h('button', {type: 'button', class: 'btn amb sm', onclick: () => go('alert')}, '지금 처리'),
      h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/notify/ack', {key: a.key}).then(d => { S.notify = d; }), '확인했어요')}, '확인'))]);
}

/* 영상 하나의 진행(9단계 가운데 3~8단계 기준)과 지금 상태 한 줄 */
function progressOf(c) {
  const idx = c.stage === 'done' ? 6 : Math.max(0, STAGE_KEYS.indexOf(c.stage));
  const j = jobsOf(c.bid || S.bundle).find(x => x.ref === c.id && x.status === 'running');
  return Math.min(1, (idx + (j ? j.progress : 0)) / 6);
}
function stageName(key) { return SUB_KO[key] || (key === 'done' ? '끝' : key); }
function stepText(key) { return MAKE_KEYS.includes(key) ? `제작 · ${SUB_KO[key]}` : key === 'schedule' ? '올리기' : key === 'done' ? '성과' : key; }
function statusOf(c) {
  const j = cardJobIn(c.bid || S.bundle, c.id);
  const st = (c.states || {})[c.stage];
  const name = stepText(c.stage);
  if (j && j.status === 'running') return {text: `${name} · ${pct(j.progress)}`, kind: 'run'};
  if (j) return {text: `${name} · 차례 기다림`, kind: 'wait'};
  if (c.stage === 'done') {
    if (c.youtube_gone) return {text: '유튜브에서 지워짐', kind: 'bad'};
    if (c.launch_hold) return {text: '올리기 · 첫 공개 대기', kind: 'you'};
    if (c.youtube_url) return {text: `성과 · 공개 ${md(c.publish_at)} ${hm(c.publish_at)}`.trim(), kind: 'done'};
    return {text: '끝', kind: 'done'};
  }
  if (st === 'failed') return {text: `${name} · 멈춤`, kind: 'bad'};
  if (st === 'ready') return {text: `${name} · ${c.stage === 'check' ? '검수 통과 기다림' : '대표님 확인'}`, kind: 'you'};
  if (c.auto && c.auto.hold) return {text: `${name} · 멈춤`, kind: 'bad'};
  return {text: `${name} · 대기`, kind: 'wait'};
}
const ST_COLOR = {run: 'var(--teal-t)', wait: 'var(--dim2)', you: 'var(--amb-t)', bad: 'var(--red-t)', done: 'var(--dim2)'};
function fileOf(bid, pid, name, bust) {
  return `/files/${pid}/${name}?b=${encodeURIComponent(bid)}` + (bust ? `&t=${encodeURIComponent(bust)}` : '');
}
function sideCards() {
  const all = scopeIds().flatMap(cardsOf);
  const rank = c => { const j = cardJobIn(c.bid, c.id); return j && j.status === 'running' ? 0 : j ? 1 : c.stage !== 'done' ? 2 : 3; };
  return all.sort((a, b) => rank(a) - rank(b) || String(b.updated_at).localeCompare(String(a.updated_at)));
}
function videoItem(c) {
  const s = statusOf(c);
  const p = progressOf(c);
  const on = S.tab === 'card' && S.card && S.card.id === c.id && S.bundle === c.bid;
  const tags = [c.shape === 'long' ? h('span', {class: 'tag'}, '롱폼') : null,
    c.auto && c.auto.on && c.stage !== 'done' ? h('span', {class: 'tag teal'}, '자동') : null,
    c.publish_at && !c.youtube_url ? h('span', {class: 'tag'}, `예약 ${md(c.publish_at)}`) : null,
    c.upload_warn ? h('span', {class: 'tag bad'}, c.upload_warn === 'publish' ? '⚠ 예약 안 걸림' : '⚠ 썸네일 못 올림') : null].filter(Boolean);
  return h('button', {type: 'button', class: 'vi' + (on ? ' on' : ''), onclick: () => openCard(c.id, c.bid)},
    h('span', {class: 'th' + (c.shape === 'long' ? ' wide' : ''), style: `color:${bcolor(c.bid)}`},
      c.thumb ? h('img', {alt: '', loading: 'lazy', src: fileOf(c.bid, c.id, c.thumb, c.thumb_at)}) : bname(c.bid).slice(0, 1)),
    h('span', {class: 'tx'},
      h('span', {class: 'l1'}, h('span', {class: 'dot', style: `background:${bcolor(c.bid)}`, 'aria-hidden': 'true'}), bname(c.bid), h('b', null, pct(p))),
      h('span', {class: 'tt'}, c.script_title || c.title),
      h('span', {class: 'bar3'}, h('i', {style: `width:${pct(p)};background:${c.stage === 'done' ? 'var(--ok)' : s.kind === 'wait' ? 'var(--dim)' : s.kind === 'you' ? 'var(--amb)' : 'var(--teal)'}`})),
      h('span', {class: 'st', style: `color:${ST_COLOR[s.kind]}`}, s.text),
      tags.length ? h('span', {class: 'tags'}, tags) : null));
}
const SIDE = {}, FOOT = {};            // 화면마다 왼쪽 칸과 아래 줄을 따로 그릴 수 있다(회의실 등)
function paintSide() {
  if ((SCREENS[S.tab] || {}).noSide || window.matchMedia('(max-width: 900px)').matches) return;
  if (SIDE[S.tab]) { const [sig, build] = SIDE[S.tab](); once(R.bin, S.tab + '|' + sig, build); return; }
  const cards = sideCards();
  const making = cards.filter(c => c.stage !== 'done');
  const avg = making.length ? making.reduce((a, c) => a + progressOf(c), 0) / making.length : 0;
  const you = cards.filter(c => statusOf(c).kind === 'you').length;
  const up = cards.filter(c => c.youtube_url).length;
  const sig = 'list|' + JSON.stringify([S.scope, S.tab === 'card' && S.card ? S.card.id + S.bundle : '', cards.map(c => [c.bid, c.id, c.rev, statusOf(c).text, Math.round(progressOf(c) * 100), c.thumb, c.thumb_at])]);
  once(R.bin, sig, () => [
    h('div', {class: 'binhd'}, h('h2', null, '영상 목록'), h('span', null, `${S.scope === 'all' ? (bundleIds().length > 1 ? '두 채널' : '') : bname(S.scope)} ${cards.length}편`.trim()),
      h('span', {class: 'r'}, `전체 ${pct(avg)}`)),
    cards.length ? h('div', {class: 'vlist'}, cards.map(videoItem))
      : h('div', {class: 'empty'}, '아직 영상이 없어요. 회의실에서 확정하면 여기에 생겨요.'),
    h('div', {class: 'binft'}, h('span', null, `만드는 중 ${making.length}편 · 대표님 차례 ${you}편 · 올린 영상 ${up}편`),
      h('span', null, '영상을 누르면 편집실이 열려요. 다 만든 영상은 편집실에서 내려받을 수 있어요'))]);
}
function videoItems() {          // 휴대폰 '영상' 화면
  const cards = sideCards();
  return cards.length ? cards.map(videoItem) : [h('div', {class: 'empty'}, '아직 영상 카드가 없어요. 회의실에서 확정하거나 주제 지도에서 카드를 만들어 보세요.')];
}
function nextPublish() {
  const now = Date.now();
  const list = scopeIds().flatMap(cardsOf).filter(c => c.publish_at && new Date(c.publish_at).getTime() > now)
    .sort((a, b) => String(a.publish_at).localeCompare(String(b.publish_at)));
  return list[0] || null;
}
function paintFoot() {
  const t = S.tab;
  let left = [], right = '비밀번호·키·결제는 언제나 대표님이 직접';
  if (t === 'start') left = ['회의에서 확정 → 끝까지 자동'];
  else if (FOOT[t]) [left, right] = FOOT[t]();
  else {
    const as = S.autostart;
    left.push(as && as.on ? '컴퓨터를 켜면 스튜디오가 저절로 켜지고 밀린 일부터 이어서 해요'
      : as ? 'PC를 켜면 자동 시작: 꺼짐 · 연결 센터에서 켤 수 있어요' : `채널 스튜디오 ${BUILD}`);
    const np = nextPublish();
    left.push(np ? `다음 공개 · ${md(np.publish_at)} ${hm(np.publish_at)} ${(np.script_title || np.title).slice(0, 18)}` : '예약된 공개 없음');
  }
  once(R.ft, JSON.stringify([left, right]), () => [left.map(x => h('span', null, x)), h('span', {class: 'r'}, right)]);
}
const BNAV = [['live', '◉', '라이브'], ['list', '▤', '영상'], ['meet', '✎', '회의실'], ['upload', '⇪', '올리기'], ['conn', '⚑', '연결']];   // 0.5.2: 휴대폰에서도 올리기(틱톡 딸깍)
function paintBnav() {
  once(R.bnav, S.tab, () => BNAV.map(([id, icon, name]) => h('button', {type: 'button', role: 'tab', 'aria-selected': String(S.tab === id), onclick: () => go(id)},
    h('span', {'aria-hidden': 'true'}, icon), name)));
}

/* ---------------------------------------------------------------- 화면: 영상(휴대폰) */
const MOUNT = {}, PAINT = {};
MOUNT.list = () => { R.list = h('div', {class: 'vlist'}); add(R.page, h('div', {class: 'card', style: 'padding:0;overflow:hidden'}, h('div', {class: 'binhd'}, h('h2', null, '영상 목록')), R.list)); };
PAINT.list = () => { once(R.list, JSON.stringify(sideCards().map(c => [c.bid, c.id, c.rev, statusOf(c).text, Math.round(progressOf(c) * 100), c.thumb])), videoItems); };

/* ---------------------------------------------------------------- 화면: 시작 · 자동화 지도 (시안 3안 첫 장) */
const MAP = {
  nodes: [
    ['0', '켜기', '자동', '컴퓨터 켜면 스튜디오 실행 · 연결 점검 · 이어서', 'auto', true, () => go('conn')],
    ['1', '조사', '자동', '채널마다 정한 시각 · 잘 되는 형식 찾기', 'auto', false, () => go('research')],
    ['2', '회의', '대표님 확정', '"이대로 만들어" 한 번 · 방향 바꿀 때만', 'you', false, () => go('meet')],
    ['3', '제작', '자동', '기획 → 대본 → 장면·목소리 → 편집 → 검사 · 멈추지 않고', 'auto', false, () => go('stage')],
    ['4', '올리기', '자동', '유튜브 예약 · 인스타·페북 자동 · 틱톡 딸깍 · 블로그 임시저장', 'auto', true, () => go('upload')],
    ['5', '성과 관리', '자동', '다섯 곳 따로 보기 · 숫자 모아 회의 안건', 'auto', false, () => go('perf')],
  ],
  autos: [
    '매일 채널별 조사, 회의 자료와 안건 준비',
    '회의에서 한 달 계획을 확정하면 바로 제작(기획 → 대본 → 장면 → 목소리 → 편집 → 검사)',
    '여러 편 동시에 · 두 채널 번갈아 · 진행률 % 표시',
    '자막, 효과음, 음악, 표지, 다섯 곳에 맞춘 글 쓰기',
    '회의에서 정한 시각에 다섯 곳 올리기 · 실패하면 세 번까지 다시',
    '올린 뒤 7일 동안 숫자 모으기 · 왜 안 됐는지 찾기',
    '연결 기간이 끝나기 전에 자동 연장 · 매시간 점검',
    '컴퓨터 켜지면 스튜디오 실행 · 올리기 10분 전 절전에서 깨우기',
    '만든 영상은 언제든 내려받기 (MP4 · 자막 · 표지)',
  ],
  yours: [
    ['평소', '회의에서 방향 확정 · 방향 바꿀 때만'],
    ['처음 한 번', '구글 · 메타 · 틱톡 · 네이버 2개 로그인'],
    ['처음 한 번', '일레븐랩스 · 예약 서비스 키 만들기와 결제'],
    ['선택', '편집실에서 직접 고치기 · 대화방에서 바꾸기'],
    ['선택', '성과 관리 제안 중 회의 안건 고르기'],
    ['안 해도 됨', '영상 확인 · 올리기 승인 · 시간 맞춰 켜 두기'],
  ],
  taps: [
    ['네이버 로그인이 풀렸을 때', '연결 센터 "한 번에 로그인" · 로그인만'],
    ['틱톡 자동 게시가 막혔을 때', '휴대폰 틱톡 알림에서 "게시" 한 번'],
    ['네이버 발행이 막혔을 때 (보안 확인 등)', '다 채워진 화면에서 "발행" 한 번'],
    ['메타 개발자 앱 1년 점검 (2027-11)', '알림에 뜬 버튼 한 번'],
    ['일레븐랩스 크레딧이 떨어질 때', '요금제 올리기 (결제라서 대표님이)'],
  ],
  blocks: [
    ['유튜브', '우리 구글 연결로 올리면, 심사를 통과하기 전까지 영상이 비공개로 잠겨요', '심사를 통과한 예약 서비스로 올리고, 그동안 우리 연결 심사를 신청해 둬요', '예약 서비스 계정 2개까지 무료 · 그 뒤 계정당 월 $6'],
    ['틱톡', '내 계정에만 올리는 도구는 틱톡 공개 게시 심사를 받을 수 없어요', '틱톡 심사를 통과한 예약 서비스로 공개 게시 · 막히면 알림함으로 보내 한 번 누르기', '틱톡 계정을 비즈니스 계정으로 바꾸면 더 안정적이에요 (무료)'],
    ['네이버 블로그', '글 올리는 공식 연결(API)이 2020년에 없어졌어요', '스튜디오 전용 브라우저가 로그인 상태로 글을 쓰고 발행 · 하루 1편까지만', '너무 자주 올리면 계정 제한 위험 · 막히면 발행 한 번'],
    ['구글 로그인', '연결 앱이 "테스트" 상태면 7일마다 다시 로그인해야 해요', '설치할 때 "운영"으로 바꿔 두면 끝 (대표님 허락 받고)', '비용 없음'],
  ],
};
MOUNT.start = () => {
  const node = n => h('li', null,
    h('button', {type: 'button', class: 'node' + (n[4] === 'you' ? ' you' : ''), onclick: n[6], 'aria-label': `${n[0]} ${n[1]}: ${n[2]} — 누르면 그 화면으로`},
      h('span', {class: 't'}, h('span', {class: 'nb'}, n[0]), h('strong', null, n[1]), n[5] ? h('span', {class: 'tap', 'aria-label': '막히면 손가락 한 번'}) : null),
      h('span', {class: 'w'}, n[2]), h('span', {class: 'x'}, n[3])),
    n[0] !== '5' ? h('span', {class: 'arr flow', 'aria-hidden': 'true'}) : null);
  add(R.page, h('div', {class: 'map'},
    h('div', null, h('div', {class: 'eyebrow'}, '도움말 · 자동화 지도'),
      h('h1', null, '회의에서 "이대로 만들어" 한 번이면, 올리고 점검하는 것까지 끝까지 자동이에요')),
    h('section', {class: 'sum', 'aria-label': '대표님이 하실 일 요약'},
      h('div', {class: 'you'}, h('span', null, '평소 대표님 일'), h('strong', null, '회의에서 확정 · 1가지'),
        h('p', null, '방향을 바꿀 때만 하면 돼요. 회의를 안 하면 마지막으로 확정한 방향대로 계속 만들어요.')),
      h('div', null, h('span', null, '처음 한 번만'), h('strong', null, '로그인 · 키 · 결제'),
        h('p', null, '비밀번호, 키, 결제는 보안 때문에 대표님이 직접 해요. 나머지 설정은 허락만 주시면 설치할 때 해 둬요.')),
      h('div', null, h('span', null, '드물게'), h('strong', null, '막히면 손가락 한 번'),
        h('p', null, '자동으로 세 번 다시 해 봐도 안 될 때만 알려 드려요. 무엇을 누르면 되는지까지 띄워 드려요.'))),
    h('section', {class: 'flowsec', 'aria-labelledby': 'flow-title'},
      h('div', {class: 'lg'}, h('h2', {id: 'flow-title'}, '하루 흐름 · 누가 하나'),
        h('span', null, h('span', {class: 'sw', style: 'background:#16302D;border:1px solid #2B6A63', 'aria-hidden': 'true'}), '완전 자동'),
        h('span', null, h('span', {class: 'sw', style: 'background:#2A2416;border:1px solid #8A6A2A', 'aria-hidden': 'true'}), '대표님 확정'),
        h('span', null, h('span', {class: 'tap', style: 'margin:0', 'aria-hidden': 'true'}), '막히면 손가락 한 번이 생길 수 있는 곳')),
      h('div', {class: 'nodes'}, h('ol', null, MAP.nodes.map(node))),
      h('div', {class: 'chips'},
        h('span', null, '선택 · 편집실에서 직접 고치기 (올라가기 전이면 언제든, 아무것도 기다리지 않아요)'),
        h('span', null, '선택 · 만드는 중에 대화방에서 바꾸기 (지금 만드는 영상에 바로 반영)'),
        h('span', null, '성과 관리에서 찾은 개선점 → 다음 회의 안건으로 올라가요'))),
    h('div', {class: 'cols'},
      h('section', {class: 'c-auto', 'aria-labelledby': 'auto-title'}, h('h2', {id: 'auto-title'}, '완전 자동 · 대표님 손 0번'),
        h('ul', null, MAP.autos.map(a => h('li', null, a)))),
      h('section', {class: 'c-you', 'aria-labelledby': 'you-title'}, h('h2', {id: 'you-title'}, '대표님이 하실 것'),
        MAP.yours.map(y => h('div', null, h('span', null, y[0]), h('span', null, y[1])))),
      h('section', {class: 'c-tap', 'aria-labelledby': 'tap-title'}, h('h2', {id: 'tap-title'}, '드물게 손가락 한 번'),
        MAP.taps.map(t => h('div', null, h('span', null, t[0]), h('span', null, '→ ' + t[1]))))),
    h('section', {class: 'why', 'aria-labelledby': 'why-title'},
      h('div', {class: 'hd2'}, h('h2', {id: 'why-title'}, '완전 자동이 막히는 곳과 뚫는 방법'), h('span', {class: 'secsub'}, '12/5 조사 · 자세한 출처는 대표님 메모에')),
      h('div', {class: 'grid'}, MAP.blocks.map(b => h('div', null, h('strong', null, b[0]), h('span', {class: 'b'}, '막히는 점 · ' + b[1]),
        h('span', {class: 'f'}, '뚫는 방법 · ' + b[2]), h('span', {class: 'c'}, b[3])))))));
};

/* 회의실 화면은 meet.js(시안 3안 회의실) */

/* ---------------------------------------------------------------- 화면: 주제 지도 */
MOUNT.map = () => {
  R.mapCtl = h('div', {class: 'row'});
  R.short = h('div', {class: 'rm-short'}); R.mid = h('div', {class: 'rm-col'}); R.long = h('div', {class: 'rm-col'});
  R.mapNote = h('p', {class: 'muted small', style: 'margin:0'});
  add(R.page,
    h('div', {class: 'card'}, h('div', {class: 'row'}, h('h2', {'data-en': 'ROADMAP'}, '주제 지도'),
      h('span', {class: 'muted small'}, '회의에서 정한 방향으로 단기(2주) · 중기(3달) · 장기(1년)를 짜요')), R.mapCtl, R.mapNote),
    h('div', {class: 'grid3'},
      h('div', {class: 'card'}, h('h2', {'data-en': 'SHORT · 2 WEEKS'}, '단기 · 앞으로 2주'), R.short),
      h('div', {class: 'card'}, h('h2', {'data-en': 'MID · 3 MONTHS'}, '중기 · 앞으로 3달'), R.mid),
      h('div', {class: 'card'}, h('h2', {'data-en': 'LONG · 1 YEAR'}, '장기 · 1년'), R.long)));
  if (!S.roadmap) loadRoadmap();
};
PAINT.map = () => {
  const rm = S.roadmap || {short: [], mid: [], long: []};
  const j = job('roadmap');
  if (!R.every) {
    R.every = h('select', {class: 'in', 'aria-label': '며칠마다 올릴지'}, [1, 2, 3, 7].map(n => h('option', {value: n}, n === 1 ? '매일' : n === 7 ? '일주일마다' : `${n}일마다`)));
    R.every.addEventListener('change', () => act(() => POST('/api/roadmap/save', {every_days: +R.every.value}).then(d => { S.roadmap = d; })));
  }
  R.every.value = String(rm.every_days || 1);
  clear(R.mapCtl, h('span', {class: 'sub'}, '올리는 간격'), R.every,
    h('button', {type: 'button', class: 'btn pri', disabled: !!j, onclick: () => act(() => POST('/api/roadmap/build', {every_days: +R.every.value}), '주제 지도를 짜기 시작했어요')},
      j ? `짜는 중 ${pct(j.progress)}` : (rm.short.length ? '다시 짜기' : '주제 지도 짜기')),
    h('button', {type: 'button', class: 'btn', disabled: !S.picks.size, onclick: makeCards}, `고른 ${S.picks.size}개 영상 카드로 만들기`));
  R.mapNote.textContent = rm.at ? `${md(rm.at)} ${hm(rm.at)}에 짰어요. ${rm.notes || ''}` : '아직 주제 지도가 없어요. 회의를 정리한 뒤 짜면 회의에서 정한 것이 반영돼요.';
  clear(R.short, rm.short.length ? rm.short.map(it => {
    const id = it.date + '|' + it.title;
    const box = h('input', {type: 'checkbox', 'aria-label': `${it.date} 고르기`, disabled: !!it.made});
    box.checked = S.picks.has(it.date);
    box.addEventListener('change', () => { box.checked ? S.picks.add(it.date) : S.picks.delete(it.date); paint(); });
    return h('div', {class: 'rm-item' + (it.made ? ' made' : ''), 'data-id': id}, box, h('span', {class: 'd'}, md(it.date)),
      h('div', null, h('div', {class: 'tt'}, it.title, it.made ? ' ✓' : ''), h('div', {class: 'hk'}, `첫 한마디: ${it.hook}`),
        h('div', {class: 'hk muted'}, it.why)));
  }) : h('div', {class: 'empty'}, '아직 없어요.'));
  clear(R.mid, (rm.mid || []).map(m => h('div', {class: 'rm-box'}, h('b', null, m.month), h('div', null, m.theme),
    h('div', {class: 'muted small'}, (m.series || []).join(' · ')), h('div', {class: 'small sub'}, `목표: ${m.goal}`))));
  clear(R.long, (rm.long || []).map(m => h('div', {class: 'rm-box'}, h('b', null, m.period), h('div', null, m.goal),
    h('div', {class: 'small sub'}, `이정표: ${m.milestone}`))));
};
async function makeCards() {
  const r = await act(() => POST('/api/roadmap/cards', {dates: [...S.picks]}));
  if (r) { toast(`영상 카드 ${r.made}개를 만들었어요`, 'ok'); S.picks.clear(); loadRoadmap(); poll(); }
}

/* ---------------------------------------------------------------- 화면: 목소리 */
MOUNT.voice = () => {
  const v = S.voice;
  R.vq = h('input', {class: 'in', placeholder: '찾기 (예: 차분한, 30대, 여성, 내레이션)', 'aria-label': '목소리 찾기', value: v.q});
  R.vq.addEventListener('keydown', e => { if (e.key === 'Enter') { v.q = R.vq.value.trim(); loadLibrary(); } });
  R.vTop = h('div', {class: 'row'}); R.vCur = h('div', {class: 'small sub'}); R.vList = h('div', {class: 'voices'});
  R.vSpd = h('div', {class: 'row small'});
  R.vSamples = h('div', {class: 'voices'}); R.vSampleHead = h('div', {class: 'row'});
  add(R.page,
    h('div', {class: 'card'}, h('div', {class: 'row'}, h('h2', {'data-en': 'VOICE AUDITION'}, '목소리 오디션'),
      h('span', {class: 'muted small'}, '요즘 많이 쓰는 한국어 목소리를 들어 보고, 우리 대본으로 비교해서 골라요')), R.vTop, R.vCur, R.vSpd),
    h('div', {class: 'card'}, R.vSampleHead, R.vSamples),
    voiceCloneCard(),
    h('div', {class: 'card'}, h('h2', {'data-en': 'LIBRARY'}, '목소리 목록'), R.vList));
  if (!v.lib) loadLibrary();
  if (!v.samples) loadSamples();
};
/* 2026-12-06: 대표님 목소리 복제 — 조용한 곳에서 1~2분 녹음한 파일을 올리면 일레븐랩스에 복제하고 이 채널 목소리로 정한다 */
function voiceCloneCard() {
  const f = h('input', {type: 'file', accept: 'audio/*,.m4a,.mp3,.wav', class: 'in', 'aria-label': '녹음 파일'});
  const bar = h('div', {class: 'bar hide'}, h('i', {style: 'width:0%'}));
  const btn = h('button', {type: 'button', class: 'btn pri sm', onclick: async () => {
    const file = f.files && f.files[0];
    if (!file) return toast('녹음 파일을 먼저 골라 주세요.', 'bad');
    btn.disabled = true; bar.classList.remove('hide');
    try {
      await new Promise((ok, no) => {
        const x = new XMLHttpRequest();
        x.open('PUT', `/api/voice/clone/file?name=${encodeURIComponent(file.name)}`);
        x.setRequestHeader('X-Studio', '1'); x.setRequestHeader('X-Bundle', S.bundle);
        x.upload.onprogress = e => { if (e.lengthComputable) bar.firstChild.style.width = pct(e.loaded / e.total); };
        x.onload = () => { let d = null; try { d = JSON.parse(x.responseText); } catch (e) { d = null; }
          if (x.status >= 200 && x.status < 300) ok(d); else no(new Error((d && d.error) || `올리기 실패(${x.status})`)); };
        x.onerror = () => no(new Error('올리다가 끊겼어요. 다시 올려 주세요.'));
        x.send(file);
      });
      toast('녹음을 받았어요. 일레븐랩스에 복제하는 중이에요(1분쯤)', 'ok'); poll();
    } catch (e) { toast(e.message, 'bad'); }
    btn.disabled = false;
  }}, '올리고 복제하기');
  return h('div', {class: 'card'}, h('h2', {'data-en': 'MY VOICE'}, '내 목소리 복제'),
    h('p', {class: 'muted small'}, '조용한 곳에서 평소 말투로 1~2분 녹음한 파일을 올리면, 일레븐랩스에 대표님 목소리를 만들고 이 채널의 목소리로 정해요. 일레븐랩스 요금제에 따라 복제가 안 될 수 있어요.'),
    h('div', {class: 'row'}, f, btn), bar);
}
PAINT.voice = () => {
  /* 0.5.2: 화면이 2.5초마다 새로 그려지면서 듣던 미리듣기(audio)가 지워져 재생이 끊기던 것 고침
     → 바뀐 것이 있을 때만 다시 그린다(once). '비교에 넣기'는 그 칸만 바꿔서 듣던 소리가 끊기지 않게. */
  const v = S.voice, lib = v.lib;
  const provBtn = (id, name) => h('button', {type: 'button', class: 'btn sm ' + (v.provider === id ? 'pri' : ''),
    onclick: () => { v.provider = id; v.lib = null; v.picked.clear(); loadLibrary(); }}, name);
  once(R.vTop, JSON.stringify([v.provider, v.gender, v.model, v.loading, ((lib && lib.models) || []).map(m => m.id)]), () => {
    const gsel = h('select', {class: 'in', 'aria-label': '성별'}, [['', '성별 전체'], ['female', '여성'], ['male', '남성']].map(([k, n]) => h('option', {value: k}, n)));
    gsel.value = v.gender; gsel.addEventListener('change', () => { v.gender = gsel.value; loadLibrary(); });
    const msel = h('select', {class: 'in', 'aria-label': '목소리 모델'}, ((lib && lib.models) || [{id: 'eleven_v4', name: 'Eleven v4'}]).map(m => h('option', {value: m.id}, m.name)));
    msel.value = v.model; msel.addEventListener('change', () => { v.model = msel.value; store('model', v.model); });
    return [provBtn('elevenlabs', '일레븐랩스'), provBtn('typecast', '타입캐스트'), R.vq,
      v.provider === 'elevenlabs' ? gsel : null, v.provider === 'elevenlabs' ? msel : null,
      h('button', {type: 'button', class: 'btn sm', onclick: () => { v.q = R.vq.value.trim(); loadLibrary(true); }}, v.loading ? '찾는 중…' : '찾기')];
  });
  const cur = (lib && lib.current) || {};
  R.vCur.textContent = cur.provider ? `지금 이 채널 목소리: ${cur.provider === 'elevenlabs' ? `일레븐랩스 ${cur.elevenlabs_voice_id || '(없음)'} · ${cur.elevenlabs_model || ''}` : cur.provider === 'typecast' ? `타입캐스트 ${cur.typecast_voice_id}` : cur.provider}` : '';
  const vst = (S.state && S.state.settings) || {};
  once(R.vSpd, S.bundle + ':' + (vst.voice_speed || ''), () => [h('b', null, '새 영상 목소리 빠르기'),
    chSpeed(vst, (patch, msg) => act(() => POST('/api/settings', patch), msg)),
    h('span', {class: 'muted'}, '비교 듣기도 이 빠르기로 읽혀요. 영상마다 편집실에서 바꿀 수 있어요')]);
  const aj = job('voicesample');
  once(R.vSampleHead, JSON.stringify([v.picked.size, aj && [aj.status, Math.round(aj.progress * 100)]]), () => [h('h2', {'data-en': 'COMPARE'}, '우리 대본으로 비교'),
    h('span', {class: 'muted small'}, `고른 목소리 ${v.picked.size}/6`),
    h('button', {type: 'button', class: 'btn pri sm', style: 'margin-left:auto', disabled: !v.picked.size || !!aj,
      onclick: () => act(() => POST('/api/voice/audition', {items: [...v.picked.values()].map(x => ({...x, model: v.model}))}), '같은 대본으로 읽혀 보는 중이에요')},
      aj ? `읽히는 중 ${pct(aj.progress)}` : '고른 목소리로 읽혀 보기')]);
  const sm = v.samples || {};
  once(R.vSamples, JSON.stringify([S.bundle, (sm.items || []).map(it => [it.file, it.name, it.label]), sm.errors || [], !!sm.text]), () => [
    (sm.items || []).length ? sm.items.map(it => h('div', {class: 'voice'},
      h('div', {class: 'nm'}, it.name || it.label), h('div', {class: 'ds'}, it.label || ''),
      h('audio', {controls: true, preload: 'none', src: `/files/_test/${encodeURIComponent(it.file)}?b=${encodeURIComponent(S.bundle)}`}),
      h('button', {type: 'button', class: 'btn pri sm', onclick: () => useSample(it)}, '이 목소리로 정하기')))
      : h('div', {class: 'empty'}, sm.text ? '아직 만든 비교가 없어요.' : '아래 목록에서 마음에 드는 목소리를 2~6개 고른 뒤 "읽혀 보기"를 누르세요. 가장 최근 대본 첫 장면을 각 목소리로 읽어 줘요.'),
    (sm.errors || []).length ? h('p', {class: 'small', style: 'color:var(--red2)'}, sm.errors.join(' / ')) : null]);
  if (!lib) { once(R.vList, 'wait:' + v.loading, () => h('div', {class: 'empty'}, v.loading ? '목소리를 불러오는 중이에요…' : '')); return; }
  if (lib.note && !(lib.items || []).length) { once(R.vList, 'note:' + lib.note, () => h('div', {class: 'empty'}, lib.note)); return; }
  once(R.vList, JSON.stringify([v.provider, v.model, (lib.items || []).map(it => [it.provider, it.id, it.name, it.preview, it.uses])]), () => (lib.items || []).map(it => {
    const key = it.provider + ':' + it.id;
    const card = h('div', {class: 'voice' + (v.picked.has(key) ? ' pick' : '')});
    const pickBtn = h('button', {type: 'button', class: 'btn sm ' + (v.picked.has(key) ? 'amb' : '')}, v.picked.has(key) ? '비교에서 빼기' : '비교에 넣기');
    pickBtn.addEventListener('click', () => {         // 그 칸만 바꾼다(다른 칸에서 듣던 소리가 끊기지 않게)
      if (v.picked.has(key)) v.picked.delete(key); else if (v.picked.size < 6) v.picked.set(key, it); else toast('한 번에 6개까지 비교할 수 있어요.', 'bad');
      const on = v.picked.has(key);
      card.classList.toggle('pick', on); pickBtn.className = 'btn sm ' + (on ? 'amb' : ''); pickBtn.textContent = on ? '비교에서 빼기' : '비교에 넣기';
      paint();
    });
    return add(card,
      h('div', {class: 'row'}, h('span', {class: 'nm'}, it.name),
        it.uses ? h('span', {class: 'tag teal'}, `${it.uses.toLocaleString()}명 사용`) : null,
        it.gender ? h('span', {class: 'tag'}, it.gender === 'female' ? '여성' : it.gender === 'male' ? '남성' : it.gender) : null,
        it.age ? h('span', {class: 'tag'}, ({young: '젊은', middle_aged: '중년', old: '노년'})[it.age] || it.age) : null),
      it.desc ? h('div', {class: 'ds'}, it.desc) : null,
      it.preview ? h('audio', {controls: true, preload: 'none', src: it.preview, 'data-voice-preview': '1'}) : h('div', {class: 'muted small'}, '미리듣기가 없어요. 비교에 넣어 들어 보세요.'),
      h('div', {class: 'row'}, pickBtn,
        h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/voice/use', {item: {...it, model: v.model}}).then(() => loadLibrary()), '이 채널 목소리로 정했어요')}, '바로 정하기')));
  }));
};
/* 미리듣기는 한 번에 하나만(다른 것을 틀면 듣던 것은 멈춘다) */
document.addEventListener('play', e => {
  const a = e.target;
  if (!(a instanceof HTMLMediaElement) || !a.closest || !a.closest('.voices')) return;
  document.querySelectorAll('.voices audio').forEach(x => { if (x !== a && !x.paused) x.pause(); });
}, true);
function useSample(it) {
  const item = it.provider === 'elevenlabs'
    ? {provider: 'elevenlabs', id: it.elevenlabs_voice_id, name: it.name, model: it.elevenlabs_model, mine: true}
    : {provider: 'typecast', id: it.typecast_voice_id, name: it.name, tempo: it.typecast_tempo};
  act(() => POST('/api/voice/use', {item}).then(() => loadLibrary()), '이 채널 목소리로 정했어요');
}

/* 연결 센터·알림 화면은 conn.js(시안 3안 연결 센터·알림) */
async function tailscaleOn() {
  S.tsNote = {note: '휴대폰 주소를 켜는 중이에요(처음엔 30초쯤 걸려요)…'}; paint();
  const r = await act(() => POST('/api/tailscale/serve'));
  if (!r) { S.tsNote = null; paint(); return; }
  if (r && r.url) { S.tsUrl = r.url; S.tsNote = null; toast('휴대폰 주소를 켰어요', 'ok'); paint(); }
  else if (r && r.note) { S.tsNote = r; paint(); }
}
let qrLib = null;
function qr(text) {
  const box = h('div', {class: 'qr', 'aria-label': 'QR 코드'});
  const draw = () => { try { const q = window.qrcode(0, 'M'); q.addData(text); q.make(); box.appendChild(h('img', {alt: 'QR 코드', src: q.createDataURL(5, 2)})); } catch (e) { box.remove(); } };
  if (window.qrcode) draw();
  else {
    if (!qrLib) qrLib = new Promise((ok, no) => { const s = document.createElement('script'); s.src = 'https://cdn.jsdelivr.net/npm/qrcode-generator@1.4.4/qrcode.min.js'; s.onload = ok; s.onerror = no; document.head.appendChild(s); });
    qrLib.then(draw).catch(() => box.remove());
  }
  return box;
}


/* ---------------------------------------------------------------- 시작 */
document.addEventListener('click', e => { if (S.menu && !e.target.closest('.menu')) { S.menu = ''; paint(); } });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && S.menu) { S.menu = ''; paint(); } });
window.addEventListener('resize', () => { if (R.bin) R.bin._sig = ''; paint(); });
window.addEventListener('unhandledrejection', e => { console.error('studio:', e.reason && e.reason.message || e.reason); });
(function boot() {
  let first = true;     // 새로 열면 늘 시작 화면(자동화 지도). 같은 창에서 새로 고치면 보던 화면 그대로
  try { first = !sessionStorage.getItem('studio.opened'); sessionStorage.setItem('studio.opened', '1'); } catch (e) { first = true; }
  const last = store('tab');
  S.tab = first ? 'start' : (SCREENS[last] ? last : 'start');
  if (S.tab === 'card' && !store('card')) S.tab = 'live';
  if (S.tab === 'stage') S.stageKey = store('stageKey') || 'plan';
  if (S.scope !== 'all') S.bundle = S.scope;
})();
whoAmI().then(poll).then(async () => {
  // 배포판: 처음 설정을 끝내지 않았으면 처음 설정 화면부터(대표님 PC 판은 release 가 false 라 그대로)
  if (!isMember()) { try { S.setup = await GET('/api/setup'); } catch (e) { S.setup = null; } }
  if (S.setup && S.setup.release && !S.setup.done) { go('setup'); return; }
  if (S.tab === 'setup') S.tab = 'start';
  if (S.tab === 'card') openCard(store('card'), store('cardBid') || S.bundle); else go(S.tab);
  pollNotify();
  if (!isMember()) GET('/api/autostart').then(d => { S.autostart = d; paint(); }).catch(() => {});
});
setInterval(poll, 2500);
setInterval(pollNotify, 10000);
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
