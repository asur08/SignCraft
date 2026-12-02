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
  return <main className="grid min-h-dvh md:grid-cols-[1fr_minmax(24rem,32rem)]">
    <section className="relative hidden overflow-hidden bg-ink text-white md:block">
      <div className="absolute inset-y-0 left-0 grid w-6 grid-rows-5">{['#0091c8', '#d6246e', '#f2b705', '#ffffff', '#14743f'].map(c => <i key={c} style={{ background: c }} />)}</div>
      <p className="absolute bottom-16 left-20 max-w-md text-5xl leading-[1.08] font-bold" style={{ fontStretch: '115%' }}>From WhatsApp message to finished job.</p>
    </section>
    <form onSubmit={submit} className="flex flex-col justify-center gap-4 bg-white p-8 md:p-12">
      <div className="flex items-center gap-3"><Mark /><h1>{signup ? 'Set up your studio' : 'Log in to SignCraft'}</h1></div>
      {signup && <><Field label="Business name"><input className="field" name="business" required maxLength={160} /></Field>
        <Field label="Your name"><input className="field" name="owner" required autoComplete="name" /></Field>
        <Field label="Phone"><input className="field" name="phone" type="tel" autoComplete="tel" /></Field></>}
      <Field label="Email"><input className="field" name="email" type="email" required autoComplete="username" /></Field>
      <Field label="Password" hint={signup ? 'At least 10 characters' : undefined}>
        <input className="field" name="password" type="password" required minLength={signup ? 10 : 1} autoComplete={signup ? 'new-password' : 'current-password'} /></Field>
      {error && <p role="alert" className="font-semibold text-stop">{error}</p>}
      <button className="btn btn-main" disabled={busy}>{signup ? 'Create studio' : 'Log in'}</button>
      <button type="button" className="btn border-transparent underline" onClick={() => { setSignup(!signup); setError('') }}>{signup ? 'I already have an account' : 'New studio? Create an account'}</button>
    </form>
  </main>
}
