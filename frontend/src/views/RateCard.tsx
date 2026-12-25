import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { IndianRupee, Plus, X } from 'lucide-react'
import { api, CATEGORIES, GST_RATES, inr, type RateItem } from '../lib/api'
import { Dialog, Empty, Field, formObject, Select, State, useAction } from '../components/ui'
import { useMe } from '../components/Shell'

const TYPES = {
  per_sqft: 'Per sq.ft',
  tiered_unit: 'Price by quantity',
  sheet_laser: 'Sheet and laser time',
  custom_quote: 'Site visit first',
}
const oldRate = (i: Partial<RateItem>) => i.gst_percent !== undefined && !(Number(i.gst_percent) in GST_RATES)

/** Prices by size and quantity as one table: sizes go down, "from this many pieces" goes across. */
type Grid = { from: string[]; sizes: { size: string; rates: string[] }[] }
const bySize = (t: Record<string, any[]>) =>
  Object.entries(t).sort((a, b) => (parseFloat(a[0]) || 0) - (parseFloat(b[0]) || 0))
function toGrid(tiers: Record<string, any[]>): Grid {
  const from = [...new Set(Object.values(tiers).flatMap(t => t.map(s => Number(s.min))))].sort((a, b) => a - b)
  const rate = (slabs: any[], n: number) => slabs.filter(s => Number(s.min) <= n).at(-1)?.rate ?? slabs[0]?.rate ?? ''
  return {
    from: from.map(String),
    sizes: bySize(tiers).map(([size, slabs]) => ({ size, rates: from.map(n => String(rate(slabs, n))) })),
  }
}
const fromGrid = (g: Grid) =>
  Object.fromEntries(
    g.sizes.map(s => [
      s.size,
      g.from.map((min, i) => ({
        min,
        max: g.from[i + 1] ? String(Number(g.from[i + 1]) - 1) : '',
        rate: s.rates[i] ?? '',
      })),
    ]),
  )

const summary = (i: RateItem) =>
  i.pricing_type === 'per_sqft'
    ? `${inr(Number(i.base_rate) * Number(i.multiplier))}/sq.ft, minimum ${Number(i.min_units)} sq.ft`
    : i.pricing_type === 'sheet_laser'
      ? `${Object.entries(i.tiers.thickness_rates)
          .map(([k, v]) => `${k} ${inr(v as string)}`)
          .join(', ')} per sheet, ${inr(i.base_rate)}/min`
      : 'Priced after a visit'

const range = (x: any) => `${x.min}${x.max ? '–' + x.max : '+'} pcs`

/** Slab prices read as a small grid: sizes down, quantities across. */
function Price({ i }: { i: RateItem }) {
  if (i.pricing_type !== 'tiered_unit') return <>{summary(i)}</>
  const sizes = bySize(i.tiers)
  return (
    <span className="grid gap-1">
      {sizes.map(([size, slabs], n) => (
        <span key={size} className="flex flex-wrap items-baseline gap-x-5">
          <span className="w-20 font-medium">{size}</span>
          {slabs.map((x, k) => (
            <span key={k} className="min-w-18">
              {(n === 0 || range(x) !== range(sizes[0][1][k] ?? {})) && (
                <span className="block text-sm text-quiet">{range(x)}</span>
              )}
              {inr(x.rate)}
            </span>
          ))}
        </span>
      ))}
    </span>
  )
}

export default function RateCard() {
  const q = useQuery({ queryKey: ['rates'], queryFn: () => api<RateItem[]>('/rate-card') }),
    me = useMe()
  const [edit, setEdit] = useState<Partial<RateItem> | null>(null),
    owner = me.user.role === 'owner',
    { run, busy } = useAction()
  return (
    <div className="page">
      <header className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <h1>Rate card</h1>
        {owner && (
          <button className="btn btn-main" onClick={() => setEdit({})}>
            <Plus size={18} />
            Add item
          </button>
        )}
      </header>
      <State q={q}>
        <div className="panel @container">
          {!q.data?.length && (
            <Empty icon={IndianRupee}>
              No rates yet. The WhatsApp bot quotes nothing until you have some.
              {owner && (
                <span className="mt-3 block">
                  <button
                    className="btn"
                    disabled={busy}
                    onClick={() =>
                      run(
                        () => api('/rate-card/starter', { json: {} }),
                        'Example items added. Check each price, then switch it on.',
                      )
                    }
                  >
                    Start with a typical price list
                  </button>
                </span>
              )}
            </Empty>
          )}
          {!!q.data?.length && !q.data.some(i => i.is_active) && (
            <p className="p-2">
              Everything is switched off. Open each item, put in your price and switch on “Offer this item”.
            </p>
          )}
          <table className="stack w-full text-left">
            <thead>
              <tr className="border-b border-rule">
                {['Item', 'Price', 'Add-ons', 'Tax', ''].map(h => (
                  <th key={h} className="p-2">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {Object.entries(CATEGORIES).map(([c, label]) => {
                const rows = q.data?.filter(i => i.category === c) ?? []
                return rows.length === 0
                  ? null
                  : [
                      <tr key={c}>
                        <th
                          colSpan={5}
                          className="px-2 pt-7 pb-2 text-lg font-bold in-[tr:first-child]:pt-4 max-md:px-0"
                        >
                          {label}
                        </th>
                      </tr>,
                      ...rows.map(i => (
                        <tr key={i.id} className={`border-t border-rule ${i.is_active ? '' : 'text-quiet'}`}>
                          <td className="p-2 font-semibold">
                            {i.name}
                            {!i.is_active && <span className="pill ml-2 bg-fill text-quiet">Off</span>}
                            {i.instant_price && (
                              <span className="block text-sm font-normal text-quiet">Bot sends this price</span>
                            )}
                          </td>
                          <td data-label="Price" className="p-2">
                            <Price i={i} />
                          </td>
                          <td data-label="Add-ons" className="p-2 text-quiet">
                            {i.addons
                              .map(a => a.name.replace(/_/g, ' '))
                              .join(', ')
                              .replace(/^./, c => c.toUpperCase())}
                          </td>
                          <td data-label="Tax" className="p-2 whitespace-nowrap">
                            {me.tenant.charges_gst ? `${Number(i.gst_percent)}% GST` : 'No GST'}
                            {i.hsn_code && <span className="block text-sm text-quiet">HSN/SAC {i.hsn_code}</span>}
                            {me.tenant.charges_gst && oldRate(i) && (
                              <span className="pill ml-2 bg-stop-tint text-stop">Rate ended, update</span>
                            )}
                          </td>
                          <td className="p-2 text-right">
                            {owner && (
                              <button
                                className="btn btn-plain"
                                aria-label={`Edit ${i.name}`}
                                onClick={() => setEdit(i)}
                              >
                                Edit
                              </button>
                            )}
                          </td>
                        </tr>
                      )),
                    ]
              })}
            </tbody>
          </table>
        </div>
      </State>
      {edit && <Editor item={edit} onClose={() => setEdit(null)} />}
    </div>
  )
}

function Editor({ item, onClose }: { item: Partial<RateItem>; onClose: () => void }) {
  const [type, setType] = useState(item.pricing_type ?? 'per_sqft'),
    { run, busy } = useAction()
  const [grid, setGrid] = useState<Grid>(() =>
    item.pricing_type === 'tiered_unit'
      ? toGrid(item.tiers)
      : { from: ['1', '11', '51'], sizes: [{ size: 'Standard', rates: ['', '', ''] }] },
  )
  const [thick, setThick] = useState<[string, string][]>(() =>
    item.pricing_type === 'sheet_laser'
      ? (Object.entries(item.tiers.thickness_rates) as [string, string][])
      : [['3mm', '']],
  )
  const [addons, setAddons] = useState(item.addons ?? [])
  const at = <T,>(l: T[], i: number, p: Partial<T>) => l.map((x, k) => (k === i ? { ...x, ...p } : x))
  const save = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const d = formObject(e.currentTarget)
    const tiers =
      type === 'tiered_unit'
        ? fromGrid(grid)
        : type === 'sheet_laser'
          ? { thickness_rates: Object.fromEntries(thick) }
          : {}
    if (
      await run(
        () =>
          api(item.id ? `/rate-card/${item.id}` : '/rate-card', {
            method: item.id ? 'PUT' : 'POST',
            json: { ...d, tiers, addons, is_active: d.is_active === 'on', instant_price: d.instant_price === 'on' },
          }),
        'Rate saved',
      )
    )
      onClose()
  }
  const mini = 'field min-w-0'
  return (
    <Dialog title={item.id ? 'Edit rate' : 'Add rate'} onClose={onClose}>
      <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
        <Field label="Name" className="sm:col-span-2">
          <input className="field" name="name" defaultValue={item.name} required />
        </Field>
        <Field
          label="Other names customers use"
          hint="Separate with commas, in any language. For example: മെമന്റോ, wood shield."
          className="sm:col-span-2"
        >
          <input className="field" name="aliases" maxLength={300} defaultValue={item.aliases} />
        </Field>
        <Field label="Category">
          <Select name="category" options={CATEGORIES} defaultValue={item.category} />
        </Field>
        <Field label="Priced by">
          <Select name="pricing_type" options={TYPES} value={type} onChange={e => setType(e.target.value)} />
        </Field>
        {type === 'per_sqft' && (
          <>
            <Num n="base_rate" l="Rate per sq.ft" v={item.base_rate} />
            <Num n="min_units" l="Minimum sq.ft" v={item.min_units} />
            <Num n="multiplier" l="Material multiplier" v={item.multiplier ?? '1'} />
          </>
        )}
        {type === 'sheet_laser' && (
          <>
            <Num n="base_rate" l="Rate per laser minute" v={item.base_rate} />
            <fieldset className="grid gap-2 sm:col-span-2">
              <legend className="mb-2 font-semibold">Sheet rates</legend>
              {thick.map(([k, v], i) => (
                <div key={i} className="flex gap-2">
                  <input
                    aria-label="Thickness"
                    className={mini}
                    value={k}
                    onChange={e => setThick(thick.map((t, x) => (x === i ? [e.target.value, t[1]] : t)))}
                  />
                  <input
                    aria-label="Rate"
                    type="number"
                    className={mini}
                    value={v}
                    onChange={e => setThick(thick.map((t, x) => (x === i ? [t[0], e.target.value] : t)))}
                  />
                </div>
              ))}
              <button type="button" className="btn" onClick={() => setThick([...thick, ['', '']])}>
                Add thickness
              </button>
            </fieldset>
          </>
        )}
        {type === 'tiered_unit' && <PriceTable grid={grid} set={setGrid} />}
        <Num n="setup_fee" l="Design / setup fee" v={item.setup_fee} />
        <Field
          label="GST"
          hint={
            oldRate(item)
              ? `${Number(item.gst_percent)}% has ended. Choose the new rate; your accountant can confirm it.`
              : undefined
          }
        >
          <Select
            name="gst_percent"
            required
            empty={oldRate(item) ? 'Choose the new rate' : undefined}
            options={GST_RATES}
            defaultValue={oldRate(item) ? '' : String(Number(item.gst_percent ?? 18))}
          />
        </Field>
        <Field label="HSN or SAC code" hint="Printed on GST bills. Ask your accountant which code fits.">
          <input
            className="field"
            name="hsn_code"
            inputMode="numeric"
            pattern="\d{4}(\d{2}){0,2}"
            title="4, 6 or 8 digits"
            defaultValue={item.hsn_code}
          />
        </Field>
        <fieldset className="grid gap-2 sm:col-span-2">
          <legend className="mb-1 font-semibold">Add-ons</legend>
          {addons.map((a, i) => (
            <div key={i} className="flex gap-2">
              <input
                aria-label="Add-on name"
                className={mini}
                value={a.name}
                onChange={e => setAddons(at(addons, i, { name: e.target.value }))}
              />
              <input
                aria-label="Add-on rate"
                type="number"
                step="any"
                className={mini}
                value={a.rate}
                onChange={e => setAddons(at(addons, i, { rate: e.target.value }))}
              />
              <Select
                aria-label="Charged per"
                options={{ piece: 'per piece', sqft: 'per sq.ft', foot: 'per foot of edge', job: 'per job' }}
                value={a.per}
                onChange={e => setAddons(at(addons, i, { per: e.target.value }))}
              />
              <button type="button" className="btn" onClick={() => setAddons(addons.filter((_, k) => k !== i))}>
                Remove
              </button>
            </div>
          ))}
          <button
            type="button"
            className="btn"
            onClick={() => setAddons([...addons, { name: '', rate: '', per: 'piece' }])}
          >
            Add add-on
          </button>
        </fieldset>
        {type !== 'custom_quote' && (
          <Field
            label="Pieces in one pack"
            hint="Leave at 1 when the price is for one piece. For a box of 100 cards, type 100. Customers say how many pieces they want."
          >
            <input
              className="field"
              type="number"
              min={1}
              step={1}
              name="pack_size"
              defaultValue={item.pack_size ?? 1}
              required
            />
          </Field>
        )}
        {['per_sqft', 'tiered_unit'].includes(type) && (
          <label className="flex items-start gap-3 sm:col-span-2">
            <input
              type="checkbox"
              name="instant_price"
              className="switch mt-0.5 shrink-0"
              defaultChecked={item.instant_price ?? false}
            />
            <span>
              Bot sends this price by itself
              <span className="block text-sm text-quiet">
                Off: the bot collects the details and your team presses Send. Orders above ₹50,000 always wait for your
                team.
              </span>
            </span>
          </label>
        )}
        <label className="flex items-center gap-3">
          <input type="checkbox" name="is_active" className="switch" defaultChecked={item.is_active ?? true} />
          Offer this item
        </label>
        <div className="sheet-foot sm:col-span-2">
          <button className="btn btn-main w-full" disabled={busy}>
            Save rate
          </button>
        </div>
      </form>
    </Dialog>
  )
}
function PriceTable({ grid, set }: { grid: Grid; set: (g: Grid) => void }) {
  const put = <T,>(l: T[], i: number, x: T) => l.map((y, k) => (k === i ? x : y))
  const without = <T,>(l: T[], i: number) => l.filter((_, k) => k !== i)
  const box = 'field min-w-0 px-2 text-right tabular-nums'
  return (
    <fieldset className="grid min-w-0 gap-3 sm:col-span-2">
      <legend className="mb-1 font-semibold">Price of one piece</legend>
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-1 text-left">
          <thead>
            <tr>
              <th className="min-w-28 align-bottom">Size</th>
              {grid.from.map((n, i) => (
                <th key={i} className="min-w-24 text-right">
                  <label className="grid gap-1">
                    Pieces, from
                    <input
                      type="number"
                      min={1}
                      required
                      className={box}
                      value={n}
                      onChange={e => set({ ...grid, from: put(grid.from, i, e.target.value) })}
                    />
                  </label>
                </th>
              ))}
              <th />
            </tr>
          </thead>
          <tbody>
            {grid.sizes.map((s, r) => (
              <tr key={r}>
                <td>
                  <input
                    aria-label={`Size, row ${r + 1}`}
                    className="field min-w-0 px-2"
                    required
                    value={s.size}
                    onChange={e => set({ ...grid, sizes: put(grid.sizes, r, { ...s, size: e.target.value }) })}
                  />
                </td>
                {grid.from.map((n, i) => (
                  <td key={i}>
                    <input
                      aria-label={`${s.size || 'Size'}, price from ${n} pieces`}
                      placeholder="₹"
                      type="number"
                      min={0}
                      step="any"
                      required
                      className={box}
                      value={s.rates[i] ?? ''}
                      onChange={e =>
                        set({
                          ...grid,
                          sizes: put(grid.sizes, r, {
                            ...s,
                            rates: grid.from.map((_, k) => (k === i ? e.target.value : (s.rates[k] ?? ''))),
                          }),
                        })
                      }
                    />
                  </td>
                ))}
                <td>
                  {grid.sizes.length > 1 && (
                    <button
                      type="button"
                      className="btn btn-icon"
                      aria-label={`Remove ${s.size || 'this size'}`}
                      onClick={() => set({ ...grid, sizes: without(grid.sizes, r) })}
                    >
                      <X size={18} />
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="btn"
          onClick={() => set({ ...grid, sizes: [...grid.sizes, { size: '', rates: grid.from.map(() => '') }] })}
        >
          Add size
        </button>
        <button
          type="button"
          className="btn"
          onClick={() =>
            set({
              from: [...grid.from, ''],
              sizes: grid.sizes.map(s => ({ ...s, rates: [...s.rates, ''] })),
            })
          }
        >
          Add quantity
        </button>
        {grid.from.length > 1 && (
          <button
            type="button"
            className="btn btn-plain"
            onClick={() =>
              set({
                from: grid.from.slice(0, -1),
                sizes: grid.sizes.map(s => ({ ...s, rates: s.rates.slice(0, grid.from.length - 1) })),
              })
            }
          >
            Remove last quantity
          </button>
        )}
      </div>
    </fieldset>
  )
}
const Num = ({ n, l, v }: { n: string; l: string; v?: string }) => (
  <Field label={l}>
    <input className="field" type="number" min={0} step="any" name={n} defaultValue={v ?? '0'} />
  </Field>
)
