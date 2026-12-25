import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { ChevronLeft, ChevronRight, CircleCheck, PencilLine, ZoomIn, ZoomOut } from 'lucide-react'
import { api, when } from '../lib/api'
import { Brand, Field, State, useAction } from '../components/ui'

export default function Proof() {
  const { token } = useParams(),
    path = `/public/proof/${token}`
  const q = useQuery({ queryKey: ['proof', token], queryFn: () => api(path) })
  const [page, setPage] = useState(0),
    [zoom, setZoom] = useState(false),
    [ack, setAck] = useState(false),
    [editing, setEditing] = useState(false)
  const { run, busy } = useAction(),
    p = q.data
  const approve = () => run(() => api(`${path}/approve`, { json: { acknowledged: ack } }), 'Approved')
  const change = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    run(() => api(`${path}/changes`, { form }), 'Changes sent')
  }
  return (
    <main className="mx-auto min-h-dvh max-w-3xl bg-surface sm:border-x sm:border-rule">
      <State q={q}>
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
            <div className="grid gap-4 p-4">
              {p.job.specs && <p className="whitespace-pre-line">{p.job.specs}</p>}
              {p.status === 'approved' ? (
                <Done
                  title="Approved for print"
                  text={`You approved this on ${when(p.approved_at)}. We will start work soon.`}
                />
              ) : p.superseded ? (
                <Done title="There is a newer version" text="Open the latest link we sent you on WhatsApp." />
              ) : p.status === 'changes_requested' ? (
                <Done
                  title="Changes sent to the designer"
                  text={`“${p.feedback}” A new proof will reach you on WhatsApp.`}
                />
              ) : editing ? (
                <form onSubmit={change} className="grid gap-4">
                  <Field label="What should we change?">
                    <textarea
                      name="note"
                      className="field"
                      rows={4}
                      required
                      maxLength={3000}
                      placeholder="Name 7: spelling should be Sreelakshmi"
                    />
                  </Field>
                  <Field label="Add a photo or voice note (optional)">
                    <input
                      name="attachment"
                      type="file"
                      className="field"
                      accept=".png,.jpg,.jpeg,.pdf,.webm,.ogg,.m4a,.mp3"
                    />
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
                  <div className="sticky bg-surface bottom-0 z-10 -mx-4 grid gap-3 border-y border-rule p-4 pb-[calc(1rem+env(safe-area-inset-bottom))]">
                    <label className="flex gap-3 font-medium">
                      <input
                        type="checkbox"
                        className="mt-0.5 size-6 shrink-0"
                        checked={ack}
                        onChange={e => setAck(e.target.checked)}
                      />
                      I have verified all spellings, dates, dimensions, and layout details.
                    </label>
                    <button className="btn btn-go min-h-14 w-full text-lg" disabled={!ack || busy} onClick={approve}>
                      <CircleCheck size={22} />
                      Approve for print / cut
                    </button>
                  </div>
                  <button className="btn min-h-14" onClick={() => setEditing(true)}>
                    <PencilLine size={18} />
                    Request changes
                  </button>
                  <p className="text-sm text-quiet">
                    When you approve, we save the time, your IP address and device with this version.
                  </p>
                </>
              )}
              {p.tenant.phone && (
                <p>
                  Questions? Call{' '}
                  <a className="link" href={`tel:${p.tenant.phone}`}>
                    {p.tenant.phone}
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
const Done = ({ title, text }: { title: string; text: string }) => (
  <div role="status" className="rounded-lg bg-bench p-5">
    <h2 className="mb-1">{title}</h2>
    <p>{text}</p>
  </div>
)
