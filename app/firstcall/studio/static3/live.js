/* 채널 스튜디오 0.5.1 · 제작 라이브(시안 3안 '제작 라이브 — 두 채널 여러 편 동시에, 진행률 한눈에')
   - 만드는 영상마다 큰 세로 화면: 대본이 써지는 모습, 목소리 파형, 장면 그림을 그리는 모습, 렌더 중인 실제 화면(live.jpg)
   - 아래: 만드는 순서, 채널별 9단계 제작 라인, AI 작업 기록, 오른쪽 채널별 대화방(회의방과 같은 대화)
   보이는 값은 모두 PC 스튜디오가 지금 하는 일(/api/live, /api/state)에서 온다. 지어낸 값은 없다. */
'use strict';
const LV = {views: new Map(), busy: false};

async function pollLive() {           // 제작 라이브·단계 화면이 열려 있을 때만 묻는다
  if (!['live', 'stage'].includes(S.tab) || LV.busy) return;
  LV.busy = true;
  try {
    await Promise.all(scopeIds().map(async bid => {
      try { S.live[bid] = await GET('/api/live', bid); } catch (e) { /* 그대로 두고 다음에 다시 */ }
    }));
  } finally { LV.busy = false; }
  if (['live', 'stage'].includes(S.tab) && PAINT[S.tab]) PAINT[S.tab]();
}
setInterval(pollLive, 2500);

MOUNT.live = () => {
  LV.views.clear();
  R.lvHead = h('div', {class: 'phd'});
  R.lvGrid = h('section', {class: 'lvgrid', 'aria-label': '지금 만드는 영상'});
  R.lvPar = h('div', {class: 'par'});
  R.lvLanes = h('section', {class: 'lanes', 'aria-labelledby': 'lane-title'});
  R.lvChat = h('section', {class: 'cpanel', 'aria-label': '대화로 바꾸기'});
  add(R.page, R.lvHead, R.lvGrid, R.lvPar, h('div', {class: 'lvlow'}, R.lvLanes, R.lvChat));
  chatMount();
  pollLive();
};
PAINT.live = () => { if (!R.lvHead || !R.page.contains(R.lvHead)) return; lvHead(); lvGrid(); lvPar(); lvLanes(); chatPaint(); };

/* ---------------------------------------------------------------- 자료 */
function lvCards() {
  const out = [];
  for (const bid of scopeIds()) {
    const L = S.live[bid];
    if (!L) continue;
    (L.cards || []).forEach(c => out.push({...c, bid, voiceLabel: L.voice_label || '', queue: L.queue || []}));
  }
  const rank = c => c.job && c.job.status === 'running' ? 0 : c.job ? 1 : (c.states[c.stage] === 'ready' ? 2 : 3);
  return out.sort((a, b) => rank(a) - rank(b));
}
function shortTitle(c, n) { return String(c.script_title || c.title || '').replace(/[\[\]'"“”‘’]/g, '').trim().slice(0, n || 8); }
function capFor(text) {          // 장면 대사를 화면 자막처럼(숫자가 든 낱말은 노란 강조)
  const words = String(text || '').replace(/\s+/g, ' ').trim().split(' ').slice(0, 5);
  let len = 0; const out = [];
  for (const w of words) { if (len + w.length > 16 && out.length) break; len += w.length; out.push(w); }
  return out.map(w => h('span', {class: /\d/.test(w) ? 'key' : 'cap'}, w));
}
function bestImage(c) {
  if (c.thumb) return {file: c.thumb, at: c.thumb_at};
  if ((c.board || []).length) return {file: c.board[0], at: c.board_at};
  if ((c.imgs || []).length) return {file: c.imgs[0].file, at: c.imgs[0].t};
  return null;
}
function sceneOfImg(file) { const m = /\/s(\d+)_/.exec(file || ''); return m ? +m[1] : -1; }
function remaining(j) {
  if (!j || j.status !== 'running' || j.progress < 0.06 || j.seconds < 8) return '';
  const left = j.seconds * (1 - j.progress) / j.progress;
  return left > 5400 ? '' : `남은 시간 약 ${dur(left)}`;
}
const KO_FORMAT = {qa: '질문과 답', checklist: '체크리스트', myth: '오해와 사실'};

/* ---------------------------------------------------------------- 머리 */
function lvHead() {
  const cards = lvCards();
  const run = cards.filter(c => c.job && c.job.status === 'running');
  const making = scopeIds().flatMap(cardsOf).filter(c => c.stage !== 'done');
  const avg = making.length ? making.reduce((a, c) => a + progressOf(c), 0) / making.length : 0;
  const you = making.filter(c => statusOf(c).kind === 'you').length;
  const who = S.scope === 'all' ? (bundleIds().length > 1 ? '두 채널' : '') : bname(S.scope);
  const text = !making.length ? '지금 만드는 영상이 없어요'
    : run.length ? `${who} ${making.length}편을 만드는 중`.trim() : `${who} ${making.length}편 · 다음 일을 기다리는 중`.trim();
  once(R.lvHead, JSON.stringify([text, run.length, Math.round(avg * 100), you]), () => [
    h('span', {class: 'pdot live red' + (run.length ? '' : ' idle'), 'aria-hidden': 'true'}),
    h('h1', null, '제작 라이브'), h('span', {class: 'd'}, text),
    h('span', {class: 'r'}, you ? h('span', {class: 'tag warn'}, `대표님 차례 ${you}편`) : null, '만드는 영상 전체',
      h('span', {class: 'pbar', 'aria-hidden': 'true'}, h('i', {style: `width:${pct(avg)}`})), h('span', {class: 'big'}, pct(avg)))]);
}

/* ---------------------------------------------------------------- 영상 카드(같은 카드는 다시 만들지 않고 바뀐 곳만 고친다) */
function lvGrid() {
  const loaded = scopeIds().some(b => S.live[b]);
  const cards = lvCards().slice(0, 8);
  R.lvGrid.classList.toggle('n4', cards.length >= 4);
  if (!cards.length) {
    LV.views.clear();
    once(R.lvGrid, 'none:' + loaded, () => h('div', {class: 'lvnone'}, loaded
      ? ['지금 만드는 영상이 없어요.', h('br'), "회의실에서 '이대로 확정 → 자동 제작'을 누르면 여기서 대본·목소리·그림·편집이 만들어지는 모습이 보여요.", h('br'),
        h('button', {type: 'button', class: 'btn pri', style: 'margin-top:10px', onclick: () => go('meet')}, '회의실 열기')]
      : '불러오는 중이에요…'));
    return;
  }
  if (R.lvGrid._sig) { clear(R.lvGrid); R.lvGrid._sig = ''; }
  const keys = cards.map(c => c.bid + ':' + c.id);
  for (const [k, v] of LV.views) if (!keys.includes(k)) { v.el.remove(); LV.views.delete(k); }
  cards.forEach((c, i) => {
    let v = LV.views.get(keys[i]);
    if (!v) { v = lvMake(); LV.views.set(keys[i], v); }
    lvUpdate(v, c);
    if (R.lvGrid.children[i] !== v.el) R.lvGrid.insertBefore(v.el, R.lvGrid.children[i] || null);
  });
}
function lvMake() {
  const v = {};
  v.el = h('article', {class: 'lv', tabindex: '0', 'aria-label': '영상 카드 — 누르면 편집실'});
  v.el.addEventListener('click', e => { if (!e.target.closest('button,a')) openCard(v.c.id, v.c.bid); });
  v.el.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target === v.el) openCard(v.c.id, v.c.bid); });
  v.ch = h('div', {class: 'ch'}); v.stage = h('div', {class: 'stage'}); v.info = h('div', {class: 'info'});
  add(v.el, v.ch, v.stage, v.info);
  return v;
}
function lvUpdate(v, c) {
  v.c = c;
  const s = statusOf(c);
  const no = STAGE_NO[c.stage] || '';
  const badge = c.stage === 'done' ? (c.launch_hold ? '4 첫 공개 대기' : '5 성과') : `${no} ${stepText(c.stage)}`;
  once(v.ch, JSON.stringify([c.bid, badge, s.kind]), () => [
    h('span', {class: 'dot', style: `background:${bcolor(c.bid)}`, 'aria-hidden': 'true'}), h('span', null, bname(c.bid)),
    h('span', {class: 'sb ' + (s.kind === 'you' ? 'you' : s.kind === 'wait' ? 'wait' : s.kind === 'bad' ? 'bad' : '')}, badge)]);
  const pv = pvModel(c);
  if (v.pvSig !== pv.sig) { v.pvSig = pv.sig; v.parts = {}; clear(v.stage, pv.build(v.parts)); }
  else if (pv.update) pv.update(v.parts);
  lvInfo(v, c);
}

/* 미리 보기: 단계와 지금 하는 일(작업 메모)에 따라 */
function pvModel(c) {
  const j = c.job, run = j && j.status === 'running';
  const note = run ? String(j.note || '') : '';
  const img = bestImage(c);
  const imgSig = img ? img.file + '@' + img.at : '';
  const st = c.states[c.stage];
  if (run) {
    if (c.stage === 'plan') return {sig: 'plan', build: P => pvText(c, '자료 찾는 중', note, P), update: P => hudSet(P, '자료 찾는 중')};
    if (c.stage === 'script') {
      const k = c.lines.length ? Math.floor(Date.now() / 5000) % Math.min(c.lines.length, 6) : -1;
      return {sig: 'script:' + k + ':' + c.lines.length, build: P => pvScript(c, k, note, P), update: P => hudSet(P, shortNote(note, '대본 쓰는 중'))};
    }
    if (c.stage === 'voice') {
      const m = /(\d+)번 장면 목소리/.exec(note);
      if (m) return {sig: 'voice:' + m[1], build: P => pvVoice(c, +m[1] - 1, P)};
      const latest = (c.imgs || [])[0];
      if (latest && /그림|미리 보기/.test(note)) return {sig: 'paint:' + latest.file, build: P => pvPaint(c, latest, note, P), update: P => hudSet(P, paintHud(note))};
      return {sig: 'direct', build: P => pvText(c, '연출안 짜는 중', note || '장면마다 무엇을 보여 줄지 짜는 중이에요', P), update: P => hudSet(P, shortNote(note, '연출안 짜는 중'))};
    }
    if (c.stage === 'edit' && c.live) return {sig: 'edit', build: P => pvEdit(c, note, P), update: P => pvEditUpdate(c, note, P)};
    if (c.stage === 'edit') return {sig: 'editw:' + ((c.imgs || [])[0] || {}).file, build: P => pvStill(c, (c.imgs || [])[0] ? {file: c.imgs[0].file, at: c.imgs[0].t} : img, shortNote(note, '영상 만드는 중'), 'run', {kb: true}, P), update: P => hudSet(P, shortNote(note, '영상 만드는 중'))};
    const hud = shortNote(note, c.stage === 'check' ? '마무리 검사 중' : '올리는 중');
    return {sig: c.stage + ':' + imgSig, build: P => pvStill(c, img, hud, 'run', {kb: true}, P), update: P => hudSet(P, shortNote(note, hud))};
  }
  if (j) {
    const ahead = Math.max(0, (c.queue || []).indexOf(c.id));
    const t = ahead ? `차례를 기다려요 · 앞에 ${ahead}개` : '차례를 기다려요';
    return {sig: 'q:' + imgSig + t, build: P => pvStill(c, img, t, 'wait', {dim: true}, P)};
  }
  if (c.stage === 'done') {
    const t = c.launch_hold ? '비공개로 올려 둠 · 첫 공개 묶음 기다림' : c.youtube_url ? '유튜브에 올렸어요' : '다 만들었어요';
    return {sig: 'done:' + imgSig + t, build: P => pvStill(c, img, t, c.launch_hold ? 'you' : 'run', {}, P)};
  }
  if (st === 'ready') {
    const t = c.stage === 'check' ? '검수 통과를 기다려요 · 눌러서 보기' : `${stageName(c.stage)} 확인을 기다려요 · 눌러서 보기`;
    return {sig: 'ready:' + imgSig + c.stage, build: P => pvStill(c, img, t, 'you', {}, P)};
  }
  if (st === 'failed' || (c.auto && c.auto.hold)) {
    const t = `멈췄어요 · ${(c.auto && c.auto.hold) || '눌러서 다시 하기'}`;
    return {sig: 'bad:' + imgSig + t, build: P => pvStill(c, img, t, 'bad', {dim: true}, P)};
  }
  const t = c.auto && c.auto.on ? `${stageName(c.stage)} · 곧 시작해요` : `${stageName(c.stage)} · 자동 제작 꺼짐`;
  return {sig: 'idle:' + imgSig + t, build: P => pvStill(c, img, t, 'wait', {dim: true}, P)};
}
function shortNote(note, fallback) { return String(note || fallback || '').replace(/이에요$|해요$|어요$/, '').replace(/\(웹 검색.*\)$/, '').trim() || fallback; }
function paintHud(note) {
  const m = /장면 그림 (\d+)\/(\d+)/.exec(note || '');
  return m ? `장면 그림 그리는 중 · ${m[1]}/${m[2]}장 끝` : shortNote(note, '장면 그림 그리는 중');
}
function hud(text, tone, P) {
  const t = h('span', null, text);
  if (P) P.hud = t;
  return h('span', {class: 'hud ' + (tone || '')}, h('i', {class: tone === 'wait' ? '' : 'live' + (tone === 'you' ? ' amb' : tone === 'bad' ? ' red' : ''), 'aria-hidden': 'true'}), t);
}
function hudSet(P, text) { if (P && P.hud && P.hud.textContent !== text) P.hud.textContent = text; }
function frame(c, extra) { return h('div', {class: 'fr' + (c.shape === 'long' ? ' wide' : '') + (extra ? ' ' + extra : '')}); }
function pvStill(c, img, text, tone, opt, P) {
  opt = opt || {};
  const fr = frame(c, opt.dim ? 'dim' : '');
  if (img) fr.appendChild(h('img', {class: 'bgimg' + (opt.kb ? ' kb' : ''), alt: '', src: fileOf(c.bid, c.id, img.file, img.at)}));
  else fr.appendChild(h('div', {class: 'pv-script' + (c.bid === 'main' ? '' : ' g'), style: 'position:absolute;inset:0;width:auto;height:auto'},
    h('span', {class: 'topic'}, c.script_title || c.title)));
  fr.appendChild(hud(text, tone, P));
  return fr;
}
function pvText(c, title, note, P) {
  const box = h('div', {class: 'pv-script' + (c.bid === 'main' ? '' : ' g')});
  add(box, hud(title, 'run', P), h('span', {class: 'topic'}, c.script_title || c.title),
    c.memo ? h('p', null, c.memo.slice(0, 120)) : null,
    [86, 70, 78, 64].map(w => h('span', {class: 'gb shim', style: `width:${w}%`, 'aria-hidden': 'true'})),
    h('div', {class: 'brief'}, note || title));
  return box;
}
function pvScript(c, k, note, P) {
  const box = h('div', {class: 'pv-script' + (c.bid === 'main' ? '' : ' g')});
  add(box, hud(shortNote(note, '대본 쓰는 중'), 'run', P));
  if (k < 0) {
    add(box, h('span', {class: 'topic'}, c.title), [86, 70, 78, 60, 74].map(w => h('span', {class: 'gb shim', style: `width:${w}%`, 'aria-hidden': 'true'})));
  } else {
    c.lines.slice(0, 6).forEach((ln, i) => {
      const n = h('span', {class: 'n'}, `${i + 1} `);
      if (i < k) add(box, h('p', null, n, ln));
      else if (i === k) add(box, h('p', {class: 'cur'}, n, h('span', {class: 'typing'}, ln), h('span', {class: 'caret', 'aria-hidden': 'true'})));
      else add(box, h('span', {class: 'gb', style: `width:${60 + ((i * 37) % 30)}%`, 'aria-hidden': 'true'}));
    });
  }
  const brief = [c.from_meeting ? '회의에서 확정한 대본' : '확정한 방향대로', KO_FORMAT[c.format] || '', c.shape === 'long' ? '가로 롱폼' : '세로 쇼츠'].filter(Boolean).join(' · ');
  add(box, h('div', {class: 'brief'}, brief));
  return box;
}
function karaText(line) {          // 노래방 글자는 한두 줄로(첫 마디만)
  const t = String(line || '').trim();
  const cut = t.split(/(?<=[.?!])\s+/)[0];
  return (cut.length <= 30 ? cut : cut.slice(0, 28) + '…');
}
const WAVE = [.5, .8, .35, .95, .6, .4, .85, .55, 1, .45, .7, .3, .9, .6, .75, .4, .65, .95, .5, .35, .8, .45];
function pvVoice(c, i, P) {
  const n = c.lines.length;
  const box = h('div', {class: 'pv-voice' + (c.bid === 'main' ? '' : ' g')});
  add(box, hud(`목소리 만드는 중 · ${i + 1}/${n || '?'}줄`, 'run', P),
    h('div', {class: 'waves', 'aria-hidden': 'true'}, WAVE.map((x, k) => h('span', {class: 'wb', style: `height:${Math.round(70 * x)}px;animation-delay:${(k * 0.07).toFixed(2)}s${k > 13 ? ';opacity:.45' : ''}`}))),
    h('p', {class: 'kara'}, karaText(c.lines[i])),
    h('span', {class: 'vl'}, c.voiceLabel || '정해 둔 목소리'));
  return box;
}
function pvPaint(c, latest, note, P) {
  const fr = frame(c);
  const si = sceneOfImg(latest.file);
  add(fr, h('img', {class: 'bgimg paint', alt: `${si + 1}번 장면 그림`, src: fileOf(c.bid, c.id, latest.file, latest.t), style: 'transform:scale(1.15)'}),
    h('span', {class: 'scan', 'aria-hidden': 'true'}), hud(paintHud(note), 'run', P),
    si >= 0 && c.lines[si] ? h('div', {class: 'capline pop', 'aria-hidden': 'true'}, capFor(c.lines[si])) : null);
  return fr;
}
function sceneFlex(c) {
  const sp = (c.voice && c.voice.spans) || [];
  const n = (c.scenes || []).length || c.lines.length || sp.length;
  const out = [];
  for (let i = 0; i < n; i++) {
    const a = sp[i] ? sp[i][0] : i, b = sp[i + 1] ? sp[i + 1][0] : (sp[i] ? sp[i][1] : i + 1);
    out.push(Math.max(0.4, b - a));
  }
  return out;
}
function curScene(note) { const m = /(\d+)번 장면/.exec(note || ''); return m ? +m[1] - 1 : -1; }
function pvEdit(c, note, P) {
  const fr = frame(c);
  P.img = h('img', {class: 'bgimg', alt: '지금 만드는 화면', src: fileOf(c.bid, c.id, 'live.jpg', c.live)});
  P.liveT = c.live;
  const flex = sceneFlex(c);
  P.segs = flex.map(f => h('span', {style: `flex:${f.toFixed(2)}`}));
  P.rbar = h('i', {style: `width:${pct(c.job.progress)}`});
  add(fr, P.img, hud(shortNote(note, '영상 만드는 중'), 'run', P),
    h('div', {class: 'tlbox', 'aria-hidden': 'true'},
      h('div', {class: 'tlrow'}, P.segs),
      h('div', {class: 'tlrow a'}, flex.map((f, i) => h('span', {class: 'clipin', style: `flex:${f.toFixed(2)};animation-delay:${(i * 0.4).toFixed(1)}s`}))),
      h('div', {class: 'rbar'}, '렌더', h('span', null, P.rbar))));
  pvEditUpdate(c, note, P);
  return fr;
}
function pvEditUpdate(c, note, P) {
  if (c.live && c.live !== P.liveT) {
    P.liveT = c.live;
    const url = fileOf(c.bid, c.id, 'live.jpg', c.live);
    const im = new Image(); im.onload = () => { if (P.img) P.img.src = url; }; im.src = url;   // 다 받은 뒤에 바꿔서 깜빡이지 않게
  }
  hudSet(P, shortNote(note, '영상 만드는 중'));
  const cur = curScene(note);
  const late = c.job.progress >= 0.7;
  (P.segs || []).forEach((s, i) => { s.className = late || i < cur ? '' : i === cur ? 'now' : 'todo'; });
  if (P.rbar) P.rbar.style.width = pct(c.job.progress);
}

/* 카드 아래: 제목 · 세부 단계 · 지금 하는 일 · 진행률 · 남은 시간 · 비용 */
function subSteps(c) {
  const j = c.job, run = j && j.status === 'running';
  const note = run ? String(j.note || '') : '';
  const p = run ? j.progress : 0;
  if (run && c.stage === 'voice') {
    const m = /(\d+)번 장면 목소리/.exec(note), n = c.lines.length || 0;
    const voiced = m ? +m[1] - 1 : n;
    const pm = /장면 그림 (\d+)\/(\d+)/.exec(note);
    const drawing = !m && /그림/.test(note), board = /미리 보기/.test(note);
    return [[`목소리 ${voiced}/${n}줄`, m ? 'r' : 'd'], ['연출안', m ? '' : (drawing || board ? 'd' : 'r')],
      [pm ? `그림 ${pm[1]}/${pm[2]}` : '그림', drawing ? 'r' : board ? 'd' : ''], ['미리 보기', board ? 'r' : '']];
  }
  if (run && c.stage === 'edit') {
    const n = (c.scenes || []).length || c.lines.length, cur = curScene(note);
    return [[cur >= 0 && p < 0.7 ? `장면 ${cur + 1}/${n}` : `장면 ${n}개`, p < 0.7 ? 'r' : 'd'], ['이어 붙이기·소리', p >= 0.82 ? 'd' : p >= 0.7 ? 'r' : ''],
      ['영상 점검', p >= 0.86 ? 'd' : p >= 0.82 ? 'r' : ''], ['썸네일', p >= 0.86 ? 'r' : '']];
  }
  if (run && c.stage === 'script') return [['대본 쓰기', /검수/.test(note) ? 'd' : 'r'], ['사실·표현 검수', /검수/.test(note) ? 'r' : '']];
  if (run && c.stage === 'plan') return [['자료 찾기', 'r'], ['조사 정리', '']];
  if (c.stage === 'check' && c.checks) return [[`통과 ${c.checks.ok}`, 'd'], c.checks.warn ? [`확인 ${c.checks.warn}`, 'y'] : null, c.checks.block ? [`막힘 ${c.checks.block}`, 'x'] : null].filter(Boolean);
  const cls = {approved: 'd', running: 'r', ready: 'y', failed: 'x'};
  return STAGE_KEYS.map(k => [stageName(k).replace('자동 ', ''), cls[(c.states || {})[k]] || '']);
}
function lvInfo(v, c) {
  const j = c.job, run = j && j.status === 'running';
  const s = statusOf(c);
  const P = run ? j.progress : progressOf(c);
  const doing = run ? shortNote(j.note, '진행 중') : j ? '앞의 일이 끝나면 시작해요' : s.text.replace(/^\d+ /, '');
  const left = run ? (remaining(j) || `${dur(j.seconds)}째`) : j ? '차례 기다림' : s.kind === 'you' ? '대표님 차례' : c.publish_at ? `공개 ${md(c.publish_at)} ${hm(c.publish_at)}` : '';
  const right = run && j.cost_krw ? won(j.cost_krw) : c.video && c.video.seconds ? `${Math.round(c.video.seconds)}초` : '';
  const tiles = c.stage === 'voice' && run && ((c.imgs || []).length || (c.scenes || []).length);
  const sig = JSON.stringify([c.script_title || c.title, subSteps(c), doing, Math.round(P * 100), left, right, tiles ? c.imgs.map(x => x.file) : 0]);
  once(v.info, sig, () => [
    h('strong', {class: 'tt'}, c.script_title || c.title),
    tiles ? tileRow(c) : h('div', {class: 'chips6'}, subSteps(c).map(([t, k]) => h('span', {class: k}, t + (k === 'd' ? ' ✓' : '')))),
    h('div', {class: 'pl'}, h('span', null, doing), h('strong', null, pct(P))),
    h('span', {class: 'b4', 'aria-hidden': 'true'}, h('i', {style: `width:${pct(P)};background:${s.kind === 'you' ? 'var(--amb)' : s.kind === 'bad' ? 'var(--red)' : s.kind === 'wait' ? 'var(--dim)' : 'var(--teal)'}`})),
    h('div', {class: 'ft2'}, h('span', null, left), h('span', null, right))]);
}
function tileRow(c) {
  const n = Math.max((c.scenes || []).length, c.lines.length, 1);
  const byScene = new Map((c.imgs || []).map(x => [sceneOfImg(x.file), x]));
  const latest = (c.imgs || [])[0];
  const show = Math.min(n, 6);
  return h('div', {class: 'tiles5', 'aria-label': `장면 ${n}개 가운데 그림 ${byScene.size}장`}, Array.from({length: show}, (_, i) => {
    const im = byScene.get(i);
    const sc = (c.scenes || [])[i];
    if (im) return h('span', {class: latest && latest.file === im.file ? 'on' : ''}, h('img', {alt: '', src: fileOf(c.bid, c.id, im.file, im.t)}));
    if (sc && sc.visual === 'footage') return h('span', {class: 'mo ft', title: '대표님 영상 장면'});
    if (sc && sc.visual && sc.visual !== 'image') return h('span', {class: 'mo', title: '모션그래픽 장면'});
    return h('span', {class: 'empty'});
  }));
}

/* ---------------------------------------------------------------- 만드는 순서 */
function lvPar() {
  const cards = lvCards();
  const run = cards.filter(c => c.job && c.job.status === 'running');
  const queued = cards.filter(c => c.job && c.job.status === 'queued');
  const next = queued[0] || cards.find(c => !c.job && c.stage !== 'done' && c.states[c.stage] === 'idle' && c.auto && c.auto.on && !c.auto.hold);
  const t = c => `${bname(c.bid)} '${shortTitle(c, 14)}'`;
  once(R.lvPar, JSON.stringify([run.map(t), next ? t(next) : '', queued.length]), () => [
    h('span', {class: 'lb'}, '만드는 순서'),
    h('span', {class: 'tx'}, run.length ? ['지금 ', h('strong', null, run.map(t).join(', '))] : '지금 돌고 있는 일이 없어요',
      next ? [' · 다음 차례 ', h('strong', null, t(next)), ' — 앞의 일이 끝나면 바로 시작해요'] : null,
      queued.length > 1 ? ` · 기다리는 일 ${queued.length}개` : null),
    h('span', {class: 'r'}, 'PC 한 대에서 무거운 일은 한 번에 하나씩 해요')]);
}

/* ---------------------------------------------------------------- 제작 라인 · 채널별 9단계 + AI 작업 기록 */
const LANE_LOOK = {
  ch02: ['#17221D', '#4CC38A', '#DFF5EA', '#8FC9A6'],
  main: ['#231B15', '#F0A36C', '#F8E3D3', '#D9AE8E'],
};
function laneCells(bid) {
  const st = S.st[bid] || {};
  const cards = cardsOf(bid);
  const jobs = st.jobs || [];
  const cell = (t, p, k, card) => ({t, p, k, card});
  const out = [];
  const r = jobs.find(j => j.kind === 'research' && ['queued', 'running'].includes(j.status));
  const reps = st.reports || [];
  out.push(r ? cell('조사 중', pct(r.progress), 'run') : reps.length ? cell('✓', md(reps.map(x => x.created_at || '').sort().pop()), 'done') : cell('', '', 'none'));
  const d = st.direction || {};
  const busy = (st.meetings || []).some(m => m.busy);
  out.push(busy ? cell('회의 중', '답 쓰는 중', 'run') : d.confirmed ? cell('✓ 확정', '', 'done')
    : (st.meetings || []).length ? cell('확정', '기다림', 'you') : cell('', '', 'none'));
  for (const keys of [MAKE_KEYS, ['schedule']]) {          // 0.5.2: ③ 제작(기획~검사)과 ④ 올리기
    const here = cards.filter(c => keys.includes(c.stage));
    if (!here.length) { out.push(cell('', '', 'none')); continue; }
    const c = here.find(x => cardJobIn(bid, x.id) && cardJobIn(bid, x.id).status === 'running') || here.find(x => statusOf(x).kind === 'you') || here[0];
    const s = statusOf(c), jj = cardJobIn(bid, c.id);
    const name = shortTitle(c, 6) + (here.length > 1 ? ` 외 ${here.length - 1}` : '');
    const p = jj && jj.status === 'running' ? `${keys.length > 1 ? SUB_KO[c.stage] + ' ' : ''}${pct(jj.progress)}` : jj ? '대기' : s.kind === 'you' ? '확인' : s.kind === 'bad' ? '멈춤' : '대기';
    out.push(cell(name, p, s.kind === 'run' ? 'run' : s.kind === 'you' ? 'you' : s.kind === 'bad' ? 'bad' : 'wait', c));
  }
  const week = Date.now() - 7 * 86400000;
  const up = cards.filter(c => c.youtube_url && c.publish_at && new Date(c.publish_at).getTime() > week)
    .sort((a, b) => String(b.publish_at).localeCompare(String(a.publish_at)));
  if (up.length) {
    const days = Math.max(1, Math.ceil((Date.now() - new Date(up[0].publish_at).getTime()) / 86400000));
    out.push(cell(shortTitle(up[0], 6) + (up.length > 1 ? ` 외 ${up.length - 1}` : ''), new Date(up[0].publish_at).getTime() > Date.now() ? '공개 전' : `${days}일째`, 'care', up[0]));
  } else out.push(cell('', '', 'none'));
  return out;
}
function lvLanes() {
  const ids = scopeIds();
  const rows = ids.map(bid => {
    const cards = cardsOf(bid).filter(c => c.stage !== 'done');
    const avg = cards.length ? cards.reduce((a, c) => a + progressOf(c), 0) / cards.length : 0;
    return {bid, avg, cells: laneCells(bid)};
  });
  const evs = ids.flatMap(b => S.ev[b] || []).sort((a, b) => b.t - a.t).slice(0, 6);
  const sig = JSON.stringify([rows.map(r => [r.bid, Math.round(r.avg * 100), r.cells.map(c => [c.t, c.p, c.k])]), evs.map(e => e.bid + e.seq)]);
  once(R.lvLanes, sig, () => [
    h('div', {class: 'hh'}, h('h2', {id: 'lane-title'}, '제작 라인 · 채널별 5단계'), h('span', null, '칸마다 그 단계에 있는 영상과 진행률 · 채널끼리 섞이지 않아요')),
    h('div', {style: 'overflow-x:auto'}, h('div', {class: 'lgrid'},
      h('span'), STAGE9.map(s => h('span', {class: 'h'}, `${s.no} ${s.name}`)),
      rows.map(r => {
        const lk = LANE_LOOK[r.bid] || ['#1E1E22', bcolor(r.bid), '#EDEDEF', '#B4B4BB'];
        return [h('span', {class: 'who', style: `background:${lk[0]};box-shadow:inset 3px 0 0 ${lk[1]}`},
            h('strong', {style: `color:${lk[2]}`}, bname(r.bid)), h('span', {style: `color:${lk[3]}`}, `진행 ${pct(r.avg)}`)),
          r.cells.map(c => c.card
            ? h('button', {type: 'button', class: 'c ' + c.k, title: c.card.script_title || c.card.title, onclick: () => openCard(c.card.id, r.bid)}, h('span', null, c.t), h('strong', null, c.p))
            : h('span', {class: 'c ' + (c.k === 'none' ? '' : c.k)}, h('span', null, c.t), c.p ? h('strong', null, c.p) : null))];
      }))),
    h('ol', {class: 'alog', 'aria-label': 'AI 작업 기록'}, evs.length ? evs.map(e => h('li', null, h('span', {class: 't'}, hms(e.t)),
      h('span', {class: 'c', style: `color:${bcolor(e.bid)}`}, bname(e.bid)), h('span', {class: 'm' + (e.level === 'error' ? ' err' : e.level === 'ok' ? ' ok' : '')}, e.text)))
      : h('li', null, h('span', {class: 'm'}, '아직 기록이 없어요.')))]);
}

/* ---------------------------------------------------------------- 채널별 대화방(그 채널 회의방과 같은 대화) */
function chatBid() {
  const ids = bundleIds();
  if (S.scope !== 'all' && ids.includes(S.scope)) S.chatBid = S.scope;
  if (!ids.includes(S.chatBid)) S.chatBid = ids[0];
  return S.chatBid;
}
function chatOf(bid) { return S.chat[bid] || (S.chat[bid] = {mid: '', rev: -1, data: null, loading: false, armed: ''}); }
async function chatLoad(bid, force) {
  const C = chatOf(bid);
  const row = (((S.st[bid] || {}).meetings) || [])[0];
  if (!row) { C.mid = ''; C.data = null; return; }
  if (!force && C.mid === row.id && C.rev === row.rev && C.data) return;
  if (C.loading) return;
  C.loading = true;
  try { C.data = await GET('/api/meeting/' + row.id, bid); C.mid = row.id; C.rev = row.rev; } catch (e) { /* 다음에 다시 */ }
  C.loading = false;
  if (S.tab === 'live') chatPaint();
}
function chatMount() {
  R.cTabs = h('div', {class: 'ctabs', role: 'tablist', 'aria-label': '채널별 대화방'});
  R.cMsgs = h('div', {class: 'cmsgs', 'aria-live': 'polite'});
  R.cIn = h('textarea', {rows: '2', 'aria-label': '바꿀 점 말하기'});
  R.cIn.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); chatSend(); } });
  R.cSend = h('button', {type: 'button', class: 'send', 'aria-label': '보내기', onclick: () => chatSend()}, '↑');
  add(R.lvChat, h('h2', {class: 'sr'}, '대화로 바꾸기'), R.cTabs, R.cMsgs, h('div', {class: 'cin'}, R.cIn, R.cSend));
}
function chatPaint() {
  if (!R.cTabs) return;
  const bid = chatBid();
  const C = chatOf(bid);
  const row = (((S.st[bid] || {}).meetings) || [])[0];
  if (row && (C.mid !== row.id || C.rev !== row.rev)) chatLoad(bid);
  if (!row && C.mid) { C.mid = ''; C.data = null; C.rev = -1; }        // 0.5.9: 회의를 다 지웠으면 비운다
  once(R.cTabs, JSON.stringify([bid, bundleIds(), bundleIds().map(b => (((S.st[b] || {}).meetings) || []).some(m => m.busy))]), () => bundleIds().map(b => {
    const busy = (((S.st[b] || {}).meetings) || []).some(m => m.busy);
    return h('button', {type: 'button', role: 'tab', 'aria-selected': String(b === bid), style: b === bid ? `box-shadow:inset 0 -2px 0 ${bcolor(b)}` : '',
      onclick: () => { S.chatBid = b; store('chatBid', b); chatPaint(); }},
      h('span', {class: 'dot', style: `background:${bcolor(b)}`, 'aria-hidden': 'true'}), `${bname(b)}방`,
      busy ? h('span', {class: 'n', style: `background:${bcolor(b)};color:#1A1208`, title: '답을 쓰는 중이에요'}, '…') : null);
  }));
  R.cIn.placeholder = `${bname(bid)}에서 바꿀 점을 말해 주세요. 회의방에 그대로 남고, 만드는 영상에도 바로 적용할 수 있어요`;
  const msgs = ((C.data && C.data.messages) || []).filter(m => m.role === 'user' || m.role === 'assistant' || m.role === 'system').slice(-10);
  const busy = !!(C.data && C.data.busy) || !!(row && row.busy);
  const d = (S.st[bid] || {}).direction || {};
  const lastUser = [...msgs].reverse().find(m => m.role === 'user');
  // 방금(30분 안에) 한 말만 만드는 영상에 적용할 수 있게 보여 준다(예전 회의 말을 다 만든 영상에 잘못 넣지 않게)
  const fresh = !!(lastUser && lastUser.at && Date.now() - new Date(lastUser.at).getTime() < 30 * 60 * 1000);
  const sig = JSON.stringify([bid, C.mid, C.rev, msgs.length, busy, d.version, d.confirmed, C.armed, !!S.live[bid], fresh]);
  const changed = once(R.cMsgs, sig, () => [
    h('span', {class: 'pill2'}, d.confirmed ? `${md(d.confirmed_at)} ${hm(d.confirmed_at)} 회의에서 정한 방향으로 만드는 중` : '아직 확정한 방향이 없어요 · 여기서 말하면 회의방에 남아요'),
    msgs.length ? msgs.map((m, i) => {
      if (m.role === 'user') return h('div', {class: 'bub me'}, String(m.text || '').slice(0, 800));
      if (m.role !== 'assistant') return h('div', {class: 'bub sys'}, String(m.text || '').slice(0, 300));
      const body = String(m.text || '').split('\n').filter(l => !l.trim().startsWith('[참고]')).join('\n');
      const last = i === msgs.length - 1;
      return h('div', {class: 'bub ai'}, h('span', {html: rich(body.length > 700 ? body.slice(0, 700) + '…' : body)}),
        pickButtons(m, bid), last && fresh && !busy ? applyBox(bid, lastUser.text) : null);
    }) : h('div', {class: 'bub sys'}, row ? '불러오는 중이에요…' : '아직 이 채널 회의가 없어요. 아래에 말하면 새 회의방을 열고 바로 답해요.'),
    busy ? h('div', {class: 'bub sys'}, '답을 쓰는 중이에요…') : null,
    h('button', {type: 'button', class: 'btn sm ghost', style: 'align-self:center', onclick: () => { useBundle(bid); S.meetingId = C.mid || null; go('meet'); }}, '회의실에서 크게 보기')]);
  if (changed) R.cMsgs.scrollTop = R.cMsgs.scrollHeight;
  if (changed) autoPick(bid, msgs);        // 0.7.3: 후보가 다 만들어지면 고르기 화면으로 바로
  R.cSend.disabled = busy;
}
function applyBox(bid, text) {
  const L = S.live[bid];
  const cards = ((L && L.cards) || []).filter(c => ['voice', 'edit'].includes(c.stage) && (c.scenes || []).length);
  const can = cards.filter(c => !c.job);                 // 장면·목소리, 편집 단계에서 지금 쉬고 있는 영상만
  const later = cards.filter(c => c.job);
  const made = ((L && L.cards) || []).filter(c => ['check', 'schedule'].includes(c.stage)).length;
  const C = chatOf(bid);
  return h('div', {class: 'apply'},
    h('strong', null, '지금 만드는 영상에도 적용'),
    can.length ? can.slice(0, 4).map(c => h('span', {class: 'ln'}, h('span', null, shortTitle(c, 18)), h('span', null, '장면 다시 짜기'))) : null,
    later.length ? h('span', {class: 'm'}, `만드는 중인 ${later.length}편은 지금 일이 끝난 뒤에 적용할 수 있어요`) : null,
    made ? h('span', {class: 'm'}, `다 만든 ${made}편은 편집실에서 고쳐요(영상을 누르면 열려요)`) : null,
    !can.length && !later.length && !made ? h('span', {class: 'm'}, '장면을 짜는 중인 영상이 없어요. 회의에서 정한 것은 다음 영상부터 적용돼요') : null,
    can.length ? h('div', {class: 'row', style: 'gap:6px'},
      h('button', {type: 'button', class: 'btn sm ' + (C.armed ? 'amb' : 'pri'), onclick: () => applyTalk(bid, can, text)},
        C.armed ? '한 번 더 누르면 적용' : `${can.length}편에 이 말대로 적용`)) : null);
}
async function applyTalk(bid, cards, text) {
  const C = chatOf(bid);
  if (!C.armed) { C.armed = '1'; chatPaint(); setTimeout(() => { C.armed = ''; chatPaint(); }, 6000); return; }
  C.armed = '';
  let ok = 0; const errs = [];
  for (const c of cards) {
    try { await POST(`/api/projects/${c.id}/talk`, {text}, bid); ok++; } catch (e) { errs.push(`${shortTitle(c, 10)}: ${e.message}`); }
  }
  if (ok) toast(`${ok}편에 적용하기 시작했어요. 장면을 다시 짜고 미리 보기를 새로 만들어요`, 'ok');
  if (errs.length) toast(errs.join(' / '), 'bad');
  pollLive(); poll();
}
async function chatSend() {
  const bid = chatBid();
  const text = R.cIn.value.trim();
  if (!text) return;
  const C = chatOf(bid);
  R.cIn.value = ''; R.cSend.disabled = true;
  try {
    const rows = ((S.st[bid] || {}).meetings) || [];
    let mid = (rows.some(m => m.id === C.mid) ? C.mid : '') || (rows[0] || {}).id;   // 0.5.9: 지운 회의에는 보내지 않는다
    if (!mid) { const m = await POST('/api/meeting/new', {report_id: ''}, bid); mid = m && m.id; }
    if (!mid) throw new Error('회의방을 열지 못했어요.');
    if (C.data && C.mid === mid) { C.data.messages = (C.data.messages || []).concat([{role: 'user', text}]); C.data.busy = true; }
    await POST(`/api/meeting/${mid}/say`, {text}, bid);
    C.mid = mid; C.rev = -1;
    await poll();
    chatLoad(bid, true);
  } catch (e) { R.cIn.value = text; toast(e.message, 'bad'); }
  R.cSend.disabled = false;
  chatPaint();
}
