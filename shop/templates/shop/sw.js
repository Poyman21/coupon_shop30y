/* Shop App service worker: keeps the app usable when the network drops.
   - static files (CSS, JS, QR reader, fonts): cache first
   - app pages (home / scan / history of a shop or water point): network first, last good copy if offline
   - API calls and POSTs: never touched -- the scan page keeps its own offline queue
   version {{ version }} */
const V = "{{ version }}", STATIC = "shopapp-static-" + V, PAGES = "shopapp-pages";
const PRE = {{ precache|safe }};
const APP_PAGE = /^\/(shop|water-point)\/(scan\/|history\/)?$/;
const JOIN = /^\/(shop|water-point)\/join\/?$/;
const TIMEOUT_MS = 4000;  // Wi-Fi up but server unreachable: don't hang, use the saved page

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(STATIC).then((c) => c.addAll(PRE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(
    keys.filter((k) => k.startsWith("shopapp-static-") && k !== STATIC).map((k) => caches.delete(k))
  )).then(() => self.clients.claim()));
});

function offlinePage() {
  return new Response(
    '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<title>ออฟไลน์</title><body style="font-family:sans-serif;padding:24px;line-height:1.6">' +
    "<h2>ยังไม่มีสัญญาณ</h2><p>หน้านี้ยังไม่เคยเปิดบนเครื่องนี้ จึงเปิดแบบออฟไลน์ไม่ได้</p>" +
    "<p>ต่อเน็ตแล้วเปิดแอปร้านหนึ่งครั้ง หลังจากนั้นแอปจะเปิดได้แม้เน็ตหลุด</p>" +
    '<p><button onclick="location.reload()" style="font-size:1.1rem;padding:10px 18px">ลองใหม่</button></p></body>',
    { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } });
}

function withTimeout(p, ms) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("timeout")), ms);
    p.then((r) => { clearTimeout(t); resolve(r); }, (e) => { clearTimeout(t); reject(e); });
  });
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.startsWith("/static/")) {
    e.respondWith(caches.match(req, { ignoreSearch: true }).then((hit) => hit || fetch(req).then((res) => {
      if (res.ok) { const copy = res.clone(); caches.open(STATIC).then((c) => c.put(url.pathname, copy)); }
      return res;
    })));
    return;
  }

  if (req.mode === "navigate" && JOIN.test(url.pathname)) {
    // left the shop / code changed: forget the saved pages of the old shop
    e.waitUntil(caches.delete(PAGES));
    return;
  }

  if (req.mode === "navigate" && APP_PAGE.test(url.pathname)) {
    e.respondWith(withTimeout(fetch(req), TIMEOUT_MS).then((res) => {
      if (res.ok && !res.redirected) {
        const copy = res.clone();
        caches.open(PAGES).then((c) => c.put(url.pathname, copy));
      } else if (res.redirected) {
        caches.delete(PAGES);  // sent to the join page: this phone is no longer in the shop
      }
      return res;
    }).catch(() => caches.open(PAGES).then((c) => c.match(url.pathname)).then((hit) => hit || offlinePage())));
  }
});
