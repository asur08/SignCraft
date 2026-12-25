import { useQuery } from '@tanstack/react-query'
import { api, personOf, type Job } from '../lib/api'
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
  const there = job.status === 'ready_pickup' // it came here without its message, for example from the machine screen
  const tell = async () => {
    const done = manual ? 'Send the message from the bar at the top.' : 'WhatsApp sent.'
    if ((await run(() => api(`/jobs/${job.id}/ready-message`, { json: {} }), done)) !== undefined) onClose()
  }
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
    <Dialog title={`Tell ${personOf(job)} it is ready?`} onClose={onClose}>
      <State q={q}>
        {q.data && (
          <div className="grid gap-4">
            <p className="rounded-lg bg-bench p-4 break-words whitespace-pre-line">{q.data.text}</p>
            {there ? (
              <button className="btn btn-main" disabled={busy} onClick={tell}>
                {manual ? 'Get the message ready' : 'Send on WhatsApp'}
              </button>
            ) : (
              <>
                <button className="btn btn-main" disabled={busy} onClick={() => move(true)}>
                  {manual ? 'Move and get the message ready' : 'Send and move'}
                </button>
                <button className="btn" disabled={busy} onClick={() => move(false)}>
                  Move without message
                </button>
              </>
            )}
          </div>
        )}
      </State>
    </Dialog>
  )
}
