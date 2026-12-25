import { useState } from 'react'
import { api, GST_RATES, inr, localInput, tel, when, type Job } from '../lib/api'
import { Dialog, Field, formObject, Select, useAction } from './ui'
import { useMe } from './Shell'

export default function EditJob({ job, onClose }: { job: Job; onClose: () => void }) {
  const { run, busy } = useAction(),
    me = useMe(),
    counter = ['owner', 'counter_staff'].includes(me.user.role),
    gst = me.tenant.charges_gst && counter
  const [total, setTotal] = useState(String(Number(job.total))),
    [off, setOff] = useState('')
  const final = Math.max(Number(total || 0) - Number(off || 0), 0)
  const was = {
    title: job.title,
    quantity: String(job.quantity),
    due_at: job.due_at ? localInput(job.due_at) : '',
    specifications: job.specs,
    phone: tel(job.customer.phone),
    hsn_code: job.hsn_code,
  }
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const d = formObject(e.currentTarget)
    // Send only what was touched, so two people editing one job do not undo each other.
    const json: Record<string, unknown> = Object.fromEntries(
      Object.entries(was)
        .filter(([k, v]) => k in d && d[k].replace(/\r/g, '') !== v)
        .map(([k]) => [k, d[k]]),
    )
    if ('due_at' in json) json.due_at = d.due_at ? new Date(d.due_at).toISOString() : null
    if (final !== Number(job.total)) {
      json.total_amount = final.toFixed(2)
      if (Number(off) > 0) json.reason = 'Discount or round off'
    }
    if (d.gst_percent) json.gst_percent = d.gst_percent
    if (!Object.keys(json).length) return onClose()
    if ((await run(() => api(`/jobs/${job.id}`, { method: 'PATCH', json }), 'Job saved')) !== undefined) onClose()
  }
  return (
    <Dialog title={`Edit ${job.number}`} onClose={onClose}>
      <form className="grid gap-4 sm:grid-cols-2" onSubmit={save}>
        <Field label="Job title" className="sm:col-span-2">
          <input className="field" name="title" defaultValue={was.title} maxLength={200} required />
        </Field>
        <Field label="Quantity">
          <input className="field" name="quantity" type="number" min={1} defaultValue={was.quantity} required />
        </Field>
        <Field label="Delivery">
          <input className="field" name="due_at" type="datetime-local" defaultValue={was.due_at} />
        </Field>
        <Field label="Specs and notes" className="sm:col-span-2">
          <textarea className="field" name="specifications" rows={3} defaultValue={was.specifications} />
        </Field>
        <Field
          label="Customer's WhatsApp number"
          className="sm:col-span-2"
          hint="Changes this customer's number if this is their only job. If the number is someone else's, the job moves to them."
        >
          <input className="field" name="phone" type="tel" defaultValue={was.phone} required />
        </Field>
        {counter && (
          <>
            <Field label={gst ? 'Total, with GST' : 'Total'}>
              <input
                className="field"
                type="number"
                min={0}
                step="0.01"
                value={total}
                onChange={e => setTotal(e.target.value)}
                required
              />
            </Field>
            <Field label="Discount or round off">
              <input
                className="field"
                type="number"
                min={0}
                step="0.01"
                max={total}
                value={off}
                placeholder="0"
                onChange={e => setOff(e.target.value)}
              />
            </Field>
          </>
        )}
        {gst && (
          <>
            <Field label="GST included">
              <Select name="gst_percent" empty="Keep the same" options={GST_RATES} defaultValue="" />
            </Field>
            <Field label="HSN or SAC code">
              <input
                className="field"
                name="hsn_code"
                inputMode="numeric"
                pattern="\d{4}(\d{2}){0,2}"
                title="4, 6 or 8 digits"
                defaultValue={was.hsn_code}
              />
            </Field>
          </>
        )}
        {counter ? (
          <p className="rounded-lg bg-bench p-4 tabular-nums sm:col-span-2">
            New total <strong className="font-bold">{inr(final)}</strong>, balance{' '}
            {inr(Math.max(final - Number(job.paid), 0))}
          </p>
        ) : (
          <p className="text-sm text-quiet sm:col-span-2">Only the owner or counter staff can change the price.</p>
        )}
        <div className="sheet-foot sm:col-span-2">
          <button className="btn btn-main min-h-12 w-full" disabled={busy}>
            Save changes
          </button>
        </div>
      </form>
    </Dialog>
  )
}

/** Who changed what. */
export function History({ job }: { job: Job }) {
  if (!job.changes?.length) return null
  return (
    <details>
      <summary className="min-h-11 py-2.5 font-semibold">Changes to this job ({job.changes.length})</summary>
      <ul className="divide-y divide-rule">
        {job.changes.map((c, i) => (
          <li key={i} className="py-2.5">
            <p className="text-sm text-quiet">
              {c.by}, {when(c.at)}
            </p>
            {c.changes.map(x => (
              <p key={x.what}>
                {x.what}: {x.from || 'empty'} to <span className="font-semibold">{x.to || 'empty'}</span>
                {x.why && `. ${x.why}`}
              </p>
            ))}
          </li>
        ))}
      </ul>
    </details>
  )
}
