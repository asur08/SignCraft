import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api, day } from '../lib/api'
import { Dialog, Field, formObject, Select, State, useAction } from '../components/ui'
import { ShareOrderForm } from '../components/Enquiries'

const ROLES = {
  owner: 'Owner',
  designer: 'Designer',
  counter_staff: 'Counter staff',
  machine_operator: 'Machine operator',
}
const SHOP: [string, [string, string, string?][]][] = [
  [
    'On your bills and customer pages',
    [
      ['name', 'Business name'],
      ['tagline', 'Tagline'],
      ['owner_name', 'Owner'],
      ['phone', 'Phone'],
      ['email', 'Email', 'email'],
      ['address', 'Address'],
      ['shop_hours', 'Shop hours'],
      ['primary_color', 'Brand colour', 'color'],
    ],
  ],
  [
    'Links we send customers',
    [
      ['google_maps_url', 'Google Maps link', 'url'],
      ['google_review_url', 'Google Business review link', 'url'],
    ],
  ],
  [
    'Payments and tax',
    [
      ['upi_id', 'UPI ID'],
      ['gstin', 'GSTIN'],
    ],
  ],
]
const KEYS: [string, [string, string, boolean][]][] = [
  [
    'WhatsApp Cloud API',
    [
      ['whatsapp_phone_number_id', 'Phone number ID', false],
      ['whatsapp_business_id', 'Business account ID', false],
      ['whatsapp_access_token', 'Access token', true],
      ['whatsapp_app_secret', 'App secret', true],
      ['whatsapp_verify_token', 'Verify token', true],
    ],
  ],
  [
    'Razorpay',
    [
      ['razorpay_key_id', 'Key ID', false],
      ['razorpay_key_secret', 'Key secret', true],
      ['razorpay_webhook_secret', 'Webhook secret', true],
    ],
  ],
]

const SECTIONS = [
  ['shop', 'Your shop'],
  ['order', 'Order form'],
  ['staff', 'Staff'],
  ['plan', 'Plan'],
  ['advanced', 'Advanced'],
]
type User = { id: string; name: string; email: string; role: string; active: boolean; you: boolean }

export default function Settings() {
  const q = useQuery({ queryKey: ['settings'], queryFn: () => api('/settings') }),
    users = useQuery({ queryKey: ['users'], queryFn: () => api('/users') })
  const { run, busy } = useAction(),
    s = q.data,
    [sharing, setSharing] = useState(false),
    { hash } = useLocation(),
    [advanced, setAdvanced] = useState(hash === '#advanced')
  useEffect(() => {
    if (hash === '#advanced') setAdvanced(true)
    if (hash && s) document.getElementById(hash.slice(1))?.scrollIntoView()
  }, [hash, !!s])
  const save = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const f = e.currentTarget,
      json: Record<string, unknown> = formObject(f)
    if (f.id === 'shop') json.gst_composition = json.gst_composition === 'on'
    run(() => api('/settings', { method: 'PUT', json }), 'Settings saved').then(
      ok =>
        ok &&
        f.querySelectorAll<HTMLInputElement>('[type=password]').forEach(i => {
          i.value = ''
        }),
    )
  }
  return (
    <div className="page ml-0 max-w-5xl">
      <h1 className="mb-5">Shop settings</h1>
      <State q={q}>
        {s && (
          <div className="grid items-start gap-6 md:grid-cols-[10rem_minmax(0,1fr)]">
            <nav aria-label="Settings sections" className="flex gap-1 overflow-x-auto md:sticky md:top-8 md:flex-col">
              {SECTIONS.map(([id, l]) => (
                <a
                  key={id}
                  href={`#${id}`}
                  onClick={() => id === 'advanced' && setAdvanced(true)}
                  className="flex min-h-11 items-center rounded-md px-3 font-medium whitespace-nowrap text-quiet transition-colors hover:bg-fill hover:text-ink"
                >
                  {l}
                </a>
              ))}
            </nav>
            <div className="grid min-w-0 gap-9">
              <form id="shop" className="scroll-mt-6" onSubmit={save}>
                <h2 className="mb-3">Your shop</h2>
                <Logo url={s.logo} />
                {SHOP.map(([title, fields]) => (
                  <fieldset key={title} className="mb-6">
                    <legend className="mb-2 font-semibold">{title}</legend>
                    <div className="group-list">
                      {fields.map(([k, l, t]) => (
                        <Field key={k} label={l} className="row">
                          <input
                            className={`field ${t === 'color' ? 'h-11 max-w-24 p-1' : ''}`}
                            name={k}
                            type={t ?? 'text'}
                            defaultValue={s[k]}
                            required={k === 'name'}
                          />
                        </Field>
                      ))}
                    </div>
                  </fieldset>
                ))}
                <p className="-mt-3 max-w-prose text-sm text-quiet">
                  Not registered for GST? Leave GSTIN empty. Most shops with sales under ₹40 lakh a year don't need it.
                  Estimates then add no GST and bills are plain bills.
                </p>
                <label className="mt-3 flex items-center gap-3">
                  <input type="checkbox" name="gst_composition" className="switch" defaultChecked={s.gst_composition} />
                  Our GSTIN is under the composition scheme (we can't charge GST, so bills are bills of supply)
                </label>
                <button className="btn btn-main mt-4" disabled={busy}>
                  Save shop details
                </button>
              </form>
              <section id="order" className="scroll-mt-6">
                <h2 className="mb-3">Online order form</h2>
                <div className="panel flex flex-wrap items-center justify-between gap-3">
                  <p>
                    Share one link or QR code. Customers pick from your rate card and their request lands on your board.
                  </p>
                  <button className="btn" onClick={() => setSharing(true)}>
                    Get link and QR code
                  </button>
                </div>
                {sharing && <ShareOrderForm onClose={() => setSharing(false)} />}
              </section>
              <section id="staff" className="scroll-mt-6">
                <h2 className="mb-3">Staff</h2>
                <ul className="group-list mb-4">
                  {users.data?.map((u: User) => (
                    <StaffRow key={u.id} u={u} />
                  ))}
                </ul>
                <form
                  className="panel grid gap-4 sm:grid-cols-2"
                  onSubmit={e => {
                    e.preventDefault()
                    const f = e.currentTarget
                    run(() => api('/users', { json: formObject(f) }), 'Staff added').then(ok => ok && f.reset())
                  }}
                >
                  <Field label="Name">
                    <input className="field" name="name" required />
                  </Field>
                  <Field label="Email">
                    <input className="field" name="email" type="email" required />
                  </Field>
                  <Field label="Password" hint="At least 10 characters">
                    <input
                      className="field"
                      name="password"
                      type="password"
                      minLength={10}
                      required
                      autoComplete="new-password"
                    />
                  </Field>
                  <Field label="Role">
                    <Select name="role" options={ROLES} defaultValue="counter_staff" />
                  </Field>
                  <button className="btn justify-self-start" disabled={busy}>
                    Add staff
                  </button>
                </form>
              </section>
              <section id="plan" className="scroll-mt-6">
                <h2 className="mb-3">SignCraft plan</h2>
                <div className="panel flex flex-wrap items-center justify-between gap-3">
                  <p>
                    {s.subscription_plan === 'paid'
                      ? {
                          active: 'Your plan is paid.',
                          past_due: 'This month is not paid yet.',
                          cancelled: 'Your plan has stopped.',
                        }[s.subscription_status as string]
                      : s.trial_ends_at
                        ? `Your free trial ${new Date(s.trial_ends_at) > new Date() ? 'ends' : 'ended'} on ${day(s.trial_ends_at)}.`
                        : 'You are using SignCraft for free. There is no end date.'}
                  </p>
                  <p className="text-quiet">There is one plan, with everything in it. To pay or stop, contact us.</p>
                </div>
              </section>
              <section id="advanced" className="scroll-mt-6">
                <h2 className="mb-1">Advanced</h2>
                <p className="mb-3 text-quiet">
                  Only for connecting WhatsApp and Razorpay. SignCraft works without these.
                </p>
                <details
                  className="grid gap-6"
                  open={advanced}
                  onToggle={e => setAdvanced((e.target as HTMLDetailsElement).open)}
                >
                  <summary className="min-h-11 py-2.5 font-semibold">Connection keys</summary>
                  <div className="mt-3 grid gap-8">
                    {KEYS.map(([title, fields], i) => (
                      <form key={title} id={i ? 'razorpay' : 'whatsapp'} className="scroll-mt-6" onSubmit={save}>
                        <h3 className="mb-1">{title}</h3>
                        {!i && (
                          <div className="panel mb-3 grid max-w-prose gap-2">
                            <p>
                              <strong className="font-semibold">You don't need these keys to start.</strong> Every
                              message has a Send button that opens your own WhatsApp with the text ready.
                            </p>
                            <p className="text-quiet">
                              For the bot to reply by itself, try it first on a second phone number. Keeping your
                              present shop number needs help from a Meta partner.
                            </p>
                          </div>
                        )}
                        <p className="mb-3 text-sm break-all text-quiet">
                          Webhook address: {title.startsWith('W') ? s.webhooks.whatsapp : s.webhooks.razorpay}
                        </p>
                        <div className="group-list">
                          {fields.map(([k, l, secret]) => (
                            <Field key={k} label={l} className="row">
                              {secret ? (
                                <input
                                  className="field"
                                  type="password"
                                  name={k}
                                  autoComplete="off"
                                  placeholder={s.secrets[k] ? 'Saved. Type to replace.' : 'Not set'}
                                />
                              ) : (
                                <input className="field" name={k} defaultValue={s[k]} />
                              )}
                            </Field>
                          ))}
                        </div>
                        <button className="btn mt-4" disabled={busy}>
                          Save {title} keys
                        </button>
                      </form>
                    ))}
                    <Wording />
                  </div>
                </details>
              </section>
            </div>
          </div>
        )}
      </State>
    </div>
  )
}

/** Upload once; it shows on customer pages, estimates and bills. */
function Logo({ url }: { url: string }) {
  const { run, busy } = useAction()
  const upload = (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return run(() => api('/settings/logo', { form }), 'Logo saved. It shows on your pages, estimates and bills.')
  }
  return (
    <div className="panel mb-6 flex flex-wrap items-center gap-4">
      {url ? (
        <img
          src={url}
          alt="Your logo"
          className="h-16 max-w-40 rounded-md border border-rule bg-white object-contain p-1"
        />
      ) : (
        <p className="min-w-0 flex-1 basis-52">Add your logo. Customers see it on every page, estimate and bill.</p>
      )}
      <div className="flex flex-wrap gap-2">
        <label className="btn cursor-pointer focus-within:outline-3 focus-within:outline-accent">
          {url ? 'Change logo' : 'Upload logo'}
          <input
            type="file"
            className="sr-only"
            accept=".png,.jpg,.jpeg,.webp"
            disabled={busy}
            onChange={e => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) upload(f)
            }}
          />
        </label>
        {url && (
          <button
            type="button"
            className="btn btn-plain"
            disabled={busy}
            onClick={() => run(() => api('/settings/logo', { method: 'DELETE' }), 'Logo removed')}
          >
            Remove
          </button>
        )}
      </div>
    </div>
  )
}

/** Meta only lets a shop write first with wording it has approved. Show the exact words, and what Meta says. */
function Wording() {
  const q = useQuery({
    queryKey: ['wording'],
    queryFn: () => api<{ name: string; text: string }[]>('/settings/templates'),
  })
  const [state, setState] = useState<Record<string, string>>({}),
    { run, busy } = useAction()
  return (
    <details className="panel">
      <summary className="min-h-11 cursor-pointer font-semibold">Messages to get approved at Meta</summary>
      <p className="my-3 max-w-prose text-quiet">
        In WhatsApp Manager, make each of these with the same name, language English and this exact wording.
      </p>
      <ul className="group-list mb-3">
        {q.data?.map(t => (
          <li key={t.name} className="grid gap-1">
            <span className="flex flex-wrap items-center justify-between gap-2">
              <code className="font-semibold">{t.name}</code>
              <span className="flex items-center gap-2">
                {state[t.name] && (
                  <span className={`pill ${state[t.name] === 'approved' ? 'bg-fill' : 'bg-stop-tint text-stop'}`}>
                    {state[t.name]}
                  </span>
                )}
                <button
                  className="btn"
                  type="button"
                  onClick={() => run(() => navigator.clipboard.writeText(t.text), 'Copied')}
                >
                  Copy
                </button>
              </span>
            </span>
            <span className="text-sm break-words">{t.text}</span>
          </li>
        ))}
      </ul>
      <button
        className="btn"
        type="button"
        disabled={busy}
        onClick={() =>
          run(
            async () => setState(await api<Record<string, string>>('/settings/templates/check', { json: {} })),
            'Checked with Meta',
          )
        }
      >
        Check
      </button>
    </details>
  )
}

/** Owner tools for one staff login. Switching off logs them out at once and keeps their past work. */
function StaffRow({ u }: { u: User }) {
  const { run, busy } = useAction(),
    [reset, setReset] = useState(false)
  const patch = (json: object, done: string) => run(() => api(`/users/${u.id}`, { method: 'PATCH', json }), done)
  return (
    <li className={`flex flex-wrap items-center justify-between gap-2 ${u.active ? '' : 'text-quiet'}`}>
      <span className="font-medium">
        {u.name}
        {u.you && ' (you)'}
        {!u.active && <span className="pill ml-2 bg-fill text-quiet">Off</span>}
        <span className="block text-sm font-normal text-quiet">{u.email}</span>
      </span>
      {u.you ? (
        <span className="text-quiet">{ROLES[u.role as keyof typeof ROLES]}</span>
      ) : (
        <span className="flex flex-wrap gap-2">
          <Select
            className="field w-48"
            aria-label={`Role for ${u.name}`}
            options={ROLES}
            value={u.role}
            disabled={busy}
            onChange={e => patch({ role: e.target.value }, 'Role changed')}
          />
          <button className="btn" disabled={busy} onClick={() => setReset(true)}>
            New password
          </button>
          <button
            className="btn"
            disabled={busy}
            onClick={() =>
              patch(
                { active: !u.active },
                u.active ? `${u.name} is switched off and logged out` : `${u.name} can log in again`,
              )
            }
          >
            {u.active ? 'Switch off' : 'Switch on'}
          </button>
        </span>
      )}
      {reset && (
        <Dialog title={`New password for ${u.name}`} onClose={() => setReset(false)}>
          <form
            className="grid gap-4"
            onSubmit={e => {
              e.preventDefault()
              const f = formObject(e.currentTarget)
              patch({ password: f.password }, 'Password changed. Tell them the new one.').then(
                ok => ok !== undefined && setReset(false),
              )
            }}
          >
            <Field label="New password" hint="At least 10 characters. They are logged out and use this next time.">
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
              Set password
            </button>
          </form>
        </Dialog>
      )}
    </li>
  )
}
