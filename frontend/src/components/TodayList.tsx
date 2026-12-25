import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Phone, Send } from 'lucide-react'
import { api, day, inr, tel } from '../lib/api'
import { Dialog } from './ui'
import SendMessage from './SendMessage'

type Todo = {
  kind: 'late' | 'proof' | 'estimate' | 'payment'
  id: string
  number: string
  title: string
  customer: string
  phone: string
  amount: string
  since: string
  reminded_at: string | null
}
const GROUPS: Record<Todo['kind'], [string, string]> = {
  late: ['Late jobs', 'Late since'],
  proof: ['Waiting for a yes on the proof', 'Sent'],
  estimate: ['No answer to the estimate', 'Sent'],
  payment: ['Money to collect', 'Since'],
}

/** One line on the board: how many people need a call or a message today. */
export default function TodayList({ onOpen }: { onOpen: (id: string) => void }) {
  const [open, setOpen] = useState(false),
    [writing, setWriting] = useState<Todo | null>(null)
  const q = useQuery({
    queryKey: ['today'],
    queryFn: () => api<{ todo: Todo[] }>('/reports/today'),
    refetchInterval: 60000,
  })
  const list = q.data?.todo ?? []
  if (!list.length && !open) return null
  return (
    <>
      <section aria-label="Today" className="panel mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 py-2 md:py-2">
        <p className="min-w-0 flex-1 basis-56">
          <span className="font-bold">
            {list.length} {list.length === 1 ? 'person' : 'people'} to call or message
          </span>
          <span className="block text-sm text-quiet">
            {(Object.keys(GROUPS) as Todo['kind'][])
              .map(k => [list.filter(t => t.kind === k).length, GROUPS[k][0].toLowerCase()] as const)
              .filter(([n]) => n)
              .map(([n, label]) => `${label}: ${n}`)
              .join(', ')
              .replace(/^./, c => c.toUpperCase())}
          </span>
        </p>
        <button className="btn" onClick={() => setOpen(true)}>
          Show the list
        </button>
      </section>
      {open && (
        <Dialog side title="Today" onClose={() => setOpen(false)}>
          <div className="grid gap-7">
            {!list.length && <p>Nobody is waiting. All done.</p>}
            {(Object.keys(GROUPS) as Todo['kind'][]).map(k => {
              const rows = list.filter(t => t.kind === k)
              return (
                rows.length > 0 && (
                  <section key={k}>
                    <h3>
                      {GROUPS[k][0]} <span className="text-quiet tabular-nums">{rows.length}</span>
                    </h3>
                    <ul className="divide-y divide-rule">
                      {rows.map(t => (
                        <li key={t.id} className="grid gap-2 py-3">
                          <div className="flex items-start justify-between gap-3">
                            <p className="min-w-0">
                              <span className="font-semibold">{t.customer}</span>
                              <span className="block text-sm text-quiet">
                                {t.number}, {t.title}. {GROUPS[k][1]} {day(t.since)}.
                              </span>
                              {t.reminded_at && (
                                <span className="block text-sm font-medium">Last message on {day(t.reminded_at)}</span>
                              )}
                            </p>
                            {Number(t.amount) > 0 && k !== 'late' && (
                              <span className={`font-bold tabular-nums ${k === 'payment' ? 'text-stop' : ''}`}>
                                {inr(t.amount)}
                              </span>
                            )}
                          </div>
                          <div className="flex flex-wrap gap-2">
                            <button className="btn px-3" onClick={() => setWriting(t)}>
                              <Send size={16} />
                              Message
                            </button>
                            {t.phone.startsWith('+') && (
                              <a
                                className="btn px-3"
                                href={`tel:${t.phone}`}
                                aria-label={`Call ${t.customer}, ${tel(t.phone)}`}
                              >
                                <Phone size={16} />
                                Call
                              </a>
                            )}
                            {k !== 'estimate' && (
                              <button
                                className="btn btn-plain px-2"
                                aria-label={`Open ${t.number}`}
                                onClick={() => {
                                  setOpen(false)
                                  onOpen(t.id)
                                }}
                              >
                                Open job
                              </button>
                            )}
                          </div>
                        </li>
                      ))}
                    </ul>
                  </section>
                )
              )
            })}
          </div>
        </Dialog>
      )}
      {writing && (
        <SendMessage
          title={`Message to ${writing.customer}`}
          path={
            writing.kind === 'estimate'
              ? `/quotes/${writing.id}/message`
              : `/jobs/${writing.id}/message/${writing.kind}`
          }
          onClose={() => setWriting(null)}
        />
      )}
    </>
  )
}
