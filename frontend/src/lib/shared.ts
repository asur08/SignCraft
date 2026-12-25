/** Files another app shared with SignCraft (Share in WhatsApp). public/sw.js puts them here; they are taken once. */
export type Shared = { text: string; files: File[] }

export async function takeShared(): Promise<Shared | null> {
  if (!('caches' in window)) return null
  const cache = await caches.open('shared-files'),
    words = await cache.match('/shared/words')
  if (!words) return null
  const { text, at } = await words.json(),
    files: File[] = []
  for (const req of await cache.keys()) {
    const res = await cache.match(req),
      name = res?.headers.get('X-Name')
    if (res && name) files.push(new File([await res.blob()], decodeURIComponent(name)))
  }
  await caches.delete('shared-files')
  return Date.now() - at < 3600_000 ? { text, files } : null
}
