import { useCallback, useEffect, useMemo, useState } from 'react'
import { ProductDetail } from './ProductDetail'
import { eventProps, productFacts } from './ProductCard'
import { track } from '../lib/analytics'
import { homeDeals, nearDeals, pctOff } from '../lib/deals'
import { formatMiles, requestLocation } from '../lib/geo'
import type { LatLng, Product } from '../lib/types'

// One large deal card: photo with the −% on it, name, brand and size, the
// sale price beside the regular one, and where. Tapping opens the product.
export function DealCard({
  p,
  tag,
  userLoc,
  onOpen,
}: {
  p: Product
  tag?: string
  userLoc?: LatLng | null
  onOpen: (p: Product) => void
}) {
  const { name, brand, price, was, weights, miles, storeName, place } = productFacts(p, userLoc)
  const [imgOk, setImgOk] = useState(true)
  const pct = pctOff(p)
  const sub = [brand, weights[0]].filter(Boolean).join(' · ')
  const where = [storeName, miles != null ? formatMiles(miles) : place].filter(Boolean).join(' · ')
  return (
    <button type="button" className="dcard" onClick={() => onOpen(p)}>
      <span className="dcard-img">
        {p.image_url && imgOk && <img src={p.image_url} alt="" loading="lazy" onError={() => setImgOk(false)} />}
        {pct > 0 && <span className="deal-pct">−{pct}%</span>}
      </span>
      <span className="dcard-body">
        {tag && <span className="dcard-tag">{tag}</span>}
        <span className="dcard-name">{name}</span>
        {sub && <span className="meta block truncate">{sub}</span>}
        <span className="dcard-price">
          <span className="dcard-now">{price}</span>
          {was && <span className="was">{was}</span>}
        </span>
        <span className="meta block truncate">{where}</span>
      </span>
    </button>
  )
}

// "Dec 16" from the snapshot's price-check date (YYYY-MM-DD).
function shortDate(ymd: string | null | undefined): string | null {
  if (!ymd || !/^\d{4}-\d\d-\d\d/.test(ymd)) return null
  return new Date(`${ymd.slice(0, 10)}T12:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
}

// Under the home's masthead: three large deal cards, then the way to all of them.
// By default the deal of the day and the next two picks from other shops;
// "Near me" swaps in the biggest markdown at each of the three closest shops.
// `top` is the head of the pick; `all` is the full list, which the home only
// asks for (onNeedAll) when someone wants the nearest ones.
export function HomeDeals({
  top,
  all,
  onNeedAll,
  onAll,
  onAdd,
  checked,
}: {
  top: Product[]
  all: Product[] | null
  onNeedAll: () => void
  onAll: () => void
  onAdd?: (p: Product) => void
  checked?: string | null
}) {
  const [userLoc, setUserLoc] = useState<LatLng | null>(null)
  const [locating, setLocating] = useState(false)
  const [locError, setLocError] = useState('')
  const [openIndex, setOpenIndex] = useState<number | null>(null)

  const near = userLoc != null && all != null && all.length > 0
  const cards = useMemo(() => (near ? nearDeals(all!, userLoc!) : homeDeals(top)), [near, all, userLoc, top])

  // The list changed under an open card (near me arrived): close it.
  useEffect(() => setOpenIndex(null), [near])

  const stepDetail = useCallback(
    (delta: 1 | -1) =>
      setOpenIndex((i) => {
        if (i == null) return i
        const n = i + delta
        if (n < 0 || n >= cards.length) return i
        track('product_view', { ...eventProps(cards[n]), via: 'arrow' })
        return n
      }),
    [cards],
  )

  if (cards.length === 0) return null
  const open = openIndex != null ? cards[openIndex] : null
  const when = shortDate(checked)

  const findMe = () => {
    setLocError('')
    track('deals_near', { where: 'home' })
    setLocating(true)
    onNeedAll()
    requestLocation(
      (loc) => {
        setLocating(false)
        setUserLoc(loc)
      },
      (msg) => {
        setLocating(false)
        setLocError(msg)
      },
    )
  }

  return (
    <section id="deals" className="wrap home-deals">
      <div className="home-deals-head">
        <h2 className="k">
          {near ? 'Deals near you' : 'Best deals right now'}
          {when && <small>prices checked {when}</small>}
        </h2>
        {near ? (
          <button type="button" className="ghost" onClick={() => setUserLoc(null)}>
            Citywide
          </button>
        ) : (
          <button type="button" className="ghost" onClick={findMe} disabled={locating}>
            {locating || (userLoc != null && !near) ? 'Finding you…' : 'Near me'}
          </button>
        )}
      </div>
      {locError && (
        <p className="meta" style={{ marginTop: 8 }}>
          {locError}
        </p>
      )}
      <div className="dcards">
        {cards.map((p, i) => (
          <DealCard
            key={p.id}
            p={p}
            tag={!near && i === 0 ? 'Deal of the day' : undefined}
            userLoc={near ? userLoc : null}
            onOpen={(x) => {
              track('deal_open', { ...eventProps(x), where: 'home', rank: x.deal_rank ?? null, pct: pctOff(x), slot: i + 1, near })
              setOpenIndex(i)
            }}
          />
        ))}
      </div>
      <button
        type="button"
        className="board-all"
        onClick={() => {
          track('deals_all', { where: 'home' })
          onAll()
        }}
      >
        <span>See all deals</span>
        <span aria-hidden="true">→</span>
      </button>
      {open && openIndex != null && (
        <ProductDetail
          p={open}
          index={openIndex}
          total={cards.length}
          userLoc={near ? userLoc : null}
          alsoAt={null}
          lowest={null}
          onClose={() => setOpenIndex(null)}
          onStep={stepDetail}
          onAdd={onAdd}
        />
      )}
    </section>
  )
}
