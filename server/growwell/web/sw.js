// Keeps the app itself on the device. Lessons live in IndexedDB, not here.
const CACHE = 'growwell-d8f7f6f9047e'
const FILES = ["/assets/PdfPage-DSqUHbTT.js","/assets/atkinson-hyperlegible-next-extra-wght-normal-B7--D2re.woff2","/assets/atkinson-hyperlegible-next-latin-wght-normal-C_xdwKcO.woff2","/assets/baloo-2-devanagari-wght-normal-uUtaqOn1.woff2","/assets/baloo-2-extra-wght-normal-Ddok7sTR.woff2","/assets/baloo-2-latin-wght-normal-BLAU-FGs.woff2","/assets/baloo-2-vietnamese-wght-normal-DrJaXoM1.woff2","/assets/index-D7oGXxwO.css","/assets/index-DZojTf-D.js","/assets/pdf.worker.min-B5Yc7dP4.mjs","/icon-192.png","/icon-512.png","/icon.svg","/","/manifest.webmanifest"]

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(FILES.map((f) => new Request(f, { cache: 'reload' })))))
})
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()))
})
// The page asks for this when the student taps "Update".
self.addEventListener('message', (e) => { if (e.data === 'update') self.skipWaiting() })
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url)
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname.startsWith('/api/') || url.pathname.endsWith('.crt')) return
  const key = e.request.mode === 'navigate' ? '/' : e.request
  e.respondWith(caches.open(CACHE).then((c) => c.match(key)).then((hit) => hit || fetch(e.request)))
})
