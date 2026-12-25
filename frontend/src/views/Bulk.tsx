import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { Download } from 'lucide-react'
import { api, type Job } from '../lib/api'
import { useMe } from '../components/Shell'
import { Field, useAction, useToast } from '../components/ui'

type Row = Record<string, string>
const form = (o: Record<string, string | Blob | undefined>) => {
  const f = new FormData()
  Object.entries(o).forEach(([k, v]) => v !== undefined && v !== '' && f.append(k, v))
  return f
}

export default function Bulk() {
  return (
    <div className="page">
      <h1 className="mb-5">Bulk print and vector</h1>
      <div className="grid items-start gap-4 xl:grid-cols-[2fr_1fr]">
        <Merge />
        <Vector />
      </div>
    </div>
  )
}

type Info = { tags: string[]; width_mm: number; height_mm: number; size_unclear: boolean; fonts: string[] }
const START = {
  tpl: undefined as File | undefined,
  info: undefined as Info | undefined,
  text: '',
  rows: [] as Row[],
  skipped: [] as string[],
  width: '',
  o: { laser: true, nest: false, min_pt: '6', sheet_w: '600', sheet_h: '400', gap: '2', margin: '5', job_id: '' },
}
// Kept while the app is open, so a look at the board does not throw away a long list.
let kept = START

function Merge() {
  const [work, setWork] = useState(kept),
    { tpl, info, text, rows, skipped, width, o } = work
  const set = (p: Partial<typeof START>) =>
    setWork(w => {
      kept = { ...w, ...p }
      return kept
    })
  const setRows = (rows: Row[]) => set({ rows }),
    setO = (o: typeof START.o) => set({ o }),
    setWidth = (width: string) => set({ width }),
    setText = (text: string) => set({ text })
  const [out, setOut] = useState<any>(),
    [making, setMaking] = useState(false),
    [seconds, setSeconds] = useState(0),
    result = useRef<HTMLDivElement>(null),
    manual = useMe().tenant.whatsapp_manual,
    toast = useToast(),
    [params, setParams] = useSearchParams(),
    from = params.get('from')
  useEffect(() => {
    if (out) result.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [out])
  // "Order again" brings the last drawing and its list, to change the names in.
  useEffect(() => {
    if (!from) return
    const job = params.get('job') ?? ''
    setParams({}, { replace: true })
    run(async () => {
      const d = await api(`/jobs/${from}/design`)
      const res = await fetch(d.file)
      if (!res.ok) throw new Error('The last drawing could not be opened. Upload it again.')
      const file = new File([await res.blob()], d.name),
        i = await api<Info>('/bulk/template', { form: form({ template: file }) })
      const text = (k: string) => String(d.options[k])
      set({
        ...START,
        tpl: file,
        info: i,
        rows: d.rows,
        width: d.options.width_mm ? text('width_mm') : i.size_unclear ? String(i.width_mm) : '',
        o: {
          laser: d.options.laser,
          nest: d.options.nest,
          min_pt: text('min_pt'),
          sheet_w: text('sheet_w'),
          sheet_h: text('sheet_h'),
          gap: text('gap'),
          margin: text('margin'),
          job_id: job,
        },
      })
      setOut(undefined)
      toast(`The names from ${d.job} are here. Change what is new, then make the pieces.`)
    })
  }, [from])
  useEffect(() => {
    if (!making) return
    setSeconds(0)
    const t = setInterval(() => setSeconds(x => x + 1), 1000)
    return () => clearInterval(t)
  }, [making])
  const { run, busy } = useAction()
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => api<Job[]>('/jobs') })
  const pick = async (f?: File) => {
    if (!f) return
    setOut(undefined)
    const i = await run(() => api('/bulk/template', { form: form({ template: f }) }))
    if (i) set({ tpl: f, info: i, width: i.size_unclear ? String(i.width_mm) : '' })
  }
  const load = async (p: Promise<{ rows: Row[]; skipped: string[] }>) => {
    const r = await run(() => p)
    if (r) {
      set(r)
      setOut(undefined)
    }
  }
  const cols = [...new Set([...(info?.tags ?? []), ...rows.flatMap(Object.keys)])]
  const rename = (was: string, now: string) =>
    setRows(
      rows.map(r => {
        const { [was]: v, [now]: other, ...rest } = r
        if (!now) return rest
        return { ...rest, ...(v !== undefined && { [now]: v }), ...(other !== undefined && { [was]: other }) } // two columns swap
      }),
    )
  const addBack = (line: string) =>
    set({ rows: [...rows, { [info?.tags[0] ?? cols[0] ?? 'name']: line }], skipped: skipped.filter(s => s !== line) })
  const edit = (i: number, c: string, v: string) => setRows(rows.map((r, k) => (k === i ? { ...r, [c]: v } : r)))
  const go = async () => {
    setMaking(true)
    const r = await run(
      () =>
        api('/bulk/merge', {
          form: form({
            template: tpl,
            rows: JSON.stringify(rows),
            width_mm: width,
            min_pt: o.min_pt,
            job_id: o.job_id,
            laser: o.laser ? '1' : '0',
            nest: o.nest ? '1' : '0',
            sheet_w: o.sheet_w,
            sheet_h: o.sheet_h,
            gap: o.gap,
            margin: o.margin,
          }),
        }),
      !o.job_id
        ? 'Files ready'
        : manual
          ? 'Files ready. Send the proof from the bar at the top.'
          : 'Files ready and proof sent on WhatsApp',
    )
    setMaking(false)
    if (r) setOut(r)
  }
  const num = (k: 'min_pt' | 'sheet_w' | 'sheet_h' | 'gap', label: string) => (
    <Field label={label}>
      <input
        className="field"
        type="number"
        min={0}
        step="any"
        value={o[k]}
        onChange={e => setO({ ...o, [k]: e.target.value })}
      />
    </Field>
  )
  return (
    <section className="panel grid min-w-0 gap-8">
      <Step n={1} title="Template">
        <Field
          label="SVG or PDF with tags such as {{name}}"
          hint="Draw a rectangle named box-name in the SVG to set how wide the name may grow."
        >
          <input className="field" type="file" accept=".svg,.pdf" onChange={e => pick(e.target.files?.[0])} />
        </Field>
        {info && (
          <p className="mt-3 font-medium">
            {info.width_mm} × {info.height_mm} mm.{' '}
            {info.tags.length ? `Tags: ${info.tags.join(', ')}` : 'No tags found. Add one, such as {{name}}.'}
            {tpl && <span className="block text-sm font-normal break-all text-quiet">{tpl.name}</span>}
          </p>
        )}
        {info?.size_unclear && (
          <div className="mt-3">
            <Field label="How wide is it, in mm?" hint="The file does not say its size. Check this before you cut.">
              <input
                className="field"
                type="number"
                min={1}
                step="any"
                value={width}
                onChange={e => setWidth(e.target.value)}
              />
            </Field>
          </div>
        )}
        <ShopFont used={info?.fonts ?? []} />
      </Step>
      <Step n={2} title="Names">
        <div className="grid gap-3 md:grid-cols-2">
          <Field label="Paste a list from WhatsApp">
            <textarea
              className="field"
              rows={5}
              value={text}
              onChange={e => setText(e.target.value)}
              placeholder={'1. Anjali Menon - 1st - Classical Dance\n2. ലക്ഷ്മി കൃഷ്ണൻ - 2nd - ഒപ്പന'}
            />
          </Field>
          <div className="grid content-between gap-3">
            <Field label="Or upload Excel / CSV">
              <input
                className="field"
                type="file"
                accept=".xlsx,.csv"
                onChange={e => {
                  const f = e.target.files?.[0]
                  if (f) load(api('/bulk/parse-file', { form: form({ file: f }) }))
                }}
              />
            </Field>
            <button
              className="btn"
              disabled={!text.trim() || busy}
              onClick={() => load(api('/bulk/parse-text', { json: { text } }))}
            >
              Read pasted list
            </button>
          </div>
        </div>
        {skipped.length > 0 && (
          <div role="status" className="mt-3 rounded-lg bg-wait-tint p-3">
            <p className="font-semibold text-wait">
              {skipped.length === 1 ? '1 line was' : `${skipped.length} lines were`} left out. Is one of them a name?
            </p>
            <ul className="mt-1 max-h-48 overflow-auto">
              {skipped.map((l, i) => (
                <li key={i} className="flex items-center justify-between gap-3">
                  <span className="min-w-0 break-words">{l}</span>
                  <button className="btn my-1 shrink-0 px-3" onClick={() => addBack(l)}>
                    Add to the list
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {info && rows.length > 0 && info.tags.some(t => !rows.some(r => t in r)) && (
          <p role="status" className="mt-3 rounded-lg bg-wait-tint p-3 font-medium text-wait">
            The drawing asks for {info.tags.filter(t => !rows.some(r => t in r)).join(', ')}. Choose which column holds
            it, at the top of the list.
          </p>
        )}
        {rows.length > 0 && (
          <div className="mt-3 max-h-80 overflow-auto rounded-lg border border-rule">
            <table className="w-full text-sm">
              <thead className="sticky top-0 z-10 bg-bench text-left">
                <tr>
                  <th className="p-2">#</th>
                  {cols.map(c => (
                    <th key={c} className="p-2">
                      <Column name={c} tags={info?.tags ?? []} used={cols} onPick={now => rename(c, now)} />
                    </th>
                  ))}
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className="border-t border-rule">
                    <td className="p-2">{i + 1}</td>
                    {cols.map(c => (
                      <td key={c}>
                        <input
                          aria-label={`${c}, row ${i + 1}`}
                          className="min-h-11 w-full min-w-28 bg-transparent p-2"
                          value={r[c] ?? ''}
                          onChange={e => edit(i, c, e.target.value)}
                        />
                      </td>
                    ))}
                    <td>
                      <button
                        className="link min-h-11 px-3"
                        aria-label={`Remove row ${i + 1}`}
                        onClick={() => setRows(rows.filter((_, k) => k !== i))}
                      >
                        Remove
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Step>
      <Step n={3} title="Output">
        <div className="grid gap-3 sm:grid-cols-2">
          <Check label="Laser colours (red cut, black engrave)" v={o.laser} on={v => setO({ ...o, laser: v })} />
          <Check label="Fit many on one sheet" v={o.nest} on={v => setO({ ...o, nest: v })} />
          {num('min_pt', 'Smallest text (pt)')}
          <Field label="Attach to job">
            <select className="field" value={o.job_id} onChange={e => setO({ ...o, job_id: e.target.value })}>
              <option value="">No job</option>
              {jobs.data?.map(j => (
                <option key={j.id} value={j.id}>
                  {j.number} {j.title}
                </option>
              ))}
            </select>
          </Field>
          {o.nest && (
            <>
              {num('sheet_w', 'Sheet width (mm)')}
              {num('sheet_h', 'Sheet height (mm)')}
              {num('gap', 'Gap (mm)')}
            </>
          )}
        </div>
      </Step>
      <div className="sticky bottom-(--tabs) bg-surface z-10 -mx-4 -mb-4 flex items-center gap-4 rounded-b-lg border-t border-rule p-4 md:-mx-5 md:-mb-5 md:px-5">
        <p className="mr-auto text-sm text-quiet">
          {!tpl
            ? 'Choose a template first.'
            : !rows.length
              ? 'Now add the names.'
              : `${rows.length} ${rows.length === 1 ? 'name' : 'names'} ready.`}
        </p>
        {making && (
          <p role="status" className="text-sm">
            Making {rows.length}. Keep this page open. {seconds}s
          </p>
        )}
        <button className="btn btn-main" disabled={!tpl || !rows.length || busy} onClick={go}>
          {busy ? 'Working' : `Make ${rows.length || ''} ${rows.length === 1 ? 'piece' : 'pieces'}`}
        </button>
      </div>
      {out && (
        <div ref={result} role="status" className="grid scroll-mt-4 gap-5 rounded-lg bg-bench p-4 md:grid-cols-2">
          <img src={out.preview} alt="Watermarked proof" className="w-full rounded-md bg-white" />
          <div>
            <p className="text-xl font-bold">
              {out.rows} pieces on {out.sheets} {out.sheets === 1 ? 'page' : 'pages'}
            </p>
            {o.laser && <p className="font-medium">Cut lines on each piece: {out.cut_lines}</p>}
            {out.per_sheet > 1 && (
              <p>
                {out.per_sheet} fit on a sheet. {out.utilization}% of the sheet area is used.
              </p>
            )}
            <div className="my-3 flex flex-wrap gap-2">
              {(
                [
                  ['pdf', 'Print PDF'],
                  ['svg', 'Layered SVG'],
                  ['zip', 'Separate files'],
                  ['proof', 'Proof with watermark'],
                ] as const
              ).map(([k, l]) => (
                <a key={k} className="btn" href={out[k]} download>
                  <Download size={16} />
                  {l}
                </a>
              ))}
            </div>
            {out.artwork && (
              <>
                <p className="mb-2 font-semibold text-wait">
                  Not approved yet. Do not print or cut before the customer says yes.
                </p>
                <a className="btn" href={out.artwork.proof_link} target="_blank" rel="noreferrer">
                  Open the customer's page
                </a>
              </>
            )}
            {out.warnings.length > 0 && (
              <>
                <p className="mt-3 font-semibold text-wait">Check these</p>
                <ul className="list-disc pl-5">
                  {out.warnings.map((w: string) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
              </>
            )}
          </div>
        </div>
      )}
    </section>
  )
}

/** Names are drawn with our font unless the shop uploads its own. Say so before anything is cut. */
function ShopFont({ used }: { used: string[] }) {
  const q = useQuery({ queryKey: ['font'], queryFn: () => api<{ name: string }>('/bulk/font') }),
    { run, busy } = useAction()
  const name = q.data?.name
  return (
    <div className="mt-3 grid gap-2">
      <p className="text-sm">
        {name
          ? `Names are drawn with your font, ${name}.`
          : used.length
            ? `Your drawing uses ${used.join(', ')}. Names will be drawn with our font unless you upload yours.`
            : 'Names are drawn with our font. You can upload your own.'}
      </p>
      <div className="flex flex-wrap gap-2">
        <label className="btn cursor-pointer focus-within:outline-3 focus-within:outline-accent">
          {name ? 'Change font' : 'Upload your font'}
          <input
            type="file"
            className="sr-only"
            accept=".ttf,.otf"
            disabled={busy}
            onChange={e => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) run(() => api('/bulk/font', { form: form({ file: f }) }), 'Font saved')
            }}
          />
        </label>
        {name && (
          <button
            className="btn"
            disabled={busy}
            onClick={() => run(() => api('/bulk/font', { method: 'DELETE' }), 'Using our font again')}
          >
            Use ours
          </button>
        )}
      </div>
    </div>
  )
}

/** Which tag of the drawing this column fills. */
function Column({
  name,
  tags,
  used,
  onPick,
}: {
  name: string
  tags: string[]
  used: string[]
  onPick: (now: string) => void
}) {
  const names = [...new Set([name, ...tags, 'name', 'rank', 'category', 'date', 'serial'])].filter(
    n => n === name || !used.includes(n) || tags.includes(n),
  )
  return (
    <select
      aria-label={`Column ${name}`}
      className="field min-w-28 py-1 text-sm font-semibold"
      value={name}
      onChange={e => onPick(e.target.value)}
    >
      {names.map(n => (
        <option key={n} value={n}>
          {n.replace(/_/g, ' ')}
        </option>
      ))}
      <option value="">Remove this column</option>
    </select>
  )
}

const Step = ({ n, title, children }: { n: number; title: string; children: React.ReactNode }) => (
  <section aria-labelledby={`step-${n}`}>
    <h2 id={`step-${n}`} className="mb-4 flex items-center gap-3">
      <span className="grid size-8 place-items-center rounded-md bg-ink text-lg leading-none font-bold text-surface">
        {n}
      </span>
      {title}
    </h2>
    {children}
  </section>
)

const Check = ({ label, v, on }: { label: string; v: boolean; on: (v: boolean) => void }) => (
  <label className="flex min-h-11 items-center justify-between gap-3 self-end rounded-md bg-fill px-3 py-2 leading-tight">
    {label}
    <input type="checkbox" className="switch" checked={v} onChange={e => on(e.target.checked)} />
  </label>
)

function Vector() {
  const [file, setFile] = useState<File>(),
    [src, setSrc] = useState(''),
    [level, setLevel] = useState(''),
    [invert, setInvert] = useState(false),
    [out, setOut] = useState<any>()
  const { run, busy } = useAction()
  const pick = (f?: File) => {
    if (src) URL.revokeObjectURL(src)
    setFile(f)
    setSrc(f ? URL.createObjectURL(f) : '')
    setOut(undefined)
  }
  return (
    <section className="panel grid min-w-0 gap-4">
      <h2>Clean up a blurry logo</h2>
      <Field label="PNG, JPEG or WebP">
        <input className="field" type="file" accept=".png,.jpg,.jpeg,.webp" onChange={e => pick(e.target.files?.[0])} />
      </Field>
      <Field label={`Darkness: ${level || 'automatic'}`}>
        <input
          type="range"
          className="h-11 w-full"
          min={5}
          max={250}
          value={level || 100}
          onChange={e => setLevel(e.target.value)}
        />
      </Field>
      <Check label="Swap black and white" v={invert} on={setInvert} />
      <button
        className="btn btn-main"
        disabled={!file || busy}
        onClick={async () => {
          const r = await run(
            () => api('/bulk/vectorize', { form: form({ file, threshold: level, invert: invert ? '1' : '0' }) }),
            'Vector ready',
          )
          if (r) setOut(r)
        }}
      >
        Trace logo
      </button>
      {src && (
        <div className="grid grid-cols-2 gap-2">
          <figure>
            <img src={src} alt="Original" className="w-full rounded-md bg-white" />
            <figcaption className="mt-1 text-sm text-quiet">Original</figcaption>
          </figure>
          {out && (
            <figure>
              <img src={out.preview} alt="Traced" className="w-full rounded-md bg-white" />
              <figcaption className="mt-1 text-sm text-quiet">Traced, {out.paths} shapes</figcaption>
            </figure>
          )}
        </div>
      )}
      {out && (
        <div className="flex gap-2">
          <a className="btn" href={out.svg} download>
            SVG
          </a>
          <a className="btn" href={out.pdf} download>
            PDF
          </a>
        </div>
      )}
    </section>
  )
}
