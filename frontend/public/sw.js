// OpenRun service worker: push notifications and a small offline copy.
// The network always goes first for pages and data, so an old copy never hides a new build or new
// data: copies are only used without a connection (or when it takes too long). Files under
// /assets/ have a hash in their name and never change, so those come from the copy.
const SHELL = 'openrun-shell-v1' // page + hashed files
const DATA = 'openrun-data-v1' // last answers of the read-only calls Today and Plan need
const MAX_ASSETS = 80
const TIMEOUT = 6000
const OFFLINE_API = /^\/api\/(auth|plan|races|readiness|wellness|weather|activities|weekly-review|replan|onboarding|routines|network)$/

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k !== SHELL && k !== DATA) await caches.delete(k)
    await self.clients.claim()
  })())
})

async function asset(req) {
  const c = await caches.open(SHELL)
  const hit = await c.match(req)
  if (hit) return hit
  const r = await fetch(req)
  if (r.ok) {
    await c.put(req, r.clone())
    const keys = (await c.keys()).filter((k) => k.url.includes('/assets/'))
    for (const k of keys.slice(0, Math.max(0, keys.length - MAX_ASSETS))) await c.delete(k) // oldest first
  }
  return r
}

/** Network first; the saved copy only when there is no answer. `key` is where the copy lives. */
async function networkFirst(req, cache, key) {
  const c = await caches.open(cache)
  const net = fetch(req).then(async (r) => {
    if (r.ok) await c.put(key, r.clone())
    else if (r.status === 401) await caches.delete(DATA)
    return r
  })
  const saved = async () => {
    const hit = await c.match(key)
    if (!hit) return null
    const h = new Headers(hit.headers)
    h.set('X-OpenRun-Offline', '1')
    return new Response(hit.body, { status: hit.status, headers: h })
  }
  const late = new Promise((ok) => setTimeout(() => ok(null), TIMEOUT))
  try {
    const r = await Promise.race([net, late])
    if (r) return r
  } catch {
    const hit = await saved()
    if (hit) return hit
    throw new TypeError('offline')
  }
  net.catch(() => {}) // too slow: answer with the copy, the network one is saved when it arrives
  return (await saved()) ?? net
}

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url)
  if (url.origin !== self.location.origin) return
  if (/^\/(privacy|terms)$/.test(url.pathname)) return // server pages: never the saved app page
  if (e.request.method !== 'GET') {
    // signing in or out: the saved data belongs to the previous account
    if (/^\/api\/(auth|account\/delete)/.test(url.pathname)) e.waitUntil(caches.delete(DATA))
    return
  }
  if (url.pathname.startsWith('/assets/')) e.respondWith(asset(e.request))
  else if (e.request.mode === 'navigate') e.respondWith(networkFirst(e.request, SHELL, '/'))
  else if (OFFLINE_API.test(url.pathname)) e.respondWith(networkFirst(e.request, DATA, url.pathname + url.search))
})

self.addEventListener('push', (e) => {
  let d = {}
  try { d = e.data ? e.data.json() : {} } catch { d = { body: e.data && e.data.text() } }
  e.waitUntil(self.registration.showNotification(d.title || 'OpenRun', {
    body: d.body || '', tag: d.tag || undefined, renotify: !!d.tag, icon: '/icon-192.png', badge: '/icon-192.png',
    data: { url: d.url || '/' },
  }))
})

self.addEventListener('notificationclick', (e) => {
  e.notification.close()
  const url = new URL((e.notification.data && e.notification.data.url) || '/', self.location.origin).href
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    for (const w of wins) {
      if (new URL(w.url).origin === self.location.origin) { await w.focus(); return w.navigate(url) }
    }
    return self.clients.openWindow(url)
  })())
})
