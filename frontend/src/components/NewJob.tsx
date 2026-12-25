import { useEffect, useRef, useState } from 'react'
import { Mic, Wand2 } from 'lucide-react'
import { api, CATEGORIES, GST_RATES, localInput, MACHINES, MODES, newKey } from '../lib/api'
import { Dialog, Field, formObject, Select, useAction, useToast } from './ui'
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

export default function NewJob({ onClose }: { onClose: () => void }) {
  const me = useMe(),
    gst = me.tenant.charges_gst,
    saved = `newjob:${me.user.email}`
  // What was typed stays on this device until the job is saved, so a closed box loses nothing.
  const [draft] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(saved) ?? 'null') as typeof BLANK | null
    } catch {
      return null
    }
  })
  const [v, setV] = useState(draft ?? BLANK),
    [paste, setPaste] = useState(''),
    [listening, setListening] = useState(false),
    [key] = useState(newKey)
  const { run, busy } = useAction(),
    toast = useToast(),
    rec = useRef<any>(null)
  useEffect(() => {
    const filled = Object.entries(v).some(([k, x]) => x !== BLANK[k as keyof typeof BLANK])
    filled ? localStorage.setItem(saved, JSON.stringify(v)) : localStorage.removeItem(saved)
  }, [v, saved])
  const on = (k: keyof typeof BLANK) => ({
    name: k,
    value: v[k],
    onChange: (e: any) => setV({ ...v, [k]: e.target.value }),
  })
  const fill = async () => {
    const r = await run(() => api('/jobs/smart-paste', { json: { text: paste } }))
    if (!r) return
    const found = Object.fromEntries(
      Object.entries(r)
        .filter(([, x]) => x !== null && x !== '')
        .map(([k, x]) => [k, k === 'due_at' ? localInput(String(x)) : String(x)]),
    )
    setV({ ...v, ...found })
    toast(`Filled ${Object.keys(found).length} fields. Check them before saving.`)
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
        api('/jobs', { json: { ...d, request_key: key, due_at: d.due_at ? new Date(d.due_at).toISOString() : null } }),
      'Job card created',
    )
    if (job) {
      localStorage.removeItem(saved)
      onClose()
    }
  }
  return (
    <Dialog title="New job" onClose={onClose}>
      {draft && (
        <p className="mb-4 flex flex-wrap items-center justify-between gap-2">
          We kept what you typed last time.
          <button className="btn" onClick={() => setV(BLANK)}>
            Start empty
          </button>
        </p>
      )}
      <div className="mb-6 rounded-lg bg-accent-tint p-4">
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
        </Group>
        <Group title="Job">
          <Field label="Job title" className="sm:col-span-2">
            <input className="field" required {...on('title')} />
          </Field>
          <Field label="Category">
            <Select required empty="Choose one" options={CATEGORIES} {...on('category')} />
          </Field>
          <Field label="Quantity">
            <input className="field" type="number" min={1} required {...on('quantity')} />
          </Field>
          <Field label="Machine">
            <Select name="machine" empty="Decide later" options={MACHINES} />
          </Field>
          <Field label="Delivery">
            <input className="field" type="datetime-local" {...on('due_at')} />
          </Field>
          <Field label="Specs and notes" className="sm:col-span-2">
            <textarea className="field" rows={2} {...on('specifications')} />
          </Field>
        </Group>
        <Group title="Money">
          <Field label={gst ? 'Total amount, with GST' : 'Total amount'}>
            <input className="field" type="number" min={0} step="0.01" required {...on('total_amount')} />
          </Field>
          {gst && (
            <>
              <Field label="GST included">
                <Select name="gst_percent" defaultValue="18" options={GST_RATES} />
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
          <Field label="Advance paid">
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
