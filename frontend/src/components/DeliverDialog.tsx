import { useState } from 'react'
import { api, inr, MODES, type Job } from '../lib/api'
import { Dialog, Field, Select, useAction } from './ui'

export default function DeliverDialog({ job, onClose }: { job: Job; onClose: () => void }) {
  const [mode, setMode] = useState(''),
    { run, busy } = useAction()
  const due = Number(job.balance) > 0
  const go = async () => {
    if (
      await run(
        () => api(`/jobs/${job.id}/move`, { json: { status: 'delivered', ...(due && { settlement: { mode } }) } }),
        `${job.number} delivered`,
      )
    )
      onClose()
  }
  return (
    <Dialog title={due ? 'Balance still due' : 'Mark as delivered'} onClose={onClose}>
      {due ? (
        <>
          <p className="text-quiet">Do not hand over {job.number} until this is settled.</p>
          <p className="mt-1 mb-5 text-5xl font-bold text-stop tabular-nums">{inr(job.balance)}</p>
          <Field label="How did the customer settle it?">
            <Select
              empty="Choose one"
              options={{ ...MODES, credit: 'Credit account (pay later)' }}
              value={mode}
              onChange={e => setMode(e.target.value)}
            />
          </Field>
        </>
      ) : (
        <p>{job.number} is paid in full. Hand it over?</p>
      )}
      <div className="mt-6 flex flex-wrap justify-end gap-2">
        <button className="btn" onClick={onClose}>
          Keep in shop
        </button>
        <button className="btn btn-go" disabled={busy || (due && !mode)} onClick={go}>
          {due && mode && mode !== 'credit' ? `Record ${inr(job.balance)} and deliver` : 'Mark as delivered'}
        </button>
      </div>
    </Dialog>
  )
}
