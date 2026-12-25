/**
 * Walks through the demo shop in a real browser: every screen for every role on a phone and a computer, then one
 * order from proof to pickup. Needs a running demo: BASE_URL=http://localhost:8000 npm run test:screens
 * It changes the demo's data, so start from a fresh demo.
 */
import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const BASE = process.env.BASE_URL ?? 'http://localhost:8000'
const PASSWORD = 'Demo@1234'
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }
const COMPUTER = { viewport: { width: 1366, height: 850 } }
const SCREENS = {
  owner: ['/', '/bulk', '/quotes', '/rates', '/customers', '/settings'],
  designer: ['/', '/bulk', '/quotes', '/rates'],
  counter: ['/', '/bulk', '/quotes', '/rates', '/customers'],
  operator: ['/'],
}
const PLATE = `<svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="60mm" viewBox="0 0 120 60">
<rect x="1" y="1" width="118" height="58" fill="none" stroke="#FF0000" stroke-width="0.1"/>
<text x="10" y="25" font-size="10">{{name}}</text><text x="10" y="45" font-size="6">{{rank}}</text></svg>`

const browser = await chromium.launch()
const problems = []

async function open(size, role) {
  const page = await (await browser.newContext(size)).newPage()
  page.setDefaultTimeout(20_000)
  page.on('pageerror', e => problems.push(`${role ?? 'customer'} ${page.url()}: ${e.message}`))
  if (role) {
    await page.goto(`${BASE}/login`)
    await page.fill('input[type=email]', `${role}@mcskochi.in`)
    await page.fill('input[type=password]', PASSWORD)
    await page.keyboard.press('Enter')
    await page.waitForURL(`${BASE}/`)
  }
  return page
}

async function check(page, what) {
  await page.waitForSelector('h1')
  await page.waitForLoadState('networkidle')
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)
  if (wide) problems.push(`${what}: the page slides sideways`)
}

const get = async (page, path) => (await (await page.request.get(`${BASE}/api${path}`)).json()).data

async function everyScreen() {
  for (const [role, paths] of Object.entries(SCREENS))
    for (const [name, size] of Object.entries({ phone: PHONE, computer: COMPUTER })) {
      const page = await open(size, role)
      for (const path of paths) {
        await page.goto(BASE + path)
        await check(page, `${role} ${path} on a ${name}`)
        assert.equal(new URL(page.url()).pathname, path, `${role} was sent away from ${path}`)
      }
      await page.context().close()
    }
}

async function oneOrder() {
  const shop = await open(COMPUTER, 'owner')
  const job = (await get(shop, '/jobs')).find(j => j.status === 'designing')
  assert.ok(job, 'The demo has no job in Designing. Start a fresh demo.')

  await shop.goto(`${BASE}/bulk`)
  await shop.setInputFiles('input[type=file] >> nth=0', {
    name: 'plate.svg',
    mimeType: 'image/svg+xml',
    buffer: Buffer.from(PLATE),
  })
  await shop.waitForSelector('text=Tags: name, rank')
  await shop.fill('textarea', '1. Anjali Menon - 1st\n2. ലക്ഷ്മി കൃഷ്ണൻ - 2nd\n3. Biju Varghes - 3rd')
  await shop.click('text=Read pasted list')
  await shop.locator('label:has-text("Attach to job") select').selectOption(job.id)
  await shop.click('button:has-text("Make 3 pieces")')
  await shop.waitForSelector('text=3 pieces on')

  const made = await get(shop, `/jobs/${job.id}`)
  const customer = await open(PHONE)
  await customer.goto(BASE + new URL(made.versions[0].proof_link, BASE).pathname)
  await customer.click('button[aria-label^="Fix 3"]')
  await customer.fill('form input >> nth=0', 'Biju Varghese')
  await customer.click('text=See how it looks')
  await customer.click('text=Keep this')
  await customer.check('input[type=checkbox]')
  await customer.click('text=Approve with 1 correction')
  await customer.waitForSelector('text=Approved for print')
  await check(customer, 'the proof page')

  const approved = await get(shop, `/jobs/${job.id}`)
  assert.equal(approved.status, 'approved_production')
  assert.equal(approved.artwork.status, 'approved')

  await customer.goto(BASE + new URL(approved.track_link, BASE).pathname)
  await customer.waitForSelector('text=Being made')
  await check(customer, 'the order page')
  await customer.click('text=Pay by UPI')
  await customer.waitForSelector('text=UPI ID')
  await check(customer, 'the payment page')

  const machine = await open(PHONE, 'operator')
  await machine.locator('li', { hasText: job.number }).getByRole('button', { name: 'Finished' }).click()
  await machine.waitForSelector(`text=${job.number} is finished`)
  assert.equal((await get(shop, `/jobs/${job.id}`)).status, 'ready_pickup')
}

try {
  await Promise.all([everyScreen(), oneOrder()])
  assert.deepEqual(problems, [])
  console.log('Every screen and one whole order work.')
} finally {
  await browser.close()
}
