import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { ArrowUp, ChevronLeft, FileText, MessageSquare, User } from 'lucide-react'
import { api, GST_RATES, inr, MODES, tel, when, type Me, type Quote, type RateItem } from '../lib/api'
import SendMessage from '../components/SendMessage'
import { Dialog, Empty, Field, formObject, Select, useAction, usePages, useSettled } from '../components/ui'
import { useMe } from '../components/Shell'

/** The person a price is for. `chat` is the conversation it came from, so the answer stays in it. */
type Who = { customer_name: string; phone: string; chat?: string }

export default function Quotes() {
  const [who, setWho] = useState<Who | null>(null)
  return (
    <div className="page">
      <h1 className="mb-5">Chats and estimates</h1>
      <div className="grid items-start gap-4 xl:grid-cols-[3fr_2fr]">
        <Inbox onPrice={setWho} />
        <Calculator key={who?.chat ?? ''} from={who} onDone={() => setWho(null)} />
      </div>
      <QuoteList />
    </div>
  )
}

/** Without a connected WhatsApp nothing has gone out yet, so do not say it has. */
const sent = (me: Me, done: string) => (me.tenant.whatsapp_manual ? 'Saved. Send it from the bar at the top.' : done)

type Session = {
  phone: string
  name: string
  state: string
  last_at: string
  needs_reply: boolean
  hidden_number: boolean
  contact_phone: string
  quote: { id: string; number: string; total: string; status: string; lines: string[] } | null
}
type Msg = {
  id: string
  direction: string
  body: string
  at: string
  status: string
  error: string
  saving: boolean
  document: string
  filename: string
  buttons: { id: string; title: string }[]
}
const stateLabel = (s: Session) =>
  s.needs_reply
    ? 'Needs you'
    : ({ human: 'With staff', quoted: 'Price sent', ordered: 'Ordered' }[s.state] ?? 'Bot is asking')
/** Some customers use a WhatsApp username, so there is no number to show. */
const nameOf = (s: Session) => s.name || (s.hidden_number ? 'Number hidden' : tel(s.phone))
const numberOf = (s: Session) =>
  !s.hidden_number ? tel(s.phone) : s.contact_phone ? tel(s.contact_phone) : 'Number hidden'

function Inbox({ onPrice }: { onPrice: (w: Who) => void }) {
  const me = useMe(),
    { run, busy } = useAction(),
    staff = me.user.role !== 'machine_operator'
  const list = useQuery({ queryKey: ['inbox'], queryFn: () => api<Session[]>('/inbox'), refetchInterval: 5000 })
  // The open chat is in the address, so an alert can point at it.
  const [params, setParams] = useSearchParams(),
    phone = params.get('chat') ?? '',
    setPhone = (v: string) => setParams(v ? { chat: v } : {}, { replace: true })
  const price = (s: Session) => {
    onPrice({ customer_name: s.name, phone: s.hidden_number ? s.contact_phone : s.phone, chat: s.phone })
    setTimeout(() => document.getElementById('estimate')?.scrollIntoView({ behavior: 'smooth' }), 50)
  }
  const thread = useQuery({
    queryKey: ['thread', phone],
    queryFn: () => api<Msg[]>(`/inbox/${encodeURIComponent(phone)}`),
    enabled: !!phone,
    refetchInterval: 4000,
  })
  const chat = list.data?.find(s => s.phone === phone),
    at = `/inbox/${encodeURIComponent(phone)}`
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = end.current
    if (el) el.scrollTop = el.scrollHeight
  }, [thread.data?.length, phone, chat?.needs_reply, chat?.quote?.status])
  const simulate = async (d: Record<string, string>) => {
    if ((await run(() => api('/sandbox/whatsapp', { json: d }))) === undefined) return
    if (/^[A-Z]{2}\./.test(d.phone)) return setPhone(d.phone)
    const digits = d.phone.replace(/\D/g, '')
    setPhone(digits.length === 10 ? '+91' + digits : '+' + digits)
  }
  const buttonsOf = thread.data?.filter(m => m.direction === 'out').at(-1)?.buttons ?? []
  return (
    <section className="overflow-hidden rounded-lg border border-rule bg-surface" aria-label="WhatsApp inbox">
      <div className="grid md:h-[34rem] md:grid-cols-[15rem_1fr]">
        <div className={`flex min-h-0 min-w-0 flex-col border-rule md:border-r ${phone ? 'max-md:hidden' : ''}`}>
          <h2 className="px-4 pt-4 pb-2">WhatsApp</h2>
          <ul className="grid grid-cols-[minmax(0,1fr)] content-start gap-0.5 overflow-y-auto p-2">
            {!list.data?.length && (
              <li>
                <Empty icon={MessageSquare}>New customer messages show up here.</Empty>
              </li>
            )}
            {list.data?.map(s => (
              <li key={s.phone}>
                <button
                  onClick={() => setPhone(s.phone)}
                  aria-pressed={phone === s.phone}
                  className={`flex w-full items-center gap-3 rounded-md p-2 text-left transition-colors ${phone === s.phone ? 'bg-fill' : 'hover:bg-fill'}`}
                >
                  <Avatar name={s.name} />
                  <span className="min-w-0">
                    <span className="block truncate font-semibold">{nameOf(s)}</span>
                    <span className={`text-sm ${s.needs_reply ? 'pill bg-stop-fill text-white' : 'text-quiet'}`}>
                      {stateLabel(s)}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
        <div className={`flex min-h-72 min-w-0 flex-col md:min-h-0 ${phone ? '' : 'max-md:hidden'}`}>
          {!phone ? (
            <div className="m-auto">
              <Empty icon={MessageSquare}>Choose a conversation to read it and reply.</Empty>
            </div>
          ) : (
            <>
              <div className="flex min-h-13 flex-wrap items-center gap-x-1 gap-y-1 border-b border-rule px-4 py-1 max-md:pl-1">
                <button
                  className="btn btn-icon md:hidden"
                  aria-label="Back to conversations"
                  onClick={() => setPhone('')}
                >
                  <ChevronLeft size={22} />
                </button>
                <p className="min-w-0 flex-1 basis-44 leading-tight font-bold break-words">
                  {chat ? nameOf(chat) : tel(phone)}
                  {chat?.name && <span className="block text-sm font-normal text-quiet">{numberOf(chat)}</span>}
                </p>
                {staff && chat && (
                  <button className="btn px-3" onClick={() => price(chat)}>
                    Make price
                  </button>
                )}
                {staff && chat?.needs_reply && (
                  <button
                    className="btn px-3"
                    disabled={busy}
                    onClick={() => run(() => api(`${at}/answered`, { json: {} }), 'Marked as answered')}
                  >
                    Answered
                  </button>
                )}
                {staff && chat && ['human', 'quoted', 'ordered'].includes(chat.state) && (
                  <button
                    className="btn btn-plain px-2"
                    disabled={busy}
                    onClick={() => run(() => api(`${at}/bot`, { json: {} }), 'The bot will answer the next message')}
                  >
                    Back to bot
                  </button>
                )}
              </div>
              <div
                ref={end}
                tabIndex={0}
                role="log"
                aria-label="Messages"
                className="flex flex-1 flex-col gap-2 overflow-y-auto p-4 max-md:max-h-[55dvh]"
              >
                {thread.data?.map(m => {
                  const mine = m.direction !== 'in'
                  return (
                    <div
                      key={m.id}
                      className={`max-w-[85%] rounded-lg px-3.5 py-2 break-words whitespace-pre-line ${mine ? 'self-end bg-accent-fill text-white' : 'self-start bg-fill'}`}
                    >
                      {m.body}
                      {m.document && <Attachment m={m} />}
                      {m.saving && <p className="mt-1 text-sm">Saving this file…</p>}
                      {m.buttons.length > 0 && (
                        <p className="mt-1 text-sm">Buttons: {m.buttons.map(b => b.title).join(', ')}</p>
                      )}
                      <span className={`mt-0.5 block text-xs ${mine ? '' : 'text-quiet'}`}>
                        {when(m.at)}
                        {
                          {
                            queued: ', sending',
                            delivered: ', delivered',
                            read: ', read',
                            manual: ', not sent yet',
                            by_hand: ', sent by you',
                            not_sent: ', not sent',
                            unsure: ', we are not sure it was sent',
                          }[m.status]
                        }
                      </span>
                      {m.status === 'unsure' && (
                        <div role="alert" className="mt-1.5 rounded-md bg-wait-tint px-2.5 py-2 text-sm text-wait">
                          <p>WhatsApp did not answer. Did the customer get it?</p>
                          <div className="mt-1.5 flex flex-wrap gap-2 text-ink">
                            <button
                              className="btn px-3"
                              disabled={busy}
                              onClick={() =>
                                run(() => api(`/inbox/messages/${m.id}/arrived`, { json: {} }), 'Marked as sent')
                              }
                            >
                              Yes, it arrived
                            </button>
                            <button
                              className="btn px-3"
                              disabled={busy}
                              onClick={() =>
                                run(() => api(`/inbox/messages/${m.id}/retry`, { json: {} }), 'Sending again')
                              }
                            >
                              No, send again
                            </button>
                          </div>
                        </div>
                      )}
                      {m.error && (
                        <p role="alert" className="mt-1.5 rounded-md bg-stop-tint px-2.5 py-1.5 text-sm text-stop">
                          {mine ? 'Not delivered: ' : 'Problem: '}
                          {m.error}.
                          {m.status === 'failed' && (
                            <button
                              className="ml-1 inline-flex min-h-11 items-center font-semibold underline"
                              disabled={busy}
                              onClick={() =>
                                run(() => api(`/inbox/messages/${m.id}/retry`, { json: {} }), 'Sending again')
                              }
                            >
                              Try again
                            </button>
                          )}
                        </p>
                      )}
                    </div>
                  )
                })}
              </div>
              {staff && chat?.quote?.status === 'draft' && (
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-rule bg-accent-tint p-3">
                  <div className="min-w-0 flex-1 basis-48">
                    <p>
                      <span className="text-xl font-bold tabular-nums">{inr(chat.quote.total)}</span>{' '}
                      <span className="text-sm">not sent yet</span>
                    </p>
                    {chat.quote.lines.map(l => (
                      <p key={l} className="text-sm">
                        {l}
                      </p>
                    ))}
                  </div>
                  <button
                    className="btn btn-main"
                    disabled={busy}
                    onClick={() =>
                      run(() => api(`/quotes/${chat.quote!.id}/send`, { json: {} }), sent(me, 'Price sent'))
                    }
                  >
                    Send this price
                  </button>
                </div>
              )}
              {staff && (
                <form
                  className="flex gap-2 border-t border-rule p-3"
                  onSubmit={e => {
                    e.preventDefault()
                    const f = e.currentTarget
                    run(() => api(`${at}/reply`, { json: formObject(f) })).then(r => {
                      if (r !== undefined) f.reset()
                    })
                  }}
                >
                  <input
                    name="text"
                    className="field"
                    aria-label="Reply as staff"
                    placeholder="Reply as staff"
                    required
                  />
                  <button className="btn btn-main size-11 shrink-0 p-0" aria-label="Send" disabled={busy}>
                    <ArrowUp size={20} />
                  </button>
                </form>
              )}
            </>
          )}
        </div>
      </div>
      {me.sandbox && (
        <details className="border-t border-rule">
          <summary className="min-h-11 px-4 py-3 text-sm font-medium text-quiet">Test tools</summary>
          <form
            className="grid gap-2 px-4 pb-4 sm:grid-cols-[9rem_9rem_1fr_auto]"
            onSubmit={e => {
              e.preventDefault()
              const f = e.currentTarget
              simulate(formObject(f))
              ;(f.elements.namedItem('text') as HTMLInputElement).value = ''
            }}
          >
            <p className="text-sm text-quiet sm:col-span-4">Pretend a customer sent you a message.</p>
            <input name="phone" className="field" aria-label="Customer phone" defaultValue="9846000123" required />
            <input name="name" className="field" aria-label="Customer name" defaultValue="Biju Varma" />
            <input
              name="text"
              className="field"
              aria-label="Customer message"
              placeholder="Star flex venam 10 x 4 adi"
              required
            />
            <button className="btn" disabled={busy}>
              Receive
            </button>
            {phone && buttonsOf.length > 0 && (
              <div className="flex flex-wrap gap-2 sm:col-span-4">
                {buttonsOf.map(b => (
                  <button
                    key={b.id}
                    type="button"
                    className="btn"
                    disabled={busy}
                    onClick={() => simulate({ phone, text: b.title, button_id: b.id })}
                  >
                    Customer taps “{b.title}”
                  </button>
                ))}
              </div>
            )}
          </form>
        </details>
      )}
    </section>
  )
}

/** Customers' photos and voice notes open in the chat; anything else is a link. */
function Attachment({ m }: { m: Msg }) {
  if (/\.(jpe?g|png|webp)$/.test(m.document))
    return (
      <a href={m.document} target="_blank" rel="noreferrer">
        <img src={m.document} alt={m.filename} loading="lazy" className="mt-1.5 max-h-56 rounded-md bg-white" />
      </a>
    )
  if (/\.(ogg|mp3|m4a|aac)$/.test(m.document))
    return <audio controls preload="none" src={m.document} className="mt-1.5 max-w-full" />
  return (
    <a className="mt-1 block font-semibold underline" href={m.document} target="_blank" rel="noreferrer">
      {m.filename}
    </a>
  )
}

const Avatar = ({ name }: { name: string }) => (
  <span
    aria-hidden="true"
    className="grid size-10 shrink-0 place-items-center rounded-full bg-fill-strong text-sm font-bold"
  >
    {name ? (
      name
        .split(/\s+/)
        .slice(0, 2)
        .map(w => [...w][0])
        .join('')
        .toUpperCase()
    ) : (
      <User size={18} />
    )}
  </span>
)

const FRESH = { unit: 'feet', quantity: '1', addons: [] as string[] }

const PER: Record<string, string> = { piece: 'piece', sqft: 'sq.ft', foot: 'foot of edge', job: 'job' }

function Calculator({ from, onDone }: { from: Who | null; onDone: () => void }) {
  const me = useMe(),
    gst = me.tenant.charges_gst
  const items = useQuery({ queryKey: ['rates'], queryFn: () => api<RateItem[]>('/rate-card') })
  const [spec, setSpec] = useState<Record<string, any>>(FRESH),
    [added, setAdded] = useState<{ label: string; line: any }[]>([])
  const [extra, setExtra] = useState(false),
    [discount, setDiscount] = useState(''),
    [who, setWho] = useState<Who>(from ?? { customer_name: '', phone: '' })
  const { run, busy } = useAction()
  const item = items.data?.find(i => i.id === spec.item_id),
    visit = item?.pricing_type === 'custom_quote'
  const ready =
    !!item &&
    (visit
      ? Number(spec.amount) > 0
      : (item.pricing_type !== 'per_sqft' || (spec.width && spec.height)) &&
        (item.pricing_type !== 'sheet_laser' || !!spec.minutes) &&
        !!spec.quantity)
  const own = extra && !!spec.name?.trim() && Number(spec.amount) > 0
  const current = ready || own ? spec : null
  const lines = [...added.map(a => a.line), ...(current ? [current] : [])]
  const body = { lines, discount: discount || 0 },
    key = JSON.stringify(body)
  const price = useQuery({
    queryKey: ['calc', key],
    queryFn: () => api('/quotes/calculate', { json: body }),
    enabled: lines.length > 0,
  })
  const p = lines.length ? price.data : undefined
  const set = (k: string) => (e: any) => setSpec({ ...spec, [k]: e.target.value })
  const sizes = item?.pricing_type === 'tiered_unit' ? Object.keys(item.tiers) : [],
    thick = item?.pricing_type === 'sheet_laser' ? Object.keys(item.tiers.thickness_rates) : []
  const opt = (l: string[]) => Object.fromEntries(l.map(x => [x, x]))
  const reset = () => {
    setSpec(FRESH)
    setExtra(false)
  }
  const keep = () => {
    setAdded([...added, { label: own ? spec.name : item!.name, line: current }])
    reset()
  }
  const save = async (send: boolean) => {
    if (
      (await run(
        () => api('/quotes', { json: { ...who, ...body, send } }),
        send ? sent(me, 'Estimate sent on WhatsApp') : 'Estimate saved',
      )) === undefined
    )
      return
    reset()
    setAdded([])
    setDiscount('')
    setWho({ customer_name: '', phone: '' })
    onDone()
  }
  const n = (k: string, label: string) => (
    <Field label={label}>
      <input className="field" type="number" min={0} step="any" value={spec[k] ?? ''} onChange={set(k)} />
    </Field>
  )
  const before = gst ? 'Price before GST' : 'Price'
  return (
    <section id="estimate" className="panel grid scroll-mt-4 gap-4">
      <h2>{from ? `Price for ${from.customer_name || 'this chat'}` : 'Quick estimate'}</h2>
      {from && (
        <p className="-mt-2 flex flex-wrap items-center gap-x-3 text-quiet">
          The price goes back into the same chat.
          <button className="btn btn-plain px-2" onClick={onDone}>
            Make it for someone else
          </button>
        </p>
      )}
      {added.length > 0 && (
        <ul className="divide-y divide-rule rounded-lg bg-bench px-3">
          {added.map((a, i) => (
            <li key={i} className="flex items-center justify-between gap-2 py-1">
              <span className="min-w-0 break-words">{a.label}</span>
              <button
                className="btn btn-plain px-2 text-stop"
                aria-label={`Remove ${a.label}`}
                onClick={() => setAdded(added.filter((_, j) => j !== i))}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {extra ? (
        <>
          <Field label="Extra line">
            <input className="field" value={spec.name ?? ''} onChange={set('name')} placeholder="Fitting at site" />
          </Field>
          <div className="grid grid-cols-2 gap-2">
            {n('amount', before)}
            {gst && (
              <Field label="GST">
                <Select value={spec.gst_percent ?? '18'} options={GST_RATES} onChange={set('gst_percent')} />
              </Field>
            )}
          </div>
        </>
      ) : (
        <Field label="Item">
          <Select
            empty="Choose an item"
            value={spec.item_id ?? ''}
            options={Object.fromEntries((items.data ?? []).filter(i => i.is_active).map(i => [i.id, i.name]))}
            onChange={e => setSpec({ ...FRESH, item_id: e.target.value })}
          />
        </Field>
      )}
      {visit && (
        <>
          {n('amount', `${before}, after your site visit`)}
          <Field label="Details">
            <input
              className="field"
              value={spec.detail ?? ''}
              onChange={set('detail')}
              placeholder="3D LED letters, 8 x 2 feet"
            />
          </Field>
        </>
      )}
      {item?.pricing_type === 'per_sqft' && (
        <div className="grid grid-cols-3 gap-2">
          {n('width', 'Width')}
          {n('height', 'Height')}
          <Field label="Unit">
            <Select value={spec.unit} options={opt(['feet', 'inches', 'cm', 'mm'])} onChange={set('unit')} />
          </Field>
        </div>
      )}
      {sizes.length > 0 && (
        <Field label="Size">
          <Select value={spec.size ?? sizes[0]} options={opt(sizes)} onChange={set('size')} />
        </Field>
      )}
      {thick.length > 0 && (
        <div className="grid grid-cols-3 gap-2">
          <Field label="Thickness">
            <Select value={spec.thickness ?? thick[0]} options={opt(thick)} onChange={set('thickness')} />
          </Field>
          {n('sheets', 'Sheets')}
          {n('minutes', 'Laser min')}
        </div>
      )}
      {thick.length > 0 && !spec.minutes && (
        <p className="text-sm text-quiet">Enter the laser minutes to see the price.</p>
      )}
      {item && !visit && (
        <Field label={item.pack_size > 1 ? `Packs of ${item.pack_size}` : 'Quantity'}>
          <input className="field" type="number" min={1} value={spec.quantity} onChange={set('quantity')} />
        </Field>
      )}
      {!visit &&
        item?.addons.map(a => (
          <label key={a.name} className="flex min-h-11 items-center gap-3 first-letter:uppercase">
            <input
              type="checkbox"
              className="switch"
              checked={spec.addons.includes(a.name)}
              onChange={e =>
                setSpec({
                  ...spec,
                  addons: e.target.checked ? [...spec.addons, a.name] : spec.addons.filter((x: string) => x !== a.name),
                })
              }
            />
            {a.name.replace(/_/g, ' ')}, {inr(a.rate)} per {PER[a.per] ?? a.per}
          </label>
        ))}
      <div className="flex flex-wrap gap-2">
        {current && (
          <button className="btn" onClick={keep}>
            Add another item
          </button>
        )}
        {!current && (
          <button
            className="btn btn-plain -ml-4"
            onClick={() => {
              setSpec(FRESH)
              setExtra(!extra)
            }}
          >
            {extra ? 'Choose from the rate card' : 'Add your own line'}
          </button>
        )}
      </div>
      {price.error && lines.length > 0 && (
        <p role="alert" className="text-stop">
          {price.error.message}
        </p>
      )}
      {p && (
        <>
          <Field label="Discount in rupees (optional)">
            <input
              className="field"
              type="number"
              min={0}
              step="0.01"
              value={discount}
              onChange={e => setDiscount(e.target.value)}
            />
          </Field>
          <div className="rounded-lg bg-bench p-4 tabular-nums">
            <p className="text-4xl font-bold">{inr(p.total_amount)}</p>
            {Number(p.gst_amount) > 0 && (
              <p className="mt-1 text-quiet">
                {inr(p.subtotal)} + {inr(p.gst_amount)} GST
              </p>
            )}
            {Number(p.round_off) !== 0 && (
              <p className="text-sm text-quiet">
                Rounded {Number(p.round_off) > 0 ? 'up' : 'down'} by {inr(Math.abs(Number(p.round_off)))} to whole
                rupees
              </p>
            )}
            {p.lines.map((l: any, i: number) => (
              <p key={i} className="mt-1 text-sm text-quiet">
                {l.name}: {l.requires_site_visit ? 'needs a site visit' : l.detail}
              </p>
            ))}
          </div>
          {p.requires_site_visit && (
            <p className="rounded-md bg-stop-tint p-4 font-semibold text-stop">Visit the site, then type your price.</p>
          )}
          {!p.requires_site_visit && (
            <>
              <div className="grid grid-cols-2 gap-2">
                <Field label="Customer">
                  <input
                    className="field"
                    value={who.customer_name}
                    onChange={e => setWho({ ...who, customer_name: e.target.value })}
                  />
                </Field>
                <Field label="WhatsApp">
                  <input
                    className="field"
                    type="tel"
                    value={who.phone}
                    onChange={e => setWho({ ...who, phone: e.target.value })}
                  />
                </Field>
              </div>
              <div className="flex gap-2">
                <button
                  className="btn flex-1"
                  disabled={busy || !who.phone || !who.customer_name}
                  onClick={() => save(false)}
                >
                  Save estimate
                </button>
                <button
                  className="btn btn-main flex-1"
                  disabled={busy || !who.phone || !who.customer_name}
                  onClick={() => save(true)}
                >
                  Send on WhatsApp
                </button>
              </div>
            </>
          )}
        </>
      )}
    </section>
  )
}

/** Asked before a job is made, so nobody is sent a link for money they already paid. */
function MakeJob({ quote, onClose }: { quote: Quote; onClose: () => void }) {
  const me = useMe(),
    { run, busy } = useAction(),
    [advance, setAdvance] = useState('link')
  const more = quote.lines.length - 1
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const d = formObject(e.currentTarget)
    const done = advance === 'link' ? sent(me, 'Job created and advance link sent') : 'Job created'
    if (
      (await run(
        () =>
          api(`/quotes/${quote.id}/convert`, {
            json: { ...d, advance, due_at: d.due_at ? new Date(d.due_at).toISOString() : null },
          }),
        done,
      )) !== undefined
    )
      onClose()
  }
  return (
    <Dialog title={`Make job from ${quote.number}`} onClose={onClose}>
      <form className="grid gap-4" onSubmit={save}>
        <Field label="Job title">
          <input
            className="field"
            name="title"
            maxLength={200}
            defaultValue={`${quote.lines[0]?.name ?? ''}${more > 0 ? ` + ${more} more` : ''}`}
            required
          />
        </Field>
        <Field label="Delivery">
          <input className="field" name="due_at" type="datetime-local" />
        </Field>
        <Field label="Advance">
          <Select
            value={advance}
            onChange={e => setAdvance(e.target.value)}
            options={{ link: 'Send a link to pay', paid: 'Already paid to us', none: 'No advance' }}
          />
        </Field>
        {advance !== 'none' && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Amount">
              <input
                className="field"
                name="amount"
                type="number"
                step="0.01"
                min="0.01"
                max={quote.total}
                defaultValue={Math.round(Number(quote.total) / 2)}
                required
              />
            </Field>
            {advance === 'paid' && (
              <Field label="Paid by">
                <Select name="mode" required empty="Choose" options={MODES} defaultValue="" />
              </Field>
            )}
          </div>
        )}
        <button className="btn btn-main justify-self-start" disabled={busy}>
          Make job
        </button>
      </form>
    </Dialog>
  )
}

const SAID: Record<string, string> = {
  draft: 'Not sent',
  sent: 'Sent',
  converted: 'Job made',
  expired: 'Too old',
}

function QuoteList() {
  const me = useMe()
  const [find, setFind] = useState(''),
    words = useSettled(find.trim()),
    [reminding, setReminding] = useState<Quote | null>(null)
  const { rows, more } = usePages<Quote>(['quotes'], `/quotes?search=${encodeURIComponent(words)}`),
    { run, busy } = useAction(),
    [making, setMaking] = useState<Quote | null>(null)
  return (
    <section className="panel @container mt-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2>Estimates</h2>
        <input
          type="search"
          className="field w-full sm:w-64"
          aria-label="Search estimates"
          placeholder="Name or estimate no."
          value={find}
          onChange={e => setFind(e.target.value)}
        />
      </div>
      {!rows.length ? (
        <Empty icon={FileText}>
          {words ? 'No estimate matches.' : 'Estimates you make or the bot sends appear here.'}
        </Empty>
      ) : (
        <table className="stack w-full text-left">
          <thead>
            <tr className="border-b border-rule">
              {['Number', 'Customer', 'Item', 'Total', 'Status', ''].map(h => (
                <th key={h} className={`p-2 ${h === 'Total' ? 'text-right md:pr-8' : ''}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(x => (
              <tr key={x.id} className="border-b border-rule last:border-0">
                <td className="p-2">
                  <a className="link inline-flex min-h-11 items-center" href={x.pdf} target="_blank" rel="noreferrer">
                    {x.number}
                  </a>
                </td>
                <td data-label="Customer" className="p-2">
                  {x.customer.name}
                </td>
                <td data-label="Item" className="p-2">
                  {x.lines[0]?.name}
                </td>
                <td data-label="Total" className="p-2 text-right font-semibold md:pr-8">
                  {inr(x.total)}
                </td>
                <td data-label="Status" className="p-2">
                  <span>
                    <span
                      className={`pill ${x.status === 'converted' ? 'bg-go-tint text-go' : x.status === 'sent' ? 'bg-accent-tint text-accent' : 'bg-fill text-quiet'}`}
                    >
                      {SAID[x.status] ?? x.status}
                    </span>
                    {x.source === 'whatsapp_bot' && <span className="ml-2 text-sm text-quiet">by bot</span>}
                    {x.source === 'enquiry_form' && <span className="ml-2 text-sm text-quiet">from order form</span>}
                  </span>
                </td>
                <td className="p-2 text-right">
                  {x.status === 'draft' && (
                    <button
                      className="btn mr-2"
                      disabled={busy}
                      onClick={() =>
                        run(() => api(`/quotes/${x.id}/send`, { json: {} }), sent(me, 'Estimate sent on WhatsApp'))
                      }
                    >
                      Send
                    </button>
                  )}
                  {x.status === 'sent' && (
                    <button className="btn mr-2" onClick={() => setReminding(x)}>
                      Remind
                    </button>
                  )}
                  {['draft', 'sent'].includes(x.status) && (
                    <button className="btn" disabled={busy} onClick={() => setMaking(x)}>
                      Make job
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {more}
      {reminding && (
        <SendMessage
          title={`Remind ${reminding.customer.name}`}
          path={`/quotes/${reminding.id}/message`}
          onClose={() => setReminding(null)}
        />
      )}
      {making && <MakeJob quote={making} onClose={() => setMaking(null)} />}
    </section>
  )
}
