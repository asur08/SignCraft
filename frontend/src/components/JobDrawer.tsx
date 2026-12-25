import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Copy, Pencil, Upload } from 'lucide-react'
import { api, day, inr, MACHINES, STAGES, tel, when, type Job } from '../lib/api'
import { Dialog, Field, formObject, Select, State, useAction, useToast } from './ui'
import { useMe } from './Shell'
import EditJob, { History } from './EditJob'
import ReadyDialog from './ReadyDialog'
import JobMoney from './JobMoney'
import { Approval, Deadline, Money } from '../views/Board'

export default function JobDrawer({
  id,
  onClose,
  onDeliver,
}: {
  id: string
  onClose: () => void
  onDeliver: (j: Job) => void
}) {
  const q = useQuery({ queryKey: ['job', id], queryFn: () => api<Job>(`/jobs/${id}`) })
  return (
    <Dialog side title={q.data ? `${q.data.number}` : 'Job'} onClose={onClose}>
      <State q={q}>
        {q.data && (
          <Body
            job={q.data}
            onClose={onClose}
            onDeliver={j => {
              onClose()
              onDeliver(j)
            }}
          />
        )}
      </State>
    </Dialog>
  )
}

function Body({ job, onClose, onDeliver }: { job: Job; onClose: () => void; onDeliver: (j: Job) => void }) {
  const { run, busy } = useAction(),
    toast = useToast(),
    me = useMe()
  const [editing, setEditing] = useState(false),
    [cancelling, setCancelling] = useState(false)
  const counter = ['owner', 'counter_staff'].includes(me.user.role),
    open = !['delivered', 'cancelled'].includes(job.status)
  const post = (path: string, json: unknown, done?: string) => run(() => api(`/jobs/${job.id}${path}`, { json }), done)
  const [picked, setPicked] = useState<File | null>(null),
    [crediting, setCrediting] = useState(false)
  const [readying, setReadying] = useState(false),
    [approving, setApproving] = useState(false)
  const toStage = (to: string) =>
    to === 'delivered'
      ? onDeliver(job)
      : to === 'ready_pickup' && !job.ready_sent_at
        ? setReadying(true)
        : void post('/move', { status: to }, 'Job moved')
  const upload = async (proof: boolean) => {
    const form = new FormData()
    form.append('file', picked!)
    const done = !proof
      ? 'File kept with the job'
      : me.tenant.whatsapp_manual
        ? 'Proof made. Send it from the bar at the top.'
        : 'Proof made and sent on WhatsApp'
    if ((await run(() => api(`/jobs/${job.id}/${proof ? 'artwork' : 'files'}`, { form }), done)) !== undefined)
      setPicked(null)
  }
  const copy = (t: string) =>
    navigator.clipboard.writeText(t).then(
      () => toast('Link copied'),
      () => toast('Could not copy. Select the link and copy it.', true),
    )
  const stage = Object.fromEntries([
    ...STAGES.map(s => [s.id, s.label]),
    ...(open
      ? []
      : [
          ['delivered', 'Delivered'],
          ['cancelled', 'Cancelled'],
        ]),
  ])

  const at = STAGES.findIndex(s => s.id === job.status),
    next = at >= 0 ? STAGES[at + 1] : undefined

  return (
    <div className="grid gap-7">
      <div>
        <div className="flex items-start justify-between gap-3">
          <h3 className="text-2xl">{job.title}</h3>
          {open && me.user.role !== 'machine_operator' && (
            <button className="btn shrink-0" onClick={() => setEditing(true)}>
              <Pencil size={16} />
              Edit
            </button>
          )}
        </div>
        <p className="mt-1 font-medium">
          {job.customer.name}
          {job.customer.company_name && `, ${job.customer.company_name}`}
        </p>
        <p className="text-quiet">
          <a className="link" href={`tel:${job.customer.phone}`}>
            {tel(job.customer.phone)}
          </a>
          . Due {when(job.due_at)}
        </p>
        {at >= 0 && (
          <div data-stage={job.status} className="mt-4">
            <div aria-hidden="true" className="grid grid-cols-5 gap-1">
              {STAGES.map((s, i) => (
                <i key={s.id} className={`h-2 rounded-sm ${i <= at ? 'plate' : 'bg-fill'}`} />
              ))}
            </div>
            <p className="mt-1.5 text-sm font-semibold">
              {STAGES[at].label}, step {at + 1} of {STAGES.length}
            </p>
          </div>
        )}
        <div className="mt-3 flex flex-wrap gap-1.5">
          {open && <Deadline iso={job.due_at} />}
          <Approval job={job} />
          <Money job={job} />
        </div>
        {job.specs && <p className="mt-4 rounded-lg bg-bench p-4 whitespace-pre-line">{job.specs}</p>}
      </div>

      {next && (
        <button className="btn min-h-12" disabled={busy} onClick={() => toStage(next.id)}>
          Move to “{next.label}”
        </button>
      )}
      <div className="grid grid-cols-2 gap-3">
        <Field label="Stage">
          <Select value={job.status} disabled={busy || !open} options={stage} onChange={e => toStage(e.target.value)} />
        </Field>
        <Field label="Machine">
          <Select
            value={job.machine ?? ''}
            disabled={busy || !open}
            empty="None"
            options={MACHINES}
            onChange={e => run(() => api(`/jobs/${job.id}`, { method: 'PATCH', json: { machine: e.target.value } }))}
          />
        </Field>
      </div>

      <JobMoney job={job} counter={counter} />

      <section>
        <h3 className="mb-3">Artwork</h3>
        <ul className="grid gap-3">
          {job.versions?.map(a => (
            <li key={a.id} className="flex gap-4 rounded-lg bg-bench p-3">
              <img
                src={a.thumb}
                alt={`Proof v${a.version}`}
                width={96}
                height={72}
                loading="lazy"
                className="h-18 w-24 shrink-0 rounded-md bg-white object-contain"
              />
              <div className="min-w-0 text-sm">
                <p className="font-semibold">
                  v{a.version}
                  {a.is_bulk && `, ${a.rows} names`}.{' '}
                  {
                    { pending: 'Waiting for client', approved: 'Approved', changes_requested: 'Changes requested' }[
                      a.status
                    ]
                  }
                </p>
                {a.approved_at && <p className="text-quiet">{when(a.approved_at)}</p>}
                {a.approved_by && (
                  <p className="text-quiet">
                    Not on their own page. {a.approved_note}, recorded by {a.approved_by}.
                  </p>
                )}
                {a.feedback && <p className="text-stop">“{a.feedback}”</p>}
                <p className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                  <a className="link" href={a.proof_link} target="_blank" rel="noreferrer">
                    Client page
                  </a>
                  <button className="link inline-flex items-center gap-1" onClick={() => copy(a.proof_link)}>
                    <Copy size={14} />
                    Copy link
                  </button>
                  {a.print_pdf && (
                    <a className="link" href={a.print_pdf} target="_blank" rel="noreferrer">
                      Print PDF
                    </a>
                  )}
                  {a.print_svg && (
                    <a className="link" href={a.print_svg}>
                      Layered SVG
                    </a>
                  )}
                  {a.attachment && (
                    <a className="link" href={a.attachment}>
                      Client file
                    </a>
                  )}
                </p>
              </div>
            </li>
          ))}
        </ul>
        {open && job.versions?.[0]?.status === 'pending' && me.user.role !== 'machine_operator' && (
          <button className="btn mt-3 w-full" onClick={() => setApproving(true)}>
            Customer approved by phone or in person
          </button>
        )}
        {open && (
          <label className="btn mt-3 w-full cursor-pointer focus-within:outline-3 focus-within:outline-accent">
            <Upload size={18} />
            Upload a file
            <input
              type="file"
              className="sr-only"
              accept=".pdf,.png,.jpg,.jpeg"
              disabled={busy}
              onChange={e => {
                setPicked(e.target.files?.[0] ?? null)
                e.target.value = ''
              }}
            />
          </label>
        )}
        {job.files.length > 0 && (
          <ul className="mt-3 text-sm">
            {job.files.map(f => (
              <li key={f.url}>
                <a className="link" href={f.url} target="_blank" rel="noreferrer">
                  {f.name}
                </a>{' '}
                <span className="text-quiet">
                  kept by {f.by}, {day(f.at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="flex flex-wrap gap-2">
        {counter && open && (
          <button
            className={`btn min-h-12 w-full ${job.status === 'ready_pickup' ? 'btn-go' : ''}`}
            onClick={() => onDeliver(job)}
          >
            Mark as delivered
          </button>
        )}
        {counter && open && (
          <button className="btn btn-plain text-stop" onClick={() => setCancelling(true)}>
            Cancel this job
          </button>
        )}
        {job.invoice ? (
          <a className="btn" href={job.invoice} target="_blank" rel="noreferrer">
            Open bill {job.invoice_number}
            {job.invoiced_at && `, ${day(job.invoiced_at)}`}
          </a>
        ) : (
          counter &&
          job.status !== 'cancelled' &&
          Number(job.total) > 0 && (
            <button className="btn" disabled={busy} onClick={() => post('/invoice', {}, 'Bill made')}>
              Make bill
            </button>
          )
        )}
        {counter && job.invoice && (
          <button className="btn btn-plain" onClick={() => setCrediting(true)}>
            Cancel this bill
          </button>
        )}
        {me.sandbox && !open && (
          <button
            className="btn"
            disabled={busy}
            onClick={() => run(() => api('/sandbox/run-tasks', { json: {} }), 'Scheduled messages sent')}
          >
            Test: send scheduled messages now
          </button>
        )}
      </div>
      {job.cancelled_bills.length > 0 && (
        <ul className="text-sm text-quiet">
          {job.cancelled_bills.map(b => (
            <li key={b.credit_number}>
              Bill{' '}
              <a className="link" href={b.pdf} target="_blank" rel="noreferrer">
                {b.number}
              </a>{' '}
              was cancelled by credit note{' '}
              <a className="link" href={b.credit_pdf} target="_blank" rel="noreferrer">
                {b.credit_number}
              </a>
              : {b.reason}
            </li>
          ))}
        </ul>
      )}
      <History job={job} />
      {picked && (
        <Dialog title="What is this file?" onClose={() => setPicked(null)}>
          <div className="grid gap-3">
            <p className="break-words">{picked.name}</p>
            <p>
              A proof goes to {job.customer.name} to approve
              {['ready_pickup', 'approved_production'].includes(job.status) && (
                <strong className="font-semibold">, and this job moves back to “Proof sent”</strong>
              )}
              .
            </p>
            <button className="btn btn-main" disabled={busy} onClick={() => upload(true)}>
              Send it to the customer as a proof
            </button>
            <button className="btn" disabled={busy} onClick={() => upload(false)}>
              Only keep it with the job
            </button>
          </div>
        </Dialog>
      )}
      {crediting && (
        <Dialog title={`Cancel bill ${job.invoice_number}?`} onClose={() => setCrediting(false)}>
          <form
            className="grid gap-4"
            onSubmit={async e => {
              e.preventDefault()
              if (
                (await post('/credit-note', formObject(e.currentTarget), 'Bill cancelled with a credit note')) !==
                undefined
              )
                setCrediting(false)
            }}
          >
            <p>
              This makes a credit note, the official way to cancel a bill. You can then correct the job and make a fresh
              bill.
            </p>
            <Field label="What was wrong?">
              <input className="field" name="reason" required maxLength={300} placeholder="Wrong price" />
            </Field>
            <button className="btn btn-stop justify-self-start" disabled={busy}>
              Cancel the bill
            </button>
          </form>
        </Dialog>
      )}
      {readying && <ReadyDialog job={job} onClose={() => setReadying(false)} />}
      {approving && (
        <Dialog title="Record their approval" onClose={() => setApproving(false)}>
          <form
            className="grid gap-4"
            onSubmit={async e => {
              e.preventDefault()
              if (
                (await post(
                  '/artwork/approve',
                  formObject(e.currentTarget),
                  'Approval recorded. Ready for the machine.',
                )) !== undefined
              )
                setApproving(false)
            }}
          >
            <p>Your name is saved with it. Check the spellings with the customer first.</p>
            <Field label="How did they approve?">
              <Select name="how" options={{ phone: 'By phone', in_person: 'In person' }} />
            </Field>
            <Field label="Note" hint="Optional. For example, who you spoke to.">
              <input className="field" name="note" maxLength={300} />
            </Field>
            <button className="btn btn-main" disabled={busy}>
              Approve for the machine
            </button>
          </form>
        </Dialog>
      )}
      {editing && <EditJob job={job} onClose={() => setEditing(false)} />}
      {cancelling && (
        <Dialog title={`Cancel ${job.number}?`} onClose={() => setCancelling(false)}>
          <div className="grid gap-4">
            <p>
              The job leaves the board and cannot be reopened.
              {Number(job.paid) > 0 && (
                <strong className="font-semibold">
                  {' '}
                  The customer has paid {inr(job.paid)}. We will remind you to return it.
                </strong>
              )}
            </p>
            <button
              className="btn btn-stop justify-self-start"
              disabled={busy}
              onClick={async () => {
                if ((await post('/move', { status: 'cancelled' }, 'Job cancelled')) !== undefined) onClose()
              }}
            >
              Cancel the job
            </button>
          </div>
        </Dialog>
      )}
    </div>
  )
}
