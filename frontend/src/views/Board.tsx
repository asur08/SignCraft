import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  MouseSensor,
  pointerWithin,
  rectIntersection,
  TouchSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type CollisionDetection,
  type DragEndEvent,
} from '@dnd-kit/core'
import { BadgeCheck, Clock, Hourglass, PackageCheck, Plus, RotateCcw } from 'lucide-react'
import { api, day, inr, MACHINES, personOf, STAGES, stageName, when, type Job } from '../lib/api'
import { takeShared, type Shared } from '../lib/shared'
import { State, usePages, useSettled, useToast } from '../components/ui'
import { useMe } from '../components/Shell'
import JobDrawer from '../components/JobDrawer'
import NewJob from '../components/NewJob'
import DeliverDialog from '../components/DeliverDialog'
import ReadyDialog from '../components/ReadyDialog'
import NoProof from '../components/NoProof'
import TodayList from '../components/TodayList'
import Machine from './Machine'
import { EnquiryStrip, ShareOrderForm } from '../components/Enquiries'

const FOUR_HOURS = 4 * 3600_000
const FILTERS = { '': 'All', due: 'Due today', unpaid: 'Unpaid', delivered: 'Delivered' }

const SHORT: Record<string, string> = {
  new: 'New',
  designing: 'Design',
  proof_sent: 'Proof',
  approved_production: 'Machine',
  ready_pickup: 'Ready',
}

// The delivered zone floats over the columns, so it wins when the pointer is on both.
const collide: CollisionDetection = args => {
  const hits = pointerWithin(args),
    zone = hits.find(h => h.id === 'delivered')
  return zone ? [zone] : hits.length ? hits : rectIntersection(args)
}

export default function Board() {
  return useMe().user.role === 'machine_operator' ? <Machine /> : <ShopFloor />
}

function ShopFloor() {
  const q = useQuery({ queryKey: ['jobs'], queryFn: () => api<Job[]>('/jobs'), refetchInterval: 10000 })
  const [params, setParams] = useSearchParams(),
    location = useLocation(),
    navigate = useNavigate()
  const [shared, setShared] = useState<Shared | null>(null),
    [again, setAgain] = useState<Job | null>(null),
    [unproved, setUnproved] = useState<Job | null>(null)
  const [readying, setReadying] = useState<Job | null>(null),
    [tab, setTab] = useState<string>(STAGES[0].id),
    [words, setWords] = useState('')
  const owed = useQuery({
    queryKey: ['jobs', 'owed'],
    queryFn: () => api<Job[]>('/jobs?owed=1'),
    enabled: params.get('only') === 'unpaid',
  })
  const adding = params.has('new'),
    [sharing, setSharing] = useState(false),
    [dragging, setDragging] = useState<Job | null>(null),
    [delivering, setDelivering] = useState<Job | null>(null)
  const toast = useToast(),
    qc = useQueryClient(),
    me = useMe()
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 180, tolerance: 8 } }),
    useSensor(KeyboardSensor),
  )
  const machine = params.get('machine') ?? '',
    only = params.get('only') ?? '',
    open = params.get('job')
  const set = (k: string, v: string) =>
    setParams(
      p => {
        const n = new URLSearchParams(p)
        v ? n.set(k, v) : n.delete(k)
        return n
      },
      { replace: true },
    )

  // A box opened here is a step in history, so the phone's Back button closes it and stays on the board.
  const openBox = (k: string, v: string) =>
    setParams(
      p => {
        const n = new URLSearchParams(p)
        n.set(k, v)
        return n
      },
      { state: { box: true } },
    )
  const closeBox = (k: string) => (location.state?.box ? navigate(-1) : set(k, ''))

  // Someone pressed Share in WhatsApp and chose SignCraft.
  const incoming = params.has('share')
  useEffect(() => {
    if (!incoming) return
    set('share', '')
    takeShared().then(
      got => (got ? setShared(got) : toast('Nothing arrived. Share the file once more.', true)),
      () => toast('Nothing arrived. Share the file once more.', true),
    )
  }, [incoming])

  const endOfDay = new Date().setHours(23, 59, 59)
  const jobs = (q.data ?? []).filter(
    j =>
      (!machine || j.machine === machine) &&
      (only !== 'due' || (j.due_at && +new Date(j.due_at) <= endOfDay)) &&
      (only !== 'unpaid' || Number(j.balance) > 0),
  )

  const drop = async (e: DragEndEvent) => {
    const job = e.active.data.current?.job as Job,
      to = (e.over?.id as string | undefined)?.replace('tab-', '')
    setDragging(null)
    if (!to || to === job.status) return
    if (to === 'delivered') return setDelivering(job)
    if (to === 'ready_pickup' && !job.ready_sent_at) return setReadying(job)
    if (to === 'proof_sent' && job.artwork?.status !== 'pending') return setUnproved(job)
    const before = qc.getQueryData<Job[]>(['jobs'])
    qc.setQueryData<Job[]>(['jobs'], l => l?.map(j => (j.id === job.id ? { ...j, status: to } : j)))
    try {
      await api(`/jobs/${job.id}/move`, { json: { status: to } })
    } catch (err) {
      qc.setQueryData(['jobs'], before)
      toast((err as Error).message, true)
    }
    qc.invalidateQueries()
  }

  return (
    <div className="page flex min-h-full max-w-none flex-col md:px-6">
      <header className="mb-5 flex flex-wrap items-center gap-2">
        <h1 className="mr-auto">Shop floor board</h1>
        <div role="group" aria-label="Show" className="segmented max-md:order-1">
          {Object.entries(FILTERS).map(([k, v]) => (
            <button key={k} aria-pressed={only === k} onClick={() => set('only', k)}>
              {v}
            </button>
          ))}
        </div>
        <select
          className="field w-auto max-md:order-1 max-md:flex-1"
          aria-label="Machine"
          value={machine}
          onChange={e => set('machine', e.target.value)}
        >
          <option value="">All machines</option>
          {Object.entries(MACHINES).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <input
          type="search"
          className="field max-md:order-2 md:w-48"
          aria-label="Search jobs"
          placeholder="Name, phone or job no."
          value={words}
          onChange={e => setWords(e.target.value)}
        />
        <button className="btn btn-main" onClick={() => openBox('new', '1')}>
          <Plus size={18} />
          New job
        </button>
      </header>
      {me.user.role === 'owner' && <Setup onShare={() => setSharing(true)} />}
      {['owner', 'counter_staff'].includes(me.user.role) && <TodayList onOpen={id => openBox('job', id)} />}
      <EnquiryStrip />
      {only === 'unpaid' && (
        <Owed
          jobs={(owed.data ?? []).filter(j => !machine || j.machine === machine)}
          onOpen={id => openBox('job', id)}
        />
      )}
      {words.trim().length >= 2 ? (
        <Found words={words.trim()} onOpen={id => openBox('job', id)} />
      ) : only === 'delivered' ? (
        <Delivered machine={machine} onOpen={id => openBox('job', id)} />
      ) : (
        <State q={q}>
          <DndContext
            sensors={sensors}
            collisionDetection={collide}
            onDragStart={e => setDragging(e.active.data.current?.job)}
            onDragCancel={() => setDragging(null)}
            onDragEnd={drop}
          >
            <nav
              aria-label="Stages"
              className="sticky top-0 z-10 -mx-4 mb-1 grid grid-cols-5 gap-1 bg-bench px-4 py-2 md:hidden"
            >
              {STAGES.map(s => (
                <Tab
                  key={s.id}
                  stage={s}
                  on={tab === s.id}
                  count={jobs.filter(j => j.status === s.id).length}
                  onPick={() => setTab(s.id)}
                />
              ))}
            </nav>
            <div className="grid flex-1 gap-3 md:auto-cols-[minmax(11rem,1fr)] md:grid-flow-col md:overflow-x-auto">
              {STAGES.map(s => (
                <Column
                  key={s.id}
                  stage={s}
                  shown={tab === s.id}
                  jobs={jobs.filter(j => j.status === s.id)}
                  onOpen={id => openBox('job', id)}
                />
              ))}
            </div>
            <DeliveredZone active={!!dragging} />
            <DragOverlay dropAnimation={null}>{dragging && <Card job={dragging} lifted />}</DragOverlay>
          </DndContext>
        </State>
      )}
      {open && (
        <JobDrawer
          id={open}
          onClose={() => closeBox('job')}
          onDeliver={j => {
            set('job', '')
            setDelivering(j)
          }}
          onAgain={j => {
            set('job', '')
            setAgain(j)
          }}
        />
      )}
      {(adding || shared) && (
        <NewJob
          shared={shared ?? undefined}
          onClose={() => {
            setShared(null)
            if (adding) closeBox('new')
          }}
        />
      )}
      {again && <NewJob copy={again} onClose={() => setAgain(null)} />}
      {unproved && <NoProof job={unproved} onClose={() => setUnproved(null)} />}
      {readying && <ReadyDialog job={readying} onClose={() => setReadying(null)} />}
      {sharing && <ShareOrderForm onClose={() => setSharing(false)} />}
      {delivering && <DeliverDialog job={delivering} onClose={() => setDelivering(null)} />}
    </div>
  )
}

/** Goods are out and money is not in. These jobs have left the board, so they would be forgotten here. */
function Owed({ jobs, onOpen }: { jobs: Job[]; onOpen: (id: string) => void }) {
  if (!jobs.length) return null
  return (
    <section className="panel mb-4" aria-label="Delivered, payment due">
      <h2 className="mb-1">Delivered, payment due</h2>
      <ul className="divide-y divide-rule">
        {jobs.map(j => (
          <li key={j.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
            <p className="min-w-0 flex-1 basis-56">
              <span className="font-semibold">{j.title}</span>
              <span className="block text-sm text-quiet">
                {j.number}, {j.customer.company_name || j.customer.name}
              </span>
            </p>
            <span className="text-lg font-bold text-stop tabular-nums">{inr(j.balance)}</span>
            <button className="btn" aria-label={`Receive payment for ${j.number}`} onClick={() => onOpen(j.id)}>
              Receive payment
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

/** Phones show one stage at a time. A held card can be dropped on another stage's name. */
function Tab({
  stage,
  on,
  count,
  onPick,
}: {
  stage: (typeof STAGES)[number]
  on: boolean
  count: number
  onPick: () => void
}) {
  const { setNodeRef, isOver } = useDroppable({ id: `tab-${stage.id}` })
  return (
    <button
      ref={setNodeRef}
      data-stage={stage.id}
      aria-pressed={on}
      aria-label={`${stage.label}, ${count} jobs`}
      onClick={onPick}
      className={`plate grid min-h-12 content-center rounded-md text-center text-xs leading-tight font-semibold ${isOver ? 'outline-3 outline-ink' : on ? 'outline-3 outline-accent' : ''}`}
    >
      <span className="text-lg leading-none font-bold tabular-nums">{count}</span>
      {SHORT[stage.id]}
    </button>
  )
}

/** Everything handed over, newest first. */
function Delivered({ machine, onOpen }: { machine: string; onOpen: (id: string) => void }) {
  const { q, rows, more } = usePages<Job>(['jobs', 'delivered'], '/jobs?list=delivered')
  const jobs = rows.filter(j => !machine || j.machine === machine)
  return (
    <State q={q}>
      <section className="panel" aria-label="Delivered jobs">
        {!jobs.length && <p>No delivered jobs here yet.</p>}
        <Rows jobs={jobs} onOpen={onOpen} />
        {more}
      </section>
    </State>
  )
}

function Rows({ jobs, onOpen }: { jobs: Job[]; onOpen: (id: string) => void }) {
  return (
    <ul className="divide-y divide-rule">
      {jobs.map(j => (
        <li key={j.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
          <p className="min-w-0 flex-1 basis-56">
            <span className="font-semibold">{j.title}</span>
            <span className="block text-sm text-quiet">
              {j.number}, {personOf(j)}, {stageName(j.status)}
              {j.due_at && `, due ${day(j.due_at)}`}
            </span>
          </p>
          <Money job={j} />
          <button className="btn" aria-label={`Open ${j.number}`} onClick={() => onOpen(j.id)}>
            Open
          </button>
        </li>
      ))}
    </ul>
  )
}

function Found({ words, onOpen }: { words: string; onOpen: (id: string) => void }) {
  const settled = useSettled(words)
  const q = useQuery({
    queryKey: ['jobs', 'search', settled],
    queryFn: () => api<Job[]>(`/jobs?search=${encodeURIComponent(settled)}`),
  })
  return (
    <State q={q}>
      <section className="panel" aria-label="Search results">
        {!q.data?.length && <p>No job matches “{settled}”.</p>}
        <Rows jobs={q.data ?? []} onOpen={onOpen} />
        {q.data?.length === 30 && <p className="mt-2 text-sm text-quiet">Only the newest 30 are shown. Type more.</p>}
      </section>
    </State>
  )
}

function Column({
  stage,
  shown,
  jobs,
  onOpen,
}: {
  stage: (typeof STAGES)[number]
  shown: boolean
  jobs: Job[]
  onOpen: (id: string) => void
}) {
  const { setNodeRef, isOver } = useDroppable({ id: stage.id })
  return (
    <section
      ref={setNodeRef}
      id={`stage-${stage.id}`}
      data-stage={stage.id}
      aria-label={stage.label}
      className={`min-h-[60dvh] flex-col rounded-lg pb-4 transition-colors md:flex md:max-h-[calc(100dvh-10rem)] ${shown ? 'flex' : 'hidden'} ${isOver ? 'bg-fill-strong' : ''}`}
    >
      <header className="plate mb-2 flex min-h-11 items-center gap-2 rounded-md px-3">
        <h2 className="min-w-0 py-1 text-base leading-tight md:max-[85rem]:text-sm" title={stage.label}>
          {stage.label}
        </h2>
        <span className="ml-auto text-xl font-bold tabular-nums">{jobs.length}</span>
      </header>
      {jobs.length ? (
        <ul className="flex min-h-0 flex-col gap-2 md:overflow-y-auto">
          {jobs.map(j => (
            <li key={j.id}>
              <Draggable job={j} onOpen={onOpen} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="rounded-lg border border-dashed border-edge p-4 text-center text-sm text-quiet">No jobs here</p>
      )}
    </section>
  )
}

/** Always mounted so dnd-kit can measure it; only shown while a card is held. */
function DeliveredZone({ active }: { active: boolean }) {
  const { setNodeRef, isOver } = useDroppable({ id: 'delivered', disabled: !active })
  return (
    <div
      ref={setNodeRef}
      aria-hidden={!active}
      className={`pointer-events-none bg-surface fixed bottom-[calc(var(--tabs)+1.25rem)] left-1/2 z-10 flex w-[min(90vw,34rem)] -translate-x-1/2 items-center justify-center gap-2 rounded-xl border-2 border-dashed p-5 font-semibold shadow-lift transition-opacity ${active ? 'opacity-100' : 'opacity-0'} ${isOver ? 'border-go text-go' : 'border-edge'}`}
    >
      <PackageCheck size={20} />
      Drop here when delivered
    </div>
  )
}

function Draggable({ job, onOpen }: { job: Job; onOpen: (id: string) => void }) {
  const { setNodeRef, setActivatorNodeRef, listeners, attributes, isDragging } = useDraggable({
    id: job.id,
    data: { job },
  })
  // The activator ref keeps Enter on the title opening the job instead of starting a drag.
  return (
    <div
      ref={el => {
        setNodeRef(el)
        setActivatorNodeRef(el)
      }}
      {...listeners}
      {...attributes}
      role="group"
      aria-label={`${job.number} ${job.title}`}
      className="rounded-lg"
      style={{ opacity: isDragging ? 0.35 : 1, touchAction: 'manipulation' }}
    >
      <Card job={job} onOpen={() => onOpen(job.id)} />
    </div>
  )
}

/** A new shop's short list. It goes away when everything is done. */
function Setup({ onShare }: { onShare: () => void }) {
  const q = useQuery({
    queryKey: ['setup'],
    queryFn: () => api<{ key: string; done: boolean; text: string }[]>('/setup'),
  })
  const left = q.data?.filter(t => !t.done) ?? [],
    to: Record<string, string> = { prices: '/rates', upi: '/settings#shop', address: '/settings#shop' }
  if (!left.length) return null
  return (
    <section className="panel mb-4">
      <h2 className="mb-2">Finish setting up your shop</h2>
      <ul className="group-list">
        {left.map(t => (
          <li key={t.key} className="flex items-center justify-between gap-3">
            <span>{t.text}</span>
            {to[t.key] && (
              <Link className="btn" to={to[t.key]}>
                Open
              </Link>
            )}
          </li>
        ))}
        <li className="flex items-center justify-between gap-3">
          <span>Share your order link with customers</span>
          <button className="btn" onClick={onShare}>
            Share
          </button>
        </li>
      </ul>
    </section>
  )
}

export function Deadline({ iso, done }: { iso: string | null; done?: boolean }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 30000)
    return () => clearInterval(t)
  }, [])
  if (!iso) return <span className="pill bg-fill text-quiet">No date</span>
  const left = +new Date(iso) - now,
    abs = Math.abs(left),
    h = Math.floor(abs / 3600_000),
    m = Math.floor((abs % 3600_000) / 60000)
  const span = h >= 48 ? `${Math.floor(h / 24)} days` : h ? `${h}h ${m}m` : `${m}m`
  const urgent = left < FOUR_HOURS && !done
  return (
    <span title={when(iso)} className={`pill ${urgent ? 'late bg-stop-fill text-white' : 'bg-fill'}`}>
      <Clock size={14} />
      {left < 0 ? `${span} late` : `${span} left`}
    </span>
  )
}

export function Approval({ job }: { job: Job }) {
  const a = job.artwork
  if (!a) return null
  if (a.status === 'approved')
    return (
      <>
        <span className="pill bg-go-tint text-go">
          <BadgeCheck size={14} />
          Approved v{a.version}
        </span>
        {!Number(job.paid) &&
          Number(job.total) > 0 &&
          !['ready_pickup', 'delivered', 'cancelled'].includes(job.status) && (
            <span className="pill bg-wait-tint text-wait">No advance yet</span>
          )}
      </>
    )
  if (a.status === 'changes_requested')
    return (
      <span className="pill bg-stop-tint text-stop">
        <RotateCcw size={14} />
        Revision requested
      </span>
    )
  return (
    <span className="pill bg-wait-tint text-wait">
      <Hourglass size={14} />
      Proof pending v{a.version}
    </span>
  )
}

export function Money({ job }: { job: Job }) {
  if (!Number(job.total)) return <span className="pill bg-wait-tint text-wait">No price yet</span>
  return Number(job.balance) > 0 ? (
    <span className="pill bg-stop-fill text-white">Balance due {inr(job.balance)}</span>
  ) : (
    <span className="pill bg-go-fill text-white">Paid in full</span>
  )
}

/** One job ticket. The money strip turns solid red only at pickup, when an unpaid balance has to stop the handover. */
function Card({ job, lifted, onOpen }: { job: Job; lifted?: boolean; onOpen?: () => void }) {
  const owes = Number(job.balance) > 0,
    ready = job.status === 'ready_pickup',
    priced = Number(job.total) > 0
  return (
    <article
      className={`relative overflow-hidden rounded-lg border bg-surface transition-colors ${lifted ? 'cursor-grabbing border-edge shadow-lift' : 'border-rule hover:border-edge'}`}
    >
      <div className="p-3">
        <p className="flex justify-between gap-2 text-sm text-quiet tabular-nums">
          <span>{job.number}</span>
          {job.machine && <span>{MACHINES[job.machine]}</span>}
        </p>
        <button
          className="mt-0.5 block w-full text-left text-lg leading-snug font-bold text-pretty after:absolute after:inset-0 after:rounded-lg focus-visible:outline-none focus-visible:after:outline-3 focus-visible:after:-outline-offset-3 focus-visible:after:outline-accent"
          title={job.due_at ? `Due ${when(job.due_at)}` : undefined}
          onClick={onOpen}
        >
          {job.title}
        </button>
        <p className="text-quiet">
          {job.contact_name || job.customer.company_name || job.customer.name}
          {job.quantity > 1 && `, ${job.quantity} pcs`}
        </p>
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          <Deadline iso={job.due_at} done={ready} />
          <Approval job={job} />
        </div>
      </div>
      <p
        className={`flex items-center justify-between gap-2 px-3 py-1.5 font-semibold tabular-nums ${!priced ? 'bg-wait-tint text-wait' : !owes ? 'bg-go-tint text-go' : ready ? 'bg-stop-fill text-white' : 'bg-stop-tint text-stop'}`}
      >
        {!priced ? (
          <span>No price yet</span>
        ) : owes ? (
          <>
            <span>Balance due</span>
            <span className="text-lg leading-tight font-bold">{inr(job.balance)}</span>
          </>
        ) : (
          <>
            <span>Paid in full</span>
            <BadgeCheck size={18} />
          </>
        )}
      </p>
    </article>
  )
}
