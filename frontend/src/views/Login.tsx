import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../lib/api'
import { Field, formObject } from '../components/ui'
import { Mark } from '../components/Shell'

export default function Login() {
  const [signup, setSignup] = useState(false), [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const nav = useNavigate(), qc = useQueryClient()
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    setBusy(true); setError('')
    try {
      const me = await api(signup ? '/auth/signup' : '/auth/login', { json: formObject(e.currentTarget) })
      qc.clear(); qc.setQueryData(['me'], me)
      nav('/', { replace: true })
    } catch (err) { setError((err as Error).message) } finally { setBusy(false) }
  }
  return <main className="grid min-h-dvh place-items-center px-4 py-10">
    <div className="w-full max-w-sm">
      <div className="mb-8 grid justify-items-center gap-5 text-center"><Mark size={72} />
        <div><h1>{signup ? 'Set up your studio' : 'Log in to SignCraft'}</h1><p className="mt-2 text-quiet">From WhatsApp message to finished job.</p></div></div>
      <form onSubmit={submit} className="grid gap-4 rounded-xl bg-surface p-6 shadow-lift">
        {signup && <><Field label="Business name"><input className="field" name="business" required maxLength={160} /></Field>
          <Field label="Your name"><input className="field" name="owner" required autoComplete="name" /></Field>
          <Field label="Phone"><input className="field" name="phone" type="tel" autoComplete="tel" /></Field></>}
        <Field label="Email"><input className="field" name="email" type="email" required autoComplete="username" /></Field>
        <Field label="Password" hint={signup ? 'At least 10 characters' : undefined}>
          <input className="field" name="password" type="password" required minLength={signup ? 10 : 1} autoComplete={signup ? 'new-password' : 'current-password'} /></Field>
        {error && <p role="alert" className="rounded-md bg-stop-tint px-3 py-2 font-medium text-stop">{error}</p>}
        <button className="btn btn-main mt-1 min-h-12" disabled={busy}>{signup ? 'Create studio' : 'Log in'}</button>
      </form>
      <button type="button" className="btn btn-plain mt-4 w-full" onClick={() => { setSignup(!signup); setError('') }}>{signup ? 'I already have an account' : 'New studio? Create an account'}</button>
    </div>
  </main>
}
