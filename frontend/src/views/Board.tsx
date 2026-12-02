import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { DndContext, DragOverlay, KeyboardSensor, PointerSensor, TouchSensor, useDraggable, useDroppable, useSensor, useSensors, type DragEndEvent } from '@dnd-kit/core'
import { Clock, Plus } from 'lucide-react'
import { api, inr, MACHINES, STAGES, when, type Job } from '../lib/api'
import { State, useToast } from '../components/ui'
import JobDrawer from '../components/JobDrawer'
import NewJob from '../components/NewJob'
import DeliverDialog from '../components/DeliverDialog'

const FOUR_HOURS = 4 * 3600_000
const FILTERS = { due: 'Due today', unpaid: 'Unpaid balance' }

export default function Board() {
  const q = useQuery({ queryKey: ['jobs'], queryFn: () => api<Job[]>('/jobs'), refetchInterval: 10000 })
  const [params, setParams] = useSearchParams()
  const [adding, setAdding] = useState(false), [dragging, setDragging] = useState<Job | null>(null), [delivering, setDelivering] = useState<Job | null>(null)
  const toast = useToast(), qc = useQueryClient()
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 180, tolerance: 8 } }), useSensor(KeyboardSensor))
  const machine = params.get('machine') ?? '', only = params.get('only') ?? '', open = params.get('job')
  const set = (k: string, v: string) => setParams(p => { const n = new URLSearchParams(p); v ? n.set(k, v) : n.delete(k); return n }, { replace: true })

  const endOfDay = new Date().setHours(23, 59, 59)
  const jobs = (q.data ?? []).filter(j => (!machine || j.machine === machine)
    && (only !== 'due' || (j.due_at && +new Date(j.due_at) <= endOfDay)) && (only !== 'unpaid' || Number(j.balance) > 0))

  const drop = async (e: DragEndEvent) => {
    const job = e.active.data.current?.job as Job, to = e.over?.id as string | undefined
    setDragging(null)
    if (!to || to === job.status) return
    if (to === 'delivered') return setDelivering(job)
    const before = qc.getQueryData<Job[]>(['jobs'])
    qc.setQueryData<Job[]>(['jobs'], l => l?.map(j => j.id === job.id ? { ...j, status: to } : j))
    try {
      await api(`/jobs/${job.id}/move`, { json: { status: to } })
      if (to === 'ready_pickup') toast(Number(job.balance) > 0 ? `WhatsApp sent with a UPI link for ${inr(job.balance)}` : 'WhatsApp pickup message sent')
    } catch (err) { qc.setQueryData(['jobs'], before); toast((err as Error).message, true) }
    qc.invalidateQueries()
  }

  return <div className="flex h-full flex-col p-3 md:p-5">
    <header className="mb-4 flex flex-wrap items-center gap-2">
      <h1 className="mr-auto">Shop floor</h1>
      <select className="field w-auto" aria-label="Machine" value={machine} onChange={e => set('machine', e.target.value)}>
        <option value="">All machines</option>{Object.entries(MACHINES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      {Object.entries(FILTERS).map(([k, v]) => <button key={k} aria-pressed={only === k} className={`btn ${only === k ? 'btn-main' : ''}`} onClick={() => set('only', only === k ? '' : k)}>{v}</button>)}
      <button className="btn btn-main" onClick={() => setAdding(true)}><Plus size={18} />New job</button>
    </header>
    <State q={q}>
      <DndContext sensors={sensors} onDragStart={e => setDragging(e.active.data.current?.job)} onDragCancel={() => setDragging(null)} onDragEnd={drop}>
        <div className="grid flex-1 snap-x auto-cols-[minmax(13.5rem,1fr)] grid-flow-col gap-px overflow-x-auto rounded-lg border border-rule bg-rule">
          {STAGES.map(s => <Column key={s.id} stage={s} jobs={jobs.filter(j => j.status === s.id)} onOpen={id => set('job', id)} />)}
        </div>
        <DeliveredZone active={!!dragging} />
        <DragOverlay dropAnimation={null}>{dragging && <Card job={dragging} lifted />}</DragOverlay>
      </DndContext>
    </State>
    {open && <JobDrawer id={open} onClose={() => set('job', '')} onDeliver={setDelivering} />}
    {adding && <NewJob onClose={() => setAdding(false)} />}
    {delivering && <DeliverDialog job={delivering} onClose={() => setDelivering(null)} />}
  </div>
}

function Column({ stage, jobs, onOpen }: { stage: typeof STAGES[number]; jobs: Job[]; onOpen: (id: string) => void }) {
  const { setNodeRef, isOver } = useDroppable({ id: stage.id })
  return <section ref={setNodeRef} data-stage={stage.id} aria-label={stage.label} className={`flex min-h-[60dvh] snap-start flex-col ${isOver ? 'bg-white' : 'bg-bench'}`}>
    <div aria-hidden="true" className="h-3" style={{ background: stage.color }} />
    <header className="flex items-baseline justify-between px-3 py-2"><h2 className="text-base">{stage.label}</h2><span className="font-bold tabular-nums">{jobs.length}</span></header>
    <ul className="flex flex-col gap-2 px-2 pb-4">{jobs.map(j => <li key={j.id}><Draggable job={j} onOpen={onOpen} /></li>)}</ul>
  </section>
}

function DeliveredZone({ active }: { active: boolean }) {
  const { setNodeRef, isOver } = useDroppable({ id: 'delivered' })
  return <div ref={setNodeRef} className={`mt-3 rounded-lg border-2 border-dashed p-4 text-center font-semibold ${isOver ? 'border-go bg-white text-go' : active ? 'border-slate-500' : 'border-rule text-quiet'}`}>Drop here when delivered</div>
}

function Draggable({ job, onOpen }: { job: Job; onOpen: (id: string) => void }) {
  const { setNodeRef, listeners, attributes, isDragging } = useDraggable({ id: job.id, data: { job } })
  return <div ref={setNodeRef} {...listeners} {...attributes} role="group" aria-label={`${job.number} ${job.title}`} style={{ opacity: isDragging ? .35 : 1, touchAction: 'manipulation' }}>
    <Card job={job} onOpen={() => onOpen(job.id)} /></div>
}

export function Deadline({ iso, done }: { iso: string | null; done?: boolean }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30000); return () => clearInterval(t) }, [])
  if (!iso) return <span className="pill bg-bench text-quiet">No date</span>
  const left = +new Date(iso) - now, abs = Math.abs(left), h = Math.floor(abs / 3600_000), m = Math.floor(abs % 3600_000 / 60000)
  const span = h >= 48 ? `${Math.floor(h / 24)} days` : h ? `${h}h ${m}m` : `${m}m`
  const urgent = left < FOUR_HOURS && !done
  return <span title={when(iso)} className={`pill ${urgent ? 'late bg-stop text-white' : 'bg-bench'}`}><Clock size={13} />{left < 0 ? `${span} late` : `${span} left`}</span>
}

export function Approval({ job }: { job: Job }) {
  const a = job.artwork
  if (!a) return null
  if (a.status === 'approved') return <span className="pill bg-emerald-100 text-go">✅ Approved v{a.version}</span>
  if (a.status === 'changes_requested') return <span className="pill bg-red-100 text-stop">🔄 Revision requested</span>
  return <span className="pill bg-amber-100 text-wait">⏳ Proof pending v{a.version}</span>
}

export function Money({ job }: { job: Job }) {
  return Number(job.balance) > 0 ? <span className="pill bg-stop text-white">BALANCE DUE: {inr(job.balance)}</span> : <span className="pill bg-go text-white">PAID IN FULL</span>
}

function Card({ job, lifted, onOpen }: { job: Job; lifted?: boolean; onOpen?: () => void }) {
  return <article className={`rounded-md border border-slate-300 bg-white p-3 ${lifted ? 'rotate-1 shadow-xl' : 'hover:border-slate-600'}`}>
    <div className="mb-1.5 flex items-center justify-between gap-2 text-sm"><span className="font-bold tabular-nums">{job.number}</span>
      {job.machine && <span className="text-quiet">{MACHINES[job.machine]}</span>}</div>
    <button className="block w-full text-left leading-snug font-semibold hover:underline" onClick={onOpen}>{job.title}</button>
    <p className="mb-2 text-sm text-quiet">{job.customer.company_name || job.customer.name}{job.quantity > 1 && `, ${job.quantity} pcs`}</p>
    <div className="flex flex-wrap gap-1.5"><Deadline iso={job.due_at} done={job.status === 'ready_pickup'} /><Approval job={job} /><Money job={job} /></div>
  </article>
}
