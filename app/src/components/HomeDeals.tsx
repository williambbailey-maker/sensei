import { useCallback, useMemo, useState } from 'react'
import { ProductDetail } from './ProductDetail'
import { eventProps, productFacts } from './ProductCard'
import { track } from '../lib/analytics'
import { homeDeals, pctOff } from '../lib/deals'
import { formatMiles } from '../lib/geo'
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

// Under the home's masthead: the "Best deals" sign, three large deal cards
// (the deal of the day, then the next two picks from other shops), and the
// way to all of them. `top` is the head of the pick.
export function HomeDeals({
  top,
  onAll,
  onAdd,
}: {
  top: Product[]
  onAll: () => void
  onAdd?: (p: Product) => void
}) {
  const [openIndex, setOpenIndex] = useState<number | null>(null)
  const cards = useMemo(() => homeDeals(top), [top])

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

  return (
    <section id="deals" className="wrap home-deals">
      <h2 className="deals-title">
        <span className="mb" style={{ background: 'var(--o)' }} aria-hidden="true">
          D
        </span>
        Best deals
      </h2>
      <div className="dcards">
        {cards.map((p, i) => (
          <DealCard
            key={p.id}
            p={p}
            tag={i === 0 ? 'Deal of the day' : undefined}
            onOpen={(x) => {
              track('deal_open', { ...eventProps(x), where: 'home', rank: x.deal_rank ?? null, pct: pctOff(x), slot: i + 1 })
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
