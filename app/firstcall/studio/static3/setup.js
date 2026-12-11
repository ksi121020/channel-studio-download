/* 채널 스튜디오 배포판 · 처음 설정(2026-12-11 대표님: "프로그램이 첫 실행 때 화면 순서대로 따라 하게 안내")
   ① Claude 키 → ② 제미니 키 → ③ 일레븐랩스 키 → ④ 유튜브(내 구글 프로젝트) → ⑤ 인스타·페북(내 메타 앱) → ⑥ 첫 채널.
   키는 쓰는 사람이 직접 넣는다(쓴 만큼 각자 계정에서 요금이 나간다). 넣은 키는 이 PC 의 .env 에만 남고 화면에 다시 나오지 않는다. */
'use strict';
S.su = {step: '', busy: '', file: null, tpl: '', kind: ''};
const SU_STEPS = [
  ['claude', 'Claude 키', '꼭 필요해요'], ['gemini', '제미니 키', '그림'], ['elevenlabs', '일레븐랩스 키', '목소리'],
  ['youtube', '유튜브 연결', '내 구글 프로젝트'], ['meta', '인스타·페북 연결', '내 메타 앱'], ['channel', '첫 채널', '이름·종류']];
const SU_SKIP = new Set(['gemini', 'elevenlabs', 'meta']);
const META_PERMS = 'instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement, business_management, pages_manage_posts';

async function loadSetup() {
  try { S.setup = await GET('/api/setup'); } catch (e) { S.setup = S.setup || null; }
  paint();
}
function suNext(st) {                  // 아직 안 끝낸 첫 단계(건너뛴 단계는 끝낸 것으로)
  const sk = new Set(st.skipped || []);
  const left = SU_STEPS.find(([k]) => !st.steps[k] && !sk.has(k));
  return left ? left[0] : 'done';
}
function suLink(href, text) { return h('a', {href, target: '_blank', rel: 'noopener'}, text || href); }
function suKeyBox(which, ph, label) {
  const inp = h('input', {class: 'in', type: 'password', autocomplete: 'off', placeholder: ph, 'aria-label': label, style: 'flex:1;min-width:220px'});
  const save = () => {
    const v = inp.value.trim();
    if (!v) return toast('키를 붙여 넣어 주세요.', 'bad');
    S.su.busy = which; paint();
    act(() => POST('/api/setup/key', {which, key: v}).then(d => { S.setup = d; inp.value = ''; S.su.step = ''; }), '키를 확인하고 저장했어요')
      .finally(() => { S.su.busy = ''; paint(); });
  };
  inp.addEventListener('keydown', e => { if (e.key === 'Enter') save(); });
  return h('div', {class: 'row', style: 'gap:8px;flex-wrap:wrap;margin-top:12px'}, inp,
    h('button', {type: 'button', class: 'btn pri', disabled: S.su.busy === which ? '' : null, onclick: save}, S.su.busy === which ? '확인하는 중…' : '확인하고 저장'));
}
function suOl(items) { return h('ol', {class: 'suol'}, items.map(x => h('li', null, x))); }
function suSkip(k) {
  return SU_SKIP.has(k) ? h('button', {type: 'button', class: 'btn ghost', onclick: () => act(() => POST('/api/setup/skip', {step: k}).then(d => { S.setup = d; S.su.step = ''; }), '나중에 하기로 했어요. 연결 센터에서 언제든 할 수 있어요')}, '나중에 할게요') : null;
}

const SU_BODY = {
  claude: st => [
    h('p', null, '회의·조사·대본을 Claude(AI)가 해요. 키는 ', h('b', null, '내 Claude 콘솔 계정'), '에서 만들고, 쓴 만큼 그 계정에서 요금이 나가요.'),
    suOl([[suLink('https://console.anthropic.com/', 'Claude 콘솔'), '에 가입하고 로그인해요.'],
      ['왼쪽 ', h('b', null, 'Billing(결제)'), '에서 카드를 넣고 크레딧을 충전해요(처음엔 5~20달러면 충분해요).'],
      [suLink('https://console.anthropic.com/settings/keys', 'API Keys'), ' → ', h('b', null, 'Create Key'), ' → 이름은 "채널 스튜디오" → 나온 키를 복사해요(sk-ant- 로 시작해요. 이 창을 닫으면 다시 볼 수 없어요).'],
      ['아래 칸에 붙여 넣고 ', h('b', null, '확인하고 저장'), '을 눌러요.']]),
    st.steps.claude ? h('p', {class: 'suok'}, '✓ 연결됐어요. 새 키로 바꾸려면 아래에 다시 넣어요.') : null,
    suKeyBox('claude', 'sk-ant-로 시작하는 키 붙여 넣기', 'Claude 키')],
  gemini: st => [
    h('p', null, '장면 그림과 썸네일을 구글 제미니가 그려요. 키는 내 구글 계정의 AI Studio에서 만들어요.'),
    suOl([[suLink('https://aistudio.google.com/apikey', 'AI Studio 키 화면'), '에 구글 계정으로 로그인해요.'],
      [h('b', null, 'API 키 만들기(Create API key)'), '를 누르고 나온 키를 복사해요.'],
      ['아래 칸에 붙여 넣고 ', h('b', null, '확인하고 저장'), '을 눌러요.'],
      ['그림을 많이 그리면 AI Studio에서 결제를 연결하라고 할 수 있어요. 그때 연결하면 돼요.']]),
    st.steps.gemini ? h('p', {class: 'suok'}, '✓ 연결됐어요.') : null,
    suKeyBox('gemini', 'AI Studio 키 붙여 넣기', '제미니 키'), h('div', {class: 'row', style: 'margin-top:10px'}, suSkip('gemini'))],
  elevenlabs: st => [
    h('p', null, '영상 내레이션을 사람처럼 자연스러운 목소리로 읽어요. 건너뛰면 윈도우 기본 목소리(기계음)로 만들어요.'),
    suOl([[suLink('https://elevenlabs.io/', '일레븐랩스'), '에 가입해요. 영상에 쓰려면 유료 요금제(Starter 이상)를 권해요.'],
      [suLink('https://elevenlabs.io/app/settings/api-keys', 'API 키 화면'), ' → ', h('b', null, 'Create API Key'), ' → 권한은 처음 그대로(모두 켜짐) 두고 만들어요.'],
      ['나온 키를 복사해 아래 칸에 붙여 넣어요. 목소리는 나중에 ', h('b', null, '목소리 고르기'), ' 화면에서 들어 보고 골라요.']]),
    st.steps.elevenlabs ? h('p', {class: 'suok'}, '✓ 연결됐어요.') : null,
    suKeyBox('elevenlabs', '일레븐랩스 키 붙여 넣기', '일레븐랩스 키'), h('div', {class: 'row', style: 'margin-top:10px'}, suSkip('elevenlabs'))],
  youtube: st => {
    const file = h('input', {type: 'file', accept: '.json,application/json', 'aria-label': '구글 OAuth 클라이언트 JSON 파일',
      onchange: async e => {
        const f = e.target.files && e.target.files[0];
        if (!f) return;
        const text = await f.text();
        act(() => POST('/api/setup/google', {text}).then(d => { S.setup = d; }), '연결 파일을 넣었어요. 이제 구글 로그인을 눌러 주세요');
      }});
    const login = () => act(() => POST('/api/connect/youtube', {}, 'main').then(() => { S.su.ytWait = Date.now(); suPoll(); }),
      'PC에 구글 로그인 창을 열었어요. 내 유튜브 채널 계정으로 로그인해 주세요');
    return [
      h('p', null, '유튜브에 올리려면 ', h('b', null, '내 구글 클라우드 프로젝트'), '를 하나 만들어 연결해요. 무료이고 한 번만 하면 돼요(15분쯤).'),
      suOl([[suLink('https://console.cloud.google.com/projectcreate', '새 프로젝트 만들기'), ' → 이름 "channel-studio" → 만들기. 위쪽에서 그 프로젝트가 골라져 있는지 봐요.'],
        [suLink('https://console.cloud.google.com/apis/library/youtube.googleapis.com', 'YouTube Data API v3'), ' → ', h('b', null, '사용'), '. 이어서 ',
          suLink('https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com', 'YouTube Analytics API'), ' → ', h('b', null, '사용'), '.'],
        [suLink('https://console.cloud.google.com/auth/overview', 'Google 인증 플랫폼'), ' → ', h('b', null, '시작하기'), ' → 앱 이름 "채널 스튜디오", 지원 이메일은 내 Gmail → 대상은 ',
          h('b', null, '외부'), ' → 연락처 이메일 → 동의하고 만들기.'],
        [suLink('https://console.cloud.google.com/auth/audience', '대상(Audience)'), ' → ', h('b', null, '앱 게시'), ' → 확인. ',
          h('span', {class: 'muted'}, '(테스트 상태로 두면 구글 로그인이 7일마다 풀려요. \'앱 게시\'가 눌리지 않으면 ',
            suLink('https://console.cloud.google.com/auth/branding', '브랜딩'), '의 앱 이름·지원 이메일·개발자 연락처를 모두 채워 저장한 뒤 다시 눌러요. '
            + '그래도 안 되면 대상의 테스트 사용자에 내 Gmail을 넣고 진행해요. 이때는 7일마다 연결 센터에서 유튜브 \'다시 연결\'을 눌러 로그인해야 해요)')],
        [suLink('https://console.cloud.google.com/auth/clients/create', '클라이언트 만들기'), ' → 애플리케이션 유형 ', h('b', null, '데스크톱 앱'), ' → 만들기 → ', h('b', null, 'JSON 다운로드'), '.'],
        ['아래에서 내려받은 JSON 파일을 골라요.'],
        [h('b', null, '구글 로그인'), '을 누르면 PC에 창이 열려요. 유튜브 채널이 있는 계정을 고르고, "Google에서 확인하지 않은 앱" 화면이 나오면 ',
          h('b', null, '고급 → 채널 스튜디오(으)로 이동'), '을 눌러요(내가 만든 내 앱이라 괜찮아요). 권한은 모두 체크하고 계속해요.']]),
      h('div', {class: 'row', style: 'gap:10px;flex-wrap:wrap;margin-top:12px;align-items:center'},
        h('label', {class: 'btn'}, st.client_secret ? '연결 파일 다시 고르기' : 'JSON 파일 고르기', h('span', {class: 'sr'}, file)),
        st.client_secret ? h('span', {class: 'suok'}, '✓ 연결 파일 있음') : h('span', {class: 'muted small'}, '아직 연결 파일이 없어요'),
        h('button', {type: 'button', class: 'btn pri', disabled: st.client_secret ? null : '', onclick: login}, st.steps.youtube ? '다시 로그인' : '구글 로그인')),
      st.steps.youtube ? h('p', {class: 'suok'}, `✓ 유튜브 연결됨${st.youtube_channel ? ` · 채널: ${st.youtube_channel}` : ''}`)
        : S.su.ytWait ? h('p', {class: 'muted'}, 'PC에 열린 창에서 로그인을 마치면 여기 저절로 바뀌어요…') : null];
  },
  meta: st => {
    const tok = h('input', {class: 'in', type: 'password', autocomplete: 'off', placeholder: '연장한 긴 토큰 붙여 넣기', 'aria-label': '메타 액세스 토큰', style: 'flex:1;min-width:220px'});
    const go = () => {
      const t = tok.value.trim();
      if (!t) return toast('토큰을 붙여 넣어 주세요.', 'bad');
      act(() => POST('/api/connect/instagram', {token: t}, 'main').then(() => { tok.value = ''; S.su.igWait = Date.now(); suPoll(); }), '토큰으로 올릴 수 있는 계정을 찾는 중이에요');
    };
    const ch = S.su.igChoices || [];
    return [
      h('p', null, '인스타그램 릴스와 페이스북 페이지에 올리려면 ', h('b', null, '내 메타 앱'), '에서 토큰을 만들어 넣어요. 나중에 해도 돼요.'),
      suOl([['먼저 인스타 앱에서 계정을 ', h('b', null, '프로페셔널(비즈니스·크리에이터)'), ' 계정으로 바꾸고, 프로필 편집에서 ', h('b', null, '페이스북 페이지'), '와 연결해요.'],
        [suLink('https://developers.facebook.com/', '메타 개발자'), '에 페이스북으로 로그인해 개발자 등록을 해요.'],
        [suLink('https://developers.facebook.com/apps/creation/', '앱 만들기'), ' → 이름 "채널 스튜디오" → 사용 사례에서 ',
          h('b', null, 'Instagram에서 메시지 및 콘텐츠 관리(Manage messaging & content on Instagram)'), '를 고르고, 페이스북 페이지에도 올리려면 ',
          h('b', null, '페이지의 모든 항목 관리(Manage everything on your Page)'), '도 골라 만들어요. 만든 뒤 인스타 사용 사례의 설정은 ',
          h('b', null, 'Facebook 로그인을 통한 API 설정(API setup with Facebook login)'), '을 골라요.'],
        [suLink('https://developers.facebook.com/tools/explorer/', '그래프 API 탐색기'), ' → 오른쪽 Meta 앱에서 방금 만든 앱 → ', h('b', null, '사용자 액세스 토큰'),
          ' → 권한에 ', h('code', null, META_PERMS), ' 를 넣고 ', h('b', null, 'Generate Access Token'), '.'],
        ['로그인 창에서 ', h('b', null, '설정 수정'), '을 눌러 올릴 인스타 계정과 그 페이스북 페이지를 꼭 체크해요(빠지면 계정을 못 찾아요).'],
        [suLink('https://developers.facebook.com/tools/debug/accesstoken/', '액세스 토큰 디버거'), '에 그 토큰을 넣고 ', h('b', null, '디버그'), ' → 맨 아래 ',
          h('b', null, '액세스 토큰 연장'), ' → 새로 나온 긴 토큰(60일쯤 가요)을 복사해요.'],
        ['아래 칸에 붙여 넣고 ', h('b', null, '연결'), '을 눌러요. 토큰이 만료되면 프로그램이 알려 줘요. 그때 같은 방법으로 새 토큰을 만들어 연결 센터에 넣어요.']]),
      h('div', {class: 'row', style: 'gap:8px;flex-wrap:wrap;margin-top:12px'}, tok, h('button', {type: 'button', class: 'btn pri', onclick: go}, '연결')),
      ch.length ? h('div', {class: 'row', style: 'gap:8px;flex-wrap:wrap;margin-top:10px'}, h('span', null, '올릴 계정을 골라요:'),
        ch.map(a => h('button', {type: 'button', class: 'btn', onclick: () => act(() => POST('/api/connect/instagram/choose', {ig_id: a.ig_id}, 'main').then(async () => { S.su.igChoices = []; await loadSetup(); }), '인스타·페북을 연결했어요')}, '@' + a.username))) : null,
      st.steps.meta ? h('p', {class: 'suok'}, '✓ 인스타·페북 연결됨') : S.su.igWait ? h('p', {class: 'muted'}, '계정을 찾는 중이에요…') : null,
      h('div', {class: 'row', style: 'margin-top:10px'}, suSkip('meta'))];
  },
  channel: st => {
    const tpls = st.templates || [];
    if (!S.su.tpl) S.su.tpl = (tpls.find(t => t.id === (st.channel || {}).template) || tpls[0] || {}).id || 'general';
    const name = h('input', {class: 'in', value: st.steps.channel ? (st.channel || {}).name : '', placeholder: '예: 우리동네 맛집, 매일 건강 루틴', maxlength: '20', 'aria-label': '채널 이름', style: 'min-width:240px'});
    const kind = h('input', {class: 'in', value: S.su.kind, placeholder: '어떤 채널인지 적어요(예: 캠핑 채널, 육아 정보 채널)', 'aria-label': '채널 성격', style: 'min-width:320px',
      oninput: e => { S.su.kind = e.target.value; }});
    const make = () => {
      const n = name.value.trim();
      if (!n) return toast('채널 이름을 적어 주세요.', 'bad');
      act(() => POST('/api/setup/channel', {name: n, template: S.su.tpl, kind: S.su.tpl === 'custom' ? S.su.kind.trim() : ''}).then(d => { S.setup = d; }), `'${n}' 채널로 정했어요`);
    };
    return [
      h('p', null, '첫 채널의 이름과 종류를 정해요. 종류에 따라 Claude가 쓰는 대본 규칙과 조사 방향이 달라져요. 채널은 나중에 더 만들 수 있어요.'),
      h('div', {class: 'sutpl'}, tpls.map(t => h('button', {type: 'button', class: 'sutc' + (S.su.tpl === t.id ? ' on' : ''), onclick: () => { S.su.tpl = t.id; paint(); }},
        h('b', null, t.name), h('span', {class: 'small muted'}, t.blurb)))),
      S.su.tpl === 'custom' ? h('div', {style: 'margin-top:10px'}, kind) : null,
      h('div', {class: 'row', style: 'gap:8px;flex-wrap:wrap;margin-top:12px'}, name, h('button', {type: 'button', class: 'btn pri', onclick: make}, st.steps.channel ? '다시 정하기' : '이 채널로 정하기')),
      st.steps.channel ? h('p', {class: 'suok'}, `✓ 첫 채널: ${(st.channel || {}).name} (${(st.channel || {}).template_name})`) : null,
      st.steps.channel ? suThumb() : null];
  },
};

/* 0.7.1: 첫 채널 썸네일 디자인(고르지 않아도 돼요 · 나중에 연결 센터에서 바꾸고 견본·참고 썸네일도 넣어요) */
function suThumb() {
  tsLoad(false, 'main');
  const v = S.ts && S.ts.bid === 'main' ? S.ts : null;
  return h('div', {class: 'suthumb'},
    h('h3', null, '썸네일 디자인(골라 두면 좋아요)'),
    h('p', {class: 'small muted'}, '영상마다 썸네일 후보 3장을 만들어요: 2장은 고른 디자인으로, 1장은 다른 디자인으로요. 고르신 것과 고쳐 달라고 하신 말을 배워서 이 채널에 맞춰 가요. 안 고르면 가운데 큰 글자형으로 만들어요.'),
    !v ? h('p', {class: 'muted small'}, '불러오는 중이에요…') : v.error ? h('p', {class: 'small', style: 'color:var(--red2)'}, v.error)
      : tsPicker(v, (id, name) => tsSave({design: id}, `썸네일을 '${name}'으로 만들게요`, 'main')));
}

let suTimer = 0;
function suPoll() {                    // 구글 로그인·메타 토큰 확인이 끝날 때까지 몇 초마다 다시 본다(최대 3분)
  clearTimeout(suTimer);
  const started = Math.max(S.su.ytWait || 0, S.su.igWait || 0);
  if (!started || Date.now() - started > 180000) { S.su.ytWait = 0; S.su.igWait = 0; return; }
  suTimer = setTimeout(async () => {
    await loadSetup();
    if (S.su.igWait) {
      try { S.su.igChoices = ((await GET('/api/connect/instagram/choices', 'main')).accounts) || []; } catch (e) { /* */ }
    }
    const st = S.setup || {steps: {}};
    if (S.su.ytWait && st.steps.youtube) { S.su.ytWait = 0; toast('유튜브를 연결했어요', 'ok'); }
    if (S.su.igWait && (st.steps.meta || (S.su.igChoices || []).length)) { S.su.igWait = 0; }
    paint(); suPoll();
  }, 3000);
}

MOUNT.setup = () => {
  R.su = h('div', {class: 'su'});
  add(R.page, R.su);
  loadSetup();
};
PAINT.setup = () => {
  const f = document.activeElement;            // 칸에 붙여 넣는 중에는 다시 그리지 않는다
  if (f && R.page.contains(f) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(f.tagName) && f.type !== 'file') return;
  const st = S.setup;
  if (!st) { clear(R.su, h('div', {class: 'empty'}, '처음 설정을 불러오는 중이에요…')); return; }
  const next = suNext(st);
  const cur = S.su.step || (next === 'done' ? 'channel' : next);
  const sk = new Set(st.skipped || []);
  const sig = JSON.stringify([st, cur, S.su.busy, S.su.tpl, S.su.ytWait ? 1 : 0, S.su.igWait ? 1 : 0, (S.su.igChoices || []).map(a => a.ig_id),
    cur === 'channel' ? tsSig(S.ts) : 0]);
  once(R.su, sig, () => [
    h('div', {class: 'suhd'}, h('h1', null, '처음 설정'), h('span', {class: 'muted'}, `채널 스튜디오 ${st.version || ''} · 화면 순서대로 따라 하면 돼요`)),
    h('div', {class: 'subox'},
      h('ol', {class: 'sulist'}, SU_STEPS.map(([k, name, sub], i) => h('li', null, h('button', {type: 'button', 'aria-current': String(k === cur),
        class: (st.steps[k] ? 'ok' : sk.has(k) ? 'skip' : '') + (k === cur ? ' on' : ''), onclick: () => { S.su.step = k; paint(); }},
        h('span', {class: 'n'}, st.steps[k] ? '✓' : String(i + 1)), h('span', null, h('b', null, name), h('small', null, sk.has(k) && !st.steps[k] ? '나중에' : sub)))))),
      h('section', {class: 'sumain', 'aria-live': 'polite'}, h('h2', null, (SU_STEPS.find(x => x[0] === cur) || [])[1] || ''), SU_BODY[cur](st))),
    h('div', {class: 'sufoot'},
      h('span', {class: 'muted small'}, '넣은 키와 채널 자료는 이 PC 안에 저장돼요. 처음 설정은 나중에 위쪽 보기 메뉴의 \'처음 설정 다시 보기\'에서 다시 볼 수 있어요.'),
      h('button', {type: 'button', class: 'btn pri', disabled: st.steps.claude && st.steps.channel ? null : '',
        title: st.steps.claude && st.steps.channel ? '' : 'Claude 키와 첫 채널은 꼭 정해야 해요',
        onclick: () => act(() => POST('/api/setup/done').then(async d => { S.setup = d; await poll(); go('meet'); }), '준비가 끝났어요. 회의방에서 Claude와 첫 영상을 정해 보세요')},
        next === 'done' ? '시작하기' : '여기까지 하고 시작하기'))]);
};
