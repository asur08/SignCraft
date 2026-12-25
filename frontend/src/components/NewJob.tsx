import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { Mic, Paperclip, Wand2 } from 'lucide-react'
import {
  api,
  CATEGORIES,
  GST_RATES,
  KEEPS,
  localInput,
  MACHINES,
  MODES,
  newKey,
  personOf,
  tel,
  type Job,
} from '../lib/api'
import type { Shared } from '../lib/shared'
import { Dialog, Field, formObject, Select, useAction, useSettled, useToast } from './ui'
import { useMe } from './Shell'

const BLANK = {
  customer_name: '',
  phone: '',
  title: '',
  category: '',
  quantity: '1',
  specifications: '',
  total_amount: '',
  advance_paid: '',
  payment_mode: '',
  due_at: '',
}

/** An old job as the start of a new one: the same work and price, a new date and no money taken yet. */
const again = (j: Job): typeof BLANK => ({
  ...BLANK,
  customer_name: personOf(j),
  phone: tel(j.customer.phone),
  title: j.title,
  category: j.category,
  quantity: String(j.quantity),
  specifications: j.specs,
  total_amount: Number(j.total) ? String(Number(j.total)) : '',
})
const gstOf = (j: Job) => {
  const rate = String(Math.round((Number(j.gst) / (Number(j.total) - Number(j.gst) || 1)) * 100))
  return rate in GST_RATES ? rate : '18'
}

export default function NewJob({ onClose, shared, copy }: { onClose: () => void; shared?: Shared; copy?: Job }) {
  const me = useMe(),
    gst = me.tenant.charges_gst,
    saved = `newjob:${me.user.email}`
  // What was typed stays on this device until the job is saved, so a closed box loses nothing.
  const [draft] = useState(() => {
    if (copy || shared) return null
    try {
      return JSON.parse(localStorage.getItem(saved) ?? 'null') as typeof BLANK | null
    } catch {
      return null
    }
  })
  const [v, setV] = useState(copy ? again(copy) : (draft ?? BLANK)),
    [paste, setPaste] = useState(shared?.text ?? ''),
    [files, setFiles] = useState<File[]>(shared?.files ?? []),
    [doubtful, setDoubtful] = useState<string[]>([]),
    [samePhone, setSamePhone] = useState(''),
    [listening, setListening] = useState(false),
    [key] = useState(newKey)
  const { run, busy } = useAction(),
    toast = useToast(),
    rec = useRef<any>(null),
    go = useNavigate()
  useEffect(() => {
    if (copy || shared) return // these can be opened again, so they do not replace the draft
    const filled = Object.entries(v).some(([k, x]) => x !== BLANK[k as keyof typeof BLANK])
    filled ? localStorage.setItem(saved, JSON.stringify(v)) : localStorage.removeItem(saved)
  }, [v, saved, copy, shared])
  // One phone can belong to two people. Say whose number it is before the job lands on the wrong name.
  const digits = useSettled(v.phone.replace(/\D/g, ''))
  const known = useQuery({
      queryKey: ['lookup', digits],
      queryFn: () => api<{ name: string } | null>(`/customers/lookup?phone=${digits}`),
      enabled: digits.length >= 10,
    }).data?.name,
    typed = v.customer_name.trim(),
    clash = !!known && known.toLowerCase() !== typed.toLowerCase() && samePhone !== digits
  const on = (k: keyof typeof BLANK) => ({
    name: k,
    value: v[k],
    onChange: (e: any) => {
      setV({ ...v, [k]: e.target.value })
      setDoubtful(doubtful.filter(d => d !== k))
    },
    ...(doubtful.includes(k) && { 'aria-invalid': true }),
  })
  const unsure = (k: string) => (doubtful.includes(k) ? 'We are not sure about this one. Please check it.' : undefined)
  const fill = async () => {
    const out = await run(() => api('/jobs/smart-paste', { json: { text: paste } }))
    if (!out) return
    const { doubtful: guesses, ...r } = out
    setDoubtful(guesses)
    const found = Object.fromEntries(
      Object.entries(r)
        .filter(([, x]) => x !== null && x !== '')
        .map(([k, x]) => [k, k === 'due_at' ? localInput(String(x)) : String(x)]),
    )
    setV({ ...v, ...found })
    toast(
      guesses.length
        ? 'Filled in. Look at the yellow fields, we are not sure about them.'
        : `Filled ${Object.keys(found).length} fields. Check them before saving.`,
    )
  }
  const dictate = () => {
    const SR = (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition
    if (!SR) return toast('This browser cannot take dictation. Use Chrome, or type the order.', true)
    if (listening) return rec.current?.stop()
    const r = (rec.current = new SR())
    r.lang = 'en-IN'
    r.onresult = (e: any) => setPaste(p => (p + ' ' + e.results[0][0].transcript).trim())
    r.onerror = () => toast('Could not hear that. Allow the microphone and try again.', true)
    r.onend = () => setListening(false)
    setListening(true)
    r.start()
  }
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const d = formObject(e.currentTarget)
    const job = await run(
      () =>
        api<Job>('/jobs', {
          json: {
            ...d,
            request_key: key,
            due_at: d.due_at ? new Date(d.due_at).toISOString() : null,
            copy_of: copy?.id,
          },
        }),
      'Job card created',
    )
    if (!job) return
    if (!copy && !shared) localStorage.removeItem(saved)
    for (const f of files) {
      const form = new FormData()
      form.append('file', f)
      await run(() => api(`/jobs/${job.id}/files`, { form }))
    }
    onClose()
    if (copy?.artwork?.can_repeat) go(`/bulk?from=${copy.id}&job=${job.id}`)
  }
  return (
    <Dialog title={copy ? `Order ${copy.number} again` : 'New job'} onClose={onClose}>
      {copy && (
        <p className="mb-6 rounded-lg bg-accent-tint p-4">
          Everything is copied except the date and the money.
          {copy.artwork?.can_repeat
            ? ' After you save, the name list opens so you can change the names.'
            : copy.artwork && ' The last design is kept with the new job.'}
        </p>
      )}
      {draft && (
        <p className="mb-4 flex flex-wrap items-center justify-between gap-2">
          We kept what you typed last time.
          <button className="btn" onClick={() => setV(BLANK)}>
            Start empty
          </button>
        </p>
      )}
      <div className={`mb-6 rounded-lg bg-accent-tint p-4 ${copy ? 'hidden' : ''}`}>
        <Field label="Paste a WhatsApp message, or say the order">
          <textarea
            className="field"
            rows={4}
            value={paste}
            onChange={e => setPaste(e.target.value)}
            placeholder="Rotary Club Cochin, 25 wooden mementos 8 inch, total 8500, advance 3000 gpay, delivery Saturday 4pm"
          />
        </Field>
        <div className="mt-3 flex gap-2">
          <button className="btn" disabled={!paste.trim() || busy} onClick={fill}>
            <Wand2 size={18} />
            Fill the form
          </button>
          <button className="btn" aria-pressed={listening} onClick={dictate}>
            <Mic size={18} className={listening ? 'text-stop' : ''} />
            {listening ? 'Stop' : 'Dictate'}
          </button>
        </div>
      </div>
      <form onSubmit={save} className="grid gap-7">
        <Group title="Customer">
          <Field label="Customer name">
            <input className="field" required {...on('customer_name')} />
          </Field>
          <Field label="WhatsApp number">
            <input className="field" type="tel" required {...on('phone')} placeholder="98470 12345" />
          </Field>
          {clash && (
            <div role="status" className="rounded-lg bg-wait-tint p-3 sm:col-span-2">
              <p className="mb-2 font-semibold text-wait">This number is saved as {known}.</p>
              <div className="flex flex-wrap gap-2">
                <button type="button" className="btn px-3" onClick={() => setV({ ...v, customer_name: known })}>
                  It is {known}
                </button>
                {typed && (
                  <button type="button" className="btn px-3" onClick={() => setSamePhone(digits)}>
                    {typed} uses the same phone
                  </button>
                )}
              </div>
            </div>
          )}
        </Group>
        <Group title="Job">
          <Field label="Job title" className="sm:col-span-2">
            <input className="field" required {...on('title')} />
          </Field>
          <Field label="Category">
            <Select required empty="Choose one" options={CATEGORIES} {...on('category')} />
          </Field>
          <Field label="Quantity" hint={unsure('quantity')}>
            <input className="field" type="number" min={1} required {...on('quantity')} />
          </Field>
          <Field label="Machine">
            <Select name="machine" empty="Decide later" options={MACHINES} defaultValue={copy?.machine ?? ''} />
          </Field>
          <Field label="Delivery">
            <input className="field" type="datetime-local" {...on('due_at')} />
          </Field>
          <Field label="Specs and notes" className="sm:col-span-2">
            <textarea className="field" rows={2} {...on('specifications')} />
          </Field>
          <div className="sm:col-span-2">
            {files.length > 0 && (
              <ul className="mb-2 divide-y divide-rule rounded-lg bg-bench px-3">
                {files.map((f, i) => (
                  <li key={i} className="flex min-h-11 items-center justify-between gap-2">
                    <span className="min-w-0 truncate">{f.name}</span>
                    <button
                      type="button"
                      className="btn btn-plain px-2 text-stop"
                      aria-label={`Remove ${f.name}`}
                      onClick={() => setFiles(files.filter((_, k) => k !== i))}
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <label className="btn w-full cursor-pointer focus-within:outline-3 focus-within:outline-accent">
              <Paperclip size={18} />
              Add photos, logo or voice note
              <input
                type="file"
                multiple
                className="sr-only"
                accept={KEEPS}
                onChange={e => {
                  setFiles([...files, ...(e.target.files ?? [])].slice(0, 10))
                  e.target.value = ''
                }}
              />
            </label>
          </div>
        </Group>
        <Group title="Money">
          <Field label={gst ? 'Total amount, with GST' : 'Total amount'} hint={unsure('total_amount')}>
            <input className="field" type="number" min={0} step="0.01" required {...on('total_amount')} />
          </Field>
          {gst && (
            <>
              <Field label="GST included">
                <Select name="gst_percent" defaultValue={copy ? gstOf(copy) : '18'} options={GST_RATES} />
              </Field>
              <Field label="HSN or SAC code" hint="Optional. Printed on the tax invoice.">
                <input
                  className="field"
                  name="hsn_code"
                  inputMode="numeric"
                  pattern="\d{4}(\d{2}){0,2}"
                  title="4, 6 or 8 digits"
                />
              </Field>
            </>
          )}
          <Field label="Advance paid" hint={unsure('advance_paid')}>
            <input className="field" type="number" min={0} step="0.01" {...on('advance_paid')} />
          </Field>
          <Field label="Paid by">
            <Select required={Number(v.advance_paid) > 0} empty="Choose one" options={MODES} {...on('payment_mode')} />
          </Field>
        </Group>
        <div className="sheet-foot">
          <button className="btn btn-main min-h-12 w-full" disabled={busy}>
            Create job card
          </button>
        </div>
      </form>
    </Dialog>
  )
}
const Group = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <fieldset className="grid gap-4 sm:grid-cols-2">
    <legend className="mb-3 text-lg font-bold">{title}</legend>
    {children}
  </fieldset>
)
