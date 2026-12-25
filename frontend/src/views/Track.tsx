import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { FileText, MapPin, Phone } from 'lucide-react'
import { api, inr, tel, when } from '../lib/api'
import { Brand, PublicState, Two, useAction } from '../components/ui'

type Order = {
  tenant: { name: string; color: string; logo: string; phone: string; address: string; hours: string; map: string }
  job: { number: string; title: string; quantity: number; status: string; due_at: string | null }
  proof: { status: string; link: string } | null
  money: { total: string; paid: string; balance: string } | null
  bill: string
}
/** In the customer's words. The last one covers both "come and take it" and "you have it". */
const STEPS: [string, string, string][] = [
  ['new', 'Order received', 'ഓർഡർ കിട്ടി'],
  ['designing', 'Design being made', 'ഡിസൈൻ ചെയ്യുന്നു'],
  ['proof_sent', 'Waiting for your yes', 'നിങ്ങളുടെ അനുമതി കാത്തിരിക്കുന്നു'],
  ['approved_production', 'Being made', 'നിർമ്മാണത്തിൽ'],
  ['ready_pickup', 'Ready, come and collect it', 'തയ്യാറായി, വന്നു വാങ്ങാം'],
]

export default function Track() {
  const { token } = useParams(),
    path = `/public/track/${token}`
  const q = useQuery({ queryKey: ['track', token], queryFn: () => api<Order>(path), refetchInterval: 60000 }),
    { run, busy } = useAction(),
    o = q.data
  const status = o?.job.status ?? '',
    done = status === 'delivered',
    at = done ? STEPS.length : STEPS.findIndex(s => s[0] === status)
  const pay = async () => {
    const r = await run(() => api<{ link: string }>(`${path}/pay`, { json: {} }))
    if (r) location.href = r.link
  }
  return (
    <main className="mx-auto min-h-dvh max-w-xl bg-surface sm:border-x sm:border-rule">
      <PublicState q={q}>
        {o && (
          <>
            <Brand
              tenant={o.tenant}
              title={o.job.title}
              detail={`${o.job.number}. ${o.job.quantity} ${o.job.quantity === 1 ? 'piece' : 'pieces'}`}
            />
            <div className="grid gap-6 px-4 pb-8 sm:px-6">
              {status === 'cancelled' ? (
                <p role="status" className="rounded-lg bg-bench p-5 text-lg">
                  <Two
                    en="This order was cancelled. The shop will contact you about any money you paid."
                    ml="ഈ ഓർഡർ റദ്ദാക്കി. പണം സംബന്ധിച്ച് കട നിങ്ങളെ ബന്ധപ്പെടും."
                  />
                </p>
              ) : (
                <ol aria-label="Your order" className="grid gap-2">
                  {STEPS.map(([id, en, ml], i) => (
                    <li
                      key={id}
                      data-stage={i <= at ? id : undefined}
                      aria-current={i === at ? 'step' : undefined}
                      className={`rounded-md px-4 leading-tight ${i === at ? 'plate py-3 text-xl font-bold' : i < at ? 'border border-rule py-2.5 font-medium' : 'py-2 text-quiet'}`}
                    >
                      {i === at ? <Two en={en} ml={ml} /> : en}
                      {i < at && <span className="sr-only">, done</span>}
                    </li>
                  ))}
                  {done && (
                    <li
                      data-stage="delivered"
                      aria-current="step"
                      className="plate rounded-md px-4 py-3 text-xl font-bold"
                    >
                      <Two en="Handed over. Thank you!" ml="കൈമാറി. നന്ദി!" />
                    </li>
                  )}
                </ol>
              )}
              {o.job.due_at && at >= 0 && at < 4 && (
                <p>
                  Planned for <strong className="font-semibold">{when(o.job.due_at)}</strong>
                </p>
              )}
              {o.proof && !done && (
                <a
                  className={`btn min-h-14 flex-col gap-0 text-lg ${o.proof.status === 'pending' ? 'btn-go' : ''}`}
                  href={o.proof.link}
                >
                  {o.proof.status === 'pending' ? (
                    <Two en="Check your design and say yes" ml="ഡിസൈൻ നോക്കി അനുമതി നൽകുക" />
                  ) : (
                    'See your design'
                  )}
                </a>
              )}
              {o.money && (
                <section className="rounded-lg bg-bench p-5 tabular-nums">
                  {Number(o.money.balance) > 0 ? (
                    <>
                      <p>
                        <Two en="Balance to pay" ml="ബാക്കി തുക" />
                      </p>
                      <p className="mt-1 text-4xl font-bold">{inr(o.money.balance)}</p>
                      <p className="mt-1 text-quiet">
                        {inr(o.money.paid)} paid of {inr(o.money.total)}
                      </p>
                      <button className="btn mt-4 min-h-12 w-full" disabled={busy} onClick={pay}>
                        Pay by UPI
                      </button>
                    </>
                  ) : (
                    <p className="text-xl font-bold text-go">Paid in full, {inr(o.money.total)}</p>
                  )}
                </section>
              )}
              {o.bill && (
                <a className="btn min-h-12" href={o.bill} target="_blank" rel="noreferrer">
                  <FileText size={18} />
                  Open your bill
                </a>
              )}
              <section className="grid gap-3 border-t border-rule pt-5">
                {(o.tenant.address || o.tenant.hours) && (
                  <p>
                    {o.tenant.address}
                    {o.tenant.hours && <span className="block text-quiet">Open {o.tenant.hours}</span>}
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  {o.tenant.map && (
                    <a className="btn" href={o.tenant.map} target="_blank" rel="noreferrer">
                      <MapPin size={18} />
                      Find the shop
                    </a>
                  )}
                  {o.tenant.phone && (
                    <a className="btn" href={`tel:${o.tenant.phone}`}>
                      <Phone size={18} />
                      Call {tel(o.tenant.phone)}
                    </a>
                  )}
                </div>
              </section>
            </div>
          </>
        )}
      </PublicState>
    </main>
  )
}
