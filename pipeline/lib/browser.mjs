// Helpers for platforms whose API only answers the store's own website: load
// the menu page once, copy the request the site makes, then replay it from
// inside that page so cookies, origin and referer match exactly.

// Load `url` and return the first request matching `pattern` (a RegExp on
// the URL, or a function of the Playwright request) as
// { url, method, headers, body }, or throw after `timeout` ms.
export async function captureRequest(page, url, pattern, { timeout = 30000 } = {}) {
  const match = typeof pattern === 'function' ? pattern : (r) => pattern.test(r.url())
  let found = page.waitForRequest(match, { timeout })
  found.catch(() => {}) // handled below
  await page.goto(url, { waitUntil: 'domcontentloaded' })
  // Many menus only load once an age gate is answered: if nothing matched
  // after a few seconds, answer it and keep waiting.
  const early = await Promise.race([found.then((r) => r), new Promise((r) => setTimeout(() => r(null), 6000))])
  let req = early
  if (!req) {
    if (await clickAgeGate(page)) found = found.catch(() => page.waitForRequest(match, { timeout }))
    req = await found
  }
  // Sites often redirect right after this (a trailing slash, /nyc -> /nyc/menu);
  // a fetch started during that navigation is cancelled ("Failed to fetch").
  await page.waitForLoadState('load').catch(() => {})
  await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {})
  await new Promise((r) => setTimeout(r, 1500))
  let body = req.postData() || null
  try {
    body = body ? JSON.parse(body) : null
  } catch {
    /* keep as text */
  }
  return { url: req.url(), method: req.method(), headers: req.headers(), body }
}

// fetch() run inside the page. Only app-level headers are passed on (the
// browser sets origin, referer, cookies and user-agent itself).
export async function pageFetch(page, url, { method = 'GET', headers = {}, body } = {}) {
  const h = {}
  for (const [k, v] of Object.entries(headers)) {
    if (/^(x-|api-key|apikey|authorization|content-type|accept$|storeid$)/i.test(k) && !/^x-request-id$/i.test(k)) h[k] = v
  }
  if (body !== undefined && !h['content-type']) h['content-type'] = 'application/json'
  let res
  // A navigation in progress cancels in-page fetches; wait and try again.
  for (let attempt = 0; ; attempt++) {
    try {
      res = await page.evaluate(
    async ({ url, method, h, body }) => {
      // Default credentials (same-origin): an API that answers "any origin"
      // is refused by the browser when cookies are forced onto the request.
      const r = await fetch(url, { method, headers: h, body: body === undefined ? undefined : typeof body === 'string' ? body : JSON.stringify(body) })
      const text = await r.text()
      return { status: r.status, ok: r.ok, text }
    },
    { url, method, h, body },
      )
      break
    } catch (e) {
      if (!/Failed to fetch|context was destroyed|navigation/i.test(e.message) || attempt >= 3) throw e
      await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {})
      await new Promise((r) => setTimeout(r, 2000))
    }
  }
  if (!res.ok) throw new Error(`${res.status} ${method} ${url.slice(0, 120)}`)
  return JSON.parse(res.text)
}

// pageFetch with polite retries: 429/5xx back off 2s, 4s, 8s then give up.
export async function pageFetchRetry(page, url, opts) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await pageFetch(page, url, opts)
    } catch (e) {
      const status = parseInt(e.message, 10)
      if (!(status === 429 || status >= 500) || attempt >= 3) throw e
      await new Promise((r) => setTimeout(r, 2000 * 2 ** attempt))
    }
  }
}

// Click a short "I'm 21 / Yes / Enter" style button if one is showing.
// Returns true when something was clicked.
export async function clickAgeGate(page) {
  const gate = page
    .locator('button, a, [role="button"]')
    .filter({ hasText: /^\s*(i'?m|i am|yes|enter|confirm|agree|continue)\b|\b21\b/i })
    .filter({ hasNot: page.locator('img') })
    .first()
  const label = (await gate.innerText({ timeout: 1500 }).catch(() => '')).trim()
  if (!label || label.length > 40 || !(await gate.isVisible().catch(() => false))) return false
  await gate.click({ timeout: 3000 }).catch(() => {})
  console.log(`    clicked "${label.slice(0, 30)}" (age gate)`)
  await new Promise((r) => setTimeout(r, 3000))
  return true
}

// Store name/address/coords from a store record, matched defensively.
// The parts of a platform's store record that describe hours, contact and
// ordering, kept as the platform sent them (stores.info_raw). Nothing is
// interpreted here: hours, phone, website, pickup and delivery are mapped from
// this in the database once the real shape of each platform's record has been
// read, so no field is ever guessed. Small on purpose: matching keys only,
// a few levels deep, at most ~16 KB.
const INFO_KEY = /hour|schedule|open|clos|day|time|phone|tel|web|site|url|link|email|pickup|pick_up|curbside|deliver|order|service|fulfil|type|special|holiday|status|tz|zone/i
const INFO_SKIP = /image|logo|banner|photo|menu_?items|products|categories|description|seo|meta_?title|html|css|token|secret|key$/i
export function pickInfoRaw(o, depth = 0) {
  if (o == null || depth > 5) return undefined
  if (Array.isArray(o)) {
    const out = o.slice(0, 14).map((v) => pickInfoRaw(v, depth + 1)).filter((v) => v !== undefined)
    return out.length ? out : undefined
  }
  if (typeof o !== 'object') return typeof o === 'string' ? o.slice(0, 300) : o
  const out = {}
  for (const [k, v] of Object.entries(o)) {
    if (INFO_SKIP.test(k)) continue
    if (depth === 0 && !INFO_KEY.test(k)) continue
    const val = pickInfoRaw(v, depth + 1)
    if (val !== undefined) out[k] = val
  }
  if (!Object.keys(out).length) return undefined
  if (depth === 0 && JSON.stringify(out).length > 16000) {
    // Too big: keep the top-level scalars only.
    for (const k of Object.keys(out)) if (typeof out[k] === 'object') delete out[k]
  }
  return out
}

export function pickStoreMeta(o) {
  const meta = {}
  if (!o || typeof o !== 'object') return meta
  if (typeof o.name === 'string' && o.name.trim()) meta.name = o.name.trim()
  const a = o.address && typeof o.address === 'object' ? o.address : o
  const street = a.address1 || a.street || a.line1 || a.addressLine1 || (typeof o.address === 'string' ? o.address : null)
  if (street && /^\d+[a-z]?\s+\S/i.test(String(street).trim()) && !/^\d+(st|nd|rd|th)\b/i.test(String(street).trim())) {
    meta.address = [street, a.city, a.state, a.zip || a.zipcode || a.postalCode].filter(Boolean).join(', ')
  }
  if (typeof a.city === 'string' && a.city.trim()) meta.city = a.city.trim()
  const lat = o.lat ?? o.latitude ?? o.location?.lat ?? o.location?.latitude ?? o._geoloc?.lat
  const lng = o.lng ?? o.long ?? o.longitude ?? o.location?.lng ?? o.location?.longitude ?? o._geoloc?.lng
  if (typeof lat === 'number' && typeof lng === 'number' && lat !== 0) Object.assign(meta, { lat, lng })
  const raw = pickInfoRaw(o)
  if (raw) meta.info_raw = raw
  return meta
}
