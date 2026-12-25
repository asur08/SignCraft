import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ExternalLink, Pencil, RotateCw, Send, Upload } from 'lucide-react'
import { api, day, inr, KEEPS, MACHINES, NOT_ON_BOARD, personOf, STAGES, tel, when, type Job } from '../lib/api'
import { CopyButton, Dialog, Field, formObject, Select, State, useAction } from './ui'
import { useMe } from './Shell'
import EditJob, { History } from './EditJob'
import ReadyDialog from './ReadyDialog'
import NoProof from './NoProof'
import SendMessage from './SendMessage'
import JobMoney from './JobMoney'
import { Approval, Deadline, Money } from '../views/Board'

export default function JobDrawer({
  id,
  onClose,
  onDeliver,
  onAgain,
}: {
  id: string
  onClose: () => void
  onDeliver: (j: Job) => void
  onAgain?: (j: Job) => void
}) {
  // Someone else may be working on the same job, so an open one keeps itself fresh.
  const q = useQuery({ queryKey: ['job', id], queryFn: () => api<Job>(`/jobs/${id}`), refetchInterval: 10000 })
  return (
    <Dialog side title={q.data ? `${q.data.number}` : 'Job'} onClose={onClose}>
      <State q={q}>
        {q.data && (
          <Body
            job={q.data}
            onClose={onClose}
            onAgain={
              onAgain &&
              (j => {
                onClose()
                onAgain(j)
              })
            }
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

type Kind = 'track' | 'payment' | 'bill' | 'proof' | 'late'
const WORDS: Record<Kind, string> = {
  track: 'Send the order page',
  payment: 'Ask for the balance',
  bill: 'Send the bill',
  proof: 'Remind about the proof',
  late: 'Say it is running late',
}

function Body({
  job,
  onClose,
  onDeliver,
  onAgain,
}: {
  job: Job
  onClose: () => void
  onDeliver: (j: Job) => void
  onAgain?: (j: Job) => void
}) {
  const { run, busy } = useAction(),
    me = useMe()
  const [editing, setEditing] = useState(false),
    [cancelling, setCancelling] = useState(false)
  const counter = ['owner', 'counter_staff'].includes(me.user.role),
    open = !['delivered', 'cancelled'].includes(job.status)
  const post = (path: string, json: unknown, done?: string) => run(() => api(`/jobs/${job.id}${path}`, { json }), done)
  const [picked, setPicked] = useState<File | null>(null),
    [crediting, setCrediting] = useState(false)
  const [readying, setReadying] = useState(false),
    [approving, setApproving] = useState(false),
    [unproved, setUnproved] = useState(false),
    [writing, setWriting] = useState<Kind | null>(null),
    [gaps, setGaps] = useState(false)
  const staff = me.user.role !== 'machine_operator'
  const toStage = (to: string) =>
    to === 'delivered'
      ? onDeliver(job)
      : to === 'ready_pickup' && !job.ready_sent_at
        ? setReadying(true)
        : to === 'proof_sent' && job.artwork?.status !== 'pending'
          ? setUnproved(true)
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
  const makeBill = async () => {
    setGaps(false)
    await post('/invoice', {}, 'Bill made')
  }
  const stage = { ...Object.fromEntries(STAGES.map(s => [s.id, s.label])), ...(open ? {} : NOT_ON_BOARD) }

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
          {personOf(job)}
          {job.customer.company_name && `, ${job.customer.company_name}`}
          {job.contact_name && (
            <span className="block text-sm font-normal text-quiet">On {job.customer.name}'s number</span>
          )}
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
      {job.status === 'ready_pickup' && !job.ready_sent_at && staff && (
        <div className="-mt-3 rounded-lg bg-wait-tint p-4">
          <p className="mb-2 font-semibold text-wait">The customer has not been told it is ready.</p>
          <button className="btn" onClick={() => setReadying(true)}>
            <Send size={16} />
            Tell the customer
          </button>
        </div>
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

      {staff && job.status !== 'cancelled' && (
        <section>
          <h3 className="mb-1">Order page for the customer</h3>
          <p className="mb-3 text-quiet">One link that shows the stage, the proof, the balance and the bill.</p>
          <div className="flex flex-wrap gap-2">
            <button className="btn px-3" onClick={() => setWriting('track')}>
              <Send size={16} />
              Send it
            </button>
            <CopyButton text={job.track_link} />
            <a className="btn px-3" href={job.track_link} target="_blank" rel="noreferrer">
              <ExternalLink size={16} />
              See it
            </a>
            {open && job.due_at && +new Date(job.due_at) < Date.now() && job.status !== 'ready_pickup' && (
              <button className="btn px-3" onClick={() => setWriting('late')}>
                Say it is running late
              </button>
            )}
          </div>
        </section>
      )}

      <section>
        <h3 className="mb-3">Artwork</h3>
        <ul className="grid gap-3">
          {job.versions?.map(a => (
            <li key={a.id} className="flex gap-4 rounded-lg bg-bench p-3 max-sm:flex-col max-sm:gap-2">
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
                    {
                      pending: 'Waiting for the customer',
                      approved: 'Approved',
                      changes_requested: 'Changes requested',
                    }[a.status]
                  }
                </p>
                {a.approved_at && <p className="text-quiet">{when(a.approved_at)}</p>}
                {a.approved_by && (
                  <p className="text-quiet">
                    Not on their own page. {a.approved_note}, recorded by {a.approved_by}.
                  </p>
                )}
                {a.feedback && <p className="text-stop">“{a.feedback}”</p>}
                <div className="mt-2 flex flex-wrap gap-2">
                  <a className="btn px-3" href={a.proof_link} target="_blank" rel="noreferrer">
                    <ExternalLink size={16} />
                    Customer's page
                  </a>
                  <CopyButton text={a.proof_link} />
                  {a.print_pdf && (
                    <a className="btn px-3" href={a.print_pdf} target="_blank" rel="noreferrer">
                      Print PDF
                    </a>
                  )}
                  {a.print_svg && (
                    <a className="btn px-3" href={a.print_svg}>
                      Layered SVG
                    </a>
                  )}
                  {a.attachment && (
                    <a className="btn px-3" href={a.attachment}>
                      Customer's file
                    </a>
                  )}
                </div>
                {a.status !== 'approved' && (a.print_pdf || a.print_svg) && (
                  <p className="mt-1.5 font-semibold text-wait">Not approved yet. Do not print or cut from it.</p>
                )}
              </div>
            </li>
          ))}
        </ul>
        {open && job.versions?.[0]?.status === 'pending' && me.user.role !== 'machine_operator' && (
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            <button className="btn" onClick={() => setWriting('proof')}>
              <Send size={16} />
              Remind them
            </button>
            <button className="btn" onClick={() => setApproving(true)}>
              They said yes by phone or here
            </button>
          </div>
        )}
        {open && (
          <label className="btn mt-3 w-full cursor-pointer focus-within:outline-3 focus-within:outline-accent">
            <Upload size={18} />
            Upload a file
            <input
              type="file"
              className="sr-only"
              accept={KEEPS}
              disabled={busy}
              onChange={e => {
                setPicked(e.target.files?.[0] ?? null)
                e.target.value = ''
              }}
            />
          </label>
        )}
        {job.files.length > 0 && (
          <ul className="mt-3 divide-y divide-rule text-sm">
            {job.files.map(f => (
              <li key={f.url} className="py-1">
                <a
                  className="link inline-flex min-h-11 items-center break-all"
                  href={f.url}
                  target="_blank"
                  rel="noreferrer"
                >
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
        {staff && onAgain && (
          <button className="btn" onClick={() => onAgain(job)}>
            <RotateCw size={16} />
            Order again
          </button>
        )}
        {counter && open && (
          <button className="btn btn-plain text-stop" onClick={() => setCancelling(true)}>
            Cancel this job
          </button>
        )}
        {staff && job.invoice && (
          <button className="btn" onClick={() => setWriting('bill')}>
            <Send size={16} />
            Send bill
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
            <button
              className="btn"
              disabled={busy}
              onClick={() => (job.bill_gaps?.length ? setGaps(true) : makeBill())}
            >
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
              {isProof(picked.name) ? 'A proof goes' : 'Only pictures and PDFs can be a proof. A proof goes'} to{' '}
              {personOf(job)} to approve
              {['ready_pickup', 'approved_production'].includes(job.status) && (
                <strong className="font-semibold">, and this job moves back to “Proof sent”</strong>
              )}
              .
            </p>
            {isProof(picked.name) && (
              <button className="btn btn-main" disabled={busy} onClick={() => upload(true)}>
                Send it to the customer as a proof
              </button>
            )}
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
      {unproved && <NoProof job={job} onClose={() => setUnproved(false)} />}
      {writing && (
        <SendMessage
          title={WORDS[writing]}
          path={`/jobs/${job.id}/message/${writing}`}
          onClose={() => setWriting(null)}
        />
      )}
      {gaps && (
        <Dialog title="Before you make the bill" onClose={() => setGaps(false)}>
          <div className="grid gap-4">
            <ul className="grid gap-2">
              {job.bill_gaps?.map(g => (
                <li key={g} className="rounded-md bg-wait-tint p-3 font-medium text-wait">
                  {g}
                </li>
              ))}
            </ul>
            <p>A bill cannot be changed later, only cancelled. Fill these in on the customer or the job first.</p>
            <div className="flex flex-wrap gap-2">
              <button className="btn" onClick={() => setGaps(false)}>
                Go back and add it
              </button>
              <button className="btn btn-plain" disabled={busy} onClick={makeBill}>
                Make the bill without it
              </button>
            </div>
          </div>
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

const isProof = (name: string) => /\.(pdf|png|jpe?g|hei[cf])$/i.test(name)
