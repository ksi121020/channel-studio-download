/* 채널 스튜디오 0.6.3 · 대화 칸 공통(회의방·편집실)
   - 사진·영상 붙이기(📎): 고르는 즉시 PC로 올리고, 보낼 말에 같이 붙인다
   - 붙인 파일 보기(사진은 작게, 누르면 크게 · 영상은 재생)
   - 영상 고치기 대화(편집실): 자막·말·화면·목소리·빠르기·썸네일·사진 넣기를 대화 하나로. 예전 '말로 고치기'·'목소리 다시
     만들기'·썸네일 말로 고치기를 여기로 모았다(2026-12-07 대표님: "중복이잖아, 하나로 통일"). */
'use strict';

const CHAT_ACCEPT = 'image/jpeg,image/png,image/webp,video/mp4,video/quicktime,video/webm,.jpg,.jpeg,.png,.webp,.mp4,.mov,.m4v,.webm';

function uploadChatFile(ref, file, bid, onProgress) {
  return new Promise((ok, no) => {
    const x = new XMLHttpRequest();
    x.open('PUT', `/api/chat/${ref}/file?name=${encodeURIComponent(file.name || 'photo.jpg')}`);
    x.setRequestHeader('X-Studio', '1'); x.setRequestHeader('X-Bundle', bid || S.bundle);
    x.upload.onprogress = e => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
    x.onload = () => {
      let d = null; try { d = JSON.parse(x.responseText); } catch (e) { d = null; }
      if (x.status >= 200 && x.status < 300 && d && d.file) ok(d); else no(new Error((d && d.error) || `붙이지 못했어요(${x.status})`));
    };
    x.onerror = () => no(new Error('파일을 올리다가 끊겼어요. 다시 붙여 주세요.'));
    x.send(file);
  });
}

/* 붙일 파일 모음: {ref, bid, files: [{name, file?, kind?, frames?, seconds?, p, err}]}
   ref 가 아직 없으면(회의가 없을 때) getRef() 로 먼저 만든다 */
function attachBox(getRef, getBid, onChange) {
  const box = {items: [], el: h('div', {class: 'catt hide'}), busy: () => box.items.some(x => !x.file && !x.err)};
  box.input = h('input', {type: 'file', accept: CHAT_ACCEPT, multiple: true, class: 'hide', 'aria-hidden': 'true'});
  box.input.addEventListener('change', async () => {
    const list = [...(box.input.files || [])].slice(0, 8);
    box.input.value = '';
    if (!list.length) return;
    let ref = '';
    try { ref = await getRef(); } catch (e) { toast(e.message || String(e), 'bad'); return; }
    if (!ref) return;
    for (const f of list) {
      const it = {name: f.name, p: 0, err: '', local: /^image\//.test(f.type) ? URL.createObjectURL(f) : ''};
      box.items.push(it); draw();
      uploadChatFile(ref, f, getBid(), p => { it.p = p; draw(); })
        .then(d => { Object.assign(it, d); draw(); })
        .catch(e => { it.err = e.message; toast(`${f.name}: ${e.message}`, 'bad'); draw(); });
    }
  });
  box.button = h('button', {type: 'button', class: 'btn att', title: '사진·영상 붙이기', 'aria-label': '사진·영상 붙이기',
    onclick: () => box.input.click()}, '📎');
  box.take = () => { const out = box.items.filter(x => x.file).map(x => ({file: x.file, kind: x.kind, name: x.name, frames: x.frames, seconds: x.seconds})); box.items = []; draw(); return out; };
  box.restore = files => { box.items = files.map(f => ({...f, p: 1})); draw(); };
  function draw() {
    box.el.classList.toggle('hide', !box.items.length);
    clear(box.el, box.items.map((it, i) => h('span', {class: 'chip' + (it.err ? ' bad' : it.file ? ' ok' : '')},
      it.local ? h('img', {alt: '', src: it.local}) : h('span', {class: 'ic', 'aria-hidden': 'true'}, it.kind === 'video' || /\.(mp4|mov|m4v|webm)$/i.test(it.name) ? '🎬' : '🖼'),
      h('span', {class: 'nm'}, it.name.length > 18 ? it.name.slice(0, 16) + '…' : it.name),
      it.err ? h('span', {class: 'st'}, '실패') : it.file ? null : h('span', {class: 'st'}, pct(it.p)),
      h('button', {type: 'button', class: 'x', 'aria-label': '빼기', onclick: () => { box.items.splice(i, 1); draw(); }}, '×'))));
    if (onChange) onChange();
  }
  return box;
}

/* 말풍선 안 붙인 파일 */
function chatFiles(ref, bid, files) {
  if (!(files || []).length) return null;
  return h('div', {class: 'cfiles'}, files.map(f => {
    const src = fileOf(bid, ref, f.file);
    if (f.kind === 'video') return h('video', {class: 'cvid', controls: true, preload: 'metadata', playsinline: true, src});
    return h('a', {href: src, target: '_blank', rel: 'noopener', title: f.name || ''}, h('img', {alt: f.name || '붙인 사진', loading: 'lazy', src}));
  }));
}

/* ---------------------------------------------------------------- 편집실: 영상 고치기 대화(하나로) */
const FIX = {box: null, pid: '', sig: ''};
function fixChat(host, p, bid) {
  if (FIX.pid !== p.id || !host.firstChild) {
    FIX.pid = p.id;
    FIX.list = h('div', {class: 'fxlist', 'aria-live': 'polite'});
    FIX.text = h('textarea', {rows: '2', 'aria-label': '이 영상 고치기',
      placeholder: '이 영상을 어떻게 고칠지 말씀하세요 · 예: 목소리 더 젊게, 음악 신나는 걸로, 음악 작게, 3번 장면 빼줘, 2번이랑 3번 순서 바꿔, 자막 크게, 이 사진 5번 장면에 넣어줘 (Enter 보내기)'});
    FIX.box = attachBox(async () => p.id, () => bid, () => {});
    FIX.send = h('button', {type: 'button', class: 'send', 'aria-label': '보내기', onclick: () => fixSend(p, bid)}, '↑');
    FIX.text.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); fixSend(p, bid); } });
    FIX.sig = '';
    clear(host, h('div', {class: 'fxhd'}, h('b', null, '이 영상 고치기'),
        h('span', {class: 'muted small'}, '자막·장면 빼기·순서·화면·목소리·배경음악·소리 크기·자막 모양·빠르기·썸네일·사진 넣기를 여기에 말씀하세요. 고를 게 있으면 후보를 들려 드려요. 회의방에서 말씀하셔도 돼요.')),
      FIX.list, FIX.box.el, h('div', {class: 'cin'}, FIX.box.input, FIX.box.button, FIX.text, FIX.send));
  }
  const chat = p.chat || [];
  const busy = !!p.chat_busy;
  const sig = JSON.stringify([p.id, chat.length, busy, chat.length ? chat[chat.length - 1].at : '']);
  if (FIX.sig !== sig) {
    FIX.sig = sig;
    const atBottom = FIX.list.scrollHeight - FIX.list.scrollTop - FIX.list.clientHeight < 60;
    clear(FIX.list, chat.length ? chat.map(m => h('div', {class: 'mbub ' + (m.role === 'user' ? 'me' : m.role === 'assistant' ? 'ai' : 'sys')},
        m.from && m.from !== '편집실' ? h('span', {class: 'from'}, m.from) : null,
        h('div', {html: rich(m.text || '')}), chatFiles(p.id, bid, m.files), pickButtons(m, bid)))
      : h('div', {class: 'mbub sys'}, '여기에 말씀하시면 이 영상만 고쳐요. 고친 장면만 다시 만들고, 말이 바뀌면 목소리도 대본 전체를 이어서 다시 읽어요.'),
      busy ? h('div', {class: 'mbub sys'}, '말씀하신 걸 고치는 중이에요…') : null);
    if (atBottom || chat.length < 3) FIX.list.scrollTop = FIX.list.scrollHeight;
    autoPick(bid, chat);                 // 0.7.3: 후보가 다 만들어지면 고르기 화면으로 바로
  }
  FIX.send.disabled = busy;
}
async function fixSend(p, bid) {
  const text = FIX.text.value.trim();
  if (FIX.box.busy()) return toast('파일을 올리는 중이에요. 다 올라가면 보내 주세요.', 'bad');
  const files = FIX.box.take();
  if (!text && !files.length) return toast('어떻게 고칠지 적어 주세요.', 'bad');
  FIX.text.value = '';
  const r = await act(() => POST(`/api/projects/${p.id}/fix`, {text, files, scene: S.card && S.card.scene !== undefined ? S.card.scene : null}, bid)
    .then(d => { if (d && d.id && S.card && S.card.id === d.id) S.card.data = d; return d; }), '말씀하신 대로 고치는 중이에요');
  if (!r) { FIX.text.value = text; FIX.box.restore(files); }
}
