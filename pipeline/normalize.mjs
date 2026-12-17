// Normalize products — runs the deterministic normalization in Supabase
// (clean_brand, clean_name, potency_tier, price_band, experience_level), a
// batch at a time so it finishes on a pull of any size. Every scrape does
// this automatically; run it by hand to re-normalize on demand:
//
//   npm run normalize          # incremental — only rows missing a field
//   FULL=1 npm run normalize   # full refresh — re-normalize everything
//
// Logic lives in the database function (see supabase/normalize_products.sql),
// so this is just the trigger. Needs the same service_role key as the scraper.
import { normalizeAll, brandCoverage } from './lib/normalize.mjs'
const SUPABASE_URL = process.env.SUPABASE_URL || 'https://dywrisybvcorpfhbwgtg.supabase.co'
const SERVICE = (process.env.SUPABASE_SERVICE_ROLE_KEY || '').trim()
const FULL = /^(1|true|yes)$/i.test(process.env.FULL || '')

if (!SERVICE) {
  console.error('ERROR: SUPABASE_SERVICE_ROLE_KEY is not set (see .env).')
  process.exit(1)
}

const r = await normalizeAll({ url: SUPABASE_URL, key: SERVICE, full: FULL, log: console.log })
const c = await brandCoverage({ url: SUPABASE_URL, key: SERVICE })
const coverage = c.inStock != null && c.unbranded != null ? ` In stock: ${c.inStock}, without clean_brand: ${c.unbranded}.` : ''
if (!r.finished) {
  console.error(`normalize did NOT finish (${r.calls} calls, ${r.updated} products filled in): ${r.error}.${coverage}`)
  process.exit(1)
}
console.log(
  `Normalized (${FULL ? 'full' : 'incremental'}): ${r.rows} products checked, ${r.updated} filled in, ` +
    `${r.respelled} brand spellings merged, ${r.calls} call${r.calls === 1 ? '' : 's'}.${coverage}`,
)
