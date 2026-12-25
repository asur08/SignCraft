import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Users } from 'lucide-react'
import { api, inr, localInput, stageName, statesFor, tel, type Customer, type Job } from '../lib/api'
import DeliverDialog from '../components/DeliverDialog'
import JobDrawer from '../components/JobDrawer'
import NewJob from '../components/NewJob'
import { useMe } from '../components/Shell'
import { Dialog, Empty, Field, formObject, Select, State, useAction, usePages, useSettled } from '../components/ui'

export default function Customers() {
  const [open, setOpen] = useState(''),
    [find, setFind] = useState(''),
    words = useSettled(find.trim())
  const { q, rows, more } = usePages<Customer>(['customers'], `/customers?search=${encodeURIComponent(words)}`)
  const total = useQuery({ queryKey: ['customers', 'owed'], queryFn: () => api<{ total: string }>('/customers/owed') }),
    owed = Number(total.data?.total ?? 0)
  return (
    <div className="page">
      <header className="mb-4 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1>Customers and ledger</h1>
          <p className="mt-3 text-quiet">Customers owe you</p>
          <p className={`text-4xl font-bold tabular-nums ${owed > 0 ? 'text-stop' : 'text-go'}`}>{inr(owed)}</p>
        </div>
        <input
          className="field w-full sm:w-72"
          type="search"
          aria-label="Search customers"
          placeholder="Search name or phone"
          value={find}
          onChange={e => setFind(e.target.value)}
        />
      </header>
      <Today />
      <State q={q}>
        <div className="panel @container">
          {!rows.length ? (
            <Empty icon={Users}>
              {words
                ? 'No customers match. Try another name or number.'
                : 'Customers appear here after their first job or estimate.'}
            </Empty>
          ) : (
            <table className="stack w-full text-left">
              <thead>
                <tr className="border-b border-rule">
                  {['Customer', 'WhatsApp', 'Orders', 'Paid so far', 'Owes', ''].map(h => (
                    <th key={h} className={`p-2 ${['Orders', 'Paid so far', 'Owes'].includes(h) ? 'text-right' : ''}`}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map(c => (
                  <tr key={c.id} className="border-b border-rule last:border-0">
                    <td className="p-2">
                      <span className="font-semibold">{c.name}</span>
                      {c.company_name && <span className="block text-sm text-quiet">{c.company_name}</span>}
                    </td>
                    <td data-label="WhatsApp" className="p-2">
                      {tel(c.phone)}
                    </td>
                    <td data-label="Orders" className="p-2 text-right">
                      {c.total_orders}
                    </td>
                    <td data-label="Paid so far" className="p-2 text-right">
                      {inr(c.total_spend)}
                    </td>
                    <td
                      data-label="Owes"
                      className={`p-2 text-right ${Number(c.outstanding) > 0 ? 'font-bold text-stop' : 'text-quiet'}`}
                    >
                      {inr(c.outstanding!)}
                    </td>
                    <td className="p-2 text-right">
                      <button className="btn btn-plain" aria-label={`Open ${c.name}`} onClick={() => setOpen(c.id)}>
                        Open
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {more}
        </div>
      </State>
      {open && <Detail id={open} onClose={() => setOpen('')} />}
    </div>
  )
}

type Brief = { id: string; number: string; title: string; customer: string; balance: string }
/** What came in today, what is due, and who took goods on credit. */
function Today() {
  const q = useQuery({
    queryKey: ['today'],
    queryFn: () =>
      api<{ received: Record<string, string>; total: string; refunded: string; due: Brief[]; credit: Brief[] }>(
        '/reports/today',
      ),
    refetchInterval: 30000,
  })
  const t = q.data,
    [month, setMonth] = useState(() => localInput(new Date(new Date().setDate(0)).toISOString()).slice(0, 7))
  const jobs = (title: string, list: Brief[]) =>
    list.length > 0 && (
      <details className="mt-2">
        <summary className="min-h-11 py-2 font-semibold">
          {title}: {list.length}
        </summary>
        <ul className="divide-y divide-rule text-sm">
          {list.map(j => (
            <li key={j.id} className="flex items-center justify-between gap-3">
              <a className="link inline-flex min-h-11 items-center" href={`/?job=${j.id}`}>
                {j.number} {j.title}, {j.customer}
              </a>
              {Number(j.balance) > 0 && <span className="shrink-0 font-semibold text-stop">{inr(j.balance)}</span>}
            </li>
          ))}
        </ul>
      </details>
    )
  return (
    <section className="panel mb-4" aria-label="Today">
      <h2 className="mb-2">Today</h2>
      {t && (
        <>
          <p className="flex flex-wrap items-baseline gap-x-5 gap-y-1 tabular-nums">
            <span className="text-3xl font-bold">
              {inr(t.total)} <span className="text-base font-normal text-quiet">received</span>
            </span>
            {[
              ['upi', 'UPI'],
              ['cash', 'Cash'],
              ['card', 'Card'],
              ['bank_transfer', 'Bank'],
            ].map(
              ([k, l]) =>
                t.received[k] && (
                  <span key={k}>
                    {l} <strong>{inr(t.received[k])}</strong>
                  </span>
                ),
            )}
            {Number(t.refunded) > 0 && (
              <span className="text-stop">
                Returned <strong>{inr(t.refunded)}</strong>
              </span>
            )}
          </p>
          {jobs('Jobs due today or late', t.due)}
          {jobs('Given on credit today', t.credit)}
        </>
      )}
      <div className="mt-3 flex flex-wrap items-end gap-2 border-t border-rule pt-3">
        <Field label="Bills for your accountant">
          <input className="field" type="month" value={month} onChange={e => setMonth(e.target.value)} />
        </Field>
        <a className="btn" href={`/api/reports/bills?month=${month}`} download>
          Download Excel file
        </a>
      </div>
    </section>
  )
}

function Detail({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery({
      queryKey: ['customer', id],
      queryFn: () => api<Customer & { jobs: Job[] }>(`/customers/${id}`),
    }),
    { run, busy } = useAction(),
    c = q.data
  const own = useMe().tenant.state_code
  const [job, setJob] = useState(''),
    [again, setAgain] = useState<Job | null>(null),
    [delivering, setDelivering] = useState<Job | null>(null)
  return (
    <>
      <Dialog side title={c?.name ?? 'Customer'} onClose={onClose}>
        <State q={q}>
          {c && (
            <>
              <form
                key={c.id}
                className="grid gap-3 sm:grid-cols-2"
                onSubmit={e => {
                  e.preventDefault()
                  const json = formObject(e.currentTarget)
                  run(() => api(`/customers/${id}`, { method: 'PATCH', json }), 'Customer saved')
                }}
              >
                <Field label="Name">
                  <input className="field" name="name" defaultValue={c.name} required />
                </Field>
                <Field label="Company">
                  <input className="field" name="company_name" defaultValue={c.company_name} />
                </Field>
                <Field label="WhatsApp number">
                  <input className="field" name="phone" type="tel" defaultValue={tel(c.phone)} required />
                </Field>
                <Field label="Email">
                  <input className="field" name="email" type="email" defaultValue={c.email} />
                </Field>
                <Field label="GSTIN">
                  <input className="field" name="gstin" defaultValue={c.gstin} />
                </Field>
                <Field label="Address" className="sm:col-span-2">
                  <textarea className="field" name="address" rows={2} defaultValue={c.address} />
                </Field>
                <Field label="State" hint="For the place of supply on GST bills. A GSTIN decides it when there is one.">
                  <Select
                    name="state_code"
                    empty="Same as our shop"
                    options={statesFor(own)}
                    defaultValue={c.state_code}
                  />
                </Field>
                <button className="btn sm:col-span-2" disabled={busy}>
                  Save customer
                </button>
              </form>
              <h3 className="mt-8 mb-2">Jobs</h3>
              {!c.jobs.length && <p className="text-quiet">No jobs yet.</p>}
              <ul className="divide-y divide-rule">
                {c.jobs.map(j => {
                  const owes = Number(j.balance) > 0 && j.status !== 'cancelled'
                  return (
                    <li key={j.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 py-3">
                      <div className="min-w-0 flex-1 basis-48">
                        <p className="font-medium">
                          {j.number} {j.title}
                        </p>
                        <p className="text-sm text-quiet">
                          {stageName(j.status)}. {inr(j.total)} total
                          {owes && (
                            <>
                              , <span className="font-semibold text-stop">{inr(j.balance)} due</span>
                            </>
                          )}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          className="btn btn-plain px-2"
                          aria-label={`Order ${j.number} again`}
                          onClick={() => setAgain(j)}
                        >
                          Order again
                        </button>
                        {j.invoice && (
                          <a className="btn btn-plain px-2" href={j.invoice} target="_blank" rel="noreferrer">
                            Bill
                          </a>
                        )}
                        <button
                          className="btn"
                          aria-label={`${owes && j.status === 'delivered' ? 'Receive payment for' : 'Open'} ${j.number}`}
                          onClick={() => setJob(j.id)}
                        >
                          {owes && j.status === 'delivered' ? 'Receive payment' : 'Open'}
                        </button>
                      </div>
                    </li>
                  )
                })}
              </ul>
            </>
          )}
        </State>
      </Dialog>
      {job && <JobDrawer id={job} onClose={() => setJob('')} onDeliver={setDelivering} onAgain={setAgain} />}
      {again && <NewJob copy={again} onClose={() => setAgain(null)} />}
      {delivering && <DeliverDialog job={delivering} onClose={() => setDelivering(null)} />}
    </>
  )
}
