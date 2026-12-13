/* 채널 스튜디오 0.5.2 · 홈 화면에 앱처럼 설치되게 하는 작은 서비스 워커.
   화면 파일만 잠깐 저장해 두고, 일 데이터(/api)는 언제나 PC에서 새로 받아요. */
const CACHE = 'studio-0.7.6';
const SHELL = ['/', '/s3/app.css', '/s3/app.js', '/s3/vids.js', '/s3/live.js', '/s3/chat.js', '/s3/pick.js', '/s3/meet.js', '/s3/conn.js', '/s3/work.js', '/s3/edit.js', '/s3/stage.js', '/s3/upload.js', '/s3/thumb.js', '/s3/setup.js', '/s3/icon-192.png', '/s3/icon-512.png'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).catch(() => null).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.pathname.startsWith('/api/') || u.pathname.startsWith('/files/')) return;
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok && SHELL.includes(u.pathname)) { const cp = r.clone(); caches.open(CACHE).then(c => c.put(e.request, cp)); }
    return r;
  }).catch(() => caches.match(e.request).then(r => r || new Response('PC 스튜디오에 닿지 않아요. PC가 켜져 있는지 봐 주세요.',
    {status: 503, headers: {'Content-Type': 'text/plain; charset=utf-8'}}))));
});
