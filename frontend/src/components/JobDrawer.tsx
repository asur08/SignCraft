import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Copy, Upload } from 'lucide-react'
import { api, inr, MACHINES, MODES, STAGES, when, type Job } from '../lib/api'
import { Dialog, Field, formObject, Select, State, useAction, useToast } from './ui'
import { useMe } from './Shell'
import { Approval, Deadline, Money } from '../views/Board'

export default function JobDrawer({ id, onClose, onDeliver }: { id: string; onClose: () => void; onDeliver: (j: Job) => void }) {
  const q = useQuery({ queryKey: ['job', id], queryFn: () => api<Job>(`/jobs/${id}`) })
  return <Dialog side title={q.data ? `${q.data.number}` : 'Job'} onClose={onClose}><State q={q}>{q.data && <Body job={q.data} onDeliver={j => { onClose(); onDeliver(j) }} />}</State></Dialog>
}

function Body({ job, onDeliver }: { job: Job; onDeliver: (j: Job) => void }) {
  const { run, busy } = useAction(), toast = useToast(), me = useMe()
  const [mode, setMode] = useState('')
  const counter = ['owner', 'counter_staff'].includes(me.user.role), open = job.status !== 'delivered'
  const post = (path: string, json: unknown, done?: string) => run(() => api(`/jobs/${job.id}${path}`, { json }), done)
  const upload = (f?: File) => { if (!f) return; const form = new FormData(); form.append('file', f); run(() => api(`/jobs/${job.id}/artwork`, { form }), 'Proof made and sent on WhatsApp') }
  const copy = (t: string) => navigator.clipboard.writeText(t).then(() => toast('Link copied'), () => toast('Could not copy. Select the link and copy it.', true))
  const stage = Object.fromEntries([...STAGES.map(s => [s.id, s.label]), ...(open ? [] : [['delivered', 'Delivered']])])

  return <div className="grid gap-6">
    <div><h3 className="text-xl">{job.title}</h3><p>{job.customer.name}{job.customer.company_name && `, ${job.customer.company_name}`}</p>
      <p className="text-quiet">{job.customer.phone}. Due {when(job.due_at)}</p>
      <div className="mt-2 flex flex-wrap gap-1.5">{open && <Deadline iso={job.due_at} />}<Approval job={job} /><Money job={job} /></div>
      {job.specs && <p className="mt-3 whitespace-pre-line">{job.specs}</p>}</div>

    <div className="grid grid-cols-2 gap-3">
      <Field label="Stage"><Select value={job.status} disabled={busy || !open} options={stage} onChange={e => post('/move', { status: e.target.value }, 'Job moved')} /></Field>
      <Field label="Machine"><Select value={job.machine ?? ''} disabled={busy || !open} empty="None" options={MACHINES} onChange={e => run(() => api(`/jobs/${job.id}`, { method: 'PATCH', json: { machine: e.target.value } }))} /></Field>
    </div>

    <section><h3 className="mb-2">Artwork</h3>
      {job.status !== 'delivered' && <label className="btn mb-3"><Upload size={17} />Upload artwork and send proof
        <input type="file" className="sr-only" accept=".pdf,.png,.jpg,.jpeg" disabled={busy} onChange={e => { upload(e.target.files?.[0]); e.target.value = '' }} /></label>}
      <ul className="grid gap-3">{job.versions?.map(a => <li key={a.id} className="flex gap-3 rounded-md border border-rule p-3">
        <img src={a.thumb} alt={`Proof v${a.version}`} width={96} height={72} loading="lazy" className="h-18 w-24 shrink-0 bg-bench object-contain" />
        <div className="min-w-0 text-sm"><p className="font-bold">v{a.version}{a.is_bulk && `, ${a.rows} names`}. {{ pending: 'Waiting for client', approved: 'Approved', changes_requested: 'Changes requested' }[a.status]}</p>
          {a.approved_at && <p className="text-quiet">{when(a.approved_at)}</p>}
          {a.feedback && <p className="text-stop">“{a.feedback}”</p>}
          <p className="flex flex-wrap gap-x-3 underline">
            <a href={a.proof_link} target="_blank" rel="noreferrer">Client page</a>
            <button className="inline-flex items-center gap-1 underline" onClick={() => copy(a.proof_link)}><Copy size={13} />Copy link</button>
            {a.print_pdf && <a href={a.print_pdf} target="_blank" rel="noreferrer">Print PDF</a>}{a.print_svg && <a href={a.print_svg}>Layered SVG</a>}
            {a.attachment && <a href={a.attachment}>Client file</a>}</p></div></li>)}</ul>
    </section>

    <section><h3 className="mb-2">Money</h3>
      <dl className="grid grid-cols-3 rounded-md border border-rule text-center tabular-nums">{[['Total', job.total], ['Paid', job.paid], ['Balance', job.balance]].map(([k, x]) =>
        <div key={k} className="p-2"><dt className="text-sm text-quiet">{k}</dt><dd className="text-lg font-bold">{inr(x)}</dd></div>)}</dl>
      {counter && Number(job.balance) > 0 && <form key={job.balance} className="mt-3 grid grid-cols-[1fr_1fr_auto] items-end gap-2" onSubmit={e => { e.preventDefault(); post('/payments', formObject(e.currentTarget), 'Payment recorded') }}>
        <Field label="Amount"><input name="amount" className="field" type="number" step="0.01" min="0.01" max={job.balance} defaultValue={job.balance} required /></Field>
        <Field label="Paid by"><Select name="mode" required empty="Choose" options={MODES} value={mode} onChange={e => setMode(e.target.value)} /></Field>
        <button className="btn" disabled={busy}>Record</button></form>}
      {counter && Number(job.balance) > 0 && <button className="btn mt-2" disabled={busy} onClick={() => post('/payment-link', {}, 'UPI link ready')}>Make UPI link for {inr(job.balance)}</button>}
      <ul className="mt-3 divide-y divide-rule text-sm">{job.payments?.map(p => <li key={p.id} className="flex flex-wrap items-center gap-x-3 py-2">
        <span className="font-bold tabular-nums">{inr(p.amount)}</span><span>{p.mode === 'upi_link' ? 'UPI link' : MODES[p.mode]}</span><span className="text-quiet">{p.status === 'captured' ? `Received ${when(p.paid_at)}` : p.status === 'pending' ? 'Waiting' : 'Cancelled'}</span>
        {p.status === 'pending' && <><a className="underline" href={p.link} target="_blank" rel="noreferrer">Open link</a>
          {me.sandbox && <button className="underline" disabled={busy} onClick={() => run(() => api('/sandbox/pay', { json: { link_id: p.link_id } }), 'Test payment received')}>Test: pay this link</button>}</>}</li>)}</ul>
    </section>

    <div className="flex flex-wrap gap-2">{counter && open && <button className="btn btn-go" onClick={() => onDeliver(job)}>Mark as delivered</button>}
      {job.invoice ? <a className="btn" href={job.invoice} target="_blank" rel="noreferrer">Open {job.invoice_number}</a>
        : counter && !open && <button className="btn" disabled={busy} onClick={() => post('/invoice', {}, 'Invoice made')}>Make invoice</button>}
      {me.sandbox && !open && <button className="btn" disabled={busy} onClick={() => run(() => api('/sandbox/run-tasks', { json: {} }), 'Scheduled messages sent')}>Test: send scheduled messages now</button>}</div>
  </div>
}
