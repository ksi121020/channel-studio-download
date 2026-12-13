/* 채널 스튜디오 0.7.3 · 고르기 화면(목소리·배경음악·소리 크기·자막 모양·장면 화면·썸네일)
   대화창(편집실·회의방·실시간 화면)에 "목소리 더 젊게", "음악 신나는 걸로", "자막 크게"처럼 말씀하시면
   프로그램이 후보를 3개쯤 실제로 만들어 두고, 다 되면 이 화면이 열려요. 듣고(보고) 고르시면 그걸로 영상을 다시 만들어요.
   (2026-12-11 대표님: "3개 정도 뽑아서 그 페이지로 옮겨서 듣게 하고 선택하게 하면 그걸로 영상 만들면 되잖아")
   0.7.8: 썸네일은 새 후보를 실제로 짜고 그려서 보여 드려요('다른 후보 보기'도 진짜 새 후보). 고르시면 그 썸네일로 바꿔요. */
'use strict';

const PK = {el: null, bid: '', ref: '', id: '', k: null, timer: 0, busy: false, targets: null};
const PICK_SEEN_KEY = 'picksSeen';

function pickSeen() {
  try { return JSON.parse(store(PICK_SEEN_KEY) || '[]'); } catch (e) { return []; }
}
function pickMarkSeen(key) {
  const seen = pickSeen().filter(x => x !== key);
  seen.push(key);
  store(PICK_SEEN_KEY, JSON.stringify(seen.slice(-80)));
}

/* 대화 말풍선 아래 단추: 고르기 화면 열기 · 앞으로도 이렇게 */
function pickButtons(m, bid) {
  const row = [];
  if (m && m.pick && m.pick.ref && m.pick.id) {
    const listen = ['voice', 'music', 'music_level', 'orig_level', 'sfx_level'].includes(m.pick.kind);
    row.push(h('button', {type: 'button', class: 'btn sm pri', onclick: () => openPick(bid, m.pick.ref, m.pick.id)},
      listen ? '🎧 듣고 고르기' : '👀 보고 고르기'));
  }
  if (m && m.keep && m.keep.pid) {
    row.push(h('button', {type: 'button', class: 'btn sm', title: '이 영상에서 바꾼 자막 모양·소리 크기를 앞으로 만드는 영상에도 써요',
      onclick: () => act(() => POST(`/api/projects/${m.keep.pid}/look/keep`, {what: m.keep.what || ''}, bid), '앞으로 만드는 영상도 이렇게 해요')},
    '앞으로 만드는 영상도 이렇게'));
  }
  return row.length ? h('div', {class: 'pkbtns'}, row) : null;
}

/* 새 고르기가 생기면 그 화면으로 바로 옮겨 드린다(한 기기에서 한 번만, 15분 안에 생긴 것만) */
function autoPick(bid, msgs) {
  if (PK.el && !PK.el.classList.contains('hide')) return;
  const recent = (msgs || []).slice(-4).reverse();
  const m = recent.find(x => x && x.pick && x.pick.id);
  if (!m) return;
  const key = `${m.pick.ref}/${m.pick.id}`;
  if (pickSeen().includes(key)) return;
  const at = Date.parse(m.at || '');
  if (!isFinite(at) || Date.now() - at > 15 * 60 * 1000) { pickMarkSeen(key); return; }
  pickMarkSeen(key);
  openPick(bid, m.pick.ref, m.pick.id);
}

function pickShell() {
  if (PK.el) return PK.el;
  PK.el = h('div', {class: 'pkov hide', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'pk-title'});
  PK.el.addEventListener('click', e => { if (e.target === PK.el) closePick(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && PK.el && !PK.el.classList.contains('hide')) closePick(); });
  document.body.appendChild(PK.el);
  return PK.el;
}

async function openPick(bid, ref, id) {
  pickShell();
  PK.bid = bid; PK.ref = ref; PK.id = id; PK.k = null; PK.targets = null;
  pickMarkSeen(`${ref}/${id}`);
  PK.el.classList.remove('hide');
  document.body.classList.add('pkopen');
  clear(PK.el, h('div', {class: 'pkbox'}, h('p', {class: 'muted'}, '후보를 불러오는 중이에요…')));
  await pickLoad();
}

function closePick() {
  if (!PK.el) return;
  for (const a of PK.el.querySelectorAll('audio')) { try { a.pause(); } catch (e) { /* 그대로 */ } }
  PK.el.classList.add('hide');
  document.body.classList.remove('pkopen');
  clearTimeout(PK.timer);
}

async function pickLoad() {
  clearTimeout(PK.timer);
  let k;
  try { k = await GET(`/api/picks/${PK.ref}/${PK.id}`, PK.bid); } catch (e) {
    clear(PK.el, h('div', {class: 'pkbox'}, h('p', null, e.message || String(e)),
      h('div', {class: 'pkfoot'}, h('button', {type: 'button', class: 'btn', onclick: closePick}, '닫기'))));
    return;
  }
  PK.k = k;
  if (PK.targets === null) PK.targets = new Set(k.targets || []);
  pickPaint();
  if (k.status === 'making') PK.timer = setTimeout(pickLoad, 2000);
}

function pickPaint() {
  const k = PK.k;
  if (!k || !PK.el) return;
  const listen = !!k.listen;
  const media = (o, label) => {
    if (o.file) {
      const a = h('audio', {controls: true, preload: 'none', src: fileOf(PK.bid, PK.ref, o.file, k.ready_at || k.at), 'aria-label': label});
      a.addEventListener('play', () => { for (const x of PK.el.querySelectorAll('audio')) if (x !== a) x.pause(); });
      return a;
    }
    if (o.image) {
      const src = fileOf(PK.bid, PK.ref, o.image, k.ready_at || k.at);
      return h('a', {href: src, target: '_blank', rel: 'noopener', class: 'pkimg', title: '크게 보기'}, h('img', {alt: label, loading: 'lazy', src}));
    }
    return null;
  };
  const head = h('div', {class: 'pkhd'},
    h('div', null, h('h2', {id: 'pk-title'}, `${k.kind_ko || '후보'} 고르기`),
      h('p', {class: 'muted small'}, [k.video_title ? `'${k.video_title}'` : '', k.want ? `바라신 것: ${k.want}` : ''].filter(Boolean).join(' · '))),
    h('button', {type: 'button', class: 'btn ghost', 'aria-label': '닫기', onclick: closePick}, '✕'));
  let body;
  if (k.status === 'making') {
    body = h('div', {class: 'pkwait'}, h('span', {class: 'spin', 'aria-hidden': 'true'}),
      h('p', null, `${k.kind_ko} 후보를 실제로 만드는 중이에요. ${listen ? '목소리·소리는 읽히고 섞는 데 30초~1분쯤'
        : k.kind === 'thumb' ? '썸네일은 새로 짜고 그리는 데 1~2분쯤' : '그림으로 만드는 데 30초쯤'} 걸려요.`),
      h('p', {class: 'muted small'}, '이 화면을 닫아도 돼요. 다 되면 대화창에 "고르기" 단추가 생겨요.'));
  } else if (k.status === 'failed') {
    body = h('p', {class: 'pkwarn'}, `후보를 만들지 못했어요: ${k.note || ''}`);
  } else {
    const rows = [];
    if (k.current) {
      rows.push(h('div', {class: 'pkrow cur'},
        h('div', {class: 'pkmeta'}, h('b', null, k.current.label || '지금'), k.current.desc ? h('span', {class: 'muted small'}, k.current.desc) : null),
        media(k.current, k.current.label || '지금'),
        h('span', {class: 'tag'}, '지금')));
    }
    (k.options || []).forEach((o, i) => {
      const chosen = k.status === 'chosen' && k.chosen === i;
      rows.push(h('div', {class: 'pkrow' + (chosen ? ' on' : '')},
        h('div', {class: 'pkmeta'}, h('b', null, `${i + 1}. ${o.label || ''}`), o.desc ? h('span', {class: 'muted small'}, o.desc) : null),
        media(o, o.label || `${i + 1}번`),
        k.status === 'ready'
          ? h('button', {type: 'button', class: 'btn pri', disabled: PK.busy ? '' : null, onclick: () => pickChoose(i)}, '이걸로 할게요')
          : chosen ? h('span', {class: 'tag ok'}, '고름') : h('span')));
    });
    body = h('div', null, k.note ? h('p', {class: 'pkwarn small'}, k.note) : null,
      h('div', {class: 'pklist ' + (listen ? 'listen' : 'look')}, rows));
  }
  // 목소리: 새 목소리로 다시 만들 영상(고를 수 있게)
  let tg = null;
  if (k.kind === 'voice' && (k.targets || []).length && k.status === 'ready') {
    const cards = cardsOf(PK.bid);
    tg = h('fieldset', {class: 'pktg'}, h('legend', null, '새 목소리로 다시 만들 영상'),
      (k.targets || []).map(pid => {
        const c = cards.find(x => x.id === pid);
        const box = h('input', {type: 'checkbox', checked: PK.targets.has(pid) ? '' : null,
          onchange: e => { if (e.target.checked) PK.targets.add(pid); else PK.targets.delete(pid); }});
        return h('label', null, box, ' ', c ? (c.title || pid) : pid);
      }),
      h('p', {class: 'muted small'}, '고른 목소리는 이 채널 목소리가 돼요. 앞으로 만드는 영상도 이 목소리로 만들어요.'));
  }
  const foot = h('div', {class: 'pkfoot'},
    k.status === 'ready' ? h('button', {type: 'button', class: 'btn', disabled: PK.busy ? '' : null, onclick: pickAgain}, '다른 후보 보기') : null,
    k.status === 'ready' ? h('button', {type: 'button', class: 'btn ghost', onclick: pickSkip}, '그대로 둘게요') : null,
    h('button', {type: 'button', class: 'btn ghost', onclick: closePick}, '닫기'));
  clear(PK.el, h('div', {class: 'pkbox'}, head, body, tg, foot));
}

async function pickChoose(i) {
  if (PK.busy) return;
  PK.busy = true; pickPaint();
  try {
    const targets = PK.k && PK.k.kind === 'voice' ? [...(PK.targets || [])] : undefined;
    await POST(`/api/picks/${PK.ref}/${PK.id}/choose`, {option: i, targets}, PK.bid);
    toast(PK.k && PK.k.kind === 'thumb' ? '골랐어요. 이 썸네일로 바꿨어요' : '골랐어요. 그걸로 영상을 다시 만들어요', 'ok');
    closePick();
    poll();
  } catch (e) { toast(e.message || String(e), 'bad'); }
  PK.busy = false;
  if (PK.el && !PK.el.classList.contains('hide')) pickLoad();
}

async function pickAgain() {
  if (PK.busy) return;
  PK.busy = true;
  try {
    const k = await POST(`/api/picks/${PK.ref}/${PK.id}/again`, {}, PK.bid);
    PK.busy = false;
    if (k && k.id) { await openPick(PK.bid, PK.ref, k.id); return; }
  } catch (e) { toast(e.message || String(e), 'bad'); }
  PK.busy = false;
}

async function pickSkip() {
  try { await POST(`/api/picks/${PK.ref}/${PK.id}/skip`, {}, PK.bid); } catch (e) { /* 닫기만 */ }
  closePick();
}
