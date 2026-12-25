import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { api, inr } from '../lib/api'
import { Brand, PublicState, Two, useAction } from '../components/ui'

export default function Pay() {
  const { linkId } = useParams(),
    { run, busy } = useAction()
  const q = useQuery({ queryKey: ['pay', linkId], queryFn: () => api(`/public/pay/${linkId}`) }),
    p = q.data
  return (
    <main className="mx-auto min-h-dvh max-w-md bg-surface sm:border-x sm:border-rule">
      <PublicState q={q}>
        {p && (
          <>
            <Brand tenant={p.tenant} title={p.job.title} detail={p.job.number} />
            <div className="grid justify-items-center gap-5 p-6 text-center">
              <p className="text-6xl font-bold tabular-nums">{inr(p.amount)}</p>
              {p.online_url && (
                <a className="btn btn-main min-h-14 w-full flex-col gap-0 text-lg" href={p.online_url}>
                  <Two en="Pay online by card or UPI" ml="ഓൺലൈനായി പണമടയ്ക്കാം" />
                </a>
              )}
              {p.payable ? (
                p.qr ? (
                  <>
                    <img
                      width={240}
                      height={240}
                      alt="UPI QR code"
                      className="rounded-lg bg-white border border-rule p-3"
                      src={`data:image/svg+xml;utf8,${encodeURIComponent(p.qr)}`}
                    />
                    <a className="btn btn-go min-h-14 w-full flex-col gap-0 text-lg" href={p.upi_uri}>
                      <Two en="Pay with a UPI app" ml="യുപിഐ ആപ്പ് വഴി അടയ്ക്കാം" />
                    </a>
                    <p className="text-quiet">UPI ID: {p.upi_id}</p>
                  </>
                ) : (
                  !p.online_url && <p>Please pay at the counter or call {p.tenant.phone}.</p>
                )
              ) : (
                <p className="text-lg font-semibold">
                  {p.cancelled
                    ? 'This job was cancelled. The shop will contact you about any money you paid.'
                    : p.status === 'captured'
                      ? 'Paid. Thank you!'
                      : 'This link is no longer needed.'}
                </p>
              )}
              {p.payable &&
                p.qr &&
                (p.claimed ? (
                  <p role="status" className="font-semibold">
                    Thank you. The shop will check and confirm.
                  </p>
                ) : (
                  <button
                    className="btn w-full flex-col gap-0"
                    disabled={busy}
                    onClick={() => run(() => api(`/public/pay/${linkId}/claim`, { json: {} }))}
                  >
                    <Two en="I have paid" ml="ഞാൻ പണം അടച്ചു" />
                  </button>
                ))}
            </div>
          </>
        )}
      </PublicState>
    </main>
  )
}
