import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Check, FileDown, Undo2 } from 'lucide-react'
import { api, MACHINES, when, type Job } from '../lib/api'
import { Empty, State, useAction } from '../components/ui'
import { Deadline } from './Board'

/** For the person at the machine: what to make now, its file, and one button when it is done. No money, no phones. */
export default function Machine() {
  const q = useQuery({ queryKey: ['jobs'], queryFn: () => api<Job[]>('/jobs'), refetchInterval: 10000 })
  const [machine, setMachine] = useState(() => localStorage.getItem('machine') ?? ''),
    [done, setDone] = useState(false),
    { run, busy } = useAction()
  const pick = (m: string) => {
    localStorage.setItem('machine', m)
    setMachine(m)
  }
  const mine = (q.data ?? []).filter(j => !machine || j.machine === machine || !j.machine),
    jobs = mine.filter(j => j.status === (done ? 'ready_pickup' : 'approved_production')),
    coming = mine.filter(j => ['designing', 'proof_sent'].includes(j.status)).length
  const move = (j: Job, status: string, said: string) =>
    run(() => api(`/jobs/${j.id}/move`, { json: { status } }), `${j.number} ${said}`)
  return (
    <div className="page max-w-3xl">
      <header className="mb-5 flex flex-wrap items-center gap-2">
        <h1 className="mr-auto">{done ? 'Finished' : 'To make now'}</h1>
        <div role="group" aria-label="Show" className="segmented">
          <button aria-pressed={!done} onClick={() => setDone(false)}>
            To make
          </button>
          <button aria-pressed={done} onClick={() => setDone(true)}>
            Finished
          </button>
        </div>
        <select
          className="field w-auto max-md:flex-1"
          aria-label="Machine"
          value={machine}
          onChange={e => pick(e.target.value)}
        >
          <option value="">All machines</option>
          {Object.entries(MACHINES).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </header>
      <State q={q}>
        {!jobs.length && (
          <div className="panel">
            <Empty icon={Check}>
              {done ? 'Nothing is waiting for pickup.' : 'Nothing to make right now.'}
              {!done &&
                coming > 0 &&
                ` ${coming} more ${coming === 1 ? 'is' : 'are'} still being designed or approved.`}
            </Empty>
          </div>
        )}
        <ul className="grid gap-4">
          {jobs.map(j => (
            <li key={j.id} className="panel grid gap-4">
              <div className="flex gap-4">
                {j.artwork?.thumb && (
                  <a
                    href={j.artwork.proof_pdf}
                    target="_blank"
                    rel="noreferrer"
                    aria-label={`See the design of ${j.number}`}
                  >
                    <img
                      src={j.artwork.thumb}
                      alt=""
                      loading="lazy"
                      className="h-24 w-32 shrink-0 rounded-md border border-rule bg-white object-contain"
                    />
                  </a>
                )}
                <div className="min-w-0 flex-1">
                  <p className="text-sm text-quiet">
                    {j.number}
                    {j.machine && `, ${MACHINES[j.machine]}`}
                  </p>
                  <h2 className="text-2xl">{j.title}</h2>
                  <p className="text-lg">
                    <strong className="font-bold">
                      {j.quantity} {j.quantity === 1 ? 'piece' : 'pieces'}
                    </strong>
                    , {j.customer.company_name || j.customer.name}
                  </p>
                  <p className="mt-1.5 flex flex-wrap items-center gap-2">
                    <Deadline iso={j.due_at} done={done} />
                    {j.due_at && <span className="text-sm">{when(j.due_at)}</span>}
                  </p>
                </div>
              </div>
              {j.specs && <p className="rounded-lg bg-bench p-4 whitespace-pre-line">{j.specs}</p>}
              <div className="flex flex-wrap gap-2">
                {j.artwork?.print_pdf && (
                  <a className="btn" href={j.artwork.print_pdf} target="_blank" rel="noreferrer">
                    <FileDown size={18} />
                    Print PDF
                  </a>
                )}
                {j.artwork?.print_svg && (
                  <a className="btn" href={j.artwork.print_svg}>
                    <FileDown size={18} />
                    Layered SVG
                  </a>
                )}
                {j.files.map(f => (
                  <a key={f.url} className="btn max-w-full" href={f.url} target="_blank" rel="noreferrer">
                    <span className="truncate">{f.name}</span>
                  </a>
                ))}
              </div>
              {j.artwork && j.artwork.status !== 'approved' && (
                <p className="rounded-md bg-stop-tint p-3 font-semibold text-stop">
                  The customer has not approved the newest design. Ask the designer before you start.
                </p>
              )}
              {done ? (
                <button
                  className="btn"
                  disabled={busy}
                  onClick={() => move(j, 'approved_production', 'is back on the machine')}
                >
                  <Undo2 size={18} />
                  Not finished, put it back
                </button>
              ) : (
                <button
                  className="btn btn-go min-h-14 text-lg"
                  disabled={busy}
                  onClick={() => move(j, 'ready_pickup', 'is finished. The counter will tell the customer.')}
                >
                  <Check size={22} />
                  Finished
                </button>
              )}
            </li>
          ))}
        </ul>
      </State>
    </div>
  )
}
