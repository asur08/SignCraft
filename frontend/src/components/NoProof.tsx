import { Upload } from 'lucide-react'
import { api, personOf, PICTURES, type Job } from '../lib/api'
import { Dialog, useAction } from './ui'
import { useMe } from './Shell'

/** "Proof sent" with nothing to approve. Ask for the design, or note that it went out another way. */
export default function NoProof({ job, onClose }: { job: Job; onClose: () => void }) {
  const { run, busy } = useAction(),
    manual = useMe().tenant.whatsapp_manual
  const upload = async (file: File) => {
    const form = new FormData()
    form.append('file', file)
    const done = manual ? 'Proof made. Send it from the bar at the top.' : 'Proof made and sent on WhatsApp'
    if ((await run(() => api(`/jobs/${job.id}/artwork`, { form }), done)) !== undefined) onClose()
  }
  const outside = async () => {
    const go = () => api(`/jobs/${job.id}/move`, { json: { status: 'proof_sent' } })
    if ((await run(go, 'Moved to “Proof sent”')) !== undefined) onClose()
  }
  return (
    <Dialog title="Which proof did you send?" onClose={onClose}>
      <div className="grid gap-4">
        <p>
          {job.artwork
            ? 'The customer asked for changes, and there is no new design yet.'
            : 'This job has no design yet.'}{' '}
          Add it here, and {personOf(job)} gets a page to check it and say yes.
        </p>
        <label
          className={`btn btn-main cursor-pointer focus-within:outline-3 focus-within:outline-accent ${busy ? 'opacity-60' : ''}`}
        >
          <Upload size={18} />
          Add the design and send it
          <input
            type="file"
            className="sr-only"
            accept={PICTURES}
            disabled={busy}
            onChange={e => e.target.files?.[0] && upload(e.target.files[0])}
          />
        </label>
        <button className="btn" disabled={busy} onClick={outside}>
          I sent it another way
        </button>
        <p className="text-sm text-quiet">If you sent it another way, there is no record of what they said yes to.</p>
      </div>
    </Dialog>
  )
}
