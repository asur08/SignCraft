import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, type Me } from '../lib/api'
import { Field, formObject } from '../components/ui'
import { Mark } from '../components/Shell'

function Frame({ title, children }: { title: string; children: React.ReactNode }) {
  return <main className="grid min-h-dvh place-items-center px-4 py-10">
    <div className="w-full max-w-sm">
      <div className="mb-8 grid justify-items-center gap-5 text-center"><Mark size={72} /><h1>{title}</h1></div>
      <div className="grid gap-4 rounded-xl bg-surface p-6 shadow-lift">{children}</div>
    </div>
  </main>
}

/** Opened from the reset email: choose a new password, then go straight in. */
export function ResetPassword() {
  const { token } = useParams(), nav = useNavigate(), qc = useQueryClient()
  const [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const f = formObject(e.currentTarget)
    if (f.password !== f.again) { setError('The two passwords are not the same.'); return }
    setBusy(true); setError('')
    try {
      const me = await api<Me>('/auth/reset-password', { json: { token, password: f.password } })
      qc.clear(); qc.setQueryData(['me'], me)
      nav('/', { replace: true })
    } catch (err) { setError((err as Error).message) } finally { setBusy(false) }
  }
  return <Frame title="Choose a new password">
    <form onSubmit={submit} className="grid gap-4">
      <Field label="New password" hint="At least 10 characters">
        <input className="field" name="password" type="password" required minLength={10} autoComplete="new-password" /></Field>
      <Field label="Type it again"><input className="field" name="again" type="password" required minLength={10} autoComplete="new-password" /></Field>
      {error && <p role="alert" className="rounded-md bg-stop-tint px-3 py-2 font-medium text-stop">{error}</p>}
      <button className="btn btn-main mt-1 min-h-12" disabled={busy}>Save and log in</button>
    </form>
    <Link className="link text-center" to="/login">Back to log in</Link>
  </Frame>
}

/** Opened from the sign-up email: confirms the address. */
export function CheckEmail() {
  const { token } = useParams(), qc = useQueryClient(), once = useRef(false)
  const [state, setState] = useState<{ ok?: string; error?: string }>({})
  useEffect(() => {
    if (once.current) return
    once.current = true
    api<{ email: string }>('/auth/check-email', { json: { token } })
      .then(r => { setState({ ok: r.email }); qc.invalidateQueries({ queryKey: ['me'] }) })
      .catch(err => setState({ error: (err as Error).message }))
  }, [token, qc])
  return <Frame title={state.ok ? 'Email confirmed' : state.error ? 'This link did not work' : 'Checking your link'}>
    <p role="status">{state.ok ? `Thank you. ${state.ok} is confirmed, so you can reset your password by email if you ever forget it.`
      : state.error ?? 'One moment.'}</p>
    <Link className="btn btn-main min-h-12" to="/">Open SignCraft</Link>
  </Frame>
}
