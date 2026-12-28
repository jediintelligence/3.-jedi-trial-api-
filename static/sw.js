'use strict';
const SHELL_CACHE = 'bt-shell-v35';
const DATA_CACHE = 'bt-data';
const SHELL = ['/', '/app.css', '/app.js', '/manifest.json', '/icon-192.png', '/icon-512.png', '/glove.webp','/inter.woff2','/d-top.webp','/d-panels.webp','/d-divider.webp','/d-tile-horse.webp','/d-tile-hound.webp','/d-nav.webp','/hero-harness.webp','/head-horse.webp','/head-greyhound.webp', '/hero-horse.webp','/hero-greyhound.webp','/hero-boxing.png', '/hero-card.webp', '/hero-ledger.webp'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(SHELL_CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

// Cards: network first, saved copy only when the network fails.
async function cardsFirstFromNetwork(request) {
  const cache = await caches.open(DATA_CACHE);
  let res;
  try {
    res = await fetch(request);
  } catch (err) {
    const hit = await cache.match(request, {ignoreVary: true});
    if (hit) return hit;
    throw err;
  }
  if (res.ok) await cache.put(request, res.clone()).catch(() => {});
  else if (res.status === 401) await caches.delete(DATA_CACHE);
  return res;
}

// Stale-while-revalidate for the shell.
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  const isData = url.pathname === '/cards' || url.pathname.startsWith('/cards/');
  if (!isData && !SHELL.includes(url.pathname)) return;
  if (isData) return e.respondWith(cardsFirstFromNetwork(e.request));
  const opened = caches.open(SHELL_CACHE);
  const cached = opened.then(c => c.match(e.request, {ignoreVary: true}));
  const fresh = opened.then(async cache => {
    const res = await fetch(e.request);
    if (res.ok) await cache.put(e.request, res.clone());
    return res;
  });
  e.respondWith(cached.then(hit => hit || fresh));
  e.waitUntil(fresh.catch(() => {}));
});
