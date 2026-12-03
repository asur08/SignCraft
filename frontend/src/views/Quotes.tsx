import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, inr, when, type Quote, type RateItem } from '../lib/api'
import { Field, formObject, Select, useAction } from '../components/ui'
import { useMe } from '../components/Shell'

export default function Quotes() {
  return <div className="p-3 md:p-5"><h1 className="mb-4">Quotes and WhatsApp</h1>
    <div className="grid items-start gap-5 xl:grid-cols-[3fr_2fr]"><Inbox /><Calculator /></div><QuoteList /></div>
}

type Session = { phone: string; name: string; state: string; last_at: string }
type Msg = { id: string; direction: string; body: string; at: string; status: string; document: string; filename: string; buttons: { id: string; title: string }[] }
const stateLabel = (s: string) => s === 'human' ? 'Needs you' : s === 'quoted' ? 'Quoted' : s === 'ordered' ? 'Ordered' : 'Bot is asking'

function Inbox() {
  const me = useMe(), { run, busy } = useAction()
  const list = useQuery({ queryKey: ['inbox'], queryFn: () => api<Session[]>('/inbox'), refetchInterval: 5000 })
  const [phone, setPhone] = useState('')
  const thread = useQuery({ queryKey: ['thread', phone], queryFn: () => api<Msg[]>(`/inbox/${encodeURIComponent(phone)}`), enabled: !!phone, refetchInterval: 4000 })
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { const el = end.current; if (el) el.scrollTop = el.scrollHeight }, [thread.data?.length, phone])
  const simulate = async (d: Record<string, string>) => { if (await run(() => api('/sandbox/whatsapp', { json: d })) === undefined) return; const digits = d.phone.replace(/\D/g, ''); setPhone(digits.length === 10 ? '+91' + digits : '+' + digits) }
  const buttonsOf = thread.data?.filter(m => m.direction === 'out').at(-1)?.buttons ?? []
  return <section className="panel"><h2 className="mb-3">WhatsApp inbox</h2>
    <div className="grid min-h-96 gap-3 md:grid-cols-[13rem_1fr]">
      <ul className="max-h-[32rem] overflow-y-auto border-rule md:border-r md:pr-2">{!list.data?.length && <li className="text-quiet">No conversations yet.</li>}
        {list.data?.map(s => <li key={s.phone}><button onClick={() => setPhone(s.phone)} aria-pressed={phone === s.phone} className={`w-full rounded-md p-2 text-left ${phone === s.phone ? 'bg-ink text-white' : 'hover:bg-bench'}`}>
          <span className="block font-semibold">{s.name || s.phone}</span><span className={`text-sm ${s.state === 'human' && phone !== s.phone ? 'font-bold text-stop' : ''}`}>{stateLabel(s.state)}</span></button></li>)}</ul>
      <div className="flex min-w-0 flex-col">{!phone ? <p className="m-auto text-quiet">Choose a conversation.</p> : <>
        <div ref={end} className="flex max-h-96 flex-1 flex-col gap-2 overflow-y-auto p-1">{thread.data?.map(m => <div key={m.id} className={`max-w-[85%] rounded-lg px-3 py-2 break-words whitespace-pre-line ${m.direction === 'in' ? 'self-start bg-bench' : 'self-end bg-emerald-100'}`}>
          {m.body}{m.document && <a className="mt-1 block font-semibold underline" href={m.document} target="_blank" rel="noreferrer">{m.filename}</a>}
          {m.buttons.length > 0 && <p className="mt-1 text-sm">Buttons: {m.buttons.map(b => b.title).join(', ')}</p>}<span className="block text-xs text-quiet">{when(m.at)}{m.status === 'queued' && ', sending'}</span></div>)}</div>
        <form className="mt-2 flex gap-2" onSubmit={e => { e.preventDefault(); const f = e.currentTarget; run(() => api(`/inbox/${encodeURIComponent(phone)}/reply`, { json: formObject(f) })).then(r => { if (r !== undefined) f.reset() }) }}>
          <input name="text" className="field" aria-label="Reply as staff" placeholder="Reply as staff" required /><button className="btn" disabled={busy}>Send</button></form></>}</div>
    </div>
    {me.sandbox && <form className="mt-4 grid gap-2 rounded-md border-2 border-dashed border-slate-400 p-3 sm:grid-cols-[9rem_9rem_1fr_auto]" onSubmit={e => { e.preventDefault(); const f = e.currentTarget; simulate(formObject(f)); (f.elements.namedItem('text') as HTMLInputElement).value = '' }}>
      <p className="font-semibold sm:col-span-4">Test: message from a customer</p>
      <input name="phone" className="field" aria-label="Customer phone" defaultValue="9846000123" required /><input name="name" className="field" aria-label="Customer name" defaultValue="Biju Varma" />
      <input name="text" className="field" aria-label="Customer message" placeholder="Star flex venam 10 x 4 adi" required /><button className="btn" disabled={busy}>Receive</button>
      {phone && buttonsOf.length > 0 && <div className="flex flex-wrap gap-2 sm:col-span-4">{buttonsOf.map(b => <button key={b.id} type="button" className="btn" disabled={busy} onClick={() => simulate({ phone, text: b.title, button_id: b.id })}>Customer taps “{b.title}”</button>)}</div>}</form>}
  </section>
}

function Calculator() {
  const items = useQuery({ queryKey: ['rates'], queryFn: () => api<RateItem[]>('/rate-card') })
  const [spec, setSpec] = useState<Record<string, any>>({ unit: 'feet', quantity: '1', addons: [] }), [who, setWho] = useState({ customer_name: '', phone: '' })
  const { run, busy } = useAction()
  const item = items.data?.find(i => i.id === spec.item_id), line = JSON.stringify(spec)
  const ready = item && (item.pricing_type !== 'per_sqft' || (spec.width && spec.height)) && spec.quantity
  const price = useQuery({ queryKey: ['calc', line], queryFn: () => api('/quotes/calculate', { json: { lines: [spec] } }), enabled: !!ready })
  const set = (k: string) => (e: any) => setSpec({ ...spec, [k]: e.target.value })
  const sizes = item?.pricing_type === 'tiered_unit' ? Object.keys(item.tiers) : [], thick = item?.pricing_type === 'sheet_laser' ? Object.keys(item.tiers.thickness_rates) : []
  const opt = (l: string[]) => Object.fromEntries(l.map(x => [x, x])), p = ready ? price.data : undefined
  const save = (send: boolean) => run(() => api('/quotes', { json: { ...who, lines: [spec], send } }), send ? 'Estimate sent on WhatsApp' : 'Estimate saved')
  const n = (k: string, label: string) => <Field label={label}><input className="field" type="number" min={0} step="any" value={spec[k] ?? ''} onChange={set(k)} /></Field>
  return <section className="panel grid gap-3"><h2>Quick quote</h2>
    <Field label="Item"><Select empty="Choose an item" value={spec.item_id ?? ''} options={Object.fromEntries((items.data ?? []).filter(i => i.is_active).map(i => [i.id, i.name]))} onChange={e => setSpec({ unit: 'feet', quantity: '1', addons: [], item_id: e.target.value })} /></Field>
    {item?.pricing_type === 'per_sqft' && <div className="grid grid-cols-3 gap-2">{n('width', 'Width')}{n('height', 'Height')}<Field label="Unit"><Select value={spec.unit} options={opt(['feet', 'inches', 'cm', 'mm'])} onChange={set('unit')} /></Field></div>}
    {sizes.length > 0 && <Field label="Size"><Select value={spec.size ?? sizes[0]} options={opt(sizes)} onChange={set('size')} /></Field>}
    {thick.length > 0 && <div className="grid grid-cols-3 gap-2"><Field label="Thickness"><Select value={spec.thickness ?? thick[0]} options={opt(thick)} onChange={set('thickness')} /></Field>{n('sheets', 'Sheets')}{n('minutes', 'Laser min')}</div>}
    {item && item.pricing_type !== 'custom_quote' && <Field label="Quantity"><input className="field" type="number" min={1} value={spec.quantity} onChange={set('quantity')} /></Field>}
    {item?.addons.map(a => <label key={a.name} className="flex min-h-11 items-center gap-3"><input type="checkbox" className="size-5" checked={spec.addons.includes(a.name)} onChange={e => setSpec({ ...spec, addons: e.target.checked ? [...spec.addons, a.name] : spec.addons.filter((x: string) => x !== a.name) })} />
      {a.name.replace(/_/g, ' ')}, {inr(a.rate)} per {a.per}</label>)}
    {ready && price.error && <p role="alert" className="text-stop">{price.error.message}</p>}
    {p?.requires_site_visit && <p className="font-bold text-stop">Hot Custom Lead — Site Visit Required</p>}
    {p && !p.requires_site_visit && <><div className="rounded-md bg-bench p-3"><p>{p.lines[0].detail}</p><p>{inr(p.subtotal)} + {inr(p.gst_amount)} GST</p><p className="text-3xl font-bold tabular-nums">{inr(p.total_amount)}</p></div>
      <div className="grid grid-cols-2 gap-2"><Field label="Customer"><input className="field" value={who.customer_name} onChange={e => setWho({ ...who, customer_name: e.target.value })} /></Field><Field label="WhatsApp"><input className="field" type="tel" value={who.phone} onChange={e => setWho({ ...who, phone: e.target.value })} /></Field></div>
      <div className="flex gap-2"><button className="btn flex-1" disabled={busy || !who.phone || !who.customer_name} onClick={() => save(false)}>Save estimate</button><button className="btn btn-main flex-1" disabled={busy || !who.phone || !who.customer_name} onClick={() => save(true)}>Send on WhatsApp</button></div></>}
  </section>
}

function QuoteList() {
  const q = useQuery({ queryKey: ['quotes'], queryFn: () => api<Quote[]>('/quotes') }), { run, busy } = useAction()
  return <section className="panel @container mt-5"><h2 className="mb-2">Estimates</h2>{!q.data?.length ? <p className="text-quiet">Estimates you make or the bot sends appear here.</p> :
    <table className="stack w-full text-left"><thead><tr className="border-b border-rule">{['Number', 'Customer', 'Item', 'Total', 'Status', ''].map(h => <th key={h} className="p-2">{h}</th>)}</tr></thead>
      <tbody>{q.data.map(x => <tr key={x.id} className="border-b border-rule"><td className="p-2"><a className="font-semibold underline" href={x.pdf} target="_blank" rel="noreferrer">{x.number}</a></td><td data-label="Customer" className="p-2">{x.customer.name}</td><td data-label="Item" className="p-2">{x.lines[0]?.name}</td><td data-label="Total" className="p-2">{inr(x.total)}</td>
        <td data-label="Status" className="p-2">{x.status}{x.source === 'whatsapp_bot' && ', by bot'}</td><td className="p-2">{['draft', 'sent'].includes(x.status) && <button className="btn" disabled={busy} onClick={() => run(() => api(`/quotes/${x.id}/convert`, { json: {} }), 'Job created and advance link sent')}>Make job</button>}</td></tr>)}</tbody></table>}</section>
}
