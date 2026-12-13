/* 채널 스튜디오 0.5.2 · ④ 올리기 화면: 검사를 마친 영상 하나를 다섯 곳에 어떻게 올라가는지 미리 보고, 상태를 확인하고, 딸깍 올린다.
   - 유튜브: 검수 통과하면 예약 업로드(자동)
   - 인스타그램 · 페이스북 · 블로그: 유튜브가 공개되고 10분 뒤에 프로그램이 올림(자동). 같은 시각에 공개되는 영상이
     여럿이면 한 시간 간격으로 하나씩(2026-12-06 대표님 결정) · 지금 올리기도 가능
   - 틱톡: 공식 연결이 없어 대표님이 딸깍(글 복사 · 영상 받기 · 틱톡 열기) → '올렸어요'
   - 네이버 블로그: PC 스튜디오가 글쓰기 화면에 넣고 임시저장(기본) 또는 발행
   글은 검사가 끝나면 자동으로 써요(파워블로그·AI 브리핑 기준, 이모티콘 섞은 해요체). stage.js 다음에 읽는다. */
'use strict';

const UP_NAME = {youtube: '유튜브', instagram: '인스타그램', facebook: '페이스북', tiktok: '틱톡', blog: '네이버 블로그'};
const UP_ICON = {youtube: '▶', instagram: '◎', facebook: 'f', tiktok: '♪', blog: 'N'};
const UP_MODES = {instagram: [['auto', '자동'], ['manual', '직접']], facebook: [['auto', '자동'], ['manual', '직접']],
  tiktok: [['manual', '딸깍(직접)']], blog: [['draft', '임시저장까지 자동'], ['publish', '발행까지 자동'], ['manual', '글만 준비']]};
const UP_OPEN = {instagram: 'https://www.instagram.com/', facebook: 'https://www.facebook.com/', tiktok: 'https://www.tiktok.com/tiktokstudio/upload'};

/* ---------------------------------------------------------------- 불러오기 */
async function loadUploads() {
  const bid = S.bundle;
  try { S.up = {bid, ...(await GET('/api/posts'))}; } catch (e) { S.up = {bid, error: e.message, rows: []}; }
  paint();
}
async function loadUpDetail(pid) {
  const bid = S.bundle;
  try { S.upDetail = {bid, id: pid, data: await GET('/api/projects/' + pid)}; } catch (e) { S.upDetail = {bid, id: pid, error: e.message}; }
  paint();
}
function upRows() { return (S.up && S.up.bid === S.bundle && S.up.rows) || []; }
function upPickRow() {
  const rows = upRows();
  const want = S.upPick && S.upPick.startsWith(S.bundle + ':') ? S.upPick.slice(S.bundle.length + 1) : '';
  return rows.find(r => r.id === want) || rows.find(r => !upAllDone(r)) || rows[0] || null;
}
function upAllDone(r) {
  if (r.youtube.state === 'wait') return false;
  return Object.values(r.share).every(x => !x.on || x.risky || ['posted', 'draft'].includes(x.state));
}
function upJobs(pid) { return jobsOf(S.bundle).filter(j => j.ref === pid && ['queued', 'running'].includes(j.status)); }

/* ---------------------------------------------------------------- 작은 도구 */
async function copyText(text, okMsg) {
  try { await navigator.clipboard.writeText(text); }
  catch (e) {
    const ta = h('textarea', {style: 'position:fixed;left:-9999px;top:0'}); ta.value = text; document.body.appendChild(ta);
    ta.select(); try { document.execCommand('copy'); } catch (e2) { /* */ } ta.remove();
  }
  toast(okMsg || '복사했어요', 'ok');
}
function grabVideo(pid, file, title) {
  const a = h('a', {href: fileOf(S.bundle, pid, file), download: `${String(title || pid).replace(/[\\/:*?"<>|]/g, '').slice(0, 40)}.mp4`});
  document.body.appendChild(a); a.click(); a.remove();
}
function grabCover(pid, file, title) {   // 0.7.1: 틱톡 '커버 업로드'에 넣을 3:4 썸네일
  const a = h('a', {href: fileOf(S.bundle, pid, file), download: `${String(title || pid).replace(/[\\/:*?"<>|]/g, '').slice(0, 40)}_커버.jpg`});
  document.body.appendChild(a); a.click(); a.remove();
}
function whenText(iso) { return iso ? `${md(iso)} ${hm(iso)}` : ''; }
function stateTag(x, mode, live, publishAt, goAt) {
  if (!x) return h('span', {class: 'tag'}, '—');
  if (x.state === 'posted') return h('span', {class: 'tag ok'}, `올림${x.at ? ' ' + whenText(x.at) : ''}`);
  if (x.state === 'draft') return h('span', {class: 'tag teal'}, `임시저장 ${whenText(x.at)}`);
  if (x.state === 'failed') return h('span', {class: 'tag bad'}, '실패');
  if (mode === 'auto' || mode === 'draft' || mode === 'publish') return h('span', {class: 'tag warn'}, goAt ? `자동 · ${whenText(goAt)}에 올려요` : `자동 · ${publishAt ? '유튜브 공개 10분 뒤' : '유튜브 예약 뒤 정해져요'}`);
  return h('span', {class: 'tag warn'}, '대표님 딸깍 차례');
}

/* ---------------------------------------------------------------- 화면 */
MOUNT.upload = () => {
  R.upHead = h('div', {class: 'phd'});
  R.upSet = h('section', {class: 'upset', 'aria-label': '올리는 곳과 방식'});
  R.upList = h('aside', {class: 'uplist', 'aria-label': '검사를 마친 영상'});
  R.upView = h('section', {class: 'upview', 'aria-label': '올리기 미리 보기'});
  add(R.page, R.upHead, R.upSet, h('div', {class: 'upwrap'}, R.upList, R.upView));
  loadUploads();
};
PAINT.upload = () => {
  if (!S.up || S.up.bid !== S.bundle) { if (!S.upLoading) { S.upLoading = true; loadUploads().finally(() => { S.upLoading = false; }); } return; }
  // 카드가 바뀌거나(올림·실패 기록) 일이 끝나면 다시 받는다
  const sig = JSON.stringify(cardsOf(S.bundle).map(c => [c.id, c.rev]).concat(jobsOf(S.bundle).filter(j => ['queued', 'running'].includes(j.status)).map(j => j.id)));
  if (S.upSig !== undefined && S.upSig !== sig) { S.upSig = sig; loadUploads(); if (S.upDetail) loadUpDetail(S.upDetail.id); return; }
  S.upSig = sig;
  const up = S.up, rows = upRows();
  const ttWait = rows.filter(r => r.tt_wait);          // 0.7.4: 틱톡 '올릴 차례'가 됐는데 아직 '올렸어요'를 안 누른 영상
  if (S.upFocus === 'tiktok') {                          // 알림·위쪽 단추로 왔으면 틱톡 딸깍이 남은 영상부터 연다
    const cur = upPickRow();
    if (ttWait.length && !(cur && cur.tt_wait)) S.upPick = S.bundle + ':' + ttWait[0].id;
    if (!ttWait.length) S.upFocus = '';
  }
  const row = upPickRow();
  if (row && (!S.upDetail || S.upDetail.bid !== S.bundle || S.upDetail.id !== row.id) && S.upDetailFor !== S.bundle + row.id) {
    S.upDetailFor = S.bundle + row.id; loadUpDetail(row.id);
  }
  const left = rows.filter(r => !upAllDone(r)).length;
  once(R.upHead, JSON.stringify([S.bundle, rows.length, left, up.upload, ttWait.map(r => r.id), row && row.id]), () => [
    h('span', {class: 'nb2', style: 'background:var(--teal);color:#062B27'}, '4'), h('h1', null, '올리기'),
    h('span', {class: 'd'}, `${bname(S.bundle)} · 검사를 마친 영상 ${rows.length}편${left ? ` · 남은 곳 있는 영상 ${left}편` : rows.length ? ' · 모두 올렸어요' : ''}`),
    h('span', {class: 'r'},
      ttWait.length ? h('button', {type: 'button', class: 'btn sm amb', title: '틱톡에 올릴 차례가 됐는데 아직 \'올렸어요\'를 안 누른 영상이에요. 누를 때마다 다음 영상의 틱톡 칸을 열어요.',
        onclick: () => {
          const i = ttWait.findIndex(r => row && r.id === row.id);
          S.upPick = S.bundle + ':' + ttWait[(i + 1) % ttWait.length].id; S.upFocus = 'tiktok'; S.upEdit = ''; paint();
        }}, `♪ 틱톡 딸깍 남은 ${ttWait.length}편 · 다음 것`) : null,
      up.upload ? h('span', {class: 'tag ok'}, '올리기 허락 켜짐') : h('span', {class: 'tag bad'}, '올리기 허락 꺼짐 · 회의실 방향 확정 뒤 권한 켜기'))]);
  paintUpSet(up);
  once(R.upList, JSON.stringify([rows.map(r => [r.id, r.title, r.youtube, Object.values(r.share).map(x => [x.on, x.state, x.risky]), r.generating, r.thumb, r.go_at]), row && row.id]), () => [
    h('div', {class: 'binhd'}, h('h2', null, '검사를 마친 영상')),
    rows.length ? rows.map(r => h('button', {type: 'button', class: 'vi' + (row && row.id === r.id ? ' on' : ''), onclick: () => { S.upPick = S.bundle + ':' + r.id; paint(); }},
      h('span', {class: 'th'}, r.thumb ? h('img', {alt: '', loading: 'lazy', src: fileOf(S.bundle, r.id, r.thumb)}) : '▶'),
      h('span', {class: 'tx'}, h('span', {class: 'tt'}, r.title),
        h('span', {class: 'updots'}, upDot('youtube', r.youtube.state === 'done' ? 'posted' : r.youtube.state === 'skipped' ? 'off' : ''),
          ['instagram', 'facebook', 'tiktok', 'blog'].map(k => { const x = r.share[k] || {}; return upDot(k, !x.on || x.risky ? 'off' : x.state); })),
        h('span', {class: 'st small sub'}, r.generating ? '올릴 글 쓰는 중…' : r.youtube.publish_at ? `유튜브 공개 ${whenText(r.youtube.publish_at)}${r.go_at ? ` · 다른 곳 ${hm(r.go_at)}` : ''}` : r.youtube.state === 'done' ? '유튜브 올림' : r.youtube.state === 'skipped' && r.go_at ? `올릴 때 ${whenText(r.go_at)}` : '유튜브 예약 전'))))
      : h('div', {class: 'empty'}, '아직 검사를 마친 영상이 없어요.', h('br'), '③ 제작에서 검사를 통과하면 여기로 와요.', h('br'),
        h('button', {type: 'button', class: 'btn sm', style: 'margin-top:8px', onclick: () => go('stage')}, '제작 화면'))]);
  const d = S.upDetail && S.upDetail.bid === S.bundle && row && S.upDetail.id === row.id ? S.upDetail : null;
  const jobs = row ? upJobs(row.id) : [];
  once(R.upView, JSON.stringify([row && row.id, d && (d.data ? d.data.rev : d.error), jobs.map(j => [j.id, j.status, Math.round((j.progress || 0) * 100), j.note]),
    up.blog, up.meta, up.settings, S.upEdit, S.upTab, S.armed]), () => row ? upView(row, d, jobs) : h('div', {class: 'empty', style: 'margin:auto'}, '왼쪽에서 영상을 골라 주세요.'));
  if (S.upFocus === 'tiktok' && d) {                    // 0.7.4: 틱톡 칸이 보이게 내려 준다(한 번만)
    const el = R.upView.querySelector('.pcard[data-k="tiktok"]');
    if (el) el.scrollIntoView({block: 'center', behavior: 'smooth'});
    S.upFocus = '';
  }
};
function upDot(k, state) {
  const cls = state === 'posted' ? 'ok' : state === 'draft' ? 'teal' : state === 'failed' ? 'bad' : state === 'off' ? 'off' : 'wait';
  return h('i', {class: 'ud ' + cls, title: `${UP_NAME[k]}: ${{ok: '올림', teal: '임시저장', bad: '실패', off: '안 함', wait: '남음'}[cls]}`}, UP_ICON[k]);
}

/* 위쪽 줄: 어디에 올릴지(켜기/끄기)와 방식 */
function paintUpSet(up) {
  const st = (S.state && S.state.settings) || {};
  const share = up.settings || st.share || {};
  once(R.upSet, JSON.stringify([up.platforms, share, up.blog, up.meta, up.youtube_on, up.after_check]), () => {
    const save = (patch, msg) => act(() => POST('/api/settings', patch).then(() => loadUploads()), msg);
    const chip = p => {
      const modes = UP_MODES[p.key] || [];
      const sel = h('select', {class: 'in sm', 'aria-label': `${p.name} 올리기 방식`, disabled: !p.on || modes.length < 2},
        modes.map(([v, n]) => h('option', {value: v}, n)));
      sel.value = p.mode;
      sel.addEventListener('change', () => save({share: {[p.key]: sel.value}}, `${UP_NAME[p.key]}: ${sel.options[sel.selectedIndex].text}`));
      let gap = null;
      if (p.key === 'blog') {                 // 0.5.2: 블로그는 며칠에 한 편
        gap = h('select', {class: 'in sm', 'aria-label': '블로그 올리는 간격', disabled: !p.on || p.mode === 'manual'},
          [[0, '영상마다'], [1, '하루에 한 편'], [2, '2일에 한 편'], [3, '3일에 한 편']].map(([v, n]) => h('option', {value: v}, n)));
        gap.value = String(share.blog_gap_days ?? 0);
        gap.addEventListener('change', () => save({share: {blog_gap_days: Number(gap.value)}}, `블로그: ${gap.options[gap.selectedIndex].text}`));
      }
      return h('div', {class: 'upchip' + (p.on ? ' on' : '')},
        h('label', {class: 'sw'}, h('input', {type: 'checkbox', checked: p.on, onchange: e => save({platforms: {[p.key]: {on: e.target.checked}}}, `${UP_NAME[p.key]} ${e.target.checked ? '켬' : '끔'}`)}),
          h('b', null, UP_NAME[p.key])), sel, gap);
    };
    const auto = h('label', {class: 'sw small'}, h('input', {type: 'checkbox', checked: share.auto_texts !== false,
      onchange: e => save({share: {auto_texts: e.target.checked}}, e.target.checked ? '검사가 끝나면 글을 자동으로 써요' : '글은 직접 눌러서 만들어요')}), '검사 끝나면 글 자동으로 쓰기');
    const at = up.post_time || '19:00';
    const after = up.after_check !== false;
    const ytNote = !up.youtube_on ? '안 씀' : after ? `검수 통과 → ${at} 공개 예약` : `검수 통과 뒤 영상마다 '예약 업로드'를 눌러야 올라가요`;
    return [h('div', {class: 'upchip on' + (up.youtube_on && !after ? ' warn' : '')}, h('b', null, '유튜브'), h('span', {class: 'small sub'}, ytNote),
        up.youtube_on && !after ? h('button', {type: 'button', class: 'btn sm pri', onclick: () => act(() => POST('/api/auto', {upload_after_check: true}).then(() => loadUploads()),
          '이제 검수 통과하면 바로 예약 업로드돼요')}, '검수 통과하면 바로 올리기 켜기') : null),
      metaWarn(up.meta),
      (up.platforms || []).map(chip), auto,
      h('span', {class: 'small sub', style: 'width:100%'}, up.youtube_on
        ? `유튜브가 ${at}에 공개되고 ${up.post_delay || 10}분 뒤에 인스타·페북·블로그에 올리고, 틱톡은 그때 '올릴 차례' 알림이 떠요. 같은 시각에 여러 편이 공개되면 한 시간 간격으로 하나씩 올려요(밤 12시 전까지, 놓치면 다음 날 ${at}부터).`
        : `계획한 날 ${at}에 인스타·페북(켜 둔 곳)에 올려요. 같은 날 여러 편이면 한 시간 간격으로 하나씩.`)];
  });
}

/* 0.6.3: 메타(인스타·페북) 토큰이 만료됐거나 권한이 빠졌으면 위에 크게 알린다(모르고 지나가지 않게) */
function metaWarn(meta) {
  const t = (meta && meta.token) || {};
  if (!meta || !meta.linked || (!t.expired && !(t.missing || []).length)) return null;
  const why = t.expired ? '메타(인스타·페북) 토큰이 만료돼서 인스타그램·페이스북에 올리지 못하고 있어요.'
    : `메타 토큰에 권한이 빠져 있어요: ${(t.missing || []).join(', ')}` + ((t.missing || []).includes('pages_manage_posts') ? ' (페이스북 페이지에 올리려면 꼭 있어야 해요)' : '');
  return h('div', {class: 'warnbox', style: 'width:100%'},
    h('b', null, why),
    h('div', {class: 'small'}, '메타 개발자 화면(그래프 API 탐색기)에서 이 앱으로 권한(instagram_basic, instagram_content_publish, pages_show_list, ',
      'pages_read_engagement, pages_manage_posts)을 체크해 토큰을 만들고, 액세스 토큰 디버거에서 \'액세스 토큰 연장\'을 눌러 오래 쓰는 토큰으로 바꾼 뒤 ',
      '연결 센터 → 인스타그램 \'토큰 바꾸기\'에 붙여 넣어 주세요. 한 채널에만 넣으면, 같은 페이스북 로그인으로 관리하는 다른 채널도 그 토큰을 같이 써요. ',
      '넣으면 못 올린 글은 저녁 올리는 시간에 다시 올려요.'),
    h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn sm pri', onclick: () => go('conn')}, '연결 센터 열기')));
}

/* 가운데: 고른 영상 하나 */
function upView(row, d, jobs) {
  const p = d && d.data;
  const si = (p && p.share_info) || {};
  const plats = si.platforms || [];
  const gen = jobs.find(j => j.kind === 'share');
  const busy = jobs.find(j => ['post', 'blog'].includes(j.kind));
  const yt = row.youtube;
  const noText = plats.filter(x => x.on && !x.has && !(x.key === 'tiktok' && x.risky));
  return [
    h('div', {class: 'uptop'},
      row.video ? h('video', {class: 'upvid', controls: true, preload: 'metadata', playsinline: true, poster: row.thumb ? fileOf(S.bundle, row.id, row.thumb) : null, src: fileOf(S.bundle, row.id, row.video)}) : h('div', {class: 'upvid empty'}, '영상 파일 없음'),
      h('div', {class: 'upmeta'},
        h('h2', null, row.title),
        h('div', {class: 'kvs'},
          h('div', null, h('span', null, '유튜브'), yt.state === 'done' ? h('span', null, h('span', {class: 'tag ok'}, '올림'), yt.publish_at ? ` 공개 ${whenText(yt.publish_at)}` : '', yt.url ? [' · ', h('a', {href: yt.url, target: '_blank', rel: 'noopener'}, '열기')] : null)
            : yt.state === 'skipped' ? h('span', null, '이 채널은 유튜브를 안 써요') : h('span', null, h('span', {class: 'tag warn'}, '예약 전'), ' 검수를 통과하면 자동으로 예약 업로드해요 ',
              h('button', {type: 'button', class: 'btn sm ghost', onclick: () => { openCard(row.id, S.bundle); S.card.tab = 'schedule'; }}, '편집실 올리기 칸'))),
          h('div', null, h('span', null, '다른 곳'), h('span', null, row.go_at ? `자동인 곳은 ${whenText(row.go_at)}에 올라가요(유튜브 공개 10분 뒤${row.youtube.state === 'skipped' ? '가 아니라 계획한 날 올리는 시각' : ''})` : '자동인 곳은 유튜브가 공개되고 10분 뒤에 올라가요')),
          si.comment ? h('div', null, h('span', null, '첫 댓글'), h('span', null, si.comment)) : null),
        gen ? h('div', {class: 'jobline'}, h('i', {class: 'live'}), `올릴 글 쓰는 중 · ${pct(gen.progress)} ${gen.note || ''}`)
          : noText.length ? h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn pri', disabled: !!jobs.length,
              onclick: () => act(() => POST(`/api/projects/${row.id}/share`), '올릴 글을 쓰는 중이에요(1~2분)')}, '올릴 글 만들기'),
              h('span', {class: 'small sub'}, `${noText.map(x => UP_NAME[x.key]).join(' · ')} 글이 아직 없어요`)) : null,
        busy ? h('div', {class: 'jobline'}, h('i', {class: 'live'}), `${busy.title} · ${pct(busy.progress)} ${busy.note || ''}`) : null,
        d && d.error ? h('p', {class: 'bad small'}, d.error) : null)),
    !p ? h('div', {class: 'empty'}, '불러오는 중이에요…') :
    h('div', {class: 'upgrid'}, plats.map(x => upCard(row, p, si, x, jobs)))];
}

function upCard(row, p, si, x, jobs) {
  const k = x.key;
  const post = x.post || {};
  const mode = x.mode;
  const pubAt = (si.youtube || {}).publish_at;
  const ttl = h('div', {class: 'pchd'}, h('span', {class: 'pic ' + k, 'aria-hidden': 'true'}, UP_ICON[k]), h('b', null, UP_NAME[k]),
    x.on ? (k === 'tiktok' && x.risky ? h('span', {class: 'tag bad'}, '틱톡 제외 권장') : stateTag(post, mode, si.live, pubAt, row.go_at)) : h('span', {class: 'tag'}, '꺼짐'),
    x.on && x.has ? h('button', {type: 'button', class: 'btn sm ghost', style: 'margin-left:auto', onclick: () => { S.upEdit = S.upEdit === k ? '' : k; paint(); }}, S.upEdit === k ? '고치기 닫기' : '글 고치기') : null);
  if (!x.on) return h('article', {class: 'pcard off', 'data-k': k}, ttl, h('p', {class: 'small sub'}, `${UP_NAME[k]}은(는) 꺼져 있어요. 위쪽 줄에서 켜면 다음 영상부터 글을 같이 써요.`));
  if (k === 'tiktok' && x.risky) return h('article', {class: 'pcard', 'data-k': k}, ttl, h('div', {class: 'warnbox'}, h('b', null, '이 영상은 틱톡에 올리지 않는 걸 권해요'), h('p', {class: 'small'}, x.risky)));
  if (!x.has) return h('article', {class: 'pcard', 'data-k': k}, ttl, h('p', {class: 'small sub'}, '글이 아직 없어요. 위의 \'올릴 글 만들기\'를 누르거나, 검사가 끝나면 자동으로 써요.'));
  const fin = x.final || {};
  const body = [];
  if (k === 'instagram' && x.teaser) body.push(h('p', {class: 'small sub'}, x.teaser));
  if (S.upEdit === k) body.push(upEditor(row, x));
  else if (k === 'instagram') body.push(phoneIG(row, x, fin));
  else if (k === 'facebook') body.push(postFB(row, x, fin));
  else if (k === 'tiktok') body.push(phoneTT(row, x, fin));
  else if (k === 'blog') body.push(blogPreview(row, p, x, fin));
  body.push(upActions(row, p, si, x, jobs));
  return h('article', {class: 'pcard ' + k, 'data-k': k}, ttl, body);
}

function upActions(row, p, si, x, jobs) {
  const k = x.key, post = x.post || {}, busy = jobs.length > 0;
  const fin = x.final || {};
  const out = [];
  if (post.state === 'failed') out.push(h('div', {class: 'warnbox'}, h('b', null, '올리지 못했어요'), h('p', {class: 'small'}, post.error || ''),
    k === 'blog' && post.steps && post.steps.length ? h('p', {class: 'small sub'}, '한 일: ' + post.steps.slice(-5).join(' → ')) : null,
    k === 'blog' ? h('a', {class: 'small', href: fileOf(S.bundle, row.id, 'blog/멈춘_화면.png', post.at), target: '_blank', rel: 'noopener'}, '멈춘 화면 보기') : null));
  if (post.state === 'posted') {
    out.push(h('p', {class: 'small'}, `${whenText(post.at)}에 ${post.by === 'manual' ? '대표님이 올렸어요' : '프로그램이 올렸어요'}`,
      post.url ? [' · ', h('a', {href: post.url, target: '_blank', rel: 'noopener'}, '열기')] : null,
      post.by === 'manual' ? h('button', {type: 'button', class: 'btn sm ghost', style: 'margin-left:6px', onclick: () => act(() => POST(`/api/projects/${row.id}/share/mark`, {platform: k, posted: false}), '기록을 지웠어요')}, '기록 지우기') : null));
    return h('div', {class: 'pcact'}, out);
  }
  const row2 = [];
  if (k === 'instagram' || k === 'facebook') {
    const auto = x.mode === 'auto';
    out.push(h('p', {class: 'small sub'}, x.linked ? (auto ? `유튜브가 공개되고 10분 뒤${row.go_at ? `(${whenText(row.go_at)})` : ''}에 프로그램이 올려요.` : '직접 올리는 방식이에요. 글 복사 · 영상 받기로 올린 뒤 \'올렸어요\'를 눌러 주세요.')
      : '메타(인스타) 연결이 없어요. 연결 센터에서 토큰을 넣으면 자동으로 올려요.'));
    if (k === 'facebook' && x.linked) out.push(h('p', {class: 'small sub'}, '페이스북 페이지 글쓰기는 토큰에 pages_manage_posts 권한이 있어야 해요. 없으면 실패로 알려 드리고, 그때는 딸깍으로 올려요.'));
    if (x.linked) row2.push(h('button', {type: 'button', class: 'btn sm pri', disabled: busy || x.blocked, onclick: () => act(() => POST(`/api/projects/${row.id}/share/publish`, {platform: k}), `${UP_NAME[k]}에 올리는 중이에요`)}, post.state === 'failed' ? '다시 올리기' : '지금 올리기'));
  }
  if (k === 'blog') out.push(blogSetup(row, x, busy));
  if (k === 'tiktok') {
    out.push(h('p', {class: 'small sub'}, '틱톡은 공식 자동 올리기가 막혀 있어서 딸깍 한 번이에요: 글이 복사되고, 영상과 커버(썸네일)가 내려받아지고, 틱톡 올리기 화면이 열려요. ' +
      '영상을 끌어다 놓고 → \'커버 편집\' → \'커버 업로드\'에 받은 커버(…_커버.jpg)를 넣고 → 글을 붙여 넣은 뒤 게시하세요.'));
    row2.push(h('button', {type: 'button', class: 'btn sm pri', disabled: x.blocked, onclick: () => { copyText(fin.text || '', '틱톡 글을 복사했어요'); grabVideo(row.id, row.video, row.title); if (row.tt_cover) grabCover(row.id, row.tt_cover, row.title); window.open(UP_OPEN.tiktok, '_blank', 'noopener'); }}, '딸깍 · 틱톡에 올리기'));
    if (row.tt_cover) row2.push(h('button', {type: 'button', class: 'btn sm', onclick: () => grabCover(row.id, row.tt_cover, row.title)}, '커버 받기'));
  }
  if (k !== 'blog') {
    row2.push(h('button', {type: 'button', class: 'btn sm', onclick: () => copyText(fin.text || '', '글을 복사했어요')}, '글 복사'));
    row2.push(h('button', {type: 'button', class: 'btn sm', onclick: () => grabVideo(row.id, row.video, row.title)}, '영상 받기'));
    if (k !== 'tiktok' && row.thumb) row2.push(h('button', {type: 'button', class: 'btn sm', onclick: () => grabCover(row.id, row.thumb, row.title)}, '썸네일 받기'));
    if (k !== 'tiktok') row2.push(h('a', {class: 'btn sm ghost', href: UP_OPEN[k], target: '_blank', rel: 'noopener'}, `${UP_NAME[k]} 열기`));
  }
  if (k !== 'blog' || x.mode === 'manual' || post.state === 'draft') {
    const url = h('input', {class: 'in sm', placeholder: '올린 주소(모르면 비워 두기)', 'aria-label': '올린 주소'});
    row2.push(h('span', {class: 'row'}, url, h('button', {type: 'button', class: 'btn sm', disabled: busy,
      onclick: () => act(() => POST(`/api/projects/${row.id}/share/mark`, {platform: k, url: url.value.trim(), posted: true}), '올렸다고 적었어요')}, k === 'blog' ? '발행했어요' : '올렸어요')));
  }
  out.push(h('div', {class: 'row'}, row2));
  return h('div', {class: 'pcact'}, out);
}

/* 블로그: 준비(설치) · 로그인 · 아이디 · 임시저장/발행 */
function blogSetup(row, x, busy) {
  const up = S.up || {};
  const b = up.blog || {};
  const st = up.settings || {};
  const prep = job('blogprep'), login = job('bloglogin');
  const idIn = h('input', {class: 'in sm', placeholder: '블로그 아이디(blog.naver.com/ 뒤)', value: st.blog_id || '', 'aria-label': '네이버 블로그 아이디'});
  const steps = [
    ['1', '블로그 아이디', st.blog_id ? `blog.naver.com/${st.blog_id}` : '', !!st.blog_id,
      h('span', {class: 'row'}, idIn, h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/settings', {share: {blog_id: idIn.value.trim()}}).then(() => loadUploads()), '블로그 아이디를 적었어요')}, '저장'))],
    ['2', '자동 글쓰기 준비(처음 한 번)', b.installed ? `준비됨 · ${b.browser || ''} 사용` : prep ? `${pct(prep.progress)} ${prep.note || ''}` : 'PC에 도구를 설치해요(1~3분)', !!b.installed,
      b.installed ? null : h('button', {type: 'button', class: 'btn sm', disabled: !!prep, onclick: () => act(() => POST('/api/blog/install'), '준비하는 중이에요')}, prep ? '준비 중…' : '준비하기')],
    ['3', '네이버 로그인(대표님이 직접)', b.logged_in ? `로그인됨${b.checked_at ? ` · ${whenText(b.checked_at)} 확인` : ''}` : login ? "PC에 뜬 창에서 '로그인 상태 유지'를 체크하고 로그인해 주세요" : "PC에 창이 뜨면 '로그인 상태 유지'를 체크하고 대표님이 로그인해요", !!b.logged_in,
      h('button', {type: 'button', class: 'btn sm' + (b.logged_in ? ' ghost' : ''), disabled: !b.installed || !!login, onclick: () => act(() => POST('/api/blog/login'), 'PC에 네이버 로그인 창을 띄웠어요')}, login ? '기다리는 중…' : b.logged_in ? '다시 로그인' : '로그인 창 띄우기')],
  ];
  const ready = steps.every(s => s[3]);
  const post = x.post || {};
  return h('div', {class: 'blogset'},
    h('ol', {class: 'bsteps'}, steps.map(([n, name, note, ok, ctl]) => h('li', {class: ok ? 'ok' : ''}, h('span', {class: 'n'}, ok ? '✓' : n), h('span', {class: 'tx'}, h('b', null, name), h('span', null, note)), ctl))),
    b.last_error ? h('p', {class: 'small bad'}, '최근 문제: ' + b.last_error) : null,
    post.state === 'draft' ? h('p', {class: 'small'}, `${whenText(post.at)}에 임시저장했어요. 네이버 블로그 앱 → 글쓰기 → 임시저장 글에서 보고 발행하세요.`,
      (post.missing || []).length ? ` (사진 ${post.missing.join('·')}번은 직접 넣어 주세요)` : '') : null,
    h('div', {class: 'row'},
      h('button', {type: 'button', class: 'btn sm pri', disabled: !ready || busy || x.blocked, onclick: () => act(() => POST(`/api/projects/${row.id}/blog`, {mode: 'draft'}), 'PC에서 블로그 글을 넣는 중이에요(1~3분)')}, post.state === 'draft' ? '다시 임시저장' : '블로그에 임시저장'),
      h('button', {type: 'button', class: 'btn sm ' + (S.armed === 'blogpub' ? 'amb' : ''), disabled: !ready || busy || x.blocked, onclick: () => { if (confirmTwice('blogpub')) act(() => POST(`/api/projects/${row.id}/blog`, {mode: 'publish'}), 'PC에서 블로그에 발행하는 중이에요(1~3분)'); else toast('한 번 더 누르면 바로 발행해요.', 'ok'); }}, S.armed === 'blogpub' ? '한 번 더 누르면 발행' : '바로 발행'),
      h('button', {type: 'button', class: 'btn sm ghost', onclick: () => { const f = x.final || {}; copyText(`${f.title || ''}\n\n${f.text || ''}\n\n${(x.texts.tags || []).map(t => '#' + t).join(' ')}`, '블로그 글을 복사했어요'); }}, '글 복사'),
      st.blog_id ? h('a', {class: 'btn sm ghost', href: `https://blog.naver.com/${st.blog_id}`, target: '_blank', rel: 'noopener'}, '내 블로그') : null));
}
function confirmTwice(key) {
  if (S.armed === key) { S.armed = ''; return true; }
  S.armed = key; setTimeout(() => { if (S.armed === key) { S.armed = ''; paint(); } }, 6000); paint(); return false;
}

/* 고치기: 그 곳의 글을 직접 고쳐 저장 */
function upEditor(row, x) {
  const k = x.key, t = x.texts || {};
  if (k === 'blog') {
    const title = h('input', {class: 'in', value: t.title || '', 'aria-label': '블로그 제목'});
    const kw = h('input', {class: 'in', value: t.keyword || '', 'aria-label': '검색어'});
    const body = h('textarea', {class: 'in', rows: '16', 'aria-label': '블로그 본문'}); body.value = t.body || '';
    const tags = h('input', {class: 'in', value: (t.tags || []).join(', '), 'aria-label': '태그'});
    return h('div', {class: 'uped'}, h('label', null, '제목', title), h('label', null, '검색어(키워드)', kw),
      h('label', null, "본문 ('■ ' 소제목 · '> ' 요약 · '- ' 목록 · '[사진]' 사진 자리)", body), h('label', null, '태그(쉼표로)', tags),
      h('button', {type: 'button', class: 'btn sm pri', onclick: () => act(() => POST(`/api/projects/${row.id}/share/save`, {texts: {blog: {title: title.value, keyword: kw.value, body: body.value, tags: tags.value}}}).then(() => { S.upEdit = ''; loadUpDetail(row.id); }), '블로그 글을 고쳤어요')}, '저장'));
  }
  const cap = h('textarea', {class: 'in', rows: '8', 'aria-label': '글'}); cap.value = t.caption || '';
  const tags = h('input', {class: 'in', value: (t.hashtags || []).join(' '), 'aria-label': '해시태그'});
  return h('div', {class: 'uped'}, h('label', null, '글', cap), h('label', null, `해시태그${k === 'instagram' ? '(인스타는 5개까지)' : ''}`, tags),
    h('button', {type: 'button', class: 'btn sm pri', onclick: () => act(() => POST(`/api/projects/${row.id}/share/save`, {texts: {[k]: {caption: cap.value, hashtags: tags.value}}}).then(() => { S.upEdit = ''; loadUpDetail(row.id); }), '글을 고쳤어요')}, '저장'));
}

/* ---------------------------------------------------------------- 미리 보기(예상 모습) */
function capLines(text, n) { return String(text || '').split('\n').filter(Boolean).slice(0, n); }
function phoneIG(row, x, fin) {
  const who = x.username ? '@' + x.username : '@내 인스타';
  return h('div', {class: 'mock'},
    h('div', {class: 'phone ig'},
      h('div', {class: 'scr', style: row.thumb ? `background-image:url('${fileOf(S.bundle, row.id, row.thumb)}')` : ''},
        h('div', {class: 'top'}, h('b', null, '릴스'), h('span', null, '📷')),
        h('div', {class: 'side'}, h('span', null, '♡', h('small', null, '좋아요')), h('span', null, '💬', h('small', null, '댓글')), h('span', null, '➤', h('small', null, '공유'))),
        h('div', {class: 'bot'}, h('b', null, who, h('span', {class: 'fol'}, '팔로우')), h('p', null, capLines(fin.text, 2).join(' ')), h('span', {class: 'aud'}, '♫ 원본 오디오')))),
    h('div', {class: 'captxt'}, h('div', {class: 'small sub'}, '게시물 글(전체)'), h('pre', null, fin.text || '')));
}
function phoneTT(row, x, fin) {
  const who = String(x.account || '').trim().replace(/^@+/, '') || bname(S.bundle);   // 0.7.4: 연결 센터 '틱톡 계정 이름 메모'가 있으면 그 이름
  return h('div', {class: 'mock'},
    h('div', {class: 'phone tt'},
      h('div', {class: 'scr', style: row.thumb ? `background-image:url('${fileOf(S.bundle, row.id, row.thumb)}')` : ''},
        h('div', {class: 'top'}, h('span', null, '팔로잉'), h('b', null, '추천')),
        h('div', {class: 'side'}, h('span', {class: 'av'}, who.slice(0, 1)), h('span', null, '♥', h('small', null, '0')), h('span', null, '💬', h('small', null, '0')), h('span', null, '🔖'), h('span', null, '↗')),
        h('div', {class: 'bot'}, h('b', null, '@' + who), h('p', null, capLines(fin.text, 3).join(' ')), h('span', {class: 'aud'}, `♫ 오리지널 사운드 - ${who}`)))),
    h('div', {class: 'captxt'}, h('div', {class: 'small sub'}, '붙여 넣을 글'), h('pre', null, fin.text || '')));
}
function postFB(row, x, fin) {
  return h('div', {class: 'mock'},
    h('div', {class: 'fbpost'},
      h('div', {class: 'fbh'}, h('span', {class: 'av'}, (x.page || bname(S.bundle)).slice(0, 1)), h('span', null, h('b', null, x.page || bname(S.bundle)), h('small', null, '방금 · 🌐'))),
      h('pre', {class: 'fbt'}, fin.text || ''),
      h('div', {class: 'fbv'}, row.thumb ? h('img', {alt: '', src: fileOf(S.bundle, row.id, row.thumb)}) : null, h('span', {class: 'play'}, '▶')),
      h('div', {class: 'fbb'}, h('span', null, '👍 좋아요'), h('span', null, '💬 댓글 달기'), h('span', null, '↗ 공유하기'))));
}
function blogPreview(row, p, x, fin) {
  const st = (S.up && S.up.settings) || {};
  const blocks = x.blocks || [];
  const check = x.check || [];
  const today = new Date();
  const date = `${today.getFullYear()}. ${today.getMonth() + 1}. ${today.getDate()}.`;
  const tags = (x.texts && x.texts.tags) || [];
  const B = b => {
    if (b.type === 'image') return h('figure', {class: 'nbimg'}, h('img', {alt: '', loading: 'lazy', src: fileOf(S.bundle, row.id, b.file)}));
    if (b.type === 'heading') return h('h3', {class: 'nbh'}, '■ ' + b.text);
    if (b.type === 'quote') { const ls = String(b.text || '').split('\n'); return h('blockquote', {class: 'nbq'}, h('b', null, ls[0]), ls.slice(1).map(l => h('div', null, '✔ ' + l))); }
    if (b.type === 'list') return h('ul', {class: 'nbl'}, (b.items || []).map(t => h('li', null, t)));
    return h('p', {class: 'nbp'}, String(b.text || '').split('\n').map((l, i) => [i ? h('br') : null, l]));
  };
  return h('div', {class: 'mock blog'},
    h('div', {class: 'nbwrap'},
      h('div', {class: 'nbtop'}, h('span', {class: 'nbn'}, 'N'), h('span', null, st.blog_id ? `blog.naver.com/${st.blog_id}` : '네이버 블로그')),
      h('div', {class: 'nbcat'}, '건강 루틴'),
      h('h1', {class: 'nbtitle'}, fin.title || ''),
      h('div', {class: 'nbby'}, h('span', {class: 'av'}, bname(S.bundle).slice(0, 1)), h('b', null, bname(S.bundle)), h('span', null, date)),
      h('div', {class: 'nbbody'}, blocks.map(B)),
      tags.length ? h('div', {class: 'nbtags'}, tags.map(t => h('span', null, '#' + t))) : null),
    check.length ? h('div', {class: 'chk'}, h('div', {class: 'small sub'}, `블로그 글 점검 · 파워블로그·AI 브리핑 기준${fin.keyword ? ` · 검색어 '${fin.keyword}'` : ''}`),
      h('table', null, check.map(c => h('tr', {class: c.ok ? 'ok' : 'warn'}, h('td', null, c.ok ? '✓' : '!'), h('td', null, c.name), h('td', {class: 'mono'}, c.value), h('td', {class: 'sub'}, c.want))))) : null,
    (S.up && S.up.rules) ? h('details', {class: 'rules small'}, h('summary', null, '블로그 글쓰기 기준 보기'),
      h('ul', null, S.up.rules.map(r => h('li', null, h('b', null, r.name), ` ${r.want} — `, h('span', {class: 'sub'}, r.why))))) : null);
}

FOOT.upload = () => [['인스타·페북: 유튜브 공개 시각에 자동', '블로그: PC가 임시저장 · 틱톡: 딸깍 한 번'], '올린 뒤 숫자는 ⑤ 성과 관리에서'];
