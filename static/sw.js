'use strict';
const SHELL_CACHE = 'bt-shell-v104';
const DATA_CACHE = 'bt-data';
const SHELL = ['/', '/app.css', '/app.js', '/manifest.json', '/icon-192.png', '/icon-512.png', '/glove.webp','/inter.woff2','/cormorant.woff2','/cinzel.woff2','/condensed.woff2','/t-hero.webp','/t-card.webp','/t-horse.webp','/t-hound.webp','/t-mark.webp','/t-side-l.webp','/t-side-r.webp','/plate.webp','/hero-harness.webp','/head-horse.webp','/head-greyhound.webp', '/hero-horse.webp','/hero-greyhound.webp','/hero-card.webp', '/hero-ledger.webp','/hero-arena.webp'];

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

// The page, code and styles come from the server so an update shows at once.
async function newestFirst(request) {
  const cache = await caches.open(SHELL_CACHE);
  const hit = await cache.match(request, {ignoreVary: true});
  const fresh = fetch(request).then(async res => {
    if (res.ok) await cache.put(request, res.clone());
    return res;
  });
  if (!hit) return fresh;
  const late = new Promise(done => setTimeout(() => done(hit), 4000));
  return Promise.race([fresh.catch(() => hit), late]);
}

// Stale-while-revalidate for the artwork.
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  const isData = url.pathname === '/cards' || url.pathname.startsWith('/cards/');
  if (!isData && !SHELL.includes(url.pathname)) return;
  if (isData) return e.respondWith(cardsFirstFromNetwork(e.request));
  if (['/', '/app.js', '/app.css'].includes(url.pathname)) return e.respondWith(newestFirst(e.request));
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
