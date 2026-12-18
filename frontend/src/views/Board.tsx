import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { DndContext, DragOverlay, KeyboardSensor, PointerSensor, pointerWithin, rectIntersection, TouchSensor, useDraggable, useDroppable, useSensor, useSensors, type CollisionDetection, type DragEndEvent } from '@dnd-kit/core'
import { Clock, Link2, PackageCheck, Plus } from 'lucide-react'
import { api, inr, MACHINES, STAGES, when, type Job } from '../lib/api'
import { State, useToast } from '../components/ui'
import JobDrawer from '../components/JobDrawer'
import NewJob from '../components/NewJob'
import DeliverDialog from '../components/DeliverDialog'
import { EnquiryStrip, ShareOrderForm } from '../components/Enquiries'

const FOUR_HOURS = 4 * 3600_000
const FILTERS = { '': 'All', due: 'Due today', unpaid: 'Unpaid balance' }

// The delivered zone floats over the columns, so it wins when the pointer is on both.
const collide: CollisionDetection = args => {
  const hits = pointerWithin(args), zone = hits.find(h => h.id === 'delivered')
  return zone ? [zone] : hits.length ? hits : rectIntersection(args)
}

export default function Board() {
  const q = useQuery({ queryKey: ['jobs'], queryFn: () => api<Job[]>('/jobs'), refetchInterval: 10000 })
  const [params, setParams] = useSearchParams()
  const [adding, setAdding] = useState(false), [sharing, setSharing] = useState(false), [dragging, setDragging] = useState<Job | null>(null), [delivering, setDelivering] = useState<Job | null>(null)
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

  return <div className="page flex min-h-full max-w-none flex-col md:px-6">
    <header className="mb-5 flex flex-wrap items-center gap-2">
      <h1 className="mr-auto">Shop floor</h1>
      <div role="group" aria-label="Show" className="segmented">{Object.entries(FILTERS).map(([k, v]) => <button key={k} aria-pressed={only === k} onClick={() => set('only', k)}>{v}</button>)}</div>
      <select className="field w-auto" aria-label="Machine" value={machine} onChange={e => set('machine', e.target.value)}>
        <option value="">All machines</option>{Object.entries(MACHINES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      <button className="btn" onClick={() => setSharing(true)}><Link2 size={18} />Order form link</button>
      <button className="btn btn-main" onClick={() => setAdding(true)}><Plus size={18} />New job</button>
    </header>
    <EnquiryStrip />
    <State q={q}>
      <DndContext sensors={sensors} collisionDetection={collide} onDragStart={e => setDragging(e.active.data.current?.job)} onDragCancel={() => setDragging(null)} onDragEnd={drop}>
        <div className="-mx-2 grid flex-1 snap-x auto-cols-[minmax(13.5rem,1fr)] grid-flow-col gap-1 overflow-x-auto max-md:auto-cols-[80vw]">
          {STAGES.map(s => <Column key={s.id} stage={s} jobs={jobs.filter(j => j.status === s.id)} onOpen={id => set('job', id)} />)}
        </div>
        <DeliveredZone active={!!dragging} />
        <DragOverlay dropAnimation={null}>{dragging && <Card job={dragging} lifted />}</DragOverlay>
      </DndContext>
    </State>
    {open && <JobDrawer id={open} onClose={() => set('job', '')} onDeliver={setDelivering} />}
    {adding && <NewJob onClose={() => setAdding(false)} />}
    {sharing && <ShareOrderForm onClose={() => setSharing(false)} />}
    {delivering && <DeliverDialog job={delivering} onClose={() => setDelivering(null)} />}
  </div>
}

function Column({ stage, jobs, onOpen }: { stage: typeof STAGES[number]; jobs: Job[]; onOpen: (id: string) => void }) {
  const { setNodeRef, isOver } = useDroppable({ id: stage.id })
  return <section ref={setNodeRef} data-stage={stage.id} aria-label={stage.label} className={`flex min-h-[60dvh] snap-start flex-col rounded-lg px-2 pt-1 pb-4 transition-colors ${isOver ? 'bg-accent-tint' : ''}`}>
    <header className="flex items-center gap-2 px-1 py-2"><i aria-hidden="true" className="size-2.5 shrink-0 rounded-full" style={{ background: stage.color }} />
      <h2 className="min-w-0 truncate text-[15px]" title={stage.label}>{stage.label}</h2><span className="ml-auto text-quiet tabular-nums">{jobs.length}</span></header>
    {jobs.length ? <ul className="flex flex-col gap-2.5">{jobs.map(j => <li key={j.id}><Draggable job={j} onOpen={onOpen} /></li>)}</ul>
      : <p className="rounded-lg border border-dashed border-rule p-4 text-center text-sm text-quiet">No jobs here</p>}
  </section>
}

/** Always mounted so dnd-kit can measure it; only shown while a card is held. */
function DeliveredZone({ active }: { active: boolean }) {
  const { setNodeRef, isOver } = useDroppable({ id: 'delivered', disabled: !active })
  return <div ref={setNodeRef} aria-hidden={!active} className={`glass pointer-events-none fixed bottom-[calc(var(--tabs)+1.25rem)] left-1/2 z-10 flex w-[min(90vw,34rem)] -translate-x-1/2 items-center justify-center gap-2 rounded-xl border-2 border-dashed p-5 font-semibold shadow-lift transition-opacity ${active ? 'opacity-100' : 'opacity-0'} ${isOver ? 'border-go text-go' : 'border-edge'}`}>
    <PackageCheck size={20} />Drop here when delivered</div>
}

function Draggable({ job, onOpen }: { job: Job; onOpen: (id: string) => void }) {
  const { setNodeRef, setActivatorNodeRef, listeners, attributes, isDragging } = useDraggable({ id: job.id, data: { job } })
  // The activator ref keeps Enter on the title opening the job instead of starting a drag.
  return <div ref={el => { setNodeRef(el); setActivatorNodeRef(el) }} {...listeners} {...attributes} role="group" aria-label={`${job.number} ${job.title}`} className="rounded-lg" style={{ opacity: isDragging ? .35 : 1, touchAction: 'manipulation' }}>
    <Card job={job} onOpen={() => onOpen(job.id)} /></div>
}

export function Deadline({ iso, done }: { iso: string | null; done?: boolean }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30000); return () => clearInterval(t) }, [])
  if (!iso) return <span className="pill bg-fill text-quiet">No date</span>
  const left = +new Date(iso) - now, abs = Math.abs(left), h = Math.floor(abs / 3600_000), m = Math.floor(abs % 3600_000 / 60000)
  const span = h >= 48 ? `${Math.floor(h / 24)} days` : h ? `${h}h ${m}m` : `${m}m`
  const urgent = left < FOUR_HOURS && !done
  return <span title={when(iso)} className={`pill ${urgent ? 'late bg-stop-fill text-white' : 'bg-fill'}`}><Clock size={13} />{left < 0 ? `${span} late` : `${span} left`}</span>
}

export function Approval({ job }: { job: Job }) {
  const a = job.artwork
  if (!a) return null
  if (a.status === 'approved') return <span className="pill bg-go-tint text-go">✅ Approved v{a.version}</span>
  if (a.status === 'changes_requested') return <span className="pill bg-stop-tint text-stop">🔄 Revision requested</span>
  return <span className="pill bg-wait-tint text-wait">⏳ Proof pending v{a.version}</span>
}

export function Money({ job }: { job: Job }) {
  return Number(job.balance) > 0 ? <span className="pill bg-stop-fill font-semibold text-white">BALANCE DUE: {inr(job.balance)}</span> : <span className="pill bg-go-fill font-semibold text-white">PAID IN FULL</span>
}

function Card({ job, lifted, onOpen }: { job: Job; lifted?: boolean; onOpen?: () => void }) {
  return <article className={`relative rounded-lg bg-surface p-3 transition-[box-shadow,transform] duration-150 ${lifted ? 'rotate-1 cursor-grabbing shadow-lift' : 'shadow-card hover:shadow-hover'}`}>
    <button className="block w-full text-left leading-snug font-semibold text-pretty after:absolute after:inset-0 after:rounded-lg" title={job.due_at ? `Due ${when(job.due_at)}` : undefined} onClick={onOpen}>{job.title}</button>
    <p className="mt-0.5 text-sm text-quiet">{job.customer.company_name || job.customer.name}{job.quantity > 1 && `, ${job.quantity} pcs`}</p>
    <div className="my-2.5 flex flex-wrap gap-1.5"><Deadline iso={job.due_at} done={job.status === 'ready_pickup'} /><Approval job={job} /><Money job={job} /></div>
    <p className="flex justify-between gap-2 text-[13px] text-quiet tabular-nums"><span>{job.number}</span>{job.machine && <span>{MACHINES[job.machine]}</span>}</p>
  </article>
}
