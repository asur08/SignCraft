import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { X, type LucideIcon } from 'lucide-react'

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
}: { options: Record<string, string>; empty?: string } & React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className="field" {...p}>
      {empty !== undefined && <option value="">{empty}</option>}
      {Object.entries(options).map(([k, v]) => (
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
/** Customer-page header. The shop's own colour is a band, never behind text, so pale colours stay readable. */
export function Brand({
  tenant,
  title,
  detail,
}: {
  tenant: { name: string; color: string }
  title: string
  detail: string
}) {
  return (
    <header>
      <div className="h-3" style={{ background: tenant.color }} />
      <p className="border-b border-rule px-4 py-3 text-lg leading-tight font-bold sm:px-6">{tenant.name}</p>
      <div className="px-4 py-4 sm:px-6">
        <h1>{title}</h1>
        <p className="mt-1 text-quiet">{detail}</p>
      </div>
    </header>
  )
}
export const formObject = (f: HTMLFormElement) => Object.fromEntries(new FormData(f)) as Record<string, string>
