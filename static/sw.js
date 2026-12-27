'use strict';
const SHELL_CACHE = 'bt-shell-v21';
const DATA_CACHE = 'bt-data';
const SHELL = ['/', '/app.css', '/app.js', '/manifest.json', '/icon-192.png', '/icon-512.png', '/glove.webp', '/hero-today.webp', '/hero-card.webp', '/hero-ledger.webp', '/cinzel.woff2', '/cormorant.woff2', '/t-top.webp', '/t-model.webp', '/t-head.webp', '/t-tile.webp', '/t-nav.webp'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(SHELL_CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

// Stale-while-revalidate for the shell and the cards.
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  const isData = url.pathname === '/cards' || url.pathname.startsWith('/cards/');
  if (!isData && !SHELL.includes(url.pathname)) return;
  const opened = caches.open(isData ? DATA_CACHE : SHELL_CACHE);
  const cached = opened.then(c => c.match(e.request, {ignoreVary: true}));
  const fresh = opened.then(async cache => {
    const res = await fetch(e.request);
    if (res.ok) await cache.put(e.request, res.clone());
    else if (res.status === 401) await caches.delete(DATA_CACHE);
    return res;
  });
  e.respondWith(cached.then(hit => hit || fresh));
  e.waitUntil(fresh.catch(() => {}));
});
