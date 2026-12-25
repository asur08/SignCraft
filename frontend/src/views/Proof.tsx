import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import { ChevronLeft, ChevronRight, CircleCheck, PencilLine, ZoomIn, ZoomOut } from 'lucide-react'
import { api, KEEPS, tel, when } from '../lib/api'
import { Brand, Field, PublicState, Two, useAction, useToast } from '../components/ui'

type Row = Record<string, string>
type Fixes = Record<number, Row>

export default function Proof() {
  const { token } = useParams(),
    path = `/public/proof/${token}`,
    nav = useNavigate()
  const q = useQuery({ queryKey: ['proof', token], queryFn: () => api(path) })
  const [page, setPage] = useState(0),
    [zoom, setZoom] = useState(false),
    [ack, setAck] = useState(false),
    [editing, setEditing] = useState(false),
    [fixes, setFixes] = useState<Fixes>({}),
    [fixing, setFixing] = useState<number | null>(null)
  const { run, busy } = useAction(),
    p = q.data,
    names: Row[] = p?.names ?? [],
    fixed = Object.keys(fixes).length
  useEffect(() => {
    if (p?.next) nav(`/proof/${p.next}`, { replace: true }) // the version made from this customer's own corrections
  }, [p?.next])
  const approve = async () => {
    const r = await run(
      () =>
        api<{ token: string }>(`${path}/approve`, {
          json: { acknowledged: ack, fixes: Object.entries(fixes).map(([i, values]) => ({ i: Number(i), values })) },
        }),
      'Approved',
    )
    if (r && r.token !== token) {
      setFixes({})
      setPage(0)
      nav(`/proof/${r.token}`, { replace: true })
    }
  }
  const change = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    run(() => api(`${path}/changes`, { form }), 'Changes sent')
  }
  const deciding = p && p.status === 'pending' && !p.superseded && !p.cancelled
  return (
    <main className="mx-auto min-h-dvh max-w-3xl bg-surface sm:border-x sm:border-rule">
      <PublicState q={q}>
        {p && (
          <>
            <Brand
              tenant={p.tenant}
              title={p.job.title}
              detail={`${p.job.number}, version ${p.version}. ${p.job.quantity} ${p.job.quantity === 1 ? 'piece' : 'pieces'}`}
            />
            <section aria-label="Artwork" className="border-b border-rule">
              <div
                className={`grid h-[46dvh] bg-bench ${zoom ? 'overflow-auto' : 'place-items-center overflow-hidden'}`}
              >
                <img
                  src={`/api${path}/page/${page}`}
                  alt={`Proof page ${page + 1}`}
                  className={zoom ? 'w-[220%] max-w-none bg-white' : 'max-h-[46dvh] max-w-full bg-white object-contain'}
                />
              </div>
              <div className="flex items-center justify-between px-2 py-1">
                <button
                  className="btn btn-icon"
                  aria-label="Previous page"
                  disabled={page === 0}
                  onClick={() => setPage(page - 1)}
                >
                  <ChevronLeft />
                </button>
                <span className="tabular-nums" aria-live="polite">
                  Page {page + 1} of {p.pages}
                </span>
                <button
                  className="btn btn-icon"
                  aria-label={zoom ? 'Zoom out' : 'Zoom in'}
                  onClick={() => setZoom(!zoom)}
                >
                  {zoom ? <ZoomOut /> : <ZoomIn />}
                </button>
                <button
                  className="btn btn-icon"
                  aria-label="Next page"
                  disabled={page >= p.pages - 1}
                  onClick={() => setPage(page + 1)}
                >
                  <ChevronRight />
                </button>
              </div>
            </section>
            <div className="grid gap-5 p-4 sm:px-6">
              {p.job.specs && <p className="whitespace-pre-line">{p.job.specs}</p>}
              {p.cancelled ? (
                <Done
                  title="This order was cancelled"
                  text={`There is nothing to approve. Call ${p.tenant.name} if this is a surprise.`}
                  ml="ഈ ഓർഡർ റദ്ദാക്കി."
                />
              ) : p.status === 'approved' ? (
                <Done
                  title="Approved for print"
                  text={`You approved this on ${when(p.approved_at)}. We will start work soon.`}
                  ml="നിങ്ങൾ അനുമതി നൽകി. ഉടൻ പണി തുടങ്ങും."
                />
              ) : p.superseded ? (
                <Done
                  title="There is a newer version"
                  text="Open the latest link we sent you on WhatsApp."
                  ml="വാട്ട്സ്ആപ്പിൽ അയച്ച പുതിയ ലിങ്ക് തുറക്കുക."
                />
              ) : p.status === 'changes_requested' ? (
                <Done
                  title="Changes sent to the designer"
                  text={`“${p.feedback}” A new proof will reach you on WhatsApp.`}
                  ml="മാറ്റങ്ങൾ കിട്ടി. പുതിയ ഡിസൈൻ വാട്ട്സ്ആപ്പിൽ വരും."
                />
              ) : null}
              {deciding && names.length > 0 && (
                <section aria-labelledby="names">
                  <h2 id="names">
                    {names.length === 1 ? '1 name. Check it.' : `${names.length} names. Check each one.`}
                  </h2>
                  <p className="mt-1 text-quiet">
                    <Two
                      en="A wrong letter? Tap Fix and type it right. You do not have to wait for a new proof."
                      ml="തെറ്റുണ്ടോ? Fix അമർത്തി ശരിയായി എഴുതുക."
                    />
                  </p>
                  <ol className="mt-3 divide-y divide-rule border-y border-rule">
                    {names.map((row, i) => (
                      <li key={i} className="py-3">
                        {fixing === i ? (
                          <Fix
                            path={path}
                            i={i}
                            row={{ ...row, ...fixes[i] }}
                            onCancel={() => setFixing(null)}
                            onSave={v => {
                              const changed = Object.keys(row).some(k => v[k] !== row[k])
                              const { [i]: _, ...rest } = fixes
                              setFixes(changed ? { ...rest, [i]: v } : rest)
                              setFixing(null)
                            }}
                          />
                        ) : (
                          <div className="flex items-center gap-3">
                            <span className="w-7 shrink-0 text-right text-quiet tabular-nums">{i + 1}</span>
                            <div className="min-w-0 flex-1 break-words">
                              {Object.entries({ ...row, ...fixes[i] }).map(([k, v], n) => (
                                <p key={k} className={n ? '' : 'text-xl leading-snug font-bold'}>
                                  {v || <span className="font-normal text-quiet">empty</span>}
                                  {v !== row[k] && (
                                    <s className="ml-2 text-base font-normal text-quiet">
                                      <span className="sr-only">was </span>
                                      {row[k]}
                                    </s>
                                  )}
                                </p>
                              ))}
                            </div>
                            <button
                              className="btn shrink-0"
                              aria-label={`Fix ${i + 1}, ${Object.values(row)[0]}`}
                              onClick={() => setFixing(i)}
                            >
                              Fix
                            </button>
                          </div>
                        )}
                      </li>
                    ))}
                  </ol>
                </section>
              )}
              {deciding &&
                (editing ? (
                  <form onSubmit={change} className="grid gap-4">
                    <Field label="What should we change? / എന്താണ് മാറ്റേണ്ടത്?">
                      <textarea
                        name="note"
                        className="field"
                        rows={4}
                        required
                        maxLength={3000}
                        placeholder="Make the logo bigger, use red letters"
                      />
                    </Field>
                    <Field label="Add a photo or voice note (optional)">
                      <input name="attachment" type="file" className="field" accept={KEEPS} />
                    </Field>
                    <div className="flex gap-2">
                      <button type="button" className="btn" onClick={() => setEditing(false)}>
                        Back
                      </button>
                      <button className="btn btn-main flex-1" disabled={busy}>
                        Send changes
                      </button>
                    </div>
                  </form>
                ) : (
                  <>
                    <div className="sticky bottom-0 z-10 -mx-4 grid gap-3 border-y border-rule bg-surface p-4 pb-[calc(1rem+env(safe-area-inset-bottom))] sm:-mx-6 sm:px-6">
                      <label className="flex gap-3 font-medium">
                        <input
                          type="checkbox"
                          className="mt-0.5 size-6 shrink-0"
                          checked={ack}
                          onChange={e => setAck(e.target.checked)}
                        />
                        <span>
                          <Two
                            en="I have verified all spellings, dates, dimensions, and layout details."
                            ml="അക്ഷരങ്ങളും തീയതികളും അളവുകളും ഞാൻ പരിശോധിച്ചു."
                          />
                        </span>
                      </label>
                      <button
                        className="btn btn-go min-h-14 w-full text-lg"
                        disabled={!ack || busy || fixing !== null}
                        onClick={approve}
                      >
                        <CircleCheck size={22} />
                        {busy
                          ? 'Saving'
                          : fixed
                            ? `Approve with ${fixed} ${fixed === 1 ? 'correction' : 'corrections'}`
                            : 'Approve for print / cut'}
                      </button>
                    </div>
                    <button className="btn min-h-14" onClick={() => setEditing(true)}>
                      <PencilLine size={18} />
                      {names.length ? 'Ask for another change' : 'Request changes'}
                    </button>
                    <p className="text-sm text-quiet">
                      When you approve, we save the time, your IP address and device with this version.
                    </p>
                  </>
                ))}
              <div className="flex flex-wrap items-center gap-x-5">
                {p.tenant.phone && (
                  <a className="link inline-flex min-h-11 items-center" href={`tel:${p.tenant.phone}`}>
                    Questions? Call {tel(p.tenant.phone)}
                  </a>
                )}
                <a className="link inline-flex min-h-11 items-center" href={p.track}>
                  Follow your order
                </a>
              </div>
            </div>
          </>
        )}
      </PublicState>
    </main>
  )
}

/** One plate's words, and a picture of it made fresh from what was typed. */
function Fix({
  path,
  i,
  row,
  onSave,
  onCancel,
}: {
  path: string
  i: number
  row: Row
  onSave: (v: Row) => void
  onCancel: () => void
}) {
  const [v, setV] = useState(row),
    [picture, setPicture] = useState(''),
    [busy, setBusy] = useState(false),
    toast = useToast()
  useEffect(() => () => URL.revokeObjectURL(picture), [picture])
  const clean = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x.trim().replace(/\s+/g, ' ')])),
    empty = Object.values(clean).some(x => !x)
  const show = async () => {
    setBusy(true)
    try {
      const r = await fetch(`/api${path}/plate`, {
        method: 'POST',
        headers: { 'X-Requested-With': 'signcraft', 'Content-Type': 'application/json' },
        body: JSON.stringify({ i, values: clean }),
      })
      if (!r.ok) throw new Error((await r.json().catch(() => null))?.error ?? 'Could not make the picture. Try again.')
      setPicture(URL.createObjectURL(await r.blob()))
    } catch (e) {
      toast(e instanceof TypeError ? 'No connection. Check your internet and try again.' : (e as Error).message, true)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form
      className="grid gap-3 rounded-lg bg-bench p-4"
      onSubmit={e => {
        e.preventDefault()
        onSave(clean)
      }}
    >
      {Object.keys(row).map((k, n) => (
        <Field key={k} label={`${i + 1}. ${k.replace(/_/g, ' ')}`}>
          <input
            className="field text-lg"
            autoFocus={n === 0}
            maxLength={300}
            required
            value={v[k]}
            onChange={e => {
              setV({ ...v, [k]: e.target.value })
              setPicture('')
            }}
          />
        </Field>
      ))}
      {picture && (
        <img src={picture} alt="Your corrected piece" className="w-full rounded-md border border-rule bg-white" />
      )}
      <div className="flex flex-wrap gap-2">
        <button className="btn btn-main" disabled={empty}>
          Keep this
        </button>
        <button type="button" className="btn" disabled={busy || empty} onClick={show}>
          {busy ? 'Drawing' : 'See how it looks'}
        </button>
        <button type="button" className="btn btn-plain" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
}

const Done = ({ title, text, ml }: { title: string; text: string; ml: string }) => (
  <div role="status" className="rounded-lg bg-bench p-5">
    <h2 className="mb-1">{title}</h2>
    <p className="whitespace-pre-line">{text}</p>
    <p lang="ml" className="mt-1 text-quiet">
      {ml}
    </p>
  </div>
)
