import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Copy, Upload } from 'lucide-react'
import { api, inr, MACHINES, MODES, STAGES, tel, when, type Job } from '../lib/api'
import { Dialog, Field, formObject, Select, State, useAction, useToast } from './ui'
import { useMe } from './Shell'
import { Approval, Deadline, Money } from '../views/Board'

export default function JobDrawer({ id, onClose, onDeliver }: { id: string; onClose: () => void; onDeliver: (j: Job) => void }) {
  const q = useQuery({ queryKey: ['job', id], queryFn: () => api<Job>(`/jobs/${id}`) })
  return <Dialog side title={q.data ? `${q.data.number}` : 'Job'} onClose={onClose}><State q={q}>{q.data && <Body job={q.data} onClose={onClose} onDeliver={j => { onClose(); onDeliver(j) }} />}</State></Dialog>
}

function Body({ job, onClose, onDeliver }: { job: Job; onClose: () => void; onDeliver: (j: Job) => void }) {
  const { run, busy } = useAction(), toast = useToast(), me = useMe()
  const [mode, setMode] = useState(''), [cancelling, setCancelling] = useState(false)
  const counter = ['owner', 'counter_staff'].includes(me.user.role), open = !['delivered', 'cancelled'].includes(job.status)
  const post = (path: string, json: unknown, done?: string) => run(() => api(`/jobs/${job.id}${path}`, { json }), done)
  const upload = (f?: File) => { if (!f) return; const form = new FormData(); form.append('file', f); run(() => api(`/jobs/${job.id}/artwork`, { form }), 'Proof made and sent on WhatsApp') }
  const copy = (t: string) => navigator.clipboard.writeText(t).then(() => toast('Link copied'), () => toast('Could not copy. Select the link and copy it.', true))
  const stage = Object.fromEntries([...STAGES.map(s => [s.id, s.label]), ...(open ? [] : [['delivered', 'Delivered'], ['cancelled', 'Cancelled']])])

  const at = STAGES.findIndex(s => s.id === job.status)

  return <div className="grid gap-7">
    <div><h3 className="text-2xl">{job.title}</h3><p className="mt-1 font-medium">{job.customer.name}{job.customer.company_name && `, ${job.customer.company_name}`}</p>
      <p className="text-quiet"><a className="link" href={`tel:${job.customer.phone}`}>{tel(job.customer.phone)}</a>. Due {when(job.due_at)}</p>
      {at >= 0 && <div data-stage={job.status} className="mt-4"><div aria-hidden="true" className="grid grid-cols-5 gap-1">{STAGES.map((s, i) => <i key={s.id} className={`h-2 rounded-sm ${i <= at ? 'plate' : 'bg-fill'}`} />)}</div>
        <p className="mt-1.5 text-sm font-semibold">{STAGES[at].label}, step {at + 1} of {STAGES.length}</p></div>}
      <div className="mt-3 flex flex-wrap gap-1.5">{open && <Deadline iso={job.due_at} />}<Approval job={job} /><Money job={job} /></div>
      {job.specs && <p className="mt-4 rounded-lg bg-bench p-4 whitespace-pre-line">{job.specs}</p>}</div>

    <div className="grid grid-cols-2 gap-3">
      <Field label="Stage"><Select value={job.status} disabled={busy || !open} options={stage} onChange={e => post('/move', { status: e.target.value }, 'Job moved')} /></Field>
      <Field label="Machine"><Select value={job.machine ?? ''} disabled={busy || !open} empty="None" options={MACHINES} onChange={e => run(() => api(`/jobs/${job.id}`, { method: 'PATCH', json: { machine: e.target.value } }))} /></Field>
    </div>

    <section><h3 className="mb-3">Money</h3>
      <div className="rounded-lg bg-bench p-4 tabular-nums">
        <p className="text-sm text-quiet">Balance</p><p className={`text-4xl font-bold ${Number(job.balance) > 0 ? 'text-stop' : 'text-go'}`}>{inr(job.balance)}</p>
        <p className="mt-1 text-sm text-quiet">{inr(job.paid)} paid of {inr(job.total)}</p>
        {counter && Number(job.balance) > 0 && <form key={job.balance} className="mt-4 grid grid-cols-2 items-end gap-2 sm:grid-cols-[1fr_1fr_auto]" onSubmit={e => { e.preventDefault(); post('/payments', formObject(e.currentTarget), 'Payment recorded') }}>
          <Field label="Amount"><input name="amount" className="field" type="number" step="0.01" min="0.01" max={job.balance} defaultValue={job.balance} required /></Field>
          <Field label="Paid by"><Select name="mode" required empty="Choose" options={MODES} value={mode} onChange={e => setMode(e.target.value)} /></Field>
          <button className="btn max-sm:col-span-2" disabled={busy}>Record</button></form>}
        {counter && Number(job.balance) > 0 && <button className="btn btn-plain mt-1 -ml-4 -mb-2" disabled={busy} onClick={() => post('/payment-link', {}, 'UPI link ready')}>Make UPI link for {inr(job.balance)}</button>}
      </div>
      <ul className="mt-2 divide-y divide-rule">{job.payments?.map(p => <li key={p.id} className="flex flex-wrap items-center gap-x-3 px-4 py-2.5">
        <span className="font-semibold tabular-nums">{inr(p.amount)}</span><span>{p.mode === 'upi_link' ? 'UPI link' : MODES[p.mode]}</span><span className="text-quiet">{p.status === 'captured' ? `Received ${when(p.paid_at)}` : p.status === 'pending' ? 'Waiting' : 'Cancelled'}</span>
        {p.status === 'pending' && <><a className="link" href={p.link} target="_blank" rel="noreferrer">Open link</a>
          {me.sandbox && <button className="link" disabled={busy} onClick={() => run(() => api('/sandbox/pay', { json: { link_id: p.link_id } }), 'Test payment received')}>Test: pay this link</button>}</>}</li>)}</ul>
    </section>

    <section><h3 className="mb-3">Artwork</h3>
      <ul className="grid gap-3">{job.versions?.map(a => <li key={a.id} className="flex gap-4 rounded-lg bg-bench p-3">
        <img src={a.thumb} alt={`Proof v${a.version}`} width={96} height={72} loading="lazy" className="h-18 w-24 shrink-0 rounded-md bg-white object-contain" />
        <div className="min-w-0 text-sm"><p className="font-semibold">v{a.version}{a.is_bulk && `, ${a.rows} names`}. {{ pending: 'Waiting for client', approved: 'Approved', changes_requested: 'Changes requested' }[a.status]}</p>
          {a.approved_at && <p className="text-quiet">{when(a.approved_at)}</p>}
          {a.feedback && <p className="text-stop">“{a.feedback}”</p>}
          <p className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
            <a className="link" href={a.proof_link} target="_blank" rel="noreferrer">Client page</a>
            <button className="link inline-flex items-center gap-1" onClick={() => copy(a.proof_link)}><Copy size={14} />Copy link</button>
            {a.print_pdf && <a className="link" href={a.print_pdf} target="_blank" rel="noreferrer">Print PDF</a>}{a.print_svg && <a className="link" href={a.print_svg}>Layered SVG</a>}
            {a.attachment && <a className="link" href={a.attachment}>Client file</a>}</p></div></li>)}</ul>
      {open && <label className="btn mt-3 w-full cursor-pointer focus-within:outline-3 focus-within:outline-accent"><Upload size={18} />Upload artwork and send proof
        <input type="file" className="sr-only" accept=".pdf,.png,.jpg,.jpeg" disabled={busy} onChange={e => { upload(e.target.files?.[0]); e.target.value = '' }} /></label>}
    </section>

    <div className="flex flex-wrap gap-2">{counter && open && <button className={`btn min-h-12 w-full ${job.status === 'ready_pickup' ? 'btn-go' : ''}`} onClick={() => onDeliver(job)}>Mark as delivered</button>}
      {counter && open && <button className="btn btn-plain text-stop" onClick={() => setCancelling(true)}>Cancel this job</button>}
      {job.invoice ? <a className="btn" href={job.invoice} target="_blank" rel="noreferrer">Open {job.invoice_number}</a>
        : counter && job.status === 'delivered' && <button className="btn" disabled={busy} onClick={() => post('/invoice', {}, 'Invoice made')}>Make invoice</button>}
      {me.sandbox && !open && <button className="btn" disabled={busy} onClick={() => run(() => api('/sandbox/run-tasks', { json: {} }), 'Scheduled messages sent')}>Test: send scheduled messages now</button>}</div>
    {cancelling && <Dialog title={`Cancel ${job.number}?`} onClose={() => setCancelling(false)}><div className="grid gap-4">
      <p>The job leaves the board and cannot be reopened.{Number(job.paid) > 0 && <strong className="font-semibold"> The customer has paid {inr(job.paid)}. We will remind you to return it.</strong>}</p>
      <button className="btn btn-stop justify-self-start" disabled={busy} onClick={async () => { if (await post('/move', { status: 'cancelled' }, 'Job cancelled') !== undefined) onClose() }}>Cancel the job</button></div></Dialog>}
  </div>
}
