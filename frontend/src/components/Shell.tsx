import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Navigate, NavLink, Outlet, useOutletContext } from 'react-router-dom'
import { Bell, IndianRupee, KanbanSquare, Layers, LogOut, MessageSquare, Settings as Cog, Users } from 'lucide-react'
import { api, ApiError, when, type Me } from '../lib/api'
import { Dialog, useAction } from './ui'

const NAV = [
  { to: '/', label: 'Shop Floor Board', short: 'Board', icon: KanbanSquare },
  { to: '/bulk', label: 'Bulk Print & Vector Tools', short: 'Bulk', icon: Layers, roles: ['designer', 'counter_staff'] },
  { to: '/quotes', label: 'Quotes & WhatsApp Inbox', short: 'Quotes', icon: MessageSquare },
  { to: '/rates', label: 'Rate Card & Add-ons', short: 'Rates', icon: IndianRupee },
  { to: '/customers', label: 'Customers & Ledger', short: 'Ledger', icon: Users, roles: ['counter_staff'] },
  { to: '/settings', label: 'Agency Settings', short: 'Settings', icon: Cog, roles: [] as string[] },
]
export const useMe = () => useOutletContext<Me>()

export default function Shell() {
  const qc = useQueryClient()
  const me = useQuery({ queryKey: ['me'], queryFn: () => api<Me>('/auth/me'), staleTime: 60000 })
  if (me.isLoading) return <p className="p-6 text-quiet" role="status">Loading</p>
  if (me.error instanceof ApiError && me.error.status === 401) return <Navigate to="/login" replace />
  if (!me.data) return <div className="p-6"><p className="mb-3">{me.error?.message}</p><button className="btn" onClick={() => me.refetch()}>Try again</button></div>
  const { user, tenant } = me.data
  const links = NAV.filter(n => !n.roles || user.role === 'owner' || n.roles.includes(user.role))
  const logout = async () => { await api('/auth/logout', { json: {} }).catch(() => {}); qc.clear(); location.href = '/login' }

  return <div className="flex min-h-dvh flex-col md:flex-row">
    <aside className="flex shrink-0 flex-col border-b border-rule bg-white md:sticky md:top-0 md:h-dvh md:w-60 md:border-r md:border-b-0">
      <div className="flex items-center gap-3 px-4 py-3 md:py-5">
        <Mark /><div className="min-w-0 flex-1"><p className="font-bold">SignCraft</p><p className="truncate text-sm text-quiet" title={tenant.name}>{tenant.name}</p></div>
        <span className="md:hidden"><Alerts /></span>
        <button className="btn min-w-11 border-transparent px-2 md:hidden" onClick={logout} aria-label="Log out"><LogOut size={18} /></button>
      </div>
      <nav aria-label="Main" className="flex overflow-x-auto px-2 pb-2 md:flex-1 md:flex-col md:gap-1">
        {links.map(({ to, label, short, icon: Icon }) =>
          <NavLink key={to} to={to} end={to === '/'} aria-label={label}
            className={({ isActive }) => `flex min-h-11 shrink-0 items-center gap-3 rounded-md px-3 py-1.5 leading-tight ${isActive ? 'bg-ink font-semibold text-white' : 'hover:bg-bench'}`}>
            <Icon size={18} className="shrink-0" /><span className="hidden md:inline">{label}</span><span className="md:hidden">{short}</span>
          </NavLink>)}
      </nav>
      <div className="hidden items-center gap-1 border-t border-rule p-3 md:flex">
        <span className="min-w-0 flex-1 truncate text-sm">{user.name}</span><Alerts />
        <button className="btn min-w-11 border-transparent px-2" onClick={logout} aria-label="Log out"><LogOut size={18} /></button>
      </div>
    </aside>
    <main className="min-w-0 flex-1"><Outlet context={me.data} /></main>
  </div>
}

export function Mark() {
  return <svg viewBox="0 0 4 4" width="30" height="30" aria-hidden="true"><path fill="#0091c8" d="M0 0h2v2H0z" /><path fill="#d6246e" d="M2 0h2v2H2z" /><path fill="#f2b705" d="M0 2h2v2H0z" /><path fill="#16202b" d="M2 2h2v2H2z" /></svg>
}

type Note = { id: string; kind: string; title: string; body: string; read: boolean; at: string }
function Alerts() {
  const [open, setOpen] = useState(false), { run } = useAction()
  const q = useQuery({ queryKey: ['notes'], queryFn: () => api<Note[]>('/notifications'), refetchInterval: 15000 })
  const unread = q.data?.filter(n => !n.read).length ?? 0
  return <>
    <button className="btn relative min-w-11 border-transparent px-2" aria-label={`Alerts, ${unread} unread`} onClick={() => setOpen(true)}><Bell size={18} />
      {unread > 0 && <span className="absolute top-0.5 right-0 rounded-full bg-stop px-1.5 text-xs font-bold text-white">{unread}</span>}</button>
    {open && <Dialog title="Alerts" onClose={() => setOpen(false)}>
      {unread > 0 && <button className="btn mb-4" onClick={() => run(() => api('/notifications/read', { json: {} }))}>Mark all as read</button>}
      {!q.data?.length && <p>No alerts yet. New orders, payments and change requests show up here.</p>}
      <ul className="divide-y divide-rule">{q.data?.map(n => <li key={n.id} className="py-3"><p className={n.read ? '' : 'font-bold'}>{n.title}</p>
        {n.body && <p>{n.body}</p>}<p className="text-sm text-quiet">{when(n.at)}</p></li>)}</ul>
    </Dialog>}
  </>
}
