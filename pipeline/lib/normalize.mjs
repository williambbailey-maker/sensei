// Normalize in batches. The rules live in the database
// (supabase/normalize_products.sql); this walks normalize_products_batch()
// through the products a batch at a time, so no single call comes near the
// API's time limit however large the pull was. Used by scrape.mjs (end of
// every run), finish.mjs (the chain's "make sure it really finished" step) and
// `npm run normalize`.
import { keyHeaders } from './keys.mjs'

const BATCH = 2000 // products per call
const MIN_BATCH = 250 // a call that times out is retried with half as many, down to this
const MAX_CALLS = 400 // far more than any pull needs; stops a runaway loop

// Runs the walk to its end. Never throws: returns
//   { finished, calls, rows, updated, respelled, error }
// where `finished` is true only if the last batch came back "done".
export async function normalizeAll({ url, key, full = false, log = () => {} }) {
  const out = { finished: false, calls: 0, rows: 0, updated: 0, respelled: 0, error: null }
  let after = null
  let size = BATCH
  while (out.calls < MAX_CALLS) {
    out.calls++
    let res
    let text = ''
    try {
      res = await fetch(`${url}/rest/v1/rpc/normalize_products_batch`, {
        method: 'POST',
        headers: { ...keyHeaders(key), 'Content-Type': 'application/json' },
        body: JSON.stringify({ after_id: after, batch_size: size, full_refresh: full }),
      })
      text = await res.text()
    } catch (e) {
      text = `network error: ${e.message}`
    }
    if (!res || !res.ok) {
      // A timeout or a dropped connection: nothing was saved for this batch
      // (each call is one transaction), so try it again, smaller.
      if (size > MIN_BATCH) {
        size = Math.max(MIN_BATCH, Math.floor(size / 2))
        log(`  normalize: a batch failed, retrying with ${size} products per call`)
        continue
      }
      out.error = `${res ? res.status : ''} ${text}`.trim().slice(0, 200)
      return out
    }
    let r
    try {
      r = JSON.parse(text)
    } catch {
      out.error = `unexpected reply: ${text.slice(0, 120)}`
      return out
    }
    out.rows += r.rows || 0
    out.updated += r.updated || 0
    out.respelled += r.respelled || 0
    if (r.rows) log(`  normalize: ${out.rows} products checked, ${out.updated} filled in`)
    if (r.done) {
      out.finished = true
      return out
    }
    if (!r.last_id) {
      out.error = 'batch returned no position to continue from'
      return out
    }
    after = r.last_id
  }
  out.error = `stopped after ${MAX_CALLS} calls`
  return out
}

// Exact count via PostgREST's Content-Range header. Returns null if the count
// could not be read.
async function count(url, key, filter) {
  try {
    const res = await fetch(`${url}/rest/v1/products?${filter}&select=id`, {
      method: 'HEAD',
      headers: { ...keyHeaders(key), Prefer: 'count=exact', Range: '0-0' },
    })
    const total = (res.headers.get('content-range') || '').split('/')[1]
    return total && total !== '*' ? parseInt(total, 10) : null
  } catch {
    return null
  }
}

// In-stock products, and how many of them still have no clean_brand.
export async function brandCoverage({ url, key }) {
  const inStock = await count(url, key, 'in_stock=eq.true')
  const unbranded = await count(url, key, 'in_stock=eq.true&clean_brand=is.null')
  return { inStock, unbranded }
}

// The two note segments every run carries (pipeline/README.md, "The run note").
export function normalizeNotes(result, coverage) {
  const notes = [result.finished ? 'normalize finished' : `normalize NOT finished: ${result.error || 'unknown error'}`]
  if (coverage.unbranded != null) notes.push(`${coverage.unbranded} in stock without clean_brand`)
  return notes
}
