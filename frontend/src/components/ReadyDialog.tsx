import { useQuery } from '@tanstack/react-query'
import { api, type Job } from '../lib/api'
import { Dialog, State, useAction } from './ui'
import { useMe } from './Shell'

/** Moving to Ready writes to the customer, so staff see the words first. */
export default function ReadyDialog({ job, onClose }: { job: Job; onClose: () => void }) {
  const q = useQuery({
    queryKey: ['ready-message', job.id],
    queryFn: () => api<{ text: string }>(`/jobs/${job.id}/ready-message`),
    gcTime: 0,
  })
  const { run, busy } = useAction(),
    manual = useMe().tenant.whatsapp_manual
  const move = async (notify: boolean) => {
    const done = !notify
      ? 'Moved to Ready. No message sent.'
      : manual
        ? 'Moved to Ready. Send the message from the bar at the top.'
        : 'Moved to Ready. WhatsApp sent.'
    if (
      (await run(() => api(`/jobs/${job.id}/move`, { json: { status: 'ready_pickup', notify } }), done)) !== undefined
    )
      onClose()
  }
  return (
    <Dialog title={`Tell ${job.customer.name} it is ready?`} onClose={onClose}>
      <State q={q}>
        {q.data && (
          <div className="grid gap-4">
            <p className="rounded-lg bg-bench p-4 break-words whitespace-pre-line">{q.data.text}</p>
            <button className="btn btn-main" disabled={busy} onClick={() => move(true)}>
              {manual ? 'Move and get the message ready' : 'Send and move'}
            </button>
            <button className="btn" disabled={busy} onClick={() => move(false)}>
              Move without message
            </button>
          </div>
        )}
      </State>
    </Dialog>
  )
}
