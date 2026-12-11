'use strict';
/* 채널 스튜디오 화면.
   서버(/api)와 1.5초마다 상황을 맞추고, 바뀐 곳만 다시 그려요.
   채널 묶음을 하나 골라 들어가면 그 묶음의 길이 보여요: 조사 → 회의 → 방향 → (차단기: 권한) → 제작 → 올리기 → 성적
   묶음마다 계정·자료·규칙이 따로라서, 서버에 말을 걸 때마다 어느 묶음인지(X-Bundle) 같이 알려 줘요. */

const BUILD = '0.7.0';      // 이 화면 파일의 판 번호. firstcall/__init__.py 와 같아야 해요(자동 검사가 맞춰 봐요)

// ---------------------------------------------------------------- 작은 도구
const $ = (s, el = document) => el.querySelector(s);

function add(el, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false || k === '') continue;
    el.append(k.nodeType ? k : document.createTextNode(String(k)));
  }
  return el;
}

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'value') el.value = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (['checked', 'disabled', 'hidden', 'open', 'selected', 'readOnly'].includes(k)) el[k] = !!v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  return add(el, kids);
}

function clear(el, ...kids) { el.replaceChildren(); return add(el, kids); }

/* 한 화면에서 같은 자료를 여러 번 받아 올 때, 가장 나중에 보낸 요청의 답만 쓰게 해 줘요.
   (서버가 바쁠 때 예전 답이 늦게 와서 새 내용을 덮어 그리는 일이 없게)
   쓰는 법: const mine = latest(this, 'detail'); const d = await GET(...); if (!mine()) return; */
function latest(view, key) {
  const k = '_seq_' + key;
  const n = view[k] = (view[k] || 0) + 1;
  return () => view[k] === n;
}

/* 같은 내용이면 다시 그리지 않게: 값이 바뀌었을 때만 true */
function changed(el, key, value) {
  const sig = JSON.stringify(value);
  el._sig = el._sig || {};
  if (el._sig[key] === sig) return false;
  el._sig[key] = sig;
  return true;
}

const won = n => (Math.round(n) || 0).toLocaleString('ko-KR') + '원';
function ko(n) {
  if (n === null || n === undefined) return '비공개';
  const f = (v, u) => (Math.round(v * 10) / 10).toString() + u;
  if (n >= 1e8) return f(n / 1e8, '억');
  if (n >= 1e4) return f(n / 1e4, '만');
  if (n >= 1e3) return f(n / 1e3, '천');
  return String(n);
}
const pad = n => String(n).padStart(2, '0');
function day(iso) { if (!iso) return ''; const d = new Date(iso); return isNaN(d) ? String(iso).slice(0, 10) : `${d.getMonth() + 1}월 ${d.getDate()}일`; }
function when(iso) { if (!iso) return ''; const d = new Date(iso); return isNaN(d) ? String(iso) : `${day(iso)} ${pad(d.getHours())}:${pad(d.getMinutes())}`; }
function clockOf(t) { const d = new Date(t * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; }
function dur(s) { s = Math.max(0, Math.round(s)); return s >= 60 ? `${Math.floor(s / 60)}분 ${s % 60}초` : `${s}초`; }
const mmss = s => `${Math.floor(s / 60)}:${pad(Math.round(s) % 60)}`;
const signed = n => (n > 0 ? '+' : '') + n.toLocaleString('ko-KR');

function link(url, text) {
  if (!/^https?:\/\//i.test(url || '')) return document.createTextNode(text || '');
  return h('a', {href: url, target: '_blank', rel: 'noopener noreferrer'}, text || url);
}
function linkify(s) {
  return String(s).split(/(https?:\/\/[^\s)\]]+)/).map((part, i) => (i % 2 ? link(part, part) : part));
}
function inline(s) {
  return String(s).split(/(\*\*[^*]+\*\*)/).map(part =>
    /^\*\*[^*]+\*\*$/.test(part) ? h('strong', null, part.slice(2, -2)) : linkify(part));
}
/* 대본의 *강조* 표시를 영상처럼 노란 글자 표시로 */
function marked(s) {
  return String(s || '').split('*').map((part, i) => (i % 2 ? h('mark', null, part) : part));
}
/* Claude가 쓴 글(문단, 목록, 굵게)을 안전하게 화면 요소로 */
function rich(text) {
  const frag = document.createDocumentFragment();
  let list = null;
  for (const raw of String(text || '').split('\n')) {
    const line = raw.trimEnd();
    const m = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (m) { if (!list) { list = h('ul'); frag.append(list); } list.append(h('li', null, inline(m[1]))); continue; }
    list = null;
    if (!line.trim() || /^-{3,}$/.test(line.trim())) continue;
    const hd = line.match(/^#{1,4}\s+(.*)$/);
    frag.append(hd ? h('h3', null, inline(hd[1])) : h('p', null, inline(line)));
  }
  return frag;
}

// ---------------------------------------------------------------- 서버와 말하기
let BUNDLE = '';       // 지금 들어와 있는 묶음 번호(main = 첫콜막콜)

async function api(method, path, body) {
  const opt = {method, headers: {}, credentials: 'same-origin'};
  if (BUNDLE) opt.headers['X-Bundle'] = BUNDLE;
  if (method === 'POST') {
    opt.headers['X-Studio'] = '1';
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(body || {});
  }
  let res;
  try { res = await fetch(path, opt); }
  catch (e) { throw new Error('스튜디오와 연결이 끊겼어요. 창을 닫고 다시 열어 주세요.'); }
  let data = null;
  try { data = await res.json(); } catch (e) { /* 내용 없는 답 */ }
  if (!res.ok) {
    const err = new Error((data && data.error) || `요청이 실패했어요(${res.status}).`);
    err.status = res.status;
    throw err;
  }
  return data;
}
const GET = p => api('GET', p);
const POST = (p, b) => api('POST', p, b);

function toast(text, kind) {
  const t = h('div', {class: 'toast ' + (kind || ''), role: kind === 'error' ? 'alert' : 'status', onclick: () => t.remove()}, text);
  $('#toasts').append(t);
  setTimeout(() => t.remove(), kind === 'error' ? 10000 : 4000);
}

/* 누른 일을 하고, 안 되면 까닭을 알려 줘요 */
async function act(fn, okText) {
  try {
    const r = await fn();
    if (okText) toast(okText, 'ok');
    poll();
    return r === undefined ? true : r;
  } catch (e) {
    toast(e.message, 'error');
    poll();
    return undefined;
  }
}

function modal(build) {
  const box = $('#modal');
  const prev = document.activeElement;
  const onKey = e => { if (e.key === 'Escape') close(); };
  function close() {
    box.hidden = true;
    box.replaceChildren();
    document.removeEventListener('keydown', onKey);
    if (prev && prev.focus) prev.focus();
  }
  document.addEventListener('keydown', onKey);
  clear(box, h('div', {class: 'dialog', role: 'dialog', 'aria-modal': 'true'}, build(close)));
  box.hidden = false;
  const first = box.querySelector('input, textarea, select, button');
  if (first) first.focus();
  return close;
}

function confirmBox(title, text, okLabel, danger) {
  return new Promise(resolve => {
    modal(close => [
      h('h2', null, title),
      h('div', {class: 'stack'}, rich(text)),
      h('div', {class: 'row end', style: 'margin-top:20px'},
        h('button', {class: 'btn', onclick: () => { close(); resolve(false); }}, '그만두기'),
        h('button', {class: 'btn ' + (danger ? 'danger' : 'primary'), onclick: () => { close(); resolve(true); }}, okLabel)),
    ]);
  });
}

// ---------------------------------------------------------------- 상황
let S = null;          // 서버가 준 최신 상황
let META = null;       // 단계 이름, 방향서 칸 같은 고정 정보
let lastEvent = 0;
let offline = false;
let dockOpen = false;
const EVENTS = [];
let route = {name: '', id: ''};
let current = null;
const store = {report: {}};

const STAGE_NAME = {plan: '기획', script: '대본', voice: '목소리', edit: '편집', check: '검수', schedule: '예약'};
const STAGES = ['plan', 'script', 'voice', 'edit', 'check', 'schedule'];
const STATE_TEXT = {idle: '시작 전', running: '만드는 중', ready: '확인을 기다려요', approved: '좋아요', failed: '멈췄어요'};
const VOICE_NAME = {silent: '소리 없음(시험용)', windows: '윈도우 기본 음성', typecast: '타입캐스트', elevenlabs: '일레븐랩스'};

// 보고서 쓰기·회의·방향서 정리·주제 추천에 쓰는 모델(설정 화면에서 고른다)
const thinkModel = () => (S.settings && S.settings.think_model) || 'claude-sonnet-5-5';
const thinkName = () => { const m = (S.think_models || []).find(x => x.id === thinkModel()); return m ? m.name : 'Sonnet 5.5'; };
const strong = () => thinkModel().includes('opus');
// 어림 비용. 2026년 12월 1일에 실제로 쓴 양을 보고 잡았다(자료 조사 565원, 최근 소식 검색 255원).
const COST = {
  research: () => strong() ? '700~1,200원쯤' : '600~900원쯤',
  say: () => strong() ? '100~450원쯤' : '50~250원쯤',
  draft: () => strong() ? '200~400원쯤' : '100~200원쯤',
  suggest: () => strong() ? '150~300원쯤' : '100~150원쯤',
  finalize: () => strong() ? '1,000~2,500원쯤' : '500~1,300원쯤',
};
const RISK_NAME = {low: '낮음', medium: '보통', high: '높음'};
const live = j => j.status === 'running' || j.status === 'queued';
const isDriver = () => S.bundle.template === 'driver';          // 첫콜막콜 같은 기사님 정보 채널
const finished = p => !!(p.upload && (p.upload.youtube_id || p.upload.skipped));   // 예약 단계를 마친 영상
const fileUrl = (dir, name, v) => `/files/${dir}/${encodeURIComponent(name)}?b=${encodeURIComponent(BUNDLE)}&v=${encodeURIComponent(v)}`;
const platformOn = k => !!((S.settings.platforms || {})[k] || {}).on;
const shareOn = () => ['instagram', 'tiktok', 'blog'].filter(platformOn);

async function copyText(text, okText) {
  try { await navigator.clipboard.writeText(text); toast(okText || '복사했어요.', 'ok'); }
  catch (e) {
    const ta = h('textarea', {style: 'position:fixed;left:-9999px'}, text);
    document.body.append(ta); ta.select();
    try { document.execCommand('copy'); toast(okText || '복사했어요.', 'ok'); }
    catch (e2) { toast('복사하지 못했어요. 글을 직접 끌어서 복사해 주세요.', 'error'); }
    ta.remove();
  }
}

async function enterBundle(id) {
  if (id === BUNDLE) return go(S.next.view);
  try { await POST('/api/bundles/select', {id}); } catch (e) { return toast(e.message, 'error'); }
  stopped = true;                    // 묶음이 바뀌면 화면을 처음부터 다시 그려요(자료가 섞이지 않게)
  location.hash = '#/';
  location.reload();
}

let stopped = false;      // 스튜디오를 껐거나, 스튜디오가 새로 켜져서 이 창이 예전 창이 됐을 때
function endPage(text) {
  stopped = true;
  document.body.replaceChildren(h('div', {style: 'padding:60px;font-size:20px;line-height:1.7'}, text));
}

// 지금 상태를 한 번 받아 와서 화면을 다시 그려요.
async function pollOnce() {
  try {
    const s = await GET('/api/state?since=' + lastEvent);
    for (const e of s.events) EVENTS.push(e);
    if (EVENTS.length > 300) EVENTS.splice(0, EVENTS.length - 300);
    lastEvent = s.last_event;
    S = s;
    offline = false;
  } catch (e) {
    offline = true;
    if (e.status === 401)         // 열쇠가 바뀌었다 = 스튜디오가 새로 켜졌다
      return endPage('스튜디오가 새로 켜졌어요. 이 창은 예전 창이라 닫아 주세요. 새로 열린 창을 쓰면 돼요.');
    if (e.status === 404 && BUNDLE && BUNDLE !== 'main') {      // 들어와 있던 묶음이 없어졌다: 첫 묶음으로 돌아가요
      BUNDLE = '';
      try { await api('POST', '/api/bundles/select', {id: 'main'}); } catch (e2) { /* 다시 열면 첫 묶음이에요 */ }
      stopped = true;
      location.hash = '#/';
      location.reload();
      return;
    }
  }
  if (!stopped) paint();
}

// 1.5초마다 불려요. 받아 오는 중이면 새로 보내지 않고, 그 일이 끝나기를 같이 기다려요.
function poll() {
  if (stopped) return Promise.resolve();
  if (!poll.busy) poll.busy = pollOnce().finally(() => { poll.busy = null; });
  return poll.busy;
}

// 저장한 바로 뒤에 써요. 저장 전에 떠난 요청은 예전 값을 들고 올 수 있어서,
// 그 요청이 끝나기를 기다렸다가 새로 한 번 받아 온 다음에 화면을 그려요.
async function fresh() {
  try { if (poll.busy) await poll.busy; } catch (e) { /* 아래에서 다시 받아 와요 */ }
  await poll();
}

function paint() {
  if (!S || !META) return;
  if (!current) return mount();
  paintRail();
  paintHead();
  paintDock();
  Promise.resolve(current.update()).catch(e => console.error(e));
}

function parseHash() {
  const parts = location.hash.replace(/^#\/?/, '').split('/');
  return {name: VIEWS[parts[0]] ? parts[0] : '', id: parts[1] || ''};
}
function go(name, id) {
  const target = '#/' + name + (id ? '/' + id : '');
  if (location.hash === target) mount(); else location.hash = target;
}
function mount() {
  if (!S || !META) return;
  route = parseHash();
  if (!route.name) route = {name: S.next.view, id: ''};
  current = Object.create(VIEWS[route.name]);
  // 화면을 바꿀 때마다 새 판을 깔아요. 떠난 화면이 늦게 받은 답으로 뒤늦게 그려도, 떼어 낸 예전 판에 그려져서 지금 화면을 덮지 못해요.
  const el = h('div', {class: 'viewbox'});
  el._sig = {};
  $('#view').replaceChildren(el);
  current.mount(el);
  $('#main').scrollTop = 0;
  paint();
}
window.addEventListener('hashchange', mount);

// ---------------------------------------------------------------- 길(왼쪽)
function paintRail() {
  const rail = $('#rail');
  const researching = S.jobs.some(j => j.kind === 'research' && live(j));
  const cards = S.projects.filter(p => !p.archived);
  const making = cards.filter(p => p.stage !== 'done');
  const waiting = making.filter(p => p.states[p.stage] === 'ready').length;
  const talked = S.meetings.filter(m => m.count > 1).length;
  const info = {
    research: researching ? '조사하는 중이에요' : `보고서 ${S.reports.length}개`,
    meeting: talked ? `회의 ${talked}번` : '아직 안 했어요',
    direction: S.direction.confirmed ? `${day(S.direction.confirmed_at)}에 확정했어요` : '아직 초안이에요',
    board: !S.permission.produce ? '잠겨 있어요'
      : (making.length ? `만드는 중 ${making.length}개` + (waiting ? `, 확인 대기 ${waiting}개` : '') : '카드가 없어요'),
    posts: shareOn().length ? '유튜브와 다른 곳' : '유튜브 예약',
    performance: `올린 영상 ${cards.length - making.length}개`,
  };
  const here = route.name === 'gate' ? 'gate' : route.name;
  const others = (S.bundles || []).filter(b => b.id !== BUNDLE);
  if (!changed(rail, 'rail', [info, here, S.permission.produce, S.permission.upload, S.version, S.bundle.name,
    S.bundle.theme, S.bundles])) return;
  const stop = (name, label, cls) => h('li', null,
    h('button', {class: 'stop ' + (cls || ''), 'aria-current': here === name ? 'page' : null, onclick: () => go(name)},
      h('b', null, label), h('small', null, info[name])));
  const open = S.permission.produce;
  const t = S.bundle.theme || {};
  const otherBusy = others.filter(b => b.busy).length, otherWait = others.reduce((n, b) => n + b.waiting, 0);
  clear(rail,
    h('div', {class: 'brand'}, h('b', null, '채널 스튜디오'),
      h('button', {class: 'bundlebtn', 'aria-current': here === 'home' ? 'page' : null, onclick: () => go('home'),
        'aria-label': `지금 묶음: ${S.bundle.name}. 묶음 고르기 화면으로`},
        h('i', {class: 'swatch', style: `background:${t.background || '#0E1726'};border-color:${t.accent || '#FFC83D'}`}),
        h('span', null, h('b', null, S.bundle.name), h('small', null, others.length
          ? (otherWait ? `다른 묶음 확인 대기 ${otherWait}개` : (otherBusy ? '다른 묶음이 작업 중이에요' : `묶음 ${S.bundles.length}개, 눌러서 바꾸기`))
          : '묶음 고르기와 새 묶음')),
        h('i', {class: 'chev', 'aria-hidden': 'true'}))),
    h('ol', {class: 'route'},
      stop('research', '조사'), stop('meeting', '회의'), stop('direction', '방향'),
      h('li', null, h('button', {class: 'gate' + (open ? ' open' : ''), 'aria-current': here === 'gate' ? 'page' : null,
        'aria-label': open ? '권한: 차단기가 올라가 있어요' : '권한: 차단기가 내려가 있어요', onclick: () => go('gate')},
        h('i', {class: 'post'}), h('i', {class: 'arm'}),
        h('span', null, h('b', null, '권한'), open ? (S.permission.upload ? '제작과 업로드 켜짐' : '제작만 켜짐') : '내려가 있어요'))),
      stop('board', '제작', open ? '' : 'locked'), stop('posts', '올리기', open ? '' : 'locked'), stop('performance', '성적')),
    h('div', {class: 'rail-foot'},
      h('a', {class: 'btn small', href: '/', style: 'display:block;text-align:center;margin-bottom:6px'}, '← 새 화면으로'),
      h('button', {'aria-current': here === 'bundle' ? 'page' : null, onclick: () => go('bundle')}, '묶음 설정(계정·표시·규칙)'),
      h('button', {'aria-current': here === 'settings' ? 'page' : null, onclick: () => go('settings')}, '설정과 연결 상태'),
      h('button', {onclick: quit}, '스튜디오 끄기'),
      h('div', {class: 'ver'}, '판 ' + S.version)));
}

async function quit() {
  const running = S.jobs.some(live) || !!S.busy;
  const ok = await confirmBox('스튜디오를 끌까요?',
    running ? '지금 돌고 있는 작업이 있어요(다른 묶음 포함). 끄면 그 작업은 멈춰요.' : "저장된 내용은 그대로 남아요. 다시 열 때는 바탕 화면의 '채널 스튜디오'나 studio.bat 을 누르면 돼요.",
    '끄기', running);
  if (!ok) return;
  stopped = true;
  try { await POST('/api/quit'); } catch (e) { /* 꺼지는 중 */ }
  endPage('스튜디오를 껐어요. 이 창은 닫아도 돼요.');
}

// ---------------------------------------------------------------- 머리와 할 일
function paintHead() {
  const v = VIEWS[route.name];
  const head = $('#head');
  if (changed(head, 'h', [route.name, S.cost, S.bundle.name])) {
    clear(head,
      h('div', {class: 'grow'}, h('h1', null, v.title), h('p', null, typeof v.desc === 'function' ? v.desc() : v.desc)),
      route.name !== 'home' && h('div', {class: 'meter', title: '이 묶음에서 쓴 Claude 사용료를 요금표로 계산한 값이에요. 목소리 요금은 들어 있지 않아요. 모든 묶음의 합계는 묶음 고르기 화면에 있어요.'},
        h('div', null, h('small', null, '오늘 쓴 돈'), h('b', null, won(S.cost.today_krw))),
        h('div', null, h('small', null, '이번 달'), h('b', null, won(S.cost.month_krw)))));
  }
  const todo = $('#todo');
  const warns = [];
  if (!S.connections.claude) warns.push('Claude 키가 없어서 조사·회의·대본을 할 수 없어요. 설정 화면에서 연결 상태를 봐 주세요.');
  if (!changed(todo, 't', [S.next, route.name, warns, offline])) return;
  if (route.name === 'home') return clear(todo, offline && h('div', {class: 'offline'}, '스튜디오와 연결이 끊겼어요. 이 창을 닫고 다시 열어 주세요.'));
  clear(todo,
    offline && h('div', {class: 'offline'}, '스튜디오와 연결이 끊겼어요. 이 창을 닫고 studio.bat 으로 다시 열어 주세요.'),
    warns.map(w => h('div', {class: 'warnbar'}, w)),
    h('div', {class: 'todo'}, h('b', null, '지금 할 일: ' + S.next.text),
      S.next.view !== route.name && h('button', {class: 'btn small', onclick: () => go(S.next.view)}, VIEWS[S.next.view].title + ' 화면으로')));
}

// ---------------------------------------------------------------- 무전(아래 줄)
function paintDock() {
  const dock = $('#dock');
  const running = S.jobs.filter(live);
  const j = running.find(x => x.status === 'running') || running[0];
  const last = EVENTS[EVENTS.length - 1];
  if (!changed(dock, 'd', [j, last && last.seq, dockOpen])) return;
  const bar = h('div', {class: 'dockbar'});
  if (j) {
    add(bar, [h('i', {class: 'lamp run'}),
      h('span', {class: 'what'}, h('b', null, j.title), j.note ? ' ' + j.note : (j.status === 'queued' ? ' 차례를 기다려요' : '')),
      running.length > 1 && h('span', {class: 'muted'}, `뒤에 ${running.length - 1}개`),
      h('div', {class: 'progress', role: 'progressbar', 'aria-valuenow': Math.round(j.progress * 100), 'aria-valuemin': 0, 'aria-valuemax': 100},
        h('i', {style: `width:${Math.round(j.progress * 100)}%`})),
      h('span', {class: 'muted num'}, dur(j.seconds) + (j.cost_krw ? `, 약 ${won(j.cost_krw)}` : ''))]);
  } else {
    add(bar, [h('i', {class: 'lamp ' + (last && last.level === 'error' ? 'bad' : 'go')}),
      h('span', {class: 'what'}, last ? last.text : '기다리는 중이에요'),
      last && h('span', {class: 'muted num'}, clockOf(last.t))]);
  }
  bar.append(h('button', {class: 'btn small', 'aria-expanded': String(dockOpen), onclick: () => { dockOpen = !dockOpen; paintDock(); }},
    dockOpen ? '기록 접기' : '기록 보기'));
  clear(dock, bar, dockOpen && h('div', {class: 'docklog'},
    EVENTS.slice(-120).reverse().map(e => h('div', null, h('time', null, clockOf(e.t)), h('span', {class: e.level}, e.text)))));
}

// ---------------------------------------------------------------- 화면들
const VIEWS = {};

/* ===== 1. 조사 ===== */
VIEWS.research = {
  title: '시장 조사',
  desc: '유튜브와 최근 소식을 조사해서 보고서로 올려요.',
  mount(el) {
    this.side = h('aside', {class: 'side'});
    this.body = h('article', {class: 'sheet report'});
    el.append(h('div', {class: 'two'}, this.side, this.body));
    this.rid = null;
  },
  async update() {
    const job = S.jobs.find(j => j.kind === 'research' && live(j));
    const rid = (route.id && S.reports.some(r => r.id === route.id)) ? route.id : ((S.reports[0] || {}).id || '');
    if (changed(this.side, 's', [S.reports, !!job, rid, S.connections.youtube, S.settings.research_days, thinkModel()])) this.paintSide(job, rid);
    if (rid === this.rid) return;
    this.rid = rid;
    if (!rid) return clear(this.body, h('p', {class: 'muted'}, '아직 보고서가 없어요. 왼쪽에서 시장 조사를 시작해 보세요.'));
    clear(this.body, h('p', {class: 'muted'}, '보고서를 불러오는 중이에요.'));
    try {
      const rep = store.report[rid] || (store.report[rid] = await GET('/api/report/' + rid));
      if (this.rid === rid) paintReport(this.body, rep);
    } catch (e) {
      this.rid = null;
      clear(this.body, h('p', {class: 'errbox'}, e.message));
    }
  },
  paintSide(job, rid) {
    clear(this.side,
      h('div', {class: 'sheet stack'},
        h('h2', null, '새 시장 조사'),
        h('p', {class: 'small'}, `최근 ${S.settings.research_days}일 동안 조회가 몰린 영상, 지켜보는 채널, 우리 채널, 최근 소식을 모아서 보고서를 써요. 3~7분 걸리고 ${COST.research()} 들어요.`),
        !S.connections.youtube && h('p', {class: 'errbox small'}, '유튜브가 연결돼 있지 않아서 유튜브 자료는 빠져요.'),
        h('button', {class: 'btn primary', disabled: !!job, onclick: () => act(() => POST('/api/research/start'))},
          job ? '조사하는 중이에요' : '시장 조사 시작'),
        h('button', {class: 'btn plain small', onclick: () => go('settings')}, '검색어와 지켜볼 채널 바꾸기')),
      h('ul', {class: 'replist'}, S.reports.map(r => h('li', null,
        h('button', {'aria-current': r.id === rid ? 'true' : null, onclick: () => go('research', r.id)},
          h('b', null, r.title || r.id),
          h('span', {class: 'small muted'}, when(r.created_at) + ' ', h('span', {class: 'tag'}, r.kind === 'seed' ? '기초 조사' : '프로그램 조사')))))));
  },
};

function videoTable(videos) {
  return h('div', {class: 'scroll-x'}, h('table', {class: 'tbl'},
    h('thead', null, h('tr', null, h('th', null, '영상'), h('th', null, '채널'), h('th', {class: 'num'}, '조회'), h('th', null, '올린 날'), h('th', null, '종류'))),
    h('tbody', null, videos.map(v => h('tr', null,
      h('td', null, v.id ? link('https://www.youtube.com/watch?v=' + encodeURIComponent(v.id), v.title) : v.title),
      h('td', null, v.channel || ''), h('td', {class: 'num'}, ko(v.views)), h('td', null, v.published || ''),
      h('td', null, v.note || (v.seconds ? (v.short ? '쇼츠' : '롱폼 ' + mmss(v.seconds)) : '')))))));
}

function paintReport(el, rep) {
  const b = rep.body || {};
  const d = rep.data || {};
  const sec = (title, ...kids) => h('section', null, h('h2', null, title), kids);
  const list = items => h('ul', {class: 'prose'}, (items || []).map(x => h('li', null, x)));
  const oc = b.our_channel || {};
  const chans = (d.channels || []);
  clear(el,
    h('p', {class: 'small muted'}, (rep.title || '') + ' ', h('span', {class: 'tag'}, rep.kind === 'seed' ? '기초 조사' : '프로그램 조사'), ' ' + (rep.source || '')),
    rep.model && h('p', {class: 'small muted'}, '보고서를 쓴 모델: ' + rep.model),
    rep.model_note && h('div', {class: 'notebox small'}, rep.model_note),
    h('p', {class: 'headline'}, b.headline || ''),
    list(b.summary),
    (d.errors || []).length > 0 && h('div', {class: 'errbox small', style: 'margin-top:14px'}, '가져오지 못한 자료가 있어요: ' + d.errors.join(' / ')),

    (b.hot_topics || []).length > 0 && sec('지금 조회가 몰리는 주제', b.hot_topics.map(t => h('div', {class: 'topic'},
      h('h3', null, t.topic), h('p', null, t.takeaway), h('ul', null, (t.evidence || []).map(e => h('li', null, e)))))),
    (b.formats || []).length > 0 && sec('형식별로 본 것', h('table', {class: 'tbl'},
      h('thead', null, h('tr', null, h('th', null, '형식'), h('th', null, '근거'), h('th', null, '읽은 것'))),
      h('tbody', null, b.formats.map(f => h('tr', null, h('td', null, h('b', null, f.name)), h('td', null, f.evidence), h('td', null, f.takeaway)))))),
    (b.competitors || []).length > 0 && sec('다른 채널', h('table', {class: 'tbl'},
      h('thead', null, h('tr', null, h('th', null, '채널'), h('th', null, '하는 일'), h('th', null, '눈여겨볼 점'))),
      h('tbody', null, b.competitors.map(c => h('tr', null, h('td', null, h('b', null, c.channel)), h('td', null, c.what), h('td', null, c.note)))))),
    oc.status && sec('우리 채널', h('p', {class: 'prose'}, oc.status),
      h('div', {class: 'options', style: 'margin-top:12px'},
        h('div', null, h('h3', null, '강점'), list(oc.strengths)), h('div', null, h('h3', null, '약점'), list(oc.weaknesses)))),
    (b.calendar || []).length > 0 && sec('챙길 날짜', h('table', {class: 'tbl'},
      h('thead', null, h('tr', null, h('th', null, '언제'), h('th', null, '무엇'), h('th', null, '영상과 이어지는 까닭'))),
      h('tbody', null, b.calendar.map(c => h('tr', null, h('td', {style: 'white-space:nowrap'}, h('b', null, c.when)), h('td', null, c.what), h('td', null, c.why)))))),
    (b.options || []).length > 0 && sec('고를 수 있는 방향', h('div', {class: 'options'}, b.options.map(o => h('dl', {class: 'option'},
      h('h3', null, o.name), h('dd', null, o.what), h('dt', null, '좋은 점'), h('dd', null, o.pros), h('dt', null, '걸리는 점'), h('dd', null, o.cons))))),
    (b.questions || []).length > 0 && sec('회의에서 정할 것', h('ol', {class: 'prose'}, b.questions.map(q => h('li', null, q)))),
    (b.topic_candidates || []).length > 0 && sec('만들 만한 주제', h('table', {class: 'tbl'},
      h('thead', null, h('tr', null, h('th', null, '주제'), h('th', null, '형식'), h('th', null, '갈래'), h('th', null, '고른 까닭'))),
      h('tbody', null, b.topic_candidates.map(t => h('tr', null, h('td', null, h('b', null, t.title)), h('td', null, t.format), h('td', null, t.pillar), h('td', null, t.why)))))),
    (b.caveats || []).length > 0 && sec('조심해서 볼 점', list(b.caveats)),

    h('div', {class: 'actions'},
      h('button', {class: 'btn primary', onclick: () => startMeeting(rep.id)}, '이 보고서로 회의 시작')),

    h('details', {class: 'raw'}, h('summary', null, '조사한 원자료 보기'),
      (d.market || []).map(g => [h('h3', null, '검색어: ' + g.keyword),
        g.videos && g.videos.length ? videoTable(g.videos) : h('p', {class: 'muted small'}, '결과가 없었어요.')]),
      chans.length > 0 && [h('h3', null, '지켜보는 채널'), h('div', {class: 'scroll-x'}, h('table', {class: 'tbl'},
        h('thead', null, h('tr', null, h('th', null, '채널'), h('th', {class: 'num'}, '구독자'), h('th', {class: 'num'}, '누적 조회'),
          h('th', {class: 'num'}, '영상'), h('th', {class: 'num'}, '조회 1,000회당 구독자'), h('th', null, '지난 조사 뒤 변화'), h('th', null, '만드는 방식'))),
        h('tbody', null, chans.map(c => c.error
          ? h('tr', null, h('td', null, c.handle), h('td', {colspan: 6, class: 'muted'}, c.error))
          : h('tr', null,
            h('td', null, c.handle ? link('https://www.youtube.com/' + (c.handle.startsWith('@') ? c.handle : '@' + c.handle), c.title) : c.title),
            h('td', {class: 'num'}, ko(c.subs)), h('td', {class: 'num'}, ko(c.views)), h('td', {class: 'num'}, c.videos),
            h('td', {class: 'num'}, c.subs && c.views ? (c.subs / c.views * 1000).toFixed(1) + '명' : ''),
            h('td', null, 'd_views' in c ? `${c.since} 뒤 ` + ('d_subs' in c ? `구독자 ${signed(c.d_subs)}, ` : '') + `조회 ${signed(c.d_views)}, 영상 ${signed(c.d_videos)}` : ''),
            h('td', null, c.how || ''))))))],
      d.own && d.own.recent && [h('h3', null, '우리 채널 영상'), videoTable(d.own.recent)],
      d.news && d.news.notes && [h('h3', null, '최근 소식(웹 검색)'), h('div', {class: 'prose stack'}, rich(d.news.notes)),
        (d.news.citations || []).length > 0 && h('ul', {class: 'small'}, d.news.citations.map(c => h('li', null, link(c.url, c.title || c.url))))]));
}

async function startMeeting(reportId) {
  const idle = S.meetings.find(m => m.count <= 1 && m.report_id === reportId);
  if (idle) return go('meeting', idle.id);
  const m = await act(() => POST('/api/meeting/new', {report_id: reportId || ''}));
  if (m && m.id) go('meeting', m.id);
}

/* ===== 2. 회의 ===== */
VIEWS.meeting = {
  title: '회의',
  desc: '보고서를 놓고 방향을 정해요. 결정은 대표님이 해요.',
  mount(el) {
    this.el = el;
    this.mid = null;
    this.rev = -1;
    this.bar = h('div', {class: 'meetbar'});
    this.chat = h('div', {class: 'chat', role: 'log', 'aria-label': '회의 내용'});
    this.typing = h('p', {class: 'typing', hidden: true}, '답을 쓰는 중이에요. 자료를 찾아보면 2~3분 걸릴 수 있어요.');
    this.hint = h('p', {class: 'small muted'});
    this.input = h('textarea', {placeholder: '하고 싶은 말을 적어 주세요. Enter로 보내고, 줄을 바꾸려면 Shift+Enter를 눌러요.', 'aria-label': '할 말',
      onkeydown: e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.send(); } }});
    this.sendBtn = h('button', {class: 'btn primary', onclick: () => this.send()}, '보내기');
    this.aside = h('aside', {class: 'side'});
    this.wrap = h('div', {class: 'two right'},
      h('div', null, this.bar, this.chat, this.typing, h('div', {class: 'sendbox'}, this.input, this.sendBtn), this.hint), this.aside);
    this.empty = h('div', {class: 'sheet stack'});
    el.append(this.empty, this.wrap);
  },
  async update() {
    const has = S.meetings.length > 0;
    this.empty.hidden = has;
    this.wrap.hidden = !has;
    if (!has) {
      if (changed(this.empty, 'e', S.reports.length)) clear(this.empty,
        h('h2', null, '아직 회의를 하지 않았어요'),
        h('p', {class: 'prose'}, '회의를 시작하면 운영 담당(Claude)이 보고서를 짧게 설명하고 질문을 드려요. 대화하면서 채널 방향을 정하고, 정해진 내용은 방향서로 옮겨요.'),
        h('button', {class: 'btn primary', onclick: () => startMeeting((S.reports[0] || {}).id)}, '회의 시작'));
      return;
    }
    const mid = (route.id && S.meetings.some(m => m.id === route.id)) ? route.id : S.meetings[0].id;
    const info = S.meetings.find(m => m.id === mid);
    if (changed(this.bar, 'b', [S.meetings.map(m => [m.id, m.first]), mid])) {
      clear(this.bar,
        h('select', {'aria-label': '회의 고르기', onchange: e => go('meeting', e.target.value)},
          S.meetings.map(m => h('option', {value: m.id, selected: m.id === mid}, `${when(m.created_at)} 회의` + (m.first ? `: ${m.first}` : ''))),),
        h('button', {class: 'btn small', onclick: () => startMeeting((S.reports[0] || {}).id)}, '새 회의'));
    }
    if (mid !== this.mid || info.rev !== this.rev) {
      this.mid = mid;
      this.rev = info.rev;
      const mine = latest(this, 'meeting');
      try {
        const m = await GET('/api/meeting/' + mid);
        if (this.mid !== mid || !mine()) return;
        this.meeting = m;
        this.paintChat(m);
      } catch (e) { toast(e.message, 'error'); }
    }
    const busy = !!info.busy;
    this.typing.hidden = !busy;
    this.sendBtn.disabled = busy || !S.connections.claude;
    if (changed(this.hint, 'h', thinkModel())) clear(this.hint,
      `회의 모델: ${thinkName()}. 말 한 번에 ${COST.say()} 들어요. 웹에서 자료를 찾아보면 비싼 쪽이에요.`);
    const drafting = S.jobs.some(j => j.kind === 'draft' && live(j));
    const finalizing = S.jobs.some(j => j.kind === 'finalize' && live(j));
    if (changed(this.aside, 'a', [S.direction, drafting, finalizing, mid, info.count, info.busy, thinkModel(),
      S.auto && S.auto.on])) this.paintAside(drafting, info, finalizing);
  },
  paintChat(m) {
    const who = x => x.role === 'user' ? '대표님' : '운영 담당(Claude' + (x.model ? ' ' + x.model : '') + ')';
    clear(this.chat, m.messages.map(x => x.role === 'notice'
      ? h('div', {class: 'msg n'}, rich(x.text))
      : h('div', {class: 'msg ' + (x.role === 'user' ? 'u' : 'a')},
        h('div', {class: 'who'}, who(x) + ' ' + when(x.at)), rich(x.text),
        (x.citations || []).length > 0 && h('div', {class: 'cites'}, '확인한 자료', x.citations.map(c => link(c.url, c.title || c.url))),
        x.model_note && h('div', {class: 'notebox small'}, x.model_note))));
    const main = $('#main');
    main.scrollTop = main.scrollHeight;
  },
  async send() {
    const text = this.input.value.trim();
    if (!text || this.sendBtn.disabled) return;
    this.sendBtn.disabled = true;
    const ok = await act(() => POST(`/api/meeting/${this.mid}/say`, {text}));
    if (ok) this.input.value = '';
    this.input.focus();
  },
  async paintAside(drafting, info, finalizing) {
    const mine = latest(this, 'aside');
    let d;
    try { d = await GET('/api/direction'); } catch (e) { return; }
    if (!mine()) return;
    const b = d.body;
    const names = rows => (rows || []).map(r => r.name || r.title).filter(Boolean).join(', ');
    clear(this.aside, h('div', {class: 'sheet stack draftbox'},
      h('h2', null, d.confirmed ? '확정된 방향' : '방향 초안'),
      h('dl', null,
        h('dt', null, '간판 한 줄'), h('dd', null, b.promise || '아직 비어 있어요'),
        h('dt', null, '다룰 주제'), h('dd', null, names(b.pillars) || '아직 비어 있어요'),
        h('dt', null, '영상 형식'), h('dd', null, names(b.formats) || '아직 비어 있어요'),
        h('dt', null, '올리는 횟수'), h('dd', null, b.cadence || '아직 비어 있어요')),
      (d.open_points || []).length > 0 && h('div', {class: 'notebox small'}, h('b', null, '아직 정하지 못한 것'), h('ul', null, d.open_points.map(x => h('li', null, x)))),
      !d.confirmed && h('button', {class: 'btn', disabled: drafting || info.count < 2,
        onclick: () => act(() => POST(`/api/meeting/${this.mid}/draft`), '회의 내용을 방향 초안에 옮기고 있어요.')},
        drafting ? '정리하는 중이에요' : '회의 내용을 방향 초안에 반영'),
      !d.confirmed && h('p', {class: 'small muted'}, `회의에서 대표님이 정한 것만 초안에 옮겨요. 한 번에 ${COST.draft()} 들어요.`),
      h('button', {class: 'btn plain', onclick: () => go('direction')}, '방향서 전체 보기')),
      !S.bundle.first && this.autoBox(info, finalizing, drafting));
  },
  // 회의를 마치면 한 번에: 방향서 다시 정리·확정 → 제작 권한 → 확정한 대본으로 카드 → 자동 제작(0.3.4)
  autoBox(info, finalizing, drafting) {
    const a = S.auto || {};
    return h('div', {class: 'sheet stack', style: 'margin-top:14px'},
      h('h2', null, '확정하고 자동 제작'),
      h('p', {class: 'small'}, '회의에서 다 정했으면 눌러 주세요. 회의 내용으로 방향서를 다시 정리해 확정하고, 대표님이 확정한 대본으로 영상 카드를 만든 뒤 자동 제작을 켜요.'),
      h('p', {class: 'small muted'}, "다 만든 영상은 검수 단계에서 멈춰요. 대표님이 영상을 보고 '검수 통과'와 '예약 업로드'를 눌러야 올라가요."),
      h('button', {class: 'btn primary', disabled: finalizing || drafting || info.busy || info.count < 2 || !S.connections.claude,
        onclick: () => this.finalize()}, finalizing ? '회의 결과를 옮기는 중이에요' : '확정하고 자동 제작 시작'),
      a.on && h('p', {class: 'small'}, h('span', {class: 'tag go'}, '자동 제작 켜짐'), ' ',
        h('button', {class: 'btn plain small', onclick: () => go('board')}, '작업판에서 보기')));
  },
  async finalize() {
    const ok = await confirmBox('회의 결과로 자동 제작을 시작할까요?',
      '이렇게 해요.\n'
      + `- 회의 내용(앞부분까지 전부)으로 방향서를 다시 정리하고 확정해요${S.direction.confirmed ? '. 확정된 방향서는 새 판이 돼요' : ''}.\n`
      + '- 제작 권한을 켜요. 업로드 권한은 그대로 둬요.\n'
      + '- 대표님이 회의에서 확정한 대본마다 영상 카드를 만들어요. 대본 글은 바꾸지 않고 그대로 써요.\n'
      + '- 자동 제작을 켜요. 스튜디오가 켜져 있는 동안 기획 → 대본 → 목소리 → 편집 → 검수까지 알아서 이어서 만들어요.\n\n'
      + "**올리는 것은 대표님이 해요.** 다 만든 영상은 검수 단계에서 멈추고, 대표님이 영상을 보고 '검수 통과'와 '예약 업로드'를 눌러야 올라가요.\n"
      + `회의록이 길어서 옮기는 데 2~5분, ${COST.finalize()} 들어요. 영상은 한 편에 800~1,500원쯤 들어요.`,
      '확정하고 시작');
    if (!ok) return;
    act(() => POST(`/api/meeting/${this.mid}/finalize`), '회의 결과를 옮기고 있어요. 끝나면 회의에 결과를 적어 둘게요.');
  },
};

/* ===== 3. 방향 ===== */
VIEWS.direction = {
  title: '방향',
  desc: '회의에서 정한 것을 방향서로 정리하고 확정해요.',
  mount(el) { this.el = el; this.key = ''; this.dirty = false; },
  async update() {
    const key = JSON.stringify([S.direction.updated_at, S.direction.confirmed, S.direction.version]);
    if (key === this.key) return;
    if (this.dirty && this.key) {
      if (!this.warned) { this.warned = true; toast('방향 초안이 다른 곳에서 바뀌었어요. 저장하면 지금 화면 내용으로 덮어써요.', 'error'); }
      return;
    }
    this.key = key;
    const mine = latest(this, 'direction');
    let d;
    try { d = await GET('/api/direction'); } catch (e) { if (mine()) this.key = ''; return; }
    if (!mine()) return;
    this.d = d;
    this.dirty = false;
    this.warned = false;
    this.d.confirmed ? this.paintRead() : this.paintForm();
  },
  field(f, body) {
    const val = body[f.key];
    const mark = () => { this.dirty = true; };
    if (f.kind === 'line') return h('input', {type: 'text', value: val || '', 'data-key': f.key, oninput: mark, id: 'f-' + f.key});
    if (f.kind === 'text') return h('textarea', {'data-key': f.key, oninput: mark, id: 'f-' + f.key, rows: 3}, val || '');
    if (f.kind === 'list') return h('textarea', {'data-key': f.key, 'data-list': '1', oninput: mark, id: 'f-' + f.key, rows: Math.max(3, (val || []).length + 1)}, (val || []).join('\n'));
    const tbody = h('tbody');
    const addRow = row => tbody.append(h('tr', null,
      f.cols.map(c => h('td', null, ['why', 'how'].includes(c.key)
        ? h('textarea', {'data-col': c.key, rows: 2, oninput: mark, 'aria-label': c.name}, (row || {})[c.key] || '')
        : h('input', {type: 'text', 'data-col': c.key, value: (row || {})[c.key] || '', oninput: mark, 'aria-label': c.name}))),
      h('td', null, h('button', {class: 'btn small', onclick: e => { e.target.closest('tr').remove(); mark(); }}, '빼기'))));
    (val || []).forEach(addRow);
    return h('div', null,
      h('table', {class: 'tbl rows', 'data-rows': f.key},
        h('thead', null, h('tr', null, f.cols.map(c => h('th', null, c.name)), h('th'))), tbody),
      h('button', {class: 'btn small', onclick: () => { addRow({}); mark(); }}, '줄 추가'));
  },
  collect() {
    const body = {};
    for (const f of META.direction_fields) {
      if (f.kind === 'rows') {
        body[f.key] = [...this.el.querySelectorAll(`[data-rows="${f.key}"] tbody tr`)].map(tr => {
          const row = {};
          tr.querySelectorAll('[data-col]').forEach(i => { row[i.dataset.col] = i.value.trim(); });
          return row;
        });
      } else {
        const i = this.el.querySelector(`[data-key="${f.key}"]`);
        body[f.key] = f.kind === 'list' ? i.value.split('\n').map(x => x.trim()).filter(Boolean) : i.value.trim();
      }
    }
    return body;
  },
  paintForm() {
    const d = this.d;
    clear(this.el,
      h('div', {class: 'statusband'}, h('b', null, '아직 초안이에요. 회의에서 정한 대로 고친 뒤 확정해 주세요.'),
        h('span', {class: 'small muted'}, d.source || '')),
      (d.open_points || []).length > 0 && h('div', {class: 'notebox', style: 'margin-bottom:18px'},
        h('b', null, '회의에서 아직 정하지 못한 것'), h('ul', null, d.open_points.map(x => h('li', null, x)))),
      h('div', {class: 'sheet'},
        META.direction_fields.map(f => h('div', {class: 'field'},
          h('label', {class: 'f', for: 'f-' + f.key}, f.name, f.kind === 'list' && h('span', {class: 'hint'}, ' 한 줄에 하나씩 적어요')),
          this.field(f, d.body))),
        h('div', {class: 'actions'},
          h('button', {class: 'btn', onclick: () => this.save()}, '초안 저장'),
          h('button', {class: 'btn primary', onclick: () => this.confirm()}, '방향 확정'),
          h('button', {class: 'btn plain', onclick: () => go('meeting')}, '회의로 돌아가기'))));
  },
  async save() {
    const body = this.collect();
    this.dirty = false;
    await act(() => POST('/api/direction', {body}), '초안을 저장했어요.');
  },
  async confirm() {
    const ok = await confirmBox('방향을 확정할까요?',
      '확정하면 권한 화면에서 제작 권한을 켤 수 있어요.\n나중에 고치려면 **방향 다시 열기**를 누르면 돼요. 그때는 권한이 다시 꺼져요.', '방향 확정');
    if (!ok) return;
    const body = this.collect();
    this.dirty = false;
    const done = await act(() => POST('/api/direction/confirm', {body}), '방향을 확정했어요.');
    if (done) go('gate');
  },
  paintRead() {
    const d = this.d, b = d.body;
    const show = f => {
      const v = b[f.key];
      if (!v || (Array.isArray(v) && !v.length)) return null;
      let node;
      if (f.kind === 'rows') {
        node = h('table', {class: 'tbl'}, h('thead', null, h('tr', null, f.cols.map(c => h('th', null, c.name)))),
          h('tbody', null, v.map(r => h('tr', null, f.cols.map(c => h('td', null, r[c.key] || ''))))));
      } else if (f.kind === 'list') node = h('ul', null, v.map(x => h('li', null, x)));
      else node = h('p', {class: 'prose'}, v);
      return h('div', {class: 'readrow'}, h('h3', null, f.name), node);
    };
    clear(this.el,
      h('div', {class: 'statusband ok'}, h('i', {class: 'lamp go'}),
        h('b', null, `제${d.version}판, ${when(d.confirmed_at)}에 확정했어요.`),
        h('button', {class: 'btn small', onclick: () => this.reopen()}, '방향 다시 열기')),
      h('div', {class: 'sheet'}, META.direction_fields.map(show)),
      h('div', {class: 'row', style: 'margin-top:16px'},
        h('button', {class: 'btn primary', onclick: () => go('gate')}, '권한 화면으로')));
  },
  async reopen() {
    const ok = await confirmBox('방향을 다시 열까요?', '다시 열면 **제작 권한과 업로드 권한이 꺼져요.** 고친 뒤 다시 확정하고 권한을 켜야 영상을 만들 수 있어요.', '다시 열기', true);
    if (ok) await act(() => POST('/api/direction/reopen'));
  },
};

/* ===== 차단기: 권한 ===== */
VIEWS.gate = {
  title: '권한',
  desc: '방향이 확정되면 대표님이 직접 켜요. 켜기 전에는 영상 제작도 업로드도 되지 않아요.',
  mount(el) { this.el = el; },
  update() {
    if (!changed(this.el, 'g', [S.permission, S.direction.confirmed])) return;
    const p = S.permission, ok = S.direction.confirmed;
    const sw = (key, name, text, ask) => h('div', {class: 'switch'},
      h('div', {class: 'grow'}, h('h3', null, name), h('p', {class: 'prose'}, text)),
      h('span', {class: 'tag ' + (p[key] ? 'go' : '')}, p[key] ? '켜져 있어요' : '꺼져 있어요'),
      h('button', {class: 'toggle', role: 'switch', 'aria-checked': String(!!p[key]), 'aria-label': name, disabled: !ok && !p[key],
        onclick: async () => {
          if (!p[key] && !(await confirmBox(name + '을 켤까요?', ask, '켜기'))) return;
          act(() => POST('/api/permission', {[key]: !p[key]}));
        }}));
    clear(this.el,
      !ok && h('div', {class: 'notebox row', style: 'margin-bottom:18px'},
        h('b', {style: 'flex:1'}, '방향이 아직 확정되지 않아서 켤 수 없어요. 회의로 방향을 정하고 확정해 주세요.'),
        h('button', {class: 'btn small', onclick: () => go('direction')}, '방향 화면으로')),
      h('div', {class: 'sheet'},
        sw('produce', '제작 권한',
          '켜면 제작 화면에서 영상 카드를 만들고 자료 조사, 대본, 목소리, 영상을 단계별로 만들 수 있어요. 단계마다 대표님이 확인해야 다음으로 넘어가요.',
          '켜면 영상을 만들 수 있어요. 자료 조사와 대본을 만들 때마다 Claude 사용료가 들어요(영상 하나에 800~1,500원쯤).'),
        sw('upload', '업로드 권한',
          '켜면 검수를 통과한 영상을 유튜브에 예약으로 올릴 수 있어요. 영상마다 대표님이 예약 업로드 버튼을 직접 눌러야 올라가요.',
          '켜면 검수를 통과한 영상을 유튜브에 올릴 수 있어요. 자동으로 올라가지는 않고, 영상마다 대표님이 버튼을 눌러야 해요.')),
      h('p', {class: 'small muted', style: 'margin:14px 4px'}, S.bundle.first
        ? '예전에 걸어 둔 예약 작업(매일 제작, 매시간 승인 확인)도 이 권한을 따라요. 꺼져 있으면 아무것도 만들거나 올리지 않아요.'
        : '자동 제작도 이 권한을 따라요. 제작 권한이 꺼져 있으면 자동 제작은 기다리고, 올리는 것은 늘 대표님이 버튼을 눌러야 해요.'),
      (p.log || []).length > 0 && h('div', {class: 'sheet'}, h('h2', null, '권한을 바꾼 기록'),
        h('ul', {class: 'loglist'}, p.log.slice().reverse().map(x => h('li', null, when(x.at) + ' ' + x.text)))));
  },
};

/* ===== 4. 제작 ===== */
function notebox(...kids) { return h('div', {class: 'notebox'}, kids); }

// 작업판 위 자동 제작 띠(첫 묶음은 쓰지 않아요, 0.3.4)
function autoBar() {
  const a = S.auto || {};
  if (!a.allowed) return null;
  const cls = !a.on ? '' : ['blocked', 'held'].includes(a.mode) ? 'bad' : ['voice', 'approval'].includes(a.mode) ? 'warn' : 'on';
  return h('div', {class: 'autobar ' + cls},
    h('span', {class: 'tag ' + (a.on ? 'go' : '')}, a.on ? '자동 제작 켜짐' : '자동 제작 꺼짐'),
    h('p', null, a.text),
    h('button', {class: 'btn small', onclick: () => go('bundle')}, a.mode === 'voice' ? '목소리 고르기' : '자동 제작 설정'));
}

VIEWS.board = {
  title: '제작',
  desc: '영상 한 편이 여섯 단계를 지나가요. 단계마다 확인하고 넘겨요.',
  mount(el) { this.el = el; this.pid = route.id; this.rev = -1; this.tab = null; this.lastStage = null; this.showArchived = false; },
  async update() {
    if (this.pid) return this.updateDetail();
    if (!changed(this.el, 'b', [S.projects, S.permission.produce, S.direction.confirmed, this.showArchived,
      S.jobs.filter(live).map(j => j.ref), platformOn('youtube'), S.auto])) return;
    if (!S.permission.produce) return this.paintLocked();
    const cards = S.projects.filter(p => !p.archived);
    const archived = S.projects.filter(p => p.archived);
    const auto = S.auto || {};
    const slip = p => {
      let state = p.stage === 'done' ? 'done' : p.states[p.stage];
      let text = p.stage === 'done' ? (p.publish_at ? when(p.publish_at) + ' 공개' : (p.skipped_youtube ? '마무리했어요' : '올렸어요')) : STATE_TEXT[state];
      const mine = p.auto && p.auto.on && p.stage !== 'done' && !p.archived;     // 자동 제작이 맡은 카드
      if (mine && p.auto.hold) { state = 'failed'; text = '자동 멈춤'; }
      else if (mine && p.stage === 'check' && state === 'ready') text = '올리기 승인 대기';
      else if (mine && p.stage === 'schedule' && state === 'idle') text = '예약 업로드 대기';
      else if (mine && p.stage === 'voice' && state === 'idle' && !auto.voice_ok) text = '목소리 고르기 대기';
      else if (mine && state === 'idle') text = auto.on ? '자동 제작 차례 대기' : '자동 제작 꺼짐';
      return h('button', {class: 'slip ' + state, onclick: () => go('board', p.id)},
        h('div', {class: 'no'}, META.formats[p.format] || '', p.pillar ? ', ' + p.pillar : ''),
        h('b', null, p.script_title || p.title),
        h('div', {class: 'st'}, h('i', {class: 'lamp ' + ({running: 'run', ready: 'ready', failed: 'bad', done: 'go'}[state] || '')}), text,
          mine && h('span', {class: 'auto'}, '자동')));
    };
    const cols = [...STAGES, 'done'].map(s => {
      const mine = cards.filter(p => p.stage === s);
      return h('div', {class: 'col'}, h('h3', null, s === 'done' ? (platformOn('youtube') ? '올린 영상' : '마친 영상') : STAGE_NAME[s], h('span', null, mine.length || '')), mine.map(slip));
    });
    clear(this.el,
      !S.bundle.first && autoBar(),
      h('div', {class: 'row', style: 'margin-bottom:14px'},
        h('button', {class: 'btn primary', onclick: () => newCard()}, '새 영상 카드'),
        h('span', {class: 'muted small'}, '지금은 세로 쇼츠(글자 카드와 내레이션)를 만들 수 있어요.')),
      h('div', {class: 'board'}, cols),
      archived.length > 0 && h('div', {style: 'margin-top:14px'},
        h('button', {class: 'btn plain small', onclick: () => { this.showArchived = !this.showArchived; this.update(); }},
          this.showArchived ? '보관한 카드 접기' : `보관한 카드 ${archived.length}개 보기`),
        this.showArchived && h('div', {class: 'board', style: 'margin-top:8px'}, h('div', {class: 'col'}, archived.map(slip)))));
  },
  paintLocked() {
    const ok = S.direction.confirmed;
    clear(this.el, h('div', {class: 'sheet lockpanel'},
      h('div', {class: 'bigarm', role: 'img', 'aria-label': '내려와 있는 차단기'}),
      h('h2', null, '차단기가 내려와 있어요'),
      h('p', null, '방향을 확정하고 제작 권한을 켜야 영상을 만들 수 있어요.'),
      h('ol', null,
        h('li', null, ok ? '방향을 확정했어요.' : '회의에서 방향을 정하고 방향서를 확정해요.'),
        h('li', null, '권한 화면에서 제작 권한을 켜요.')),
      h('div', {class: 'row', style: 'justify-content:center'},
        h('button', {class: 'btn primary', onclick: () => go(ok ? 'gate' : S.next.view)}, ok ? '권한 화면으로' : VIEWS[S.next.view].title + ' 화면으로'))));
  },

  // ---- 카드 하나
  async updateDetail() {
    const info = S.projects.find(p => p.id === this.pid);
    if (!info) {
      if (changed(this.el, 'none', 1)) clear(this.el, h('button', {class: 'btn plain back', onclick: () => go('board')}, '작업판으로'), h('p', null, '영상 카드를 찾지 못했어요.'));
      return;
    }
    const job = S.jobs.find(j => j.ref === this.pid && live(j));
    // 권한·올리는 곳·연결이 바뀌거나, 이 카드의 작업이 시작되고 끝날 때도 다시 그려요
    const sig = JSON.stringify([S.permission.upload, S.settings.platforms, S.connections.instagram, S.connections.youtube, job ? job.kind : '',
      S.auto && [S.auto.on, S.auto.voice_ok]]);
    if (info.rev !== this.rev || sig !== this.up) {
      this.rev = info.rev;
      this.up = sig;
      const mine = latest(this, 'detail');
      let p;
      try { p = await GET('/api/projects/' + this.pid); } catch (e) { if (mine()) this.rev = -1; return; }
      if (!mine()) return;            // 그 사이에 더 새 요청을 보냈어요. 그 답으로 그려요.
      this.p = p;
      if (this.p.stage !== this.lastStage) {
        this.lastStage = this.p.stage;
        this.tab = this.p.stage === 'done' ? 'schedule' : this.p.stage;
        this.editing = false;
      }
      this.paintDetail();
    }
    this.paintRun(job);
  },
  paintDetail() {
    const p = this.p;
    const steps = h('ol', {class: 'steps'}, STAGES.map(s => {
      const st = p.stages[s].state;
      return h('li', {class: st === 'approved' ? 'done' : st},
        h('button', {'aria-selected': String(this.tab === s), onclick: () => { this.tab = s; this.editing = false; this.paintDetail(); }},
          h('span', {class: 'dot'}), h('b', null, STAGE_NAME[s]), h('small', null, STATE_TEXT[st])));
    }));
    clear(this.el,
      h('button', {class: 'btn plain back', onclick: () => go('board')}, '작업판으로'),
      h('div', {class: 'row'},
        h('h2', {style: 'font-family:var(--sign);font-size:24px;flex:1;min-width:0'}, p.title),
        h('span', {class: 'tag'}, META.formats[p.format] || p.format), h('span', {class: 'tag'}, p.kind),
        p.risk && h('span', {class: 'tag ' + ({high: 'bad', medium: 'lane'}[p.risk] || '')}, '확인 필요도 ' + RISK_NAME[p.risk]),
        p.meeting_script && h('span', {class: 'tag go'}, '회의에서 확정한 대본'),
        h('button', {class: 'btn small', onclick: () => act(() => POST('/api/open', {which: 'project:' + p.id}))}, '파일 폴더 열기'),
        h('button', {class: 'btn small', onclick: () => this.archive(!p.archived)}, p.archived ? '보관함에서 꺼내기' : '보관')),
      p.memo && h('p', {class: 'muted small', style: 'margin-top:6px'}, '사연·메모: ' + p.memo),
      this.autoPanel(),
      steps, this.panel(this.tab));
    this.el._sig.run = null;
  },
  // 자동 제작이 맡은 카드인지, 멈췄으면 그 까닭(0.3.4). 첫 묶음은 자동 제작을 쓰지 않아요
  autoPanel() {
    const p = this.p, a = p.auto || {}, auto = S.auto || {};
    if (S.bundle.first || finished(p) || p.archived) return null;
    const ms = p.meeting_script;
    const script = ms && h('details', {class: 'small', style: 'margin-top:10px'},
      h('summary', null, `회의에서 확정한 대본(카드 ${(ms.cards || []).length}장, ${ms.meeting || ''})`),
      h('ol', null, (ms.cards || []).map(c => h('li', null, c))),
      (ms.notes || []).length > 0 && [h('b', null, '회의에서 정한 것'), h('ul', null, ms.notes.map(x => h('li', null, x)))]);
    const set = on => act(() => POST(`/api/projects/${this.pid}/auto`, {on}), on ? '자동 제작에 넣었어요.' : '자동 제작에서 뺐어요.')
      .then(ok => { if (ok) this.rev = -1; });
    if (!a.on) {
      return h('div', {style: 'margin-top:12px'}, h('div', {class: 'notebox row'},
        h('span', {style: 'flex:1;min-width:240px'}, '이 카드는 단계마다 대표님이 눌러서 만들어요.'),
        h('button', {class: 'btn small', onclick: () => set(true)}, '이 카드도 자동으로 만들기')), script);
    }
    if (a.hold) {
      return h('div', {class: 'errbox stack', style: 'margin-top:12px'},
        h('b', null, '자동 제작이 이 카드에서 멈췄어요.'), h('p', {class: 'small'}, a.hold),
        h('p', {class: 'small'}, "아래 단계에서 고치고(수정 요청, 글자 직접 고치기, 다시 만들기) 나면 자동 제작이 이어서 해요. 그대로 다시 해 보려면 '자동으로 이어서'를 눌러 주세요."),
        h('div', {class: 'row'}, h('button', {class: 'btn primary small', onclick: () => set(true)}, '자동으로 이어서'),
          h('button', {class: 'btn small', onclick: () => set(false)}, '자동 제작에서 빼기')), script);
    }
    const wait = p.stage === 'voice' && p.stages.voice.state === 'idle' && !auto.voice_ok;
    return h('div', {class: 'okbox stack', style: 'margin-top:12px'},
      h('div', {class: 'row'}, h('b', {style: 'flex:1;min-width:240px'}, auto.on
        ? (p.stage === 'check' || p.stage === 'schedule' ? '자동 제작 카드예요. 여기부터는 대표님이 보고 승인해요.'
          : '자동 제작 카드예요. 검수 단계까지 알아서 만들고, 올리기는 대표님이 승인해요.')
        : '자동 제작 카드인데, 자동 제작이 꺼져 있어요. 묶음 설정에서 켜면 이어서 만들어요.'),
        h('button', {class: 'btn small', onclick: () => set(false)}, '자동 제작에서 빼기')),
      wait && h('p', {class: 'small'}, "목소리를 골라야 이어서 만들어요. ",
        h('button', {class: 'btn plain small', onclick: () => go('bundle')}, '묶음 설정에서 목소리 고르기')),
      script);
  },
  async archive(on) {
    if (on && !(await confirmBox('이 카드를 보관할까요?', '작업판에서 빠지고 보관함으로 가요. 파일은 지워지지 않고, 언제든 다시 꺼낼 수 있어요.', '보관'))) return;
    const ok = await act(() => POST(`/api/projects/${this.pid}/archive`, {archived: on}));
    if (ok && on) go('board');
  },
  run(stage, extra) {
    return act(() => POST(`/api/projects/${this.pid}/run`, Object.assign({stage}, extra || {})));
  },
  async rerun(stage, extra) {
    const later = STAGES.slice(STAGES.indexOf(stage) + 1).some(s => this.p.stages[s].state !== 'idle');
    if (later && !(await confirmBox('다시 만들까요?', `${STAGE_NAME[stage]} 단계를 다시 만들면 **뒤 단계 결과가 지워져요.**`, '다시 만들기', true))) return;
    this.run(stage, extra);
  },
  paintRun(job) {
    if (!this.runEl) return;
    if (!changed(this.el, 'run', job || 'none')) return;
    clear(this.runEl, h('div', {class: 'row'}, h('i', {class: 'lamp run'}),
      h('b', {style: 'flex:1'}, job ? (job.note || (job.status === 'queued' ? '앞 작업이 끝나기를 기다려요' : '시작하는 중이에요')) : '마무리하는 중이에요'),
      job && h('span', {class: 'muted num'}, dur(job.seconds) + (job.cost_krw ? `, 약 ${won(job.cost_krw)}` : ''))),
      h('div', {class: 'progress', style: 'margin-top:10px'}, h('i', {style: `width:${Math.round((job ? job.progress : 1) * 100)}%`})));
  },
  panel(stage) {
    const p = this.p, st = p.stages[stage];
    const box = h('div', {class: 'sheet stack'});
    this.runEl = null;
    const before = STAGES.slice(0, STAGES.indexOf(stage)).find(s => p.stages[s].state !== 'approved');
    const done = finished(p);
    box.append(h('h2', null, STAGE_NAME[stage]));
    if (stage === 'schedule') return add(box, [this.schedulePanel(before)]);
    if (st.state === 'running') {
      this.runEl = h('div', {class: 'runbox'});
      return add(box, [this.runEl]);
    }
    if (st.state === 'failed') {
      return add(box, [h('div', {class: 'errbox'}, h('b', null, '멈췄어요. '), st.error || ''),
        h('div', {class: 'row'}, h('button', {class: 'btn primary', onclick: () => this.run(stage)}, '다시 해 보기'))]);
    }
    if (st.state === 'idle') {
      if (before) return add(box, [notebox(`${STAGE_NAME[before]} 단계에 '좋아요'를 누르면 시작할 수 있어요.`)]);
      return add(box, [this.intro(stage)]);
    }
    add(box, [st.note && stage !== 'script' && h('p', {class: 'muted'}, st.note), this.result(stage)]);
    if (done) return box;
    if (this.editing) return box;
    const ask = h('textarea', {placeholder: this.askHint(stage), 'aria-label': '수정 요청'});
    const canAsk = ['plan', 'script'].includes(stage);
    const approved = st.state === 'approved';
    // 법 검수나 점검에서 막힌 것이 있으면 넘어가는 버튼을 잠근다
    const stuck = stage === 'script' ? (p.law || []).some(x => x.level === 'block')
      : stage === 'check' ? (p.checks || []).some(c => !c.ok && c.level === 'block') : false;
    box.append(h('div', {class: 'actions'},
      canAsk && h('div', {class: 'ask'}, h('label', {class: 'f'}, '수정 요청'), ask),
      h('button', {class: 'btn', onclick: () => this.rerun(stage, canAsk ? {feedback: ask.value.trim()} : {})},
        canAsk ? '요청대로 다시 만들기' : '다시 만들기'),
      approved ? h('span', {class: 'tag go'}, "'좋아요'를 눌렀어요")
        : stage === 'check' ? h('button', {class: 'btn primary', disabled: stuck, onclick: () => this.approveCheck()}, '검수 통과')
          : h('button', {class: 'btn primary', disabled: stuck, onclick: () => this.approve(stage)}, '좋아요, 다음 단계로')));
    if (stuck && !approved) box.append(h('p', {class: 'small muted', style: 'text-align:right;margin-top:6px'},
      stage === 'script' ? '법 검수에 걸린 표현을 고치면 버튼이 열려요.' : "'막힘' 항목을 풀면 버튼이 열려요."));
    return box;
  },
  askHint(stage) {
    if (!isDriver()) return stage === 'plan' ? '예: 공공기관 자료에서 물 마시는 양도 같이 알아봐 줘' : '예: 두 번째 장면을 더 쉬운 말로, 마지막 안내는 더 짧게';
    return stage === 'plan' ? '예: 산재 처리도 같이 알아봐 줘' : '예: 두 번째 장면을 더 쉬운 말로, 마지막에 단톡방 안내를 넣어 줘';
  },
  async approve(stage) {
    await act(() => POST(`/api/projects/${this.pid}/approve`, {stage}));
  },
  intro(stage) {
    const v = S.connections.voice;
    const start = (label, extra) => h('button', {class: 'btn primary', onclick: () => this.run(stage, extra && extra())}, label);
    if (stage === 'plan') {
      const ask = h('textarea', {placeholder: '특별히 알아볼 것이 있으면 적어 주세요(안 적어도 돼요).', 'aria-label': '알아볼 것'});
      return [h('p', {class: 'prose'}, '이 주제의 사실과 근거 자료를 웹에서 찾아요. 정부·공공기관 자료를 먼저 봐요. 1~2분 걸리고 400~700원쯤 들어요.'),
        ask, h('div', {class: 'row'}, start('자료 조사 시작', () => ({feedback: ask.value.trim()})))];
    }
    if (stage === 'script' && this.p.meeting_script) return [h('p', {class: 'prose'}, '회의에서 확정한 대본을 영상 대본 틀에 그대로 옮기고(글은 바꾸지 않아요), 사실과 표현을 한 번 검수해요. 1~3분 걸리고 200~400원쯤 들어요.'),
      h('div', {class: 'row'}, start('확정한 대본 옮기기'))];
    if (stage === 'script') return [h('p', {class: 'prose'}, '조사한 자료로 대본을 쓰고, 사실과 표현을 한 번 더 검수해요. 2~4분 걸리고 300~600원쯤 들어요. 검수에서 걸려 고쳐 쓰면 더 들어요.'),
      h('div', {class: 'row'}, start('대본 쓰기'))];
    if (stage === 'voice') return [h('p', {class: 'prose'}, `장면마다 목소리를 만들어요. 지금 쓰는 목소리: ${VOICE_NAME[v.provider] || v.provider}`),
      ['windows', 'silent'].includes(v.provider) && notebox('대표님 목소리(복제 음성)는 아직 연결되지 않았어요. 설정 화면에서 연결할 수 있어요.'),
      !v.ok && h('div', {class: 'errbox'}, '이 목소리는 지금 쓸 수 없어요. 설정 화면에서 목소리를 확인해 주세요.'),
      h('div', {class: 'row'}, start('목소리 만들기'), h('button', {class: 'btn plain', onclick: () => go('settings')}, '목소리 설정'))];
    if (stage === 'edit') return [h('p', {class: 'prose'}, '목소리와 화면 글자를 합쳐 세로 영상을 만들어요. 1분쯤 걸려요. 배경 영상 폴더에 세로 영상을 넣어 두면 배경으로 써요.'),
      h('div', {class: 'row'}, start('영상 만들기'),
        h('button', {class: 'btn plain', onclick: () => act(() => POST('/api/open', {which: 'footage'}))}, '배경 영상 폴더 열기'),
        h('button', {class: 'btn plain', onclick: () => act(() => POST('/api/open', {which: 'bgm'}))}, '배경 음악 폴더 열기'))];
    return [h('p', {class: 'prose'}, '영상 파일, 쓰면 안 되는 표현, 법 검수 규칙, 근거 자료, 화면 글자를 프로그램이 점검해요. 그다음 대표님이 직접 볼 세 가지를 확인해요.'),
      h('div', {class: 'row'}, start('점검 시작'))];
  },
  file(name) { return fileUrl(this.pid, name, this.p.rev); },
  result(stage) {
    const p = this.p;
    if (stage === 'plan') {
      const r = p.research || {};
      return [h('div', {class: 'prose stack'}, rich(r.notes || '')),
        (r.citations || []).length > 0 && [h('h3', null, '찾은 근거 자료'), h('ul', {class: 'small'}, r.citations.map(c => h('li', null, link(c.url, c.title || c.url))))]];
    }
    if (stage === 'script') return this.scriptResult();
    if (stage === 'voice') {
      const v = p.voice || {}, sc = p.script.scenes;
      const approved = p.stages.voice.state === 'approved';
      return [h('p', null, `${VOICE_NAME[v.provider] || v.provider}, 전체 ${dur(v.total)}`),
        h('audio', {controls: true, preload: 'none', src: this.file('voice.wav')}),
        h('table', {class: 'tbl'}, h('tbody', null, sc.map((s, i) => h('tr', null,
          h('td', {class: 'muted'}, i + 1), h('td', null, s.say),
          h('td', null, h('audio', {controls: true, preload: 'none', src: this.file((v.clips || [])[i] || '')})),
          h('td', null, !approved && !finished(p) && h('button', {class: 'btn small', onclick: () => this.run('voice', {scene: i})}, '이 장면만 다시'))))))];
    }
    if (stage === 'edit') {
      const v = p.video || {};
      return [(v.problems || []).length > 0 && h('div', {class: 'errbox'}, '영상 파일에 문제가 있어요: ' + v.problems.join(' / ')),
        h('div', {class: 'media'},
          h('video', {controls: true, preload: 'metadata', src: this.file(v.file)}),
          h('div', {class: 'stack'}, h('h3', null, '장면별 화면'), h('img', {class: 'sheetimg', alt: '장면별 화면 모음', src: this.file(v.sheet)}),
            h('p', {class: 'small muted'}, (v.footage ? '배경 영상을 썼어요. ' : '배경 영상 폴더가 비어 있어서 기본 배경을 썼어요. ') + (v.bgm ? '배경 음악을 깔았어요.' : '배경 음악은 없어요.')),
            v.disclosure && h('p', {class: 'small'}, h('span', {class: 'tag go'}, '표시'), ` 영상 위쪽에 처음부터 끝까지 보여요: ${v.disclosure}`)))];
    }
    return this.checkResult();
  },
  scriptResult() {
    const p = this.p, sc = p.script, rv = p.review || {};
    const locked = finished(p);
    const verdict = {pass: ['go', '검수 통과'], fix: ['bad', '고칠 점이 남았어요'], block: ['bad', '올리면 안 된다는 판정이에요']}[rv.verdict] || ['', ''];
    if (this.editing) {
      const form = h('div', {class: 'stack'});
      const title = h('input', {type: 'text', value: sc.title, 'aria-label': '제목'});
      const hook = h('input', {type: 'text', value: sc.hook, 'aria-label': '첫 화면 문구'});
      const desc = h('textarea', {rows: 4, 'aria-label': '영상 설명'}, sc.description || '');
      const tags = h('input', {type: 'text', value: (sc.hashtags || []).join(' '), 'aria-label': '해시태그'});
      const rows = sc.scenes.map((s, i) => ({say: h('textarea', {'aria-label': `${i + 1}번 장면 말`}, s.say), show: h('textarea', {'aria-label': `${i + 1}번 장면 화면 글자`}, s.show)}));
      add(form, [
        h('div', {class: 'field'}, h('label', {class: 'f'}, '제목 ', h('span', {class: 'hint'}, '45자까지')), title),
        h('div', {class: 'field'}, h('label', {class: 'f'}, '첫 화면 문구 ', h('span', {class: 'hint'}, '24자까지')), hook),
        h('table', {class: 'tbl scenes'}, h('thead', null, h('tr', null, h('th', null, '장면'), h('th', null, '말(95자까지)'), h('th', null, '화면 글자(26자까지)'))),
          h('tbody', null, rows.map((r, i) => h('tr', null, h('td', null, i + 1), h('td', null, r.say), h('td', null, r.show))))),
        h('div', {class: 'field'}, h('label', {class: 'f'}, '영상 설명'), desc),
        h('div', {class: 'field'}, h('label', {class: 'f'}, '해시태그 ', h('span', {class: 'hint'}, '띄어쓰기로 나눠요. 5개까지')), tags),
        h('p', {class: 'small muted'}, '별표(*) 두 개 사이에 넣은 글자는 화면에서 강조돼요. 저장하면 검수를 다시 받아야 해요.'),
        h('div', {class: 'actions'},
          h('button', {class: 'btn', onclick: () => { this.editing = false; this.paintDetail(); }}, '고치기 그만두기'),
          h('button', {class: 'btn primary', onclick: async () => {
            const script = {title: title.value, hook: hook.value, description: desc.value, hashtags: tags.value,
              scenes: rows.map(r => ({say: r.say.value, show: r.show.value}))};
            const ok = await act(() => POST(`/api/projects/${this.pid}/script`, {script}), '고친 내용을 저장했어요.');
            if (ok) { this.editing = false; this.rev = -1; }
          }}, '고친 내용 저장'))]);
      return form;
    }
    return [
      h('div', {class: 'row'}, h('h3', {style: 'flex:1;font-size:19px'}, sc.title),
        verdict[1] && h('span', {class: 'tag ' + verdict[0]}, verdict[1]),
        !locked && h('button', {class: 'btn small', onclick: () => { this.editing = true; this.paintDetail(); }}, '글자 직접 고치기')),
      h('p', null, h('span', {class: 'muted'}, '첫 화면: '), marked(sc.hook)),
      p.review_stale && h('div', {class: 'errbox row'}, h('b', {style: 'flex:1'}, '대본을 직접 고쳤어요. 검수를 다시 받아야 다음 단계로 갈 수 있어요.'),
        h('button', {class: 'btn small', onclick: () => this.run('script', {mode: 'review'})}, '검수 다시 받기')),
      (p.banned || []).length > 0 && h('div', {class: 'errbox'}, '쓰면 안 되는 표현이 들어 있어요: ' + p.banned.join(', ')),
      lawBox(p.law, !locked && p.stages.script.state !== 'approved' && (() => this.rerun('script', {feedback: lawRequest(p.law)}))),
      (rv.issues || []).length > 0 && h('div', {class: 'notebox'}, h('b', null, '검수에서 짚은 점'),
        h('ul', null, rv.issues.map(x => h('li', null, `${x.scene}번 장면: ${x.problem} → ${x.suggestion}`)))),
      (rv.check_points || []).length > 0 && h('div', {class: 'notebox'}, h('b', null, '대표님이 확인할 점'), h('ul', null, rv.check_points.map(x => h('li', null, x)))),
      h('table', {class: 'tbl scenes'},
        h('thead', null, h('tr', null, h('th', null, '장면'), h('th', null, '말'), h('th', null, '화면 글자'), h('th', null, '근거'))),
        h('tbody', null, sc.scenes.map((s, i) => {
          const src = (sc.sources || [])[s.source];
          return h('tr', null, h('td', null, i + 1), h('td', null, s.say), h('td', null, h('b', null, marked(s.show))),
            h('td', {class: 'small'}, src ? link(src.url, src.publisher || src.title || '자료') : ''));
        }))),
      h('p', {class: 'small muted'}, `전체 내레이션 ${sc.scenes.reduce((n, s) => n + s.say.length, 0)}자, 기준일 ${sc.as_of}`),
      h('h3', null, '영상 설명'), h('p', {class: 'prose', style: 'white-space:pre-wrap'}, sc.description || ''),
      h('p', {class: 'small'}, (sc.hashtags || []).join(' ')),
      (sc.sources || []).length > 0 && [h('h3', null, '근거 자료'), h('ul', {class: 'small'}, sc.sources.map(s => h('li', null, link(s.url, `${s.publisher || ''} ${s.title || ''}`.trim() || s.url))))],
    ];
  },
  // 다 만든 영상과 장면별 화면(검수·예약 화면에서 바로 보려고, 0.3.5)
  videoBox(note) {
    const v = this.p.video || {};
    if (!v.file) return null;
    return h('div', {class: 'media videobox'},
      h('video', {controls: true, preload: 'metadata', src: this.file(v.file), 'aria-label': '다 만든 영상'}),
      h('div', {class: 'stack'}, h('h3', null, '장면별 화면'),
        v.sheet && h('img', {class: 'sheetimg', alt: '장면별 화면 모음', src: this.file(v.sheet)}),
        note && h('p', {class: 'small muted'}, note)));
  },
  checkResult() {
    const p = this.p;
    const approved = p.stages.check.state === 'approved';
    const locked = approved || finished(p);
    const auto = !S.bundle.first && p.auto && p.auto.on && !locked;
    // 0.5.5: '전문가 확인'과 '대표님이 직접 볼 것'(체크 칸)은 없앴다. '막힘'만 고치면 넘어가고 '참고'는 상관없다
    return [
      auto && notebox(h('b', null, '자동 제작이 여기까지 만들었어요. '),
        "'검수 통과'를 누르면 예약 단계로 넘어가요. 그다음 예약 단계에서 '예약 업로드'를 눌러야 올라가요."),
      this.videoBox(`${dur((p.video || {}).seconds || 0)} 영상이에요.`),
      h('h3', null, '프로그램이 점검한 것'),
      h('ul', {class: 'checks'}, (p.checks || []).map(c => h('li', null,
        h('i', {class: 'lamp ' + (c.ok ? 'go' : (c.level === 'block' ? 'bad' : 'ready'))}), h('b', null, c.name),
        h('span', null, (c.ok ? '' : (c.level === 'block' ? '막힘: ' : '참고: ')) + c.detail)))),
      lawBox(p.law, !locked && (() => { this.tab = 'script'; this.editing = true; this.paintDetail(); }), '대본에서 고치기'),
    ];
  },
  async approveCheck() {
    await act(() => POST(`/api/projects/${this.pid}/approve`, {stage: 'check'}), '검수를 통과했어요.');
  },
  schedulePanel(before) {
    return [!before && this.videoBox(finished(this.p) ? '올린 영상이에요. 이 PC에 있는 파일로 다시 볼 수 있어요.'
      : '올리기 전에 마지막으로 영상을 확인해 주세요.'), this.youtubePanel(before), sharePanel(this)];
  },
  youtubePanel(before) {
    const p = this.p, st = p.stages.schedule;
    if (p.upload && p.upload.youtube_id) {
      return h('div', {class: 'okbox stack'}, h('b', null, `${when(p.upload.publish_at)}에 유튜브에 공개되도록 예약했어요.`),
        h('p', null, link(p.upload.url, '유튜브에서 보기'), ' (공개 전에는 대표님 계정으로 들어가야 보여요.)'),
        (p.upload.notes || []).map(n => h('p', {class: 'small'}, h('span', {class: 'tag lane'}, '직접 해 주세요'), ' ' + n)));
    }
    if (p.upload && p.upload.skipped) return h('div', {class: 'okbox'}, h('b', null, '유튜브 없이 마무리한 영상이에요.'));
    if (st.state === 'running') { this.runEl = h('div', {class: 'runbox'}); return this.runEl; }
    if (before) return notebox(`${STAGE_NAME[before]} 단계를 통과하면 ${platformOn('youtube') ? '예약할' : '마무리할'} 수 있어요.`);
    if (!S.permission.upload) {
      return h('div', {class: 'notebox row'}, h('b', {style: 'flex:1'}, '업로드 권한이 꺼져 있어요. 권한 화면에서 켜면 예약할 수 있어요.'),
        h('button', {class: 'btn small', onclick: () => go('gate')}, '권한 화면으로'));
    }
    if (!platformOn('youtube')) {
      return h('div', {class: 'stack'},
        st.state === 'failed' && h('div', {class: 'errbox'}, h('b', null, '멈췄어요. '), st.error || ''),
        h('p', {class: 'prose'}, '이 묶음은 유튜브를 꺼 두었어요. 영상을 마무리하면 더 고칠 수 없게 잠그고, 아래에서 다른 곳에 올려요.'),
        h('div', {class: 'actions'}, h('button', {class: 'btn primary', onclick: async () => {
          if (await confirmBox('영상을 마무리할까요?', '유튜브에는 올리지 않아요. 마무리한 뒤에는 대본과 영상을 다시 만들 수 없어요.', '마무리')) this.run('schedule');
        }}, '유튜브 없이 마무리')));
    }
    if (!S.connections.youtube && !S.bundle.first) {
      return h('div', {class: 'notebox row'}, h('b', {style: 'flex:1'}, '이 묶음은 아직 유튜브 채널이 연결되지 않았어요. 묶음 설정에서 연결해 주세요.'),
        h('button', {class: 'btn small', onclick: () => go('bundle')}, '묶음 설정으로'));
    }
    const out = h('div', {class: 'stack'});
    const at = h('input', {type: 'datetime-local', 'aria-label': '공개 시각', style: 'max-width:260px'});
    const load = async () => {
      try {
        const pv = await GET(`/api/projects/${this.pid}/preview?publish_at=${encodeURIComponent(at.value || '')}`);
        if (!at.value) at.value = pv.publish_at.slice(0, 16);
        clear(out,
          st.state === 'failed' && h('div', {class: 'errbox'}, h('b', null, '업로드가 멈췄어요. '), st.error || ''),
          h('p', null, h('b', null, pv.publish_text), '에 공개되도록 예약해요. 그때까지는 비공개로 올라가 있어요.'),
          h('div', {class: 'field'}, h('label', {class: 'f'}, '공개 시각 바꾸기'), at),
          h('h3', null, '유튜브에 올라갈 제목'), h('p', null, pv.title),
          h('h3', null, '설명'), h('p', {class: 'prose small', style: 'white-space:pre-wrap'}, pv.description),
          h('p', {class: 'small muted'}, '태그: ' + (pv.tags || []).join(', ')),
          (pv.paid || pv.synthetic) && h('p', {class: 'small'}, '유튜브 표시: ',
            pv.paid && h('span', {class: 'tag'}, '유료 프로모션 포함'), ' ', pv.synthetic && h('span', {class: 'tag'}, 'AI로 만든 콘텐츠')),
          S.connections.channel && h('p', {class: 'small'}, '올라갈 채널: ', h('b', null, S.connections.channel)),
          h('div', {class: 'actions'}, h('button', {class: 'btn primary', onclick: async () => {
            const ok = await confirmBox('유튜브에 올릴까요?', `${S.connections.channel ? `**${S.connections.channel}** 채널에 ` : ''}지금 비공개로 올리고 **${pv.publish_text}**에 공개되도록 예약해요.\n올린 뒤에는 이 프로그램에서 되돌릴 수 없어요. 내리려면 유튜브 스튜디오에서 지워야 해요.`, '예약 업로드');
            if (ok) this.run('schedule', {publish_at: at.value});
          }}, '예약 업로드')));
      } catch (e) {
        clear(out, h('div', {class: 'errbox'}, e.message), h('div', {class: 'field'}, h('label', {class: 'f'}, '공개 시각'), at));
      }
    };
    at.addEventListener('change', load);
    load();
    return out;
  },
};

async function newCard() {
  let sug = {topics: []};
  let dir = null;
  try { sug = await GET('/api/suggestions'); dir = await GET('/api/direction'); } catch (e) { /* 없어도 됨 */ }
  const pillars = ((dir && dir.body.pillars) || []).map(x => x.name).filter(Boolean);
  modal(close => {
    const title = h('input', {type: 'text', id: 'nc-title', placeholder: '예: 착불이라더니 받는 쪽이 모른다고 할 때'});
    const pillar = h('input', {type: 'text', id: 'nc-pillar', list: 'nc-pillars', placeholder: '예: 미수금'});
    const format = h('select', {id: 'nc-format'}, Object.entries(META.formats).map(([k, v]) => h('option', {value: k}, v)));
    const kind = h('select', {id: 'nc-kind'},
      h('option', {value: '자체'}, '자체: 현장 경험과 요령'), h('option', {value: '감수'}, '감수: 제도·절차(근거 확인 필요)'),
      h('option', {value: '전문가'}, '전문가: 전문가 확인이 꼭 필요'));
    const memo = h('textarea', {id: 'nc-memo', rows: 3, placeholder: '사무실에서 실제로 겪은 일을 말하듯 적어 주세요. 대본에 경험담으로 쓸 수 있어요. 이름과 상호는 빼 주세요.'});
    const fill = t => { title.value = t.title || ''; pillar.value = t.pillar || ''; if (META.formats[t.format]) format.value = t.format; if (t.kind) kind.value = t.kind; title.focus(); };
    const suggesting = S.jobs.some(j => j.kind === 'suggest' && live(j));
    return [
      h('h2', null, '새 영상 카드'),
      h('div', {class: 'field'}, h('label', {class: 'f', for: 'nc-title'}, '주제'), title),
      h('div', {class: 'row', style: 'margin-top:16px'},
        h('div', {style: 'flex:1;min-width:150px'}, h('label', {class: 'f', for: 'nc-pillar'}, '갈래'), pillar, h('datalist', {id: 'nc-pillars'}, pillars.map(x => h('option', {value: x})))),
        h('div', {style: 'flex:1;min-width:150px'}, h('label', {class: 'f', for: 'nc-format'}, '틀'), format)),
      h('div', {class: 'field'}, h('label', {class: 'f', for: 'nc-kind'}, '구분'), kind),
      h('div', {class: 'field'}, h('label', {class: 'f', for: 'nc-memo'}, '사연·메모 ', h('span', {class: 'hint'}, '안 적어도 돼요')), memo),
      h('div', {class: 'row end', style: 'margin-top:18px'},
        h('button', {class: 'btn', onclick: close}, '그만두기'),
        h('button', {class: 'btn primary', onclick: async () => {
          const p = await act(() => POST('/api/projects', {title: title.value, pillar: pillar.value, format: format.value, kind: kind.value, memo: memo.value}));
          if (p && p.id) { close(); go('board', p.id); }
        }}, '카드 만들기')),
      h('div', {style: 'border-top:2px solid var(--ink);margin-top:20px;padding-top:14px'},
        h('div', {class: 'row'}, h('b', {style: 'flex:1'}, '추천 주제'),
          h('button', {class: 'btn small', disabled: suggesting, onclick: async () => {
            const ok = await act(() => POST('/api/projects/suggest'), '방향과 보고서를 보고 주제를 고르고 있어요. 1분쯤 뒤에 이 창을 다시 열어 주세요.');
            if (ok) close();
          }}, suggesting ? '고르는 중이에요' : `추천 받기(${COST.suggest()})`)),
        (sug.topics || []).length > 0
          ? h('ul', {class: 'replist'}, sug.topics.map(t => h('li', null, h('button', {onclick: () => fill(t)},
            h('b', null, t.title), h('span', {class: 'small muted'}, `${META.formats[t.format] || ''}, ${t.pillar || ''}. ${t.why || ''}`)))))
          : h('p', {class: 'small muted', style: 'margin-top:6px'}, '아직 추천받은 주제가 없어요.'),
        sug.at && h('p', {class: 'small muted'}, when(sug.at) + '에 추천받았어요.')),
    ];
  });
}

/* ===== 5. 성적 ===== */
VIEWS.performance = {
  title: '성적',
  desc: '우리 채널 숫자를 보고 다음 조사와 회의에 써요.',
  mount(el) { this.el = el; this.rev = -1; },
  async update() {
    const busy = S.jobs.some(j => j.kind === 'performance' && live(j));
    if (S.rev === this.rev && busy === this.busy) return;
    this.rev = S.rev;
    this.busy = busy;
    const mine = latest(this, 'perf');
    let perf;
    try { perf = await GET('/api/performance'); } catch (e) { return; }
    if (!mine()) return;
    const ch = perf.data && perf.data.channel;
    const snaps = (perf.snapshots || []).slice(-12).reverse();
    const refresh = h('button', {class: 'btn primary', disabled: busy || !S.connections.youtube,
      onclick: () => act(() => POST('/api/performance/refresh'))}, busy ? '가져오는 중이에요' : '유튜브에서 숫자 가져오기');
    clear(this.el,
      h('div', {class: 'row', style: 'margin-bottom:16px'}, refresh,
        perf.data && h('span', {class: 'muted small'}, when(perf.data.at) + '에 가져온 숫자예요.'),
        !S.connections.youtube && h('span', {class: 'tag bad'}, '유튜브가 연결돼 있지 않아요')),
      !ch && h('div', {class: 'sheet'}, h('h2', null, '아직 가져온 숫자가 없어요'),
        h('p', {class: 'prose'}, '위 버튼을 누르면 구독자, 조회수, 영상별 숫자를 유튜브에서 가져와요. 사용료는 들지 않아요.')),
      ch && h('div', {class: 'sheet'},
        h('h2', null, ch.title),
        h('div', {class: 'meter', style: 'display:inline-flex'},
          h('div', null, h('small', null, '구독자'), h('b', null, ko(ch.subs))),
          h('div', null, h('small', null, '누적 조회'), h('b', null, ko(ch.views))),
          h('div', null, h('small', null, '영상'), h('b', null, ch.videos)),
          ch.last28 && h('div', null, h('small', null, '최근 28일 조회'), h('b', null, ko(ch.last28.views))),
          ch.last28 && h('div', null, h('small', null, '최근 28일 구독'), h('b', null, signed(ch.last28.subs_gained - ch.last28.subs_lost)))),
        ch.last28_error && h('p', {class: 'small muted'}, ch.last28_error)),
      ch && (ch.recent || []).length > 0 && h('div', {class: 'sheet'}, h('h2', null, '최근 영상'), videoTable(ch.recent)),
      snaps.length > 1 && h('div', {class: 'sheet'}, h('h2', null, '숫자가 변한 기록'), h('table', {class: 'tbl'},
        h('thead', null, h('tr', null, h('th', null, '날짜'), h('th', {class: 'num'}, '구독자'), h('th', {class: 'num'}, '누적 조회'), h('th', {class: 'num'}, '영상'))),
        h('tbody', null, snaps.map(s => h('tr', null, h('td', null, day(s.at)), h('td', {class: 'num'}, s.subs === null ? '비공개' : s.subs.toLocaleString('ko-KR')),
          h('td', {class: 'num'}, (s.views || 0).toLocaleString('ko-KR')), h('td', {class: 'num'}, s.videos)))))));
  },
};

/* ===== 설정 ===== */
VIEWS.settings = {
  title: '설정',
  desc: () => `${S.bundle.name} 묶음의 연결 상태, 목소리, 조사 범위를 봐요.`,
  mount(el) {
    this.conn = h('div', {class: 'sheet'});
    this.voice = h('div', {class: 'sheet stack'});
    this.scope = h('div', {class: 'sheet stack'});
    this.model = h('div', {class: 'sheet stack', hidden: true});
    this.misc = h('div', {class: 'sheet stack'});
    el.append(this.conn, this.model, this.voice, this.scope, this.misc);
    this.paintVoice();
    this.paintScope();
    this.paintMisc();
  },
  update() {
    const c = S.connections;
    if (changed(this.conn, 'c', c)) {
      const line = (ok, name, text) => h('li', null, h('i', {class: 'lamp ' + (ok ? 'go' : 'bad')}), h('b', null, name), h('span', null, text));
      clear(this.conn, h('h2', null, '연결 상태'),
        h('ul', {class: 'checks'},
          line(c.claude, 'Claude 키', c.claude ? '들어 있어요. 조사·회의·대본에 써요. 모든 묶음이 같이 써요.' : '없어요. firstcall 폴더의 connect.bat 을 실행해서 넣어 주세요.'),
          line(c.youtube, '유튜브', c.youtube ? `연결돼 있어요${c.channel ? '(' + c.channel + ' 채널)' : ''}.`
            : (S.bundle.first ? '연결되지 않았어요. connect.bat 을 실행하거나 묶음 설정에서 연결해 주세요.' : '연결되지 않았어요. 묶음 설정에서 이 묶음의 채널을 연결해 주세요.')),
          S.bundle.first ? line(c.drive, '구글 시트·드라이브', c.drive ? '연결돼 있어요.' : '연결되지 않았어요. 스튜디오만 쓸 때는 없어도 돼요.')
            : line(true, '구글 시트·드라이브', '이 묶음은 쓰지 않아요(스튜디오에서 직접 승인해요).'),
          line(c.voice.ok, '목소리', (c.voice.ok ? '지금 쓰는 목소리: ' : '고른 목소리: ') + (VOICE_NAME[c.voice.provider] || c.voice.provider) + (c.voice.ok ? '' : '. 아직 쓸 수 없어요. 아래에서 확인해 주세요.'))),
        h('p', {class: 'small muted'}, '열쇠(키)와 비밀번호는 이 PC에만 저장되고 화면에는 다시 나오지 않아요.'));
    }
    const canPick = !!(S.think_models && S.settings.think_model);      // 옛 판(0.2.0)을 켜 둔 채면 숨긴다
    this.model.hidden = !canPick;
    if (canPick && changed(this.model, 'm', [S.settings.think_model, S.think_models])) this.paintModel();
    const testing = S.jobs.some(j => j.kind === 'voicetest' && live(j));
    if (this.testBtn) this.testBtn.disabled = testing;
    if (this.testing && !testing) this.loadTest();
    this.testing = testing;
  },
  paintModel() {
    const pick = h('select', {id: 'm-think', style: 'max-width:280px'},
      S.think_models.map(m => h('option', {value: m.id, selected: m.id === S.settings.think_model}, m.name)));
    clear(this.model, h('h2', null, '보고서와 회의에 쓰는 모델'),
      h('p', {class: 'prose small'}, '보고서 쓰기, 회의 답변, 방향서 초안 정리, 주제 추천에 써요. Opus 5.5가 더 깊이 따져 보고, 단가는 Sonnet 5.5의 2배예요. 자료 검색과 영상 대본·검수는 늘 Sonnet 5.5로 해요.'),
      h('div', {class: 'field'}, h('label', {class: 'f', for: 'm-think'}, '쓸 모델'), pick),
      h('p', {class: 'small muted'}, `지금 고른 모델로는 시장 조사 한 번에 ${COST.research()}, 회의에서 말 한 번에 ${COST.say()} 들어요. 고른 모델로 답을 받지 못하면 Sonnet 5.5가 대신 답하고, 그 사실을 화면에 알려요.`),
      h('div', {class: 'row'}, h('button', {class: 'btn primary', onclick: () =>
        act(() => POST('/api/settings', {think_model: pick.value}), '모델을 바꿨어요.')}, '모델 저장')));
  },
  paintVoice() {
    const v = S.connections.voice;
    const provider = h('select', {id: 'v-provider'}, ['windows', 'typecast', 'elevenlabs', 'silent']
      .filter(k => k !== 'windows' || v.windows || v.provider === 'windows')
      .map(k => h('option', {value: k, selected: v.provider === k}, VOICE_NAME[k])));
    const tid = h('input', {type: 'text', id: 'v-tid', value: v.typecast_voice_id || '', placeholder: 'tc_ 로 시작해요'});
    const tkey = h('input', {type: 'password', id: 'v-tkey', autocomplete: 'off', placeholder: v.has_typecast_key ? '저장돼 있어요. 바꿀 때만 넣어 주세요.' : '타입캐스트에서 받은 API 키'});
    const eid = h('input', {type: 'text', id: 'v-eid', value: v.elevenlabs_voice_id || ''});
    const ekey = h('input', {type: 'password', id: 'v-ekey', autocomplete: 'off', placeholder: v.has_elevenlabs_key ? '저장돼 있어요. 바꿀 때만 넣어 주세요.' : '일레븐랩스에서 받은 API 키'});
    this.audio = h('div');
    this.testBtn = h('button', {class: 'btn', onclick: () => act(() => POST('/api/voice/test', {}), '시험 목소리를 만들고 있어요.')}, '시험 문장 들어 보기');
    clear(this.voice, h('h2', null, '목소리'),
      h('p', {class: 'prose small'}, '대표님 목소리를 쓰려면 타입캐스트(또는 일레븐랩스)에 가입해서 목소리를 복제한 뒤, 받은 목소리 ID와 API 키를 여기에 넣어요. 키는 대표님이 직접 붙여 넣어 주세요.'),
      h('p', {class: 'prose small'}, h('b', null, `${S.bundle.name} 묶음의 목소리예요. `), '쓸 목소리와 목소리 ID는 묶음마다 따로 저장되고, API 키는 모든 묶음이 같이 써요.'),
      h('div', {class: 'field'}, h('label', {class: 'f', for: 'v-provider'}, '쓸 목소리'), provider),
      h('div', {class: 'row'},
        h('div', {style: 'flex:1;min-width:220px'}, h('label', {class: 'f', for: 'v-tid'}, '타입캐스트 목소리 ID'), tid),
        h('div', {style: 'flex:1;min-width:220px'}, h('label', {class: 'f', for: 'v-tkey'}, '타입캐스트 API 키'), tkey)),
      h('div', {class: 'row'},
        h('div', {style: 'flex:1;min-width:220px'}, h('label', {class: 'f', for: 'v-eid'}, '일레븐랩스 목소리 ID'), eid),
        h('div', {style: 'flex:1;min-width:220px'}, h('label', {class: 'f', for: 'v-ekey'}, '일레븐랩스 API 키'), ekey)),
      h('div', {class: 'row'},
        h('button', {class: 'btn primary', onclick: async () => {
          const ok = await act(() => POST('/api/voice', {provider: provider.value, typecast_voice_id: tid.value, elevenlabs_voice_id: eid.value,
            typecast_key: tkey.value, elevenlabs_key: ekey.value}), '목소리 설정을 저장했어요.');
          if (ok) { tkey.value = ''; ekey.value = ''; }
        }}, '목소리 설정 저장'), this.testBtn),
      this.audio);
    this.loadTest();
  },
  async loadTest() {
    try {
      const t = await GET('/api/voice/test');
      clear(this.audio, t.exists && [h('p', {class: 'small muted'}, `${when(t.at)}에 만든 시험 목소리(${VOICE_NAME[t.provider] || t.provider || ''})`),
        h('audio', {controls: true, src: fileUrl('_test', 'voice_test.wav', t.at || '')})]);
    } catch (e) { /* 없어도 됨 */ }
  },
  paintScope() {
    const s = S.settings;
    const kw = h('textarea', {id: 's-kw', rows: Math.max(6, (s.keywords || []).length + 1)}, (s.keywords || []).join('\n'));
    const ch = h('textarea', {id: 's-ch', rows: Math.max(6, (s.channels || []).length + 1)}, (s.channels || []).join('\n'));
    const days = h('input', {type: 'number', id: 's-days', min: 7, max: 365, value: s.research_days, style: 'max-width:140px'});
    const rate = h('input', {type: 'number', id: 's-rate', min: 500, max: 5000, value: s.usd_krw, style: 'max-width:140px'});
    clear(this.scope, h('h2', null, '시장 조사 범위'),
      h('div', {class: 'row', style: 'align-items:flex-start'},
        h('div', {style: 'flex:1;min-width:240px'}, h('label', {class: 'f', for: 's-kw'}, '유튜브 검색어 ', h('span', {class: 'hint'}, '한 줄에 하나씩, 30개까지')), kw),
        h('div', {style: 'flex:1;min-width:240px'}, h('label', {class: 'f', for: 's-ch'}, '지켜볼 채널 ', h('span', {class: 'hint'}, '@이름이나 채널 주소')), ch)),
      h('div', {class: 'row'},
        h('div', null, h('label', {class: 'f', for: 's-days'}, '최근 며칠을 볼까요'), days),
        h('div', null, h('label', {class: 'f', for: 's-rate'}, '1달러를 몇 원으로 계산할까요'), rate)),
      h('div', {class: 'row'}, h('button', {class: 'btn primary', onclick: () =>
        act(() => POST('/api/settings', {keywords: kw.value, channels: ch.value, research_days: days.value, usd_krw: rate.value}), '조사 범위를 저장했어요.')}, '조사 범위 저장')));
  },
  paintMisc() {
    const open = (which, label) => h('button', {class: 'btn', onclick: () => act(() => POST('/api/open', {which}))}, label);
    clear(this.misc, h('h2', null, '폴더와 바로가기'),
      h('div', {class: 'row'}, open('output', '만든 영상 폴더'), open('footage', '배경 영상 폴더'), open('bgm', '배경 음악 폴더'), open('logs', '기록 폴더'),
        !S.bundle.first && open('bundle', '이 묶음 폴더'), open('root', '프로그램 폴더')),
      h('div', {class: 'row'},
        h('button', {class: 'btn', onclick: async () => { const r = await act(() => POST('/api/shortcut')); if (r && r.text) toast(r.text, 'ok'); }}, '바탕 화면에 바로가기 만들기'),
        h('span', {class: 'small muted'}, "'채널 스튜디오' 바로가기가 생겨요. 바로가기로 열면 검은 창이 뜨지 않아요. 예전 '첫콜막콜 스튜디오' 바로가기도 같은 프로그램을 열어요.")));
  },
};

// ---------------------------------------------------------------- 법 검수에 걸린 표현
function lawBox(hits, onFix, label) {
  hits = hits || [];
  if (!hits.length) return null;
  const hard = hits.filter(x => x.level === 'block'), soft = hits.filter(x => x.level !== 'block');
  const rows = list => {
    const rules = [];
    for (const x of list) {
      let r = rules.find(g => g.rule === x.rule);
      if (!r) rules.push(r = {rule: x.rule, name: x.name, fix: x.fix, level: x.level, words: []});
      let w = r.words.find(v => v.word === x.word);
      if (!w) r.words.push(w = {word: x.word, places: [], excerpt: x.excerpt});
      if (!w.places.includes(x.where)) w.places.push(x.where);
    }
    return h('ul', {class: 'hits'}, rules.map(r => h('li', null,
      h('div', null, h('span', {class: 'tag ' + (r.level === 'block' ? 'bad' : 'lane')}, r.name), h('span', {class: 'small'}, ' ' + r.fix)),
      h('ul', null, r.words.map(w => h('li', null, h('b', null, `'${w.word}'`), ' ' + w.places.join(', '),
        w.places.length === 1 && h('span', {class: 'muted'}, ` (${w.excerpt})`)))))));
  };
  return h('div', {class: (hard.length ? 'errbox' : 'notebox') + ' stack'},
    h('div', {class: 'row'},
      h('b', {style: 'flex:1'}, hard.length ? `법 검수에 걸린 표현이 ${hard.length}곳 있어요. 고치기 전에는 넘어갈 수 없어요.`
        : `확인이 필요한 표현이 ${soft.length}곳 있어요. 근거나 회사 승인 문구를 확인한 뒤 확인 표시를 하면 넘어가요.`),
      hard.length > 0 && onFix && h('button', {class: 'btn small', onclick: onFix}, label || '걸린 표현을 빼고 다시 쓰기')),
    hard.length > 0 && [rows(hard), h('p', {class: 'small'}, [...new Set(hard.map(x => x.why))].join(' '))],
    soft.length > 0 && [hard.length > 0 && h('b', null, '확인이 필요한 표현'), rows(soft)]);
}
function lawRequest(hits) {
  return (hits || []).filter(x => x.level === 'block')
    .map(x => `${x.where}의 '${x.word}'(${x.name})을 빼 줘. ${x.fix}`).join('\n').slice(0, 900);
}

// ---------------------------------------------------------------- 다른 곳에도 올리기(카드의 예약 단계 아래)
function sharePanel(view) {
  const p = view.p, info = p.share_info || {platforms: []};
  if (!info.platforms.length) return null;
  const box = h('div', {class: 'sharebox stack'}, h('h2', null, '다른 곳에도 올리기'));
  if (!info.ready) {
    box.append(notebox("검수 단계를 통과하면 여기서 " + info.platforms.map(x => x.name).join('·') + "에 올릴 글을 만들 수 있어요."));
    return box;
  }
  const job = S.jobs.find(j => j.ref === p.id && live(j));
  const any = info.platforms.some(x => x.has);
  const names = info.platforms.map(x => x.name).join(', ');
  box.append(h('div', {class: 'row'},
    h('p', {class: 'prose', style: 'flex:1'}, any ? `${when(info.at)}에 준비한 글이에요. 글을 고치면 법 검수를 다시 해요.`
      : `이 영상을 알리는 글을 Claude가 써요(${names}). 1분쯤 걸리고 100~250원쯤 들어요.`),
    h('button', {class: 'btn ' + (any ? '' : 'primary'), disabled: !!job, onclick: async () => {
      if (any && !(await confirmBox('글을 다시 만들까요?', '아직 올리지 않은 곳의 글을 새로 써요. 직접 고친 내용은 사라져요.', '다시 만들기', true))) return;
      act(() => POST(`/api/projects/${p.id}/share`, {}));
    }}, job && job.kind === 'share' ? '글을 쓰는 중이에요' : (any ? '글 다시 만들기' : '올릴 글 만들기'))));
  if (info.comment) {
    box.append(h('details', {class: 'pin'}, h('summary', null, '고정 댓글로 달 문구'),
      h('p', {class: 'small muted'}, '유튜브와 인스타그램에 올린 뒤 이 문구를 댓글로 달고 고정해 주세요(고정은 프로그램이 할 수 없어요).'),
      h('pre', {class: 'notes final'}, info.comment),
      h('button', {class: 'btn small', onclick: () => copyText(info.comment, '고정 댓글 문구를 복사했어요.')}, '문구 복사')));
  }
  for (const it of info.platforms) box.append(shareCard(view, it, job));
  return box;
}

function shareCard(view, it, job) {
  const pid = view.p.id, post = it.post || {}, posted = post.state === 'posted';
  const card = h('div', {class: 'sharecard stack' + (posted ? ' done' : (it.blocked ? ' blocked' : ''))});
  const refresh = ok => { if (ok) view.rev = -1; };
  card.append(h('div', {class: 'row'},
    h('h3', {style: 'flex:1;margin:0'}, it.name, it.username ? h('span', {class: 'muted small'}, `  @${it.username}`) : (it.account && h('span', {class: 'muted small'}, '  ' + it.account))),
    posted ? h('span', {class: 'tag go'}, post.by === 'program' ? '프로그램이 올렸어요' : '직접 올렸어요')
      : it.blocked ? h('span', {class: 'tag bad'}, '법 검수에 걸렸어요')
        : it.has ? h('span', {class: 'tag lane'}, '올리기 대기') : h('span', {class: 'tag'}, '글 없음')));
  if (!it.has) {
    card.append(h('p', {class: 'small muted'}, "위의 '올릴 글 만들기'를 누르면 여기에 글이 생겨요."));
    return card;
  }
  const isBlog = it.key === 'blog';
  const whole = isBlog ? `${it.final.title}\n\n${it.final.text}\n\n태그: ${it.final.tags}` : it.final.text;
  if (posted) {
    add(card, [
      h('p', null, `${when(post.at)}에 올렸어요. `, post.url && link(post.url, '올린 글 보기')),
      (post.notes || []).map(n => h('p', {class: 'small'}, h('span', {class: 'tag lane'}, '직접 해 주세요'), ' ' + n)),
      h('details', null, h('summary', null, '올린 글 보기'), h('pre', {class: 'notes final'}, whole)),
      post.by !== 'program' && h('div', {class: 'row'}, h('button', {class: 'btn small plain', onclick: () =>
        act(() => POST(`/api/projects/${pid}/share/mark`, {platform: it.key, posted: false})).then(refresh)}, "'올렸어요' 표시 지우기"))]);
    return card;
  }
  // 고칠 수 있는 글
  const t = it.texts, f = {};
  if (isBlog) {
    f.title = h('input', {type: 'text', value: t.title || '', 'aria-label': '블로그 제목'});
    f.body = h('textarea', {rows: 12, 'aria-label': '블로그 본문'}, t.body || '');
    f.tags = h('input', {type: 'text', value: (t.tags || []).join(', '), 'aria-label': '블로그 태그'});
    add(card, [h('div', {class: 'field'}, h('label', {class: 'f'}, '제목'), f.title),
      h('div', {class: 'field'}, h('label', {class: 'f'}, '본문'), f.body),
      h('div', {class: 'field'}, h('label', {class: 'f'}, '태그 ', h('span', {class: 'hint'}, '쉼표로 나눠요')), f.tags)]);
  } else {
    f.caption = h('textarea', {rows: 5, 'aria-label': it.name + ' 글'}, t.caption || '');
    f.hashtags = h('input', {type: 'text', value: (t.hashtags || []).join(' '), 'aria-label': it.name + ' 해시태그'});
    add(card, [h('div', {class: 'field'}, h('label', {class: 'f'}, '글'), f.caption),
      h('div', {class: 'field'}, h('label', {class: 'f'}, '해시태그'), f.hashtags)]);
  }
  const now = () => isBlog ? {title: f.title.value, body: f.body.value, tags: f.tags.value} : {caption: f.caption.value, hashtags: f.hashtags.value};
  const first = JSON.stringify(now());
  // 적다 만 글은 화면이 다시 그려져도 남겨 둬요(다른 작업이 끝나면서 화면이 바뀔 때 사라지지 않게)
  view.drafts = view.drafts || {};
  const draft = view.drafts[it.key];
  if (draft && draft.base === first) for (const [k, el] of Object.entries(f)) el.value = draft.value[k];
  else delete view.drafts[it.key];
  for (const el of Object.values(f)) el.addEventListener('input', () => { view.drafts[it.key] = {base: first, value: now()}; });
  const saved = () => {
    if (JSON.stringify(now()) === first) return true;
    toast("글을 고쳤어요. 먼저 '글 저장'을 눌러 법 검수를 다시 받아 주세요.", 'error');
    return false;
  };
  const save = () => act(() => POST(`/api/projects/${pid}/share/save`, {texts: {[it.key]: now()}}), '글을 저장하고 법 검수를 다시 했어요.')
    .then(ok => { if (ok) delete view.drafts[it.key]; refresh(ok); });
  const copy = (text, what) => h('button', {class: 'btn small', disabled: it.blocked, onclick: () => saved() && copyText(text, what + ' 복사했어요.')}, what + ' 복사');
  const url = h('input', {type: 'text', placeholder: '올린 글 주소(몰라도 돼요)', 'aria-label': '올린 글 주소'});
  const mark = h('button', {class: 'btn small', disabled: it.blocked || !S.permission.upload, onclick: async () => {
    if (!saved()) return;
    if (!(await confirmBox(`${it.name}에 직접 올리셨어요?`, '올렸다고 적어 두면 이 글은 더 고칠 수 없어요.', '올렸어요'))) return;
    act(() => POST(`/api/projects/${pid}/share/mark`, {platform: it.key, url: url.value.trim()}), '올렸다고 적어 뒀어요.').then(refresh);
  }}, '직접 올렸어요');
  add(card, [
    post.state === 'failed' && h('div', {class: 'errbox'}, h('b', null, '올리다가 멈췄어요. '), post.error || ''),
    lawBox(it.hits),
    h('details', null, h('summary', null, '올라갈 모습 보기(표시 문구 포함)'), h('pre', {class: 'notes final'}, whole)),
    h('div', {class: 'row'}, h('button', {class: 'btn small', onclick: save}, '글 저장'),
      isBlog ? [copy(it.final.title, '제목'), copy(it.final.text, '본문'), copy(it.final.tags, '태그'),
        h('button', {class: 'btn small plain', onclick: () => act(() => POST('/api/open', {which: 'blog:' + pid}))}, '장면 그림 폴더 열기')]
        : [copy(it.final.text, '글'), h('button', {class: 'btn small plain', onclick: () => act(() => POST('/api/open', {which: 'project:' + pid}))}, '영상 폴더 열기')]),
    !S.permission.upload && notebox('업로드 권한이 꺼져 있어서 올리기와 기록은 잠겨 있어요. 글을 고치고 복사하는 건 할 수 있어요.')]);
  const actions = h('div', {class: 'actions'});
  if (it.key === 'instagram' && it.linked) {
    actions.append(h('button', {class: 'btn primary', disabled: it.blocked || !S.permission.upload || !!job, onclick: async () => {
      if (!saved()) return;
      const ok = await confirmBox('인스타그램에 올릴까요?', `**@${it.username}** 계정에 릴스로 바로 공개돼요.\n올린 뒤에는 이 프로그램에서 되돌릴 수 없어요. 내리려면 인스타그램 앱에서 지워야 해요.`, '릴스로 올리기');
      if (ok) act(() => POST(`/api/projects/${pid}/share/publish`, {platform: 'instagram'}));
    }}, job && job.kind === 'post' ? '올리는 중이에요' : '릴스로 올리기'));
  } else if (it.key === 'instagram') {
    actions.append(h('p', {class: 'small muted', style: 'flex:1;min-width:240px'}, '인스타그램을 연결하면 프로그램이 릴스로 올려요. 연결 전에는 글을 복사해서 앱에서 직접 올려 주세요.'),
      h('button', {class: 'btn small plain', onclick: () => go('bundle')}, '묶음 설정에서 연결'));
  } else {
    actions.append(h('p', {class: 'small muted', style: 'flex:1;min-width:240px'}, it.key === 'tiktok'
      ? '틱톡은 앱에서 직접 올려요. 영상 폴더의 mp4 파일을 휴대폰으로 옮기고, 글을 복사해 붙여 주세요.'
      : '네이버 블로그는 직접 발행해요. 제목·본문·태그를 복사해 붙이고, 장면 그림 폴더의 사진을 넣어 주세요.'));
  }
  actions.append(h('div', {class: 'markrow'}, url, mark));
  card.append(actions);
  return card;
}

/* ===== 묶음 고르기 ===== */
VIEWS.home = {
  title: '채널 스튜디오',
  desc: '채널 묶음을 골라 들어가요. 묶음마다 계정, 목소리, 규칙, 자료가 따로라서 서로 섞이지 않아요.',
  mount(el) { this.el = el; this.at = 0; this.data = null; this.sig = ''; },
  async update() {
    const sig = JSON.stringify(S.bundles);
    if (this.data && sig === this.sig && Date.now() - this.at < 6000) return;
    this.sig = sig;
    this.at = Date.now();
    const mine = latest(this, 'home');
    let data;
    try { data = await GET('/api/bundles'); } catch (e) { return; }
    if (!mine()) return;
    this.data = data;
    if (changed(this.el, 'home', this.data)) this.paint();
  },
  paint() {
    const d = this.data;
    const card = b => {
      const t = b.theme || {}, here = b.id === BUNDLE;
      const on = b.platforms.filter(x => x.on);
      const state = !b.confirmed ? '방향을 정하는 중' : !b.produce ? '방향 확정, 제작 권한 꺼짐' : (b.upload ? '제작과 업로드 켜짐' : '제작만 켜짐');
      return h('article', {class: 'bcard' + (here ? ' here' : ''),
        style: `--bg:${t.background};--bg2:${t.background2};--ac:${t.accent};--tx:${t.text};--mu:${t.muted}`},
        h('div', {class: 'sign'}, h('b', null, b.name), h('span', null, b.tagline || b.template_name), h('i', {class: 'bar'})),
        h('div', {class: 'body'},
          h('div', {class: 'row'}, h('span', {class: 'tag'}, b.template_name), b.auto && h('span', {class: 'tag go'}, '자동 제작 켜짐'),
            b.busy && h('span', {class: 'tag lane'}, '작업 중'),
            b.waiting > 0 && h('span', {class: 'tag lane'}, `확인 대기 ${b.waiting}개`)),
          h('ul', {class: 'plats'}, on.map(x => h('li', null, h('i', {class: 'lamp ' + (x.linked ? 'go' : (x.key === 'youtube' || x.key === 'instagram' ? 'ready' : ''))}),
            h('b', null, x.name), h('span', {class: 'muted'}, x.linked ? x.label
              : x.key === 'youtube' ? '연결 전' : x.key === 'instagram' ? (x.label ? x.label + ' (직접 올리기)' : '직접 올리기(연결 전)') : (x.label || '직접 올리기'))))),
          h('div', {class: 'counts'},
            h('div', null, h('b', null, b.making), '만드는 중'), h('div', null, h('b', null, b.done), '마친 영상'),
            h('div', null, h('b', null, won(b.cost.month_krw)), '이번 달 쓴 돈')),
          h('p', {class: 'small muted'}, state + '. ' + b.next),
          h('div', {class: 'foot'},
            h('button', {class: 'btn ' + (here ? '' : 'primary'), onclick: () => enterBundle(b.id)}, here ? '이 묶음 계속하기' : '이 묶음으로 들어가기'),
            here && h('span', {class: 'small muted'}, '지금 여기예요'))));
    };
    clear(this.el,
      h('div', {class: 'row', style: 'margin-bottom:18px'},
        h('p', {style: 'flex:1;min-width:0'}, `묶음 ${d.bundles.length}개. 조사, 회의, 대본, 법 검수, 편집, 승인, 올리기는 같은 순서로 하고 계정과 자료는 묶음마다 따로 둬요.`),
        h('div', {class: 'meter', title: '모든 묶음에서 쓴 Claude 사용료 합계예요.'},
          h('div', null, h('small', null, '오늘 쓴 돈(전체)'), h('b', null, won(d.total.today_krw))),
          h('div', null, h('small', null, '이번 달(전체)'), h('b', null, won(d.total.month_krw))))),
      h('div', {class: 'bcards'}, d.bundles.map(card),
        d.bundles.length < d.max && h('button', {class: 'bcard new', onclick: () => newBundle(d)},
          h('b', null, '새 묶음 만들기'), h('span', {class: 'muted'}, '다른 채널을 따로 관리해요. 폴더와 설정만 생기고, 계정 연결과 영상 제작은 들어가서 직접 해요.'))));
  },
};

function newBundle(d) {
  modal(close => {
    let template = d.templates[0].id;
    const name = h('input', {type: 'text', id: 'nb-name', maxlength: 20, placeholder: '예: ' + (d.templates[0].suggest || '채널 이름')});
    const picks = h('div', {class: 'options', role: 'radiogroup', 'aria-label': '묶음의 틀'});
    const kind = h('input', {type: 'text', id: 'nb-kind', maxlength: 30, placeholder: '예: 캠핑 채널, 육아 정보 채널'});   // 0.6.0 직접 입력
    const kindField = h('div', {class: 'field'}, h('label', {class: 'f', for: 'nb-kind'}, '어떤 채널인지 직접 적기'), kind);
    const paint = () => {
      clear(picks, d.templates.map(t => h('button', {class: 'option pick', role: 'radio', 'aria-checked': String(t.id === template),
        onclick: () => { template = t.id; name.placeholder = '예: ' + (t.suggest || '채널 이름'); paint(); }},
        h('b', null, t.name), h('span', {class: 'small muted'}, t.blurb))));
      kindField.style.display = template === 'custom' ? '' : 'none';
    };
    paint();
    return [h('h2', null, '새 묶음 만들기'),
      h('p', {class: 'small muted'}, '묶음은 채널 하나(유튜브·인스타·틱톡·블로그 계정 한 벌)예요. 지금 있는 묶음의 자료는 바뀌지 않아요.'),
      h('div', {class: 'field'}, h('label', {class: 'f', for: 'nb-name'}, '채널 이름 ', h('span', {class: 'hint'}, '20자까지. 나중에 바꿀 수 있어요')), name),
      h('div', {class: 'field'}, h('label', {class: 'f'}, '어떤 채널인가요'), picks), kindField,
      h('p', {class: 'small muted', style: 'margin-top:12px'}, "'판매원 채널'은 판매원·광고·AI 음성 표시가 자동으로 들어가고, 건강식품 광고 규칙(질병·살 빠짐·수입 약속 금지)으로 법 검수를 해요."),
      h('div', {class: 'row end', style: 'margin-top:20px'},
        h('button', {class: 'btn', onclick: close}, '그만두기'),
        h('button', {class: 'btn primary', onclick: async () => {
          let made;
          try { made = await POST('/api/bundles', {name: name.value, template, ...(template === 'custom' ? {kind: kind.value} : {})}); } catch (e) { return toast(e.message, 'error'); }
          close();
          try { await POST('/api/bundles/select', {id: made.id}); } catch (e) { /* 아래에서 다시 고르면 돼요 */ }
          stopped = true;
          location.hash = '#/bundle';
          location.reload();
        }}, '묶음 만들기'))];
  });
}

/* ===== 묶음 설정 ===== */
const PLATFORM_HELP = {
  youtube: '프로그램이 예약 업로드하고 조회·구독 숫자를 가져와요.',
  instagram: '연결하면 프로그램이 릴스로 올려요. 연결 전에는 글과 영상을 준비해 드리고 직접 올려요.',
  facebook: '인스타그램과 이어 둔 페이스북 페이지예요. 프로그램이 페이스북에 따로 올리지는 않고, 어느 페이지인지 적어 두는 칸이에요.',
  tiktok: '프로그램이 글과 영상을 준비하고, 올리기는 틱톡 앱에서 직접 해요.',
  blog: '프로그램이 제목·본문·태그·장면 그림을 준비하고, 발행은 직접 해요.',
};
VIEWS.bundle = {
  title: '묶음 설정',
  desc: () => `${S.bundle.name} 묶음의 채널 정보, 올리는 일정, 올리는 곳과 계정, 표시 문구, 법 검수 규칙이에요.`,
  mount(el) {
    // 채널 정보와 올리는 일정은 한 장 안에서 따로 그려요(한쪽을 저장해도 다른 쪽에 적던 글이 지워지지 않게)
    this.info = h('div', {class: 'stack'});
    this.sched = h('div', {class: 'stack', style: 'border-top:1px solid var(--rule);padding-top:16px;margin-top:20px'});
    this.basic = h('div', {class: 'sheet'}, this.info, this.sched);
    this.plat = h('div', {class: 'sheet'});
    this.disc = h('div', {class: 'sheet stack'});
    this.rules = h('div', {class: 'sheet stack'});
    this.misc = h('div', {class: 'sheet stack'});
    this.choices = [];
    // 자동 제작(0.3.4): 켜고 끄기와 지금 상황, 목소리 고르기. 첫 묶음은 예약 작업이 따로 만들어서 없어요
    this.autoTop = h('div', {class: 'stack'});
    this.voiceEl = h('div', {class: 'stack', style: 'border-top:1px solid var(--rule);padding-top:16px;margin-top:20px'});
    this.autoEl = h('div', {class: 'sheet', id: 'auto'}, this.autoTop, this.voiceEl);
    this.samples = null;
    add(el, [!S.bundle.first && this.autoEl, this.basic, this.plat, this.disc, this.rules, this.misc]);
    if (!S.bundle.first) this.loadSamples();
    this.paintBasic();
    this.paintSched();
    this.paintDisc();
    this.paintRules();
    this.paintMisc();
    this.loadChoices();
  },
  update() {
    if (!S.bundle.first) {
      const a = S.auto || {};
      const making = S.jobs.find(j => j.kind === 'voicesample' && live(j));
      if (changed(this.autoTop, 'a', [a.on, a.mode, a.text, a.keep, a.held, a.approval])) this.paintAuto();
      if (changed(this.voiceEl, 'v', [a.voice_ok, a.voice, making && [making.status, making.note], this.samples])) this.paintVoices(making);
      // 샘플 만들기가 끝나면 새 목록을 받아 와요(아주 빨리 끝나서 '만드는 중'을 못 본 경우도 놓치지 않게)
      const last = S.jobs.find(j => j.kind === 'voicesample');
      const sig = last ? last.id + ':' + last.status : '';
      if (this.sampleSig !== undefined && sig !== this.sampleSig && last && !live(last)) this.loadSamples();
      this.sampleSig = sig;
    }
    const linking = S.jobs.find(j => j.kind === 'link' && live(j));
    const c = S.connections;
    if (changed(this.plat, 'p', [S.settings.platforms, c.youtube, c.channel, c.instagram, c.client_secret, S.permission,
      linking && [linking.title, linking.note], this.choices])) this.paintPlat(linking);
    if (this.wasLinking && !linking) this.loadChoices();
    this.wasLinking = !!linking;
  },
  async loadChoices() {
    try { this.choices = (await GET('/api/connect/instagram/choices')).accounts || []; } catch (e) { this.choices = []; }
    this.update();
  },
  async loadSamples() {
    const mine = latest(this, 'samples');
    let d;
    try { d = await GET('/api/voice/samples'); } catch (e) { d = {items: [], errors: [e.message]}; }
    if (!mine()) return;
    this.samples = d;
    this.update();
  },
  paintAuto() {
    const a = S.auto || {};
    const keep = a.keep || 3;
    const toggle = h('button', {class: 'toggle', role: 'switch', 'aria-checked': String(!!a.on), 'aria-label': '자동 제작',
      onclick: async () => {
        if (!a.on && !(await confirmBox('자동 제작을 켤까요?',
          '스튜디오가 켜져 있는 동안 영상을 알아서 이어서 만들어요(기획 → 대본 → 목소리 → 편집 → 검수).\n'
          + "다 만든 영상은 검수 단계에서 멈추고, 대표님이 '검수 통과'와 '예약 업로드'를 눌러야 올라가요.\n"
          + `올리기 전 영상이 ${keep}개보다 적으면 확정한 방향에 맞는 새 주제를 골라 만들어요. 영상 한 편에 Claude 사용료가 800~1,500원쯤 들어요.`, '켜기'))) return;
        act(() => POST('/api/auto', {on: !a.on}), a.on ? '자동 제작을 껐어요. 하던 단계는 끝까지 해요.' : '자동 제작을 켰어요.');
      }});
    const goCard = x => h('button', {class: 'btn plain small', onclick: () => go('board', x.id)}, x.title);
    const box = {blocked: 'errbox', held: 'errbox', voice: 'notebox', approval: 'notebox'}[a.mode] || (a.on ? 'okbox' : 'notebox');
    clear(this.autoTop,
      h('div', {class: 'switch', style: 'padding-top:0'},
        h('div', {class: 'grow'}, h('h2', null, '자동 제작'),
          h('p', {class: 'prose small'}, "켜 두면 스튜디오가 켜져 있는 동안 영상을 알아서 이어서 만들어요: 기획 → 대본 → 목소리 → 편집 → 검수. 다 만든 영상은 검수 단계에서 멈추고, 대표님이 영상을 보고 '검수 통과'와 '예약 업로드'를 눌러야 올라가요."),
          h('p', {class: 'small muted'}, `법 검수에 걸리거나 멈춘 영상은 그 카드만 멈추고 알려 드려요. 올리기 전 영상은 ${keep}개까지 만들어 두고, 모자라면 확정한 방향에 맞는 새 주제를 골라 만들어요(새 주제는 한 시간에 한 번까지). 영상 한 편에 Claude 사용료가 800~1,500원쯤 들어요. 스튜디오를 끄면 멈추고, 다시 켜면 이어서 해요.`)),
        h('span', {class: 'tag ' + (a.on ? 'go' : '')}, a.on ? '켜져 있어요' : '꺼져 있어요'), toggle),
      a.text && h('div', {class: box}, a.text),
      (a.held || []).length > 0 && h('div', null, h('b', null, '멈춘 영상'),
        h('ul', {class: 'small'}, a.held.map(x => h('li', null, goCard(x), ' ', x.why)))),
      (a.approval || []).length > 0 && h('div', null, h('b', null, '승인을 기다리는 영상'),
        h('ul', {class: 'small'}, a.approval.map(x => h('li', null, goCard(x))))));
  },
  paintVoices(making) {
    const a = S.auto || {}, sm = this.samples || {items: [], errors: []};
    const items = making ? [] : (sm.items || []);          // 만드는 동안에는 지난 샘플을 숨겨요(파일을 새로 만들어요)
    clear(this.voiceEl,
      h('h3', null, '목소리 고르기'),
      a.voice_ok ? h('p', null, h('span', {class: 'tag go'}, '정했어요'), ' ', a.voice || '')
        : h('p', {class: 'small'}, h('span', {class: 'tag lane'}, '아직 안 골랐어요'), ' 고르기 전에는 자동 제작이 목소리 단계 앞에서 기다려요.'),
      h('p', {class: 'small muted'}, '이 PC에서 쓸 수 있는 목소리로 같은 문장을 읽은 샘플을 만들어요. 들어 보고 하나를 고르면 이 묶음의 목소리로 저장돼요. 첫콜막콜 목소리는 바뀌지 않아요.'),
      h('div', {class: 'row'},
        h('button', {class: 'btn', disabled: !!making, onclick: () => act(() => POST('/api/voice/samples'), '목소리 샘플을 만들고 있어요.')},
          making ? '샘플을 만드는 중이에요' : ((sm.items || []).length ? '샘플 다시 만들기' : '목소리 샘플 만들기')),
        h('button', {class: 'btn plain', onclick: async () => {
          if (await confirmBox('지금 목소리를 그대로 쓸까요?', '설정 화면에서 정해 둔 이 묶음의 목소리를 그대로 써요. 나중에 설정 화면에서 언제든 바꿀 수 있어요.', '그대로 쓰기'))
            act(() => POST('/api/voice/choose', {id: 'current'}), '지금 목소리로 정했어요.');
        }}, '지금 목소리 그대로 쓰기')),
      making && h('div', {class: 'runbox'}, h('i', {class: 'lamp run'}), ' ', making.note || '샘플을 만드는 중이에요'),
      items.length > 0 && [
        h('p', {class: 'small muted'}, `${when(sm.at)}에 만든 샘플이에요. 읽은 문장: ${sm.text || ''}`),
        h('ul', {class: 'samples'}, items.map(x => h('li', null,
          h('b', null, x.label, x.same_as_first && h('span', {class: 'tag lane', style: 'margin-left:8px'}, '첫콜막콜과 같은 목소리')),
          h('audio', {controls: true, preload: 'none', src: fileUrl('_test', x.file, sm.at || '')}),
          h('button', {class: 'btn small primary', onclick: () => act(() => POST('/api/voice/choose', {id: x.id}), '목소리를 정했어요.')}, '이 목소리로 정하기'))))],
      !making && (sm.errors || []).length > 0 && h('div', {class: 'notebox small'}, h('b', null, '만들지 못한 샘플'),
        h('ul', null, sm.errors.map(e => h('li', null, e)))));
  },
  paintBasic() {
    const b = S.bundle;
    const f = (id, label, value, hint, max) => {
      const input = h('input', {type: 'text', id: 'b-' + id, value: value || '', maxlength: max});
      return [input, h('div', {style: 'flex:1;min-width:240px'}, h('label', {class: 'f', for: 'b-' + id}, label + ' ', hint && h('span', {class: 'hint'}, hint)), input)];
    };
    const [name, nameEl] = f('name', '채널 이름', b.name, '영상 왼쪽 위에 로고처럼 보여요', 20);
    const [tag, tagEl] = f('tagline', '한 줄 소개', b.tagline, '채널 이름 아래에 작게 보여요', 40);
    const [host, hostEl] = f('host', '진행자 이름', b.host_name, '', 20);
    const [aud, audEl] = f('aud', '시청자', b.audience, '누구에게 말하는 채널인지', 120);
    const [cn, cnEl] = f('cn', '문의처 이름', b.open_chat_name, b.first ? '오픈채팅방 이름' : '예: 카카오톡 채널', 40);
    const [cu, cuEl] = f('cu', '문의처 주소', b.open_chat_url, '비워 두면 영상 끝 안내에서 빠져요', 200);
    clear(this.info, h('h2', null, '채널 정보'),
      h('p', {class: 'small muted'}, `틀: ${b.template_name}. 여기서 바꾼 내용은 다음에 만드는 대본과 영상부터 적용돼요.`),
      h('div', {class: 'row', style: 'align-items:flex-start'}, nameEl, tagEl),
      h('div', {class: 'row', style: 'align-items:flex-start'}, hostEl, audEl),
      h('div', {class: 'row', style: 'align-items:flex-start'}, cnEl, cuEl),
      h('div', {class: 'row'}, h('button', {class: 'btn primary', onclick: async () => {
        const ok = await act(() => POST('/api/bundle', {name: name.value, tagline: tag.value, host_name: host.value, audience: aud.value,
          open_chat_name: cn.value, open_chat_url: cu.value}), '채널 정보를 저장했어요.');
        if (ok) { await fresh(); this.paintBasic(); }
      }}, '채널 정보 저장')));
  },
  // 올리는 일정: 유튜브 예약에 쓰는 '며칠에 1개'와 공개 시각(이 묶음의 config.yaml 에 저장돼요)
  paintSched() {
    const b = S.bundle;
    const days = h('input', {type: 'number', id: 'b-days', min: 1, max: 30, step: 1, value: b.every_days || 2, style: 'max-width:110px'});
    const at = h('input', {type: 'time', id: 'b-time', value: b.publish_time || '19:00', style: 'max-width:160px'});
    const say = n => n === 1 ? '매일 1개' : n === 2 ? '이틀에 1개' : `${n}일에 1개`;
    clear(this.sched, h('h3', null, '올리는 일정'),
      h('p', {class: 'small muted'}, `지금은 ${say(b.every_days || 2)}, ${b.publish_time || '19:00'}에 공개하도록 예약해요. 유튜브 예약에 쓰고, 바꾸면 다음에 예약하는 영상부터 적용돼요.`),
      h('div', {class: 'row', style: 'align-items:flex-end'},
        h('div', null, h('label', {class: 'f', for: 'b-days'}, '며칠에 1개 ', h('span', {class: 'hint'}, '1이면 매일')), days),
        h('div', null, h('label', {class: 'f', for: 'b-time'}, '공개 시각'), at),
        h('button', {class: 'btn', onclick: async () => {
          const ok = await act(() => POST('/api/bundle', {every_days: days.value, publish_time: at.value}), '올리는 일정을 저장했어요.');
          if (ok) { await fresh(); this.paintSched(); }
        }}, '일정 저장')),
      h('p', {class: 'small muted'}, '영상 하나만 다른 시각에 올리고 싶으면 그 영상의 예약 단계에서 공개 시각을 바꾸면 돼요.'));
  },
  paintPlat(linking) {
    const c = S.connections, plats = S.settings.platforms || {};
    const setOn = (k, on) => act(() => POST('/api/settings', {platforms: {[k]: {on}}}), `${META.platforms.find(x => x.key === k).name}을(를) ${on ? '켰어요' : '껐어요'}.`);
    // 적던 계정 메모는 화면을 다시 그려도 남겨 둬요(저장하기 전에 연결 상태가 바뀌어도 사라지지 않게)
    const typed = {};
    for (const [k, el] of Object.entries(this.memos || {})) if (el.isConnected && el.value !== ((plats[k] || {}).account || '')) typed[k] = el.value;
    const memos = this.memos = {};
    const row = (k, status) => {
      const v = plats[k] || {}, name = META.platforms.find(x => x.key === k).name;
      memos[k] = h('input', {type: 'text', value: k in typed ? typed[k] : (v.account || ''), placeholder: k === 'blog' ? '블로그 주소' : k === 'facebook' ? '페이지 이름이나 주소(메모)' : '@아이디나 주소(메모)', 'aria-label': name + ' 계정 메모'});
      return h('div', {class: 'platrow' + (v.on ? '' : ' off')},
        h('div', null, h('h3', null, name),
          h('button', {class: 'toggle', role: 'switch', 'aria-checked': String(!!v.on), 'aria-label': name + ' 쓰기', onclick: () => setOn(k, !v.on)})),
        h('div', {class: 'stack'}, h('p', {class: 'small muted'}, PLATFORM_HELP[k]), v.on && status, v.on && k !== 'youtube' && memos[k]));
    };
    const busy = !!linking;
    // 유튜브
    const yt = h('div', {class: 'stack'});
    if (linking && linking.title === '유튜브 연결') yt.append(h('div', {class: 'runbox'}, h('i', {class: 'lamp run'}), ' ', linking.note || '브라우저에서 로그인을 기다리고 있어요'));
    else if (c.youtube) {
      add(yt, [h('p', null, h('i', {class: 'lamp go'}), ' 연결된 채널: ', h('b', null, c.channel || '(이름을 아직 확인하지 못했어요)')),
        h('div', {class: 'row'},
          h('button', {class: 'btn small', disabled: busy, onclick: () => this.connectYoutube(true)}, '다른 채널로 다시 연결'),
          !S.bundle.first && h('button', {class: 'btn small danger', disabled: busy, onclick: async () => {
            if (await confirmBox('유튜브 연결을 끊을까요?', '이 묶음의 로그인 열쇠를 지워요. 이미 올린 영상은 그대로예요. 다시 쓰려면 다시 연결하면 돼요.', '연결 끊기', true))
              act(() => POST('/api/disconnect/youtube'), '유튜브 연결을 끊었어요.');
          }}, '연결 끊기'))]);
    } else {
      add(yt, [h('p', null, h('i', {class: 'lamp bad'}), ' 아직 연결되지 않았어요.'),
        !c.client_secret && h('div', {class: 'errbox'}, "구글 연결 파일(secrets 폴더의 client_secret.json)이 없어요. '처음_읽어주세요.txt'의 구글 준비를 먼저 해 주세요."),
        h('div', {class: 'row'}, h('button', {class: 'btn primary', disabled: busy || !c.client_secret, onclick: () => this.connectYoutube(false)}, '유튜브 연결하기'),
          h('span', {class: 'small muted'}, '브라우저가 열려요. 이 묶음의 채널이 있는 구글 계정으로 대표님이 직접 로그인해 주세요.'))]);
    }
    // 인스타그램
    const ig = h('div', {class: 'stack'});
    const link = (plats.instagram || {}).link || {};
    if (linking && linking.title === '인스타그램 연결') ig.append(h('div', {class: 'runbox'}, h('i', {class: 'lamp run'}), ' ', linking.note || '계정을 확인하는 중이에요'));
    else if (c.instagram && link.username) {
      add(ig, [h('p', null, h('i', {class: 'lamp go'}), ' 연결된 계정: ', h('b', null, '@' + link.username), link.page ? ` (페이스북 페이지: ${link.page})` : ''),
        h('div', {class: 'row'}, h('button', {class: 'btn small danger', disabled: busy, onclick: async () => {
          if (await confirmBox('인스타그램 연결을 끊을까요?', '이 PC에 저장한 토큰을 지워요. 이미 올린 릴스는 그대로예요.', '연결 끊기', true))
            act(() => POST('/api/disconnect/instagram'), '인스타그램 연결을 끊었어요.');
        }}, '연결 끊기'))]);
    } else if (this.choices.length) {
      const pick = h('select', {'aria-label': '이 묶음에 쓸 인스타 계정', style: 'max-width:320px'}, this.choices.map(a => h('option', {value: a.ig_id}, `@${a.username} (${a.page})`)));
      add(ig, [h('p', null, '이 토큰으로 올릴 수 있는 계정이 여러 개예요. 이 묶음에 쓸 계정을 골라 주세요.'),
        h('div', {class: 'row'}, pick, h('button', {class: 'btn primary', onclick: async () => {
          const ok = await act(() => POST('/api/connect/instagram/choose', {ig_id: pick.value}), '인스타그램을 연결했어요.');
          if (ok) this.loadChoices();
        }}, '이 계정으로 연결'))]);
    } else {
      const token = h('input', {type: 'password', autocomplete: 'off', placeholder: '메타 개발자 화면에서 만든 액세스 토큰', 'aria-label': '인스타그램 액세스 토큰'});
      add(ig, [h('p', null, h('i', {class: 'lamp ready'}), ' 연결 전이에요. 글과 영상을 준비해 드리면 앱에서 직접 올릴 수 있어요.'),
        h('details', null, h('summary', null, '프로그램이 직접 올리게 하려면(준비 4가지)'),
          h('ol', {class: 'small'},
            h('li', null, '인스타 계정을 프로 계정(비즈니스나 크리에이터)으로 바꾸고, 페이스북 페이지와 이어요.'),
            h('li', null, '메타 개발자(developers.facebook.com)에서 앱을 만들고 Instagram 제품을 더해요.'),
            h('li', null, '권한 instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement, business_management 가 들어간 액세스 토큰을 만들어요(오래 쓰는 토큰은 60일쯤 가요). 페이지가 비즈니스 포트폴리오 안에 있으면 business_management 가 꼭 있어야 계정을 찾아요.'),
            h('li', null, '그 토큰을 아래 칸에 대표님이 직접 붙여 넣어요. 토큰은 이 PC에만 저장되고 화면에 다시 나오지 않아요.')),
          h('div', {class: 'row'}, h('div', {style: 'flex:1;min-width:260px'}, token),
            h('button', {class: 'btn', disabled: busy, onclick: async () => {
              const ok = await act(() => POST('/api/connect/instagram', {token: token.value}), '계정을 확인하고 있어요.');
              if (ok) token.value = '';
            }}, '연결 확인')),
          h('p', {class: 'small muted'}, '처음 올릴 때 실제 계정으로 같이 확인해요. 안 되면 까닭이 화면에 그대로 나와요.'))]);
    }
    clear(this.plat, h('h2', null, '올리는 곳과 계정'),
      h('p', {class: 'small muted'}, '이 묶음이 쓰는 곳만 켜요. 계정은 묶음마다 따로 연결하고, 다른 묶음과 같은 계정은 연결되지 않게 막아요. 로그인과 토큰 입력은 대표님이 직접 해요.'),
      row('youtube', yt), row('instagram', ig), row('facebook', null), row('tiktok', null), row('blog', null),
      h('div', {class: 'row', style: 'margin-top:14px'}, h('button', {class: 'btn', onclick: async () => {
        const patch = {};
        for (const [k, el] of Object.entries(memos)) if (k !== 'youtube' && el.isConnected) patch[k] = {account: el.value};
        await act(() => POST('/api/settings', {platforms: patch}), '계정 메모를 저장했어요.');
      }}, '계정 메모 저장'), h('span', {class: 'small muted'}, '계정 메모는 어느 계정에 올릴지 헷갈리지 않게 적어 두는 칸이에요.')));
  },
  async connectYoutube(again) {
    const ok = await confirmBox(again ? '다른 채널로 다시 연결할까요?' : '유튜브를 연결할까요?',
      `브라우저가 열리면 **${S.bundle.name}** 채널이 있는 구글 계정으로 로그인하고, 권한을 모두 고른 뒤 '계속'을 눌러 주세요. 5분 안에 끝내야 해요.\n'Google에서 확인하지 않은 앱' 화면이 나오면 '계속'(또는 '고급' → '…(으)로 이동')을 누르면 돼요.\n다른 묶음에 연결된 채널을 고르면 연결되지 않아요.`, '브라우저 열기');
    if (ok) act(() => POST('/api/connect/youtube'));
  },
  paintDisc() {
    const d = S.settings.disclosure || {}, t = S.bundle.theme || {};
    const on = h('input', {type: 'checkbox', checked: !!d.on, disabled: !!d.required, id: 'd-on'});
    const label = h('input', {type: 'text', id: 'd-label', value: d.label || '', maxlength: 30, placeholder: '예: 광고 · ○○ 판매원'});
    const aiOn = h('input', {type: 'checkbox', checked: !!d.ai_on, id: 'd-ai'});
    const aiLabel = h('input', {type: 'text', id: 'd-ailabel', value: d.ai_label || '', maxlength: 12, style: 'max-width:160px'});
    const line = h('textarea', {id: 'd-line', rows: 2, maxlength: 200}, d.line || '');
    const comment = h('textarea', {id: 'd-comment', rows: 3, maxlength: 400}, d.comment || '');
    const prev = h('span', {class: 'pillprev', style: `background:${t.text || '#fff'};color:${t.background || '#0E1726'}`});
    const wrap = h('div', {class: 'pillwrap', style: `background:linear-gradient(160deg, ${t.background || '#0E1726'}, ${t.background2 || '#16263D'})`}, prev);
    const show = () => {
      const text = (on.checked || d.required) ? [label.value.trim(), aiOn.checked ? aiLabel.value.trim() : ''].filter(Boolean).join(' · ') : '';
      prev.textContent = text || '표시 없음';
      prev.style.opacity = text ? 1 : .45;
    };
    for (const el of [on, label, aiOn, aiLabel]) el.addEventListener('input', show);
    show();
    clear(this.disc, h('h2', null, '판매원·광고·AI 음성 표시'),
      h('p', {class: 'prose small'}, d.required
        ? '판매원 채널은 게시물마다 판매원임을 밝혀야 해요. 영상 위쪽에 처음부터 끝까지 보이고, 유튜브 설명란·인스타 글·블로그 글 맨 앞에도 프로그램이 넣어요. 끌 수 없고 문구만 바꿀 수 있어요.'
        : '켜 두면 영상 위쪽에 처음부터 끝까지 보이고, 설명란과 다른 곳에 올릴 글 맨 앞에도 프로그램이 넣어요.'),
      !d.required && h('label', {class: 'check', for: 'd-on'}, on, h('span', null, '이 묶음의 게시물에 표시 넣기')),
      h('div', {class: 'row', style: 'align-items:flex-start'},
        h('div', {style: 'flex:2;min-width:260px'}, h('label', {class: 'f', for: 'd-label'}, '영상 화면에 보일 표시 ', h('span', {class: 'hint'}, '30자까지')), label),
        h('div', {style: 'flex:1;min-width:200px'}, h('label', {class: 'check', for: 'd-ai'}, aiOn, h('span', null, 'AI 목소리 표시도 함께')), aiLabel)),
      h('div', null, h('label', {class: 'f'}, '영상에서 이렇게 보여요'), wrap),
      h('div', {class: 'field'}, h('label', {class: 'f', for: 'd-line'}, '설명란과 글 맨 앞에 넣을 문장'), line),
      h('div', {class: 'field'}, h('label', {class: 'f', for: 'd-comment'}, '고정 댓글로 달 문구 ', h('span', {class: 'hint'}, '올린 뒤 직접 달고 고정해요')), comment),
      h('p', {class: 'small muted'}, '문구를 바꾸면 이미 만든 영상에는 예전 문구가 남아 있어요. 그 영상은 편집 단계를 다시 만들어야 새 문구가 들어가고, 검수가 알려 줘요. 회사(스폰서)가 정해 준 문구가 있으면 그대로 넣어 주세요.'),
      h('div', {class: 'row'}, h('button', {class: 'btn primary', onclick: async () => {
        const ok = await act(() => POST('/api/settings', {disclosure: {on: on.checked, label: label.value, ai_on: aiOn.checked, ai_label: aiLabel.value,
          line: line.value, comment: comment.value}}), '표시 문구를 저장했어요.');
        if (ok) { await fresh(); this.paintDisc(); }
      }}, '표시 문구 저장')));
  },
  paintRules() {
    const c = S.settings.compliance || {rules: [], allowed: []};
    const areas = {};
    const allowed = h('textarea', {id: 'r-allowed', rows: Math.max(3, (c.allowed || []).length + 1)}, (c.allowed || []).join('\n'));
    const rows = c.rules.map(r => {
      const info = META.rules[r.id] || {};
      const fixedOnly = !r.words.length && info.patterns > 0 && r.id !== 'custom';
      if (!fixedOnly) areas[r.id] = h('textarea', {rows: Math.min(6, Math.max(2, Math.ceil(r.words.join(', ').length / 70))), 'aria-label': r.name + ' 단어'}, r.words.join(', '));
      return h('div', {class: 'rulerow'},
        h('div', null, h('h3', null, r.name), h('span', {class: 'tag ' + (info.level === 'block' ? 'bad' : 'lane')}, info.level_name || '')),
        h('div', {class: 'stack'}, h('p', {class: 'small muted'}, info.why || ''),
          fixedOnly ? h('p', {class: 'small'}, '숫자 모양을 보고 자동으로 찾아요(고칠 단어가 없어요).')
            : [areas[r.id], info.patterns > 0 && h('p', {class: 'small muted'}, r.id === 'weight' ? '이 단어들 말고도 3kg처럼 숫자로 쓴 몸무게도 찾아요.'
              : r.id === 'income' ? "이 단어들 말고도 '월 300만 원'처럼 숫자로 쓴 수입도 찾아요."
                : `이 단어들 말고도 앞뒤 글자를 보고 찾는 규칙이 ${info.patterns}개 더 있어요(다른 낱말 속에 들어간 글자는 걸리지 않게).`)]));
    });
    const save = body => act(() => POST('/api/settings', {compliance: body})).then(async ok => { if (ok) { await fresh(); this.paintRules(); } return ok; });
    clear(this.rules, h('h2', null, '법 검수 규칙'),
      h('p', {class: 'prose small'}, "대본·자막·제목·설명·해시태그와 다른 곳에 올릴 글을 이 단어들로 걸러요. '못 올려요'에 걸리면 고치기 전에는 '좋아요'가 눌리지 않고, '확인이 필요해요'는 대표님이 확인 표시를 해야 넘어가요. 단어만 보는 규칙이라, 영상 전체가 주는 인상은 Claude 검수가 한 번 더 봐요."),
      rows,
      h('div', {class: 'rulerow'},
        h('div', null, h('h3', null, '승인 문구'), h('span', {class: 'tag go'}, '통과')),
        h('div', {class: 'stack'}, h('p', {class: 'small muted'}, '회사(스폰서)가 써도 된다고 준 문구를 한 줄에 하나씩 넣어요. 이 문구와 똑같이 쓴 자리는 규칙에 걸리지 않아요.'), allowed)),
      h('div', {class: 'row'},
        h('button', {class: 'btn primary', onclick: async () => {
          const ok = await save({rules: Object.entries(areas).map(([id, el]) => ({id, words: el.value})), allowed: allowed.value});
          if (ok) toast('규칙을 저장했어요. 다음 검수부터 적용돼요.', 'ok');
        }}, '규칙 저장'),
        h('button', {class: 'btn', onclick: async () => {
          if (!(await confirmBox('기본 규칙으로 되돌릴까요?', '직접 넣거나 지운 단어와 승인 문구가 처음 상태로 돌아가요.', '되돌리기', true))) return;
          if (await save({})) toast('기본 규칙으로 되돌렸어요.', 'ok');
        }}, '기본 규칙으로 되돌리기'),
        h('span', {class: 'small muted'}, '단어는 쉼표로 나눠요. 두 글자부터 넣을 수 있어요.')));
  },
  paintMisc() {
    const open = (which, label) => h('button', {class: 'btn', onclick: () => act(() => POST('/api/open', {which}))}, label);
    clear(this.misc, h('h2', null, '이 묶음의 폴더'),
      h('p', {class: 'small muted'}, S.bundle.first ? '첫 묶음은 프로그램 폴더 바로 아래의 예전 자리를 그대로 써요.' : `묶음 번호 ${S.bundle.id}. 설정·자료·영상이 이 폴더 안에 따로 있어요.`),
      h('div', {class: 'row'}, open('bundle', '묶음 폴더'), open('output', '만든 영상 폴더'), open('footage', '배경 영상 폴더'), open('bgm', '배경 음악 폴더')),
      h('p', {class: 'small muted'}, '목소리, 조사 검색어, 모델은 ', h('button', {class: 'btn plain small', onclick: () => go('settings')}, '설정과 연결 상태'), ' 화면에서 묶음마다 따로 정해요.'));
  },
};

/* ===== 올리기 ===== */
VIEWS.posts = {
  title: '올리기',
  desc: '검수를 마친 영상이 어디에 올라갔고 어디가 남았는지 봐요.',
  mount(el) { this.el = el; this.rev = -1; },
  async update() {
    const sig = JSON.stringify([S.rev, S.permission, S.settings.platforms]);
    if (sig === this.sig) return;
    this.sig = sig;
    const mine = latest(this, 'posts');
    let d;
    try { d = await GET('/api/posts'); } catch (e) { if (mine()) this.sig = ''; return; }
    if (!mine()) return;
    if (!changed(this.el, 'posts', d)) return;
    const yt = r => r.youtube.state === 'done' ? [h('span', {class: 'tag go'}, '예약했어요'), ' ', link(r.youtube.url, when(r.youtube.publish_at) + ' 공개')]
      : r.youtube.state === 'skipped' ? h('span', {class: 'muted'}, '쓰지 않음') : h('span', {class: 'tag lane'}, '예약 대기');
    const cell = c => c.state === 'posted' ? [h('span', {class: 'tag go'}, c.by === 'program' ? '프로그램이 올림' : '직접 올림'), ' ', c.url ? link(c.url, day(c.at)) : day(c.at)]
      : c.state === 'failed' ? h('span', {class: 'tag bad'}, '올리다 멈춤')
        : c.blocked ? h('span', {class: 'tag bad'}, '법 검수에 걸림')
          : c.has ? h('span', {class: 'tag lane'}, '올리기 대기') : h('span', {class: 'muted'}, '글 없음');
    const left = d.rows.filter(r => (d.youtube_on && r.youtube.state === 'wait') || d.platforms.some(p => r.share[p.key].state !== 'posted')).length;
    clear(this.el,
      !d.upload && h('div', {class: 'notebox row', style: 'margin-bottom:14px'}, h('b', {style: 'flex:1'}, '업로드 권한이 꺼져 있어요. 켜야 올리거나 올렸다고 적을 수 있어요.'),
        h('button', {class: 'btn small', onclick: () => go('gate')}, '권한 화면으로')),
      d.rows.length === 0 ? h('div', {class: 'sheet'}, h('h2', null, '검수를 마친 영상이 아직 없어요'),
        h('p', {class: 'prose'}, "제작 화면에서 영상을 만들어 검수까지 통과시키면 여기에 보여요. 유튜브는 예약 업로드하고" + (d.platforms.length ? `, ${d.platforms.map(p => p.name).join('·')}에 올릴 글도 여기서 챙겨요.` : '요.')),
        h('div', {class: 'row'}, h('button', {class: 'btn primary', onclick: () => go('board')}, '제작 화면으로')))
        : h('div', {class: 'sheet'},
          h('h2', null, left ? `올릴 것이 남은 영상 ${left}개` : '모두 올렸어요'),
          h('div', {class: 'scroll-x'}, h('table', {class: 'tbl posts'},
            h('thead', null, h('tr', null, h('th', null, '영상'), d.youtube_on && h('th', null, '유튜브'), d.platforms.map(p => h('th', null, p.name)), h('th', null, ''))),
            h('tbody', null, d.rows.map(r => h('tr', null,
              h('td', null, h('b', null, r.title), h('div', {class: 'small muted'}, day(r.checked_at) + ' 검수 통과')),
              d.youtube_on && h('td', null, yt(r)), d.platforms.map(p => h('td', null, cell(r.share[p.key]))),
              h('td', {class: 'num'}, h('button', {class: 'btn small', onclick: () => go('board', r.id)}, '열기'))))))),
          d.platforms.length === 0 && h('p', {class: 'small muted', style: 'margin-top:12px'}, '이 묶음은 유튜브만 써요. 인스타그램·틱톡·블로그도 쓰려면 ',
            h('button', {class: 'btn plain small', onclick: () => go('bundle')}, '묶음 설정'), '에서 켜 주세요.')));
  },
};

// ---------------------------------------------------------------- 시작
// 프로그램 파일은 새 판인데 켜져 있는 스튜디오는 예전 판일 때 보여 줘요.
// (파일을 새로 넣은 뒤 스튜디오를 다시 켜지 않았거나, 예전 판이 작업 중이라 꺼지지 않은 경우)
function oldStudioPage(ver) {
  stopped = true;
  document.body.replaceChildren(h('div', {style: 'padding:60px;font-size:18px;line-height:1.8;max-width:42em'},
    h('h1', {style: 'font-size:26px;margin-bottom:12px'}, '예전 판 스튜디오가 아직 켜져 있어요'),
    h('p', null, `프로그램은 새 판(${BUILD})으로 바뀌었는데, 지금 켜져 있는 스튜디오는 예전 판${ver ? `(${ver})` : ''}이에요. 예전 판이 조사나 영상 만들기를 하는 중이면, 그 일이 끝난 뒤에 studio.bat 을 다시 눌러 주세요.`),
    h('p', {style: 'margin-top:12px'}, '하던 작업이 없거나 멈춰도 괜찮으면 아래 버튼으로 예전 판을 끄고, studio.bat 을 다시 눌러 주세요. 자료는 그대로 있어요.'),
    h('p', {style: 'margin-top:18px'}, h('button', {class: 'btn danger', onclick: async () => {
      try { await POST('/api/quit'); } catch (e2) { /* 꺼지는 중 */ }
      document.body.replaceChildren(h('div', {style: 'padding:60px;font-size:20px;line-height:1.7'}, '예전 판을 껐어요. 이 창을 닫고 studio.bat 을 다시 눌러 주세요.'));
    }}, '예전 판 끄기'))));
}

(async function start() {
  try {
    const on = await GET('/api/ping');                           // 지금 켜져 있는 스튜디오의 판 번호
    if (on && on.version && on.version !== BUILD) return oldStudioPage(on.version);
    BUNDLE = (await GET('/api/bundles')).current || 'main';      // 지난번에 열어 둔 묶음으로 들어가요
    META = await GET('/api/meta');
  } catch (e) {
    if (e.status === 404) return oldStudioPage('');               // 묶음을 모르는 예전 판(0.2.x)
    document.body.replaceChildren(h('div', {style: 'padding:60px;font-size:18px'}, e.message));
    return;
  }
  await poll();
  setInterval(poll, 1500);
})();
