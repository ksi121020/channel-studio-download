/* 0.7.1 채널 썸네일 디자인(2026-12-11 대표님: 롱폼·쇼츠 모두 썸네일은 항상, 채널마다 원하는 디자인을 고르면 배워서 그 채널에 맞게)
   - 디자인 6가지 가운데 고르기(이 채널 주제로 그린 견본이 있으면 견본, 없으면 디자인 그림)
   - 참고 썸네일(좋아하는 다른 채널 썸네일 사진) 올리면 Claude 가 보고 규칙을 뽑는다
   - 이 채널 썸네일 규칙(한 줄씩): 직접 적거나, 영상마다 '썸네일 고쳐 줘' 한 말에서 배운다
   - 다른 디자인을 계속 고르면 '바꿀까요?'
   연결 센터(영상 설정 · 브랜드 키트 아래)와 새 채널 만들기·처음 설정에서 같이 쓴다. */
const TS_NAMES = {card: '인물·화면 카드형', center: '가운데 큰 글자형', versus: '비교형', number: '큰 숫자형', news: '뉴스형', mood: '감성 일상형'};
function tsLoad(force, bid) {
  bid = bid || S.bundle;
  if (S.tsBusy === bid) return;
  if (!force && S.ts && S.ts.bid === bid) return;
  S.tsBusy = bid;
  GET('/api/thumbstyle', bid).then(d => { S.ts = {...d, bid}; }).catch(e => { S.ts = {bid, error: e.message || String(e)}; })
    .finally(() => { S.tsBusy = ''; paint(); });
}
function tsSave(body, msg, bid) {
  bid = bid || S.bundle;
  return act(() => POST('/api/thumbstyle', body, bid).then(d => { S.ts = {...d, bid}; }), msg);
}
function tsImg(v, k) {                 // 이 채널 견본이 있으면 견본, 없으면 디자인 그림
  const s = (v.samples && v.samples.shape === v.shape && (v.samples.items || {})[k]) || '';
  const f = s || (v.demos || {})[k] || '';
  return f ? `/files/${f}?b=${encodeURIComponent(v.bid)}&t=${encodeURIComponent((v.samples || {}).at || '')}` : '';
}
function tsSig(v) { return v ? JSON.stringify([v.bid, v.design, v.chosen, v.rules, v.refs, v.suggest, v.samples, v.ref_notes, v.error, v.picks, v.shape, Object.keys(v.demos || {}).length]) : ''; }

/* 디자인 6가지 고르기(작게: 새 채널·처음 설정에서도 씀) */
function tsPicker(v, onPick) {
  return h('div', {class: 'tsgrid' + (v.shape === 'short' ? ' tall' : '')}, (v.designs || []).map((x, i) => {
    const on = v.chosen ? v.design === x.id : x.id === 'center';
    const src = tsImg(v, x.id);
    return h('button', {type: 'button', class: 'tsd' + (on ? ' on' : ''), 'aria-pressed': on ? 'true' : 'false', title: x.desc,
      onclick: () => onPick(x.id, x.name)},
      src ? h('img', {alt: `${x.name} 견본`, loading: 'lazy', src}) : h('span', {class: 'ph'}, x.name),
      h('span', {class: 'tn'}, h('b', null, `${'①②③④⑤⑥'[i] || ''} ${x.name}`), on ? h('span', {class: 'tag teal'}, v.chosen ? '이 채널' : '기본') : null),
      h('span', {class: 'td small muted'}, x.desc));
  }));
}

function thumbStyleCard() {
  tsLoad(false);
  const v = S.ts && S.ts.bid === S.bundle ? S.ts : null;
  const head = h('h2', {'data-en': 'THUMBNAIL'}, '썸네일 디자인');
  if (!v) return h('div', {class: 'card'}, head, h('p', {class: 'muted small'}, '불러오는 중이에요…'));
  if (v.error) return h('div', {class: 'card'}, head, h('p', {class: 'small', style: 'color:var(--red2)'}, v.error),
    h('button', {type: 'button', class: 'btn sm', onclick: () => tsLoad(true)}, '다시 불러오기'));
  const busy = job('thumbstyle');
  const sug = v.suggest;
  const refs = v.refs || [];
  const file = h('input', {type: 'file', accept: 'image/*', multiple: true, class: 'hide', 'aria-hidden': 'true'});
  file.addEventListener('change', async () => {
    const list = [...(file.files || [])].slice(0, 6); file.value = '';
    for (const f of list) {
      try { const d = await tsPut(f); S.ts = {...d, bid: S.bundle}; toast(`${f.name}을(를) 참고 썸네일로 올렸어요`, 'ok'); }
      catch (e) { toast(`${f.name}: ${e.message}`, 'bad'); }
    }
    paint();
  });
  const rules = h('textarea', {class: 'in', rows: String(Math.max(3, Math.min(10, (v.rules || []).length + 2))), style: 'width:100%;height:auto;padding:8px',
    placeholder: '한 줄에 하나씩(예: 둘째 줄은 노란색 / 사람 얼굴을 크게 / 글자는 두 줄까지)'}, (v.rules || []).join('\n'));
  return h('div', {class: 'card tscard'}, head,
    h('p', {class: 'small sub'}, `롱폼·쇼츠 모두 썸네일 후보 3장을 만들어요: 2장은 이 채널 디자인으로, 1장은 다른 디자인으로요. 고르신 것과 '썸네일 고쳐 줘' 하신 말을 배워서 다음 썸네일부터 반영해요.`),
    sug ? h('div', {class: 'warnbox tssug'},
      h('b', null, sug.from === 'ref' ? `참고 썸네일은 '${sug.name}'에 가장 가까워요.` : `썸네일을 '${sug.name}'으로 계속 고르셨어요.`),
      h('span', {class: 'small'}, ` 이 채널 썸네일 디자인을 '${sug.name}'으로 바꿀까요?`),
      h('span', {class: 'row'},
        h('button', {type: 'button', class: 'btn sm pri', onclick: () => act(() => POST('/api/thumbstyle/suggest', {accept: true}).then(d => { S.ts = {...d, bid: S.bundle}; }), `'${sug.name}'으로 바꿨어요`)}, '바꾸기'),
        h('button', {type: 'button', class: 'btn sm', onclick: () => act(() => POST('/api/thumbstyle/suggest', {accept: false}).then(d => { S.ts = {...d, bid: S.bundle}; }), '지금 디자인 그대로 둬요')}, '그대로'))) : null,
    h('div', {class: 'row small'}, h('span', null, '지금: '), h('b', null, v.name), v.chosen ? null : h('span', {class: 'muted'}, '(고르기 전이라 기본 디자인이에요)'),
      h('span', {class: 'muted'}, `· ${v.shape === 'long' ? '가로(롱폼)' : '세로(쇼츠)'} 견본 · 고른 기록 ${v.picks || 0}번`)),
    tsPicker(v, (id, name) => tsSave({design: id}, `이 채널 썸네일을 '${name}'으로 정했어요. 다음 영상부터 그렇게 만들어요`)),
    h('div', {class: 'row'},
      h('button', {type: 'button', class: 'btn sm', disabled: !!busy || !v.has_key, title: v.has_key ? '' : '제미니 키가 있어야 그려요',
        onclick: () => act(() => POST('/api/thumbstyle/samples'), '이 채널 주제로 견본 6장을 그리는 중이에요(1~2분)')},
        busy ? '그리는 중…' : (v.samples && v.samples.at ? '이 채널 주제로 견본 다시 그리기' : '이 채널 주제로 견본 그리기')),
      h('span', {class: 'muted small'}, v.has_key ? '제미니 그림 2장(약 100~300원)으로 6가지 디자인 견본을 만들어요' : '제미니 키를 넣으면 이 채널 주제로 견본을 그려요. 지금은 디자인 그림이에요')),
    h('h3', {class: 'tsh'}, '참고 썸네일 · 이런 느낌이 좋아요'),
    h('p', {class: 'small sub'}, '좋아하는 다른 채널 썸네일을 캡처해서 올리면 Claude가 보고 글자 위치·색·인물·꼬리표 같은 디자인 규칙을 뽑아 이 채널에 맞게 따라 해요(6장까지).'),
    h('div', {class: 'tsrefs'}, refs.map(n => h('span', {class: 'tsref'},
      h('img', {alt: '참고 썸네일', loading: 'lazy', src: `/files/${v.folder}/${n}?b=${encodeURIComponent(S.bundle)}`}),
      h('button', {type: 'button', class: 'x', 'aria-label': '지우기', onclick: () => act(() => POST('/api/thumbstyle/ref/delete', {name: n}).then(d => { S.ts = {...d, bid: S.bundle}; }), '참고 썸네일을 지웠어요')}, '×'))),
      file,
      refs.length < 6 ? h('button', {type: 'button', class: 'btn sm tsadd', onclick: () => file.click()}, '+ 사진 올리기') : null),
    refs.length ? h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn sm pri', disabled: !!busy,
      onclick: () => act(() => POST('/api/thumbstyle/analyze'), '참고 썸네일을 보고 규칙을 뽑는 중이에요')}, busy ? '보는 중…' : '참고 썸네일 보고 규칙 뽑기')) : null,
    v.ref_notes ? h('div', {class: 'pre small'}, '참고 썸네일에서 뽑은 디자인: ' + v.ref_notes) : null,
    h('h3', {class: 'tsh'}, '이 채널 썸네일 규칙'),
    h('p', {class: 'small sub'}, "썸네일을 만들 때 꼭 지킬 것이에요. 영상마다 '썸네일 고쳐 줘(예: 글자 더 크게)' 하신 말 가운데 앞으로도 지킬 것은 여기에 저절로 더해져요."),
    rules,
    h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn sm', onclick: () => tsSave({rules: rules.value}, '썸네일 규칙을 저장했어요')}, '규칙 저장'),
      (v.asks || []).length ? h('span', {class: 'muted small'}, '최근 고쳐 달라고 한 말: ' + v.asks.slice(-3).join(' · ')) : null));
}

function tsPut(file) {
  return new Promise((ok, no) => {
    const x = new XMLHttpRequest();
    x.open('PUT', `/api/thumbstyle/ref?name=${encodeURIComponent(file.name || 'ref.jpg')}`);
    x.setRequestHeader('X-Studio', '1'); x.setRequestHeader('X-Bundle', S.bundle);
    x.onload = () => { let d = null; try { d = JSON.parse(x.responseText); } catch (e) { d = null; }
      if (x.status >= 200 && x.status < 300 && d) ok(d); else no(new Error((d && d.error) || `올리지 못했어요(${x.status})`)); };
    x.onerror = () => no(new Error('사진을 올리다가 끊겼어요. 다시 올려 주세요.'));
    x.send(file);
  });
}
