import { useQuery } from '@tanstack/react-query'
import { api } from '../lib/api'
import { Field, formObject, Select, State, useAction } from '../components/ui'

const ROLES = { owner: 'Owner', designer: 'Designer', counter_staff: 'Counter staff', machine_operator: 'Machine operator' }
const SHOP: [string, string, string?][] = [['name', 'Business name'], ['tagline', 'Tagline'], ['owner_name', 'Owner'], ['phone', 'Phone'], ['email', 'Email', 'email'], ['address', 'Address'], ['shop_hours', 'Shop hours'], ['gstin', 'GSTIN'], ['upi_id', 'UPI ID'],
  ['google_maps_url', 'Google Maps link', 'url'], ['google_review_url', 'Google Business review link', 'url'], ['logo_url', 'Logo link', 'url'], ['primary_color', 'Brand colour', 'color']]
const KEYS: [string, [string, string, boolean][]][] = [
  ['WhatsApp Cloud API', [['whatsapp_phone_number_id', 'Phone number ID', false], ['whatsapp_access_token', 'Access token', true], ['whatsapp_app_secret', 'App secret', true], ['whatsapp_verify_token', 'Verify token', true]]],
  ['Razorpay', [['razorpay_key_id', 'Key ID', false], ['razorpay_key_secret', 'Key secret', true], ['razorpay_webhook_secret', 'Webhook secret', true]]]]

const SECTIONS = [['shop', 'Your shop'], ['whatsapp', 'WhatsApp'], ['razorpay', 'Razorpay'], ['staff', 'Staff'], ['plan', 'Plan']]

export default function Settings() {
  const q = useQuery({ queryKey: ['settings'], queryFn: () => api('/settings') }), users = useQuery({ queryKey: ['users'], queryFn: () => api('/users') })
  const { run, busy } = useAction(), s = q.data
  const save = (e: React.FormEvent<HTMLFormElement>) => { e.preventDefault(); const f = e.currentTarget, json = formObject(f); run(() => api('/settings', { method: 'PUT', json }), 'Settings saved').then(ok => ok && f.querySelectorAll<HTMLInputElement>('[type=password]').forEach(i => { i.value = '' })) }
  const plan = async (p: string) => { const r = await run(() => api('/billing/subscribe', { json: { plan: p } }), 'Subscription started. Your plan changes once payment is confirmed.'); if (r?.url) location.href = r.url }
  return <div className="page ml-0 max-w-5xl"><h1 className="mb-5">Agency settings</h1><State q={q}>{s && <div className="grid items-start gap-6 md:grid-cols-[10rem_minmax(0,1fr)]">
    <nav aria-label="Settings sections" className="flex gap-1 overflow-x-auto md:sticky md:top-8 md:flex-col">{SECTIONS.map(([id, l]) => <a key={id} href={`#${id}`} className="flex min-h-11 items-center rounded-md px-3 text-sm font-medium whitespace-nowrap text-quiet transition-colors hover:bg-fill hover:text-ink">{l}</a>)}</nav>
    <div className="grid min-w-0 gap-9">
    <form id="shop" className="scroll-mt-6" onSubmit={save}><h2 className="mb-3">Your shop</h2><div className="group-list">{SHOP.map(([k, l, t]) => <Field key={k} label={l} className="row"><input className={`field ${t === 'color' ? 'h-11 max-w-24 p-1' : ''}`} name={k} type={t ?? 'text'} defaultValue={s[k]} required={k === 'name'} /></Field>)}</div><button className="btn btn-main mt-4" disabled={busy}>Save shop details</button></form>
    {KEYS.map(([title, fields], i) => <form key={title} id={i ? 'razorpay' : 'whatsapp'} className="scroll-mt-6" onSubmit={save}><h2 className="mb-1">{title}</h2><p className="mb-3 text-sm break-all text-quiet">Webhook address: {title.startsWith('W') ? s.webhooks.whatsapp : s.webhooks.razorpay}</p>
      <div className="group-list">{fields.map(([k, l, secret]) => <Field key={k} label={l} className="row">{secret ? <input className="field" type="password" name={k} autoComplete="off" placeholder={s.secrets[k] ? 'Saved. Type to replace.' : 'Not set'} /> : <input className="field" name={k} defaultValue={s[k]} />}</Field>)}</div><button className="btn mt-4" disabled={busy}>Save {title} keys</button></form>)}
    <section id="staff" className="scroll-mt-6"><h2 className="mb-3">Staff</h2><ul className="group-list mb-4">{users.data?.map((u: any) => <li key={u.id} className="flex flex-wrap justify-between gap-2"><span className="font-medium">{u.name} <span className="block text-sm font-normal text-quiet">{u.email}</span></span><span className="text-quiet">{ROLES[u.role as keyof typeof ROLES]}</span></li>)}</ul>
      <form className="panel grid gap-4 sm:grid-cols-2" onSubmit={e => { e.preventDefault(); const f = e.currentTarget; run(() => api('/users', { json: formObject(f) }), 'Staff added').then(ok => ok && f.reset()) }}>
        <Field label="Name"><input className="field" name="name" required /></Field><Field label="Email"><input className="field" name="email" type="email" required /></Field><Field label="Password" hint="At least 10 characters"><input className="field" name="password" type="password" minLength={10} required autoComplete="new-password" /></Field><Field label="Role"><Select name="role" options={ROLES} defaultValue="counter_staff" /></Field><button className="btn justify-self-start" disabled={busy}>Add staff</button></form></section>
    <section id="plan" className="scroll-mt-6"><h2 className="mb-3">SignCraft plan</h2><div className="panel flex flex-wrap items-center justify-between gap-3"><p>You are on <strong className="font-semibold">{s.subscription_plan}</strong> ({s.subscription_status}).</p><div className="flex gap-2">{['starter', 'pro'].filter(p => p !== s.subscription_plan).map(p => <button key={p} className="btn" disabled={busy} onClick={() => plan(p)}>Switch to {p}</button>)}</div></div></section>
    </div></div>}</State></div>
}
