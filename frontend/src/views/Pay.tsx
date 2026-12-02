import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { api, inr } from '../lib/api'
import { State } from '../components/ui'

export default function Pay() {
  const { linkId } = useParams()
  const q = useQuery({ queryKey: ['pay', linkId], queryFn: () => api(`/public/pay/${linkId}`) }), p = q.data
  return <main className="mx-auto min-h-dvh max-w-md bg-white"><State q={q}>{p && <>
    <header className="p-5 text-white" style={{ background: p.tenant.color }}><p className="font-semibold">{p.tenant.name}</p><h1>{p.job.title}</h1><p>{p.job.number}</p></header>
    <div className="grid justify-items-center gap-4 p-6 text-center">
      <p className="text-5xl font-bold tabular-nums">{inr(p.amount)}</p>
      {p.payable ? p.qr ? <><img width={240} height={240} alt="UPI QR code" src={`data:image/svg+xml;utf8,${encodeURIComponent(p.qr)}`} />
        <a className="btn btn-go w-full" href={p.upi_uri}>Pay with a UPI app</a><p>UPI ID: {p.upi_id}</p></> : <p>Please pay at the counter or call {p.tenant.phone}.</p>
        : <p className="text-lg font-semibold">{p.status === 'captured' ? 'Paid. Thank you!' : 'This link is no longer needed.'}</p>}
    </div></>}</State></main>
}
