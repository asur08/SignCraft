import { useQuery } from '@tanstack/react-query'
import { Send } from 'lucide-react'
import { api } from '../lib/api'
import { Dialog, State, useAction } from './ui'
import { useMe } from './Shell'

/** Every one-tap message shows its words first. `path` answers GET with the words, and POST sends them. */
export default function SendMessage({ title, path, onClose }: { title: string; path: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ['words', path], queryFn: () => api<{ text: string }>(path), gcTime: 0, staleTime: 0 })
  const { run, busy } = useAction(),
    manual = useMe().tenant.whatsapp_manual
  const send = async () => {
    const done = manual ? 'Ready. Send it from the bar at the top.' : 'Sent on WhatsApp'
    if ((await run(() => api(path, { json: {} }), done)) !== undefined) onClose()
  }
  return (
    <Dialog title={title} onClose={onClose}>
      <State q={q}>
        {q.data && (
          <div className="grid gap-4">
            <p className="rounded-lg bg-bench p-4 break-words whitespace-pre-line">{q.data.text}</p>
            <button className="btn btn-main justify-self-start" disabled={busy} onClick={send}>
              <Send size={18} />
              {manual ? 'Get this message ready' : 'Send on WhatsApp'}
            </button>
          </div>
        )}
      </State>
    </Dialog>
  )
}
