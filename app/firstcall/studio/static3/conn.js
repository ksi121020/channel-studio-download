/* 채널 스튜디오 0.5.1 · 연결 센터와 알림(시안 3안 '연결 센터 — 켜면 자동 점검, 로그인은 한 번에', '알림 — PC에 바로, 자리에 없으면 휴대폰으로')
   예전 '연결·알림' 화면의 기능(연결 점검·다시 연결·제미니 키·텔레그램·휴대폰 등록·알림 규칙·PC 지킴이·자동 시작·영상 설정)을 두 화면에 나눠 담았다.
   비밀번호·키는 대표님이 직접 넣는다(이 화면은 칸만 보여 준다). */
'use strict';

/* ---------------------------------------------------------------- 연결 센터 */
function connRows(bid) {
  const st = S.st[bid] || {};
  const c = st.connections || {};
  const g = bid === S.bundle && S.gemini && S.gemini.checked ? S.gemini : (c.gemini || {});
  const v = c.voice || {};
  const login = (path, label) => ({path, label, bid});
  return [
    {n: 'Claude (AI)', d: '대본 · 회의 · 조사', ok: !!c.claude, e: c.claude ? '연결됨' : '열쇠가 없어요', f: c.claude ? '' : "PC의 '.env'에 열쇠를 넣어 주세요(대표님이 직접)"},
    {n: '유튜브', d: c.channel ? `채널: ${c.channel}` : '영상 올리기', ok: !!c.youtube && c.youtube_scope !== false,
      e: !c.youtube ? '연결이 필요해요' : c.youtube_scope === false ? '권한 다시 받기 필요' : '연결됨',
      f: !c.youtube ? '구글 로그인 한 번' : c.youtube_scope === false ? "'다시 연결' 한 번(올린 영상의 공개 예약·썸네일 고치기 권한)" : '풀리면 다시 연결 한 번',
      act: login('/api/connect/youtube', c.youtube ? '다시 연결' : '연결')},
    {n: '인스타그램', d: (c.instagram_shared || []).length ? `릴스 올리기 · 토큰 같이 씀: ${c.instagram_shared.join(', ')}` : '릴스 올리기',
      ok: !!c.instagram && !c.instagram_expired,
      e: !c.instagram ? '연결이 필요해요' : c.instagram_expired ? '토큰 만료 · 새 토큰 필요' : '연결됨',
      f: c.instagram ? '만료되면 새 토큰 한 번(한 채널만)' : '메타 토큰 한 번', igl: !c.instagram ? '연결' : c.instagram_expired ? '토큰 바꾸기' : '다시 연결'},
    {n: '목소리', d: v.provider ? ({elevenlabs: '일레븐랩스', typecast: '타입캐스트'}[v.provider] || v.provider) : '내레이션', ok: !!v.ok,
      e: v.ok ? (((st.settings || {}).auto || {}).voice || '정해 둔 목소리') : '목소리를 정해 주세요', f: v.ok ? '' : '목소리 고르기에서 정하기', go: 'voice'},
    {n: '제미니 (그림·영상)', d: 'AI 장면 그림 · 썸네일', ok: !!g.ok, e: g.ok ? (g.checked ? `확인 ${md(g.checked)} ${hm(g.checked)}` : '연결됨') : (g.has_key ? '키가 맞지 않거나 확인 전' : '키가 필요해요'),
      f: g.ok ? '' : '아래 "한 번만 해 둘 것"에서 키 넣기', gem: true},
  ];
}
MOUNT.conn = () => {
  R.cnHead = h('div', {class: 'phd'});
  R.cnTable = h('section', {class: 'cntab', 'aria-labelledby': 'conn-title'});
  R.cnLogin = h('section', {class: 'cnlog', 'aria-labelledby': 'login-title'});
  R.cnAlerts = h('section', {class: 'cnal', 'aria-labelledby': 'al-title'});
  R.cnOnce = h('section', {class: 'cnonce', 'aria-labelledby': 'once-title'});
  R.cnBackup = h('section', {class: 'cnonce', 'aria-labelledby': 'bk-title'});   // 0.7.5 설정 백업
  R.cnVid = h('div', {class: 'cnvid'});
  R.cnThumb = h('div', {class: 'cnvid', id: 'thumbstyle'});      // 0.7.1 채널 썸네일 디자인
  R.gemKey = h('input', {class: 'in', type: 'password', autocomplete: 'off', placeholder: 'AI Studio 키 붙여넣기(대표님이 직접)', 'aria-label': '제미니 키'});
  add(R.page, R.cnHead, h('div', {class: 'cnrow'}, R.cnTable, h('div', {class: 'cnside'}, R.cnLogin, R.cnAlerts)), R.cnOnce, R.cnBackup, R.cnVid, R.cnThumb);
  loadConn(); pollNotify(); tsLoad(true); loadBackup();
};
/* 0.7.5 설정 백업: 날마다 한 번 원드라이브(없으면 문서 폴더)에 zip. PC 전체 설정이라 대표님만 */
async function loadBackup() {
  if (isMember()) return;
  try { S.backup = await GET('/api/backup'); } catch (e) { S.backup = {error: e.message || String(e), files: [], last: {}}; }
  paint();
}
function paintBackup() {
  const b = S.backup;
  if (!b) return;
  const last = b.last || {};
  const kb = n => (n || 0) >= 1048576 ? `${(n / 1048576).toFixed(1)}MB` : `${Math.max(1, Math.round((n || 0) / 1024))}KB`;
  const off = b.on === false;
  once(R.cnBackup, JSON.stringify(b), () => {
    const dir = h('input', {class: 'in', value: b.custom ? b.folder : '', placeholder: `비우면 기본 폴더: ${b.default || ''}`, style: 'flex:1;min-width:240px', 'aria-label': '백업 폴더'});
    return [
      h('div', {class: 'hh'}, h('h2', {id: 'bk-title'}, '설정 백업'), h('span', null, off ? '꺼져 있어요' : '날마다 한 번 저절로 · 최근 14개까지')),
      h('div', {class: 'onceg'}, h('div', {class: 'oi' + (last.at && !b.error ? ' ok' : '')},
        h('span', {class: 'r1'}, h('strong', null, `${b.where || '백업 폴더'}${b.cloud ? ' · PC가 고장 나도 남아요' : ' · PC 안에만 있어요'}`),
          h('span', {class: 'tag ' + (b.error ? 'warn' : last.at ? 'ok' : '')}, b.error ? '확인 필요' : last.at ? `마지막 ${md(last.at)} ${hm(last.at)}` : '아직 안 함')),
        h('span', {class: 'd mono', style: 'word-break:break-all'}, b.folder || ''),
        last.at ? h('span', {class: 'd'}, `파일 ${last.count}개 · ${kb(last.size)} · 지금 백업 ${(b.files || []).length}개`) : null,
        b.error ? h('span', {class: 'd', style: 'color:var(--amb-t)'}, b.error) : null,
        h('span', {class: 'row'},
          h('button', {type: 'button', class: 'btn sm pri', onclick: () => act(() => POST('/api/backup/now').then(d => { S.backup = d; }), '설정을 백업했어요')}, '지금 백업'),
          h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/backup/open'), 'PC 화면에 백업 폴더를 열었어요')}, '폴더 열기(PC)'),
          h('button', {type: 'button', class: 'btn sm ghost', onclick: () => act(() => POST('/api/backup', {on: off}).then(d => { S.backup = d; }), off ? '날마다 백업을 켰어요' : '날마다 백업을 껐어요')}, off ? '켜기' : '끄기')),
        h('span', {class: 'row'}, dir, h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/backup', {folder: dir.value.trim()}).then(d => { S.backup = d; }), dir.value.trim() ? '백업 폴더를 바꿨어요' : '기본 폴더로 돌렸어요')}, '폴더 바꾸기')),
        h('span', {class: 'd small'}, '들어가는 것: 채널 설정·메모·주제표, 회의 기록, 영상 카드 기록, 방향서, 업로드 계획, 성과 숫자. 열쇠·토큰·로그인 정보와 만든 영상 파일은 넣지 않아요. 되돌릴 때는 zip 안의 "되돌리는_법.txt"를 보거나 Claude(스튜디오 방)에게 부탁하세요.')))];
  });
}
PAINT.conn = () => {
  const f = document.activeElement;            // 칸에 붙여 넣는 중에는 다시 그리지 않는다(입력이 끊기지 않게)
  if (f && R.page.contains(f) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(f.tagName)) return;
  const ids = scopeIds();
  const rows = ids.flatMap(bid => connRows(bid).map(r => ({...r, bid})));
  const ok = rows.filter(r => r.ok).length;
  const need = rows.filter(r => !r.ok && r.act);
  once(R.cnHead, JSON.stringify([ok, rows.length, need.length]), () => [
    h('h1', null, '연결 센터'), h('span', {class: 'd'}, `${rows.length}곳 중 ${ok}곳 정상`),
    h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/notify/check').then(async d => { S.notify = d; S.gemini = await GET('/api/gemini'); await poll(); }), '다시 점검했어요')}, '지금 점검'),
    h('span', {class: 'r'}, need.length ? h('button', {type: 'button', class: 'btn amb', onclick: () => loginNext(need)}, `한 번에 로그인 · ${need.length}곳`) : h('span', {class: 'tag ok'}, '로그인이 필요한 곳 없음'))]);
  once(R.cnTable, JSON.stringify(rows.map(r => [r.bid, r.n, r.ok, r.e, r.d])), () => [
    h('div', {class: 'hh'}, h('h2', {id: 'conn-title'}, `연결된 곳 ${rows.length}곳`), h('span', null, '채널마다 계정이 따로예요 · 다른 채널과 섞이지 않아요')),
    h('div', {class: 'ctbl'},
      h('div', {class: 'th'}, h('span', null, '어디 · 하는 일'), h('span', null, '상태'), h('span', null, '자세히'), h('span', null, '막히면')),
      rows.map(r => h('div', {class: 'tr' + (r.ok ? '' : ' bad')},
        h('span', {class: 'who'}, h('strong', null, (ids.length > 1 ? `${bname(r.bid)} · ` : '') + r.n), h('span', null, r.d)),
        h('span', {class: 'st'}, h('span', {class: 'tag ' + (r.ok ? 'ok' : 'warn')}, r.ok ? '정상' : '확인')),
        h('span', {class: 'e'}, r.e),
        h('span', {class: 'f'}, r.act ? h('button', {type: 'button', class: 'btn sm' + (r.ok ? '' : ' amb'), onclick: () => openLogin(r.act)}, r.act.label)
          : r.go ? h('button', {type: 'button', class: 'btn sm', onclick: () => { useBundle(r.bid); go(r.go); }}, '목소리 고르기')
          : r.igl ? h('button', {type: 'button', class: 'btn sm' + (r.ok ? '' : ' amb'), onclick: () => { useBundle(r.bid); S.nw.want = 'link'; go('newch'); }}, r.igl)
          : r.gem ? h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => GET('/api/gemini?fresh=1').then(async d => { S.gemini = d; await poll(); }), '제미니를 다시 불러 봤어요')}, '확인')
          : (r.f || '—')))))]);
  once(R.cnLogin, JSON.stringify(need.map(r => [r.bid, r.n])), () => [
    h('div', {class: 'hh'}, h('h2', {id: 'login-title'}, '한 번에 로그인'), h('span', null, need.length ? `${need.length}곳` : '없음')),
    h('p', null, need.length ? '로그인이 필요한 곳만 차례로 PC 화면에 열어 드려요. 대표님은 로그인만 하시면 돼요.' : '지금 로그인이 필요한 곳이 없어요.'),
    need.map(r => h('div', {class: 'lgi'}, h('span', null, `${bname(r.bid)} · ${r.n}`), h('button', {type: 'button', class: 'btn sm amb', onclick: () => openLogin(r.act)}, '로그인 창 열기'))),
    h('p', {class: 'small'}, '아이디·비밀번호는 스튜디오가 저장하지 않아요. 로그인 창은 각 회사의 공식 주소만 열어요.')]);
  const alerts = (S.notify && S.notify.alerts) || [];
  once(R.cnAlerts, JSON.stringify(alerts.map(a => [a.key, a.title])), () => [
    h('div', {class: 'hh'}, h('h2', {id: 'al-title'}, '열린 알림'), h('button', {type: 'button', class: 'btn sm ghost', onclick: () => go('alert')}, '알림 화면 →')),
    alerts.length ? alerts.slice(0, 4).map(a => h('div', {class: 'lgi'}, h('span', null, h('b', null, a.title), h('br'), h('span', {class: 'small sub'}, a.action || a.body || '')),
      h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/notify/ack', {key: a.key}).then(d => { S.notify = d; }), '확인했어요')}, '확인')))
      : h('p', {class: 'small sub'}, '막힌 곳이 없어요 ✅')]);
  if (isMember()) once(R.cnOnce, 'member', () => [h('div', {class: 'hh'}, h('h2', {id: 'once-title'}, 'PC 전체 설정')),
    h('p', {class: 'small sub'}, '키·자동 시작·휴대폰 알림·기기 등록 같은 PC 전체 설정은 대표님이 해요. 내 채널의 계정 연결은 새 채널 화면의 ④ 계정 연결에서 해요.')]);
  else { paintOnce(); paintBackup(); }
  once(R.cnVid, JSON.stringify([S.bundle, S.state && S.state.rev, S.fonts && 1, S.armed]), () => videoSettingsCard());
  const tj = job('thumbstyle');
  if (S.tsJob && !tj) tsLoad(true);               // 견본 그리기·참고 썸네일 보기가 끝나면 새로 불러온다
  S.tsJob = tj ? tj.id : '';
  once(R.cnThumb, JSON.stringify([S.bundle, tsSig(S.ts), S.tsJob]), () => thumbStyleCard());
};
async function openLogin(a) {
  await act(() => POST(a.path, {}, a.bid), 'PC 화면에 로그인 창을 열었어요. 로그인 한 번만 해 주세요');
}
async function loginNext(need) {
  const r = need[0];
  if (r) await openLogin(r.act);
}
function paintOnce() {
  const as = S.autostart || {};
  const n = S.notify || {telegram: {}, hc: {}};
  const tg = n.telegram || {};
  const g = S.gemini && S.gemini.checked ? S.gemini : (((S.state || {}).connections || {}).gemini || {});
  const dv = (S.devices || {}).devices || [];
  const voiceOk = !!((((S.state || {}).connections || {}).voice || {}).ok);
  const items = [
    {t: 'PC 켜면 스튜디오 자동 시작', ok: !!as.on, d: '켜 두면 PC를 켤 때 화면 없이 스튜디오가 켜지고, 알림과 자동 제작이 바로 돌아요.',
      btn: h('button', {type: 'button', class: 'btn sm ' + (as.on ? '' : 'pri'), disabled: as.windows === false,
        onclick: () => act(() => POST('/api/autostart', {on: !as.on}).then(d => { S.autostart = {...as, ...d}; }), as.on ? '자동 시작을 껐어요' : 'PC를 켜면 스튜디오가 저절로 켜져요')}, as.on ? '끄기' : '켜기')},
    {t: '휴대폰 알림 · 텔레그램', ok: !!tg.linked, d: tg.linked ? `연결됨 · ${tg.name}` : '자리에 없을 때 휴대폰으로 알려 줘요. 알림 화면에서 한 번만 이어 두면 돼요.',
      btn: h('button', {type: 'button', class: 'btn sm', onclick: () => go('alert')}, tg.linked ? '알림 화면' : '이어 두기')},
    {t: '휴대폰에서 스튜디오 쓰기', ok: dv.length > 0, d: dv.length ? `등록한 기기 ${dv.length}대` : 'Tailscale로 휴대폰에서도 이 화면을 써요. 알림 화면에서 등록해요.',
      btn: h('button', {type: 'button', class: 'btn sm', onclick: () => go('alert')}, dv.length ? '기기 보기' : '등록하기')},
    {t: '목소리 정하기', ok: voiceOk, d: voiceOk ? '정해 둔 목소리로 만들어요' : '일레븐랩스 목록에서 들어 보고 정해요.',
      btn: h('button', {type: 'button', class: 'btn sm', onclick: () => go('voice')}, '목소리 고르기')},
    {t: '제미니 키 (그림·영상)', ok: !!g.ok, d: g.ok ? 'AI 장면 그림과 썸네일을 그려요' : 'AI Studio에서 받은 키를 대표님이 직접 붙여 넣어요.', gem: !g.ok},
  ];
  const sig = JSON.stringify([items.map(i => [i.t, i.ok, i.d]), as.windows, S.state && S.state.rev]);
  once(R.cnOnce, sig, () => [
    h('div', {class: 'hh'}, h('h2', {id: 'once-title'}, '완전 자동을 위해 한 번만 해 둘 것'), h('span', null, '비밀번호·키 입력과 결제는 대표님이 직접')),
    h('div', {class: 'onceg'}, items.map(i => h('div', {class: 'oi' + (i.ok ? ' ok' : '')},
      h('span', {class: 'r1'}, h('strong', null, i.t), h('span', {class: 'tag ' + (i.ok ? 'ok' : 'warn')}, i.ok ? '해 둠' : '해야 함')),
      h('span', {class: 'd'}, i.d),
      i.gem ? h('span', {class: 'row'}, R.gemKey, h('button', {type: 'button', class: 'btn sm', onclick: () => {
        const k = R.gemKey.value.trim(); if (!k) return toast('AI Studio에서 복사한 키를 붙여 넣어 주세요.', 'bad');
        act(() => POST('/api/gemini/key', {key: k}).then(async d => { S.gemini = d; R.gemKey.value = ''; await poll(); }), '키를 확인하고 저장했어요'); }}, '키 저장')) : i.btn)))]);
}

/* ---------------------------------------------------------------- 알림 */
MOUNT.alert = () => {
  R.alHead = h('div', {class: 'phd'});
  R.alList = h('section', {class: 'alsec'});
  R.alRules = h('section', {class: 'alsec'});
  R.cTg = h('section', {class: 'alsec'});
  R.cPhone = h('section', {class: 'alsec'});
  R.cPeople = h('section', {class: 'alsec', id: 'people'});
  R.alHist = h('section', {class: 'alsec'});
  R.tgToken = h('input', {class: 'in', type: 'password', autocomplete: 'off', placeholder: '봇 열쇠(숫자:영문) 붙여넣기(대표님이 직접)', 'aria-label': '텔레그램 봇 열쇠'});
  R.hcUrl = h('input', {class: 'in', placeholder: 'https://hc-ping.com/...', 'aria-label': 'PC 지킴이 주소'});
  add(R.page, R.alHead, h('div', {class: 'algrid'}, h('div', {class: 'alcol'}, R.alList, R.alRules, R.alHist), h('div', {class: 'alcol'}, R.cPeople, R.cTg, R.cPhone)));
  loadConn(); pollNotify();
};
/* 0.7.4: 알림마다 처리하는 곳으로 바로 가는 단추(연결 끊김 → 연결 센터 · 확정 전 → 회의실 · 검수·멈춤 → 제작 · 틱톡 → 올리기) */
function alertGo(a) {
  const [kind, bid, , what] = String(a.key || '').split(':');
  const to = kind === 'due' ? (what === 'confirm' ? ['meet', '회의실에서 확정'] : ['stage', '제작 화면에서 처리'])
    : kind === 'tiktok' ? ['upload', '올리기 화면에서 딸깍'] : ['conn', '연결 센터에서 처리'];
  return h('button', {type: 'button', class: 'btn sm amb', onclick: () => {
    if ((kind === 'due' || kind === 'tiktok') && bundleIds().includes(bid)) setScope(bid);
    if (kind === 'tiktok') S.upFocus = 'tiktok';
    go(to[0]);
  }}, to[1]);
}
PAINT.alert = () => {
  const f = document.activeElement;
  if (f && R.page.contains(f) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(f.tagName)) return;
  const n = S.notify || {alerts: [], telegram: {}, settings: {}, hc: {}, history: []};
  const alerts = n.alerts || [];
  once(R.alHead, JSON.stringify([alerts.length]), () => [
    h('span', {class: 'pdot live red' + (alerts.length ? '' : ' idle'), 'aria-hidden': 'true'}), h('h1', null, '알림'),
    h('span', {class: 'd'}, alerts.length ? `열린 알림 ${alerts.length}건 · 한 번만 처리하면 멈췄던 일부터 이어서 해요` : '막힌 곳이 없어요'),
    h('span', {class: 'r'}, 'PC에 있으면 화면에 바로 · 자리에 없으면 휴대폰으로')]);
  once(R.alList, JSON.stringify(alerts.map(a => [a.key, a.title, a.count, a.phone_sent])), () => [
    h('h2', null, '열린 알림'),
    alerts.length ? alerts.map(a => h('div', {class: 'aitem ' + (a.level || 'warn')},
      h('div', {class: 'tx'}, h('strong', null, a.title), h('span', null, [a.body, a.action].filter(Boolean).join(' · ')),
        h('span', {class: 'm'}, `${md(a.created)} ${hm(a.created)}` + (a.count > 1 ? ` · ${a.count}번째` : '') + (a.phone_sent ? ' · 휴대폰에도 보냄' : ''))),
      h('div', {class: 'row'}, alertGo(a),
        h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/notify/ack', {key: a.key}).then(d => { S.notify = d; }), '확인했어요')}, '확인'))))
      : h('p', {class: 'empty'}, '막힌 곳이 없어요 ✅')]);
  if (isMember()) {                     // 초대한 사람: 자기 채널 알림만(PC 전체 설정은 대표님)
    [R.alRules, R.cTg, R.cPhone, R.alHist].forEach(el => el.classList.add('hide'));
    once(R.cPeople, 'member:' + ((S.me || {}).name || ''), () => [h('h2', null, `${(S.me || {}).name || ''}님 화면`),
      h('p', {class: 'small sub'}, '내 채널만 보이고 쓸 수 있어요. 알림 규칙·휴대폰 알림·기기 등록은 대표님이 해요.')]);
    return;
  }
  paintPeople();
  // 알림 규칙 · PC 지킴이 · 자동 시작
  const st = n.settings || {};
  const num = (k, label) => { const i = h('input', {class: 'in mono', type: 'number', min: '1', max: '240', value: st[k] ?? '', style: 'width:80px', 'aria-label': label});
    i.addEventListener('change', () => act(() => POST('/api/notify/settings', {[k]: +i.value}).then(d => { S.notify = d; }), '저장했어요')); return i; };
  const time = (k, label) => { const i = h('input', {class: 'in mono', type: 'time', value: st[k] || '', 'aria-label': label});
    i.addEventListener('change', () => act(() => POST('/api/notify/settings', {[k]: i.value}).then(d => { S.notify = d; }), '저장했어요')); return i; };
  const as = S.autostart || {};
  once(R.alRules, JSON.stringify([st, n.hc, as.on, as.windows]), () => {
    R.hcUrl.value = st.hc_url || '';
    return [h('h2', null, '알림 규칙 · PC 지킴이'),
      h('div', {class: 'kv'},
        h('span', null, '자리 비움으로 볼 때'), h('span', {class: 'row'}, num('idle_minutes', '자리 비움 분'), '분 동안 마우스·키보드가 멈추면 바로 휴대폰으로'),
        h('span', null, 'PC 알림을 안 누르면'), h('span', {class: 'row'}, num('ack_minutes', '안 누를 때 분'), '분 뒤 휴대폰으로'),
        h('span', null, '안 풀리면 다시'), h('span', {class: 'row'}, num('repeat_minutes', '다시 알릴 분'), '분마다 (급한 건', num('urgent_repeat_minutes', '급할 때 분'), '분마다)'),
        h('span', null, '밤에 조용히'), h('span', {class: 'row'}, time('quiet_from', '조용히 시작'), '~', time('quiet_to', '조용히 끝'), h('span', {class: 'muted small'}, '이 시간엔 급한 것만')),
        h('span', null, 'PC 지킴이'), h('span', {class: 'row'}, R.hcUrl,
          h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/notify/settings', {hc_url: R.hcUrl.value.trim()}).then(d => { S.notify = d; }), '저장했어요')}, '저장'),
          h('span', {class: 'muted small'}, (n.hc || {}).last_ok ? `마지막 신호 ${hm(n.hc.last_ok)}` : 'PC가 꺼지면 healthchecks.io가 텔레그램으로 알려 줘요')),
        h('span', null, 'PC 켜면 자동 시작'), h('span', {class: 'row'},
          h('button', {type: 'button', class: 'btn sm ' + (as.on ? 'pri' : ''), disabled: as.windows === false,
            onclick: () => act(() => POST('/api/autostart', {on: !as.on}).then(d => { S.autostart = {...as, ...d}; }), as.on ? '자동 시작을 껐어요' : 'PC를 켜면 스튜디오가 저절로 켜져요')},
            as.on ? '켜짐' : '꺼짐'), h('span', {class: 'muted small'}, '켜 두면 PC를 켤 때 화면 없이 스튜디오가 켜지고, 알림·자동 제작이 바로 돌아요')))];
  });
  const hist = n.history || [];
  once(R.alHist, JSON.stringify(hist.slice(0, 12)), () => [h('h2', null, '최근 알림 기록'),
    hist.length ? h('ul', {class: 'hist'}, hist.slice(0, 12).map(x => h('li', null, typeof x === 'string' ? x : [x.at ? `${md(x.at)} ${hm(x.at)} ` : '', x.title || x.text || JSON.stringify(x).slice(0, 80)].join(''))))
      : h('p', {class: 'small sub'}, '아직 기록이 없어요.')]);
  // 텔레그램
  const tg = n.telegram || {};
  const pair = tg.pair_link;
  once(R.cTg, JSON.stringify([tg, !!S.tgSaved]), () => [
    h('div', {class: 'row'}, h('h2', null, '휴대폰 알림 · 텔레그램'), h('span', {class: 'tag ' + (tg.linked ? 'ok' : 'warn'), style: 'margin-left:auto'}, tg.linked ? `연결됨 · ${tg.name}` : '아직 안 이어짐')),
    tg.linked ? h('div', {class: 'row'},
      h('button', {type: 'button', class: 'btn pri', onclick: () => act(() => POST('/api/notify/test').then(d => { S.notify = d; }), '시험 알림을 보냈어요. 휴대폰을 봐 주세요')}, '시험 알림 보내기'),
      h('button', {type: 'button', class: 'btn ghost sm', onclick: () => act(() => POST('/api/notify/unlink').then(d => { S.notify = d; }), '연결을 끊었어요')}, '연결 끊기'))
      : h('ol', {class: 'steps'},
        h('li', null, '휴대폰에 텔레그램을 깔고 가입해요.'),
        h('li', null, '텔레그램에서 ', h('b', null, '@BotFather'), '를 찾아 /newbot 을 보내고, 봇 이름을 정해요(예: 채널스튜디오알림 · 아이디는 ..._bot 으로 끝나게).'),
        h('li', null, '받은 봇 열쇠(토큰)를 아래 칸에 붙여 넣어요. 이 칸 말고 다른 대화방에는 붙이지 마세요.'),
        h('li', null, '아래 버튼(또는 QR)을 휴대폰으로 열고 "시작"을 누르면 끝이에요.')),
    !tg.linked ? h('div', {class: 'row'}, R.tgToken, h('button', {type: 'button', class: 'btn', onclick: () => {
      const t = R.tgToken.value.trim(); if (!t) return toast('봇 열쇠를 붙여 넣어 주세요.', 'bad');
      act(() => POST('/api/notify/telegram', {token: t}).then(d => { S.notify = d; R.tgToken.value = ''; }), `봇을 확인했어요. 이제 휴대폰에서 '시작'을 눌러 주세요`); }}, '열쇠 저장')) : null,
    tg.has_token && !tg.linked ? h('div', {class: 'row'},
      pair ? h('a', {class: 'btn pri', href: pair, target: '_blank', rel: 'noopener'}, `텔레그램에서 @${tg.bot} 열고 '시작' 누르기`) : null,
      h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/notify/pair').then(d => { S.notify = d; }))}, '연결 주소 새로 받기'),
      pair ? qr(pair) : null) : null]);
  // 휴대폰에서 스튜디오 쓰기
  const dv = S.devices || {devices: []};
  once(R.cPhone, JSON.stringify([dv, S.tsUrl, S.tsNote, S.pair]), () => [h('h2', null, '휴대폰에서 스튜디오 쓰기 (앱처럼)'),
    h('ol', {class: 'steps'},
      h('li', null, 'PC와 휴대폰에 ', h('b', null, 'Tailscale'), ' 앱을 깔고 같은 구글 계정으로 로그인해요(내 기기끼리만 닿는 안전한 길).'),
      h('li', null, 'PC에서 아래 "휴대폰 주소 켜기"를 누르면 휴대폰용 주소가 나와요.'),
      h('li', null, '휴대폰에서 그 주소를 열고 "휴대폰 등록" 숫자 6자리를 넣으면 끝. 브라우저 메뉴의 "홈 화면에 추가"로 앱처럼 써요.')),
    h('div', {class: 'row'},
      h('button', {type: 'button', class: 'btn', onclick: tailscaleOn}, '휴대폰 주소 켜기'),
      h('button', {type: 'button', class: 'btn pri', onclick: () => act(() => POST('/api/devices/pair').then(d => { S.pair = d; }))}, '휴대폰 등록 숫자 받기')),
    S.tsUrl ? h('div', {class: 'row'}, h('span', {class: 'sub'}, '휴대폰 주소:'), h('b', {class: 'mono'}, S.tsUrl), qr(S.tsUrl)) : null,
    S.tsNote ? h('div', {class: 'row'}, h('span', {class: 'tag warn'}, S.tsNote.note),
      S.tsNote.link ? h('a', {class: 'btn sm', href: S.tsNote.link, target: '_blank', rel: 'noopener'}, '열기') : null) : null,
    S.pair ? h('div', null, h('div', {class: 'bigcode', 'aria-label': '휴대폰 등록 숫자'}, S.pair.code),
      h('p', {class: 'muted small'}, `${S.pair.minutes}분 안에 휴대폰에서 넣어 주세요.`)) : null,
    (dv.devices || []).length ? h('div', null, dv.devices.map(d => h('div', {class: 'conn'},
      h('div', null, h('b', null, d.name), h('div', {class: 'muted small'}, `등록 ${md(d.created)} · 마지막 ${md(d.last_seen)} ${hm(d.last_seen)}`)),
      h('button', {type: 'button', class: 'btn sm ghost', onclick: () => act(() => POST('/api/devices/revoke', {id: d.id}).then(x => { S.devices = x; }), '이 기기를 뺐어요')}, '빼기'))))
      : h('p', {class: 'muted small'}, '아직 등록한 기기가 없어요.')]);
};
/* 함께 쓰는 사람(0.5.3, 대표님만): 와이프처럼 자기 채널만 보는 사람을 만들고, 그 사람 몫의 6자리 숫자로 휴대폰을 등록한다 */
function paintPeople() {
  const pp = S.people || {people: [], bundles: []};
  const all = pp.bundles || [];
  once(R.cPeople, JSON.stringify([pp, S.invite, S.armed, S.peopleNew]), () => {
    const nm = h('input', {class: 'in', placeholder: '이름(예: 와이프)', maxlength: '20', style: 'flex:1;min-width:140px', 'aria-label': '함께 쓸 사람 이름'});
    const pick = new Set(S.peopleNew || []);
    const box = (id, name, on, fn) => h('label', {class: 'pchk'}, h('input', {type: 'checkbox', checked: on, onchange: e => fn(e.target.checked)}), name);
    const save = (pid, bundles) => act(() => POST('/api/people/update', {id: pid, bundles}).then(d => { S.people = d; }), '볼 수 있는 채널을 바꿨어요');
    return [h('h2', null, '함께 쓰는 사람(와이프 등)'),
      h('p', {class: 'small sub', style: 'margin:0'}, '대표님은 모든 채널을 봐요. 여기 넣은 사람은 정해 준 채널만 보고 써요(그 사람이 새로 만든 채널은 그 사람 몫). 비용은 대표님 키로 나가요.'),
      (pp.people || []).map(x => h('div', {class: 'oi ok'},
        h('span', {class: 'r1'}, h('strong', null, x.name), h('span', {class: 'tag'}, `휴대폰 ${x.devices || 0}대`)),
        h('span', {class: 'row'}, all.map(b => box(b.id, b.name, (x.bundles || []).some(y => y.id === b.id), on => {
          const cur = new Set((x.bundles || []).map(y => y.id)); if (on) cur.add(b.id); else cur.delete(b.id); save(x.id, [...cur]); }))),
        S.invite && S.invite.person === x.id ? h('div', null, h('div', {class: 'bigcode', 'aria-label': '초대 숫자'}, S.invite.code),
          h('p', {class: 'muted small'}, `${S.invite.minutes}분 안에 ${x.name}님 휴대폰에서 넣어요.`)) : null,
        h('span', {class: 'row'},
          h('button', {type: 'button', class: 'btn sm pri', onclick: () => act(() => POST('/api/people/invite', {id: x.id}).then(d => { S.invite = d; }))}, '초대 숫자 받기'),
          h('button', {type: 'button', class: 'btn sm ghost' + (S.armed === 'pdel:' + x.id ? ' amb' : ''), onclick: () => {
            const k = 'pdel:' + x.id;
            if (S.armed !== k) { S.armed = k; toast(`한 번 더 누르면 ${x.name}님을 빼요. ${x.name}님 휴대폰도 바로 못 들어와요(채널·영상은 그대로).`, 'bad'); setTimeout(() => { if (S.armed === k) { S.armed = ''; paint(); } }, 6000); paint(); return; }
            S.armed = ''; act(() => POST('/api/people/remove', {id: x.id}).then(d => { S.people = d; }), `${x.name}님을 뺐어요`); }}, S.armed === 'pdel:' + x.id ? '한 번 더 누르면 빼요' : '빼기')))),
      h('div', {class: 'oi'}, h('span', {class: 'r1'}, h('strong', null, '새 사람 넣기')),
        h('span', {class: 'row'}, nm), h('span', {class: 'd'}, '볼 수 있는 채널'),
        h('span', {class: 'row'}, all.map(b => box(b.id, b.name, pick.has(b.id), on => { if (on) pick.add(b.id); else pick.delete(b.id); S.peopleNew = [...pick]; }))),
        h('button', {type: 'button', class: 'btn sm pri', onclick: async () => {
          const name = nm.value.trim(); if (!name) return toast('이름을 적어 주세요(예: 와이프).', 'bad');
          if (!pick.size) return toast('볼 수 있는 채널을 하나 이상 골라 주세요.', 'bad');
          const d = await act(() => POST('/api/people', {name, bundles: [...pick]}));
          if (!d) return;
          S.people = d; S.peopleNew = [];
          const x = (d.people || []).find(y => y.name === name);
          if (x) await act(() => POST('/api/people/invite', {id: x.id}).then(r => { S.invite = r; }), `${name}님을 넣었어요. 초대 숫자를 휴대폰에서 넣어 달라고 해 주세요`);
        }}, '넣고 초대 숫자 받기')),
      h('ol', {class: 'steps'},
        h('li', null, '그 사람 휴대폰에 ', h('b', null, 'Tailscale'), ' 앱을 깔아요. 대표님 Tailscale 관리 화면에서 이 PC를 그 사람 계정에 "공유(Share)"하면 이 PC에만 닿아요.'),
        h('li', null, '그 사람 휴대폰에서 스튜디오 휴대폰 주소를 열면 "이 휴대폰을 등록" 화면이 떠요. 위의 초대 숫자 6자리를 넣어요.'),
        h('li', null, '브라우저 메뉴의 "홈 화면에 추가"로 앱처럼 써요. 그 사람에게는 정해 준 채널만 보여요.'))];
  });
}
FOOT.conn = () => [['연결은 채널마다 따로 · 다른 채널과 섞이지 않아요', '키는 PC 안에만 보관'], '로그인 창은 각 회사의 공식 주소만 열어요'];
FOOT.alert = () => [['PC에 있으면 화면에 바로 · 자리에 없으면 휴대폰으로'], '밤에는 급한 것만'];

/* ---------------------------------------------------------------- 새 채널 · 차례대로(2026-12-06 대표님 요청)
   ① 이름·틀 → ② 올릴 곳(인스타·페북만도 돼요) → ③ 채널 정보 → ④ 계정 연결(켠 곳만 · 나중에 더해도 돼요) → ⑤ 목소리 → ⑥ 썸네일 디자인(0.7.1) → ⑦ 방향·자동 제작.
   비용이 드는 키(Claude·일레븐랩스·제미나이)는 모든 채널이 대표님 키를 같이 써요. 채널마다 따로 연결하는 건 올리는 계정뿐.
   비밀번호·토큰·인증 코드는 대표님(또는 그 계정 주인)이 직접 넣어요. 예전 '새 채널 · 다섯 곳' 기능(켜기·끄기·계정 메모·연결·만들기)은 이 안에 그대로. */
SCREENS.newch = {name: '새 채널 · 차례대로', flush: true};
const PF = [['youtube', '유튜브', '영상 올리기 · 프로그램이 예약 업로드'], ['instagram', '인스타그램', '릴스 · 연결하면 프로그램이 올려요'],
  ['facebook', '페이스북 페이지', '페이지 영상 · 인스타와 같은 메타 연결로 프로그램이 올려요'], ['tiktok', '틱톡', '올릴 글을 만들어 드리면 딸깍으로 올리고 기록'],
  ['blog', '네이버 블로그', 'PC 스튜디오가 글쓰기 화면에 넣고 임시저장·발행']];
const NW_STEPS = [['name', '이름·틀'], ['places', '올릴 곳'], ['info', '채널 정보'], ['link', '계정 연결'], ['voice', '목소리'], ['thumb', '썸네일'], ['plan', '방향·자동 제작']];
const NW_PRESETS = [['인스타·페북만', ['instagram', 'facebook']], ['유튜브 + 인스타·페북', ['youtube', 'instagram', 'facebook']],
  ['다섯 곳 모두', ['youtube', 'instagram', 'facebook', 'tiktok', 'blog']]];
const META_SCOPES = 'instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement, business_management, pages_manage_posts';
S.nw = {step: 'name', choices: null, choicesFor: '', chat: [], res: null, job: '', note: '', el: null, creating: false, want: ''};
async function loadBundles() { try { S.bview = await GET('/api/bundles'); } catch (e) { S.bview = {error: e.message}; } paint(); }
async function loadIgChoices(bid) {
  S.nw.choicesFor = bid;
  try { S.nw.choices = (await GET('/api/connect/instagram/choices', bid)).accounts || []; } catch (e) { S.nw.choices = []; }
  paint();
}
function nwDone(bid) {                 // 단계마다 다 했는지(지금 설정하는 채널 기준)
  const st = S.st[bid] || {};
  const plats = (st.settings || {}).platforms || {};
  const on = k => !!(plats[k] || {}).on;
  const c = st.connections || {};
  const b = st.bundle || {};
  return {
    name: !!st.bundle && !b.first,
    places: PF.some(([k]) => on(k)),
    info: !!(b.tagline || b.audience),
    link: PF.some(([k]) => on(k)) && (!on('youtube') || !!c.youtube) && (!(on('instagram') || on('facebook')) || !!c.instagram),
    voice: !!((c.voice || {}).ok),
    thumb: !!(st.thumb || {}).chosen,
    plan: !!(st.direction || {}).confirmed,
  };
}
MOUNT.newch = () => {
  R.nwHead = h('div', {class: 'phd'});
  R.nwSteps = h('nav', {class: 'nwsteps', 'aria-label': '새 채널 만드는 차례'});
  R.nwBody = h('section', {class: 'nwbody'});
  add(R.page, R.nwHead, R.nwSteps, R.nwBody);
  loadBundles();
  const d = nwDone(S.bundle);
  S.nw.step = S.nw.want || (!d.name ? 'name' : (NW_STEPS.find(([k]) => !d[k]) || NW_STEPS[NW_STEPS.length - 1])[0]);   // 안 한 첫 단계부터
  S.nw.want = '';
};
PAINT.newch = () => {
  if (S.nw.want) { S.nw.step = S.nw.want; S.nw.want = ''; }        // 메뉴·'+ 새 채널'·연결 센터에서 고른 단계
  const f = document.activeElement;            // 칸에 적는 중에는 다시 그리지 않는다(입력이 끊기지 않게)
  if (f && R.page.contains(f) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(f.tagName)) return;
  const st = S.state || {};
  const done = nwDone(S.bundle);
  const bv = S.bview || {};
  const linkJob = jobsOf(S.bundle).find(j => j.kind === 'link' && ['queued', 'running'].includes(j.status));
  if (S.nw.step === 'link' && !(st.connections || {}).instagram && S.nw.choicesFor !== S.bundle) loadIgChoices(S.bundle);
  once(R.nwHead, JSON.stringify([S.bundle, bname(S.bundle), (st.bundle || {}).first]), () => [h('h1', null, '새 채널 · 차례대로'),
    h('span', {class: 'd'}, (st.bundle || {}).first ? `새 채널을 만들어요(②~⑦은 지금 고른 채널 ${bname(S.bundle)} 설정)` : `지금 설정하는 채널: ${bname(S.bundle)}`),
    h('span', {class: 'r'}, '채널끼리 계정·글·자료가 섞이지 않아요')]);
  const mark = k => done[k] && (k === 'name' || done.name);
  once(R.nwSteps, JSON.stringify([S.nw.step, done]), () => NW_STEPS.map(([k, name], i) =>
    h('button', {type: 'button', class: (S.nw.step === k ? 'on' : '') + (mark(k) ? ' d' : ''), 'aria-current': S.nw.step === k ? 'step' : null,
      onclick: () => { S.nw.step = k; paint(); }}, h('span', {class: 'n'}, mark(k) ? '✓' : i + 1), name)));
  const sig = JSON.stringify([S.nw.step, S.bundle, st.rev, st.settings && st.settings.platforms, st.connections, st.bundle, st.direction && st.direction.confirmed,
    (st.auto || {}).on, bv.max, (bv.bundles || []).map(b => [b.id, b.name]), (bv.templates || []).length, S.nw.choices, linkJob && linkJob.status, S.armed,
    !!(S.nw.tc && S.nw.tc.open), S.nw.step === 'thumb' ? [tsSig(S.ts), (job('thumbstyle') || {}).id] : 0]);
  if (S.nw.step === 'thumb') { const tj = job('thumbstyle'); if (S.tsJob && !tj) tsLoad(true); S.tsJob = tj ? tj.id : ''; }
  once(R.nwBody, sig, () => [nwCost(), ({name: nwName, places: nwPlaces, info: nwInfo, link: nwLink, voice: nwVoice, thumb: nwThumb, plan: nwPlan}[S.nw.step] || nwName)(st, bv, linkJob), nwNav()]);
};
function nwThumb(st) {                 // 0.7.1: 이 채널 썸네일 디자인 고르기(건너뛰면 가운데 큰 글자형)
  tsLoad(false);
  const v = S.ts && S.ts.bid === S.bundle ? S.ts : null;
  const busy = job('thumbstyle');
  return h('div', {class: 'nwcard'},
    h('h2', null, `⑥ ${bname(S.bundle)} · 썸네일 디자인`),
    h('p', null, '이 채널 썸네일을 어떤 디자인으로 만들지 골라요. 롱폼·쇼츠 모두 영상마다 썸네일 후보 3장(이 디자인 2장 + 다른 디자인 1장)을 만들고, 고르신 것과 고쳐 달라고 하신 말을 배워서 이 채널에 맞춰 가요. 안 고르면 가운데 큰 글자형으로 만들어요.'),
    !v ? h('p', {class: 'muted'}, '불러오는 중이에요…') : v.error ? h('p', {class: 'small', style: 'color:var(--red2)'}, v.error) : [
      tsPicker(v, (id, name) => tsSave({design: id}, `이 채널 썸네일을 '${name}'으로 정했어요`)),
      h('div', {class: 'row'},
        h('button', {type: 'button', class: 'btn sm', disabled: !!busy || !v.has_key, onclick: () => act(() => POST('/api/thumbstyle/samples'), '이 채널 주제로 견본 6장을 그리는 중이에요(1~2분)')},
          busy ? '그리는 중…' : '이 채널 주제로 견본 그리기'),
        h('span', {class: 'muted small'}, v.has_key ? '제미니 그림 2장으로 이 채널에 맞춘 견본을 만들어요. 지금 보이는 건 디자인 그림이에요' : '제미니 키가 있으면 이 채널 주제로 견본을 그려요')),
      h('p', {class: 'small sub'}, '좋아하는 다른 채널 썸네일을 올려 따라 하게 하거나 규칙을 적으려면 연결 센터 › 썸네일 디자인에서 해요.')]);
}
function nwCost() {
  return h('div', {class: 'nwcost'}, h('b', null, '💳 비용은 대표님 계정으로'),
    h('span', null, '대본·글(Claude), 목소리(일레븐랩스), 그림(제미나이) 키는 모든 채널이 대표님 키를 같이 써요. 새 채널에 넣을 키는 없어요. 채널마다 따로 연결하는 건 영상을 올리는 계정(유튜브·인스타·페북)뿐이고, 올리는 것 자체는 돈이 들지 않아요.'));
}
function nwNav() {
  const i = NW_STEPS.findIndex(([k]) => k === S.nw.step);
  const go2 = j => { S.nw.step = NW_STEPS[j][0]; paint(); window.scrollTo(0, 0); };
  return h('div', {class: 'nwnav'}, i > 0 ? h('button', {type: 'button', class: 'btn', onclick: () => go2(i - 1)}, `← ${NW_STEPS[i - 1][1]}`) : h('span'),
    i < NW_STEPS.length - 1 ? h('button', {type: 'button', class: 'btn pri', onclick: () => go2(i + 1)}, `다음: ${NW_STEPS[i + 1][1]} →`) : null);
}
/* ① 새 채널 이름: 대화로 같이 짓기(2026-12-06). 어떤 채널인지 말하면 Claude가 이름 후보와 까닭을 주고,
   우리 채널·유튜브 @핸들·인스타 아이디·웹을 확인해 줘요. 고르면 그 이름으로 만들고, 그 뒤로는 대화창이 안 나와요.
   대화창·입력칸은 한 번 만든 것을 계속 써서(다시 그려도) 적던 글과 커서가 그대로예요. */
function nwChatEls(bv) {
  const n = S.nw;
  if (!n.el) {
    const ta = h('textarea', {class: 'in', rows: '2', style: 'flex:1;height:auto;padding:8px;min-width:220px', 'aria-label': '어떤 채널을 만들고 싶은지',
      placeholder: '예: 와이프가 운영할 채널이에요. 30~40대 엄마들에게 피엠주스 먹는 법과 생활 건강 팁을 친근하게 알려 주고 싶어요'});
    const send = h('button', {type: 'button', class: 'btn pri'}, '보내기');
    ta.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); nwSend(); } });
    send.addEventListener('click', () => nwSend());
    n.el = {msgs: h('div', {class: 'nwmsgs', 'aria-live': 'polite'}), cands: h('div', {class: 'nwcands'}), ta, send,
      name: h('input', {class: 'in', placeholder: '이름을 직접 적어도 돼요', style: 'flex:1;min-width:180px', 'aria-label': '새 채널 이름'}),
      tpl: h('select', {class: 'in', 'aria-label': '채널 틀'}), blurb: h('p', {class: 'small sub', style: 'margin:0'}),
      kind: h('input', {class: 'in hide', maxlength: '30', style: 'flex:1;min-width:200px', 'aria-label': '직접 적는 채널 성격',
        placeholder: '어떤 채널인지 적어 주세요. 예: 캠핑 채널, 육아 정보 채널'})};       // 0.6.0 '직접 입력'
    n.el.tpl.addEventListener('change', () => { nwBlurb(); nwChatRender(); if (n.el.tpl.value === 'custom') n.el.kind.focus(); });
    n.el.kind.addEventListener('input', () => nwChatRender());
  }
  const tpls = bv.templates || [];
  if (tpls.length && !n.el.tpl.options.length) { add(n.el.tpl, tpls.map(t => h('option', {value: t.id}, t.name || t.id))); nwBlurb(); }
  return n.el;
}
const NW_TPL_NOTE = {
  seller: '판매원 채널은 영상·글에 판매원·광고 표시를 넣고, 효능처럼 쓰면 안 되는 말을 막아요.',
  food: '맛집·나들이 채널은 가게 이름·메뉴·가격을 소개해요. 직접 가 본 곳만 경험으로 쓰고, 협찬은 밝히고, 다른 가게 비방은 막아요.',
  custom: '적어 주신 채널 성격을 조사·대본·검수 지시문에 넣어요. 지킬 규칙은 일반 정보 채널과 같아요.',
  general: '일반 정보 채널은 판매원 표시 없이 만들어요.'};
function nwBlurb() {
  const el = S.nw.el; if (!el) return;
  const t = ((S.bview || {}).templates || []).find(x => x.id === el.tpl.value);
  el.kind.classList.toggle('hide', el.tpl.value !== 'custom');
  el.blurb.textContent = (t ? (t.blurb || '') + ' · ' : '') + (NW_TPL_NOTE[el.tpl.value] || NW_TPL_NOTE.general);
}
function nwTplText(el) {               // '만들 때 틀' 안내(직접 입력이면 적은 성격까지)
  if (!el) return '-';
  if (el.tpl.value === 'custom') return el.kind.value.trim() ? `직접 입력 · ${el.kind.value.trim()}` : '직접 입력(채널 성격을 아래에 적어 주세요)';
  return (el.tpl.selectedOptions[0] || {}).text || '-';
}
function nwChatRender() {
  const n = S.nw, el = n.el;
  if (!el) return;
  const bub = (role, body) => h('div', {class: 'nwmsg ' + role}, h('div', {class: 'bub'}, body));
  clear(el.msgs,
    bub('assistant', '어떤 채널을 만들고 싶으세요? 누구에게(예: 30~40대 엄마), 무엇을(예: 피엠주스 먹는 법), 어떤 느낌(예: 친근하게)으로 할지 편하게 적어 주세요. 이름 후보 5개와 중복 확인 결과를 드릴게요.'),
    n.chat.map(m => bub(m.role, m.role === 'assistant' ? h('span', {html: rich(m.text)}) : m.text)),
    n.job ? bub('assistant', [h('i', {class: 'live', 'aria-hidden': 'true'}), ' ', n.note || '이름 후보를 찾는 중이에요(웹 검색까지 30초~1분)…']) : null);
  el.msgs.scrollTop = el.msgs.scrollHeight;
  el.send.disabled = !!n.job; el.send.textContent = n.job ? '찾는 중…' : '보내기';
  const res = n.res || {};
  const icon = st => ({free: '✓', taken: '✗', unknown: '?', skip: '–', note: '·'}[st] || '·');
  clear(el.cands, (res.candidates || []).length ? [h('b', null, '추천 이름'),
    res.candidates.map(c => h('div', {class: 'nwcand' + (c.ok ? ' ok' : ' bad')},
      h('div', {class: 'r1'}, h('strong', null, c.name), c.handle ? h('span', {class: 'mono small sub'}, '@' + c.handle) : null,
        h('span', {class: 'tag ' + (c.ok ? 'ok' : 'bad')}, c.ok ? '쓸 수 있어요' : '겹치는 곳 있어요')),
      c.why ? h('div', {class: 'small'}, c.why) : null,
      h('ul', {class: 'nwchk'}, (c.checks || []).map(x => h('li', {class: x.state}, h('span', {class: 'ic'}, icon(x.state)), x.text))),
      h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn sm' + (c.ok ? ' pri' : ''), onclick: () => nwCreate(c.name, res.tagline, res.audience)}, '이 이름으로 만들기'),
        h('button', {type: 'button', class: 'btn sm ghost', onclick: () => { el.ta.value = `"${c.name}" 느낌으로 몇 개 더 보여 주세요`; el.ta.focus(); }}, '이 느낌으로 더')))),
    h('p', {class: 'small sub'}, `만들 때 틀: ${nwTplText(el)}(아래 '틀 고르고 만들기'에서 바꿔요)`
      + (res.tagline || res.audience ? ` · 채널 정보에 넣어 둘 것 — 한 줄 소개: ${res.tagline || '-'} · 누구를 위한 채널: ${res.audience || '-'}` : ''))] : null);
}
async function nwSend() {
  const n = S.nw, el = n.el;
  const text = el.ta.value.trim();
  if (!text || n.job) return;
  n.chat.push({role: 'user', text}); el.ta.value = ''; nwChatRender();
  const r = await act(() => POST('/api/names', {messages: n.chat}));
  if (!r || !r.job) { n.chat.pop(); el.ta.value = text; nwChatRender(); return; }
  n.job = r.job; n.note = ''; nwChatRender();
  for (let i = 0; i < 200 && n.job === r.job; i++) {
    await sleep(1500);
    let st;
    try { st = await GET('/api/names?id=' + encodeURIComponent(r.job)); } catch (e) { continue; }
    n.note = st.note || n.note;
    if (st.status === 'done') { n.res = st.result || {}; n.chat.push({role: 'assistant', text: n.res.reply || '후보를 골라 봤어요.'}); n.job = ''; break; }
    if (['failed', 'cancelled'].includes(st.status)) { toast(st.error || '이름 후보를 받지 못했어요. 다시 보내 주세요.', 'bad'); n.job = ''; break; }
    nwChatRender();
  }
  if (n.job === r.job) n.job = '';
  nwChatRender();
}
async function nwCreate(name, tagline, audience) {
  const el = S.nw.el;
  const n = String(name || '').trim(); if (!n) return toast('새 채널 이름을 적거나 후보에서 골라 주세요.', 'bad');
  const tpl = el ? el.tpl.value : 'general';
  const kind = el && tpl === 'custom' ? el.kind.value.trim() : '';
  if (tpl === 'custom' && !kind) { if (el) el.kind.focus(); return toast("'직접 입력'은 어떤 채널인지 적어 주세요. 예: 캠핑 채널", 'bad'); }
  const r = await act(() => POST('/api/bundles', {name: n, template: tpl, ...(kind ? {kind} : {})}), `'${n}' 채널을 만들었어요. 이제 올릴 곳을 골라요`);
  if (!(r && r.id)) return;
  await poll(); await loadBundles(); if (isMember()) await whoAmI(); setScope(r.id); await poll();
  if (tagline || audience) await act(() => POST('/api/bundle', {...(tagline ? {tagline} : {}), ...(audience ? {audience} : {})}, r.id));
  S.nw.chat = []; S.nw.res = null; S.nw.el = null; S.nw.creating = false;      // 이름을 정했으니 대화창은 접는다
  S.nw.want = 'places'; go('newch');
}
/* 0.6.0 틀 바꾸기: 잘못 고른 틀을 바로잡는다(회의·조사·영상을 아직 만들지 않은 채널만, 서버가 다시 확인해요) */
function nwTplChange(st, bv) {
  const b = st.bundle || {};
  const T = S.nw.tc || (S.nw.tc = {open: false, sel: null, kind: null, bid: ''});
  if (T.bid !== S.bundle) { T.open = false; T.sel = null; T.bid = S.bundle; }
  const line = h('p', {class: 'small'}, `틀: ${b.template_name || b.template || '-'} `,
    h('button', {type: 'button', class: 'btn sm ghost', onclick: () => { T.open = !T.open; paint(); }}, T.open ? '닫기' : '틀 바꾸기'));
  if (!T.open) return line;
  if (!T.sel) {
    T.sel = h('select', {class: 'in', 'aria-label': '바꿀 틀'});
    T.kind = h('input', {class: 'in hide', maxlength: '30', style: 'flex:1;min-width:200px', 'aria-label': '바꿀 틀의 채널 성격',
      placeholder: '어떤 채널인지 적어 주세요. 예: 캠핑 채널, 육아 정보 채널'});
    add(T.sel, (bv.templates || []).map(t => h('option', {value: t.id}, t.name)));
    T.sel.value = b.template || '';
    T.sel.addEventListener('change', () => T.kind.classList.toggle('hide', T.sel.value !== 'custom'));
  }
  T.kind.classList.toggle('hide', T.sel.value !== 'custom');
  return h('div', {class: 'nwcont'}, line,
    h('div', {class: 'row'}, T.sel, T.kind, h('button', {type: 'button', class: 'btn pri', onclick: async () => {
      const tpl = T.sel.value, kind = T.kind.value.trim();
      if (tpl === 'custom' && !kind) { T.kind.focus(); return toast("'직접 입력'은 어떤 채널인지 적어 주세요. 예: 캠핑 채널", 'bad'); }
      const r = await act(() => POST('/api/bundle/template', {template: tpl, ...(kind ? {kind} : {})}), '틀을 바꿨어요');
      if (r) { T.open = false; T.sel = null; await poll(); await loadBundles(); paint(); }
    }}, '이 틀로 바꾸기')),
    h('p', {class: 'small sub', style: 'margin:0'}, '회의·조사·영상을 아직 만들지 않은 채널만 바꿀 수 있어요. 이름·소개·시청자·문의처·목소리는 그대로 옮기고, 원래 설정 파일은 백업으로 남겨요.'));
}
function nwName(st, bv) {
  const others = (bv.bundles || []).filter(b => !b.first);
  const cont = others.length ? h('div', {class: 'nwcont'}, h('b', null, '이미 만든 채널 설정 이어서 하기'),
    h('div', {class: 'row'}, others.map(b => h('button', {type: 'button', class: 'btn sm' + (b.id === S.bundle ? ' pri' : ''), onclick: () => {
      const d = nwDone(b.id); S.nw.creating = false; setScope(b.id); S.nw.want = (NW_STEPS.find(([k]) => !d[k]) || NW_STEPS[1])[0]; go('newch'); }}, b.name)))) : null;
  if (!(st.bundle || {}).first && !S.nw.creating)            // 이름을 정한 채널: 대화창 없이
    return h('div', {class: 'nwcard'}, h('h2', null, '① 채널 이름'),
      h('p', null, h('b', null, bname(S.bundle)), ' — 이름을 정했어요 ✓'),
      nwTplChange(st, bv),
      h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn', onclick: () => { S.nw.creating = true; paint(); }}, '+ 또 다른 새 채널 만들기')), cont);
  const el = nwChatEls(bv);
  const card = h('div', {class: 'nwcard'}, h('h2', null, '① 새 채널 이름 — 같이 지어요'),
    h('p', {class: 'small sub'}, `채널마다 계정·목소리·말투·자료가 따로 저장돼요. 지금 채널 ${(bv.bundles || []).length}개${bv.max ? ` · 최대 ${bv.max}개` : ''}. 이름 찾는 비용(Claude)은 대표님 키로 나가요.`),
    h('div', {class: 'nwchat'}, el.msgs, h('div', {class: 'row'}, el.ta, el.send)), el.cands,
    h('div', {class: 'nwcont'}, h('b', null, '틀 고르고 만들기'), h('div', {class: 'row'}, el.name, el.tpl,
      h('button', {type: 'button', class: 'btn', onclick: () => nwCreate(el.name.value)}, '이 이름으로 만들기')),
      h('div', {class: 'row'}, el.kind), el.blurb),
    (st.bundle || {}).first ? null : h('button', {type: 'button', class: 'btn ghost sm', style: 'align-self:flex-start', onclick: () => { S.nw.creating = false; paint(); }}, '닫기'),
    cont);
  nwChatRender();
  return card;
}
function nwPlaces(st) {
  const plats = (st.settings || {}).platforms || {};
  const on = k => !!(plats[k] || {}).on;
  const setMany = keys => act(() => POST('/api/settings', {platforms: Object.fromEntries(PF.map(([k]) => [k, {on: keys.includes(k)}]))}), '올릴 곳을 바꿨어요');
  const same = keys => PF.every(([k]) => on(k) === keys.includes(k));
  return h('div', {class: 'nwcard'}, h('h2', null, `② ${bname(S.bundle)} · 어디에 올릴까요?`),
    h('div', {class: 'row'}, NW_PRESETS.map(([label, keys]) => h('button', {type: 'button', class: 'btn' + (same(keys) ? ' pri' : ''), onclick: () => setMany(keys)}, label))),
    h('div', {class: 'nwplat'}, PF.map(([k, name, what]) => h('label', {class: 'oi' + (on(k) ? ' ok' : '')},
      h('span', {class: 'r1'}, h('input', {type: 'checkbox', checked: on(k), onchange: e => act(() => POST('/api/settings', {platforms: {[k]: {on: e.target.checked}}}),
        e.target.checked ? `${name}을(를) 켰어요` : `${name}을(를) 껐어요`)}), h('strong', null, name), h('span', {class: 'tag ' + (on(k) ? 'ok' : '')}, on(k) ? '켜짐' : '꺼짐')),
      h('span', {class: 'd'}, what)))),
    h('p', {class: 'small sub'}, '켜 둔 곳만 올릴 글을 만들고 자동으로 올려요. 꺼 둔 곳은 나중에 언제든 여기서 켜고 연결하면 돼요(예: 지금은 인스타·페북만, 나중에 유튜브 더하기).'),
    !on('youtube') && (on('instagram') || on('facebook')) ? h('p', {class: 'small'}, h('span', {class: 'tag teal'}, '유튜브 없이'),
      ` 영상은 계획한 날 ${((st.bundle || {}).publish_time) || '19:00'}에 인스타·페북에 올라가요. 같은 날 여러 편이면 한 시간 간격으로 하나씩.`) : null);
}
function nwInfo(st) {
  const b = st.bundle || {};
  const field = (k, label, ph, long) => { const el = h(long ? 'textarea' : 'input', {class: 'in', placeholder: ph, 'aria-label': label, rows: long ? '2' : null, style: long ? 'width:100%;height:auto;padding:8px' : 'width:100%'}); el.value = b[k] || ''; return [k, label, el]; };
  const fields = [field('tagline', '한 줄 소개', '예: 하루 세 잔, 제대로 먹는 법'), field('host_name', '진행자 이름', '예: 하루쌤'),
    field('audience', '누구를 위한 채널', '예: 건강식품을 처음 먹어 보는 30~50대 주부', true), field('open_chat_name', '문의처 이름', '예: 카톡 1:1 문의방'),
    field('open_chat_url', '문의처 주소', 'https:// 로 시작하는 주소')];
  const every = h('select', {class: 'in', 'aria-label': '올리는 간격'}, [[1, '매일'], [2, '이틀에 한 편'], [3, '사흘에 한 편'], [7, '일주일에 한 편']].map(([v, n]) => h('option', {value: v}, n)));
  every.value = String(b.every_days || 2);
  const time = h('input', {class: 'in', type: 'time', 'aria-label': '올리는 시각', value: b.publish_time || '19:00', style: 'width:130px'});
  return h('div', {class: 'nwcard'}, h('h2', null, `③ ${bname(S.bundle)} · 채널 정보`),
    h('p', {class: 'small sub'}, '영상 설명란·끝 인사·문의 안내에 들어가요. 지금 모르는 칸은 비워 두고 나중에 채워도 돼요.'),
    h('div', {class: 'kv'}, fields.map(([, label, el]) => [h('span', null, label), el]),
      h('span', null, '올리는 간격'), every, h('span', null, '올리는 시각'), h('span', {class: 'row'}, time, h('span', {class: 'small sub'}, '이 시각에 공개하고 10분 뒤 인스타·페북에 올려요(유튜브가 없으면 이 시각에 바로)'))),
    h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn pri', onclick: () => {
      const body = Object.fromEntries(fields.map(([k, , el]) => [k, el.value.trim()]));
      body.every_days = +every.value; body.publish_time = time.value || '19:00';
      act(() => POST('/api/bundle', body).then(() => poll()), '채널 정보를 저장했어요');
    }}, '저장')));
}
function nwLink(st, bv, linkJob) {
  const plats = (st.settings || {}).platforms || {};
  const on = k => !!(plats[k] || {}).on;
  const c = st.connections || {};
  const link = (plats.instagram || {}).link || {};
  const cards = [];
  if (on('youtube')) cards.push(h('div', {class: 'oi' + (c.youtube ? ' ok' : '')},
    h('span', {class: 'r1'}, h('strong', null, '유튜브'), h('span', {class: 'tag ' + (c.youtube ? 'ok' : 'warn')}, c.youtube ? `연결됨${c.channel ? ' · ' + c.channel : ''}` : '연결 필요')),
    h('span', {class: 'd'}, 'PC에 구글 로그인 창이 떠요. 이 채널의 유튜브가 있는 구글 계정으로 그 계정 주인이 직접 로그인해요(와이프 채널이면 와이프가). "Google에서 확인하지 않은 앱"이 나오면 고급 → 계속을 눌러요.'),
    h('span', {class: 'd'}, '로그인이 막히면: 대표님 구글 클라우드의 OAuth 동의 화면이 "테스트" 상태일 때는 그 구글 계정을 "테스트 사용자"로 먼저 넣어야 해요. 그림을 그리는 제미나이 비용은 이 로그인과 상관없이 대표님 키로 나가요.'),
    h('span', {class: 'row'}, h('button', {type: 'button', class: 'btn sm' + (c.youtube ? '' : ' amb'), disabled: !!linkJob, onclick: () => openLogin({path: '/api/connect/youtube', bid: S.bundle})}, c.youtube ? '다른 채널로 다시 연결' : '구글 로그인 창 열기'))));
  if (on('instagram') || on('facebook')) {
    const token = h('input', {class: 'in', type: 'password', autocomplete: 'off', placeholder: '메타에서 만든 액세스 토큰(계정 주인이 직접 붙여 넣기)', 'aria-label': '메타 액세스 토큰', style: 'flex:1;min-width:240px'});
    const choices = S.nw.choicesFor === S.bundle ? S.nw.choices || [] : [];
    let body;
    if (linkJob) body = h('span', {class: 'd'}, h('i', {class: 'live'}), ' 계정을 확인하는 중이에요…');
    else if (c.instagram && link.username) body = [h('span', {class: 'd'}, `연결된 계정: @${link.username}${link.page ? ` · 페이스북 페이지: ${link.page}` : ''}`),
      c.instagram_expired ? h('span', {class: 'd', style: 'color:var(--bad, #c0392b)'}, '메타 토큰이 만료됐어요. 아래 칸에 새 토큰을 넣어 주세요(계정은 그대로예요).') : null,
      (c.instagram_shared || []).length ? h('span', {class: 'd'}, `이 토큰은 '${c.instagram_shared.join("', '")}' 채널과 같이 써요. 한 채널에서 새 토큰으로 바꾸면, 토큰이 만료된 다른 채널도 그 토큰을 같이 써요.`) : null,
      h('span', {class: 'row'}, token, h('button', {type: 'button', class: 'btn sm' + (c.instagram_expired ? ' pri' : ''), onclick: async () => {
        const t = token.value.trim(); if (!t) return toast('메타에서 새로 만든 토큰을 붙여 넣어 주세요.', 'bad');
        const r = await act(() => POST('/api/connect/instagram', {token: t}), '새 토큰을 확인하고 있어요(계정은 그대로예요)');
        token.value = ''; if (r) setTimeout(() => poll(), 2500);
      }}, '토큰 바꾸기')),
      h('span', {class: 'row'}, h('button', {type: 'button', class: 'btn sm' + (S.armed === 'igoff' ? ' amb' : ''), onclick: () => {
        if (S.armed !== 'igoff') { S.armed = 'igoff'; toast('한 번 더 누르면 이 채널의 인스타·페북 연결을 끊어요(올린 글은 그대로예요).', 'bad'); setTimeout(() => { if (S.armed === 'igoff') { S.armed = ''; paint(); } }, 6000); paint(); return; }
        S.armed = ''; act(() => POST('/api/disconnect/instagram').then(() => poll()), '인스타·페북 연결을 끊었어요'); }}, S.armed === 'igoff' ? '한 번 더 누르면 끊어요' : '연결 끊기'))];
    else if (choices.length) {
      const pick = h('select', {class: 'in', 'aria-label': '이 채널에 쓸 인스타 계정'}, choices.map(a => h('option', {value: a.ig_id}, `@${a.username} (${a.page})`)));
      body = [h('span', {class: 'd'}, '이 토큰으로 올릴 수 있는 계정이 여러 개예요. 이 채널에 쓸 계정을 골라 주세요.'),
        h('span', {class: 'row'}, pick, h('button', {type: 'button', class: 'btn sm pri', onclick: () => act(() => POST('/api/connect/instagram/choose', {ig_id: pick.value}).then(() => { S.nw.choicesFor = ''; return poll(); }), '인스타·페북을 연결했어요')}, '이 계정으로 연결'))];
    } else body = [
      h('ol', {class: 'small nwol'},
        h('li', null, '인스타 계정을 프로 계정(비즈니스·크리에이터)으로 바꾸고 페이스북 페이지와 이어요.'),
        h('li', null, '메타 개발자(developers.facebook.com) 앱을 써요. 대표님 앱을 같이 쓰면, 앱이 개발 모드일 때는 그 계정(예: 와이프 페이스북)을 앱의 역할 → 테스터로 먼저 넣어요.'),
        h('li', null, `그래프 API 탐색기에서 권한 ${META_SCOPES} 를 체크하고, 계정 주인이 직접 로그인해서 토큰을 만들어요. pages_manage_posts 가 있어야 페이스북에도 올라가요.`),
        h('li', null, "만든 토큰을 액세스 토큰 디버거에 넣고 '액세스 토큰 연장'을 눌러 나온 새 토큰을 써요. 그냥 만든 토큰은 1~2시간 뒤에 끊겨요."),
        h('li', null, '연장한 토큰을 아래 칸에 계정 주인이 직접 붙여 넣어요. 토큰은 이 PC에만 저장되고 화면에 다시 나오지 않아요. 같은 페이스북 로그인으로 관리하는 다른 채널은 토큰이 만료되면 이 토큰을 같이 써요.')),
      h('span', {class: 'row'}, token, h('button', {type: 'button', class: 'btn sm pri', onclick: async () => {
        const t = token.value.trim(); if (!t) return toast('메타에서 만든 토큰을 붙여 넣어 주세요.', 'bad');
        const r = await act(() => POST('/api/connect/instagram', {token: t}), '계정을 확인하고 있어요');
        token.value = ''; if (r) { S.nw.choicesFor = ''; setTimeout(() => { poll(); loadIgChoices(S.bundle); }, 2500); }
      }}, '연결 확인'))];
    // 0.7.5: 인스타 계정 이름 메모(틱톡 메모처럼). 연결된 계정과 다르면 알려 주고 한 번에 맞춘다(실제로 올리는 곳은 연결된 계정)
    const igMemo = (plats.instagram || {}).account || '';
    const bare = s => String(s || '').trim().replace(/^@/, '').toLowerCase();
    const differs = !!(c.instagram && link.username && igMemo && bare(igMemo) !== bare(link.username));   // 연결이 끊겼으면 옛 계정일 수 있어 견주지 않는다
    const igAcc = h('input', {class: 'in sm', placeholder: '인스타 계정 이름 메모(예: @계정이름)', value: igMemo, style: 'flex:1;min-width:160px', 'aria-label': '인스타 계정 메모'});
    const memo = [differs ? h('span', {class: 'd', style: 'color:var(--amb-t)'}, `계정 이름 메모(${igMemo})가 연결된 계정(@${link.username})과 달라요. 실제로 올리는 곳은 연결된 계정이에요.`) : null,
      h('span', {class: 'row'}, igAcc,
        h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/settings', {platforms: {instagram: {account: igAcc.value.trim()}}}).then(() => poll()), '메모를 저장했어요')}, '메모 저장'),
        differs ? h('button', {type: 'button', class: 'btn sm amb', onclick: () => act(() => POST('/api/settings', {platforms: {instagram: {account: '@' + link.username}}}).then(() => poll()), `메모를 @${link.username}(으)로 맞췄어요`)}, `@${link.username}(으)로 맞추기`) : null)];
    cards.push(h('div', {class: 'oi' + (c.instagram ? ' ok' : '')},
      h('span', {class: 'r1'}, h('strong', null, '인스타그램 · 페이스북'), h('span', {class: 'tag ' + (c.instagram ? 'ok' : 'warn')}, c.instagram ? '연결됨' : '연결 필요')), body, memo));
  }
  if (on('tiktok')) {
    const acc = h('input', {class: 'in sm', placeholder: '틱톡 계정 이름 메모', value: (plats.tiktok || {}).account || '', style: 'flex:1;min-width:160px', 'aria-label': '틱톡 계정 메모'});
    cards.push(h('div', {class: 'oi ok'}, h('span', {class: 'r1'}, h('strong', null, '틱톡'), h('span', {class: 'tag'}, '연결 없음 · 딸깍')),
      h('span', {class: 'd'}, '틱톡은 공식 연결이 없어서, 올릴 때가 되면 알림이 뜨고 글 복사·영상 받기로 딸깍 올려요.'),
      h('span', {class: 'row'}, acc, h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/settings', {platforms: {tiktok: {account: acc.value.trim()}}}), '메모를 저장했어요')}, '메모 저장'))));
  }
  if (on('blog')) {
    const id = h('input', {class: 'in sm', placeholder: 'blog.naver.com/ 뒤 아이디', value: ((st.settings || {}).share || {}).blog_id || '', style: 'flex:1;min-width:160px', 'aria-label': '네이버 블로그 아이디'});
    cards.push(h('div', {class: 'oi'}, h('span', {class: 'r1'}, h('strong', null, '네이버 블로그'), h('span', {class: 'tag warn'}, 'PC 브라우저로')),
      h('span', {class: 'd'}, '아이디를 적고, ④ 올리기 화면의 블로그 칸에서 "블로그 자동 준비"와 "네이버 로그인(로그인 상태 유지)"을 한 번 해요.'),
      h('span', {class: 'row'}, id, h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/settings', {share: {blog_id: id.value.trim()}}), '블로그 아이디를 저장했어요')}, '저장'),
        h('button', {type: 'button', class: 'btn sm ghost', onclick: () => go('upload')}, '올리기 화면'))));
  }
  const off = PF.filter(([k]) => !on(k)).map(([, name]) => name);
  return h('div', {class: 'nwcard'}, h('h2', null, `④ ${bname(S.bundle)} · 계정 연결(켠 곳만)`),
    h('p', {class: 'small sub'}, '원하는 곳만 연결하면 돼요. 연결 안 된 곳은 자동으로 올리지 않고 글만 준비해 둬요. 로그인·토큰은 그 계정 주인이 직접 해요.'),
    cards.length ? h('div', {class: 'nwplat'}, cards) : h('p', {class: 'empty'}, '② 올릴 곳에서 켠 곳이 없어요.'),
    off.length ? h('p', {class: 'small sub'}, `꺼 둔 곳: ${off.join(' · ')} — 나중에 ② 올릴 곳에서 켜면 여기서 연결해요.`) : null);
}
function nwVoice(st) {
  const c = st.connections || {}, v = c.voice || {};
  return h('div', {class: 'nwcard'}, h('h2', null, `⑤ ${bname(S.bundle)} · 목소리`),
    h('p', null, v.ok ? `정해 둔 목소리: ${((st.settings || {}).auto || {}).voice || '정해 둠'}` : '아직 목소리를 정하지 않았어요.'),
    h('p', {class: 'small sub'}, '일레븐랩스 목록에서 들어 보고, 우리 대본으로 비교해서 정해요. 목소리 비용은 대표님 일레븐랩스 키로 나가요.'),
    h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn pri', onclick: () => go('voice')}, v.ok ? '목소리 바꾸러 가기' : '목소리 고르러 가기')));
}
function nwPlan(st) {
  const d = st.direction || {}, a = st.auto || {};
  return h('div', {class: 'nwcard'}, h('h2', null, `⑦ ${bname(S.bundle)} · 방향 정하고 자동 제작 시작`),
    h('p', null, d.confirmed ? (a.on ? `방향을 확정했고 자동 제작이 켜져 있어요(${a.full ? '전체 자동' : '반자동'}).` : '방향을 확정했어요. 자동 제작은 꺼져 있어요.') : '아직 방향을 정하지 않았어요.'),
    h('p', {class: 'small sub'}, '회의실에서 이 채널이 누구에게 무엇을 줄지(방향)를 정하고 한 달 계획을 확정하면, 그때부터 계획대로 자동으로 만들어요. 반자동이면 검수 통과는 대표님이 눌러요.'),
    h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn pri', onclick: () => go('meet')}, '회의실로 가기'),
      d.confirmed && !a.on && a.allowed ? h('button', {type: 'button', class: 'btn', onclick: () => act(() => POST('/api/auto', {on: true}), '자동 제작을 켰어요')}, '자동 제작 켜기') : null,
      h('button', {type: 'button', class: 'btn ghost', onclick: () => go('stage')}, '제작 화면')));
}
FOOT.newch = () => [['계정 비밀번호·토큰·인증 코드는 그 계정 주인이 직접'], '비용이 드는 키는 대표님 것을 모든 채널이 같이 써요'];
