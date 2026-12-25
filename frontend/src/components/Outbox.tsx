import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { MessageSquare, Send } from 'lucide-react'
import { api, tel, when } from '../lib/api'
import { Dialog, useAction } from './ui'

type Waiting = { id: string; phone: string; name: string; body: string; at: string; link: string }

/** Until WhatsApp is connected, each message waits here and is sent from the shop's own WhatsApp. */
export default function Outbox() {
  const [open, setOpen] = useState(false),
    { run } = useAction()
  const q = useQuery({ queryKey: ['outbox'], queryFn: () => api<Waiting[]>('/outbox'), refetchInterval: 15000 })
  const list = q.data ?? []
  if (!list.length) return null
  const done = (id: string, result: 'sent' | 'skip') => run(() => api(`/outbox/${id}/${result}`, { json: {} }))
  return (
    <>
      <p
        role="status"
        className="flex flex-wrap items-center gap-3 border-b border-rule bg-accent-tint px-4 py-2 md:px-8"
      >
        <MessageSquare size={18} className="shrink-0" />
        <span className="mr-auto font-semibold">
          {list.length === 1 ? '1 message is' : `${list.length} messages are`} waiting to be sent
        </span>
        <button className="btn" onClick={() => setOpen(true)}>
          Show
        </button>
      </p>
      {open && (
        <Dialog title="Send on WhatsApp" onClose={() => setOpen(false)}>
          <p className="mb-3 text-quiet">Press the button, then press Send in your WhatsApp.</p>
          <ul className="divide-y divide-rule">
            {list.map(m => (
              <li key={m.id} className="grid gap-2 py-4">
                <p>
                  <span className="font-semibold">{m.name || tel(m.phone)}</span>{' '}
                  <span className="text-sm text-quiet">
                    {m.name && `${tel(m.phone)}, `}
                    {when(m.at)}
                  </span>
                </p>
                <p className="rounded-lg bg-bench p-3 break-words whitespace-pre-line">{m.body}</p>
                <div className="flex flex-wrap gap-2">
                  <a
                    className="btn btn-main"
                    href={m.link}
                    target="_blank"
                    rel="noreferrer"
                    onClick={() => done(m.id, 'sent')}
                  >
                    <Send size={18} />
                    Send on WhatsApp
                  </a>
                  <button className="btn btn-plain" onClick={() => done(m.id, 'skip')}>
                    Do not send
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </Dialog>
      )}
    </>
  )
}
