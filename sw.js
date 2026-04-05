/* ============================================================
   VidSense — sw.js  (Service Worker for PWA)
   Caches static assets so the app shell loads offline
   ============================================================ */

const CACHE_NAME = 'vidsense-v29';
const STATIC_ASSETS = [
  '/',
  '/static/styles.css',
  '/static/app.js',
  '/static/manifest.json',
  'https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,400;0,700;1,400&family=Lato:wght@300;400;700&display=swap'
];

/* Install — cache static assets */
self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(STATIC_ASSETS))
  );
  self.skipWaiting();
});

/* Activate — remove old caches */
self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

/* Fetch — serve from cache first, fall back to network */
self.addEventListener('fetch', event => {
  /* Never cache API calls or the main page */
  const u = event.request.url;
  if (u.includes('/analyze') || u.includes('/health') ||
      u.endsWith(':8001/') || u.endsWith(':8001') ||
      u.includes('anthropic.com') || u.includes('googleapis.com')) {
    return;
  }

  event.respondWith(
    caches.match(event.request).then(cached => {
      return cached || fetch(event.request).then(response => {
        /* Cache new static assets */
        if (response && response.status === 200 && response.type === 'basic') {
          const copy = response.clone();
          caches.open(CACHE_NAME).then(c => c.put(event.request, copy));
        }
        return response;
      });
    })
  );
});
