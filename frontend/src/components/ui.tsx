import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, X, type LucideIcon } from 'lucide-react'
import { api, ApiError } from '../lib/api'

const ToastCtx = createContext<(msg: string, bad?: boolean) => void>(() => {})
export const useToast = () => useContext(ToastCtx)

export function Toasts({ children }: { children: ReactNode }) {
  const [list, setList] = useState<{ id: number; msg: string; bad?: boolean }[]>([])
  const box = useRef<HTMLDivElement>(null)
  // Re-showing the popover lifts it above any open dialog.
  useEffect(() => {
    const b = box.current
    if (!b) return
    if (b.matches(':popover-open')) b.hidePopover()
    if (list.length) b.showPopover()
  }, [list])
  const push = useCallback((msg: string, bad?: boolean) => {
    const id = Date.now() + Math.random()
    setList(l => [...l, { id, msg, bad }])
    setTimeout(() => setList(l => l.filter(t => t.id !== id)), bad ? 8000 : 4500)
  }, [])
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div
        ref={box}
        popover="manual"
        role="status"
        className="fixed inset-auto bottom-[calc(var(--tabs)+1rem)] left-1/2 w-[min(92vw,30rem)] -translate-x-1/2 space-y-2 bg-transparent"
      >
        {list.map(t => (
          <p
            key={t.id}
            className={`rounded-lg px-4 py-3 font-medium text-white shadow-lift ${t.bad ? 'bg-stop-fill' : 'bg-notice'}`}
          >
            {t.msg}
          </p>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}

/** Run a request, show its result, refresh everything on screen. */
export function useAction() {
  const toast = useToast(),
    qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const run = async <T,>(fn: () => Promise<T>, done?: string): Promise<T | undefined> => {
    setBusy(true)
    try {
      const out = await fn()
      if (done) toast(done)
      await qc.invalidateQueries()
      return out
    } catch (e) {
      toast((e as Error).message, true)
    } finally {
      setBusy(false)
    }
  }
  return { run, busy }
}

export function Dialog({
  title,
  onClose,
  children,
  side,
}: {
  title: string
  onClose: () => void
  children: ReactNode
  side?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null),
    typed = useRef(false)
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onInput={() => {
        typed.current = true
      }}
      onMouseDown={e => e.target === ref.current && !typed.current && ref.current?.close()}
      aria-label={title}
      className={`sheet ${side ? 'sheet-side' : ''}`}
    >
      <header className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-rule py-2 pr-3 pl-5">
        <h2>{title}</h2>
        <button className="btn btn-icon" aria-label="Close" onClick={() => ref.current?.close()}>
          <X size={20} />
        </button>
      </header>
      <div className="p-5">{children}</div>
    </dialog>
  )
}

export function Field({
  label,
  hint,
  children,
  className = '',
}: {
  label: string
  hint?: string
  children: ReactNode
  className?: string
}) {
  return (
    <label className={`block ${className}`}>
      <span className="mb-1 block font-medium">{label}</span>
      {children}
      {hint && <span className="hint mt-1.5 block text-sm text-quiet">{hint}</span>}
    </label>
  )
}

export function Select({
  options,
  empty,
  ...p
}: {
  options: Record<string, string> | [string, string][]
  empty?: string
} & React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className="field" {...p}>
      {empty !== undefined && <option value="">{empty}</option>}
      {(Array.isArray(options) ? options : Object.entries(options)).map(([k, v]) => (
        <option key={k} value={k}>
          {v}
        </option>
      ))}
    </select>
  )
}

export function Loading() {
  return (
    <div role="status" className="grid gap-3 p-6">
      <span className="sr-only">Loading</span>
      {['w-1/3', 'w-full', 'w-2/3'].map(w => (
        <i key={w} className={`block h-5 animate-pulse rounded-md bg-fill ${w}`} />
      ))}
    </div>
  )
}

export function Empty({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <div className="grid justify-items-center gap-3 px-4 py-10 text-center text-quiet">
      <Icon size={34} strokeWidth={1.5} />
      <div className="max-w-sm text-pretty">{children}</div>
    </div>
  )
}

export function State({
  q,
  children,
}: {
  q: { isLoading: boolean; error: unknown; refetch: () => void }
  children: ReactNode
}) {
  if (q.isLoading) return <Loading />
  if (q.error)
    return (
      <div role="alert" className="panel m-4">
        <p className="mb-3">{(q.error as Error).message}</p>
        <button className="btn" onClick={() => q.refetch()}>
          Try again
        </button>
      </div>
    )
  return <>{children}</>
}
/** Customer pages: a wrong or old link gets a plain sentence, and only a lost connection gets "Try again". */
export function PublicState({
  q,
  gone,
  children,
}: {
  q: { isLoading: boolean; error: unknown; refetch: () => void; data?: unknown }
  gone?: string
  children: ReactNode
}) {
  if (q.data === undefined && q.error instanceof ApiError && q.error.status === 404)
    return (
      <div role="alert" className="grid gap-2 p-6">
        <h1>This link does not work</h1>
        <p>{gone ?? 'It may be old, or a part of it is missing. Ask the shop for a new link.'}</p>
        {!gone && (
          <p lang="ml" className="text-quiet">
            ഈ ലിങ്ക് പ്രവർത്തിക്കുന്നില്ല. കടയോട് പുതിയ ലിങ്ക് ചോദിക്കുക.
          </p>
        )}
      </div>
    )
  return q.data !== undefined ? <>{children}</> : <State q={q}>{children}</State>
}

/** English first, Malayalam below it. */
export const Two = ({ en, ml }: { en: ReactNode; ml: string }) => (
  <>
    {en}
    <span lang="ml" className="block text-sm font-normal opacity-80">
      {ml}
    </span>
  </>
)

export function useCopy() {
  const toast = useToast()
  return (words: string) =>
    navigator.clipboard.writeText(words).then(
      () => toast('Copied'),
      () => toast('Could not copy. Select the words and copy them.', true),
    )
}

export function CopyButton({ text, label = 'Copy link' }: { text: string; label?: string }) {
  const copy = useCopy()
  return (
    <button type="button" className="btn px-3" onClick={() => copy(text)}>
      <Copy size={16} />
      {label}
    </button>
  )
}

/** Waits until typing stops, so a search asks the server once and not at every letter. */
export function useSettled<T>(value: T, ms = 300): T {
  const [settled, set] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => set(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return settled
}

const PAGE = 50
/** A long list, fifty rows at a time. */
export function usePages<T extends { id: string }>(key: unknown[], path: string, enabled = true) {
  const q = useInfiniteQuery({
    queryKey: [...key, path],
    queryFn: ({ pageParam }) => api<T[]>(`${path}${path.includes('?') ? '&' : '?'}page=${pageParam}`),
    initialPageParam: 1,
    getNextPageParam: (last, all) => (last.length === PAGE ? all.length + 1 : undefined),
    enabled,
  })
  // A row that moved between two fetches can come twice.
  const rows = [...new Map((q.data?.pages.flat() ?? []).map(r => [r.id, r])).values()]
  const more = q.hasNextPage ? (
    <button className="btn mt-3 w-full" disabled={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>
      {q.isFetchingNextPage ? 'Loading' : 'Show more'}
    </button>
  ) : null
  return { q, rows, more }
}
/** Customer-page header. The shop's own colour is a band, never behind text, so pale colours stay readable. */
export function Brand({
  tenant,
  title,
  detail,
}: {
  tenant: { name: string; color: string; logo?: string }
  title: string
  detail: string
}) {
  return (
    <header>
      <div className="h-3" style={{ background: tenant.color }} />
      <p className="flex items-center gap-3 border-b border-rule px-4 py-3 text-lg leading-tight font-bold sm:px-6">
        {tenant.logo && (
          <img src={tenant.logo} alt="" className="h-12 max-w-32 shrink-0 rounded-sm bg-white object-contain p-1" />
        )}
        {tenant.name}
      </p>
      <div className="px-4 py-4 sm:px-6">
        <h1>{title}</h1>
        <p className="mt-1 text-quiet">{detail}</p>
      </div>
    </header>
  )
}
export const formObject = (f: HTMLFormElement) => Object.fromEntries(new FormData(f)) as Record<string, string>
