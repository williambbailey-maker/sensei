import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { AgeGate, useAgeGate } from './components/AgeGate'
import { CartView } from './components/CartView'
import { FooterMark, Masthead } from './components/Masthead'
import { Ways, type Way } from './components/Ways'
import { Menu, type MenuTarget } from './components/Menu'
import { requestLocation } from './lib/geo'
import { SmartSearch } from './components/SmartSearch'
import { TapJourney } from './components/TapJourney'
import { Trail } from './components/Trail'
import { canGoBack, pushScreen, replaceScreen } from './lib/nav'
import { Results } from './components/Results'
import { DealsPage } from './components/DealsPage'
import { HomeDeals } from './components/HomeDeals'
import { Newsletter } from './components/Newsletter'
import {
  fetchDealProducts,
  fetchProductsFor,
  fetchSiteStats,
  fetchStores,
  type SiteStats,
} from './lib/supabase'
import snapshotStats from './lib/snapshotStats.json'
import { prettyStore } from './lib/labels'
import { track, watchScroll } from './lib/analytics'
import {
  EMPTY_FILTERS,
  filtersFromQuery,
  type Cart,
  type Filters,
  type Product,
  type StoreLite,
} from './lib/types'

type View = 'journey' | 'results' | 'cart' | 'deals'

// The deals page has its own address; every other screen lives at /.
const onDealsPath = () => /^\/deals\/?$/.test(window.location.pathname)

export default function App() {
  const [ageOk, confirmAge] = useAgeGate()
  // While the 21+ sheet is up, the page behind it can't be tapped, focused
  // or typed into. Set before paint so there's no frame where it can.
  const behindGate = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const el = behindGate.current
    if (!el) return
    if (ageOk) el.removeAttribute('inert')
    else el.setAttribute('inert', '')
  }, [ageOk])
  const [view, setView] = useState<View>(() => (onDealsPath() ? 'deals' : 'journey'))
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS)
  // Bumped on restart to force the journey to remount at step one, even when
  // we're already on the journey view (e.g. tapping the logo mid-flow).
  const [journeyKey, setJourneyKey] = useState(0)
  // The journey step to open on: 0 from the home, a later one from a trail stop.
  const [journeyStart, setJourneyStart] = useState(0)
  const [products, setProducts] = useState<Product[]>([])
  const [stores, setStores] = useState<StoreLite[]>([])
  // The deals page's full list, fetched the first time the page opens.
  const [dealProducts, setDealProducts] = useState<Product[]>([])
  const [dealsState, setDealsState] = useState<'idle' | 'loading' | 'done' | 'error'>('idle')
  // The head of the pick, for the home's three deal cards.
  const [topDeals, setTopDeals] = useState<Product[]>([])
  // What a link to /deals asked for (?type= ?where= ?sort= ?deal=), read
  // before the address bar is tidied to /deals.
  const dealsQuery = useRef(onDealsPath() ? window.location.search : '')
  const [siteStats, setSiteStats] = useState<SiteStats | null>(null)
  const [loadError, setLoadError] = useState(false)
  // True while the products for the current filter set are being fetched, so
  // the results screen can say "loading" instead of a false "nothing matched".
  const [loading, setLoading] = useState(true)
  // Dummy cart — one store at a time, survives reloads on this device.
  const [cart, setCart] = useState<Cart | null>(() => {
    try {
      const raw = localStorage.getItem('sensei_cart')
      return raw ? (JSON.parse(raw) as Cart) : null
    } catch {
      return null
    }
  })
  useEffect(() => {
    try {
      if (cart) localStorage.setItem('sensei_cart', JSON.stringify(cart))
      else localStorage.removeItem('sensei_cart')
    } catch {
      /* storage unavailable — cart just won't persist */
    }
  }, [cart])

  useEffect(() => {
    fetchStores().then(setStores).catch(() => {})
    fetchSiteStats().then(setSiteStats).catch(() => {})
    fetchDealProducts(12).then(setTopDeals).catch(() => {})
  }, [])

  // Deep links from the SEO pages (/?brand=… /?store=… /?neighborhood=…
  // /?category=… /?entry=… /?near=1) skip the journey and open results with
  // those filters set. Resolved once the stores list is in, since store and
  // neighborhood hints are matched against it.
  const [deepLinked, setDeepLinked] = useState(false)
  // Entries that need no store data (the /start ad page sends people to
  // ?entry=borough) open at once instead of after the stores list arrives,
  // so the home never flashes first.
  useEffect(() => {
    const entry = new URLSearchParams(window.location.search).get('entry')
    if (entry === 'borough' || entry === 'search') {
      setDeepLinked(true)
      goTo(entry)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  useEffect(() => {
    if (deepLinked || stores.length === 0) return
    setDeepLinked(true)
    const q = new URLSearchParams(window.location.search)
    const entry = q.get('near') === '1' ? 'near' : q.get('entry')
    if (
      entry === 'near' ||
      entry === 'borough' ||
      entry === 'search' ||
      entry === 'all' ||
      entry === 'deals' ||
      entry === 'cart'
    ) {
      goTo(entry)
      return
    }
    const f = filtersFromQuery(window.location.search, stores)
    if (!f) return
    setFilters(f)
    setView('results')
    track('deep_link', {
      brand: f.brand,
      dispensary: f.storeName ?? f.store,
      neighborhood: f.neighborhood,
      category: f.format,
    })
  }, [stores, deepLinked])

  // Fetch only the products this filter set can match — when results are
  // requested or refined — instead of the whole catalog up front. Waits for
  // the (tiny) stores list, which scopes the query by location.
  useEffect(() => {
    if (view !== 'results' || stores.length === 0) return
    let live = true
    setLoading(true)
    fetchProductsFor(filters, stores)
      .then((rows) => {
        if (live) setProducts(rows)
      })
      .catch(() => {
        if (live) setLoadError(true)
      })
      .finally(() => {
        if (live) setLoading(false)
      })
    return () => {
      live = false
    }
  }, [view, filters, stores])


  // The full deals list loads once, the first time the deals page opens.
  const loadDeals = () => {
    if (dealsState !== 'idle') return
    setDealsState('loading')
    fetchDealProducts()
      .then((rows) => {
        setDealProducts(rows)
        setDealsState('done')
      })
      .catch(() => setDealsState('error'))
  }
  useEffect(() => {
    if (view === 'deals') loadDeals()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, dealsState])

  // The tab title follows the deals page.
  useEffect(() => {
    if (view !== 'deals') return
    const prev = document.title
    document.title = 'Deals — Sensei'
    return () => {
      document.title = prev
    }
  }, [view])

  // /#drop (older links to the sign-up) lands on the footer sign-up.
  useEffect(() => {
    if (window.location.hash !== '#drop') return
    const t = setTimeout(() => document.getElementById('drop')?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 400)
    return () => clearTimeout(t)
  }, [])

  const go = (v: View) => setView(v)

  const scopedProducts = useMemo(
    () => (cart ? products.filter((p) => p.store?.slug === cart.store.slug) : products),
    [products, cart],
  )
  const addToCart = (p: Product) => {
    if (!p.store) return
    setCart((prev) => {
      if (!prev || prev.store.slug !== p.store!.slug)
        return { store: p.store!, items: [{ product: p, qty: 1 }] }
      const exists = prev.items.some((i) => i.product.id === p.id)
      return {
        ...prev,
        items: exists
          ? prev.items.map((i) => (i.product.id === p.id ? { ...i, qty: i.qty + 1 } : i))
          : [...prev.items, { product: p, qty: 1 }],
      }
    })
  }
  const changeQty = (productId: string, delta: number) =>
    setCart((prev) => {
      if (!prev) return prev
      const items = prev.items
        .map((i) => (i.product.id === productId ? { ...i, qty: i.qty + delta } : i))
        .filter((i) => i.qty > 0)
      return items.length ? { ...prev, items } : null
    })
  const clearCart = () => setCart(null)
  const cartCount = cart?.items.reduce((n, i) => n + i.qty, 0) ?? 0
  const cartTotal = cart?.items.reduce((s, i) => s + (i.product.price_min ?? 0) * i.qty, 0) ?? 0

  const neighborhoodsByBorough = useMemo(() => {
    const map: Record<string, Set<string>> = {}
    for (const st of stores) {
      if (!st.borough || !st.neighborhood) continue
      ;(map[st.borough] ??= new Set()).add(st.neighborhood)
    }
    return Object.fromEntries(Object.entries(map).map(([b, set]) => [b, [...set].sort()]))
  }, [stores])

  // Store counts drive the captions on the location steps.
  const boroughCounts = useMemo(() => {
    const m: Record<string, number> = {}
    for (const st of stores) if (st.borough) m[st.borough] = (m[st.borough] ?? 0) + 1
    return m
  }, [stores])
  const neighborhoodCounts = useMemo(() => {
    const m: Record<string, number> = {}
    for (const st of stores) if (st.neighborhood) m[st.neighborhood] = (m[st.neighborhood] ?? 0) + 1
    return m
  }, [stores])

  // The ways in. "Near me" asks for location and opens results closest
  // first; "Pick a borough" opens the journey screen; "Search" opens the
  // search screen; "See everything" opens results, all, cheapest first.
  // `way` is which of the two screens is showing; null is the home.
  const [way, setWay] = useState<'borough' | 'search' | null>(null)

  // How far down the home people scroll, once they're past the 21+ check.
  const onHome = view === 'journey' && way === null
  useEffect(() => {
    if (onHome && ageOk) return watchScroll('home')
  }, [onHome, ageOk])
  const [locating, setLocating] = useState(false)
  const [wayError, setWayError] = useState('')

  // Every screen change starts at the top; the home's ways-in block is
  // a long way down, and the next screen must not open at that offset.
  // Runs before paint so the new screen never flashes at the old offset, and
  // the browser's own scroll restoration is off so the back gesture doesn't
  // put it back.
  useLayoutEffect(() => {
    try {
      history.scrollRestoration = 'manual'
    } catch {
      /* unsupported */
    }
  }, [])
  useLayoutEffect(() => {
    window.scrollTo({ top: 0 })
  }, [view, way])

  // Browser history mirrors the screen, so the back button steps back inside
  // the app instead of leaving the site.
  const cur = useRef({ view, way })
  useEffect(() => {
    const prev = cur.current
    cur.current = { view, way }
    if (prev.view === view && prev.way === way) return
    // The address bar shows /deals on the deals page and / everywhere else
    // (leaving the query string of a deep link alone until then).
    const url = view === 'deals' ? '/deals' : onDealsPath() ? '/' : undefined
    try {
      const s = history.state
      if (!s || s.view === undefined) replaceScreen({ view, way }, url)
      else if (s.view !== view || s.way !== way) pushScreen({ view, way }, url)
    } catch {
      /* history unavailable */
    }
  }, [view, way])
  useEffect(() => {
    try {
      // /deals/ and /?entry=deals settle on /deals.
      if (!history.state || history.state.view === undefined)
        replaceScreen({ view: cur.current.view, way: null }, cur.current.view === 'deals' ? '/deals' : undefined)
    } catch {
      /* ignore */
    }
    const onPop = (e: PopStateEvent) => {
      const s = e.state
      // Menu and product-detail entries close themselves; only app screens here.
      if (!s || s.view === undefined) return
      if (s.view === cur.current.view && (s.way ?? null) === cur.current.way) return
      cur.current = { view: s.view, way: s.way ?? null }
      setView(s.view)
      setWay(s.way ?? null)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const pickWay = (w: Way) => {
    setWayError('')
    track('journey_step', { step: 'entry', entry: w })
    if (w === 'near') {
      setLocating(true)
      requestLocation(
        (loc) => {
          setLocating(false)
          setFilters({ ...EMPTY_FILTERS, userLoc: loc, radiusMiles: null, sort: 'distance' })
          go('results')
        },
        (msg) => {
          setLocating(false)
          setWayError(msg)
        },
      )
      return
    }
    if (w === 'all') {
      setFilters({ ...EMPTY_FILTERS, sort: 'price-asc' })
      go('results')
      return
    }
    setFilters(EMPTY_FILTERS)
    setJourneyStart(0)
    setJourneyKey((k) => k + 1)
    setWay(w)
    go('journey')
  }

  // The trail's ←: the previous Sensei screen when there is one, else the
  // fallback (the home, unless a screen names somewhere closer).
  const back = (fallback?: () => void) => {
    if (canGoBack()) history.back()
    else (fallback ?? restart)()
  }

  // Back to the home.
  const restart = () => {
    setFilters(EMPTY_FILTERS)
    setWayError('')
    setWay(null)
    setJourneyStart(0)
    setJourneyKey((k) => k + 1)
    go('journey')
  }

  // The menu. Deals = the deals page; Cart = the cart, or home if empty.
  const [menuOpen, setMenuOpen] = useState(false)
  const goTo = (t: MenuTarget) => {
    if (t === 'deals') {
      setWay(null)
      go('deals')
      return
    }
    if (t === 'cart') {
      if (cart) go('cart')
      else restart()
      return
    }
    pickWay(t)
  }
  const currentItem: MenuTarget | null = view === 'cart' ? 'cart' : view === 'deals' ? 'deals' : view === 'journey' ? way : null

  // Headline numbers, one definition (a shop = an active store with at least
  // one item in stock). Shops and neighborhoods come from the store list,
  // which loads fast from live_stores. Items come from site_stats when it
  // answers, else the count from the last SEO snapshot (lib/snapshotStats.json,
  // written by seo/build.py), shown approximately.
  const storeCount = stores.length > 0 ? stores.length : (siteStats?.shops ?? null)
  const hoodTotal = stores.length > 0 ? Object.keys(neighborhoodCounts).length : (siteStats?.neighborhoods ?? null)
  const productCount = siteStats?.in_stock ?? (snapshotStats.in_stock || null)
  // When prices were last checked, to the minute, in New York time (the
  // footer's one statement of how fresh everything on the site is).
  const pricesChecked = useMemo(() => {
    const iso = (snapshotStats as { last_scrape?: string }).last_scrape
    const t = iso ? new Date(iso) : null
    if (!t || Number.isNaN(t.getTime())) return null
    return t.toLocaleString('en-US', {
      timeZone: 'America/New_York',
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      timeZoneName: 'short',
    })
  }, [])

  return (
    <div className="min-h-full">
      {!ageOk && <AgeGate onConfirm={confirmAge} />}

      {/* Everything but the 21+ sheet: visible behind it, inert until answered. */}
      <div ref={behindGate}>
      <Menu
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
        current={currentItem}
        storeCount={storeCount}
        hoodCount={hoodTotal}
        cart={cart}
        onGo={goTo}
      />

      {/* "Sensei" left, "Menu" right, a hairline under. Scrolls with the page. */}
      <header className="wrap">
        <div className="top">
          <button type="button" onClick={restart} className="wm">
            Sensei
          </button>
          <button
            type="button"
            onClick={() => {
              track('menu_open', {})
              setMenuOpen(true)
            }}
            className="mnu"
            aria-label="Menu"
          >
            <span className="burger" />
            Menu
          </button>
        </div>
      </header>

      {cart && view !== 'cart' && (
        <div className="wrap">
          <div className="row">
            <span className="meta min-w-0 truncate">
              Building a cart · {cart.store.name ?? prettyStore(cart.store.slug)} · this store only
            </span>
            <span className="flex shrink-0 items-center gap-4">
              <button type="button" onClick={() => go('cart')} className="ghost">
                View · {cartCount}
              </button>
              <button type="button" onClick={clearCart} className="ghost">
                Clear
              </button>
            </span>
          </div>
        </div>
      )}

      {loadError && (
        <div className="wrap pt-4">
          <p className="meta text-ink">Couldn't reach the menu right now. Check your connection and refresh.</p>
        </div>
      )}

      {view === 'journey' && way === null && (
        <main className="home-grid">
          <Masthead storeCount={storeCount} productCount={productCount} neighborhoods={hoodTotal} />
          {/* Deals sit under the masthead: after it on phones, and in a full
              row under the masthead and the ways-in rows on desktop. */}
          <HomeDeals top={topDeals} onAll={() => goTo('deals')} onAdd={addToCart} />
          <Ways onPick={goTo} busy={locating ? 'near' : null} error={wayError} />
        </main>
      )}

      {view === 'journey' && way === 'search' && (
        <main>
          <div className="wrap wrap-mid" style={{ paddingTop: 28 }}>
            <Trail stops={[{ label: 'Search' }]} onBack={() => back()} backLabel="Back to home" />
            <div style={{ marginTop: 18 }}>
              <button type="button" onClick={() => pickWay('borough')} className="ghost">
                Pick a borough instead
              </button>
            </div>
            <h1 className="poster" style={{ marginTop: 26 }}>
              Search in your words
            </h1>
          </div>
          <SmartSearch
            autoFocus
            neighborhoodsByBorough={neighborhoodsByBorough}
            onSearch={(f) => {
              setFilters(f)
              go('results')
            }}
          />
        </main>
      )}

      {view === 'journey' && way === 'borough' && (
        <main>
          <TapJourney
            key={journeyKey}
            initial={filters}
            startStep={journeyStart}
            neighborhoodsByBorough={neighborhoodsByBorough}
            boroughCounts={boroughCounts}
            neighborhoodCounts={neighborhoodCounts}
            onDone={(f) => {
              setFilters(f)
              go('results')
            }}
            onClose={restart}
          />
        </main>
      )}

      {view === 'results' && (
        <main>
          <Results
            products={scopedProducts}
            filters={filters}
            neighborhoodsByBorough={neighborhoodsByBorough}
            onChange={setFilters}
            onBack={() => back()}
            onEdit={(step) => {
              setJourneyStart(step)
              setJourneyKey((k) => k + 1)
              setWay('borough')
              go('journey')
            }}
            onAdd={addToCart}
            loading={loading}
          />
        </main>
      )}

      {view === 'deals' && (
        <main>
          <DealsPage
            products={dealProducts}
            loading={dealsState === 'loading' || dealsState === 'idle'}
            error={dealsState === 'error'}
            onBack={() => back()}
            onAdd={addToCart}
            query={dealsQuery.current}
          />
        </main>
      )}

      {view === 'cart' && cart && (
        <main>
          <CartView
            cart={cart}
            onQty={changeQty}
            onClear={() => {
              clearCart()
              go('results')
            }}
            onBack={() => back(() => go('results'))}
          />
        </main>
      )}

      {cartCount > 0 && view !== 'cart' && (
        <button
          type="button"
          onClick={() => go('cart')}
          className="label fixed bottom-7 left-1/2 z-30 -translate-x-1/2 border-2 border-ink bg-field px-6 py-2.5"
        >
          Cart · {cartCount} · ${cartTotal.toFixed(2).replace(/\.00$/, '')}
        </button>
      )}

      <footer className="wrap site-foot" style={{ paddingTop: 96, paddingBottom: 80 }}>
        {/* The weekly-drop sign-up shows on the home only. */}
        {view === 'journey' && way === null && (
          <div id="drop" className="signup">
            <Newsletter source="footer" />
          </div>
        )}
        <div className="contact">
          <a href="mailto:hello@sensei.nyc" aria-label="Email hello@sensei.nyc" title="hello@sensei.nyc" className="ic">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="3"/><path d="M4 7.5l8 5.5 8-5.5"/></svg>
          </a>
          <a href="https://www.instagram.com/sensei.nyc/" target="_blank" rel="noopener noreferrer" aria-label="Instagram" className="ic">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r="1" fill="currentColor" stroke="none"/></svg>
          </a>
        </div>
        <FooterMark />
        <div className="foot-rule" aria-hidden="true" />
        <nav className="foot-links" aria-label="Legal">
          <a href="/terms/">Terms</a>
          <a href="/privacy/">Privacy Policy</a>
          <a href="/about/">About</a>
        </nav>
        <p className="foot">
          <b>Sensei</b> is an independent guide for adults 21 and over. Sensei does not sell or deliver cannabis and is
          not affiliated with any dispensary, delivery service, cultivator, processor, brand, or menu platform.
        </p>
        {pricesChecked && <p className="foot-checked">Prices last checked {pricesChecked}</p>}
      </footer>
      </div>
    </div>
  )
}
