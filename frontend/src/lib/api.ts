export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code: string,
    public data: any,
  ) {
    super(message)
  }
}

export async function api<T = any>(
  path: string,
  opts: { method?: string; json?: unknown; form?: FormData } = {},
): Promise<T> {
  const { json, form } = opts
  const method = opts.method ?? (json !== undefined || form ? 'POST' : 'GET')
  let res: Response
  try {
    res = await fetch('/api' + path, {
      method,
      headers: { 'X-Requested-With': 'signcraft', ...(json !== undefined && { 'Content-Type': 'application/json' }) },
      body: form ?? (json !== undefined ? JSON.stringify(json) : undefined),
    })
  } catch {
    throw new ApiError('No connection to the server. Check your internet and try again.', 0, 'OFFLINE', null)
  }
  const out = await res.json().catch(() => null)
  if (!res.ok || !out?.success)
    throw new ApiError(out?.error ?? 'The server did not answer. Try again.', res.status, out?.code ?? '', out?.data)
  return out.data
}

/** What a design or photo can be. iPhones make .heic; the server turns those into ordinary photos. */
export const PICTURES = '.pdf,.png,.jpg,.jpeg,.heic,.heif'
export const KEEPS = PICTURES + ',.webp,.ogg,.m4a,.mp3,.webm'

export const inr = (v: string | number) =>
  '₹' + Number(v).toLocaleString('en-IN', { minimumFractionDigits: Number(v) % 1 ? 2 : 0, maximumFractionDigits: 2 })

export const when = (iso?: string | null) =>
  iso
    ? new Date(iso).toLocaleString('en-IN', {
        weekday: 'short',
        day: 'numeric',
        month: 'short',
        hour: 'numeric',
        minute: '2-digit',
      })
    : 'No date'

/** +919847011005 reads as +91 98470 11005; other countries' numbers are left alone. */
export const tel = (p: string) => p.replace(/^\+91(\d{5})(\d{5})$/, '+91 $1 $2')

/** One key per form. The server saves a form once, however many times a shaky connection sends it. */
export const newKey = () =>
  globalThis.crypto?.randomUUID?.() ??
  `${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`
export const localInput = (iso: string) => {
  const d = new Date(iso)
  return new Date(+d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

export const CATEGORIES: Record<string, string> = {
  flex_signage: 'Flex and signage',
  trophies_mementos: 'Trophies and mementos',
  uv_gifts: 'UV gifts',
  laser_cutting: 'Laser cutting',
  print_stationery: 'Print and stationery',
}
export const MACHINES: Record<string, string> = {
  laser: 'Laser',
  uv_print: 'UV print',
  flex_eco: 'Flex / eco',
  framing: 'Framing',
}
export const MODES: Record<string, string> = {
  upi_qr: 'UPI',
  cash: 'Cash',
  card: 'Card',
  bank_transfer: 'Bank transfer',
}
/** The 12% GST rate ended on 22 September 2025. */
export const GST_RATES: Record<string, string> = { 0: '0%', 5: '5%', 18: '18%' }
export const STAGES = [
  { id: 'new', label: 'New / matter pending', color: 'var(--stage-new)' },
  { id: 'designing', label: 'Designing', color: 'var(--stage-designing)' },
  { id: 'proof_sent', label: 'Proof sent', color: 'var(--stage-proof)' },
  { id: 'approved_production', label: 'Approved, on machine', color: 'var(--stage-machine)' },
  { id: 'ready_pickup', label: 'Ready for pickup', color: 'var(--stage-ready)' },
] as const

export const NOT_ON_BOARD: Record<string, string> = { delivered: 'Delivered', cancelled: 'Cancelled' }
export const stageName = (s: string) => STAGES.find(x => x.id === s)?.label ?? NOT_ON_BOARD[s] ?? s

export type Customer = {
  id: string
  name: string
  company_name: string
  phone: string
  email: string
  gstin: string
  address: string
  state_code: string
  total_orders: number
  total_spend: string
  outstanding?: string
}
export type Artwork = {
  id: string
  version: number
  status: 'pending' | 'approved' | 'changes_requested'
  is_bulk: boolean
  rows: number
  proof_link: string
  proof_pdf: string
  thumb: string
  can_repeat: boolean
  print_pdf: string
  print_svg: string
  approved_by: string
  approved_note: string
  approved_at: string | null
  feedback: string
  attachment: string
}
export type Payment = {
  id: string
  amount: string
  type: string
  mode: string
  status: string
  link_id: string | null
  link: string
  paid_at: string | null
  note: string
  by: string
  receipt: string
  voided_at: string | null
  voided_by: string
  void_reason: string
  can_check: boolean
}
export type Job = {
  id: string
  number: string
  title: string
  category: string
  machine: string | null
  specs: string
  quantity: number
  status: string
  due_at: string | null
  total: string
  paid: string
  balance: string
  payment_status: string
  on_credit: boolean
  invoice_number: string | null
  invoice: string
  invoiced_at: string | null
  gst: string
  hsn_code: string
  ready_sent_at: string | null
  contact_name: string
  track_link: string
  bill_gaps?: string[]
  cancelled_bills: { number: string; pdf: string; credit_number: string; credit_pdf: string; reason: string }[]
  files: { name: string; url: string; at: string; by: string }[]
  changes?: { at: string; by: string; changes: { what: string; from: string; to: string; why?: string }[] }[]
  customer: Customer
  artwork: Artwork | null
  versions?: Artwork[]
  payments?: Payment[]
}
/** Who to speak to: the person named on this job, or the customer the phone number is saved for. */
export const personOf = (j: Job) => j.contact_name || j.customer.name

export type RateItem = {
  id: string
  category: string
  name: string
  pricing_type: string
  base_rate: string
  min_units: string
  multiplier: string
  setup_fee: string
  tiers: any
  addons: { name: string; rate: string; per: string }[]
  gst_percent: string
  hsn_code: string
  is_active: boolean
  instant_price: boolean
  aliases?: string
  pack_size: number
}
export type Me = {
  user: { name: string; role: string; email: string }
  tenant: {
    name: string
    color: string
    plan: string
    slug: string
    charges_gst: boolean
    trial_ends_at: string | null
    trial_over: boolean
    locked: boolean
    past_due: boolean
    whatsapp_manual: boolean
    state_code: string
  }
  sandbox: boolean
}
export type Quote = {
  id: string
  number: string
  lines: any[]
  subtotal: string
  gst: string
  total: string
  pdf: string
  status: string
  source: string
  created_at: string
  customer: Customer
}

/** GST state codes (first two digits of a GSTIN), for the place of supply on bills. */
export const STATES: Record<string, string> = {
  '01': 'Jammu and Kashmir',
  '02': 'Himachal Pradesh',
  '03': 'Punjab',
  '04': 'Chandigarh',
  '05': 'Uttarakhand',
  '06': 'Haryana',
  '07': 'Delhi',
  '08': 'Rajasthan',
  '09': 'Uttar Pradesh',
  '10': 'Bihar',
  '11': 'Sikkim',
  '12': 'Arunachal Pradesh',
  '13': 'Nagaland',
  '14': 'Manipur',
  '15': 'Mizoram',
  '16': 'Tripura',
  '17': 'Meghalaya',
  '18': 'Assam',
  '19': 'West Bengal',
  '20': 'Jharkhand',
  '21': 'Odisha',
  '22': 'Chhattisgarh',
  '23': 'Madhya Pradesh',
  '24': 'Gujarat',
  '26': 'Dadra and Nagar Haveli and Daman and Diu',
  '27': 'Maharashtra',
  '29': 'Karnataka',
  '30': 'Goa',
  '31': 'Lakshadweep',
  '32': 'Kerala',
  '33': 'Tamil Nadu',
  '34': 'Puducherry',
  '35': 'Andaman and Nicobar Islands',
  '36': 'Telangana',
  '37': 'Andhra Pradesh',
  '38': 'Ladakh',
  '97': 'Other Territory',
}
/** By name, the shop's own state first. A list of pairs, because an object would sort these codes by number. */
export const statesFor = (own?: string): [string, string][] =>
  Object.entries(STATES).sort((a, b) => Number(b[0] === own) - Number(a[0] === own) || a[1].localeCompare(b[1]))
export const day = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : ''
export type Enquiry = {
  id: string
  name: string
  phone: string
  category: string
  item_id: string | null
  item_name: string
  width: string | null
  height: string | null
  unit: string
  size: string
  quantity: number
  due_at: string | null
  notes: string
  attachment: string
  status: 'new' | 'quoted' | 'closed'
  quote_id: string | null
  summary: string
  created_at: string
}
