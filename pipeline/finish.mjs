// Last step of the refresh chain (lib/chain.sh), after a scrape that exited
// cleanly. It makes sure normalize really finished, then marks this run's
// pipeline_runs row so the publish workflow on GitHub
// (.github/workflows/refresh-publish.yml) knows the run is over and takes it
// from there: rebuild the SEO pages, publish, email the report.
//
//   npm run finish
//
// The mark is the note segment "chain complete" at the end of
// pipeline_runs.notes, written only here. With it come "normalize finished"
// (or "normalize NOT finished: …"), "N in stock without clean_brand" and
// "finished <time>". See pipeline/README.md, "The run note".
//
// Exit codes: 0 all done · 3 marked complete but normalize did not finish ·
// 1 could not mark the run (no key, no run row from this chain, API error).
import { readFileSync } from 'node:fs'
import { keyHeaders } from './lib/keys.mjs'
import { normalizeAll, brandCoverage, normalizeNotes } from './lib/normalize.mjs'

const SUPABASE_URL = process.env.SUPABASE_URL || 'https://dywrisybvcorpfhbwgtg.supabase.co'
const SERVICE = (process.env.SUPABASE_SERVICE_ROLE_KEY || '').trim()
// When the chain started (ISO time), so a run file left by an earlier run is
// never mistaken for this one.
const CHAIN_STARTED = (process.env.CHAIN_STARTED || '').trim()

function fail(msg) {
  console.error(`finish: ${msg}`)
  process.exit(1)
}

if (!SERVICE) fail('SUPABASE_SERVICE_ROLE_KEY is not set (see .env).')

let run
try {
  run = JSON.parse(readFileSync(new URL('./logs/last-run.json', import.meta.url), 'utf8'))
} catch {
  fail('no logs/last-run.json — the scrape did not record a run, so there is nothing to mark.')
}
if (!run?.id) fail('the scrape did not record which run row it wrote.')
if (CHAIN_STARTED && !(Date.parse(run.written) >= Date.parse(CHAIN_STARTED))) {
  fail('logs/last-run.json is from an earlier run — this scrape did not record a run.')
}

async function sb(path, { method = 'GET', body } = {}) {
  const res = await fetch(`${SUPABASE_URL}/rest/v1/${path}`, {
    method,
    headers: { ...keyHeaders(SERVICE), 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  const text = await res.text()
  if (!res.ok) throw new Error(`${method} ${path.split('?')[0]} -> ${res.status} ${text.slice(0, 200)}`)
  return text ? JSON.parse(text) : null
}

console.log('Checking that normalize finished…')
const norm = await normalizeAll({ url: SUPABASE_URL, key: SERVICE, log: console.log })
const cover = await brandCoverage({ url: SUPABASE_URL, key: SERVICE })

try {
  const rows = await sb(`pipeline_runs?id=eq.${run.id}&select=notes`)
  if (!rows?.length) fail(`run row ${run.id} was not found.`)
  // Replace what the scrape wrote about normalize and coverage with what is
  // true now, then close the note.
  const stale = [/^normalize /, /^match [\d.]+%/, / in stock without clean_brand$/, /^finished /, /^chain /]
  const kept = String(rows[0].notes || '')
    .split(' · ')
    .filter((seg) => seg && !stale.some((re) => re.test(seg)))
  const fresh = [...normalizeNotes(norm, cover)]
  if (cover.inStock && cover.unbranded != null) {
    const matched = cover.inStock - cover.unbranded
    fresh.splice(1, 0, `match ${Math.round((matched / cover.inStock) * 1000) / 10}% (${matched}/${cover.inStock})`)
  }
  const patch = { notes: [...kept, ...fresh, `finished ${new Date().toISOString()}`, 'chain complete'].join(' · ') }
  if (cover.inStock != null && cover.unbranded != null) patch.products_tagged = cover.inStock - cover.unbranded
  await sb(`pipeline_runs?id=eq.${run.id}`, { method: 'PATCH', body: patch })
} catch (e) {
  fail(`could not mark the run complete: ${e.message}`)
}

const lacking = cover.unbranded != null ? `${cover.unbranded} in-stock products have no clean brand` : 'clean-brand count unavailable'
if (norm.finished) {
  console.log(`Normalize finished (${lacking}). Run marked complete.`)
  process.exit(0)
}
console.log(`Normalize did NOT finish: ${norm.error} (${lacking}). Run marked complete anyway, so the pages still rebuild; the report will flag it.`)
process.exit(3)
