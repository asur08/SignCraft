// Only for files shared from another app, such as WhatsApp. It keeps no pages, so nobody sees an old screen.
const CACHE = 'shared-files'

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url)
  if (e.request.method === 'POST' && url.origin === self.location.origin && url.pathname === '/share')
    e.respondWith(keep(e.request))
})

async function keep(request) {
  try {
    const form = await request.formData()
    await caches.delete(CACHE)
    const cache = await caches.open(CACHE)
    const files = form.getAll('files').filter((f) => f instanceof File && f.size)
    const words = ['title', 'text', 'url'].map((k) => form.get(k)).filter((v) => typeof v === 'string' && v)
    await Promise.all(
      files.slice(0, 10).map((f, i) =>
        cache.put(
          `/shared/file/${i}`,
          new Response(f, {
            headers: { 'Content-Type': f.type || 'application/octet-stream', 'X-Name': encodeURIComponent(f.name) },
          }),
        ),
      ),
    )
    await cache.put('/shared/words', new Response(JSON.stringify({ text: words.join('\n'), at: Date.now() })))
    return Response.redirect('/?share=1', 303)
  } catch {
    return Response.redirect('/?new=1', 303)
  }
}
