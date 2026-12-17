import { haversineMiles } from './geo'
import type { LatLng, Product } from './types'

// Whole-number percent off the regular price; 0 when the item isn't marked down.
export function pctOff(p: Product): number {
  return p.price_was != null && p.price_min != null && p.price_was > p.price_min
    ? Math.round((1 - p.price_min / p.price_was) * 100)
    : 0
}

// The New York calendar day as a running number, so "today" changes at
// midnight Eastern for everyone.
export function nyDay(now: Date = new Date()): number {
  const ymd = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(now)
  return Math.floor(Date.parse(`${ymd}T00:00:00Z`) / 864e5)
}

// The deal of the day: one of the first twelve picks (refresh_deals' first
// rounds, the best item per product type and borough), a different one each
// New York day. Everyone sees the same deal on the same day.
const HERO_POOL = 12
export function dealOfTheDay(list: Product[], day: number = nyDay()): Product | null {
  const pool = list.slice(0, Math.min(HERO_POOL, list.length))
  return pool.length ? pool[day % pool.length] : null
}

const shopOf = (p: Product) => p.store?.slug ?? p.id

// The home's three cards: the deal of the day, then the next two picks from
// two other shops.
export function homeDeals(list: Product[], day: number = nyDay()): Product[] {
  const hero = dealOfTheDay(list, day)
  if (!hero) return []
  const out = [hero]
  const seen = new Set([shopOf(hero)])
  for (const p of list) {
    if (out.length === 3) break
    if (seen.has(shopOf(p))) continue
    seen.add(shopOf(p))
    out.push(p)
  }
  return out
}

// "Near me": the biggest markdown at each of the three closest shops that
// have a deal, nearest first.
export function nearDeals(list: Product[], loc: LatLng, n = 3): Product[] {
  const best = new Map<string, { p: Product; mi: number }>()
  for (const p of list) {
    if (p.store?.lat == null || p.store?.lng == null) continue
    const cur = best.get(shopOf(p))
    if (cur && pctOff(cur.p) >= pctOff(p)) continue
    best.set(shopOf(p), { p, mi: cur?.mi ?? haversineMiles(loc, { lat: p.store.lat, lng: p.store.lng }) })
  }
  return [...best.values()]
    .sort((a, b) => a.mi - b.mi)
    .slice(0, n)
    .map((x) => x.p)
}

// A link that opens this deal on the deals page.
export function dealUrl(p: Product): string {
  return `https://sensei.nyc/deals?deal=${encodeURIComponent(p.id)}`
}

// Share a deal: the phone's share sheet where there is one, else the link is
// copied. Resolves to what happened so the button can say so.
export async function shareDeal(p: Product, name: string): Promise<'shared' | 'copied' | 'failed'> {
  const pct = pctOff(p)
  const price = p.price_min != null ? `$${Number.isInteger(p.price_min) ? p.price_min : p.price_min.toFixed(2)}` : ''
  const shop = p.store?.name ?? ''
  const text = [`${name}${pct ? `, ${pct}% off` : ''}`, [price, shop].filter(Boolean).join(' at ')].filter(Boolean).join(': ')
  const url = dealUrl(p)
  try {
    if (navigator.share) {
      await navigator.share({ title: 'Sensei deal', text, url })
      return 'shared'
    }
  } catch (e) {
    // Closing the share sheet is not a failure, and not a reason to copy.
    if ((e as { name?: string })?.name === 'AbortError') return 'failed'
  }
  try {
    await navigator.clipboard.writeText(url)
    return 'copied'
  } catch {
    return 'failed'
  }
}
