/* 채널 스튜디오 0.7.6 · 영상 목록 정리
   2026-12-13 대표님: "지금 영상 만들어진게 너무 복잡해. 날짜별로 기간별로 롱폼 숏폼 또 롱폼에서 나온 숏츠 맞게 정리해서
   볼수있게 개선해봐"
   - 큰 화면 '영상 목록'(휴대폰은 아래 '영상' 탭, PC는 왼쪽 목록 머리의 '크게 보기'와 보기 메뉴):
     기간(오늘 · 이번 주 · 지난주 · 이번 달 · 지난달 · 날짜 고르기) · 종류(롱폼 · 쇼츠 · 롱폼에서 뽑은 쇼츠) ·
     날짜 기준(공개일 · 만든 날)을 골라 날짜별로 묶어 본다. 같은 날에 있는 롱폼과 거기서 뽑은 쇼츠는 붙여서 보여 주고,
     '롱폼'을 고르면 롱폼마다 거기서 뽑은 쇼츠를 아래에 모두 붙인다. 보관한 영상도 볼 수 있다(기본은 예전처럼 뺀다).
   - 왼쪽 영상 목록(PC): 만드는 중인 영상은 예전 순서 그대로 맨 위, 다 만든 영상은 날짜별로 묶는다. 위에 종류 단추.
   - 위쪽 vm 함수(정리 규칙)는 화면 없이도 돈다(시험이 node 로 돌려 본다). 화면 부분은 app.js 다음에 읽는다. */
'use strict';

const VM_KINDS = [['all', '전체'], ['long', '롱폼'], ['short', '쇼츠'], ['fromlong', '롱폼에서 뽑은 쇼츠']];
const VM_PERIODS = [['all', '전체'], ['today', '오늘'], ['week', '이번 주'], ['lastweek', '지난주'], ['month', '이번 달'],
  ['lastmonth', '지난달'], ['pick', '날짜 고르기']];
const VM_BASES = [['pub', '공개일 기준'], ['made', '만든 날 기준']];
const VM_DOW = ['일', '월', '화', '수', '목', '금', '토'];

/* ---------------------------------------------------------------- 정리 규칙(화면 없이 돈다) */
function vmKind(c) { return c.shape === 'long' ? 'long' : c.parent ? 'fromlong' : 'short'; }
function vmParse(s) {                 // ISO 시각, 또는 'YYYY-MM-DD'(이 기기 시각으로 그날 0시)
  if (!s) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s).trim());
  const d = m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(String(s));
  return isNaN(d.getTime()) ? null : d;
}
function vmDay(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; }
function vmAddDays(d, n) { return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n); }
/* 그 영상을 어느 날에 둘지.
   공개일 기준: 유튜브 공개(예약) 시각 → 회의에서 정한 올릴 날(계획) → 없음 · 만든 날 기준: 영상 카드를 만든 때 */
function vmWhen(c, basis, now) {
  if (basis === 'made') {
    const at = vmParse(c.created_at) || vmParse(c.updated_at);
    return {at, what: at ? 'made' : 'none'};
  }
  const p = vmParse(c.publish_at);
  if (p) return {at: p, what: p > now ? 'sched' : 'pub'};
  const plan = vmParse(c.plan_date);
  if (plan) return {at: plan, what: 'plan'};
  return {at: null, what: 'none'};
}
/* 기간 [시작, 끝). 이 기기 시각(한국) 기준, 주는 월요일부터. 전체는 null */
function vmRange(period, now, pick) {
  const day0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const mon = vmAddDays(day0, -((day0.getDay() + 6) % 7));
  if (period === 'today') return [day0, vmAddDays(day0, 1)];
  if (period === 'week') return [mon, vmAddDays(mon, 7)];
  if (period === 'lastweek') return [vmAddDays(mon, -7), mon];
  if (period === 'month') return [new Date(day0.getFullYear(), day0.getMonth(), 1), new Date(day0.getFullYear(), day0.getMonth() + 1, 1)];
  if (period === 'lastmonth') return [new Date(day0.getFullYear(), day0.getMonth() - 1, 1), new Date(day0.getFullYear(), day0.getMonth(), 1)];
  if (period === 'pick') {
    let a = vmParse(pick && pick.from), b = vmParse(pick && pick.to);
    if (a && b && a > b) [a, b] = [b, a];          // 거꾸로 골라도 그 사이
    if (!a && !b) return null;
    return [a ? vmAddDays(a, 0) : null, b ? vmAddDays(b, 1) : null];
  }
  return null;
}
function vmIn(at, range) { return !range || (!!at && (!range[0] || at >= range[0]) && (!range[1] || at < range[1])); }
/* 날짜별로 정리한다.
   cards: 고른 채널의 영상 카드 전부(보관한 것 포함, 카드마다 bid). opt: {kind, period, basis, pick: {from, to}, archived, only}
     only: 묶을 카드만 고르는 함수(왼쪽 목록은 다 만든 영상만). 롱폼 이름·뽑은 쇼츠 수는 only 와 상관없이 전부에서 찾는다.
   돌려주는 것: {groups: [{key: 'YYYY-MM-DD' | 'none', rows}], list(보여 주는 카드), counts(이 기간 종류별 수),
     pcounts(이 종류 기간별 수), hidden(날짜가 없어서 이 기간에 못 넣은 수)}
   row: {c, w, child?(같은 날 롱폼 밑), from?(뽑아 온 롱폼 카드 · null 이면 롱폼 카드가 없음), nkids?(롱폼이 뽑은 쇼츠 수),
     kids?([{c, w}] '롱폼'을 골랐을 때 그 롱폼에서 뽑은 쇼츠 전부)} 또는 {head(롱폼 카드|null), bid, n}(뽑은 쇼츠 묶음 머리) */
function vmOrganize(cards, opt, now) {
  const o = Object.assign({kind: 'all', period: 'all', basis: 'pub', pick: null, archived: false, only: null}, opt || {});
  const byKey = new Map(cards.map(c => [c.bid + ':' + c.id, c]));
  const parentOf = c => (c.parent && byKey.get(c.bid + ':' + c.parent)) || null;
  const base = cards.filter(c => o.archived || !c.archived);
  const W = new Map(base.map(c => [c, vmWhen(c, o.basis, now)]));
  const pool = o.only ? base.filter(o.only) : base;
  const kindOk = c => o.kind === 'all' || vmKind(c) === o.kind;
  const range = vmRange(o.period, now, o.pick);
  const inPeriod = pool.filter(c => vmIn(W.get(c).at, range));
  const counts = {all: inPeriod.length, long: 0, short: 0, fromlong: 0};
  inPeriod.forEach(c => { counts[vmKind(c)] += 1; });
  const pcounts = {};
  for (const [p] of VM_PERIODS) {
    if (p === 'pick') continue;
    const r = vmRange(p, now);
    pcounts[p] = pool.filter(c => kindOk(c) && vmIn(W.get(c).at, r)).length;
  }
  const list = inPeriod.filter(kindOk);
  const hidden = range ? pool.filter(c => kindOk(c) && !W.get(c).at).length : 0;
  const t = c => { const w = W.get(c); return w && w.at ? w.at.getTime() : null; };
  const late = (x, y, up) => (x === y ? 0 : x === null ? 1 : y === null ? -1 : up ? x - y : y - x);   // 날짜 없는 것은 늘 뒤로
  const newest = (a, b) => late(t(a), t(b), false) || String(b.id).localeCompare(String(a.id));
  const oldest = (a, b) => late(t(a), t(b), true) || String(a.id).localeCompare(String(b.id));
  const kidsOf = c => base.filter(x => vmKind(x) === 'fromlong' && x.bid === c.bid && x.parent === c.id).sort(oldest);
  const byDay = new Map();
  for (const c of list) {
    const at = W.get(c).at, key = at ? vmDay(at) : 'none';
    if (!byDay.has(key)) byDay.set(key, []);
    byDay.get(key).push(c);
  }
  const keys = [...byDay.keys()].sort((a, b) => (a === 'none' ? -1 : b === 'none' ? 1 : b.localeCompare(a)));   // 날짜 없는 것 → 새 날짜부터
  const groups = keys.map(key => {
    const items = byDay.get(key).slice().sort(newest);
    const here = new Set(items.map(c => c.bid + ':' + c.id));
    const rows = [];
    if (o.kind === 'fromlong') {               // 같은 롱폼에서 뽑은 쇼츠끼리 묶고, 묶음 머리에 그 롱폼
      const packs = new Map();
      for (const c of items) {
        const pk = c.bid + ':' + c.parent;
        if (!packs.has(pk)) packs.set(pk, []);
        packs.get(pk).push(c);
      }
      for (const list2 of packs.values()) {
        rows.push({head: parentOf(list2[0]), bid: list2[0].bid, n: list2.length});
        list2.slice().sort(oldest).forEach(c => rows.push({c, w: W.get(c), child: true}));
      }
      return {key, rows};
    }
    for (const c of items) {
      const k = vmKind(c);
      if (k === 'fromlong') {
        const p = parentOf(c);
        if (o.kind === 'all' && p && here.has(p.bid + ':' + p.id)) continue;   // 같은 날 롱폼 밑에 붙인다
        rows.push({c, w: W.get(c), from: p});
      } else if (k === 'long') {
        const kids = kidsOf(c);
        if (o.kind === 'long') rows.push({c, w: W.get(c), nkids: kids.length, kids: kids.map(x => ({c: x, w: W.get(x)}))});
        else {
          rows.push({c, w: W.get(c), nkids: kids.length});
          kids.filter(x => here.has(x.bid + ':' + x.id)).forEach(x => rows.push({c: x, w: W.get(x), child: true}));
        }
      } else rows.push({c, w: W.get(c)});
    }
    return {key, rows};
  });
  return {groups, list, counts, pcounts, hidden};
}
if (typeof module !== 'undefined' && module.exports) module.exports = {vmKind, vmParse, vmDay, vmWhen, vmRange, vmIn, vmOrganize, VM_KINDS, VM_PERIODS};

/* ---------------------------------------------------------------- 화면 */
const VM_SHORT = {all: '전체', long: '롱폼', short: '쇼츠', fromlong: '롱폼 쇼츠'};     // 좁은 왼쪽 목록에 쓰는 짧은 이름
const VM_TAG = {long: '롱폼', short: '쇼츠', fromlong: '롱폼에서 뽑은 쇼츠'};
function vmCards(bids) {              // 고른 채널(전체면 모든 채널)의 카드. 보관한 것도 넣어 두고 정리할 때 고른다
  return (bids || scopeIds()).flatMap(bid => (((S.st[bid] || {}).projects) || []).map(p => ({...p, bid})));
}
function vmRanked(cards) {            // 예전 왼쪽 목록 순서: 하는 중 → 차례 → 대기 → 끝, 그 안에서 최근에 바뀐 것
  const rank = c => { const j = cardJobIn(c.bid, c.id); return j && j.status === 'running' ? 0 : j ? 1 : c.stage !== 'done' ? 2 : 3; };
  return cards.slice().sort((a, b) => rank(a) - rank(b) || String(b.updated_at).localeCompare(String(a.updated_at)));
}
function vmOpt() { const v = S.vm; return {kind: v.kind, period: v.period, basis: v.basis, pick: {from: v.from, to: v.to}, archived: v.archived}; }
function vmSet(k, val) {
  S.vm[k] = val;
  store('vm.' + k, typeof val === 'boolean' ? (val ? '1' : '') : val);
  paint();
}
function vmTitle(c) { return (c && (c.script_title || c.title)) || ''; }
function vmCut(s, n) { s = String(s || ''); return s.length > n ? s.slice(0, n - 1) + '…' : s; }
function vmHm(d) { return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; }
function vmWhenText(w, full) {          // 영상 옆에 적는 때(날짜 줄 아래에서는 시각만, 롱폼 밑 쇼츠 줄은 날짜까지)
  if (!w || !w.at) return '';
  const d = full ? `${w.at.getMonth() + 1}/${w.at.getDate()} ` : '';
  if (w.what === 'plan') return `${d}올릴 계획`;
  return `${d}${vmHm(w.at)} ${{pub: '공개', sched: '공개 예약', made: '만듦'}[w.what] || ''}`.trim();
}
function vmDayLabel(key, now, basis, brief) {
  if (key === 'none') return basis === 'made' ? '만든 때를 모르는 영상' : brief ? '올릴 날 안 정함' : '아직 올릴 날이 안 정해진 영상';
  const d = vmParse(key);
  const diff = Math.round((d - new Date(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000);
  const rel = {0: '오늘', '-1': '어제', 1: '내일'}[diff] || '';
  const y = d.getFullYear() !== now.getFullYear() ? `${d.getFullYear()}년 ` : '';
  return `${y}${d.getMonth() + 1}월 ${d.getDate()}일 (${VM_DOW[d.getDay()]})` + (rel ? ` · ${rel}` : '');
}
function vmPeriodText(v) {
  if (v.period !== 'pick') return (VM_PERIODS.find(([k]) => k === v.period) || [])[1] || '전체';
  if (!v.from && !v.to) return '날짜 고르기(아직 안 고름 · 전체)';
  const f = s => { const d = vmParse(s); return d ? `${d.getMonth() + 1}/${d.getDate()}` : ''; };
  let a = v.from, b = v.to;
  if (a && b && a > b) [a, b] = [b, a];
  return `${a ? f(a) : '처음'} ~ ${b ? f(b) : '앞으로'}`;
}
function vmFromText(row, brief) {
  if (row.from) return brief ? `↳ ‘${vmCut(vmTitle(row.from), 16)}’에서` : `↳ 롱폼 ‘${vmCut(vmTitle(row.from), 30)}’에서 뽑았어요`;
  return brief ? '↳ 롱폼에서 뽑음' : '↳ 롱폼에서 뽑았어요(그 롱폼 카드는 지금 없어요)';
}
function vmKidsOf(all, c) { return all.filter(x => !x.archived && vmKind(x) === 'fromlong' && x.bid === c.bid && x.parent === c.id).length; }
function vmChips(label, list, cur, pick, counts, cls) {
  return h('div', {class: 'vmchips' + (cls ? ' ' + cls : ''), role: 'group', 'aria-label': label},
    list.map(([k, name]) => h('button', {type: 'button', class: cur === k ? 'on' : '', 'aria-pressed': String(cur === k),
      title: cls === 'side' ? name : null, onclick: () => pick(k)},
      cls === 'side' ? VM_SHORT[k] : name, counts && counts[k] !== undefined ? h('small', null, counts[k]) : null)));
}
/* 큰 화면 영상 한 줄 */
function vmItem(row) {
  const c = row.c, k = vmKind(c), s = statusOf(c), p = progressOf(c);
  const tags = [h('span', {class: 'tag vk ' + k}, VM_TAG[k]),
    c.own ? h('span', {class: 'tag'}, '내 영상') : null,
    row.nkids ? h('span', {class: 'tag'}, `뽑은 쇼츠 ${row.nkids}편`) : null,
    c.auto && c.auto.on && c.stage !== 'done' ? h('span', {class: 'tag teal'}, '자동') : null,
    c.archived ? h('span', {class: 'tag'}, '보관함') : null,
    c.upload_warn ? h('span', {class: 'tag bad'}, c.upload_warn === 'publish' ? '⚠ 예약 안 걸림' : '⚠ 썸네일 못 올림') : null].filter(Boolean);
  return h('button', {type: 'button', class: 'vi vmi' + (row.child ? ' child' : ''), onclick: () => openCard(c.id, c.bid)},
    h('span', {class: 'th' + (c.shape === 'long' ? ' wide' : ''), style: `color:${bcolor(c.bid)}`},
      c.thumb ? h('img', {alt: '', loading: 'lazy', src: fileOf(c.bid, c.id, c.thumb, c.thumb_at)}) : bname(c.bid).slice(0, 1)),
    h('span', {class: 'tx'},
      h('span', {class: 'l1'}, h('span', {class: 'dot', style: `background:${bcolor(c.bid)}`, 'aria-hidden': 'true'}), bname(c.bid),
        h('b', null, vmWhenText(row.w, false))),
      h('span', {class: 'tt'}, vmTitle(c)),
      'from' in row ? h('span', {class: 'from'}, vmFromText(row, false)) : null,
      c.stage !== 'done' ? h('span', {class: 'bar3'}, h('i', {style: `width:${pct(p)};background:${s.kind === 'wait' ? 'var(--dim)' : s.kind === 'you' ? 'var(--amb)' : s.kind === 'bad' ? 'var(--red)' : 'var(--teal)'}`})) : null,
      h('span', {class: 'st', style: `color:${ST_COLOR[s.kind]}`}, s.text),
      h('span', {class: 'tags'}, tags)));
}
/* '롱폼'을 골랐을 때 롱폼 아래에 붙이는, 그 롱폼에서 뽑은 쇼츠 */
function vmNest(kids) {
  if (!kids.length) return h('div', {class: 'vmnest'}, h('div', {class: 'hd'}, '이 롱폼에서 뽑은 쇼츠는 아직 없어요'));
  return h('div', {class: 'vmnest'}, h('div', {class: 'hd'}, `이 롱폼에서 뽑은 쇼츠 ${kids.length}편`),
    h('ul', null, kids.map(({c, w}) => {
      const s = statusOf(c);
      return h('li', null, h('button', {type: 'button', class: 'vmn', onclick: () => openCard(c.id, c.bid)},
        h('span', {class: 'w mono'}, vmWhenText(w, true) || '날짜 없음'), h('span', {class: 't'}, vmTitle(c)),
        h('span', {class: 's', style: `color:${ST_COLOR[s.kind]}`}, s.text)));
    })));
}
/* '롱폼에서 뽑은 쇼츠'를 골랐을 때 묶음 머리(누르면 그 롱폼을 연다) */
function vmHead(row, brief) {
  const dot = h('span', {class: 'dot', style: `background:${bcolor(row.bid)}`, 'aria-hidden': 'true'});
  const n = h('span', {class: 'n'}, `${row.n}편`);
  if (!row.head) return h('div', {class: 'vmhead gone'}, dot, h('span', {class: 't'}, '롱폼(카드가 지금 없어요)에서 뽑은 쇼츠'), n);
  return h('button', {type: 'button', class: 'vmhead', title: '눌러서 이 롱폼 열기', onclick: () => openCard(row.head.id, row.head.bid)},
    dot, h('span', {class: 't'}, `롱폼 ‘${vmCut(vmTitle(row.head), brief ? 18 : 40)}’에서 뽑은 쇼츠`), n);
}
function vmRowSig(r) {
  if (!r.c) return ['h', r.head ? r.head.id + ':' + r.head.rev : '-', r.n];
  return [r.c.bid, r.c.id, r.c.rev, statusOf(r.c).text, Math.round(progressOf(r.c) * 100), r.c.thumb, r.c.thumb_at, r.w && r.w.what,
    r.child ? 1 : 0, 'from' in r ? (r.from ? r.from.id + vmTitle(r.from) : '-') : '', r.nkids || 0,
    (r.kids || []).map(x => [x.c.id, x.c.rev, statusOf(x.c).text, x.w && x.w.what])];
}

/* 큰 화면 '영상 목록' */
function vmBody(res, now, total) {
  const v = S.vm;
  const up = res.list.filter(c => c.youtube_url).length, making = res.list.filter(c => c.stage !== 'done').length;
  const sum = h('p', {class: 'vmsum'},
    h('b', null, `${vmPeriodText(v)} · ${res.list.length}편`), ` (${(VM_BASES.find(([k]) => k === v.basis) || [])[1]})`,
    res.list.length ? ` · 올린 영상 ${up}편 · 만드는 중 ${making}편` : '',
    res.hidden ? ` · ${v.basis === 'made' ? '만든 때를 모르는' : '올릴 날이 아직 없는'} 영상 ${res.hidden}편은 '전체'에서 보여요` : '');
  if (!res.groups.length) {
    return [sum, h('div', {class: 'empty'}, total ? '고른 기간·종류에 맞는 영상이 없어요. 위에서 기간이나 종류를 바꿔 보세요.'
      : '아직 영상이 없어요. 회의실에서 확정하면 여기에 생겨요.')];
  }
  return [sum, res.groups.map(g => h('section', {class: 'vmg', 'aria-label': vmDayLabel(g.key, now, v.basis)},
    h('h3', {class: 'vmgh'}, vmDayLabel(g.key, now, v.basis), h('span', null, `${g.rows.filter(r => r.c).length}편`)),
    h('div', {class: 'vlist'}, g.rows.map(r => !r.c ? vmHead(r, false)
      : r.kids ? h('div', {class: 'vmfam'}, vmItem(r), vmNest(r.kids)) : vmItem(r)))))];
}
function vmPaintPage() {
  if (!R.vmBody || !R.page.contains(R.vmBody)) return;
  const now = new Date(), v = S.vm;
  const all = vmCards();
  const res = vmOrganize(all, vmOpt(), now);
  const nArch = all.filter(c => c.archived).length;
  const total = all.filter(c => v.archived || !c.archived).length;
  const who = S.scope === 'all' ? (bundleIds().length > 1 ? '모든 채널' : '') : bname(S.scope);
  once(R.vmHead, JSON.stringify([who, total]), () => [
    h('h1', null, '영상 목록'),
    h('span', {class: 'd'}, '날짜 · 기간 · 종류(롱폼 · 쇼츠 · 롱폼에서 뽑은 쇼츠)로 골라 봐요'),
    h('span', {class: 'r'}, `${who} ${total}편`.trim())]);
  once(R.vmBar, JSON.stringify([v, res.counts, res.pcounts, nArch, vmDay(now)]), () => [
    h('div', {class: 'vmrow'}, h('span', {class: 'lb'}, '기간'), vmChips('기간 고르기', VM_PERIODS, v.period, p => vmSet('period', p), res.pcounts)),
    v.period === 'pick' ? h('div', {class: 'vmrow'}, h('span', {class: 'lb'}, ''), h('div', {class: 'vmpick'},
      h('input', {type: 'date', class: 'in sm', value: v.from, 'aria-label': '시작 날짜', onchange: e => vmSet('from', e.target.value)}),
      h('span', null, '~'),
      h('input', {type: 'date', class: 'in sm', value: v.to, 'aria-label': '끝 날짜', onchange: e => vmSet('to', e.target.value)}),
      v.from || v.to ? h('button', {type: 'button', class: 'btn sm ghost', onclick: () => { S.vm.from = ''; store('vm.from', ''); vmSet('to', ''); }}, '날짜 지우기') : null)) : null,
    h('div', {class: 'vmrow'}, h('span', {class: 'lb'}, '종류'), vmChips('종류 고르기', VM_KINDS, v.kind, k => vmSet('kind', k), res.counts)),
    h('div', {class: 'vmrow'}, h('span', {class: 'lb'}, '날짜'), vmChips('날짜 기준', VM_BASES, v.basis, b => vmSet('basis', b), null),
      nArch ? h('label', {class: 'vmarch'}, h('input', {type: 'checkbox', checked: v.archived, onchange: e => vmSet('archived', e.target.checked)}),
        `보관한 영상도 보기 (${nArch}편)`) : null)]);
  once(R.vmBody, JSON.stringify([v, vmDay(now), now.getHours(), total, res.hidden, res.groups.map(g => [g.key, g.rows.map(vmRowSig)])]),
    () => vmBody(res, now, total));
}

/* 왼쪽 영상 목록(PC · 편집실 왼쪽도): 만드는 중(예전 순서) + 다 만든 영상 날짜별 · 위에 종류 단추.
   cards: 보관 안 한 카드(예전 순서로 정렬해서 준다), all: 같은 채널 카드 전부(보관한 것 포함 · 롱폼 이름 찾기용) */
function vmSideParts(cards, all) {
  const now = new Date(), v = S.vm;
  const kindOk = c => v.kind === 'all' || vmKind(c) === v.kind;
  const counts = {all: cards.length, long: 0, short: 0, fromlong: 0};
  cards.forEach(c => { counts[vmKind(c)] += 1; });
  const making = cards.filter(c => c.stage !== 'done');
  const mk = making.filter(kindOk);
  const done = new Set(cards.filter(c => c.stage === 'done').map(c => c.bid + ':' + c.id));
  const res = vmOrganize(all, {kind: v.kind, basis: v.basis, only: c => done.has(c.bid + ':' + c.id)}, now);
  const byKey = new Map(all.map(c => [c.bid + ':' + c.id, c]));
  const optOf = c => {
    const k = vmKind(c);
    if (k === 'fromlong') return {from: byKey.get(c.bid + ':' + c.parent) || null};
    return k === 'long' ? {nkids: vmKidsOf(all, c)} : {};
  };
  const sideRow = r => !r.c ? vmHead(r, true) : videoItem(r.c, {child: r.child, from: 'from' in r ? r.from : undefined, nkids: r.nkids});
  const sig = [v.kind, v.basis, vmDay(now), now.getHours(),
    cards.map(c => [c.bid, c.id, c.rev, statusOf(c).text, Math.round(progressOf(c) * 100), c.thumb, c.thumb_at, c.parent,
      c.parent ? vmTitle(byKey.get(c.bid + ':' + c.parent)) : '']),
    res.groups.map(g => [g.key, g.rows.map(vmRowSig)])];
  const nodes = () => [
    cards.length ? vmChips('종류 고르기', VM_KINDS, v.kind, k => vmSet('kind', k), counts, 'side') : null,
    cards.length ? h('div', {class: 'vlist'},
      mk.length ? [h('div', {class: 'vmsh'}, h('b', null, '만드는 중'), h('span', null, `${mk.length}편`)), mk.map(c => videoItem(c, optOf(c)))] : null,
      res.groups.map(g => [h('div', {class: 'vmsh'}, h('b', null, vmDayLabel(g.key, now, v.basis, true)), h('span', null, `${g.rows.filter(r => r.c).length}편`)),
        g.rows.map(sideRow)]),
      !mk.length && !res.groups.length ? h('div', {class: 'empty'}, `${VM_TAG[v.kind] || ''} 영상이 아직 없어요.`) : null)
      : h('div', {class: 'empty'}, '아직 영상이 없어요. 회의실에서 확정하면 여기에 생겨요.')];
  return {sig, nodes, making};
}
function vmBigBtn() {
  return h('button', {type: 'button', class: 'vmbig', title: '날짜 · 기간 · 종류(롱폼 · 쇼츠 · 롱폼에서 뽑은 쇼츠)로 정리해서 크게 봐요',
    onclick: () => go('list')}, '크게 보기');
}
function vmSide() {
  const cards = sideCards();             // 보관 안 한 것, 예전 순서(하는 중 → 차례 → 대기 → 끝, 그 안에서 최근에 바뀐 것)
  const P = vmSideParts(cards, vmCards());
  const avg = P.making.length ? P.making.reduce((a, c) => a + progressOf(c), 0) / P.making.length : 0;
  const you = cards.filter(c => statusOf(c).kind === 'you').length;
  const up = cards.filter(c => c.youtube_url).length;
  const sel = S.tab === 'card' && S.card ? S.card.id + S.bundle : '';
  const who = S.scope === 'all' ? (bundleIds().length > 1 ? '두 채널' : '') : bname(S.scope);
  return [JSON.stringify([S.scope, sel, Math.round(avg * 100), P.sig]), () => [
    h('div', {class: 'binhd'}, h('h2', null, '영상 목록'), h('span', null, `${who} ${cards.length}편`.trim()),
      h('span', {class: 'r'}, `전체 ${pct(avg)}`), vmBigBtn()),
    P.nodes(),
    h('div', {class: 'binft'}, h('span', null, `만드는 중 ${P.making.length}편 · 대표님 차례 ${you}편 · 올린 영상 ${up}편`),
      h('span', null, `다 만든 영상은 ${S.vm.basis === 'made' ? '만든 날' : '공개일'}별로 묶었어요. 영상을 누르면 편집실이 열려요. 다 만든 영상은 편집실에서 내려받을 수 있어요`))]];
}

if (typeof SCREENS !== 'undefined') {
  const pickOk = (list, val, d) => (list.some(([k]) => k === val) ? val : d);
  S.vm = {kind: pickOk(VM_KINDS, store('vm.kind'), 'all'), period: pickOk(VM_PERIODS, store('vm.period'), 'all'),
    basis: pickOk(VM_BASES, store('vm.basis'), 'pub'), from: store('vm.from') || '', to: store('vm.to') || '',
    archived: store('vm.archived') === '1'};
  MOUNT.list = () => {
    R.vmHead = h('div', {class: 'phd'});
    R.vmBar = h('section', {class: 'vmbar', 'aria-label': '영상 고르기(기간 · 종류 · 날짜 기준)'});
    R.vmBody = h('section', {class: 'vmbody', 'aria-label': '날짜별 영상'});
    add(R.page, R.vmHead, R.vmBar, R.vmBody);
  };
  PAINT.list = vmPaintPage;
  FOOT.list = () => [['기간 · 종류 · 날짜 기준은 이 기기에 기억해 둬요', '롱폼을 고르면 롱폼 아래에 뽑은 쇼츠가 붙어요'], '영상을 누르면 편집실이 열려요'];
}
