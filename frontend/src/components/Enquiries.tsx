import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Copy, Inbox, Link2, Paperclip, Share2 } from 'lucide-react'
import { api, CATEGORIES, inr, tel, when, type Enquiry, type Quote, type RateItem } from '../lib/api'
import { Dialog, Field, Select, useAction, useToast } from './ui'

/** New requests from the shop's online order form, shown above the board until staff quote or close them. */
export function EnquiryStrip() {
  const q = useQuery({ queryKey: ['enquiries'], queryFn: () => api<Enquiry[]>('/enquiries'), refetchInterval: 15000 })
  const [open, setOpen] = useState<Enquiry | null>(null)
  if (!q.data?.length) return null
  return (
    <section
      aria-label="Online enquiries"
      className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-accent bg-accent-tint p-2 pl-3"
    >
      <h2 className="flex items-center gap-2 text-base text-accent">
        <Inbox size={20} />
        {q.data.length} new online {q.data.length === 1 ? 'enquiry' : 'enquiries'}
      </h2>
      <ul className="flex min-w-0 flex-1 gap-2 overflow-x-auto max-md:basis-full">
        {q.data.map(e => (
          <li key={e.id} className="shrink-0 max-md:max-w-72">
            <button
              onClick={() => setOpen(e)}
              className="h-full rounded-md border border-rule bg-surface px-3 py-1.5 text-left transition-colors hover:border-edge"
            >
              <span className="block font-semibold">
                {e.name}
                {e.due_at && <span className="font-normal text-quiet">, needed {when(e.due_at)}</span>}
              </span>
              <span className="block text-sm text-quiet">{e.summary}</span>
            </button>
          </li>
        ))}
      </ul>
      {open && <EnquiryDialog e={open} onClose={() => setOpen(null)} />}
    </section>
  )
}

function EnquiryDialog({ e, onClose }: { e: Enquiry; onClose: () => void }) {
  const rates = useQuery({ queryKey: ['rates'], queryFn: () => api<RateItem[]>('/rate-card') })
  const [spec, setSpec] = useState<Record<string, string>>({
    item_id: e.item_id ?? '',
    width: e.width ?? '',
    height: e.height ?? '',
    unit: e.unit || 'feet',
    size: e.size,
    quantity: String(e.quantity),
    sheets: '1',
    minutes: '',
  })
  const [made, setMade] = useState<Quote | null>(null),
    { run, busy } = useAction()
  const items = (rates.data ?? []).filter(i => i.is_active && (!e.category || i.category === e.category))
  const item = items.find(i => i.id === spec.item_id)
  const sizes =
    item?.pricing_type === 'tiered_unit'
      ? Object.keys(item.tiers)
      : item?.pricing_type === 'sheet_laser'
        ? Object.keys(item.tiers.thickness_rates ?? {})
        : []
  const set = (k: string) => (ev: any) => setSpec({ ...spec, [k]: ev.target.value })
  const opt = (l: string[]) => Object.fromEntries(l.map(x => [x, x]))
  const quote = async () => {
    const r = await run(
      () => api<{ quote: Quote }>(`/enquiries/${e.id}/quote`, { json: spec }),
      'Estimate saved as a draft',
    )
    if (r) setMade(r.quote)
  }
  const send = async () => {
    if (
      made &&
      (await run(() => api(`/quotes/${made.id}/send`, { json: {} }), `Estimate sent to ${e.name} on WhatsApp`)) !==
        undefined
    )
      onClose()
  }
  const close = async () => {
    if ((await run(() => api(`/enquiries/${e.id}/close`, { json: {} }), 'Enquiry closed')) !== undefined) onClose()
  }
  const num = (k: string, label: string) => (
    <Field label={label}>
      <input className="field" type="number" min={0} step="any" value={spec[k]} onChange={set(k)} />
    </Field>
  )

  return (
    <Dialog title={`Enquiry from ${e.name}`} onClose={onClose} side>
      <div className="grid gap-4">
        <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1.5">
          <dt className="text-quiet">WhatsApp</dt>
          <dd>
            <a className="link" href={`tel:${e.phone}`}>
              {tel(e.phone)}
            </a>
          </dd>
          <dt className="text-quiet">Wants</dt>
          <dd>
            {CATEGORIES[e.category] ?? e.category}
            {e.item_name && `: ${e.item_name}`}
          </dd>
          <dt className="text-quiet">Details</dt>
          <dd>{e.summary}</dd>
          <dt className="text-quiet">Needed by</dt>
          <dd>{e.due_at ? when(e.due_at) : 'No date given'}</dd>
          <dt className="text-quiet">Sent</dt>
          <dd>{when(e.created_at)}</dd>
        </dl>
        {e.notes && <p className="rounded-lg bg-bench p-3 whitespace-pre-line">{e.notes}</p>}
        {e.attachment && (
          <a className="link inline-flex items-center gap-1.5" href={e.attachment} target="_blank" rel="noreferrer">
            <Paperclip size={16} />
            Open their photo or file
          </a>
        )}
        {made ? (
          <div className="grid gap-3 rounded-lg bg-bench p-4">
            <p className="text-sm text-quiet">Draft estimate {made.number}</p>
            <p className="text-4xl font-bold tabular-nums">{inr(made.total)}</p>
            <p className="text-sm text-quiet">{made.lines[0]?.detail}</p>
            <div className="flex gap-2">
              <a className="btn flex-1" href={made.pdf} target="_blank" rel="noreferrer">
                Open PDF
              </a>
              <button className="btn btn-main flex-1" disabled={busy} onClick={send}>
                Send on WhatsApp
              </button>
            </div>
          </div>
        ) : (
          <div className="grid gap-3 border-t border-rule pt-4">
            <h3 className="font-semibold">Check, then make the estimate</h3>
            <Field label="Rate card item">
              <Select
                empty="Choose an item"
                value={spec.item_id}
                options={Object.fromEntries(items.map(i => [i.id, i.name]))}
                onChange={ev => setSpec({ ...spec, item_id: ev.target.value, size: '' })}
              />
            </Field>
            {item?.pricing_type === 'per_sqft' && (
              <div className="grid grid-cols-3 gap-2">
                {num('width', 'Width')}
                {num('height', 'Height')}
                <Field label="Unit">
                  <Select value={spec.unit} options={opt(['feet', 'inches', 'cm', 'mm'])} onChange={set('unit')} />
                </Field>
              </div>
            )}
            {sizes.length > 0 && (
              <Field label="Size">
                <Select value={spec.size || sizes[0]} options={opt(sizes)} onChange={set('size')} />
              </Field>
            )}
            {item?.pricing_type === 'sheet_laser' && (
              <div className="grid grid-cols-2 gap-2">
                {num('sheets', 'Sheets each')}
                {num('minutes', 'Laser minutes each')}
              </div>
            )}
            {item && item.pricing_type !== 'custom_quote' && (
              <Field label={item.pack_size > 1 ? `Pieces (one pack has ${item.pack_size})` : 'Quantity'}>
                <input className="field" type="number" min={1} value={spec.quantity} onChange={set('quantity')} />
              </Field>
            )}
            {item?.pricing_type === 'custom_quote' && (
              <p className="rounded-md bg-stop-tint p-3 font-semibold text-stop">
                Needs a site visit. Call them and price it by hand.
              </p>
            )}
            <div className="flex gap-2">
              <button className="btn" disabled={busy} onClick={close}>
                Close enquiry
              </button>
              <button
                className="btn btn-main flex-1"
                disabled={
                  busy ||
                  !item ||
                  item.pricing_type === 'custom_quote' ||
                  (item.pricing_type === 'sheet_laser' && !spec.minutes)
                }
                onClick={quote}
              >
                Make estimate
              </button>
            </div>
            <p className="text-sm text-quiet">
              The estimate is saved as a draft. Nothing goes to the customer until you tap Send.
            </p>
          </div>
        )}
      </div>
    </Dialog>
  )
}

/** The shop's order form link: copy it, share it on WhatsApp, or print the QR code for the counter. */
export function ShareOrderForm({ onClose }: { onClose: () => void }) {
  const q = useQuery({
      queryKey: ['enquiry-link'],
      queryFn: () => api<{ url: string; qr_svg: string }>('/enquiry-link'),
    }),
    toast = useToast()
  const link = q.data?.url ?? '',
    qr = q.data ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(q.data.qr_svg)}` : ''
  const copy = () =>
    navigator.clipboard.writeText(link).then(
      () => toast('Link copied'),
      () => toast('Could not copy. Select the link and copy it.', true),
    )
  const wa = `https://wa.me/?text=${encodeURIComponent(`Please send your order details here: ${link}`)}`
  return (
    <Dialog title="Share your order form" onClose={onClose}>
      {q.data && (
        <div className="grid gap-4">
          <p>
            Customers open this link, choose what they need from your rate card, and it lands on your board as an
            enquiry.
          </p>
          <p className="rounded-md bg-bench p-3 font-medium break-all">
            <Link2 size={16} className="mr-1.5 inline" />
            {link}
          </p>
          <div className="flex flex-wrap gap-2">
            <button className="btn" onClick={copy}>
              <Copy size={17} />
              Copy link
            </button>
            <a className="btn" href={wa} target="_blank" rel="noreferrer">
              <Share2 size={17} />
              Share on WhatsApp
            </a>
          </div>
          <img src={qr} alt="QR code for your order form" className="size-48 justify-self-center rounded-md bg-white" />
          <a className="btn justify-self-center" href={qr} download="order-form-qr.svg">
            Download QR code to print
          </a>
        </div>
      )}
    </Dialog>
  )
}
