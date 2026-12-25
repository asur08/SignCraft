import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { api, CATEGORIES } from '../lib/api'
import { Brand, Select, State, useAction } from '../components/ui'

/** The shop's shareable order form. No prices here: staff check every enquiry before quoting. */
type Item = { id: string; category: string; name: string; kind: 'area' | 'size' | 'custom'; sizes: string[] }
type Form = {
  tenant: { name: string; color: string; phone: string; tagline: string }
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
const Two = ({ en, ml }: { en: string; ml: string }) => (
  <>
    {en}
    <span lang="ml" className="block text-sm font-normal text-quiet">
      {ml}
    </span>
  </>
)

export default function Order() {
  const { slug } = useParams(),
    path = `/public/enquiry/${slug}`
  const q = useQuery({ queryKey: ['order', slug], queryFn: () => api<Form>(path) })
  const [category, setCategory] = useState(''),
    [itemId, setItemId] = useState(''),
    [sent, setSent] = useState(false)
  const { run, busy } = useAction(),
    f = q.data
  const cats = [...new Set(f?.items.map(i => i.category))],
    items = f?.items.filter(i => i.category === category) ?? []
  const item = items.find(i => i.id === itemId)
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = new FormData(e.currentTarget),
      day = form.get('due_day') as string
    form.delete('due_day')
    if (day) form.set('due_at', new Date(`${day}T17:00`).toISOString()) // end of the working day, customer's clock
    if ((await run(() => api(path, { form }))) !== undefined) setSent(true)
  }
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10)

  return (
    <main className="mx-auto min-h-dvh max-w-xl bg-surface sm:border-x sm:border-rule">
      <State q={q}>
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
                <form onSubmit={submit} className="grid gap-5">
                  <input name="website" className="hidden" tabIndex={-1} autoComplete="off" aria-hidden="true" />
                  <Labeled en="Your name" ml="പേര്">
                    <input name="name" className="field" required maxLength={120} autoComplete="name" />
                  </Labeled>
                  <Labeled en="WhatsApp number" ml="വാട്ട്സ്ആപ്പ് നമ്പർ">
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
                  <Labeled en="What do you need?" ml="എന്താണ് വേണ്ടത്?">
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
                      <Labeled en="Width" ml="വീതി">
                        <input name="width" className="field" type="number" min={0} step="any" inputMode="decimal" />
                      </Labeled>
                      <Labeled en="Height" ml="ഉയരം">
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
                    <Labeled en="How many?" ml="എത്ര എണ്ണം?">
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
                  <Labeled en="Details" ml="കൂടുതൽ വിവരങ്ങൾ">
                    <textarea
                      name="notes"
                      className="field"
                      rows={4}
                      maxLength={2000}
                      required={!itemId}
                      placeholder="Wording, colours, names to print… / എഴുതേണ്ട വാക്കുകൾ, നിറം…"
                    />
                  </Labeled>
                  <Labeled en="Photo or logo, if any" ml="ഫോട്ടോ / ലോഗോ ഉണ്ടെങ്കിൽ">
                    <input name="attachment" type="file" className="field" accept=".png,.jpg,.jpeg,.pdf" />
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
                    {f.tenant.phone}
                  </a>
                </p>
              )}
            </div>
          </>
        )}
      </State>
    </main>
  )
}

const Labeled = ({ en, ml, children }: { en: string; ml: string; children: React.ReactNode }) => (
  <label className="block">
    <span className="mb-1.5 block leading-snug font-semibold">
      <Two en={en} ml={ml} />
    </span>
    {children}
  </label>
)
