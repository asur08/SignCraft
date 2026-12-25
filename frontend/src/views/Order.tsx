import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { api, CATEGORIES, PICTURES, tel } from '../lib/api'
import { Brand, PublicState, Select, Two, useAction } from '../components/ui'

/** The shop's shareable order form. No prices here: staff check every enquiry before quoting. */
type Item = { id: string; category: string; name: string; kind: 'area' | 'size' | 'custom'; sizes: string[] }
type Form = {
  tenant: { name: string; color: string; logo: string; phone: string; tagline: string }
  accepting: boolean
  items: Item[]
}

const ML: Record<string, string> = {
  flex_signage: 'ഫ്ലെക്സ് & ബോർഡ്',
  trophies_mementos: 'ട്രോഫി & മെമന്റോ',
  uv_gifts: 'യുവി ഗിഫ്റ്റ്',
  laser_cutting: 'ലേസർ കട്ടിംഗ്',
  print_stationery: 'പ്രിന്റിംഗ് & സ്റ്റേഷനറി',
}
const UNITS = { feet: 'feet', inches: 'inches', cm: 'cm', mm: 'mm' }
type Errors = Record<string, [string, string]>
const LARGEST = 20 * 1024 * 1024

/** What is still missing, said next to its own box in both languages. */
function check(d: FormData, kind?: Item['kind']): Errors {
  const has = (k: string) => String(d.get(k) ?? '').trim() !== '',
    digits = String(d.get('phone') ?? '').replace(/\D/g, ''),
    file = d.get('attachment') as File | null
  const e: Errors = {}
  if (!has('name')) e.name = ['Type your name.', 'പേര് എഴുതുക.']
  if (digits.length < 10 || digits.length > 15)
    e.phone = ['Type a 10 digit WhatsApp number.', '10 അക്കമുള്ള വാട്ട്സ്ആപ്പ് നമ്പർ എഴുതുക.']
  if (!has('category')) e.category = ['Choose what you need.', 'എന്താണ് വേണ്ടതെന്ന് തിരഞ്ഞെടുക്കുക.']
  if (kind === 'area' && has('width') !== has('height'))
    e[has('width') ? 'height' : 'width'] = ['Fill in both, or leave both empty.', 'രണ്ടും എഴുതുക.']
  if (!(Number(d.get('quantity')) >= 1)) e.quantity = ['Type how many, 1 or more.', 'എത്ര എണ്ണം എന്ന് എഴുതുക.']
  if (!has('item_id') && !has('notes'))
    e.notes = ['Tell us a little about what you need.', 'എന്താണ് വേണ്ടതെന്ന് ചുരുക്കി എഴുതുക.']
  if (file && file.size > LARGEST) e.attachment = ['This file is too big. Use one under 20 MB.', 'ഫയൽ വളരെ വലുതാണ്.']
  return e
}

export default function Order() {
  const { slug } = useParams(),
    path = `/public/enquiry/${slug}`
  const q = useQuery({ queryKey: ['order', slug], queryFn: () => api<Form>(path) })
  const [category, setCategory] = useState(''),
    [itemId, setItemId] = useState(''),
    [sent, setSent] = useState(false),
    [wrong, setWrong] = useState<Errors>({})
  const { run, busy } = useAction(),
    f = q.data
  const cats = [...new Set(f?.items.map(i => i.category))],
    items = f?.items.filter(i => i.category === category) ?? []
  const item = items.find(i => i.id === itemId)
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const box = e.currentTarget,
      form = new FormData(box),
      day = form.get('due_day') as string,
      missing = check(form, item?.kind)
    setWrong(missing)
    const first = Object.keys(missing)[0]
    if (first) return (box.elements.namedItem(first) as HTMLElement | null)?.focus()
    form.delete('due_day')
    if (day) form.set('due_at', new Date(`${day}T17:00`).toISOString()) // end of the working day, customer's clock
    if ((await run(() => api(path, { form }))) !== undefined) setSent(true)
  }
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10)

  return (
    <main className="mx-auto min-h-dvh max-w-xl bg-surface sm:border-x sm:border-rule">
      <PublicState q={q}>
        {f && (
          <>
            <Brand
              tenant={f.tenant}
              title="Tell us what you need"
              detail={f.tenant.tagline || 'We will reply on WhatsApp with the price.'}
            />
            <div className="grid gap-4 p-4 sm:px-6">
              {sent ? (
                <div role="status" className="rounded-lg bg-bench p-5">
                  <h2 className="mb-1">
                    Thank you! <span lang="ml">നന്ദി!</span>
                  </h2>
                  <p>{f.tenant.name} will check your request and send the price on WhatsApp.</p>
                  <p lang="ml" className="mt-1 text-quiet">
                    വില ഞങ്ങൾ വാട്ട്സ്ആപ്പിൽ അറിയിക്കാം.
                  </p>
                </div>
              ) : !f.accepting ? (
                <div role="status" className="rounded-lg bg-bench p-5">
                  <p>This shop is not taking online orders right now. Please call or WhatsApp them.</p>
                </div>
              ) : (
                <form
                  onSubmit={submit}
                  noValidate
                  className="grid gap-5"
                  onInput={e => {
                    const { [(e.target as HTMLInputElement).name]: fixed, ...rest } = wrong
                    if (fixed) setWrong(rest)
                  }}
                >
                  <input name="website" className="hidden" tabIndex={-1} autoComplete="off" aria-hidden="true" />
                  <Labeled wrong={wrong.name} en="Your name" ml="പേര്">
                    <input name="name" className="field" required maxLength={120} autoComplete="name" />
                  </Labeled>
                  <Labeled wrong={wrong.phone} en="WhatsApp number" ml="വാട്ട്സ്ആപ്പ് നമ്പർ">
                    <input
                      name="phone"
                      className="field"
                      type="tel"
                      required
                      inputMode="tel"
                      autoComplete="tel"
                      placeholder="98470 12345"
                    />
                  </Labeled>
                  <Labeled wrong={wrong.category} en="What do you need?" ml="എന്താണ് വേണ്ടത്?">
                    <select
                      name="category"
                      className="field"
                      required
                      value={category}
                      onChange={e => {
                        setCategory(e.target.value)
                        setItemId('')
                      }}
                    >
                      <option value="">Choose / തിരഞ്ഞെടുക്കുക</option>
                      {cats.map(c => (
                        <option key={c} value={c}>
                          {CATEGORIES[c] ?? c} / {ML[c] ?? ''}
                        </option>
                      ))}
                    </select>
                  </Labeled>
                  {category && (
                    <Labeled en="Which one?" ml="ഏത് ഇനം?">
                      <select name="item_id" className="field" value={itemId} onChange={e => setItemId(e.target.value)}>
                        <option value="">Not sure / ഉറപ്പില്ല</option>
                        {items.map(i => (
                          <option key={i.id} value={i.id}>
                            {i.name}
                          </option>
                        ))}
                      </select>
                    </Labeled>
                  )}
                  {item?.kind === 'area' && (
                    <div className="grid grid-cols-3 gap-2">
                      <Labeled wrong={wrong.width} en="Width" ml="വീതി">
                        <input name="width" className="field" type="number" min={0} step="any" inputMode="decimal" />
                      </Labeled>
                      <Labeled wrong={wrong.height} en="Height" ml="ഉയരം">
                        <input name="height" className="field" type="number" min={0} step="any" inputMode="decimal" />
                      </Labeled>
                      <Labeled en="Unit" ml="അളവ്">
                        <Select name="unit" options={UNITS} defaultValue="feet" />
                      </Labeled>
                    </div>
                  )}
                  {item?.kind === 'size' && item.sizes.length > 0 && (
                    <Labeled en="Size" ml="വലിപ്പം">
                      <Select name="size" options={Object.fromEntries(item.sizes.map(s => [s, s]))} />
                    </Labeled>
                  )}
                  <div className="grid grid-cols-2 gap-2">
                    <Labeled wrong={wrong.quantity} en="How many?" ml="എത്ര എണ്ണം?">
                      <input
                        name="quantity"
                        className="field"
                        type="number"
                        min={1}
                        step={1}
                        defaultValue={1}
                        required
                        inputMode="numeric"
                      />
                    </Labeled>
                    <Labeled en="Needed by" ml="എപ്പോൾ വേണം?">
                      <input name="due_day" className="field" type="date" min={today} />
                    </Labeled>
                  </div>
                  <Labeled wrong={wrong.notes} en="Details" ml="കൂടുതൽ വിവരങ്ങൾ">
                    <textarea
                      name="notes"
                      className="field"
                      rows={4}
                      maxLength={2000}
                      required={!itemId}
                      placeholder="Wording, colours, names to print… / എഴുതേണ്ട വാക്കുകൾ, നിറം…"
                    />
                  </Labeled>
                  <Labeled wrong={wrong.attachment} en="Photo or logo, if any" ml="ഫോട്ടോ / ലോഗോ ഉണ്ടെങ്കിൽ">
                    <input name="attachment" type="file" className="field" accept={PICTURES} />
                  </Labeled>
                  <button className="btn btn-main min-h-14 text-lg" disabled={busy}>
                    Send / അയയ്ക്കുക
                  </button>
                  <p className="text-sm text-quiet">
                    The shop sees your name, number and request, and replies with a price before any work starts.
                  </p>
                </form>
              )}
              {f.tenant.phone && (
                <p>
                  Questions? Call{' '}
                  <a className="link" href={`tel:${f.tenant.phone}`}>
                    {tel(f.tenant.phone)}
                  </a>
                </p>
              )}
            </div>
          </>
        )}
      </PublicState>
    </main>
  )
}

const Labeled = ({
  en,
  ml,
  wrong,
  children,
}: {
  en: string
  ml: string
  wrong?: [string, string]
  children: React.ReactNode
}) => (
  <label className="block">
    <span className="mb-1.5 block leading-snug font-semibold">
      <Two en={en} ml={ml} />
    </span>
    {children}
    {wrong && (
      <span role="alert" className="mt-1.5 block font-medium text-stop">
        <Two en={wrong[0]} ml={wrong[1]} />
      </span>
    )}
  </label>
)
