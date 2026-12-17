import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { DealCard } from './HomeDeals'
import { ProductCard, eventProps } from './ProductCard'
import { ProductDetail } from './ProductDetail'
import { Select } from './RefineBar'
import { Trail } from './Trail'
import { track } from '../lib/analytics'
import { requestLocation } from '../lib/geo'
import { BOROUGHS, formatLabel } from '../lib/labels'
import { productMiles } from '../lib/rank'
import { dealOfTheDay, shareDeal } from '../lib/deals'
import { cleanTitle } from '../lib/labels'
import { EMPTY_FILTERS, type LatLng, type Product } from '../lib/types'

type Sort = 'mix' | 'discount' | 'price-asc' | 'distance'
const SORT_LABELS: Record<Sort, string> = {
  mix: 'Best mix',
  discount: 'Biggest discount',
  'price-asc': 'Price: low to high',
  distance: 'Nearest first',
}
// Product types in the order the rest of the app lists them.
const TYPES = ['flower', 'pre-rolls', 'vaporizers', 'edibles', 'concentrates', 'tinctures', 'topicals']
const PAGE = 25
// The static deal pages seo/build.py writes (a page that stops being built
// redirects here, so a link never dead-ends).
const DEAL_PAGES: [string, string][] = [
  ['manhattan', 'Manhattan'],
  ['brooklyn', 'Brooklyn'],
  ['queens', 'Queens'],
  ['flower', 'Flower'],
  ['pre-rolls', 'Pre-rolls'],
  ['vaporizers', 'Vapes'],
  ['edibles', 'Edibles'],
  ['concentrates', 'Concentrates'],
  ['under-20', 'Under $20'],
]

const off = (p: Product) => (p.price_was && p.price_min ? 1 - p.price_min / p.price_was : 0)

// The deals page (/deals): every item refresh_deals() picked from today's
// menus, about 300 markdowns of 20% or more spread across product type and
// borough. Filter by type and place, sort, and tap a row for the product
// detail, which steps through the list like results do.
export function DealsPage({
  products,
  loading,
  error,
  onBack,
  onAdd,
  query = '',
}: {
  products: Product[]
  loading: boolean
  error: boolean
  onBack: () => void
  onAdd?: (p: Product) => void
  // The query string the page was opened with. The static deal pages and
  // shared deals link here: ?type=pre-rolls, ?where=Brooklyn,
  // ?sort=discount|price, ?deal=<product id>.
  query?: string
}) {
  const asked = useMemo(() => {
    const q = new URLSearchParams(query)
    const t = (q.get('type') ?? '').toLowerCase()
    const w = BOROUGHS.find((b) => b.toLowerCase() === (q.get('where') ?? '').toLowerCase()) ?? null
    const s = q.get('sort')
    return {
      type: TYPES.includes(t) ? t : null,
      borough: w,
      sort: (s === 'discount' ? 'discount' : s === 'price' ? 'price-asc' : 'mix') as Sort,
      deal: q.get('deal'),
    }
  }, [query])
  const [type, setType] = useState<string | null>(asked.type)
  const [borough, setBorough] = useState<string | null>(asked.borough)
  const [userLoc, setUserLoc] = useState<LatLng | null>(null)
  const [sort, setSort] = useState<Sort>(asked.sort)
  const [locating, setLocating] = useState(false)
  const [locError, setLocError] = useState('')

  const typeCounts = useMemo(() => {
    const m: Record<string, number> = {}
    for (const p of products) if (p.category) m[p.category] = (m[p.category] ?? 0) + 1
    return m
  }, [products])

  const list = useMemo(() => {
    const kept = products.filter(
      (p) => (!type || p.category === type) && (!borough || p.store?.borough === borough),
    )
    if (sort === 'discount') return [...kept].sort((a, b) => off(b) - off(a) || (a.price_min ?? 0) - (b.price_min ?? 0))
    if (sort === 'price-asc') return [...kept].sort((a, b) => (a.price_min ?? Infinity) - (b.price_min ?? Infinity))
    if (sort === 'distance' && userLoc) {
      const f = { ...EMPTY_FILTERS, userLoc }
      return [...kept].sort((a, b) => (productMiles(a, f) ?? Infinity) - (productMiles(b, f) ?? Infinity))
    }
    return kept
  }, [products, type, borough, sort, userLoc])
  const shops = useMemo(() => new Set(list.map((p) => p.store?.slug)).size, [list])

  // 25 at a time; a new filter starts back at 25 (the limit belongs to a list).
  const [lim, setLim] = useState<{ list: Product[]; n: number }>({ list, n: PAGE })
  const limit = lim.list === list ? lim.n : PAGE
  const showUpTo = useCallback((n: number) => setLim({ list, n }), [list])
  const shown = useMemo(() => list.slice(0, limit), [list, limit])

  const filtered = (what: string, value: string | null) => track('deals_filter', { [what]: value })

  // "Near me" lives in the place select: it asks for location, then sorts
  // nearest first across every borough.
  const pickPlace = (v: string) => {
    setLocError('')
    if (v === 'near') {
      filtered('place', 'near')
      setLocating(true)
      requestLocation(
        (loc) => {
          setLocating(false)
          setUserLoc(loc)
          setBorough(null)
          setSort('distance')
        },
        (msg) => {
          setLocating(false)
          setLocError(msg)
        },
      )
      return
    }
    filtered('place', v || null)
    setUserLoc(null)
    if (sort === 'distance') setSort('mix')
    setBorough(v || null)
  }

  const [openIndex, setOpenIndex] = useState<number | null>(null)
  const openProduct = (p: Product) => {
    const i = list.findIndex((x) => x.id === p.id)
    if (i < 0) return
    track('deal_open', { ...eventProps(p), where: 'deals', rank: p.deal_rank ?? null, pct: Math.round(off(p) * 100) })
    setOpenIndex(i)
  }
  const stepDetail = useCallback(
    (delta: 1 | -1) => {
      setOpenIndex((i) => {
        if (i == null) return i
        const n = i + delta
        if (n < 0 || n >= list.length) return i
        if (n >= limit) showUpTo(limit + PAGE)
        track('product_view', { ...eventProps(list[n]), via: 'arrow' })
        return n
      })
    },
    [list, limit, showUpTo],
  )
  const open = openIndex != null ? list[openIndex] : null

  // A shared deal (?deal=<id>) opens on arrival, once, if it is still a deal.
  const pendingDeal = useRef(asked.deal)
  useEffect(() => {
    if (!pendingDeal.current || products.length === 0) return
    const i = list.findIndex((x) => x.id === pendingDeal.current)
    pendingDeal.current = null
    if (i < 0) return
    track('deal_open', { ...eventProps(list[i]), where: 'link', rank: list[i].deal_rank ?? null, pct: Math.round(off(list[i]) * 100) })
    setOpenIndex(i)
  }, [products, list])

  // The deal of the day leads the unfiltered page.
  const plain = !type && !borough && !userLoc && sort === 'mix'
  const hero = useMemo(() => (plain ? dealOfTheDay(products) : null), [plain, products])
  const [shareNote, setShareNote] = useState('')
  const shareHero = async () => {
    if (!hero) return
    const name = cleanTitle(hero.clean_name ?? hero.name ?? 'Unknown', hero.clean_brand ?? hero.brand)
    const how = await shareDeal(hero, name)
    track('deal_share', { ...eventProps(hero), how, where: 'deals' })
    setShareNote(how === 'copied' ? 'Link copied' : how === 'failed' ? '' : 'Shared')
  }

  const waiting = loading && products.length === 0
  const sorts: Sort[] = userLoc ? ['mix', 'distance', 'discount', 'price-asc'] : ['mix', 'discount', 'price-asc']

  return (
    <div className="wrap" style={{ paddingTop: 28 }}>
      <Trail stops={[{ label: 'Deals' }]} onBack={onBack} backLabel="Back to home" />

      <h1 className="poster" style={{ marginTop: 26 }}>
        Deals
      </h1>
      <p className="lede lede-sm" style={{ marginTop: 12 }}>
        Markdowns of 20% or more, spread across every product type and borough.
      </p>
      <p className="meta" style={{ marginTop: 10 }}>
        {waiting
          ? 'Pulling live menus'
          : `${list.length.toLocaleString()} deal${list.length === 1 ? '' : 's'} at ${shops} shop${shops === 1 ? '' : 's'}`}
      </p>

      {hero && (
        <div className="deal-hero">
          <div className="dcards">
            <DealCard p={hero} tag="Deal of the day" onOpen={openProduct} />
          </div>
          <button type="button" className="ghost" onClick={shareHero} style={{ marginTop: 10 }}>
            {shareNote || 'Share this deal'}
          </button>
        </div>
      )}

      {products.length > 0 && (
        <>
          <div className="deal-types" role="group" aria-label="Product type">
            {[null, ...TYPES.filter((t) => typeCounts[t])].map((t) => (
              <button
                key={t ?? 'all'}
                type="button"
                className={`tab ${type === t ? 'tab-on' : ''}`}
                aria-pressed={type === t}
                onClick={() => {
                  filtered('type', t)
                  setType(t)
                }}
              >
                {t ? formatLabel(t) : 'All'}
                <span className="deal-n">{t ? typeCounts[t] : products.length}</span>
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-4" style={{ marginTop: 20 }}>
            <Select
              label="Where"
              value={userLoc ? 'near' : (borough ?? '')}
              onChange={pickPlace}
              options={[
                { value: '', label: 'All boroughs' },
                ...BOROUGHS.map((b) => ({ value: b, label: b })),
                { value: 'near', label: locating ? 'Finding you…' : 'Near me' },
              ]}
              active={borough != null || userLoc != null}
            />
            <div className="ml-auto">
              <Select
                label="Sort"
                value={sort}
                onChange={(v) => {
                  filtered('sort', v)
                  setSort(v as Sort)
                }}
                options={sorts.map((k) => ({ value: k, label: SORT_LABELS[k] }))}
                active={sort !== 'mix'}
              />
            </div>
          </div>
          {locError && (
            <p className="meta" style={{ marginTop: 12 }}>
              {locError}
            </p>
          )}
        </>
      )}

      {waiting ? (
        <p className="meta" style={{ marginTop: 48 }}>
          Pulling live menus
        </p>
      ) : error && products.length === 0 ? (
        <p className="meta" style={{ marginTop: 48 }}>
          Couldn't load the deals right now. Check your connection and refresh.
        </p>
      ) : list.length === 0 ? (
        <div style={{ marginTop: 48 }}>
          <p className="poster">Nothing on sale here</p>
          <p className="lede lede-sm" style={{ marginTop: 14 }}>
            {products.length ? 'Try another product type or borough.' : 'No markdowns on the menus right now. Check back after the next update.'}
          </p>
        </div>
      ) : (
        <>
          <div className="results-list" style={{ marginTop: 20 }}>
            {shown.map((p) => (
              <ProductCard key={p.id} p={p} userLoc={userLoc} onOpen={openProduct} showPct />
            ))}
          </div>
          {open && openIndex != null && (
            <ProductDetail
              p={open}
              index={openIndex}
              total={list.length}
              userLoc={userLoc}
              alsoAt={null}
              lowest={null}
              onClose={() => setOpenIndex(null)}
              onStep={stepDetail}
              onAdd={onAdd}
            />
          )}
          {shown.length < list.length && (
            <div className="load-more">
              <button
                type="button"
                className="cta ghost"
                onClick={() => {
                  track('load_more', { shown: shown.length, total: list.length, where: 'deals' })
                  showUpTo(limit + PAGE)
                }}
              >
                <span>Load more</span>
              </button>
              <p className="meta" style={{ marginTop: 10 }}>
                Showing {shown.length.toLocaleString()} of {list.length.toLocaleString()}
              </p>
            </div>
          )}
        </>
      )}

      {/* The static deal pages: every marked-down item in a borough or a
          product type, not only the ones picked for this list. */}
      <nav className="deal-more" aria-label="More deals">
        <p className="k">More deals</p>
        <p className="deal-more-links">
          {DEAL_PAGES.map(([slug, label]) => (
            <a key={slug} href={`/deals/${slug}/`}>
              {label}
            </a>
          ))}
        </p>
      </nav>
    </div>
  )
}
