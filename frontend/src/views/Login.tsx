import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, STAGES } from '../lib/api'
import { Field, formObject, PublicState, useAction } from '../components/ui'
import { Mark } from '../components/Shell'

const SIGNS = ['New order', 'Designing', 'Proof sent', 'On the machine', 'Ready for pickup']

export default function Login() {
  const [signup, setSignup] = useState(false),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  const nav = useNavigate(),
    qc = useQueryClient()
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const me = await api(signup ? '/auth/signup' : '/auth/login', { json: formObject(e.currentTarget) })
      qc.clear()
      qc.setQueryData(['me'], me)
      nav('/', { replace: true })
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="grid min-h-dvh lg:grid-cols-2">
      {/* The five signs a job passes under, in the colours used on the board. */}
      <ol aria-label="How a job moves through your shop" className="flex lg:flex-col">
        {STAGES.map((s, i) => (
          <li key={s.id} data-stage={s.id} className="plate flex flex-1 items-center max-lg:h-3 lg:px-[max(2rem,6vw)]">
            <span className="text-[clamp(2rem,3.4vw,3.5rem)] leading-none font-bold tracking-tight max-lg:sr-only">
              {SIGNS[i]}
            </span>
          </li>
        ))}
      </ol>
      <div className="mx-auto w-full max-w-md self-center bg-bench px-5 py-10">
        <div className="mb-8 flex items-center gap-3">
          <Mark size={40} />
          <span className="text-2xl font-bold">SignCraft</span>
        </div>
        <h1 className="text-3xl">{signup ? 'Set up your shop' : 'Log in to your shop'}</h1>
        <p className="mt-1 mb-7 text-lg text-quiet">From WhatsApp message to finished job.</p>
        <form onSubmit={submit} className="grid gap-5">
          {signup && (
            <>
              <Field label="Business name">
                <input className="field" name="business" required maxLength={160} />
              </Field>
              <Field label="Your name">
                <input className="field" name="owner" required autoComplete="name" />
              </Field>
              <Field label="Phone">
                <input className="field" name="phone" type="tel" autoComplete="tel" />
              </Field>
            </>
          )}
          <Field label="Email">
            <input className="field" name="email" type="email" required autoComplete="username" />
          </Field>
          <Field label="Password" hint={signup ? 'At least 10 characters' : undefined}>
            <input
              className="field"
              name="password"
              type="password"
              required
              minLength={signup ? 10 : 1}
              autoComplete={signup ? 'new-password' : 'current-password'}
            />
          </Field>
          {error && (
            <p role="alert" className="rounded-md bg-stop-tint px-3 py-2 font-medium text-stop">
              {error}
            </p>
          )}
          <button className="btn btn-main min-h-12 text-lg" disabled={busy}>
            {signup ? 'Create shop' : 'Log in'}
          </button>
        </form>
        {!signup && (
          <details className="mt-3">
            <summary className="min-h-11 py-2.5 font-medium text-accent">I forgot my password</summary>
            <p>Staff: ask the shop owner. They can set a new password for you under Shop settings, Staff.</p>
            <p className="mt-2">
              Owner: contact SignCraft. We send you a private link where you choose a new password yourself.
            </p>
          </details>
        )}
        <button
          type="button"
          className="btn btn-plain mt-1 -ml-4"
          onClick={() => {
            setSignup(!signup)
            setError('')
          }}
        >
          {signup ? 'I already have an account' : 'New shop? Create an account'}
        </button>
      </div>
    </main>
  )
}

/** Opened from a private one-time link. */
export function Reset() {
  const { token } = useParams(),
    path = `/auth/reset/${token}`
  const q = useQuery({ queryKey: ['reset', token], queryFn: () => api<{ name: string }>(path), staleTime: Infinity }),
    { run, busy } = useAction(),
    [done, setDone] = useState(false)
  return (
    <main className="mx-auto grid min-h-dvh w-full max-w-md content-center gap-6 px-5 py-10">
      <div className="flex items-center gap-3">
        <Mark size={40} />
        <span className="text-2xl font-bold">SignCraft</span>
      </div>
      {done ? (
        <div role="status" className="grid gap-4">
          <h1>Your new password is saved</h1>
          <p>Every phone and computer you were logged in on is now logged out.</p>
          <Link className="btn btn-main justify-self-start" to="/login">
            Log in
          </Link>
        </div>
      ) : (
        <PublicState q={q} gone="This link was already used or is too old. Ask for a new one.">
          <h1>Hello {q.data?.name}, choose a new password</h1>
          <form
            className="grid gap-4"
            onSubmit={async e => {
              e.preventDefault()
              if ((await run(() => api(path, { json: formObject(e.currentTarget) }))) !== undefined) setDone(true)
            }}
          >
            <Field label="New password" hint="At least 10 characters">
              <input
                className="field"
                name="password"
                type="password"
                minLength={10}
                required
                autoComplete="new-password"
              />
            </Field>
            <button className="btn btn-main justify-self-start" disabled={busy}>
              Save password
            </button>
          </form>
        </PublicState>
      )}
    </main>
  )
}
