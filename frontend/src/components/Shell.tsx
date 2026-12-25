import { useState, useSyncExternalStore } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Navigate, NavLink, Outlet, useNavigate, useOutletContext } from 'react-router-dom'
import {
  Bell,
  IndianRupee,
  KanbanSquare,
  KeyRound,
  Layers,
  LogOut,
  MessageSquare,
  Settings as Cog,
  Users,
} from 'lucide-react'
import { api, ApiError, day, when, type Me } from '../lib/api'
import { Dialog, Empty, Field, formObject, Loading, useAction } from './ui'
import Outbox from './Outbox'

const NAV = [
  { to: '/', label: 'Shop floor board', short: 'Board', icon: KanbanSquare },
  { to: '/bulk', label: 'Bulk print and vector', short: 'Bulk', icon: Layers, roles: ['designer', 'counter_staff'] },
  {
    to: '/quotes',
    label: 'Chats and estimates',
    short: 'Chats',
    icon: MessageSquare,
    roles: ['designer', 'counter_staff'],
  },
  { to: '/rates', label: 'Rate card', short: 'Rates', icon: IndianRupee, roles: ['designer', 'counter_staff'] },
  { to: '/customers', label: 'Customers and ledger', short: 'Ledger', icon: Users, roles: ['counter_staff'] },
  { to: '/settings', label: 'Shop settings', short: 'Settings', icon: Cog, roles: [] as string[] },
]
export const useMe = () => useOutletContext<Me>()

export default function Shell() {
  const qc = useQueryClient()
  const me = useQuery({ queryKey: ['me'], queryFn: () => api<Me>('/auth/me'), staleTime: 60000 })
  const stats = useQuery({
      queryKey: ['stats'],
      queryFn: () => api<{ needs_human: number }>('/stats'),
      refetchInterval: 15000,
      enabled: !!me.data,
    }),
    waiting = stats.data?.needs_human ?? 0
  const online = useSyncExternalStore(watchNetwork, () => navigator.onLine),
    offline = !online || (stats.error instanceof ApiError && stats.error.code === 'OFFLINE')
  if (me.isLoading) return <Loading />
  if (me.error instanceof ApiError && me.error.status === 401) return <Navigate to="/login" replace />
  if (!me.data)
    return (
      <div className="p-6">
        <p className="mb-3">{me.error?.message}</p>
        <button className="btn" onClick={() => me.refetch()}>
          Try again
        </button>
      </div>
    )
  const { user, tenant } = me.data
  const links = NAV.filter(n => !n.roles || user.role === 'owner' || n.roles.includes(user.role))
  const logout = async () => {
    await api('/auth/logout', { json: {} }).catch(() => {})
    qc.clear()
    location.href = '/login'
  }

  return (
    <div className="flex min-h-dvh flex-col md:flex-row">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-raised focus:p-3 focus:shadow-lift"
      >
        Skip to content
      </a>
      <aside className="flex shrink-0 flex-col md:sticky md:top-0 md:h-dvh bg-surface max-md:border-b max-md:border-rule md:w-17 md:border-r lg:w-70 md:border-rule">
        <div className="flex items-center gap-3 px-4 py-2 md:justify-center md:px-0 md:pt-5 md:pb-4 lg:items-start lg:justify-start lg:px-4">
          <Mark />
          <div className="min-w-0 flex-1 leading-tight md:max-lg:sr-only">
            <p className="line-clamp-2 font-bold text-balance" title={tenant.name}>
              {tenant.name}
            </p>
            <p className="text-sm text-quiet max-md:hidden">SignCraft</p>
          </div>
          <span className="md:hidden">
            <Alerts />
          </span>
          <span className="md:hidden">
            <PasswordButton />
          </span>
          <button className="btn btn-icon md:hidden" onClick={logout} aria-label="Log out">
            <LogOut size={19} />
          </button>
        </div>
        <nav
          aria-label="Main"
          className="fixed inset-x-0 bottom-0 z-20 flex h-(--tabs) border-t border-rule bg-surface pb-[env(safe-area-inset-bottom)] md:static md:h-auto md:flex-1 md:flex-col md:gap-0.5 md:overflow-y-auto md:border-0 md:px-2.5 md:pb-0 lg:px-3"
        >
          {links.map(({ to, label, short, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              title={label}
              aria-label={to === '/quotes' && waiting ? `${label}, ${waiting} waiting for a reply` : label}
              className={({ isActive }) =>
                `relative flex min-w-0 flex-1 flex-col items-center justify-center gap-0.5 text-xs md:min-h-11 md:flex-none md:flex-row md:gap-3 md:rounded-md md:text-base lg:justify-start lg:px-3 ${isActive ? 'font-bold text-ink shadow-[inset_0_3px_0_var(--color-ink)] md:bg-ink md:text-surface md:shadow-none' : 'font-medium text-quiet md:hover:bg-fill md:hover:text-ink'}`
              }
            >
              <Icon size={20} strokeWidth={1.8} className="shrink-0" />
              <span className="hidden truncate lg:inline">{label}</span>
              <span className="md:hidden">{short}</span>
              {to === '/quotes' && waiting > 0 && (
                <span
                  aria-hidden="true"
                  className="absolute top-1 left-1/2 ml-1.5 rounded-full bg-stop-fill px-1.5 text-xs font-bold text-white lg:static lg:ml-auto"
                >
                  {waiting}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="mx-2.5 hidden items-center border-t border-rule py-3 md:flex md:max-lg:flex-col lg:mx-3 lg:pl-3">
          <span className="min-w-0 flex-1 truncate text-sm font-medium md:max-lg:sr-only">{user.name}</span>
          <Alerts />
          <PasswordButton />
          <button className="btn btn-icon" onClick={logout} aria-label="Log out">
            <LogOut size={18} />
          </button>
        </div>
      </aside>
      <main id="main" className="min-w-0 flex-1 pb-(--tabs)">
        {offline && (
          <p
            role="status"
            className="sticky top-0 z-10 border-b border-rule bg-wait-tint px-4 py-3 font-semibold text-wait md:px-8"
          >
            No internet. What you see may be old, and changes are not saved until it is back.
          </p>
        )}
        <TrialNote me={me.data} />
        {user.role !== 'machine_operator' && <Outbox />}
        <Outlet context={me.data} />
      </main>
    </div>
  )
}

const watchNetwork = (changed: () => void) => {
  addEventListener('online', changed)
  addEventListener('offline', changed)
  return () => {
    removeEventListener('online', changed)
    removeEventListener('offline', changed)
  }
}

/** Shown in the last week of the free trial, and after it ends, when the shop can look but not change anything. */
function TrialNote({ me }: { me: Me }) {
  const { trial_ends_at: ends, trial_over: over, past_due: unpaid, locked } = me.tenant,
    owner = me.user.role === 'owner'
  const paused = 'New jobs are paused. You can still finish work in hand and take payments.'
  if (unpaid || (locked && !over))
    return (
      <p role="status" className="border-b border-rule bg-wait-tint px-4 py-3 font-semibold text-wait md:px-8">
        {locked
          ? `Your SignCraft plan has stopped. ${paused}`
          : 'SignCraft is not paid for this month. Pay within 7 days to keep adding new jobs.'}
        {owner && ' Contact us to pay.'}
      </p>
    )
  if (!ends) return null
  const left = Math.ceil((+new Date(ends) - Date.now()) / 86400000)
  if (!over && left > 7) return null
  const next = owner ? ' Contact us to keep SignCraft.' : ' Ask the shop owner to contact SignCraft.'
  return (
    <p
      role="status"
      className={`border-b border-rule bg-wait-tint px-4 py-3 text-wait md:px-8 ${over ? 'font-semibold' : ''}`}
    >
      {over ? `Your free trial ended on ${day(ends)}. ${paused}` : `Your free trial ends on ${day(ends)}.`}
      {next}
    </p>
  )
}

export function Mark({ size = 32 }: { size?: number }) {
  return (
    <svg
      viewBox="0 0 4 4"
      width={size}
      height={size}
      className="shrink-0 overflow-hidden rounded-sm"
      aria-hidden="true"
    >
      <path fill="#0091c8" d="M0 0h2v2H0z" />
      <path fill="#d6246e" d="M2 0h2v2H2z" />
      <path fill="#f2b705" d="M0 2h2v2H0z" />
      <path className="fill-ink" d="M2 2h2v2H2z" />
    </svg>
  )
}

type Note = {
  id: string
  kind: string
  title: string
  body: string
  read: boolean
  at: string
  job_id: string | null
  chat: string
}
function Alerts() {
  const [open, setOpen] = useState(false),
    { run } = useAction(),
    go = useNavigate()
  const read = (id?: string) => run(() => api('/notifications/read', { json: { id } }))
  const show = (n: Note) => {
    if (!n.read) read(n.id)
    setOpen(false)
    go(n.job_id ? `/?job=${n.job_id}` : `/quotes?chat=${encodeURIComponent(n.chat)}`)
  }
  const q = useQuery({ queryKey: ['notes'], queryFn: () => api<Note[]>('/notifications'), refetchInterval: 15000 })
  const unread = q.data?.filter(n => !n.read).length ?? 0
  return (
    <>
      <button className="btn btn-icon" aria-label={`Alerts, ${unread} unread`} onClick={() => setOpen(true)}>
        <Bell size={18} />
        {unread > 0 && (
          <span className="absolute top-0.5 right-0 rounded-full bg-stop-fill px-1.5 text-xs font-bold text-white">
            {unread}
          </span>
        )}
      </button>
      {open && (
        <Dialog title="Alerts" onClose={() => setOpen(false)}>
          {unread > 0 && (
            <button className="btn mb-4" onClick={() => read()}>
              Mark all as read
            </button>
          )}
          {!q.data?.length && (
            <Empty icon={Bell}>No alerts yet. New orders, payments and change requests show up here.</Empty>
          )}
          <ul className="divide-y divide-rule">
            {q.data?.map(n => (
              <li key={n.id} className="py-3">
                <p className={n.read ? '' : 'font-semibold'}>{n.title}</p>
                {n.body && <p className="whitespace-pre-line">{n.body}</p>}
                <p className="text-sm text-quiet">{when(n.at)}</p>
                <div className="mt-1.5 flex flex-wrap gap-2">
                  {(n.job_id || n.chat) && (
                    <button className="btn px-3" onClick={() => show(n)}>
                      {n.job_id ? 'Open job' : 'Open chat'}
                    </button>
                  )}
                  {!n.read && (
                    <button className="btn btn-plain px-2" onClick={() => read(n.id)}>
                      Mark as read
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </Dialog>
      )}
    </>
  )
}

/** Anyone can change their own password. Their other devices are logged out. */
function PasswordButton() {
  const [open, setOpen] = useState(false),
    { run, busy } = useAction()
  return (
    <>
      <button className="btn btn-icon" aria-label="Change your password" onClick={() => setOpen(true)}>
        <KeyRound size={18} />
      </button>
      {open && (
        <Dialog title="Change your password" onClose={() => setOpen(false)}>
          <form
            className="grid gap-4"
            onSubmit={e => {
              e.preventDefault()
              const json = formObject(e.currentTarget)
              run(() => api('/auth/password', { json }), 'Password changed. Your other devices are logged out.').then(
                ok => ok !== undefined && setOpen(false),
              )
            }}
          >
            <Field label="Current password">
              <input
                className="field"
                name="current_password"
                type="password"
                required
                autoComplete="current-password"
              />
            </Field>
            <Field label="New password" hint="At least 10 characters">
              <input
                className="field"
                name="new_password"
                type="password"
                minLength={10}
                required
                autoComplete="new-password"
              />
            </Field>
            <button className="btn btn-main justify-self-start" disabled={busy}>
              Change password
            </button>
          </form>
        </Dialog>
      )}
    </>
  )
}
