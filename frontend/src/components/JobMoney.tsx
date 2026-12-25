import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, inr, MODES, newKey, when, type Job, type Payment } from '../lib/api'
import { CopyButton, Dialog, Field, formObject, Select, State, useAction } from './ui'
import SendMessage from './SendMessage'
import { useMe } from './Shell'

/** Balance, payments, and what to do when one was typed wrong. Entries are never deleted. */
export default function JobMoney({ job, counter }: { job: Job; counter: boolean }) {
  const { run, busy } = useAction(),
    me = useMe()
  const [key, setKey] = useState(newKey),
    [wrong, setWrong] = useState<Payment | null>(null),
    [refunding, setRefunding] = useState(false),
    [asking, setAsking] = useState(false),
    [qr, setQr] = useState<Payment | null>(null)
  const owes = Number(job.balance) > 0,
    cancelled = job.status === 'cancelled'
  const receive = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    // The key stays the same until the save works, so trying again after a lost connection cannot count twice.
    if (
      (await run(
        () => api(`/jobs/${job.id}/payments`, { json: { ...formObject(e.currentTarget), request_key: key } }),
        'Payment recorded',
      )) !== undefined
    )
      setKey(newKey())
  }
  return (
    <section>
      <h3 className="mb-3">Money</h3>
      <div className="rounded-lg bg-bench p-4 tabular-nums">
        <p className="text-sm text-quiet">Balance</p>
        {!Number(job.total) ? (
          <p className="text-2xl font-bold text-wait">No price yet. Use Edit to add one.</p>
        ) : (
          <p className={`text-4xl font-bold ${owes ? 'text-stop' : 'text-go'}`}>{inr(job.balance)}</p>
        )}
        <p className="mt-1 text-sm text-quiet">
          {inr(job.paid)} paid of {inr(job.total)}
          {job.on_credit && owes && ', on credit'}
        </p>
        {counter && owes && !cancelled && (
          <>
            <form
              key={key + job.balance}
              className="mt-4 grid grid-cols-2 items-end gap-2 sm:grid-cols-[1fr_1fr_auto]"
              onSubmit={receive}
            >
              <Field label="Amount">
                <input
                  name="amount"
                  className="field"
                  type="number"
                  step="0.01"
                  min="0.01"
                  max={job.balance}
                  defaultValue={job.balance}
                  required
                />
              </Field>
              <Field label="Paid by">
                <Select name="mode" required empty="Choose" options={MODES} defaultValue="" />
              </Field>
              <button className="btn max-sm:col-span-2" disabled={busy}>
                Receive payment
              </button>
            </form>
            {!job.payments?.some(p => p.status === 'pending' && p.amount === job.balance) && (
              <button
                className="btn btn-plain mt-1 -mb-2 -ml-4"
                disabled={busy}
                onClick={() => run(() => api(`/jobs/${job.id}/payment-link`, { json: {} }), 'Payment link ready below')}
              >
                Make payment link for {inr(job.balance)}
              </button>
            )}
          </>
        )}
      </div>
      <ul className="mt-2 divide-y divide-rule">
        {job.payments?.map(p => (
          <li key={p.id} className="px-4 py-2">
            <div className="flex min-h-11 flex-wrap items-center gap-x-3">
              <span className={`font-semibold tabular-nums ${p.status === 'voided' ? 'line-through' : ''}`}>
                {p.type === 'refund' && '−'}
                {inr(p.amount)}
              </span>
              <span>{p.mode === 'upi_link' ? 'Payment link' : MODES[p.mode]}</span>
              <span className="text-quiet">{said(p)}</span>
              {p.status === 'pending' && (
                <>
                  {counter && p.note && !cancelled && (
                    <button
                      className="btn px-3"
                      disabled={busy}
                      onClick={() =>
                        run(
                          () =>
                            api(`/jobs/${job.id}/payments`, {
                              json: { amount: p.amount, mode: 'upi_qr', request_key: `claim-${p.id}` },
                            }),
                          'Payment recorded',
                        )
                      }
                    >
                      Received
                    </button>
                  )}
                  {me.sandbox && (
                    <button
                      className="link min-h-11"
                      disabled={busy}
                      onClick={() =>
                        run(() => api('/sandbox/pay', { json: { link_id: p.link_id } }), 'Test payment received')
                      }
                    >
                      Test: pay this link
                    </button>
                  )}
                </>
              )}
              {p.receipt && (
                <a
                  className="link inline-flex min-h-11 items-center px-1"
                  href={p.receipt}
                  target="_blank"
                  rel="noreferrer"
                >
                  Receipt
                </a>
              )}
              {counter && p.status === 'captured' && !p.link_id && (
                <button
                  className="btn btn-plain ml-auto px-2"
                  aria-label={`Correct ${inr(p.amount)}`}
                  onClick={() => setWrong(p)}
                >
                  Correct
                </button>
              )}
            </div>
            {p.status === 'pending' && counter && !cancelled && (
              <div className="mb-2 flex flex-wrap gap-2">
                {p.amount === job.balance && (
                  <button className="btn px-3" onClick={() => setAsking(true)}>
                    Send
                  </button>
                )}
                <CopyButton text={p.link} />
                <button className="btn px-3" onClick={() => setQr(p)}>
                  Show QR
                </button>
                <a className="btn px-3" href={p.link} target="_blank" rel="noreferrer">
                  Open
                </a>
                {p.can_check && (
                  <button
                    className="btn px-3"
                    disabled={busy}
                    onClick={() =>
                      run(
                        () => api(`/jobs/${job.id}/payments/${p.id}/check`, { json: {} }),
                        'Asking Razorpay. If it was paid, it shows here in a minute.',
                      )
                    }
                  >
                    Check payment
                  </button>
                )}
              </div>
            )}
            {p.note &&
              (p.type === 'refund' ? (
                <p className="text-sm text-quiet">Reason: {p.note}</p>
              ) : (
                p.status === 'pending' && (
                  <p className="text-sm font-semibold text-wait">{p.note}. Check your bank app first.</p>
                )
              ))}
            {p.status === 'voided' && (
              <p className="text-sm text-quiet">
                {p.voided_by} removed this on {when(p.voided_at)}: {p.void_reason}
              </p>
            )}
          </li>
        ))}
      </ul>
      {counter && Number(job.paid) > 0 && (
        <button className="btn btn-plain" onClick={() => setRefunding(true)}>
          Return money to the customer
        </button>
      )}
      {asking && (
        <SendMessage
          title="Ask for the balance"
          path={`/jobs/${job.id}/message/payment`}
          onClose={() => setAsking(false)}
        />
      )}
      {qr && <QrDialog job={job} p={qr} onClose={() => setQr(null)} />}
      {wrong && <Correct job={job} p={wrong} onClose={() => setWrong(null)} />}
      {refunding && <Refund job={job} onClose={() => setRefunding(false)} />}
    </section>
  )
}

/** Held up at the counter: the customer's phone opens the payment page. */
function QrDialog({ job, p, onClose }: { job: Job; p: Payment; onClose: () => void }) {
  const q = useQuery({
    queryKey: ['qr', p.id],
    queryFn: () => api<{ qr_svg: string }>(`/jobs/${job.id}/payments/${p.id}/qr`),
  })
  return (
    <Dialog title="Scan to pay" onClose={onClose}>
      <State q={q}>
        {q.data && (
          <div className="grid justify-items-center gap-3 text-center">
            <p className="text-5xl font-bold tabular-nums">{inr(p.amount)}</p>
            <img
              src={`data:image/svg+xml;utf8,${encodeURIComponent(q.data.qr_svg)}`}
              alt="QR code of the payment page"
              className="w-72 max-w-full rounded-lg bg-white p-3"
            />
            <p className="text-quiet">Any phone camera opens the payment page for {job.number}.</p>
          </div>
        )}
      </State>
    </Dialog>
  )
}

const said = (p: Payment) =>
  p.status === 'pending'
    ? 'Waiting'
    : p.status === 'cancelled'
      ? 'Cancelled'
      : p.status === 'voided'
        ? 'Wrong entry, not counted'
        : `${p.type === 'refund' ? 'Returned' : 'Received'} ${when(p.paid_at)}${p.by ? `, ${p.by}` : ''}`

function Correct({ job, p, onClose }: { job: Job; p: Payment; onClose: () => void }) {
  const { run, busy } = useAction(),
    [again, setAgain] = useState(true)
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (
      (await run(
        () => api(`/jobs/${job.id}/payments/${p.id}/correct`, { json: formObject(e.currentTarget) }),
        'Entry corrected',
      )) !== undefined
    )
      onClose()
  }
  return (
    <Dialog title={`Correct ${inr(p.amount)}`} onClose={onClose}>
      <form className="grid gap-4" onSubmit={save}>
        <p>The wrong entry stops counting, but stays on the job with your name and the reason.</p>
        <Field label="What was wrong?">
          <input className="field" name="reason" required maxLength={300} placeholder="Typed one zero too many" />
        </Field>
        <label className="flex min-h-11 items-center gap-3">
          <input type="checkbox" className="switch" checked={again} onChange={e => setAgain(e.target.checked)} />
          {p.type === 'refund' ? 'Some money was returned' : 'Some money was received'}
        </label>
        {again && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Right amount">
              <input className="field" name="amount" type="number" step="0.01" min="0.01" required />
            </Field>
            <Field label="Paid by">
              <Select name="mode" options={MODES} defaultValue={p.mode} />
            </Field>
          </div>
        )}
        <button className="btn btn-main justify-self-start" disabled={busy}>
          Save correction
        </button>
      </form>
    </Dialog>
  )
}

function Refund({ job, onClose }: { job: Job; onClose: () => void }) {
  const { run, busy } = useAction(),
    [key] = useState(newKey)
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (
      (await run(
        () => api(`/jobs/${job.id}/refunds`, { json: { ...formObject(e.currentTarget), request_key: key } }),
        'Refund recorded',
      )) !== undefined
    )
      onClose()
  }
  return (
    <Dialog title="Return money" onClose={onClose}>
      <form className="grid gap-4" onSubmit={save}>
        <p>Give the money back yourself, then write it down here. SignCraft does not send money.</p>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Amount returned">
            <input
              className="field"
              name="amount"
              type="number"
              step="0.01"
              min="0.01"
              max={job.paid}
              defaultValue={job.status === 'cancelled' ? job.paid : ''}
              required
            />
          </Field>
          <Field label="Returned by">
            <Select name="mode" required empty="Choose" options={MODES} defaultValue="" />
          </Field>
        </div>
        <Field label="Reason">
          <input className="field" name="reason" required maxLength={300} placeholder="Event called off" />
        </Field>
        <button className="btn btn-main justify-self-start" disabled={busy}>
          Record refund
        </button>
      </form>
    </Dialog>
  )
}
