// Keeps a copy of every recipe on the phone. Pages always come from the Pi when it answers; the copies are the fallback.
const CACHE = 'reel-recipes', WAIT = 5000;

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== location.origin) return;
  if (e.request.mode === 'navigate') {
    e.respondWith(e.request.method === 'GET' ? page(e, url.pathname) : fetch(e.request).catch(() => unreachable(
      'That needs a connection to your Home Assistant, so nothing was changed.')));
  } else if (url.pathname.startsWith('/thumb/')) {
    e.respondWith(fetch(e.request).catch(async () => (await saved(url.pathname)) || Response.error()));
  }
});

const saved = async (path) => (await caches.open(CACHE)).match(path);

async function page(e, path) {
  const copy = await saved(path);
  const live = fetch(e.request).then((r) => {
    if (r.status >= 502 && r.status <= 504) throw new Error('The Pi is not answering');
    return r;
  });
  live.catch(() => {});
  try {
    // On a weak signal a saved copy after a few seconds beats a blank screen
    const r = await (copy ? Promise.race([live, new Promise((_, no) => setTimeout(no, WAIT))]) : live);
    if (path !== '/login') e.waitUntil(sync());
    return r;
  } catch (err) {
    if (!copy) return unreachable('This page isn\'t saved on your phone.');
    const html = (await copy.text()).replace('<main>', '<main><p class=msg role=status>You\'re offline. This is the copy saved on your phone.</p>');
    return new Response(html, { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
  }
}

function unreachable(why) {
  return new Response(`<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Offline</title><style>:root{color-scheme:light dark}body{font:17px/1.5 system-ui;margin:0;padding:calc(48px + env(safe-area-inset-top)) 24px}
a{display:inline-block;padding:12px 18px;border-radius:12px;background:#ff7a1a;color:#221a14;font-weight:600;text-decoration:none}</style>
<h1>Can't reach Reel Recipes</h1><p>${why}</p><p><a href="/">Back to recipes</a></p></html>`,
  { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8' } });
}

let syncing = null;
const sync = () => syncing ??= copyChanges().catch(() => {}).finally(() => { syncing = null; });

async function copyChanges() {
  const r = await fetch('/offline.json');
  if (r.status === 401) return caches.delete(CACHE);  // signed out, or the password changed
  if (!r.ok) return;
  const want = await r.json(), cache = await caches.open(CACHE);
  const old = await cache.match('/offline.json'), have = old ? await old.json() : {}, now = {};
  for (const [path, version] of Object.entries(want)) {
    if (have[path] === version) { now[path] = version; continue; }
    const copy = await fetch(path, { headers: { 'X-Offline-Copy': '1' } });
    if (!copy.ok || copy.redirected) continue;
    await cache.put(path, copy);
    now[path] = version;
  }
  for (const path of Object.keys(have)) if (!(path in want)) await cache.delete(path);
  await cache.put('/offline.json', new Response(JSON.stringify(now)));
}
