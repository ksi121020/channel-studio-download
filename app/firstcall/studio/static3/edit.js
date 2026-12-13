/* 채널 스튜디오 0.5.1 · 편집실(시안 3안 '편집실 — 언제든 열어서 캡컷처럼 고치기')
   왼쪽: 재료(기획·대본·목소리·편집·검사·올리기·설정) — 예전 작업 카드 기능을 그대로 넣었다
   가운데: 미리 보기(영상·장면 그림, 가림 영역, 장면 넘기기) + 0.6.3 '이 영상 고치기' 대화(사진·영상 붙이기) / 오른쪽: 고른 장면 속성
   (0.7.7: 대화가 길어져도 영상이 작아지지 않게 — 넓으면 쇼츠는 영상 옆에 대화, 아니면 대화 목록 높이 고정)
   아래: 터지는 공식에서 온 편집 규칙, 타임라인(효과음·자막·영상·목소리 파형·음악). work.js 다음에 읽는다. */
'use strict';
const ED = {waves: new Map(), viral: {}};
SCREENS.card.flush = true;
const ED_TABS = [['plan', '기획'], ['script', '대본'], ['voice', '목소리'], ['edit', '편집'], ['check', '검사'], ['schedule', '올리기'], ['set', '설정']];

/* 왼쪽 칸: 이 채널 영상(0.7.6: 만드는 중 + 다 만든 영상 날짜별 · 종류 단추, vids.js) + 이 영상 내려받기 */
SIDE.card = () => {
  const p = S.card && S.card.data;
  const cards = vmRanked(cardsOf(S.bundle));
  const P = vmSideParts(cards, vmCards([S.bundle]));
  const sig = JSON.stringify([S.bundle, S.card && S.card.id, P.sig,
    p ? [p.rev, (p.video || {}).file, ((p.video || {}).front || {}).at, ((p.thumbs || {}).at), (p.stages.voice || {}).at] : 0]);
  return [sig, () => [
    h('div', {class: 'binhd'}, h('h2', null, '영상 목록'), h('span', null, `${bname(S.bundle)} ${cards.length}편`), h('span', {class: 'r'}), vmBigBtn()),
    P.nodes(),
    p ? downloads(p) : null]];
};
function downloads(p) {
  const v = p.video, th = p.thumbs || {};
  const pick = (th.items || [])[Number.isInteger(th.chosen) ? th.chosen : (th.pick || 0)];
  const name = ((p.script || {}).title || p.title).replace(/[\\/:*?"<>|]/g, ' ').slice(0, 60);
  const item = (label, sub, href, file) => h('a', {class: 'dl', href, download: file}, h('span', null, h('span', null, label), h('span', {class: 's'}, sub)), h('span', {class: 'i', 'aria-hidden': 'true'}, '⤓'));
  const fr = v && v.front;            // 0.7.6: 고른 썸네일을 맨 앞에 붙여 올린 영상(있으면 그것이 '올린 영상')
  const list = [
    fr ? item('올린 영상 MP4', `맨 앞 썸네일 ${fr.lead}초 포함 · ${Math.round(fr.seconds || 0)}초`, fileUrl(p.id, fr.file, fr.at), `${name}.mp4`) : null,
    v ? item(fr ? '원본 MP4' : '영상 MP4', `${v.shape === 'long' ? '1920×1080' : '1080×1920'} · ${Math.round(v.seconds)}초${fr ? ' · 맨 앞 썸네일 없음' : ''}`,
      fileUrl(p.id, v.file, v.at), fr ? `${name} 원본.mp4` : `${name}.mp4`) : null,
    pick ? item('표지 그림', 'JPG · 고른 썸네일', fileUrl(p.id, pick.file, th.at), `${name} 표지.jpg`) : null,
    v && v.sheet ? item('장면 한눈에', 'PNG · 장면 그림 모아 보기', fileUrl(p.id, v.sheet, v.at), `${name} 장면.png`) : null,
    p.voice ? item('목소리만', 'WAV · 내레이션', fileUrl(p.id, 'voice.wav', p.stages.voice.at), `${name} 목소리.wav`) : null,
  ].filter(Boolean);
  return h('section', {class: 'dls', 'aria-labelledby': 'dl-title'}, h('h2', {id: 'dl-title'}, '이 영상 내려받기'),
    list.length ? list : h('span', {class: 'muted small'}, '영상을 다 만들면 여기서 받을 수 있어요'));
}
FOOT.card = () => {
  const p = S.card && S.card.data;
  const a = (p && p.auto) || {};
  const full = !!((((S.state || {}).settings || {}).auto) || {}).full;
  return [[p ? `마지막 저장 ${md(p.updated_at)} ${hm(p.updated_at)}` : '불러오는 중',
    a.on ? (full ? '이 영상은 자동 제작 · 전체 자동이라 올리기까지 해요' : "이 영상은 자동 제작 · '검수 통과'를 누르면 정한 시각에 올라가요") : '이 영상은 자동 제작이 꺼져 있어요'],
    '장면을 고치면 바뀐 장면만 다시 만들어요'];
};

/* 화면 */
MOUNT.card = () => {
  R.edHead = h('div', {class: 'edhd'});
  R.edRail = h('div', {class: 'edrail', role: 'tablist', 'aria-label': '재료'});
  R.edPanel = h('div', {class: 'edpanel'});
  R.edFrame = h('div', {class: 'edstage'});
  R.edCtl = h('div', {class: 'edctl'});
  R.edTalk = h('div', {class: 'edtalk'});
  R.edIns = h('section', {class: 'edins', 'aria-label': '속성'});
  R.edTrend = h('section', {class: 'edtrend', 'aria-labelledby': 'trend-title'});
  R.edTl = h('section', {class: 'edtl', 'aria-labelledby': 'tl-title'});
  R.edVideo = null; R.edVideoKey = '';
  /* 0.7.7(대표님: "편집실에서 대화하고나면 영상볼수있는게 작아지거든?"): 영상 · 단추 · 고치기 대화를 한 칸(edpin)에 묶는다.
     가운데 칸이 넓으면 쇼츠는 영상 왼쪽 · 대화 오른쪽(app.css 0.7.7), 아니면 예전처럼 아래로 쌓되 대화 목록 높이는 고정 */
  R.edPin = h('div', {class: 'edpin'}, R.edFrame, R.edCtl, R.edTalk);
  add(R.page, R.edHead,
    h('div', {class: 'edmain'},
      h('section', {class: 'edmat', 'aria-label': '재료'}, R.edRail, R.edPanel),
      h('section', {class: 'edprev', 'aria-label': '미리 보기'}, R.edPin),
      R.edIns),
    R.edTrend, R.edTl);
};
PAINT.card = () => {
  const c = S.card;
  const row = cardRow(c.id);
  if (row && row.rev !== c.rev) loadCard(false);
  const p = c.data;
  if (!p) { once(R.edHead, 'wait:' + c.id, () => h('div', {class: 'empty'}, c.id ? '불러오는 중이에요…' : '영상 목록에서 영상을 골라 주세요.')); return; }
  if (!c.tab) c.tab = p.stage === 'done' ? 'schedule' : p.stage;
  edHead(p); edRail(p);
  const typing = el => { const f = document.activeElement; return f && el.contains(f) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(f.tagName); };
  if (!typing(R.edPanel)) edPanel(p);
  edFrame(p); edCtl(p); edTalk(p);
  if (!typing(R.edIns)) edIns(p);
  edTrend(p); edTl(p);
  spdPreview(p);
};

/* 머리 줄 */
function edHead(p) {
  const j = cardJob(p.id);
  const st = p.stages[p.stage] || {};
  const no = STAGE_NO[p.stage] || '';
  const onYoutube = !!((p.upload || {}).youtube_id && !(p.upload || {}).gone);
  const stTag = j ? [`만드는 중 · ${stageName(p.stage)} ${pct(j.progress)}`, 'teal'] : p.stage === 'done' ? [onYoutube ? '유튜브에 올림' : '다 만듦', 'ok']
    : st.state === 'ready' ? [p.stage === 'check' ? '검수 통과 기다림' : '대표님 확인 기다림', 'warn'] : st.state === 'failed' ? ['멈춤', 'bad'] : [`${stageName(p.stage)} 차례`, ''];
  const sig = JSON.stringify([p.id, p.rev, p.stage, st.state, j && [j.status, Math.round(j.progress * 100)], S.card.tab, S.armed]);
  once(R.edHead, sig, () => [
    h('button', {type: 'button', class: 'btn sm ghost', onclick: () => go(S.prevTab && S.prevTab !== 'card' ? S.prevTab : 'live')}, '← 목록'),
    h('h1', null, '편집실'),
    h('span', {class: 'tag ' + stTag[1]}, `${no} ${stTag[0]}`),
    h('span', {class: 'ttl'}, (p.script || {}).title || p.title), h('span', {class: 'tag'}, p.id),
    h('span', {class: 'r'},
      p.stage === 'check' && st.state === 'ready' && S.card.tab !== 'check' ? h('button', {type: 'button', class: 'btn pri', onclick: () => { S.card.tab = 'check'; paint(); }}, '검수하기') : null,
      p.stage === 'schedule' && !j && S.card.tab !== 'schedule' ? h('button', {type: 'button', class: 'btn pri', onclick: () => { S.card.tab = 'schedule'; paint(); }}, '올리기') : null,
      st.state === 'ready' && !['check'].includes(p.stage) && S.card.tab !== p.stage ? h('button', {type: 'button', class: 'btn pri', onclick: () => { S.card.tab = p.stage; paint(); }}, `${stageName(p.stage)} 보기`) : null,
      onYoutube ? null : delBtn(p.id, S.card.bid || S.bundle, '삭제', () => {
        S.card = {id: null, bid: '', data: null, rev: -1, scene: null, open: {}, ticks: {}, thumb: null, preview: null}; go('stage'); }))]);
}
function edRail(p) {
  const states = ED_TABS.map(([k]) => k === 'set' ? '' : (p.stages[k] || {}).state || '');
  once(R.edRail, JSON.stringify([S.card.tab, states, p.stage]), () => ED_TABS.map(([k, name], i) => {
    const s = states[i];
    return h('button', {type: 'button', role: 'tab', 'aria-selected': String(S.card.tab === k), class: s + (p.stage === k ? ' cur' : ''),
      onclick: () => { S.card.tab = k; paint(); R.edPanel.scrollTop = 0; }},
      h('span', {class: 'ic', 'aria-hidden': 'true'}, s === 'approved' ? '✓' : s === 'running' ? '…' : s === 'ready' ? '!' : s === 'failed' ? '×' : ''), name);
  }));
}
function edPanel(p) {
  const k = S.card.tab;
  const j = cardJob(p.id);
  const st = p.stages[k] || {};
  const sig = JSON.stringify([k, S.card.rev, p.rev, j && [j.status, Math.round(j.progress * 50)], S.card.editScript, S.card.restart, !!S.card.preview, S.armed, S.card.scene, S.card.speed || 0, p.speed || 0]);
  once(R.edPanel, sig, () => {
    const title = k === 'set' ? '설정' : STAGE_TITLE[k];
    const head = h('div', {class: 'edph'}, h('h2', null, title), k !== 'set' ? tagFor(st.state || 'idle') : null,
      st.note ? h('span', {class: 'muted small ell', title: st.note}, st.note) : null, st.error ? h('span', {class: 'tag bad ell', title: st.error}, st.error) : null);
    let body;
    if (k === 'set') body = cardControls(p);
    else if (k === 'edit') body = editPanel(p, st);
    else if (k === 'schedule') body = [BLOCK.schedule(p, st), sharePanel(p)];
    else body = (BLOCK[k] || (() => null))(p, st);
    return [head, body];
  });
}
function editPanel(p, st) {          // 편집 단계: 썸네일·장면 미리 보기·바뀐 장면 다시 만들기(영상은 가운데에서 봐요)
  if (p.footage) return footageBlock(p, st);
  const d = p.direction || {};
  const changed = (d.changed || []).length;
  if (!p.video) return h('div', {class: 'bb'}, h('p', {class: 'muted small'}, '연출안대로 장면마다 영상 조각을 만들고, 자막·효과음·배경음악을 넣어 이어 붙여요. 썸네일 후보도 2~3개 만들어요.'),
    storyboard(p), h('div', {class: 'row'}, runBtn(p, 'edit', '영상 만들기', {pri: true})));
  const v = p.video;
  return h('div', {class: 'bb'},
    h('div', {class: 'row small'}, h('span', {class: 'tag'}, `${Math.round(v.seconds)}초`), h('span', {class: 'tag'}, SHAPE_KO[v.shape] || ''),
      p.voice ? h('span', {class: 'tag'}, `목소리 ${spdTxt(spdNow(p))}`) : null,
      v.music && v.music.title ? h('span', {class: 'tag'}, `음악: ${v.music.title}`) : null, v.ai_images ? h('span', {class: 'tag'}, `AI 그림 ${v.ai_images}장`) : null,
      (v.problems || []).length ? h('span', {class: 'tag bad'}, v.problems.join(' · ')) : null),
    changed ? h('div', {class: 'row'}, h('span', {class: 'tag warn'}, `바꾼 장면 ${changed}개가 아직 영상에 없어요`),
      h('button', {type: 'button', class: 'btn pri', disabled: !!cardJob(p.id), onclick: () => act(() => POST(`/api/projects/${p.id}/rerender`), '바뀐 장면만 새로 만들어요')}, '바뀐 장면 다시 만들기')) : null,
    storyboard(p), thumbBox(p),
    h('div', {class: 'row'}, runBtn(p, 'edit', '처음부터 다시 만들기'), okBtn(p, 'edit')));
}
function cardControls(p) {           // 예전 카드 머리의 단추들(형태·자동 제작·쇼츠·새로 제작·삭제·보관)
  const a = p.auto || {};
  const canShape = !(p.stages.voice.state === 'approved' || p.video);
  const onYoutube = !!((p.upload || {}).youtube_id && !(p.upload || {}).gone);
  return h('div', {class: 'bb'},
    h('div', {class: 'kv'},
      h('span', null, '형태'), canShape ? h('select', {class: 'in sm', 'aria-label': '영상 형태', onchange: e => act(() => POST(`/api/projects/${p.id}/shape`, {shape: e.target.value}).then(d => { S.card.data = d; }), '형태를 바꿨어요')},
        Object.entries(SHAPE_KO).map(([k, v]) => h('option', {value: k, selected: (p.shape || 'short') === k}, v))) : h('span', {class: 'tag', style: 'justify-self:start'}, SHAPE_KO[p.shape] || '세로 쇼츠'),
      h('span', null, '자동 제작'), h('span', {class: 'row'}, h('button', {type: 'button', class: 'btn sm ' + (a.on ? 'pri' : ''), onclick: () => act(() => POST(`/api/projects/${p.id}/auto`, {on: !a.on}), a.on ? '이 영상의 자동 제작을 껐어요' : '자동으로 이어서 만들어요')}, a.on ? '켜짐' : '꺼짐'),
        a.hold ? h('span', {class: 'tag bad'}, '멈춘 까닭: ' + a.hold) : null),
      p.shape === 'long' && p.script ? h('span', null, '쇼츠') : null,
      p.shape === 'long' && p.script ? h('span', {class: 'row'}, h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST(`/api/projects/${p.id}/shorts`), '쇼츠로 뽑을 구간을 고르는 중이에요')}, '쇼츠 뽑기'),
        (p.shorts || []).length ? h('span', {class: 'muted small'}, `뽑은 쇼츠 ${p.shorts.length}개`) : null) : null,
      h('span', null, '카드 번호'), h('span', {class: 'mono small'}, p.id)),
    onYoutube ? h('p', {class: 'muted small'}, '유튜브에 올린 영상은 새로 제작하거나 지울 수 없어요.') : h('div', {class: 'row'},
      h('button', {type: 'button', class: 'btn', onclick: () => { S.card.restart = !S.card.restart; paint(); }}, S.card.restart ? '다시 만들기 닫기' : '방향 다시 잡고 새로 제작'),
      h('button', {type: 'button', class: 'btn ' + (S.armed === 'del:' + p.id ? 'amb' : 'ghost'), onclick: () => {
        if (S.armed !== 'del:' + p.id) { S.armed = 'del:' + p.id; toast('한 번 더 누르면 이 영상 카드를 지워요(만드는 중이면 멈춰요).', 'bad'); setTimeout(() => { if (S.armed === 'del:' + p.id) { S.armed = ''; paint(); } }, 6000); paint(); return; }
        S.armed = ''; act(() => POST(`/api/projects/${p.id}/delete`).then(() => { S.card = {id: null, bid: '', data: null, rev: -1, scene: null, open: {}, ticks: {}, thumb: null, preview: null}; go('live'); }), '영상 카드를 지웠어요'); }},
        S.armed === 'del:' + p.id ? '한 번 더 누르면 삭제' : '삭제'),
      h('button', {type: 'button', class: 'btn ghost', onclick: () => act(() => POST(`/api/projects/${p.id}/archive`, {archived: !p.archived}), p.archived ? '꺼냈어요' : '보관했어요')}, p.archived ? '꺼내기' : '보관')),
    S.card.restart && !onYoutube ? restartForm(p) : null);
}

/* 가운데: 미리 보기 */
function sceneSpans(p) {
  const sp = ((p.voice || {}).spans) || [];
  const total = ((p.voice || {}).total) || (p.video || {}).seconds || 0;
  return sp.map((s, i) => [i === 0 ? 0 : s[0], i + 1 < sp.length ? sp[i + 1][0] : total]);
}
function edFrame(p) {
  const v = p.video;
  const wide = (p.shape || 'short') === 'long';
  const b = p.board || {};
  const i = S.card.scene;
  const key = v ? `v:${v.file}:${v.at}` : `i:${(b.files || [])[i ?? 0] || ''}:${b.at}`;
  if (R.edPin) R.edPin.classList.toggle('v', !wide);   // 0.7.7: 세로 영상(쇼츠)이면 넓은 화면에서 영상 옆에 대화
  if (R.edVideoKey !== key || !R.edFrame.firstChild) {
    R.edVideoKey = key;
    const box = h('div', {class: 'edfr' + (wide ? ' wide' : '')});
    if (v) {
      R.edVideo = h('video', {preload: 'metadata', playsinline: true, src: fileUrl(p.id, v.file, v.at)});
      R.edVideo.addEventListener('timeupdate', () => edTick(p));
      R.edVideo.addEventListener('play', () => edTick(p)); R.edVideo.addEventListener('pause', () => edTick(p));
      R.edVideo.addEventListener('click', () => { if (R.edVideo.paused) R.edVideo.play(); else R.edVideo.pause(); });
      box.appendChild(R.edVideo);
    } else {
      R.edVideo = null;
      const f = (b.files || [])[i ?? 0];
      box.appendChild(f ? h('img', {alt: '장면 미리 보기', src: fileUrl(p.id, f, b.at)}) : h('div', {class: 'ph'}, '아직 영상이 없어요'));
    }
    R.edSafe = h('div', {class: 'safe' + (S.card.safe ? '' : ' hide'), 'aria-hidden': 'true'},
      h('span', {class: 'z r'}), h('span', {class: 'z b'}), h('span', {class: 'zl r'}, '버튼 자리'), h('span', {class: 'zl b'}, '글 자리'));
    if (!wide) box.appendChild(R.edSafe);
    clear(R.edFrame, box, h('span', {class: 'fmt'}, wide ? '16:9 · 1920×1080' : '9:16 · 1080×1920'));
  }
  if (R.edSafe) R.edSafe.classList.toggle('hide', !S.card.safe);
}
function edTick(p) {
  const vid = R.edVideo; if (!vid) return;
  const t = vid.currentTime || 0, total = vid.duration || (p.video || {}).seconds || 1;
  if (R.edTime) R.edTime.textContent = `${fmtT(t)} / ${fmtT(total)}`;
  if (R.edPlay) R.edPlay.textContent = vid.paused ? '▶' : '❚❚';
  if (R.edHead2) R.edHead2.style.left = `${Math.min(100, t / total * 100)}%`;
  const spans = sceneSpans(p);
  const cur = spans.findIndex(([a, b]) => t >= a && t < b);
  if (R.edClips) R.edClips.forEach((el, k) => el.classList.toggle('play', k === cur));
}
function fmtT(t) { t = Math.max(0, t || 0); return `${String(Math.floor(t / 60)).padStart(2, '0')}:${(t % 60).toFixed(1).padStart(4, '0')}`; }
function seekScene(p, i) {
  const spans = sceneSpans(p);
  S.card.scene = Math.max(0, Math.min((spans.length || 1) - 1, i));
  if (R.edVideo && spans[S.card.scene]) { R.edVideo.currentTime = spans[S.card.scene][0] + 0.05; }
  paint();
}
function edCtl(p) {
  once(R.edCtl, JSON.stringify([p.id, !!p.video, !!S.card.safe, p.shape, p.speed || 0, S.card.speed || 0, !!cardJob(p.id), S.armed]), () => {
    R.edPlay = h('button', {type: 'button', class: 'tb play', 'aria-label': '재생', disabled: !p.video, onclick: () => { if (!R.edVideo) return; if (R.edVideo.paused) R.edVideo.play(); else R.edVideo.pause(); }}, '▶');
    R.edTime = h('span', {class: 'tm'}, `${fmtT(0)} / ${fmtT((p.video || {}).seconds || 0)}`);
    return [
      h('button', {type: 'button', class: 'tb', 'aria-label': '처음으로', onclick: () => { if (R.edVideo) R.edVideo.currentTime = 0; S.card.scene = 0; paint(); }}, '⏮'),
      h('button', {type: 'button', class: 'tb', 'aria-label': '앞 장면', onclick: () => seekScene(p, (S.card.scene ?? 0) - 1)}, '‹'),
      R.edPlay,
      h('button', {type: 'button', class: 'tb', 'aria-label': '다음 장면', onclick: () => seekScene(p, (S.card.scene ?? -1) + 1)}, '›'),
      R.edTime,
      p.shape !== 'long' ? h('button', {type: 'button', class: 'tb' + (S.card.safe ? ' on' : ''), onclick: () => { S.card.safe = !S.card.safe; paint(); }}, '가림 영역') : null,
      p.footage ? null : h('span', {class: 'spdc'}, h('span', {class: 'lb'}, '빠르기'), spdSelect(p), spdApply(p)),
      h('button', {type: 'button', class: 'tb', style: 'margin-left:auto', 'aria-label': '전체 화면', disabled: !p.video, onclick: () => { if (R.edVideo && R.edVideo.requestFullscreen) R.edVideo.requestFullscreen(); }}, '⤢')];
  });
  edTick(p);
}
function edTalk(p) {                 // 0.6.3: 고치기는 대화창 하나로(말로 고치기·목소리 다시 만들기·썸네일 말로 고치기를 모았다)
  R.edTalk.classList.add('fx');
  fixChat(R.edTalk, p, S.card.bid || S.bundle);
}

/* 오른쪽: 고른 장면 속성(예전 장면 고치기 그대로) */
function edIns(p) {
  const i = S.card.scene;
  const d = p.direction || {};
  const sig = JSON.stringify([p.id, S.card.rev, i, !!cardJob(p.id)]);
  once(R.edIns, sig, () => {
    if (i === null || i === undefined || !(d.scenes || [])[i]) {
      const spans = sceneSpans(p);
      return [h('div', {class: 'insh'}, h('h2', null, '속성'), h('span', null, '아래 타임라인이나 장면 그림을 누르면 그 장면을 여기서 고쳐요')),
        h('div', {class: 'inslist'}, STAGE_KEYS.map(k => h('div', {class: 'kv3'}, h('span', null, stageName(k)), h('span', null, (p.stages[k] || {}).note || ''), tagFor((p.stages[k] || {}).state || 'idle'))),
          (d.scenes || []).length ? h('div', {class: 'small sub', style: 'margin-top:6px'}, `장면 ${d.scenes.length}개 · ${spans.length ? `${Math.round((p.voice || {}).total || 0)}초` : ''} · 음악 ${MOOD_KO[d.music] || d.music || '-'}`) : null)];
    }
    const sp = sceneSpans(p)[i] || [0, 0];
    const ed = sceneEditor(p);
    return [h('div', {class: 'insh'}, h('h2', null, `속성 · 장면 ${i + 1}`), h('span', null, `${sp[0].toFixed(1)}~${sp[1].toFixed(1)}초`)), ed];
  });
}

/* 아래: 터지는 공식 편집 규칙 */
async function loadViralFor(bid) {
  if (ED.viral[bid] !== undefined) return;
  ED.viral[bid] = null;
  try { ED.viral[bid] = await GET('/api/viral', bid); } catch (e) { ED.viral[bid] = {}; }
  paint();
}
function edTrend(p) {
  loadViralFor(S.bundle);
  const v = ED.viral[S.bundle];
  const n = (v && v.notes) || {};
  const rules = [...(n.visual || []), ...(n.rules || [])].map(x => typeof x === 'string' ? x : JSON.stringify(x)).slice(0, 6);
  once(R.edTrend, JSON.stringify([S.bundle, rules]), () => [
    h('h2', {id: 'trend-title'}, '요즘 숏폼 편집 · 터지는 공식'),
    rules.length ? rules.map(t => h('span', {class: 'rule', title: t}, t.length > 46 ? t.slice(0, 44) + '…' : t))
      : h('span', {class: 'muted small'}, v === null ? '불러오는 중이에요…' : "아직 분석 전이에요. '1 조사'에서 조사를 하면 잘 터진 영상의 편집 규칙이 여기에 떠요"),
    h('button', {type: 'button', class: 'btn sm ghost', style: 'margin-left:auto', onclick: () => go('research')}, '터지는 공식 전체 보기')]);
}

/* 아래: 타임라인 */
async function loadWave(p) {
  const key = p.id + ':' + p.stages.voice.at;
  if (!p.voice || ED.waves.has(key)) return ED.waves.get(key);
  ED.waves.set(key, null);
  try {
    const buf = await fetch(fileUrl(p.id, 'voice.wav', p.stages.voice.at), {credentials: 'same-origin'}).then(r => { if (!r.ok) throw new Error(); return r.arrayBuffer(); });
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const ctx = new Ctx();
    const audio = await ctx.decodeAudioData(buf);
    ctx.close && ctx.close();
    const ch = audio.getChannelData(0), N = 240, step = Math.max(1, Math.floor(ch.length / N)), peaks = [];
    for (let i = 0; i < N; i++) { let m = 0; for (let k = i * step; k < Math.min(ch.length, (i + 1) * step); k += 8) m = Math.max(m, Math.abs(ch[k])); peaks.push(m); }
    const top = Math.max(0.01, ...peaks);
    ED.waves.set(key, peaks.map(x => x / top));
  } catch (e) { ED.waves.set(key, []); }
  if (S.tab === 'card') paint();
}
function edTl(p) {
  const spans = sceneSpans(p);
  const total = ((p.voice || {}).total) || (p.video || {}).seconds || 0;
  const d = p.direction || {};
  const sc = (p.script || {}).scenes || [];
  const b = p.board || {};
  const key = p.id + ':' + (p.stages.voice || {}).at;
  const wave = ED.waves.get(key);
  if (p.voice && wave === undefined) loadWave(p);
  const sig = JSON.stringify([p.id, S.card.rev, S.card.scene, total, b.at, !!wave && wave.length, (d.changed || []).length]);
  once(R.edTl, sig, () => {
    if (!spans.length || !total) return [h('div', {class: 'tlh'}, h('h2', {id: 'tl-title'}, '타임라인')),
      h('div', {class: 'empty'}, '목소리를 만들면 장면마다 길이가 정해지고 여기서 타임라인으로 보여요.')];
    const pos = (a, z) => `left:${(a / total * 100).toFixed(2)}%;width:calc(${((z - a) / total * 100).toFixed(2)}% - 2px)`;
    R.edClips = [];
    const lane = (name, sub, cls, kids) => [h('div', {class: 'tkh ' + cls}, h('span', null, name), h('span', null, sub)), h('div', {class: 'tkl ' + cls}, kids)];
    const sfx = spans.map(([a], i) => { const s = ((d.scenes || [])[i] || {}).sfx; return s && s !== 'none' ? h('span', {class: 'clip k-sfx', style: pos(a, Math.min(total, a + Math.max(0.5, total / 40)))}, SFX_KO[s] || s) : null; });
    const caps = spans.map(([a, z], i) => h('button', {type: 'button', class: 'clip k-cap' + (S.card.scene === i ? ' sel' : ''), style: pos(a, z), title: `${(sc[i] || {}).say || ''}\n(누르면 오른쪽에서 고쳐요)`,
      onclick: () => { seekScene(p, i); setTimeout(() => { const t = document.getElementById('sced-say'); if (t) { t.focus(); t.scrollIntoView({block: 'nearest'}); } }, 150); }},
      ((sc[i] || {}).say || '').slice(0, 24)));
    const vids = spans.map(([a, z], i) => {
      const el = h('button', {type: 'button', class: 'clip k-scene' + (S.card.scene === i ? ' sel' : '') + (((d.changed || []).includes(i)) ? ' chg' : ''), style: pos(a, z), onclick: () => seekScene(p, i)},
        (b.files || [])[i] ? h('img', {alt: '', loading: 'lazy', src: fileUrl(p.id, b.files[i], b.at)}) : null,
        h('span', null, `S${i + 1}` + (isFoot((d.scenes || [])[i]) ? ' · 내 영상' : (((d.scenes || [])[i] || {}).visual === 'image') ? '' : ' · ' + (TEMPLATE_KO[((d.scenes || [])[i] || {}).motion] || '모션'))));
      R.edClips.push(el); return el;
    });
    const wv = h('canvas', {class: 'wave', width: '1200', height: '40', 'aria-hidden': 'true'});
    setTimeout(() => drawWave(wv, wave || []), 0);
    const ticks = [];
    const stepT = total > 120 ? 30 : total > 40 ? 10 : total > 20 ? 5 : 2;
    for (let t = 0; t < total; t += stepT) ticks.push(h('span', {style: `left:${(t / total * 100).toFixed(2)}%`}, `${t}s`));
    R.edHead2 = h('span', {class: 'phead', 'aria-hidden': 'true'});
    const mood = MOOD_KO[d.music] || d.music || '';
    const mtitle = ((p.video || {}).music || {}).title || '';
    return [
      h('div', {class: 'tlh'}, h('h2', {id: 'tl-title'}, '타임라인'),
        h('span', {class: 'muted small'}, `장면 ${spans.length}개 · ${total.toFixed(1)}초 · 장면을 누르면 그 장면으로 가서 오른쪽에서 고쳐요`),
        (d.changed || []).length ? h('button', {type: 'button', class: 'btn sm pri', style: 'margin-left:auto', disabled: !!cardJob(p.id),
          onclick: () => act(() => POST(`/api/projects/${p.id}/rerender`), '바뀐 장면만 새로 만들어요')}, `바뀐 장면 ${d.changed.length}개 다시 만들기`) : null),
      h('div', {class: 'tlgrid'},
        h('div', {class: 'tkh ln-rul'}), h('div', {class: 'tkl ln-rul'}, ticks),
        lane('효과음', `${sfx.filter(Boolean).length}개`, 'ln-sfx', sfx),
        lane('자막', '누르면 고쳐요', 'ln-cap', caps),
        lane('영상', `장면 ${spans.length}개`, 'ln-vid', vids),
        lane('목소리', (S.state && S.state.settings && S.state.settings.auto && S.state.settings.auto.voice) || '내레이션', 'ln-voi', [wv]),
        lane('음악', mtitle || mood || '없음', 'ln-mus', mood ? h('span', {class: 'clip k-mus', style: pos(0, total)}, `${mood}${mtitle ? ' · ' + mtitle : ''} · 말할 땐 작게`) : null),
        h('div', {class: 'tlov', 'aria-hidden': 'true'}, R.edHead2))];
  });
  edTick(p);
}
function drawWave(cv, peaks) {
  const g = cv.getContext && cv.getContext('2d'); if (!g) return;
  const W = cv.width, H = cv.height;
  g.clearRect(0, 0, W, H);
  g.fillStyle = '#5FD3C8';
  if (!peaks.length) { g.globalAlpha = .35; for (let x = 0; x < W; x += 5) { const v = Math.abs(Math.sin(x * .05) * .6 + Math.sin(x * .013) * .4); g.fillRect(x, H / 2 - v * H * .35, 2, v * H * .7); } return; }
  const bw = W / peaks.length;
  peaks.forEach((v, i) => { const hh = Math.max(2, v * H * .9); g.fillRect(i * bw, (H - hh) / 2, Math.max(1, bw - 1), hh); });
}

/* 올리기 칸: 다른 곳에도 올리기(인스타그램·틱톡·네이버 블로그) — 예전 화면에만 있던 기능 */
function sharePanel(p) {
  const si = p.share_info || {platforms: []};
  const j = cardJob(p.id);
  const on = (si.platforms || []).filter(x => x.on);
  if (!on.length) return h('div', {class: 'bb'}, h('b', null, '다른 곳에도 올리기'),
    h('p', {class: 'muted small'}, "이 채널은 지금 유튜브만 켜져 있어요. ④ 올리기 화면 위쪽에서 인스타그램·페이스북·틱톡·블로그를 켜면 여기서 올릴 글을 만들어요."),
    h('button', {type: 'button', class: 'btn sm', onclick: () => { S.upPick = S.bundle + ':' + p.id; go('upload'); }}, '올리기 화면 열기'));
  const any = on.some(x => x.has);
  const copy = text => { try { navigator.clipboard.writeText(text).then(() => toast('글을 복사했어요', 'ok')); } catch (e) { toast('복사하지 못했어요. 글을 길게 눌러 복사해 주세요.', 'bad'); } };
  return h('div', {class: 'bb share'},
    h('div', {class: 'row'}, h('b', null, '다른 곳에도 올리기'), si.at ? h('span', {class: 'muted small'}, `글 ${md(si.at)} ${hm(si.at)}`) : null,
      !si.ready ? h('span', {class: 'tag warn'}, '검수 통과 뒤에 쓸 수 있어요') : null,
      h('button', {type: 'button', class: 'btn sm' + (any ? '' : ' pri'), style: 'margin-left:auto', disabled: !si.ready || !!j,
        onclick: () => act(() => POST(`/api/projects/${p.id}/share`), '올릴 글을 쓰는 중이에요')}, any ? '글 다시 만들기' : '올릴 글 만들기')),
    si.comment ? h('p', {class: 'muted small'}, `고정 댓글: ${si.comment}`) : null,
    h('button', {type: 'button', class: 'btn sm pri', onclick: () => { S.upPick = S.bundle + ':' + p.id; go('upload'); }}, '올리기 화면에서 미리 보기 · 다섯 곳 상태'),
    on.map(x => {
      const f = x.final || {};
      const text = [f.title ? `${f.title}\n\n` : '', f.text || '', f.tags ? `\n\n${f.tags}` : ''].join('');
      const posted = (x.post || {}).state === 'posted';
      return h('div', {class: 'shp'},
        h('div', {class: 'row'}, h('b', null, x.name), x.account || x.username ? h('span', {class: 'muted small'}, x.username ? '@' + x.username : x.account) : null,
          h('span', {class: 'tag ' + (posted ? 'ok' : (x.post || {}).state === 'failed' ? 'bad' : x.has ? 'teal' : '')}, posted ? '올림' : (x.post || {}).state === 'failed' ? '실패' : x.has ? '글 준비됨' : '글 없음'),
          null),
        x.has ? h('div', {class: 'pre small'}, text) : null,
        x.has ? h('div', {class: 'row'},
          h('button', {type: 'button', class: 'btn sm', onclick: () => copy(text)}, '글 복사'),
          x.key === 'instagram' && x.linked ? h('button', {type: 'button', class: 'btn sm pri', disabled: !!j || x.blocked || posted,
            onclick: () => act(() => POST(`/api/projects/${p.id}/share/publish`, {platform: 'instagram'}), '인스타그램에 올리는 중이에요')}, '프로그램이 올리기') : null,
          h('button', {type: 'button', class: 'btn sm ghost', onclick: () => act(() => POST(`/api/projects/${p.id}/share/mark`, {platform: x.key, posted: !posted}).then(d => { if (d && d.id) S.card.data = d; }),
            posted ? '올린 기록을 지웠어요' : '올렸다고 기록했어요')}, posted ? '올린 기록 지우기' : '직접 올렸어요')) : null,
        (x.post || {}).url ? h('a', {class: 'small', href: x.post.url, target: '_blank', rel: 'noopener'}, '올린 곳 보기 →') : null);
    }));
}
