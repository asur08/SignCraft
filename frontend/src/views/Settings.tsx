import { useQuery } from '@tanstack/react-query'
import { api } from '../lib/api'
import { Field, formObject, Select, State, useAction } from '../components/ui'

const ROLES = { owner: 'Owner', designer: 'Designer', counter_staff: 'Counter staff', machine_operator: 'Machine operator' }
const SHOP: [string, string, string?][] = [['name', 'Business name'], ['tagline', 'Tagline'], ['owner_name', 'Owner'], ['phone', 'Phone'], ['email', 'Email', 'email'], ['address', 'Address'], ['shop_hours', 'Shop hours'], ['gstin', 'GSTIN'], ['upi_id', 'UPI ID'],
  ['google_maps_url', 'Google Maps link', 'url'], ['google_review_url', 'Google Business review link', 'url'], ['logo_url', 'Logo link', 'url'], ['primary_color', 'Brand colour', 'color']]
const KEYS: [string, [string, string, boolean][]][] = [
  ['WhatsApp Cloud API', [['whatsapp_phone_number_id', 'Phone number ID', false], ['whatsapp_access_token', 'Access token', true], ['whatsapp_app_secret', 'App secret', true], ['whatsapp_verify_token', 'Verify token', true]]],
  ['Razorpay', [['razorpay_key_id', 'Key ID', false], ['razorpay_key_secret', 'Key secret', true], ['razorpay_webhook_secret', 'Webhook secret', true]]]]

export default function Settings() {
  const q = useQuery({ queryKey: ['settings'], queryFn: () => api('/settings') }), users = useQuery({ queryKey: ['users'], queryFn: () => api('/users') })
  const { run, busy } = useAction(), s = q.data
  const save = (e: React.FormEvent<HTMLFormElement>) => { e.preventDefault(); const f = e.currentTarget, json = formObject(f); run(() => api('/settings', { method: 'PUT', json }), 'Settings saved').then(ok => ok && f.querySelectorAll<HTMLInputElement>('[type=password]').forEach(i => { i.value = '' })) }
  const plan = async (p: string) => { const r = await run(() => api('/billing/subscribe', { json: { plan: p } }), 'Subscription started. Your plan changes once payment is confirmed.'); if (r?.url) location.href = r.url }
  return <div className="max-w-5xl p-3 md:p-5"><h1 className="mb-4">Agency settings</h1><State q={q}>{s && <div className="grid gap-5">
    <form className="panel" onSubmit={save}><h2 className="mb-3">Your shop</h2><div className="grid gap-4 sm:grid-cols-2">{SHOP.map(([k, l, t]) => <Field key={k} label={l}><input className={`field ${t === 'color' ? 'h-11 p-1' : ''}`} name={k} type={t ?? 'text'} defaultValue={s[k]} required={k === 'name'} /></Field>)}</div><button className="btn btn-main mt-4" disabled={busy}>Save shop details</button></form>
    {KEYS.map(([title, fields]) => <form key={title} className="panel" onSubmit={save}><h2 className="mb-1">{title}</h2><p className="mb-3 text-sm break-all text-quiet">Webhook address: {title.startsWith('W') ? s.webhooks.whatsapp : s.webhooks.razorpay}</p>
      <div className="grid gap-4 sm:grid-cols-2">{fields.map(([k, l, secret]) => <Field key={k} label={l}>{secret ? <input className="field" type="password" name={k} autoComplete="off" placeholder={s.secrets[k] ? 'Saved. Type to replace.' : 'Not set'} /> : <input className="field" name={k} defaultValue={s[k]} />}</Field>)}</div><button className="btn mt-4" disabled={busy}>Save {title} keys</button></form>)}
    <section className="panel"><h2 className="mb-2">Staff</h2><ul className="mb-4 divide-y divide-rule">{users.data?.map((u: any) => <li key={u.id} className="flex flex-wrap justify-between gap-2 py-2"><span>{u.name} <span className="text-quiet">{u.email}</span></span><span>{ROLES[u.role as keyof typeof ROLES]}</span></li>)}</ul>
      <form className="grid gap-3 sm:grid-cols-5" onSubmit={e => { e.preventDefault(); const f = e.currentTarget; run(() => api('/users', { json: formObject(f) }), 'Staff added').then(ok => ok && f.reset()) }}>
        <Field label="Name"><input className="field" name="name" required /></Field><Field label="Email"><input className="field" name="email" type="email" required /></Field><Field label="Password"><input className="field" name="password" type="password" minLength={10} required autoComplete="new-password" /></Field><Field label="Role"><Select name="role" options={ROLES} defaultValue="counter_staff" /></Field><button className="btn self-end" disabled={busy}>Add staff</button></form></section>
    <section className="panel"><h2 className="mb-1">SignCraft plan</h2><p className="mb-3">You are on <strong>{s.subscription_plan}</strong> ({s.subscription_status}).</p><div className="flex gap-2">{['starter', 'pro'].filter(p => p !== s.subscription_plan).map(p => <button key={p} className="btn" disabled={busy} onClick={() => plan(p)}>Switch to {p}</button>)}</div></section>
  </div>}</State></div>
}
