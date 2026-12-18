#!/usr/bin/env python3
"""
Sensei SEO site generator — Phase 1.

Builds the deployable static SEO site from seo/data/site.json (a live Supabase
snapshot) into seo/dist/:

  /                              home hub
  /dispensaries/<slug>/          67  (LocalBusiness + Breadcrumb JSON-LD)
  /neighborhoods/<slug>/         18  (ItemList + Breadcrumb)
  /brands/<slug>/                15  (ItemList + Breadcrumb)
  /nyc/<category>/                7  (ItemList + Breadcrumb)
  /deals/<borough|type|under-20>/   the marked-down items (/deals itself is the app)
  /sitemap.xml  /robots.txt
  /start  → app/public/start/ (the ad entry page; not in the sitemap)

Mobile-first, Sensei dark identity (cyber yellow on onyx, Inter). Each page
leads with a big card whose primary action is a Sensei app deep-link, then a
curated set — never a dump — and cross-links to the other page types.
Regenerate the snapshot with pull from an unblocked network; then: python build.py
"""

import json
import os
import re
from pathlib import Path
from urllib.parse import quote
from copy_tokens import page_vars, render as render_tokens, violations as copy_violations, _strings as copy_strings

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
SITE = json.loads((ROOT / "data" / "site.json").read_text())
SITE_URL = "https://sensei.nyc"
APP = "https://sensei.nyc"  # the Sensei web app (SPA at the domain root)

# PostHog — baked in at build time. The project key is public (write-only), so
# it's a default fallback like the app's; env overrides it, and setting it to a
# value starting "__" makes the inline script no-op. See ANALYTICS-EVENTS.md.
POSTHOG_KEY = os.environ.get("SENSEI_POSTHOG_KEY", "phc_rqqTjemCGcjixkB3oiNQgB2L9w4yRGyZcYK3iP4mEcXX")
POSTHOG_HOST = os.environ.get("SENSEI_POSTHOG_HOST", "https://us.i.posthog.com")
# Meta Pixel (dataset "sensei.nyc"). Public ID. Set SENSEI_META_PIXEL_ID="" to disable.
META_PIXEL_ID = os.environ.get("SENSEI_META_PIXEL_ID", "1429430855347256")

# Supabase — for the first-party pageview beacon. The anon key is public by
# design (ships in the app bundle; insert-only on pageviews via RLS).
SUPABASE_URL = os.environ.get("SENSEI_SUPABASE_URL", "https://dywrisybvcorpfhbwgtg.supabase.co")
SUPABASE_ANON = os.environ.get(
    "SENSEI_SUPABASE_ANON",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImR5d3Jpc3lidmNvcnBmaGJ3Z3RnIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODAzMDEyMzcsImV4cCI6MjA5NTg3NzIzN30.FgI4VqSYuInl2RDOzeNB4BLVTkYI-PaB7up0JTXmcnw",
)

CAT_LABEL = {"pre-rolls": "Pre-Rolls", "vaporizers": "Vapes", "edibles": "Edibles",
             "flower": "Flower", "concentrates": "Concentrates", "tinctures": "Tinctures",
             "topicals": "Topicals"}
def clabel(c): return CAT_LABEL.get(c, (c or "").title())

def slugify(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (s or "").lower())).strip("-") or "x"

def money(n):
    if n is None or not (float(n) > 0):
        return "—"
    n = round(float(n), 2)
    return f"${int(n)}" if n == int(n) else f"${n:.2f}"

def esc(s):
    return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def thc_ok(p):
    c = p.get("category") or ""
    t = p.get("thc_pct")
    return c in ("flower", "pre-rolls", "vaporizers", "concentrates") and isinstance(t, (int, float)) and 0 < t <= 100

# ---------- editorial copy ----------
# Hand-written per-page copy lives in seo/data/copy/*.json, keyed by page slug
# (dispensary slug, slugified neighborhood/brand name, category key). Every page
# MUST have an entry — the build refuses to emit a page without one, so a thin
# or placeholder page can never ship again.
#   { "<slug>": { "intro": [para, ...], "know": [bullet, ...],
#                 "faq": [{"q": "...", "a": "..."}, ...] } }
COPY_DIR = ROOT / "data" / "copy"
def _load_copy():
    out = {"dispensary": {}, "neighborhood": {}, "brand": {}, "category": {}}
    files = {"dispensary": sorted(COPY_DIR.glob("dispensaries-*.json")),
             "neighborhood": [COPY_DIR / "neighborhoods.json"],
             "brand": [COPY_DIR / "brands.json"],
             "category": [COPY_DIR / "categories.json"]}
    for kind, paths in files.items():
        for p in paths:
            for k, v in json.loads(p.read_text()).items():
                if k in out[kind]:
                    raise SystemExit(f"duplicate copy for {kind} '{k}' in {p.name}")
                out[kind][k] = v
    return out
COPY = _load_copy()

MIN_INTRO_WORDS, MIN_KNOW, MIN_FAQ = 120, 3, 3
def get_copy(kind, key, label):
    c = COPY[kind].get(key)
    if not c:
        raise SystemExit(f"missing copy: {kind} '{key}' ({label}) — add it to seo/data/copy/")
    # Numbers in copy are tokens filled from this page's data (copy_tokens.py);
    # a hand-typed count, price or percentage fails the build.
    v = page_vars(kind, key)
    if v is None:
        raise SystemExit(f"no data for {kind} '{key}'")
    for where, s in copy_strings(c):
        hits = copy_violations(s)
        if hits:
            raise SystemExit(f"hand-typed data number in {kind} '{key}' {where}: {hits} — use a token (python3 seo/copy_tokens.py vars {kind} {key})")
    loc = f"{kind} '{key}'"
    c = {"intro": [render_tokens(p, v, loc) for p in c.get("intro") or []],
         "know": [render_tokens(k, v, loc) for k in c.get("know") or []],
         "faq": [{"q": render_tokens(q.get("q", ""), v, loc), "a": render_tokens(q.get("a", ""), v, loc)} for q in c.get("faq") or []]}
    intro, know, faq = c["intro"], c["know"], c["faq"]
    words = sum(len(p.split()) for p in intro)
    if words < MIN_INTRO_WORDS or len(know) < MIN_KNOW or len(faq) < MIN_FAQ:
        raise SystemExit(f"thin copy: {kind} '{key}' — {words} intro words, {len(know)} bullets, {len(faq)} FAQs")
    for q in faq:
        if not (q.get("q") and q.get("a")):
            raise SystemExit(f"bad FAQ entry in {kind} '{key}'")
    return c

def copy_intro(c):
    return '<div class="intro">' + "".join(f"<p>{esc(p)}</p>" for p in c["intro"]) + "</div>"

def copy_sections(c, subject):
    know = "".join(f"<li>{esc(k)}</li>" for k in c["know"])
    faq = "".join(f'<details class="qa"><summary>{esc(q["q"])}</summary><p>{esc(q["a"])}</p></details>' for q in c["faq"])
    return (f'<h2 class="sh">Good to know</h2><ul class="know">{know}</ul>'
            f'<h2 class="sh">{esc(subject)} FAQ</h2><div class="faq">{faq}</div>')

def faq_ld(c):
    return {"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q["q"],
                            "acceptedAnswer": {"@type": "Answer", "text": q["a"]}} for q in c["faq"]]}

# ---------- release control (SEO phase 3) ----------
# A new URL is built only once it is on the release list (seo/data/release.json,
# batches of about 50, added after the previous batch is indexing) or is
# already public (seo/data/published.json). So the snapshot can carry more
# neighborhoods, boroughs and products than have pages, and every link below
# points only at pages this build makes.
#
# A page also needs its data to clear a threshold on every build:
#   neighborhood  a live shop there, and editorial copy
#   borough       a live shop there (no Bronx or Staten Island page until then)
#   product       on PRODUCT_MIN_SHOPS or more menus (released at 20+; a
#                 published page stays while it is on 10+)
# A public URL that falls below is not built thin: it gets a 301 (see
# update_published), a product to the products index, a neighborhood or
# borough to the neighborhoods index. It comes back if the data does.
RELEASE_FILE = ROOT / "data" / "release.json"
RELEASE = json.loads(RELEASE_FILE.read_text()) if RELEASE_FILE.exists() else {"batches": []}
RELEASED = {u for b in RELEASE.get("batches", []) for u in b.get("urls", [])}
_PUBLISHED = ROOT / "data" / "published.json"
PUBLIC_BEFORE = set(json.loads(_PUBLISHED.read_text())) if _PUBLISHED.exists() else set()
def may_build(path): return path in PUBLIC_BEFORE or path in RELEASED
PRODUCT_MIN_SHOPS = 10

def hood_path(name): return f"/neighborhoods/{slugify(name)}/"
def borough_path(name): return f"/nyc/{slugify(name)}/"
HOOD_PAGES = [n for n in SITE["neighborhoods"]
              if (n.get("stores") or 0) >= 1 and slugify(n["neighborhood"]) in COPY["neighborhood"] and may_build(hood_path(n["neighborhood"]))]
BRAND_PAGES = [b for b in SITE["brands"] if may_build(f"/brands/{slugify(b['brand'])}/")]
BOROUGH_PAGES = [b for b in (SITE.get("boroughs") or []) if (b.get("shops") or 0) >= 1 and may_build(borough_path(b["borough"]))]
BOROUGH_BY_NAME = {b["borough"]: b for b in BOROUGH_PAGES}

# Products: the display name drops a leading "Brand | " the menus often add,
# and "|" separators read as " · ". The URL is brand + that name.
def product_title(p):
    name = (p.get("name") or "").strip()
    b = (p.get("brand") or "").strip()
    if b and name.lower().startswith(b.lower()):
        rest = name[len(b):].lstrip(" |-·:")
        if rest:
            name = rest
    name = re.sub(r"\s*\|\s*", " · ", name).strip(" ·")
    return name
def _ascii_slug(t):
    import unicodedata
    return slugify("".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)))
_seen_pslugs = {}
for _p in SITE.get("products") or []:
    _s = _ascii_slug(f"{_p['brand']} {product_title(_p)}")
    if _s in _seen_pslugs:
        _s = f"{_s}-{_p['category']}"
    _seen_pslugs[_s] = True
    _p["slug"] = _s
    _p["title"] = product_title(_p)
def product_path(p): return f"/products/{p['slug']}/"
PRODUCT_PAGES = [p for p in (SITE.get("products") or []) if p["shops"] >= PRODUCT_MIN_SHOPS and may_build(product_path(p))]
def _pk(brand, name, category):
    norm = lambda t: re.sub(r"[.\s]+$", "", re.sub(r"\s+", " ", (t or "").strip())).lower()
    return (norm(brand), norm(name), category)
PRODUCT_BY_KEY = {_pk(p["brand"], p["name"], p["category"]): p for p in PRODUCT_PAGES}
def product_link(brand, name, category):
    """The product page for a listing, if one is built."""
    p = PRODUCT_BY_KEY.get(_pk(brand, name, category))
    return product_path(p) if p else None

# Links from the guide pages to the product pages. Only pages this build
# makes (PRODUCT_PAGES), most menus first; a price under $1 is a placeholder
# and is left out, as on the product pages.
PRODUCTS_BY_SHOPS = sorted(PRODUCT_PAGES, key=lambda p: (-p["shops"], p["brand"].lower(), p["title"]))
def _real_prices(p, field=None, value=None):
    return [a["price"] for a in (p.get("at") or [])
            if (a.get("price") or 0) >= 1 and (field is None or a.get(field) == value)]
# shop slug -> [(product, this shop's price)], most menus first
SHOP_PRODUCTS = {}
for _p in PRODUCTS_BY_SHOPS:
    _at = {}
    for _a in _p.get("at") or []:
        if (_a.get("price") or 0) >= 1:
            _at[_a["slug"]] = min(_a["price"], _at.get(_a["slug"], _a["price"]))
    for _s, _price in _at.items():
        SHOP_PRODUCTS.setdefault(_s, []).append((_p, _price))
# A block lists up to k products, the ones on the most menus first. When
# there are more than k, the last row goes to the one that the fewest pages of
# that kind list so far, so a product that is never in the top few still gets
# links from shop pages and from area pages.
SHOP_POPULAR = 6
def spread_pick(items, k, counter):
    """items: tuples starting with the product, most menus first."""
    picks = list(items[:k])
    if len(items) > k:
        for x in picks[:-1]:
            counter[x[0]["slug"]] = counter.get(x[0]["slug"], 0) + 1
        picks[-1] = min(items[k - 1:], key=lambda x: counter.get(x[0]["slug"], 0))  # ties: most menus
        counter[picks[-1][0]["slug"]] = counter.get(picks[-1][0]["slug"], 0) + 1
    else:
        for x in picks:
            counter[x[0]["slug"]] = counter.get(x[0]["slug"], 0) + 1
    return picks
_shop_links, _area_links = {}, {}
SHOP_POPULAR_PICKS = {_s: spread_pick(SHOP_PRODUCTS[_s], SHOP_POPULAR, _shop_links) for _s in sorted(SHOP_PRODUCTS)}

def area_products(field, value, k=6):
    """Product pages stocked in a neighborhood or borough, with the lowest price there."""
    out = []
    for p in PRODUCTS_BY_SHOPS:
        prices = _real_prices(p, field, value)
        if prices:
            out.append((p, min(prices), len(prices)))
    return spread_pick(out, k, _area_links)

def product_rows(items):
    """Rows linking to product pages. items: (product, price, line under the name, word under the price)."""
    rows = "".join(
        f'<a class="row" href="{product_path(p)}" data-ev="chip" data-brand="{esc(p["brand"])}" data-cat="{esc(p["category"])}">'
        f'<div class="l"><span class="mb s">{esc(clabel(p["category"])[:1])}</span><div><div class="snm">{esc(p["brand"])} {esc(p["title"])}</div>'
        f'<div class="sd">{sub}</div></div></div>'
        f'<div class="sn"><b>{money(price)}</b>{word}</div></a>'
        for p, price, sub, word in items)
    return f'<div class="shops">{rows}</div>'

def _n_shops(n): return f'{n:,} shop{"" if n == 1 else "s"}'
ALL_PRODUCTS_ROW = (f'<a class="salerow" href="/products/" data-ev="chip" data-cat="products"><span>All {len(PRODUCT_PAGES):,} popular products, '
                    f'with every shop and price</span><span>→</span></a>') if PRODUCT_PAGES and may_build("/products/") else ""

# known page slugs for internal linking (only pages this build makes)
HOOD_SLUGS = {slugify(n["neighborhood"]): n["neighborhood"] for n in HOOD_PAGES}
BRAND_SLUGS = {slugify(b["brand"]): b["brand"] for b in BRAND_PAGES}
# Store names as people say them, everywhere a page shows one (titles,
# headings, lists): the platform's account suffixes are dropped.
from copy_tokens import shop_name as _shop_name
for _d in SITE["dispensaries"]:
    _d["name"] = _shop_name(_d["name"])
for _h in SITE["neighborhoods"]:
    for _s in _h.get("stores_list") or []:
        _s["name"] = _shop_name(_s["name"])
for _b in SITE["brands"]:
    for _s in _b.get("stores_list") or []:
        _s["name"] = _shop_name(_s["name"])

# Every live shop counts in the numbers, but a shop gets its own page only once
# it has editorial copy in seo/data/copy/. Until then, links to it open the app.
PAGE_DISPS = [d for d in SITE["dispensaries"] if d["slug"] in COPY["dispensary"]]
STORE_SLUGS = {d["slug"] for d in PAGE_DISPS}
STORE_NO_PAGE = {d["slug"] for d in SITE["dispensaries"]} - STORE_SLUGS

# Public dispensary URLs. The database slug is Dutchie's (the scraper and the
# app's ?store= links depend on it), so a page can live at a friendlier URL:
# seo/data/urls.json maps database slug -> public slug. Once a URL is public it
# is permanent (see published.json + redirects below); renaming one adds a 301.
URLS = json.loads((ROOT / "data" / "urls.json").read_text()) if (ROOT / "data" / "urls.json").exists() else {}
PUBLIC_SLUG = URLS.get("dispensary_slugs", {})
def disp_path(store_slug): return f"/dispensaries/{PUBLIC_SLUG.get(store_slug, store_slug)}/"
CAT_SLUGS = {c["category"] for c in SITE["categories"]}

# The site's headline numbers, from the database's site_stats() (same
# definition the app uses): a shop is an active store with at least one item
# in stock; neighborhoods are those with such a shop; items are in stock there.
# When prices were last checked: the newest scrape in the snapshot, as a New
# York calendar date. Printed on every page that shows prices, set as
# dateModified in its JSON-LD, and (because it sits in <main>) part of the
# page fingerprint that moves <lastmod>.
def _scrape_date():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    m = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:?\d\d)?$", SITE["last_scrape"])
    if not m:
        raise SystemExit(f"site.json last_scrape is not a timestamp: {SITE['last_scrape']!r}")
    day, clock, frac, tz = m.groups()
    tz = "+00:00" if tz in (None, "Z") else (tz if ":" in tz else tz[:3] + ":" + tz[3:])
    t = datetime.fromisoformat(f"{day}T{clock}.{(frac or '0')[:6].ljust(6, '0')}{tz}")
    return t.astimezone(ZoneInfo("America/New_York")).date()
_CHECKED = _scrape_date()
CHECKED_ISO = _CHECKED.isoformat()                                   # 2026-12-15
CHECKED_DATE = (f"{_CHECKED.day} " + "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[_CHECKED.month - 1]
                + f" {_CHECKED.year}")                                # 15 Dec 2026
PRICES_CHECKED = f'<p class="checked">Prices checked <time datetime="{CHECKED_ISO}">{CHECKED_DATE}</time></p>'
PRICE_PAGES = ("dispensary", "neighborhood", "brand", "category", "index", "deals", "borough", "product")

STATS = SITE.get("stats") or {"shops": len(SITE["dispensaries"]), "neighborhoods": len(SITE["neighborhoods"]),
                              "in_stock": sum(c["in_stock"] for c in SITE["categories"])}

# app deep links (primary Sensei action)
def app_store(slug): return f"{APP}/?store={quote(slug)}"
def app_brand(b): return f"{APP}/?brand={quote(b)}"
def app_hood(h, cat=None): return f"{APP}/?neighborhood={quote(h)}" + (f"&category={quote(cat)}" if cat else "")
def app_cat(c, extra=""): return f"{APP}/?category={quote(c)}" + (f"&{extra}" if extra else "")

# ---------- shared chrome ----------
CSS = r"""
:root{--field:#0B0B0B;--deep:#1E1E1E;--ink:#F8F4E9;--mist:rgba(248,244,233,.6);--line:rgba(248,244,233,.16);--line-strong:rgba(248,244,233,.4);
--r:#EE352E;--g:#00933C;--b:#0039A6;--y:#FCCC0A;--o:#FF6319;--gr:#A7A9AC;--v:#B933AD;--lg:#6CBE45;--t:#00ADD0;--s:#808183;
--font:"Helvetica Neue",Helvetica,Inter,Arial,sans-serif;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px);color-scheme:dark}
*{box-sizing:border-box}
html,body{margin:0;background:var(--field);color:var(--ink);font-family:var(--font);-webkit-font-smoothing:antialiased;letter-spacing:-.01em;overscroll-behavior-x:none}
body{font-size:15px;line-height:1.4}
a{color:inherit;text-decoration:none}
button{font-family:inherit;font-size:inherit;letter-spacing:inherit;cursor:pointer;background:none;border:0;color:inherit;padding:0;text-align:left}
.wrap{max-width:520px;margin:0 auto;padding:0 28px 80px}
@media (min-width:700px){.wrap{max-width:560px}}
/* chrome */
.top{display:flex;align-items:center;justify-content:space-between;padding:22px 0 16px;font-size:14px;font-weight:700;border-bottom:1px solid var(--line)}
.top .tl{display:flex;align-items:center;gap:12px}
.top .tr{font-weight:400;color:var(--mist)}
.wm{font-size:42px;font-weight:700;letter-spacing:-.04em;line-height:1}
.burger{display:block;width:18px;height:14px;position:relative;flex:none}
.mnu{display:inline-flex;align-items:center;gap:10px;font-size:14px;font-weight:700;color:var(--ink);background:none;border:0;padding:0;cursor:pointer;text-decoration:none}
.burger::before,.burger::after{content:"";position:absolute;left:0;width:18px;height:2px;background:var(--ink)}
.burger::before{top:0;box-shadow:0 6px 0 var(--ink)}.burger::after{top:12px}
.burger-x::before,.burger-x::after{top:6px;left:-2px;width:22px;box-shadow:none}
.burger-x::before{transform:rotate(45deg)}.burger-x::after{transform:rotate(-45deg)}
/* roles */
.lede{font-size:21px;font-weight:400;line-height:1.3;margin:22px 0 0;max-width:22ch;letter-spacing:-.015em}
.lede.sm{font-size:17px;max-width:34ch;margin-top:14px}
.poster,h1{font-size:32px;font-weight:700;letter-spacing:-.03em;line-height:1;margin:14px 0 0}
main>h1:first-child{font-size:clamp(64px,19vw,88px);letter-spacing:-.05em;line-height:.9;margin:54px 0 0}
.label{font-size:17px;font-weight:700;letter-spacing:-.02em}
.meta{font-size:13px;font-weight:400;color:var(--mist)}
.ghost{font-size:14px;font-weight:400;color:var(--mist);display:inline-block}
.ghost:hover{color:var(--ink)}
.k{font-size:13px;font-weight:700;margin:26px 0 0}
.k small{font-weight:400;color:var(--mist);margin-left:10px;font-size:12px}
.rule{height:2px;background:var(--ink);margin:40px 0 0}
.hair{height:1px;background:var(--line)}
.cta{display:flex;justify-content:space-between;align-items:center;width:100%;background:var(--ink);color:#0B0B0B;padding:18px 20px;font-size:19px;font-weight:700;letter-spacing:-.025em;margin:28px 0 0}
.cta span:last-child{font-size:26px;font-weight:400;line-height:1}
.cta.ghost{background:transparent;color:var(--ink);border:2px solid var(--ink)}
.stats{display:grid;grid-template-columns:repeat(3,1fr);margin:30px 0 0;gap:18px}
.stats b,.stat .n{display:block;font-size:40px;font-weight:700;letter-spacing:-.05em;line-height:1}
.stats span,.stat .k{display:block;font-size:13px;color:var(--mist);margin-top:6px;font-weight:400}
.stat{display:flex;flex-direction:column}
.stat .n{color:var(--ink)}
/* line bullets + routes (the only colors) */
.bullets{display:flex;gap:12px;margin:34px 0 0}
.bullets .mb{width:50px;height:50px;font-size:30px}
.mb{width:40px;height:40px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-weight:700;font-size:24px;color:#fff;letter-spacing:-.03em;flex:none}
.mb.y{color:#111}
.mb.s{width:30px;height:30px;font-size:15px}
.shops .row:nth-child(8n+1) .mb.s{background:var(--r)}
.shops .row:nth-child(8n+2) .mb.s{background:var(--g)}
.shops .row:nth-child(8n+3) .mb.s{background:var(--b)}
.shops .row:nth-child(8n+4) .mb.s{background:var(--y);color:#111}
.shops .row:nth-child(8n+5) .mb.s{background:var(--o)}
.shops .row:nth-child(8n+6) .mb.s{background:var(--gr)}
.shops .row:nth-child(8n+7) .mb.s{background:var(--v)}
.shops .row:nth-child(8n+8) .mb.s{background:var(--lg)}
.route{position:relative;margin:26px 0 0;padding-left:34px}
.route:before{content:"";position:absolute;left:11px;top:14px;bottom:14px;width:6px;background:var(--line-color,#EE352E);border-radius:3px}
.stop{position:relative;display:flex;justify-content:space-between;align-items:baseline;padding:13px 0;text-decoration:none;color:var(--ink)}
.stop:before{content:"";position:absolute;left:-30px;top:50%;transform:translateY(-50%);width:14px;height:14px;border-radius:50%;background:var(--ink);border:3px solid var(--field);box-shadow:0 0 0 2px var(--ink)}
.stop .n{font-size:19px;font-weight:700;letter-spacing:-.025em}
.stop .c{font-size:13px;color:var(--mist);font-weight:400}
.stop.xfer:before{width:18px;height:18px;left:-32px}
.notice{border:2px solid var(--ink);padding:18px 20px;margin:28px 0 0}
.notice h3{margin:0;font-size:16px;font-weight:700}
.notice ol{margin:12px 0 0;padding:0;list-style:none}
.notice li{display:flex;gap:14px;padding:10px 0;border-top:1px solid var(--line);font-size:15px;line-height:1.35}
.notice li b{flex:none;width:26px;height:26px;border-radius:50%;background:var(--ink);color:#0B0B0B;display:inline-flex;align-items:center;justify-content:center;font-size:14px}
.board{margin:18px 0 0;border-top:2px solid var(--ink)}
.board a,.board div{display:flex;justify-content:space-between;align-items:center;padding:13px 0;border-bottom:1px solid var(--line);font-size:16px;font-weight:700;letter-spacing:-.02em}
.board span:last-child{font-weight:400;color:var(--mist);font-size:13px}
.signup{width:100%;margin-top:96px}
.signup .sl{text-align:center}
.signup .sl button{font-size:17px;font-weight:700;letter-spacing:-.02em;color:var(--ink);border-bottom:2px solid var(--ink);padding-bottom:3px}
.signup .sl span{font-weight:400}
.signup .inp{display:flex;align-items:center;gap:14px;border-bottom:2px solid var(--line-strong);padding-bottom:10px}
.signup .inp:focus-within{border-bottom-color:var(--ink)}
.signup input{flex:1;min-width:0;background:none;border:0;color:var(--ink);font:inherit;font-size:17px;outline:none}
.signup input::placeholder{color:var(--mist)}
.signup .inp button{flex:none;font-size:14px;font-weight:700;color:var(--ink)}
.signup .dd{margin:10px 0 0;font-size:13px;color:var(--mist);text-align:center}
.signup [hidden]{display:none}
.foot-mark{display:flex;flex-direction:column;align-items:center;gap:14px;margin-top:40px}.foot-mark .bullets{gap:8px;margin:0}.foot-mark .mb{width:34px;height:34px;font-size:17px}.foot-mark .wm{color:var(--ink)}
.ft{margin:34px 0 0;font-size:12px;color:var(--mist);line-height:1.6}
.ft .foot-rule{width:100%;max-width:720px;height:1px;margin:32px auto 0;background:var(--line)}.ft .legal{margin:24px 0 0;text-align:center}
.ft .legal-links{display:flex;justify-content:center;gap:20px;margin:24px 0 0}
.ft .legal-links a{color:var(--mist)}.ft .legal-links a:hover{color:var(--ink)}
.ft .legal-links+.legal{margin-top:12px}
.ft .contact{display:flex;align-items:center;justify-content:center;gap:24px;margin:0;color:var(--ink)}
.ft .contact a{color:var(--ink);text-decoration:none}
.ft .contact .ic{display:inline-flex}
.ft b{color:var(--ink)}
/* page heads */
.trail{display:flex;align-items:flex-start;gap:12px;margin:26px 0 0}
.trail-back{width:44px;height:44px;flex:none;border-radius:50%;background:var(--ink);color:var(--field);display:flex;align-items:center;justify-content:center}
.trail-line{flex:1;min-width:0;overflow-x:auto;scrollbar-width:none}
.trail-line::-webkit-scrollbar{display:none}
.trail-stops{position:relative;display:flex;justify-content:space-between;gap:10px;margin:0;padding:15px 0 0;list-style:none}
.trail-stops::before{content:"";position:absolute;left:7px;right:7px;top:19px;height:6px;background:#00933C}
.trail-stop{flex:0 1 auto;min-width:min-content}
.trail-stop,.trail-stop>a{position:relative;display:flex;flex-direction:column;align-items:center;gap:8px;min-height:44px;font-size:11.5px;font-weight:400;line-height:1.25;color:rgba(248,244,233,.75);text-decoration:none}
.trail-stop>a:hover{color:var(--ink)}
.trail-stop:first-child,.trail-stop:first-child>a{align-items:flex-start}
.trail-stop:last-child,.trail-stop:last-child>a{align-items:flex-end}
.trail-stop span:last-child{text-align:center}
.trail-stop:first-child span:last-child{text-align:left}
.trail-stop:last-child span:last-child{text-align:right}
.trail-dot{width:14px;height:14px;border-radius:50%;box-sizing:border-box;background:var(--ink);border:3px solid var(--ink)}
.trail-stop.now{color:var(--ink);font-weight:700}
.trail-stop.now .trail-dot{background:var(--field)}
.kicker{font-size:13px;font-weight:700;margin:26px 0 0}
.kicker+h1{margin-top:12px}
.addr{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 14px;margin:14px 0 0;font-size:14px;font-weight:400;color:var(--mist)}
.addr .dir{color:var(--ink);font-weight:700;text-decoration:underline;text-underline-offset:3px}
.addr.det a{color:var(--ink);text-decoration:underline;text-underline-offset:3px}
.hours{list-style:none;margin:12px 0 0;padding:0;max-width:340px;font-size:14px;color:var(--mist)}
.hours li{display:flex;justify-content:space-between;gap:16px;padding:5px 0;border-bottom:1px solid var(--line)}
.hours li span:first-child{color:var(--ink)}
.pline{margin:14px 0 0;font-size:16px;line-height:1.5;color:var(--mist)}
.pline b{color:var(--ink);font-weight:700}
.pline+.pline{margin-top:6px}
.kicker.dk{margin:22px 0 0}
.kicker.dk a{color:inherit;text-decoration:underline;text-underline-offset:3px}
.sh a{color:inherit;text-decoration:underline;text-underline-offset:3px}
.pimg{display:block;width:160px;height:160px;object-fit:contain;margin:22px 0 0;background:var(--deep)}
.facts{max-width:none}
/* secondary pages (terms, privacy, about): a pinned back bar on top, a
   back-to-Sensei exit and the legal links at the bottom. Never hides on scroll. */
.sh-bar{position:sticky;top:env(safe-area-inset-top,0px);z-index:50;background:var(--field);border-bottom:1px solid var(--line);padding:0 max(16px,env(safe-area-inset-right,0px)) 0 max(16px,env(safe-area-inset-left,0px));transition:box-shadow .2s ease}
.sh-bar::before{content:"";position:absolute;left:0;right:0;bottom:100%;height:env(safe-area-inset-top,0px);background:var(--field)}
.sh-bar.scrolled{box-shadow:0 6px 16px rgba(0,0,0,.06)}
@media (prefers-reduced-motion:reduce){.sh-bar{transition:none}}
.sh-in{display:flex;align-items:center;justify-content:space-between;gap:16px;height:56px;max-width:464px;margin:0 auto}
@media (min-width:700px){.sh-in{max-width:504px}}
.sh-back{display:inline-flex;align-items:center;gap:6px;min-height:44px;color:var(--ink);font-size:18px;font-weight:600;letter-spacing:-.03em}
.sh-back svg{flex:none}
.sh-name{font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:var(--mist);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sh-sentinel{position:absolute;top:0;left:0;width:1px;height:8px;pointer-events:none}
.sf{margin-top:56px}
.sf-pill{display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;min-height:56px;border-radius:28px;padding:0 22px;background:var(--ink);color:var(--field);font-size:17px;font-weight:700;letter-spacing:-.02em}
.sf-pill .l{display:inline-flex;align-items:center;gap:6px}
.sf-pill .r{font-size:12px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;opacity:.7}
.sf-links{display:flex;justify-content:center;align-items:center;flex-wrap:wrap;gap:0 4px;margin-top:16px;font-size:13px;color:var(--mist)}
.sf-links a{display:inline-flex;align-items:center;min-height:44px;padding:0 6px;color:var(--mist)}
.sf-links a[aria-current]{color:var(--ink);text-decoration:underline;text-underline-offset:3px}
.sf .legal{margin:16px 0 0;font-size:12px;line-height:1.6;color:var(--mist);text-align:center}
.sf .legal b{color:var(--ink)}
.sh-back:focus-visible,.sf-pill:focus-visible,.sf-links a:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
.sec .wrap{padding-top:8px}
.doc-head h1{margin-top:30px}
/* terms + privacy: plain reading pages */
.upd{margin:14px 0 0}
.doc{margin-top:8px;max-width:680px}
.doc h2{font-size:17px;font-weight:700;letter-spacing:-.02em;line-height:1.2;margin:32px 0 0;padding-top:20px;border-top:1px solid var(--line)}
.doc p{margin:12px 0 0;font-size:15px;line-height:1.6}
.doc ul{margin:12px 0 0;padding:0;list-style:none}
.doc li{position:relative;margin:0 0 8px;padding-left:22px;font-size:15px;line-height:1.5}
.doc li::before{content:"\2192";position:absolute;left:0;font-weight:700}
.doc a{text-decoration:underline;text-underline-offset:3px}
/* editorial copy */
.intro{margin-top:22px}
.intro p{margin:0 0 12px;font-size:15px;font-weight:400;line-height:1.55;color:var(--ink)}
.intro p:first-child{font-size:17px;line-height:1.35;letter-spacing:-.015em;margin-bottom:16px}
.know{margin:14px 0 0;padding:0;list-style:none}
.know li{margin:0 0 8px;font-size:15px;font-weight:400;line-height:1.45;padding-left:22px;position:relative}
.know li::before{content:"\2192";position:absolute;left:0;font-weight:700}
.faq{display:flex;flex-direction:column;margin-top:8px}
.qa{border-bottom:1px solid var(--line)}
.qa summary{cursor:pointer;list-style:none;padding:14px 0;font-size:16px;font-weight:700;letter-spacing:-.02em;display:flex;justify-content:space-between;gap:12px;align-items:center}
.qa summary::-webkit-details-marker{display:none}
.qa summary::after{content:"+";font-weight:400;font-size:22px;flex:none;color:var(--mist)}
.qa[open] summary::after{content:"\2013"}
.qa p{margin:0;padding:0 0 14px;font-size:15px;font-weight:400;line-height:1.55;color:var(--mist)}
/* hero: rule, kicker, title, line, the one white CTA */
.hero{margin-top:40px;border-top:2px solid var(--ink)}
.hero .bn{font-size:13px;font-weight:700;margin:26px 0 0}
.hero h2{font-size:32px;font-weight:700;letter-spacing:-.03em;line-height:1;margin:14px 0 0}
.hero p{font-size:15px;color:var(--mist);margin:12px 0 0;line-height:1.45}
.checked{font-size:13px;color:var(--mist);margin:14px 0 0}
/* section heads: a 2px rule, then a kicker */
.sh{font-size:13px;font-weight:700;margin:40px 0 0}
.sh::before{content:"";display:block;height:2px;background:var(--ink);margin-bottom:26px}
.sh+.card,.sh+.shops,.sh+.bars,.sh+.chips,.sh+.xgrid,.sh+.faq,.sh+.know{margin-top:14px}
/* product rows */
.card{display:flex;gap:14px;align-items:center;justify-content:space-between;padding:13px 0;border-bottom:1px solid var(--line)}
.tile{width:44px;height:44px;border-radius:50%;flex:none;overflow:hidden;border:1px solid var(--line);background:var(--deep);display:block}
.tile img{width:100%;height:100%;object-fit:cover;display:block}
.card .l{flex:1;min-width:0}
.card .nm{font-size:17px;font-weight:700;letter-spacing:-.02em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card .mt{font-size:13px;color:var(--mist);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card .r{text-align:right;white-space:nowrap}
.card .pr{font-size:17px;font-weight:700;letter-spacing:-.02em}
.card .pg{font-size:13px;color:var(--mist)}
a.card{color:var(--ink)}
.card .ws{text-decoration:line-through;margin-left:6px}
.pct{display:inline-block;font-size:12px;font-weight:700;color:#0B0B0B;background:var(--ink);padding:1px 6px}
.salerow{display:flex;justify-content:space-between;align-items:center;gap:14px;margin:26px 0 0;padding:14px 0;border-top:2px solid var(--ink);font-size:16px;font-weight:700;letter-spacing:-.02em;color:var(--ink)}
.salerow .pct{margin-right:10px}
.salerow .c{font-weight:400;color:var(--mist);font-size:13px;margin-left:8px}
/* tabs: one scrolling row, scrollbar hidden */
.chips{display:flex;gap:22px;overflow-x:auto;scrollbar-width:none;-ms-overflow-style:none}
.chips::-webkit-scrollbar{display:none}
.chip{font-size:13px;font-weight:400;color:var(--mist);border-bottom:2px solid transparent;padding:6px 0;white-space:nowrap;flex:none}
.chip .c{margin-left:4px}
.chip.on,.chip:hover{color:var(--ink);border-bottom-color:var(--ink)}
/* shop rows: 30px line bullet with the initial */
.row{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:13px 0;border-bottom:1px solid var(--line)}
.row .l{display:flex;align-items:center;gap:14px;min-width:0;flex:1}
.row .snm{font-size:17px;font-weight:700;letter-spacing:-.02em}
.row .sd{font-size:13px;color:var(--mist);margin-top:2px}
.row .sn{font-size:13px;color:var(--mist);white-space:nowrap;text-align:right}
.row .sn b{display:block;color:var(--ink);font-size:17px;font-weight:700;letter-spacing:-.02em}
/* category bars */
.bars{display:flex;flex-direction:column}
.brow{display:flex;align-items:center;gap:12px;padding:12px 0;border-bottom:1px solid var(--line)}
.brow .bk{width:96px;font-size:15px;font-weight:700;letter-spacing:-.02em;flex:none}
.brow .bt{flex:1;height:2px;background:var(--line);min-width:0}
.brow .bf{display:block;height:100%;background:var(--ink)}
.brow .bn{width:46px;text-align:right;font-size:13px;color:var(--mist);flex:none}
/* spec grid */
.xgrid{display:grid;grid-template-columns:1fr 1fr;gap:0 24px}
.xl{display:block;padding:12px 0;border-bottom:1px solid var(--line)}
.xl:last-child:nth-child(odd){grid-column:1/-1}
.xl .xk{font-size:11px;color:var(--mist)}
.xl .xv{font-size:17px;font-weight:700;letter-spacing:-.02em;margin-top:4px}
.xl .xd{font-size:13px;color:var(--mist);margin-top:2px}
/* menu: full-screen sheet, slides in from the left */
#menu{position:fixed;inset:0;z-index:80;background:var(--field);overflow:auto;display:none}
#menu .mbody{max-width:520px;margin:0 auto;padding:0 28px 40px}
@media (min-width:700px){#menu .mbody{max-width:560px}}
.menu-open #menu{display:block;animation:menuIn .18s ease-out both}
.menu-open body{overflow:hidden}
@keyframes menuIn{from{transform:translateX(-100%)}to{transform:none}}
@media (prefers-reduced-motion:reduce){.menu-open #menu{animation:none}}
#menu .grp{margin-top:8px}
.mi{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:14px 0;border-bottom:1px solid var(--line);color:var(--ink)}
.mi .ml{display:flex;align-items:center;gap:12px;min-width:0}
.mi .mn{font-size:13px;width:28px;flex:none;color:var(--mist)}
.mi .mt{display:block;font-size:17px;font-weight:700;letter-spacing:-.02em;line-height:1.1}
.mi.now .mt{text-decoration:underline;text-decoration-thickness:2px;text-underline-offset:4px}
.mi .md{display:block;margin-top:2px;font-size:13px;color:var(--mist)}
.mi .ma{font-size:20px;font-weight:400;flex:none}
#menu .about{margin-top:12px;font-size:15px;font-weight:400;line-height:1.55;color:var(--mist)}
#menu .meta{display:block;margin-top:14px}
/* ---------- desktop (900px and up) ----------
   Phones keep the single column. Desktop widens to a 1160px frame: detail
   pages split into a reading column and a sticky sidebar (stats + the app
   link), index lists run two columns, the footer and menu spread out. */
@media (min-width:900px){
.wrap{max-width:1160px;padding:0 48px 96px}
main>h1:first-child{font-size:clamp(84px,7.2vw,108px)}
.poster,h1{font-size:52px}
.lede.sm{font-size:19px;max-width:52ch}
.lay{display:grid;grid-template-columns:minmax(0,1fr) 340px;grid-template-areas:"lead side" "rest side";column-gap:80px;align-items:start}
.lead{grid-area:lead}.rest{grid-area:rest}
.side{grid-area:side;position:sticky;top:28px;padding-top:30px}
.side .stats{margin-top:0}
.side .hero{margin-top:34px}
.intro p{font-size:16px}.intro p:first-child{font-size:19px}
.shops{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);column-gap:56px}
.end{display:flex;flex-direction:column;align-items:center}
.end .signup{max-width:420px}
.end .ft{width:100%;margin:0;display:flex;flex-direction:column;align-items:center}
.end .ft .contact{margin-top:40px}
.end .ft .foot-mark{margin-top:48px}
.end .ft .legal{max-width:720px}
#menu .mbody{max-width:1160px;padding:0 48px 56px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));column-gap:48px;align-items:start}
#menu .mbody>.top{grid-column:1/-1}
}
"""

def menu_html(path, counts):
    """The menu sheet, as static HTML on every page. Links into the app with the
    same ?entry= hints the home's "Start here" rows use."""
    # The Find rows carry the same lettered line bullets as the app's home;
    # other rows have no marker.
    colors = {"N": ("var(--y)", " y"), "B": ("var(--o)", ""), "S": ("var(--s)", ""), "E": ("var(--b)", "")}
    def row(n, title, desc, href, now=False):
        bullet = ""
        if n in colors:
            bg, y = colors[n]
            bullet = f'<span class="mb s{y}" style="background:{bg}">{n}</span>'
        return (f'<a class="mi{" now" if now else ""}" href="{href}" data-ev="chip" data-cat="menu:{esc(title.lower())}">'
                f'<span class="ml">{bullet}<span><span class="mt">{esc(title)}</span>'
                f'<span class="md">{esc(desc)}</span></span></span><span class="ma">→</span></a>')
    stores, hoods, products = counts
    return f"""
<div id="menu" role="dialog" aria-modal="true" aria-label="Menu">
<div class="mbody">
<div class="top"><span class="wm">Sensei</span><button class="mnu" type="button" id="menu-close" aria-label="Close menu">Close ✕</button></div>
<div class="grp"><div class="k">Find</div>
{row("N", "Shops near me", "Share location · closest shops first", f"{APP}/?near=1")}
{row("B", "Pick a borough", "Manhattan · Brooklyn · Queens", f"{APP}/?entry=borough")}
{row("S", "Search in your words", "Strain, brand, price or neighborhood", f"{APP}/?entry=search")}
</div>
<div class="grp"><div class="k">Browse</div>
{row("", "Dispensaries", f"All {len(PAGE_DISPS)} shops, A to Z", "/dispensaries/", path == "/dispensaries/") if may_build("/dispensaries/") else ""}
{row("", "Neighborhoods", f"{hoods} areas · {stores} shops", "/neighborhoods/", path == "/neighborhoods/")}
{row("", "Brands", "Ayrloom, MFNY, Ruby Farms…", "/brands/", path == "/brands/")}
{row("", "Products", "Flower · pre-rolls · vapes · edibles", "/nyc/", path == "/nyc/")}
{row("", "Popular products", f"{len(PRODUCT_PAGES):,} products · every shop and price", "/products/", path == "/products/") if PRODUCT_PAGES and may_build("/products/") else ""}
{row("", "Deals", "Worth a look this week", f"{APP}/?entry=deals")}
</div>
<div class="grp"><div class="k">You</div>
{row("", "Cart", "Open in the app", f"{APP}/?entry=cart")}
</div>
<div class="grp"><div class="k">About</div>
<p class="about">Sensei is an independent guide to New York's licensed dispensaries. Prices and stock come from each shop's live menu, last checked {CHECKED_DATE}. We don't sell anything (<u>including your personal information</u>); you order on the dispensary's own site.</p>
<span class="meta">21+ · adults in New York State</span>
</div></div></div>
<script>(function(){{var h=document.documentElement,o=document.getElementById('menu-open'),c=document.getElementById('menu-close');
function open(){{h.classList.add('menu-open');try{{history.pushState({{menu:1}},'')}}catch(e){{}}}}
function close(){{h.classList.remove('menu-open')}}
if(o)o.onclick=function(){{open()}};if(c)c.onclick=function(){{close();try{{if(history.state&&history.state.menu)history.back()}}catch(e){{}}}};
window.addEventListener('popstate',close);document.addEventListener('keydown',function(e){{if(e.key==='Escape')close()}});
}})();</script>"""

MENU_COUNTS = (STATS["shops"], STATS["neighborhoods"], STATS["in_stock"])

def pkey(brand, name):
    # Canonical product key — same slug the app uses (analytics.ts productKey).
    return slugify(f"{brand or ''} {name or ''}")

# Inline analytics for the static pages. Every event carries the six mandated
# properties via registered super-properties (brand/product_key default null,
# page_type/dispensary/neighborhood/source set per page). Events fired here:
#   $pageview (auto) · brand_view (brand pages) · product_impression (cards in
#   view) · chip_tap (chips/bars) · menu_click (the "open in Sensei" CTAs).
# product_view/compare_view/save/signup have no surface on these pages — they
# live in the app. See reports/README.md for the full mapping.
def analytics_js(page_type, ctx, lean=False):
    cfg = {"key": POSTHOG_KEY, "host": POSTHOG_HOST, "meta": META_PIXEL_ID, "page_type": page_type,
           "sb_url": SUPABASE_URL, "sb_key": SUPABASE_ANON}
    for k, v in (ctx or {}).items():
        if v:
            cfg[k] = v
    js = """<script>
(function(){var CFG=%s;
function src(){try{var q=new URLSearchParams(location.search),s=(q.get('src')||'').toLowerCase();
if(s.indexOf('qr')===0)return'qr';var m=(q.get('utm_medium')||'').toLowerCase(),u=(q.get('utm_source')||'').toLowerCase();
if(['cpc','ppc','paid','paidsearch','display'].indexOf(m)>=0||/ad/.test(u))return'ad';
var r=document.referrer;if(!r)return'direct';var h=new URL(r).hostname.replace(/^www\\./,'');
if(h===location.hostname)return'direct';
if(/(^|\\.)(google|bing|duckduckgo|yahoo|ecosia|brave)\\./.test(h)||h.indexOf('search')>=0)return'organic';
if(/(instagram|facebook|t\\.co|twitter|x\\.com|reddit|tiktok|linkedin|youtube|pinterest|threads)/.test(h))return'social';
return'direct';}catch(e){return'direct';}}
var SRC=src(),BOT=/bot|crawl|spider|slurp|preview|headless|lighthouse|phantomjs/i.test(navigator.userAgent)||navigator.webdriver===true;
var TAGS=(function(){try{var q=new URLSearchParams(location.search);function v(k){var x=(q.get(k)||'').trim().slice(0,120);return x||null;}return{src:v('src'),utm_source:v('utm_source'),utm_medium:v('utm_medium'),utm_campaign:v('utm_campaign'),utm_content:v('utm_content'),click_id:q.has('fbclid')||q.has('gclid')||q.has('ttclid')};}catch(e){return{};}})();
function id(store,k){try{var v=store.getItem(k);if(!v){v=Math.random().toString(36).slice(2)+Date.now().toString(36);store.setItem(k,v);}return v;}catch(e){return'na';}}
var SID=id(sessionStorage,'sensei_sid'),VID=id(localStorage,'sensei_vid');
var DEV=/Mobi|Android/i.test(navigator.userAgent)?'mobile':'desktop';
var INT=false;try{var mq=new URLSearchParams(location.search).get('me');if(mq==='1')localStorage.setItem('sensei_internal','1');else if(mq==='0')localStorage.removeItem('sensei_internal');INT=localStorage.getItem('sensei_internal')==='1';}catch(e){}
var NOGEO={country:null,region:null,city:null};
var GEO=(function(){try{var c=sessionStorage.getItem('sensei_geo');if(c)return Promise.resolve(JSON.parse(c));return fetch('/api/geo',{cache:'no-store'}).then(function(r){return r.ok?r.json():NOGEO;}).then(function(g){g={country:g.country||null,region:g.region||null,city:g.city||null};try{sessionStorage.setItem('sensei_geo',JSON.stringify(g));}catch(e){}return g;}).catch(function(){return NOGEO;});}catch(e){return Promise.resolve(NOGEO);}})();
function sb(table,row){if(BOT||!CFG.sb_url||!CFG.sb_key)return;GEO.then(function(g){try{row.country=g.country;row.region=g.region;row.city=g.city;if(table==='pageviews'){try{row.tz=Intl.DateTimeFormat().resolvedOptions().timeZone||null;row.sw=screen.width;row.sh=screen.height;}catch(e){}}fetch(CFG.sb_url+'/rest/v1/'+table,{method:'POST',keepalive:true,headers:{'apikey':CFG.sb_key,'Authorization':'Bearer '+CFG.sb_key,'Content-Type':'application/json','Prefer':'return=minimal'},body:JSON.stringify(row)}).catch(function(){});}catch(e){}});}
try{var pk='sensei_pv_'+location.pathname,last=+(sessionStorage.getItem(pk)||0);
if(Date.now()-last>1800000){sessionStorage.setItem(pk,String(Date.now()));var ref=null;try{ref=document.referrer?new URL(document.referrer).hostname:null;}catch(e){}
sb('pageviews',{path:location.pathname,page_type:CFG.page_type,source:SRC,referrer:ref,session_id:SID,visitor_id:VID,device:DEV,internal:INT,brand:CFG.brand||null,dispensary:CFG.dispensary||null,neighborhood:CFG.neighborhood||null,src:TAGS.src||null,utm_source:TAGS.utm_source||null,utm_medium:TAGS.utm_medium||null,utm_campaign:TAGS.utm_campaign||null,utm_content:TAGS.utm_content||null,click_id:!!TAGS.click_id});}}catch(e){}
var PH=false;
if(!INT&&CFG.key&&CFG.key.indexOf('__')!==0){try{
!function(t,e){var o,n,p,r;e.__SV||(window.posthog=e,e._i=[],e.init=function(i,s,a){function g(t,e){var o=e.split(".");2==o.length&&(t=t[o[0]],e=o[1]),t[e]=function(){t.push([e].concat(Array.prototype.slice.call(arguments,0)))}}(p=t.createElement("script")).type="text/javascript",p.async=!0,p.src=s.api_host.replace(".i.posthog.com","-assets.i.posthog.com")+"/static/array.js",(r=t.getElementsByTagName("script")[0]).parentNode.insertBefore(p,r);var u=e;for(void 0!==a?u=e[a]=[]:a="posthog",u.people=u.people||[],u.toString=function(t){var e="posthog";return"posthog"!==a&&(e+="."+a),t||(e+=" (stub)"),e},u.people.toString=function(){return u.toString(1)+".people (stub)"},o="init capture register register_once unregister getFeatureFlag isFeatureEnabled".split(" "),n=0;n<o.length;n++)g(u,o[n]);e._i.push([i,s,a])},e.__SV=1)}(document,window.posthog||[]);
posthog.init(CFG.key,{api_host:CFG.host,capture_pageview:true,autocapture:false,person_profiles:'identified_only'});
var base={brand:CFG.brand||null,product_key:null,dispensary:CFG.dispensary||null,neighborhood:CFG.neighborhood||null,page_type:CFG.page_type,source:SRC};
if(CFG.category)base.category=CFG.category;posthog.register(base);PH=true;}catch(e){}}
var FB=false;if(!INT&&!BOT&&CFG.meta){try{
!function(f,b,e,v,n,t,s){if(f.fbq)return;n=f.fbq=function(){n.callMethod?n.callMethod.apply(n,arguments):n.queue.push(arguments)};if(!f._fbq)f._fbq=n;n.push=n;n.loaded=!0;n.version='2.0';n.queue=[];t=b.createElement(e);t.async=!0;t.src=v;s=b.getElementsByTagName(e)[0];s.parentNode.insertBefore(t,s)}(window,document,'script','https://connect.facebook.net/en_US/fbevents.js');
fbq('set','autoConfig',false,CFG.meta);fbq('init',CFG.meta);FB=true;fbq('track','PageView',{},{eventID:Math.random().toString(36).slice(2)+Date.now().toString(36)});}catch(e){}}
function eid(){return Math.random().toString(36).slice(2)+Date.now().toString(36);}
function eng(){try{if(sessionStorage.getItem('sensei_meta_engaged'))return;sessionStorage.setItem('sensei_meta_engaged','1');}catch(e){}fbq('trackCustom','MenuEngaged',{},{eventID:eid()});}
function fb(name){if(!FB)return;try{var o={eventID:eid()};
if(name==='brand_view')fbq('track','ViewContent',{content_type:'brand'},o);
else if(name==='chip_tap')fbq('track','Search',{},o);
else if(name==='menu_click'||name==='directions_click'){fbq('track','Lead',{content_category:name==='menu_click'?'menu':'directions'},o);eng();}
else if(name==='signup')fbq('track','CompleteRegistration',{},o);}catch(e){}}
var SEQ=0;function ev(name,p){p=p||{};p.seq=++SEQ;fb(name);sb('events',{event:name,path:location.pathname,page_type:CFG.page_type,source:SRC,session_id:SID,visitor_id:VID,internal:INT,brand:p.brand||CFG.brand||null,product_key:p.product_key||null,dispensary:p.dispensary||CFG.dispensary||null,neighborhood:p.neighborhood||CFG.neighborhood||null,category:p.category||CFG.category||null,props:p});if(PH){try{posthog.capture(name,p);}catch(e){}}}
var df=document.getElementById('drop-form');var dop=document.getElementById('drop-open');function dopen(){if(!df||!dop)return;dop.parentNode.hidden=true;df.hidden=false;df.email.focus();}if(dop)dop.addEventListener('click',dopen);if(location.hash==='#drop')dopen();if(df)df.addEventListener('submit',function(e){e.preventDefault();var em=(df.email.value||'').trim();if(em.indexOf('@')<0)return;sb('subscribers',{email:em,source:'seo'});ev('signup',{placement:'seo'});df.hidden=true;var ok=document.getElementById('drop-ok');if(ok)ok.hidden=false;});
if(!BOT){(function(){var t=null,sent=false,IN=['pointerdown','touchstart','keydown','scroll'];function tap(){fire('interaction');}
function fire(via){if(sent)return;sent=true;if(t)clearTimeout(t);document.removeEventListener('visibilitychange',arm);document.removeEventListener('prerenderingchange',arm);IN.forEach(function(x){removeEventListener(x,tap,true);});ev('page_seen',{via:via});}
function arm(){if(document.visibilityState==='visible'&&!document.prerendering){if(!t)t=setTimeout(function(){fire('timer');},2000);}else if(t){clearTimeout(t);t=null;}}
document.addEventListener('visibilitychange',arm);document.addEventListener('prerenderingchange',arm);IN.forEach(function(x){addEventListener(x,tap,{capture:true,passive:true});});arm();})();}
if(CFG.page_type==='brand')ev('brand_view',{});
function cp(el){return{brand:el.getAttribute('data-brand')||CFG.brand||null,product_key:el.getAttribute('data-product-key')||null,category:el.getAttribute('data-category')||CFG.category||null};}
try{var io=new IntersectionObserver(function(es){es.forEach(function(x){if(x.isIntersecting){ev('product_impression',cp(x.target));io.unobserve(x.target);}});},{threshold:0.5});
document.querySelectorAll('.card[data-ev="product"]').forEach(function(el){io.observe(el);});}catch(e){}
document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('[data-ev]');if(!a)return;var t=a.getAttribute('data-ev');
if(t==='chip')ev('chip_tap',{brand:a.getAttribute('data-brand')||null,neighborhood:a.getAttribute('data-hood')||null,category:a.getAttribute('data-cat')||null,label:(a.textContent||'').trim()});
else if(t==='directions')ev('directions_click',{dispensary:a.getAttribute('data-dispensary')||CFG.dispensary||null,url:a.getAttribute('href')||null});
else if(t==='menu')ev('menu_click',{brand:a.getAttribute('data-brand')||CFG.brand||null,dispensary:a.getAttribute('data-dispensary')||CFG.dispensary||null,url:a.getAttribute('href')||null});},true);
})();
</script>""" % json.dumps(cfg)
    return _lean_analytics(js) if lean else js

# The /start page's cut of the snippet: the same visitor and session ids,
# link tags, pageviews row, PostHog and Meta PageView, page_seen and events,
# without the per-page columns and click handlers whose names would trip its
# word check. Stays quiet when the page is redirecting (SENSEI_SKIP), and
# hands the page `senseiEv(name, props)`, which returns a promise that settles
# once the event's row can be sent.
def _lean_analytics(js):
    def cut(js, start, end):
        a = js.index(start)
        return js[:a] + js[js.index(end, a) + len(end):]
    swaps = [
        ("(function(){var CFG=", "(function(){if(window.SENSEI_SKIP)return;var CFG="),
        ("brand:CFG.brand||null,dispensary:CFG.dispensary||null,neighborhood:CFG.neighborhood||null,src:TAGS.src", "src:TAGS.src"),
        ("var base={brand:CFG.brand||null,product_key:null,dispensary:CFG.dispensary||null,neighborhood:CFG.neighborhood||null,page_type:CFG.page_type,source:SRC};",
         "var base={page_type:CFG.page_type,source:SRC};"),
        ("brand:p.brand||CFG.brand||null,product_key:p.product_key||null,dispensary:p.dispensary||CFG.dispensary||null,neighborhood:p.neighborhood||CFG.neighborhood||null,category:p.category||CFG.category||null,", ""),
        # Which browser the visit is in (Instagram's and Facebook's in-app
        # browsers name themselves in the user agent) and whether the page
        # was on screen when it loaded: the apps preload ad links in the
        # background, and those loads never become page_seen.
        ("var TAGS=(function(){",
         "var UA=navigator.userAgent||'',IAB=/Instagram/.test(UA)?'instagram':/FBAN|FBAV|FB_IAB|FBIOS/.test(UA)?'facebook':'none',"
         "VIS0=document.visibilityState||null,PRE0=!!document.prerendering;var TAGS=(function(){"),
        ("var base={page_type:CFG.page_type,source:SRC};",
         "var base={page_type:CFG.page_type,source:SRC,in_app_browser:IAB,is_instagram_app:IAB==='instagram',visibility_at_load:VIS0,prerendering_at_load:PRE0};"),
        # The pageview is sent by hand after register(), so it carries those
        # properties too; pageleave stays on.
        ("posthog.init(CFG.key,{api_host:CFG.host,capture_pageview:true,autocapture:false,person_profiles:'identified_only'});",
         "posthog.init(CFG.key,{api_host:CFG.host,capture_pageview:false,capture_pageleave:true,autocapture:false,person_profiles:'identified_only'});"),
        ("posthog.register(base);PH=true;", "posthog.register(base);posthog.capture('$pageview');PH=true;"),
        ("function ev(name,p){p=p||{};p.seq=++SEQ;", "function ev(name,p){p=p||{};p.seq=++SEQ;p.in_app_browser=IAB;"),
    ]
    for old, new in swaps:
        assert old in js, old[:40]
        js = js.replace(old, new)
    js = cut(js, "function eng(){", "fbq('track','CompleteRegistration',{},o);}catch(e){}}\n")
    js = js.replace("function eid(){", "function fb(){}\nfunction eid(){")
    js = cut(js, "var df=document.getElementById('drop-form');", "\n")
    tail = js.index("if(CFG.page_type==='brand')ev('brand_view',{});")
    return js[:tail] + "window.senseiEv=function(n,p){ev(n,p);return GEO;};\n})();\n</script>"
def page(title, desc, path, jsonld, body, page_type=None, ctx=None, secondary=None):
    canon = SITE_URL + path
    # The top line's right side names the borough on shop and neighborhood
    # pages; everything else is the city. Not an analytics property.
    ctx = dict(ctx or {})
    place = ctx.pop("borough", None) or "New York City"
    # No 21+ check on these pages (removed Dec 2026; decision of 27 Oct 2026).
    # The app keeps its own bottom sheet and /start asks on the first tap.
    if page_type in PRICE_PAGES and jsonld:
        jsonld = [{**jsonld[0], "dateModified": CHECKED_ISO}] + list(jsonld[1:])
    ld = "".join(f'<script type="application/ld+json">{json.dumps(j)}</script>' for j in jsonld)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="theme-color" content="#000000">
<meta name="color-scheme" content="dark">
<title>{esc(title)}</title><meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canon}">
<meta property="og:type" content="website"><meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}"><meta property="og:url" content="{canon}">
<meta property="og:image" content="{SITE_URL}/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{SITE_URL}/og.png">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;700&display=swap" rel="stylesheet">
<style>{CSS}</style>{ld}</head><body{' class="sec"' if secondary else ''}>
{_secondary_open(secondary) if secondary else ''}<div class="wrap">
{'' if secondary else _TOP}
<main>{body}</main>
{_secondary_close(secondary) if secondary else _end(path) + menu_html(path, MENU_COUNTS)}{'' if secondary else TRAIL_JS}{analytics_js(page_type, ctx)}</body></html>
"""

_TOP = '<div class="top"><a class="wm" href="/">Sensei</a><button class="mnu" type="button" id="menu-open" aria-label="Menu"><span class="burger"></span>Menu</button></div>'

def _secondary_open(sec):
    return '<div class="sh-sentinel" id="sh-sentinel" aria-hidden="true"></div>' + secondary_header(sec[1])

def _secondary_close(sec):
    return secondary_footer(sec[0]) + '</div>' + SECONDARY_JS

# The weekly-drop sign-up shows on the home only, not on shop, neighborhood,
# brand or product pages.
def _end(path):
    return _END.replace("{signup}", _SIGNUP if path == "/" else "")

_SIGNUP = """<div class="signup" id="drop">
<div class="sl"><button type="button" id="drop-open">Get the weekly drop <span>→</span></button></div>
<form class="inp" id="drop-form" hidden><input type="email" name="email" placeholder="Your email" aria-label="Email address for the weekly drop mailing list" autocomplete="email" required><button type="submit">Join</button></form>
<p class="dd ok" id="drop-ok" hidden>You're on the list. The first drop lands next week.</p>
</div>"""

_END = """<div class="rule"></div>
<div class="end">
{signup}<footer class="ft"><div class="contact"><a href="mailto:hello@sensei.nyc" class="ic" aria-label="Email hello@sensei.nyc" title="hello@sensei.nyc"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="3"/><path d="M4 7.5l8 5.5 8-5.5"/></svg></a><a href="https://www.instagram.com/sensei.nyc/" class="ic" aria-label="Instagram" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r="1" fill="currentColor" stroke="none"/></svg></a></div>
<div class="foot-mark" aria-label="Sensei NYC"><span class="wm">Sensei</span><div class="bullets" aria-hidden="true"><span class="mb" style="background:#00933C">N</span><span class="mb" style="background:#6CBE45">Y</span><span class="mb" style="background:#1B5E3A">C</span></div></div>
<div class="foot-rule"></div>
<nav class="legal-links" aria-label="Legal"><a href="/terms/">Terms</a><a href="/privacy/">Privacy Policy</a><a href="/about/">About</a></nav>
<p class="legal"><b>Sensei</b> is an independent guide for adults 21 and over. Sensei does not sell or deliver cannabis and is not affiliated with any dispensary, delivery service, cultivator, processor, brand, or menu platform.</p></footer>
</div>
</div>"""

# ---------- secondary pages: one shared chrome ----------
# Terms, Privacy and About aren't discovery pages, so instead of the menu they
# get a pinned bar with a way back, and a big exit at the bottom. "Back" is a
# real link to "/"; when the visitor came from another Sensei page it steps
# back in history instead, so they land where they were.
CHEVRON = ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" '
           'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>')
SECONDARY_PAGES = [("terms", "/terms/", "Terms"), ("privacy", "/privacy/", "Privacy"), ("about", "/about/", "About")]

def secondary_header(name):
    return (f'<header class="sh-bar" id="sh-bar"><div class="sh-in">'
            f'<a class="sh-back" href="/" data-back aria-label="Back to Sensei">{CHEVRON}<span>Sensei</span></a>'
            f'<span class="sh-name">{esc(name)}</span></div></header>')

def secondary_footer(current):
    cur = ' aria-current="page"'
    links = '<span aria-hidden="true">·</span>'.join(
        f'<a href="{href}"{cur if key == current else ""}>{esc(label)}</a>'
        for key, href, label in SECONDARY_PAGES)
    return (f'<footer class="sf"><a class="sf-pill" href="/" data-back>'
            f'<span class="l">{CHEVRON}Back to Sensei</span><span class="r">Dispensaries</span></a>'
            f'<nav class="sf-links" aria-label="Legal">{links}</nav>'
            f'<p class="legal"><b>Sensei</b> is an independent guide for adults 21 and over. Sensei does not sell or deliver '
            f'cannabis and is not affiliated with any dispensary, delivery service, cultivator, processor, brand, or menu platform.</p></footer>')

SECONDARY_JS = """<script>(function(){
document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a[data-back]');if(!a)return;
try{if(document.referrer&&new URL(document.referrer).origin===location.origin&&history.length>1){e.preventDefault();history.back();}}catch(_){}});
var bar=document.getElementById('sh-bar'),s=document.getElementById('sh-sentinel');
if(bar&&s&&'IntersectionObserver' in window){new IntersectionObserver(function(en){bar.classList.toggle('scrolled',!en[0].isIntersecting);}).observe(s);}
})();</script>"""

# The route trail (same as the app's): a round back button, then a green
# line with a stop per level, this page last. It shows the same levels as the
# page's BreadcrumbList. ← goes back to the previous Sensei page when the
# visitor came from one (TRAIL_JS), else up one level (its href).
def trail(items):
    stops = "".join(
        f'<li class="trail-stop now" aria-current="page"><span class="trail-dot"></span><span>{esc(n)}</span></li>'
        if i == len(items) - 1 else
        f'<li class="trail-stop"><a href="{u}"><span class="trail-dot"></span><span>{esc(n)}</span></a></li>'
        for i, (n, u) in enumerate(items))
    up = items[-2][1] if len(items) > 1 else "/"
    return (f'<nav class="trail" aria-label="Breadcrumb"><a class="trail-back" href="{up}" aria-label="Back">'
            '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 12H5"/><path d="M11 6l-6 6 6 6"/></svg>'
            f'</a><div class="trail-line"><ol class="trail-stops">{stops}</ol></div></nav>')

TRAIL_JS = """<script>(function(){var l=document.querySelector('.trail-line');if(l)l.scrollLeft=l.scrollWidth;
document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a.trail-back');if(!a)return;
try{if(document.referrer&&new URL(document.referrer).origin===location.origin&&history.length>1){e.preventDefault();history.back();}}catch(_){}});
})();</script>"""

def breadcrumb(items):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n,
                                 "item": SITE_URL + u} for i, (n, u) in enumerate(items)]}

def itemlist(name, names):
    return {"@context": "https://schema.org", "@type": "ItemList", "name": name,
            "numberOfItems": len(names),
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n} for i, n in enumerate(names)]}

def pcard(p):
    img = f'<img src="{esc(p.get("image_url"))}" alt="" loading="lazy">' if p.get("image_url") else ""
    # One meta line: brand · strain · THC · type, whichever are present.
    bits = [p.get("brand"), p.get("strain_type")]
    if thc_ok(p): bits.append(f'{round(p["thc_pct"])}% THC')
    if p.get("category"): bits.append(clabel(p["category"]))
    meta = " · ".join(esc(b) for b in bits if b)
    name = p.get("name") or ""
    attrs = (f'data-ev="product" data-brand="{esc(p.get("brand") or "")}" '
             f'data-product-key="{esc(pkey(p.get("brand"), name))}" '
             f'data-category="{esc(p.get("category") or "")}"')
    return (f'<div class="card" {attrs}><span class="tile">{img}</span><div class="l">'
            f'<div class="nm">{esc(name)}</div><div class="mt">{meta}</div></div>'
            f'<div class="r"><div class="pr">{money(p.get("price_min"))}</div><div class="pg">from</div></div></div>')

def write(path, html):
    out = DIST / path.strip("/") / "index.html" if path != "/" else DIST / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)

def catbars(cats, link_fn):
    if not cats: return ""
    mx = max(cats.values())
    rows = ""
    for cat, n in sorted(cats.items(), key=lambda kv: -kv[1]):
        href = link_fn(cat)
        inner = (f'<span class="bk">{esc(clabel(cat))}</span>'
                 f'<span class="bt"><span class="bf" style="width:{round(n/mx*100)}%"></span></span>'
                 f'<span class="bn">{n}</span>')
        rows += f'<a class="brow" href="{href}" data-ev="chip" data-cat="{esc(cat)}">{inner}</a>'
    return f'<div class="bars">{rows}</div>'

# ---------- page builders ----------
def directions_url(name, address, lat, lng):
    """Google Maps directions to the shop. Name + address resolves to the
    business listing; coordinates are the fallback when there's no address."""
    if address:
        dest = f"{name}, {address}"
    elif lat is not None and lng is not None:
        dest = f"{lat},{lng}"
    else:
        dest = f"{name}, New York, NY"
    return "https://www.google.com/maps/dir/?api=1&destination=" + quote(dest)

# Titles: under about 60 characters where the name allows. "| Sensei" goes
# before the neighborhood does.
def fit_title(*parts, suffix=" | Sensei", limit=60):
    t = "".join(parts)
    return t + suffix if len(t + suffix) <= limit else t

# Shop details from the menu platform (stores.hours/phone/website/pickup/
# delivery, mapped from info_raw). Each shows only when the platform gave it.
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
def _clock(hhmm):
    try:
        h, m = (int(x) for x in str(hhmm).split(":")[:2])
    except ValueError:
        return None
    if not (0 <= h <= 24 and 0 <= m < 60):
        return None
    suffix = "am" if h < 12 or h == 24 else "pm"
    mins = "" if m == 0 else f":{m:02d}"
    return f"{h % 12 or 12}{mins}{suffix}"

def _hours_text(h):
    if h.get("closed"):
        return "Closed"
    a, b = _clock(h.get("open")), _clock(h.get("close"))
    return f"{a}–{b}" if a and b else None

def shop_details(d):
    det = d.get("details") or {}
    hours = [h for h in (det.get("hours") or []) if isinstance(h, dict) and h.get("day") in DAYS]
    hours.sort(key=lambda h: DAYS.index(h["day"]))
    lines, ld = [], {}
    if hours:
        rows = "".join(f'<li><span>{esc(h["day"])}</span><span>{esc(_hours_text(h))}</span></li>'
                       for h in hours if _hours_text(h))
        if rows:
            lines.append(f'<ul class="hours" aria-label="Opening hours">{rows}</ul>')
        ld["openingHoursSpecification"] = [
            {"@type": "OpeningHoursSpecification", "dayOfWeek": h["day"], "opens": h["open"], "closes": h["close"]}
            for h in hours if not h.get("closed") and h.get("open") and h.get("close")]
        if not ld["openingHoursSpecification"]:
            ld.pop("openingHoursSpecification")
    bits = []
    phone = (det.get("phone") or "").strip()
    if phone:
        tel = re.sub(r"[^0-9+]", "", phone)
        bits.append(f'<a href="tel:{esc(tel)}">{esc(phone)}</a>')
        ld["telephone"] = phone
    site = (det.get("website") or "").strip()
    if re.match(r"^https?://", site):
        host = re.sub(r"^https?://(www\.)?", "", site).rstrip("/")
        bits.append(f'<a href="{esc(site)}" target="_blank" rel="noopener nofollow">{esc(host)}</a>')
        ld["sameAs"] = [site]
    service = [w for w, on in (("Pickup", det.get("pickup")), ("Delivery", det.get("delivery"))) if on]
    if service:
        bits.append(esc(" and ".join(service)))
    if bits:
        lines.insert(0, f'<p class="addr det">{" · ".join(bits)}</p>')
    return "".join(lines), ld

# "Pre-rolls here start at $X. The median starting price across the N shops
# in Midtown is $Y." From the snapshot's price_lines: the shop's two largest
# categories, compared with its neighborhood (3+ shops stocking it) or else
# its borough. Nothing is printed when neither has three.
def price_lines(d):
    out = []
    for pl in (d.get("price_lines") or [])[:2]:
        # Under $1 is a menu placeholder (a $0.01 listing), not a price.
        if not pl.get("start") or pl["start"] < 1 or not pl.get("median") or (pl.get("shops") or 0) < 3:
            continue
        area = pl["area"]
        out.append(f'<p class="pline">{esc(clabel(pl["category"]))} here start at <b>{money(pl["start"])}</b>. '
                   f'The median starting price across the {pl["shops"]:,} shops in {esc(area)} is <b>{money(pl["median"])}</b>.</p>')
    return "".join(out)

def build_dispensary(d):
    path = disp_path(d["slug"])
    hoodslug = slugify(d["neighborhood"]) if d.get("neighborhood") else None
    # Sensei → the shop's neighborhood page (or the neighborhoods index when
    # it has none) → the shop: the trail and the BreadcrumbList.
    crumbs = [("Sensei", "/"),
              (d["neighborhood"], f"/neighborhoods/{hoodslug}/") if hoodslug in HOOD_SLUGS else ("Neighborhoods", "/neighborhoods/"),
              (d["name"], path)]
    place = d.get("neighborhood") or d.get("borough") or "NYC"
    title = fit_title(f"{d['name']} Menu & Prices · {place} Dispensary")
    desc = (f"{d['name']} in {place}: "
            f"{d['in_stock']:,} products in stock from {d['brands']:,} brands, from {money(d['min_price'])}. "
            f"Compare prices across NYC dispensaries on Sensei.")
    details_html, details_ld = shop_details(d)
    street = (d.get("address") or "").split(",")
    addr = {"@type": "PostalAddress", "streetAddress": street[0].strip() if street else None,
            "addressLocality": "New York", "addressRegion": "NY", "addressCountry": "US"}
    full_addr = re.sub(r",\s*USA$", "", (d.get("address") or "").strip())
    maps = directions_url(d["name"], full_addr, d.get("lat"), d.get("lng"))
    ld = [{"@context": "https://schema.org", "@type": ["Store", "LocalBusiness"], "name": d["name"],
           "url": SITE_URL + path, "image": (d["featured"] or [{}])[0].get("image_url"),
           "address": addr, "geo": {"@type": "GeoCoordinates", "latitude": d.get("lat"), "longitude": d.get("lng")},
           "hasMap": maps,
           "areaServed": f"{d.get('borough') or 'New York'}, NY", **details_ld},
          breadcrumb(crumbs)]
    cp = get_copy("dispensary", d["slug"], d["name"])
    ld.append(faq_ld(cp))
    # brand chips -> brand pages where they exist
    bchips = ""
    for b in (d.get("top_brands") or []):
        s = slugify(b["brand"])
        href = f"/brands/{s}/" if s in BRAND_SLUGS else app_brand(b["brand"])
        bchips += f'<a class="chip" href="{href}" data-ev="chip" data-brand="{esc(b["brand"])}">{esc(b["brand"])} <span class="c">{b["n"]}</span></a>'
    cats = catbars(d.get("categories") or {},
                   lambda c: (f"/nyc/{c}/" if c in CAT_SLUGS else app_cat(c, f"store={d['slug']}")))
    feat = "".join(pcard(p) for p in (d.get("featured") or [])[:4])
    # Marked-down items at this shop, opened in the app with only those showing.
    on_sale = d.get("on_sale") or 0
    sale_row = (f'<a class="salerow" href="{app_store(d["slug"])}&sale=1" data-ev="menu" data-dispensary="{esc(d["name"])}">'
                f'<span><span class="pct">Sale</span>{on_sale:,} item{"" if on_sale == 1 else "s"} on sale here</span><span>→</span></a>') if on_sale else ""
    # Products here that have their own "where to buy" page, with this shop's price.
    picks = SHOP_POPULAR_PICKS.get(d["slug"]) or []
    popular = (f'<h2 class="sh">Popular here</h2>'
               + product_rows([(p, price, f'{esc(clabel(p["category"]))} · on {_n_shops(p["shops"])}\' menus', "here") for p, price in picks])
               + ALL_PRODUCTS_ROW) if picks else ""
    body = f"""
<div class="lay"><div class="lead">
{trail(crumbs)}
<p class="kicker">{esc(d.get('neighborhood') or '')} · {esc(d.get('borough') or '')}</p>
<h1>{esc(d['name'])}</h1>
<p class="addr">{f'<span>{esc(full_addr)}</span>' if full_addr else ''}<a class="dir" href="{esc(maps)}" target="_blank" rel="noopener" data-ev="directions" data-dispensary="{esc(d['name'])}">Directions in Google Maps →</a></p>
{details_html}{price_lines(d)}
{copy_intro(cp)}
</div><aside class="side"><div class="stats"><div class="stat"><span class="n">{d['in_stock']:,}</span><span class="k">In stock</span></div>
<div class="stat"><span class="n">{d['brands']}</span><span class="k">Brands</span></div>
<div class="stat"><span class="n">{money(d['min_price'])}</span><span class="k">From</span></div></div>
<div class="hero"><div class="bn">{esc(d.get('neighborhood') or 'NYC')} · live menu</div>
<h2>Shop {esc(d['name'])} on Sensei</h2>
<p>Compare every item here against nearby NYC shops — then order where it's cheapest.</p>
<a class="cta" href="{app_store(d['slug'])}" data-ev="menu" data-dispensary="{esc(d['name'])}"><span>Browse {esc(d['name'])}</span><span>→</span></a></div>
{PRICES_CHECKED}</aside>
<div class="rest">{sale_row}<h2 class="sh">What's on the shelf</h2>{cats}
<h2 class="sh">Top brands here</h2><div class="chips">{bchips}</div>
<h2 class="sh">Featured right now</h2>{feat}
{popular}
{copy_sections(cp, d['name'])}
<h2 class="sh">Explore Sensei</h2>{crosslinks(exclude_store=d['slug'], hood=d.get('neighborhood'))}
</div></div>
"""
    write(path, page(title, desc, path, ld, body, "dispensary",
                     {"dispensary": d["name"], "neighborhood": d.get("neighborhood"), "borough": d.get("borough")}))
    return path

# Distance in miles between two shops (great circle; fine at city scale).
def miles(a, b):
    import math
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))

DISP_BY_SLUG = {d["slug"]: d for d in SITE["dispensaries"]}
def nearest_outside(n, k=4):
    """Shops closest to this neighborhood's shops that are in other
    neighborhoods: for a neighborhood with one shop, so its page shows the
    nearby choices. Clearly labeled as nearby, not in the neighborhood."""
    here = [DISP_BY_SLUG[s["slug"]] for s in (n.get("stores_list") or []) if s["slug"] in DISP_BY_SLUG]
    pts = [(d["lat"], d["lng"]) for d in here if d.get("lat") is not None]
    if not pts:
        return []
    out = []
    for d in SITE["dispensaries"]:
        if d.get("neighborhood") == n["neighborhood"] or d.get("lat") is None:
            continue
        out.append((min(miles(p, (d["lat"], d["lng"])) for p in pts), d))
    return sorted(out, key=lambda x: (x[0], x[1]["slug"]))[:k]

def build_neighborhood(n):
    slug = slugify(n["neighborhood"]); path = f"/neighborhoods/{slug}/"
    title = fit_title(f"Weed in {n['neighborhood']} — {n['stores']} Dispensar{'y' if n['stores'] == 1 else 'ies'}, Menus & Prices")
    desc = (f"Compare {n['stores']} licensed cannabis dispensar{'y' if n['stores'] == 1 else 'ies'} in {n['neighborhood']}, {n['borough']}: "
            f"{n['in_stock']:,} products in stock. Filter {n['neighborhood']} by category and price on Sensei.")
    ld = [itemlist(f"Dispensaries in {n['neighborhood']}", [s["name"] for s in (n.get("stores_list") or [])]),
          breadcrumb([("Sensei", "/"), ("Neighborhoods", "/neighborhoods/"), (n["neighborhood"], path)])]
    cp = get_copy("neighborhood", slug, n["neighborhood"])
    ld.append(faq_ld(cp))
    cats = catbars(n.get("categories") or {},
                   lambda c: (f"/nyc/{c}/" if c in CAT_SLUGS else app_hood(n["neighborhood"], c)))
    stores = ""
    for s in (n.get("stores_list") or []):
        href = disp_path(s["slug"]) if s["slug"] in STORE_SLUGS else app_store(s["slug"])
        stores += (f'<a class="row" href="{href}"><div class="l"><span class="mb s">{esc((s["name"] or "?")[:1].upper())}</span><div><div class="snm">{esc(s["name"])}</div>'
                   f'<div class="sd">{esc((s.get("address") or "").split(",")[0])}</div></div></div>'
                   f'<div class="sn"><b>{s["in_stock"]:,}</b>in stock</div></a>')
    stores = f'<div class="shops">{stores}</div>'
    near = ""
    if n["stores"] <= 1:
        rows = ""
        for dist, d in nearest_outside(n):
            href = disp_path(d["slug"]) if d["slug"] in STORE_SLUGS else app_store(d["slug"])
            rows += (f'<a class="row" href="{href}"><div class="l"><span class="mb s">{esc((d["name"] or "?")[:1].upper())}</span><div><div class="snm">{esc(d["name"])}</div>'
                     f'<div class="sd">{esc(d.get("neighborhood") or d.get("borough") or "")} · {dist:.1f} mi away</div></div></div>'
                     f'<div class="sn"><b>{d["in_stock"]:,}</b>in stock</div></a>')
        if rows:
            near = (f'<h2 class="sh">Nearest shops in adjoining areas</h2>'
                    f'<p class="pline">Not in {esc(n["neighborhood"])}: the closest licensed shops in other neighborhoods, by straight-line distance.</p>'
                    f'<div class="shops">{rows}</div>')
    boro = BOROUGH_BY_NAME.get(n.get("borough"))
    boro_link = (f'<a class="salerow" href="{borough_path(boro["borough"])}"><span>All of {esc(boro["borough"])}: '
                 f'{boro["shops"]:,} shops in {len(boro.get("neighborhoods") or [])} neighborhoods</span><span>→</span></a>') if boro else ""
    feat = "".join(pcard(p) for p in (n.get("featured") or [])[:4])
    area = area_products("neighborhood", n["neighborhood"])
    where = (f'<h2 class="sh">Where to buy it in {esc(n["neighborhood"])}</h2>'
             + product_rows([(p, lo, f'{esc(clabel(p["category"]))} · {_n_shops(k)} here', "from") for p, lo, k in area])
             + ALL_PRODUCTS_ROW) if area else ""
    body = f"""
<div class="lay"><div class="lead">
{trail([("Sensei", "/"), ("Neighborhoods", "/neighborhoods/"), (n["neighborhood"], path)])}
<p class="kicker">{esc(n['borough'])}</p>
<h1>Weed in {esc(n['neighborhood'])}</h1>
{copy_intro(cp)}
</div><aside class="side"><div class="stats"><div class="stat"><span class="n">{n['stores']}</span><span class="k">Shops</span></div>
<div class="stat"><span class="n">{n['in_stock']:,}</span><span class="k">In stock</span></div>
<div class="stat"><span class="n">{len(n.get('categories') or {})}</span><span class="k">Categories</span></div></div>
<div class="hero"><div class="bn">{n['stores']} shop{'' if n['stores'] == 1 else 's'} · one search</div>
<h2>Shop all of {esc(n['neighborhood'])} on Sensei</h2>
<p>Every {esc(n['neighborhood'])} menu in one place, sorted by price and distance.</p>
<a class="cta" href="{app_hood(n['neighborhood'])}" data-ev="menu"><span>Shop {esc(n['neighborhood'])}</span><span>→</span></a></div>
{PRICES_CHECKED}</aside>
<div class="rest"><h2 class="sh">Filter {esc(n['neighborhood'])} by category</h2>{cats}
<h2 class="sh">Dispensaries in {esc(n['neighborhood'])}</h2>{stores}
{near}
<h2 class="sh">Popular right now</h2>{feat}
{where}
{copy_sections(cp, n['neighborhood'])}
{deal_link((n.get('borough') or '').lower())}{boro_link}
<h2 class="sh">Explore Sensei</h2>{crosslinks(exclude_hood=slug)}
</div></div>
"""
    write(path, page(title, desc, path, ld, body, "neighborhood",
                     {"neighborhood": n["neighborhood"], "borough": n.get("borough")}))
    return path

def build_brand(b):
    slug = slugify(b["brand"]); path = f"/brands/{slug}/"
    title = fit_title(f"{b['brand']} in NYC — {b['stores']} Dispensaries Stocking It")
    desc = (f"Find {b['brand']} at {b['stores']} NYC dispensaries: {b['in_stock']:,} products from {money(b['min_price'])}. "
            f"See every store stocking {b['brand']} and compare prices on Sensei.")
    ld = [itemlist(f"NYC dispensaries stocking {b['brand']}", [s["name"] for s in (b.get("stores_list") or [])]),
          breadcrumb([("Sensei", "/"), ("Brands", "/brands/"), (b["brand"], path)])]
    cp = get_copy("brand", slug, b["brand"])
    ld.append(faq_ld(cp))
    cchips ="".join(f'<span class="chip">{esc(clabel(c))} <span class="c">{n}</span></span>'
                     for c, n in sorted((b.get("categories") or {}).items(), key=lambda kv: -kv[1]))
    stores = ""
    for s in (b.get("stores_list") or []):
        href = disp_path(s["slug"]) if s["slug"] in STORE_SLUGS else app_store(s["slug"])
        hs = slugify(s.get("neighborhood") or "")
        place = (f'<a href="/neighborhoods/{hs}/">{esc(s.get("neighborhood"))}</a>' if hs in HOOD_SLUGS else esc(s.get("neighborhood") or ""))
        stores += (f'<a class="row" href="{href}"><div class="l"><span class="mb s">{esc((s["name"] or "?")[:1].upper())}</span><div><div class="snm">{esc(s["name"])}</div>'
                   f'<div class="sd">{place}, {esc(s.get("borough") or "")}</div></div></div>'
                   f'<div class="sn"><b>{money(s.get("min_price"))}</b>from · {s["n"]} items</div></a>')
    stores = f'<div class="shops">{stores}</div>'
    feat = "".join(pcard({**p, "brand": b["brand"]}) for p in (b.get("featured") or [])[:4])
    # The brand's products that have their own "where to buy" page.
    prods = [p for p in PRODUCT_PAGES if p["brand"].lower().rstrip(". ") == b["brand"].lower().rstrip(". ")]
    plist = ""
    if prods:
        rows = "".join(
            f'<a class="row" href="{product_path(p)}"><div class="l"><span class="mb s">{esc(clabel(p["category"])[:1])}</span><div><div class="snm">{esc(p["title"])}</div>'
            f'<div class="sd">{esc(clabel(p["category"]))} · {p["shops"]:,} shops</div></div></div>'
            f'<div class="sn"><b>{money(p["low"])}</b>from</div></a>'
            for p in sorted(prods, key=lambda p: (-p["shops"], p["title"])))
        plist = f'<h2 class="sh">Where to buy {esc(b["brand"])}, product by product</h2><div class="shops">{rows}</div>'
    body = f"""
<div class="lay"><div class="lead">
{trail([("Sensei", "/"), ("Brands", "/brands/"), (b["brand"], path)])}
<p class="kicker">Brand</p>
<h1>{esc(b['brand'])} in NYC</h1>
{copy_intro(cp)}
</div><aside class="side"><div class="stats"><div class="stat"><span class="n">{b['stores']}</span><span class="k">Stores stock it</span></div>
<div class="stat"><span class="n">{b['in_stock']:,}</span><span class="k">In stock</span></div>
<div class="stat"><span class="n">{money(b['min_price'])}</span><span class="k">From</span></div></div>
<div class="hero"><div class="bn">Carried at {b['stores']} shops</div>
<h2>See every store stocking {esc(b['brand'])}</h2>
<p>Compare {esc(b['brand'])} prices across all {b['stores']} NYC shops on Sensei.</p>
<a class="cta" href="{app_brand(b['brand'])}" data-ev="menu" data-brand="{esc(b['brand'])}"><span>Find {esc(b['brand'])} nearby</span><span>→</span></a></div>
{PRICES_CHECKED}</aside>
<div class="rest"><h2 class="sh">What {esc(b['brand'])} makes</h2><div class="chips">{cchips}</div>
<h2 class="sh">Stores carrying {esc(b['brand'])}</h2>{stores}
<h2 class="sh">Popular {esc(b['brand'])} products</h2>{feat}
{plist}
{copy_sections(cp, b['brand'])}
<h2 class="sh">Explore Sensei</h2>{crosslinks(exclude_brand=slug)}
</div></div>
"""
    write(path, page(title, desc, path, ld, body, "brand", {"brand": b["brand"]}))
    return path

def build_category(c):
    cat = c["category"]; path = f"/nyc/{cat}/"; label = clabel(cat)
    title = fit_title(f"{label} in NYC — {c['in_stock']:,} in Stock from {money(c['min_price'])}")
    desc = (f"Compare {label.lower()} across {c['stores']} NYC dispensaries: {c['in_stock']:,} in stock "
            f"from {c['brands']} brands, starting at {money(c['min_price'])}. Filter by price and neighborhood on Sensei.")
    ld = [itemlist(f"{label} in New York City", [((p.get('brand') or '') + ' ' + (p.get('name') or '')).strip() for p in (c.get("featured") or [])]),
          breadcrumb([("Sensei", "/"), ("Products", "/nyc/"), (label, path)])]
    cp = get_copy("category", cat, label)
    ld.append(faq_ld(cp))
    bchips = ""
    for x in (c.get("top_brands") or []):
        s = slugify(x["brand"]); href = f"/brands/{s}/" if s in BRAND_SLUGS else app_brand(x["brand"])
        bchips += f'<a class="chip" href="{href}" data-ev="chip" data-brand="{esc(x["brand"])}">{esc(x["brand"])} <span class="c">{x["n"]}</span></a>'
    hchips = ""
    for h in (c.get("neighborhoods") or []):
        s = slugify(h["neighborhood"]); href = f"/neighborhoods/{s}/" if s in HOOD_SLUGS else app_hood(h["neighborhood"], cat)
        hchips += f'<a class="chip" href="{href}" data-ev="chip" data-hood="{esc(h["neighborhood"])}">{esc(h["neighborhood"])} <span class="c">{h["n"]}</span></a>'
    feat = "".join(pcard({**p, "category": cat}) for p in (c.get("featured") or [])[:6])
    inc = [x[0] for x in spread_pick([(p,) for p in PRODUCTS_BY_SHOPS if p["category"] == cat and (p.get("low") or 0) >= 1], 8, _area_links)]
    where = (f'<h2 class="sh">Where to buy popular {esc(label.lower())}</h2>'
             + product_rows([(p, p["low"], _n_shops(p["shops"]), "from") for p in inc])
             + ALL_PRODUCTS_ROW) if inc else ""
    body = f"""
<div class="lay"><div class="lead">
{trail([("Sensei", "/"), ("Products", "/nyc/"), (label, path)])}
<p class="kicker">New York City</p>
<h1>{esc(label)} in NYC</h1>
{copy_intro(cp)}
</div><aside class="side"><div class="stats"><div class="stat"><span class="n">{c['in_stock']:,}</span><span class="k">In stock</span></div>
<div class="stat"><span class="n">{c['stores']}</span><span class="k">Dispensaries</span></div>
<div class="stat"><span class="n">{money(c['min_price'])}</span><span class="k">From</span></div></div>
<div class="hero"><div class="bn">{c['brands']} brands · {c['stores']} shops</div>
<h2>Find the best {esc(label.lower())} near you</h2>
<p>Every NYC {esc(label.lower())} listing, ranked by price and distance on Sensei.</p>
<a class="cta" href="{app_cat(cat)}" data-ev="menu" data-cat="{esc(cat)}"><span>Browse {esc(label.lower())}</span><span>→</span></a></div>
{PRICES_CHECKED}</aside>
<div class="rest"><h2 class="sh">Top {esc(label.lower())} brands</h2><div class="chips">{bchips}</div>
<h2 class="sh">Where it's stocked</h2><div class="chips">{hchips}</div>
<h2 class="sh">Featured {esc(label.lower())}</h2>{feat}
{where}
{copy_sections(cp, label)}
{deal_link(cat)}
<h2 class="sh">Explore Sensei</h2>{crosslinks(exclude_cat=cat)}
</div></div>
"""
    write(path, page(title, desc, path, ld, body, "category", {"category": cat}))
    return path

# ---------- deal pages ----------
# /deals/<key>/: every item a menu marks down 20-75% (the rule is in
# seo/snapshot.sql and supabase/deals.sql), one page per borough, one per
# product type and one by price. /deals itself is the app's deals page, so
# these pages hang off it: the trail's "Deals" stop goes there and each
# page's button opens it already filtered. A page with fewer than DEAL_MIN
# deals is not built (and, once published, redirects to /deals).
DEALS = SITE.get("deals") or {}
DEAL_MIN = 8
DEAL_PAGES = [g for g in (DEALS.get("pages") or []) if (g.get("n") or 0) >= DEAL_MIN and g.get("items")]
DEAL_BY_KEY = {g["key"]: g for g in DEAL_PAGES}
def deal_path(key): return f"/deals/{key}/"

def deal_h1(g):
    if g["kind"] == "borough": return f"Weed deals in {g['label']}"
    if g["kind"] == "category": return f"{clabel(g['key'])} deals in NYC"
    return f"Weed deals {g['label'].lower()}"

def deal_link(key, text=None):
    """A row linking to a deal page from another page, or nothing if that page isn't built."""
    g = DEAL_BY_KEY.get(key)
    if not g: return ""
    return (f'<a class="salerow" href="{deal_path(key)}" data-ev="chip" data-cat="deals:{esc(key)}">'
            f'<span><span class="pct">Sale</span>{esc(text or deal_h1(g))}<span class="c">{g["n"]:,} marked down</span></span><span>→</span></a>')

def dcard(p):
    """A deal row: like pcard, with the shop, the −% and the regular price. Opens the deal in the app."""
    img = f'<img src="{esc(p.get("image_url"))}" alt="" loading="lazy">' if p.get("image_url") else ""
    bits = [p.get("brand"), p.get("strain_type")]
    if thc_ok(p): bits.append(f'{round(p["thc_pct"])}% THC')
    if p.get("category"): bits.append(clabel(p["category"]))
    meta = " · ".join(esc(b) for b in bits if b)
    where = " · ".join(esc(b) for b in (p.get("store_name"), p.get("neighborhood") or p.get("borough")) if b)
    name = p.get("name") or ""
    attrs = (f'data-ev="product" data-brand="{esc(p.get("brand") or "")}" '
             f'data-product-key="{esc(pkey(p.get("brand"), name))}" '
             f'data-category="{esc(p.get("category") or "")}"')
    return (f'<a class="card" href="{APP}/deals?deal={quote(str(p["id"]))}" {attrs}><span class="tile">{img}</span><div class="l">'
            f'<div class="nm">{esc(name)}</div><div class="mt">{meta}</div><div class="mt">{where}</div></div>'
            f'<div class="r"><div class="pr">{money(p.get("price_min"))}</div>'
            f'<div class="pg"><span class="pct">−{p["pct"]}%</span><span class="ws">{money(p.get("price_was"))}</span></div></div></a>')

def _series_text(pairs):
    parts = [f"{a} ({n:,})" for a, n in pairs]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]

def build_deal_page(g):
    key, kind, label = g["key"], g["kind"], g["label"]
    path = deal_path(key)
    n, shops, avg, top, low = g["n"], g["shops"], int(g["avg_pct"]), int(g["max_pct"]), g["min_price"]
    h1 = deal_h1(g)
    if kind == "borough":
        title = f"Weed Deals in {label} — {n:,} Items Marked Down | Sensei"
        what, scope = "items", f"in {label}"
        app_link, cta = f"{APP}/deals?where={quote(label)}", f"See {label} deals"
    elif kind == "category":
        noun = clabel(key).lower()
        title = f"{clabel(key)} Deals in NYC — {n:,} Marked Down, up to {top}% Off | Sensei"
        what, scope = noun, "across New York City"
        app_link, cta = f"{APP}/deals?type={quote(key)}", f"See {noun} deals"
    else:
        title = f"Weed Deals {label} in NYC — {n:,} Items Marked Down | Sensei"
        what, scope = f"items {label.lower()}", "across New York City"
        app_link, cta = f"{APP}/deals?sort=price", "See the cheapest deals"
    desc = (f"{n:,} {what} marked down at {shops} licensed dispensaries {scope}, {avg}% off on average and up to {top}% off. "
            f"Sale prices from {money(low)}. Prices checked {CHECKED_DATE}.")
    crumbs = [("Sensei", "/"), ("Deals", "/deals"), (label, path)]
    # The intro is written from the numbers, so it is never stale and never thin.
    p1 = (f"{n:,} {what} are marked down at {shops} licensed dispensar{'y' if shops == 1 else 'ies'} {scope}, "
          f"by {avg}% on average and by as much as {top}%. Sale prices start at {money(low)}.")
    if kind == "category":
        mix = sorted((g.get("by_borough") or {}).items(), key=lambda kv: -kv[1])
        p2 = f"By borough, that is {_series_text(mix)}." if mix else ""
    else:
        mix = sorted((g.get("by_cat") or {}).items(), key=lambda kv: -kv[1])[:4]
        p2 = f"By product type, the most are {_series_text([(clabel(c).lower(), k) for c, k in mix])}." if mix else ""
    ts = g.get("top_shops") or []
    if ts:
        p2 += f" The shops with the most are {_series_text([(_shop_name(x['name']), x['n']) for x in ts[:3]])}."
    p3 = ("A deal here is an item that the shop's own menu shows at a sale price 20% to 75% below its regular price, at $5 or more. "
          "Prices are menu prices, before New York's cannabis tax is added at the register. "
          "Shops end sales without notice, so check the shop's menu before you make the trip.")
    faq = [{"q": "How does Sensei find these deals?",
            "a": "Each licensed shop's menu lists a regular price and, when an item is marked down, a sale price. "
                 "Sensei reads both from every menu and lists the items marked down 20% or more."},
           {"q": "How current are these prices?",
            "a": f"They were last checked on {CHECKED_DATE}. A shop can end a sale at any time, so confirm on the shop's menu before you go."},
           {"q": "Do these prices include tax?",
            "a": "No. They are menu prices. New York's cannabis tax is added at the register."}]
    items = g["items"]
    ld = [itemlist(h1, [((x.get("brand") or "") + " " + (x.get("name") or "")).strip() for x in items]),
          breadcrumb(crumbs), faq_ld({"faq": faq})]
    rows = "".join(dcard(x) for x in items)
    shoprows = ""
    for x in ts:
        href = disp_path(x["slug"]) if x["slug"] in STORE_SLUGS else app_store(x["slug"])
        shoprows += (f'<a class="row" href="{href}"><div class="l"><span class="mb s">{esc((x["name"] or "?")[:1].upper())}</span>'
                     f'<div><div class="snm">{esc(x["name"])}</div></div></div><div class="sn"><b>{x["n"]:,}</b>deals</div></a>')
    more = "".join(f'<a class="chip" href="{deal_path(o["key"])}" data-ev="chip" data-cat="deals:{esc(o["key"])}">{esc(o["label"])} <span class="c">{o["n"]:,}</span></a>'
                   for o in DEAL_PAGES if o["key"] != key)
    faq_html = "".join(f'<details class="qa"><summary>{esc(q["q"])}</summary><p>{esc(q["a"])}</p></details>' for q in faq)
    body = f"""
<div class="lay"><div class="lead">
{trail(crumbs)}
<p class="kicker">Deals · New York City</p>
<h1>{esc(h1)}</h1>
<div class="intro"><p>{esc(p1)}</p><p>{esc(p2.strip())}</p><p>{esc(p3)}</p></div>
</div><aside class="side"><div class="stats"><div class="stat"><span class="n">{n:,}</span><span class="k">Marked down</span></div>
<div class="stat"><span class="n">{shops}</span><span class="k">Shops</span></div>
<div class="stat"><span class="n">{top}%</span><span class="k">Biggest cut</span></div></div>
<div class="hero"><div class="bn">{avg}% off on average</div>
<h2>Every deal, sorted your way</h2>
<p>Filter by product type and borough, or see what is marked down closest to you.</p>
<a class="cta" href="{app_link}" data-ev="menu"><span>{esc(cta)}</span><span>→</span></a></div>
{PRICES_CHECKED}</aside>
<div class="rest"><h2 class="sh">Biggest markdowns</h2>{rows}
<h2 class="sh">Shops with the most deals</h2><div class="shops">{shoprows}</div>
<h2 class="sh">More deals</h2><div class="chips">{more}</div>
<h2 class="sh">Deals FAQ</h2><div class="faq">{faq_html}</div>
<h2 class="sh">Explore Sensei</h2>{crosslinks()}
</div></div>
"""
    write(path, page(title, desc, path, ld, body, "deals", {"category": key if kind == "category" else None}))
    return path

# representative cross-links to the other page types (connected graph for crawl)
TOP_HOODS = sorted(HOOD_PAGES, key=lambda n: -n["in_stock"])
TOP_BRANDS = BRAND_PAGES
TOP_DISP = sorted(PAGE_DISPS, key=lambda d: -d["in_stock"])
def crosslinks(exclude_store=None, exclude_hood=None, exclude_brand=None, exclude_cat=None, hood=None, exclude_product=None):
    cards = []
    d = next((x for x in TOP_DISP if x["slug"] != exclude_store), TOP_DISP[0])
    cards.append(("Dispensary", d["name"], f"{d['neighborhood']}, {d['borough']}", disp_path(d["slug"])))
    nb = next((x for x in TOP_HOODS if slugify(x["neighborhood"]) != exclude_hood), TOP_HOODS[0])
    cards.append(("Neighborhood", nb["neighborhood"], f"{nb['stores']} shops · {nb['borough']}", f"/neighborhoods/{slugify(nb['neighborhood'])}/"))
    br = next((x for x in TOP_BRANDS if slugify(x["brand"]) != exclude_brand), TOP_BRANDS[0])
    cards.append(("Brand", br["brand"], f"{br['stores']} stores stock it", f"/brands/{slugify(br['brand'])}/"))
    cat = next((x for x in SITE["categories"] if x["category"] != exclude_cat and x["category"] != "topicals"), SITE["categories"][0])
    cards.append(("Category", clabel(cat["category"]), f"{cat['in_stock']} across NYC", f"/nyc/{cat['category']}/"))
    pr = next((x for x in PRODUCTS_BY_SHOPS if x["slug"] != exclude_product), None)
    if pr:
        cards.append(("Product", f"{pr['brand']} {pr['title']}", f"{_n_shops(pr['shops'])} · from {money(pr['low'])}", product_path(pr)))
    return '<div class="xgrid">' + "".join(
        f'<a class="xl" href="{u}"><span class="xk">{k}</span><div class="xv">{esc(v)}</div><div class="xd">{esc(dd)}</div></a>'
        for k, v, dd, u in cards) + '</div>'

# ---------- borough pages (SEO phase 3): /nyc/<borough>/ ----------
# Under /nyc/ beside the product types, since the borough is the level above
# the neighborhood in "NYC". Data only: its neighborhoods with shop counts,
# the cheapest starting price by product type, the brands with the most items
# on its shelves, and its deal page.
def build_borough(b):
    name = b["borough"]; path = borough_path(name)
    hoods = b.get("neighborhoods") or []
    crumbs = [("Sensei", "/"), ("Neighborhoods", "/neighborhoods/"), (name, path)]
    title = fit_title(f"Dispensaries in {name} — {b['shops']:,} Shops, Menus & Prices")
    desc = (f"{b['shops']:,} licensed dispensaries in {name} across {len(hoods)} neighborhoods, {b['in_stock']:,} products in stock. "
            f"Cheapest starting prices by product type and the brands on the most shelves, from live menus.")
    hood_rows = ""
    for h in hoods:
        hs = slugify(h["neighborhood"])
        href = f"/neighborhoods/{hs}/" if hs in HOOD_SLUGS else app_hood(h["neighborhood"])
        hood_rows += (f'<a class="row" href="{href}"><div class="l"><span class="mb s">{esc(h["neighborhood"][:1])}</span><div><div class="snm">{esc(h["neighborhood"])}</div>'
                      f'<div class="sd">{h["shops"]} shop{"" if h["shops"] == 1 else "s"}</div></div></div>'
                      f'<div class="sn"><b>{h["in_stock"]:,}</b>in stock</div></a>')
    cat_rows = ""
    for cat, v in sorted((b.get("cat_min") or {}).items(), key=lambda kv: -kv[1]["n"]):
        if not v.get("min") or v["min"] < 1:  # a $0.01 listing is a placeholder, not a price
            continue
        href = f"/nyc/{cat}/" if cat in CAT_SLUGS else app_cat(cat)
        cat_rows += (f'<a class="row" href="{href}"><div class="l"><span class="mb s">{esc(clabel(cat)[:1])}</span><div><div class="snm">{esc(clabel(cat))}</div>'
                     f'<div class="sd">{v["n"]:,} in stock at {v["shops"]} shops</div></div></div>'
                     f'<div class="sn"><b>{money(v["min"])}</b>from</div></a>')
    bchips = ""
    for x in (b.get("top_brands") or [])[:10]:
        sl = slugify(x["brand"])
        href = f"/brands/{sl}/" if sl in BRAND_SLUGS else app_brand(x["brand"])
        bchips += f'<a class="chip" href="{href}" data-ev="chip" data-brand="{esc(x["brand"])}">{esc(x["brand"])} <span class="c">{x["n"]:,}</span></a>'
    area = area_products("borough", name)
    where = (f'<h2 class="sh">Where to buy it in {esc(name)}</h2>'
             + product_rows([(p, lo, f'{esc(clabel(p["category"]))} · {_n_shops(k)} in {esc(name)}', "from") for p, lo, k in area])
             + ALL_PRODUCTS_ROW) if area else ""
    biggest = max(hoods, key=lambda h: (h["shops"], h["in_stock"])) if hoods else None
    lede = (f"{name} has {b['shops']:,} licensed dispensaries with live menus, in {len(hoods)} neighborhoods, "
            f"carrying {b['in_stock']:,} products between them"
            + (f"; {esc(biggest['neighborhood'])} has the most, with {biggest['shops']}." if biggest and len(hoods) > 1 else ".")
            + " Below: every neighborhood, the cheapest starting price for each product type, and the brands on the most shelves.")
    ld = [itemlist(f"Neighborhoods with dispensaries in {name}", [h["neighborhood"] for h in hoods]), breadcrumb(crumbs)]
    body = f"""
<div class="lay"><div class="lead">
{trail(crumbs)}
<p class="kicker">Borough</p>
<h1>Dispensaries in {esc(name)}</h1>
<p class="lede sm">{lede}</p>
</div><aside class="side"><div class="stats"><div class="stat"><span class="n">{b['shops']:,}</span><span class="k">Shops</span></div>
<div class="stat"><span class="n">{len(hoods)}</span><span class="k">Neighborhoods</span></div>
<div class="stat"><span class="n">{b['in_stock']:,}</span><span class="k">In stock</span></div></div>
<div class="hero"><div class="bn">{esc(name)} · live menus</div>
<h2>Shop {esc(name)} on Sensei</h2>
<p>Every {esc(name)} menu in one search, sorted by price and distance.</p>
<a class="cta" href="{APP}/?entry=borough" data-ev="menu"><span>Shop {esc(name)}</span><span>→</span></a></div>
{PRICES_CHECKED}</aside>
<div class="rest"><h2 class="sh">Neighborhoods in {esc(name)}</h2><div class="shops">{hood_rows}</div>
<h2 class="sh">Cheapest starting price by product type</h2><div class="shops">{cat_rows}</div>
<h2 class="sh">Brands on the most {esc(name)} shelves</h2><div class="chips">{bchips}</div>
{where}
{deal_link(slugify(name))}
<h2 class="sh">Explore Sensei</h2>{crosslinks()}
</div></div>
"""
    write(path, page(title, desc, path, ld, body, "borough", {"borough": name}))
    return path

# ---------- product pages (SEO phase 3): /products/<slug>/ ----------
# "Where to buy <product> in NYC": every shop stocking it with its price,
# cheapest first. No essay: a two-line summary from the page's own numbers.
# A product is the same item on several menus: same cleaned brand, name and
# product type (seo_snapshot); sizes are part of the names.
def build_product(p):
    path = product_path(p)
    full = f"{p['brand']} {p['title']}"
    crumbs = [("Sensei", "/"), ("Products", "/products/"), (full, path)]
    title = fit_title(f"Where to Buy {full} in NYC")
    if len(title) > 70:
        title = f"{full} — NYC Prices"[:70]
    at = p.get("at") or []
    lo, hi, med = p.get("low"), p.get("high"), p.get("median")
    desc = (f"{full}: {p['shops']:,} NYC dispensaries stock it, {money(lo)} to {money(hi)}, median {money(med)}. "
            f"Every shop and price, cheapest first.")
    cheapest = at[0] if at else None
    summary = (f"{p['shops']:,} licensed shops in New York stock {esc(full)} right now, from {money(lo)} to {money(hi)} "
               f"with a median of {money(med)}."
               + (f" Cheapest at {esc(_shop_name(cheapest['name']))} in {esc(cheapest.get('neighborhood') or cheapest.get('borough') or 'NYC')}." if cheapest else ""))
    rows = ""
    for a in at:
        href = disp_path(a["slug"]) if a["slug"] in STORE_SLUGS else app_store(a["slug"])
        hs = slugify(a.get("neighborhood") or "")
        place = esc(a.get("neighborhood") or a.get("borough") or "")
        rows += (f'<a class="row" href="{href}"><div class="l"><span class="mb s">{esc((_shop_name(a["name"]) or "?")[:1].upper())}</span><div><div class="snm">{esc(_shop_name(a["name"]))}</div>'
                 f'<div class="sd">{place}{", " + esc(a["borough"]) if a.get("borough") and a.get("neighborhood") else ""}</div></div></div>'
                 f'<div class="sn"><b>{money(a["price"])}</b></div></a>')
    facts = [("Type", clabel(p["category"]))]
    if p.get("thc_pct") and p["category"] in ("flower", "pre-rolls", "vaporizers", "concentrates") and 0 < p["thc_pct"] <= 100:
        facts.append(("THC (median listed)", f"{p['thc_pct']:g}%"))
    facts.append(("Price range", f"{money(lo)} – {money(hi)}"))
    facts.append(("Median price", money(med)))
    facts.append(("Shops", f"{p['shops']:,}"))
    fact_html = "".join(f'<li><span>{esc(k)}</span><span>{esc(v)}</span></li>' for k, v in facts)
    bslug = slugify(p["brand"])
    brand_link = f'/brands/{bslug}/' if bslug in BRAND_SLUGS else None
    others = ""
    for o in (p.get("others") or [])[:6]:
        href = product_link(p["brand"], o["name"], o["category"])
        label = esc(product_title({"brand": p["brand"], "name": o["name"]}))
        others += (f'<a class="chip" href="{href}">{label} <span class="c">{o["shops"]}</span></a>' if href
                   else f'<span class="chip">{label} <span class="c">{o["shops"]}</span></span>')
    img = f'<img class="pimg" src="{esc(p["image_url"])}" alt="{esc(full)}" loading="lazy">' if p.get("image_url") else ""
    offer = {"@type": "AggregateOffer", "priceCurrency": "USD", "lowPrice": lo, "highPrice": hi, "offerCount": p["shops"]}
    prod_ld = {"@context": "https://schema.org", "@type": "Product", "name": full, "brand": {"@type": "Brand", "name": p["brand"]},
               "category": clabel(p["category"]), "url": SITE_URL + path, "offers": offer}
    if p.get("image_url"):
        prod_ld["image"] = p["image_url"]
    ld = [prod_ld, breadcrumb(crumbs)]
    body = f"""
<div class="lay"><div class="lead">
{trail(crumbs)}
<p class="kicker">{esc(p['brand'])} · {esc(clabel(p['category']))}</p>
<h1>Where to buy {esc(full)} in NYC</h1>
<p class="lede sm">{summary}</p>
{img}
</div><aside class="side"><div class="stats"><div class="stat"><span class="n">{p['shops']:,}</span><span class="k">Shops</span></div>
<div class="stat"><span class="n">{money(lo)}</span><span class="k">Lowest</span></div>
<div class="stat"><span class="n">{money(med)}</span><span class="k">Median</span></div></div>
<div class="hero"><div class="bn">{esc(p['brand'])} · {esc(clabel(p['category']))}</div>
<h2>Find it near you</h2>
<p>Open it in Sensei to see the shops closest to you that have it in stock.</p>
<a class="cta" href="{APP}/?q={quote(full)}" data-ev="menu" data-brand="{esc(p['brand'])}"><span>Open in Sensei</span><span>→</span></a></div>
{PRICES_CHECKED}</aside>
<div class="rest"><h2 class="sh">Every shop that has it, cheapest first</h2><div class="shops">{rows}</div>
<h2 class="sh">The product</h2><ul class="hours facts">{fact_html}</ul>
{f'<h2 class="sh">More from {esc(p["brand"])}</h2><div class="chips">{others}</div>' if others else ''}
{f'<a class="salerow" href="{brand_link}"><span>Every {esc(p["brand"])} product and store</span><span>→</span></a>' if brand_link else ''}
<h2 class="sh">Explore Sensei</h2>{crosslinks(exclude_product=p["slug"])}
</div></div>
"""
    write(path, page(title, desc, path, ld, body, "product", {"brand": p["brand"]}))
    return path

def build_index_products():
    rows = [(f"{p['brand']} {p['title']}", f"{clabel(p['category'])} · {p['shops']:,} shops · from {money(p['low'])}", p["shops"], "shops", product_path(p))
            for p in sorted(PRODUCT_PAGES, key=lambda p: (-p["shops"], p["brand"].lower(), p["title"]))]
    return _index("/products/", "Where to Buy Popular Products in NYC | Sensei", "Where to buy it",
                  "The products stocked by the most licensed shops in New York, each with every shop that has it and its price there, "
                  "cheapest first. The list grows as more products reach the menus of enough shops to compare.",
                  rows, "Products", {})

# ---------- the dispensary index (SEO phase 2): /dispensaries/ ----------
# Every shop with a page, grouped by borough then neighborhood, A to Z, with
# its in-stock count and starting price.
def build_index_dispensaries():
    path = "/dispensaries/"
    crumbs = [("Sensei", "/"), ("Dispensaries", path)]
    by_boro = {}
    for d in PAGE_DISPS:
        by_boro.setdefault(d.get("borough") or "Other", {}).setdefault(d.get("neighborhood") or "Other", []).append(d)
    order = [b["borough"] for b in (SITE.get("boroughs") or [])] + sorted(k for k in by_boro if k not in {b["borough"] for b in (SITE.get("boroughs") or [])})
    sections = ""
    for boro in [o for o in order if o in by_boro]:
        bp = borough_path(boro)
        head = f'<a href="{bp}">{esc(boro)}</a>' if boro in BOROUGH_BY_NAME else esc(boro)
        n_shops = sum(len(v) for v in by_boro[boro].values())
        sections += f'<h2 class="sh">{head} · {n_shops} shop{"" if n_shops == 1 else "s"}</h2>'
        for hood in sorted(by_boro[boro]):
            hs = slugify(hood)
            hl = f'<a href="/neighborhoods/{hs}/">{esc(hood)}</a>' if hs in HOOD_SLUGS else esc(hood)
            rows = "".join(
                f'<a class="row" href="{disp_path(d["slug"])}"><div class="l"><span class="mb s">{esc(d["name"][:1].upper())}</span><div><div class="snm">{esc(d["name"])}</div>'
                f'<div class="sd">{esc((d.get("address") or "").split(",")[0])}</div></div></div>'
                f'<div class="sn"><b>{d["in_stock"]:,}</b>in stock · from {money(d["min_price"])}</div></a>'
                for d in sorted(by_boro[boro][hood], key=lambda d: d["name"].lower()))
            sections += f'<p class="kicker dk">{hl}</p><div class="shops">{rows}</div>'
    n = len(PAGE_DISPS)
    lede = (f"All {n:,} licensed dispensaries with a page on Sensei, by borough and neighborhood, A to Z. "
            "Each shows how many products it has in stock and its lowest price right now.")
    ld = [itemlist("NYC licensed dispensaries", [d["name"] for d in sorted(PAGE_DISPS, key=lambda d: d["name"].lower())]), breadcrumb(crumbs)]
    body = f"""
{trail(crumbs)}
<h1>Dispensaries in NYC</h1>
<p class="lede sm">{lede}</p>
{PRICES_CHECKED}
{sections}
<h2 class="sh">Explore Sensei</h2>{crosslinks(exclude_store="__none__")}
"""
    write(path, page(f"All {n:,} Licensed NYC Dispensaries, A to Z | Sensei", lede, path, ld, body, "index", None))
    return path

# ---------- home + sitemap + robots ----------
def build_home(paths):
    """The home, one-for-one with design/subway-landing.html, live numbers in."""
    title = "Sensei — every licensed cannabis menu in NYC"
    desc = ("One search across New York's licensed dispensaries. See who has it, what it costs and how far it is. "
            "Browse by neighborhood, brand or product type.")
    n_shops = STATS["shops"]
    products = STATS["in_stock"]
    products_k = f"{products // 1000}k+" if products >= 1000 else f"{products // 10 * 10}+"  # approximate, never overstates
    n_hoods = STATS["neighborhoods"]
    # Route groups: "Downtown & Brooklyn" = lower Manhattan + Brooklyn, by the
    # TOP_HOODS order; "Uptown & Queens" = the next four elsewhere. The two
    # biggest shop counts in each group are transfer stations.
    lower = {"East & West Village", "Chinatown & LES", "SoHo", "FiDi", "Gramercy & Union Square", "Chelsea & Flatiron"}
    def downtown(h): return h.get("borough") == "Brooklyn" or h["neighborhood"] in lower
    g1 = [h for h in TOP_HOODS if downtown(h)][:5]
    g2 = [h for h in TOP_HOODS if not downtown(h)][:4]
    def route(group, color):
        xfer = {h["neighborhood"] for h in sorted(group, key=lambda h: -h["stores"])[:2]}
        stops = "".join(
            f'<a class="stop{" xfer" if h["neighborhood"] in xfer else ""}" href="/neighborhoods/{slugify(h["neighborhood"])}/" '
            f'data-ev="chip" data-hood="{esc(h["neighborhood"])}"><span class="n">{esc(h["neighborhood"])}</span>'
            f'<span class="c">{h["stores"]} shop{"s" if h["stores"] != 1 else ""}</span></a>'
            for h in group)
        return f'<div class="route" style="--line-color:var(--{color})">{stops}</div>'
    board = "".join(
        f'<a href="/brands/{slugify(b["brand"])}/" data-ev="chip" data-brand="{esc(b["brand"])}"><span>{esc(b["brand"])}</span><span>{b["stores"]} shops</span></a>'
        for b in sorted(BRAND_PAGES, key=lambda b: -b["stores"])[:5])
    body = f"""
<h1>Every<br>menu.<br>One stop.</h1>
<p class="lede">One search across New York's licensed dispensaries. See who has it, what it costs and how far it is.</p>
<div class="bullets"><span class="mb" style="background:#00933C">T</span><span class="mb" style="background:#6CBE45">H</span><span class="mb" style="background:#1B5E3A">C</span></div>
<a class="cta" href="{APP}/?near=1" data-ev="menu"><span>Shops near me</span><span>→</span></a>
<div class="stats"><div><b>{n_shops}</b><span>licensed shops</span></div><div><b>{products_k}</b><span>items in stock</span></div><div><b>{n_hoods}</b><span>neighborhoods</span></div></div>
<div class="rule"></div>
<div class="k">Downtown &amp; Brooklyn<small>most shops</small></div>
{route(g1, "gr")}
<div class="hair"></div>
<div class="k">Uptown &amp; Queens</div>
{route(g2, "r")}
<div class="notice">
<h3>How Sensei works</h3>
<ol>
<li><b>1</b><span>Pick a neighborhood or share your location.</span></li>
<li><b>2</b><span>Compare every shop's menu in one list: price, THC, size, distance.</span></li>
<li><b>3</b><span>Order on the dispensary's own menu for pickup. We never hold your cart.</span></li>
</ol>
</div>
<div class="rule"></div>
<div class="k">Brands carried this week</div>
<div class="board">{board}</div>
<a class="cta ghost" href="{APP}/?entry=all" data-ev="menu"><span>Browse all {n_shops} shops</span><span>→</span></a>
"""
    write("/", page(title, desc, "/", [breadcrumb([("Sensei", "/")])], body, "home", None))

# ---------- index pages (the menu's Browse group) ----------
def _index(path, title, h1, lede, rows, crumb_name, exclude):
    desc = lede
    ld = [itemlist(h1, [r[0] for r in rows]), breadcrumb([("Sensei", "/"), (crumb_name, path)])]
    body_rows = "".join(
        f'<a class="row" href="{href}"><div class="l"><span class="mb s">{esc(name[:1].upper())}</span><div><div class="snm">{esc(name)}</div>'
        f'<div class="sd">{esc(sub)}</div></div></div><div class="sn"><b>{n}</b>{esc(unit)}</div></a>'
        for name, sub, n, unit, href in rows)
    body = f"""
{trail([("Sensei", "/"), (crumb_name, path)])}
<h1>{esc(h1)}</h1>
<p class="lede sm">{esc(lede)}</p>
{PRICES_CHECKED}
<h2 class="sh">{len(rows)} {esc(crumb_name.lower())}</h2><div class="shops">{body_rows}</div>
<h2 class="sh">Explore Sensei</h2>{crosslinks(**exclude)}
"""
    write(path, page(title, desc, path, ld, body, "index", None))
    return path

def _words(n):
    return "zero one two three four five six seven eight nine ten eleven twelve".split()[n] if 0 <= n <= 12 else f"{n:,}"

def build_index_neighborhoods():
    _big = max(HOOD_PAGES, key=lambda n: (n["stores"], n["in_stock"]))
    _small = min(HOOD_PAGES, key=lambda n: (n["stores"], n["in_stock"]))
    rows = [(n["neighborhood"], f"{n['borough']} · {n['stores']} shop{'s' if n['stores'] != 1 else ''}", n["in_stock"], "in stock",
             f"/neighborhoods/{slugify(n['neighborhood'])}/") for n in TOP_HOODS]
    return _index("/neighborhoods/", "NYC Dispensaries by Neighborhood | Sensei", "Neighborhoods",
                  f"Every part of the city with a licensed dispensary, from {_big['neighborhood']}'s {_words(_big['stores'])} shops "
                  f"to the {_words(_small['stores'])} in {_small['neighborhood']}. "
                  "Each page lists the shops, what they stock, and what is cheapest there right now.",
                  rows, "Neighborhoods", {"exclude_hood": "__none__"})

def build_index_brands():
    rows = [(b["brand"], f"{b['stores']} stores stock it", b["in_stock"], "in stock", f"/brands/{slugify(b['brand'])}/")
            for b in sorted(BRAND_PAGES, key=lambda b: -b["stores"])]
    _most = max(BRAND_PAGES, key=lambda b: b["stores"])
    _least = min(BRAND_PAGES, key=lambda b: b["stores"])
    return _index("/brands/", "Cannabis Brands in NYC | Sensei", "Brands",
                  f"The most widely stocked brands on New York's licensed menus, from {_most['brand'].capitalize() if _most['brand'].islower() else _most['brand']} "
                  f"at {_most['stores']} of {STATS['shops']} shops to {_least['brand'].rstrip('.')} at {_least['stores']}. "
                  "Each page shows every store carrying the brand and where it is cheapest.",
                  rows, "Brands", {"exclude_brand": "__none__"})

def build_index_categories():
    rows = [(clabel(c["category"]), f"{c['brands']} brands · {c['stores']} shops", c["in_stock"], "in stock", f"/nyc/{c['category']}/")
            for c in sorted(SITE["categories"], key=lambda c: -c["in_stock"])]
    return _index("/nyc/", "Flower, Pre-Rolls, Vapes & Edibles in NYC | Sensei", "Products",
                  "Every product type sold at New York's licensed dispensaries, with the brands that lead each one and the "
                  "neighborhoods where the selection runs deepest.",
                  rows, "Products", {"exclude_cat": "__none__"})

# ---------- terms + privacy ----------
# Written in seo/legal/*.md and rendered as plain reading pages: headings,
# paragraphs, bold and "- " lists are all the Markdown they use.
LEGAL = [("/terms/", "terms.md", "Terms"), ("/privacy/", "privacy.md", "Privacy Policy")]

def _md_inline(t):
    t = esc(t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return t.replace("hello@sensei.nyc", '<a href="mailto:hello@sensei.nyc">hello@sensei.nyc</a>')

def _md(src):
    title, updated, out, lst = "", "", [], []
    def flush():
        if lst: out.append("<ul>" + "".join(f"<li>{x}</li>" for x in lst) + "</ul>"); lst.clear()
    for block in src.strip().split("\n\n"):
        for line in block.split("\n"):
            line = line.strip()
            if line.startswith("- "): lst.append(_md_inline(line[2:])); continue
            flush()
            if line.startswith("# "): title = line[2:]
            elif line.startswith("## "): out.append(f"<h2>{_md_inline(line[3:])}</h2>")
            elif line.startswith("**Last updated"): updated = line.strip("*")
            elif line: out.append(f"<p>{_md_inline(line)}</p>")
        flush()
    return title, updated, "".join(out)

def build_legal(path, fname, crumb):
    title, updated, html = _md((ROOT / "legal" / fname).read_text())
    key = {"/terms/": "terms", "/privacy/": "privacy"}[path]
    body = f"""
<div class="doc-head"><h1>{esc(title)}</h1>
<p class="meta upd">{esc(updated)}</p></div>
<div class="doc">{html}</div>
"""
    desc = f"Sensei's {title.lower()}. Sensei is an independent guide to New York's licensed dispensaries for adults 21 and over."
    write(path, page(f"{title} | Sensei", desc, path, [breadcrumb([("Sensei", "/"), (crumb, path)])], body, "legal", None,
                     secondary=(key, dict((k, n) for k, _, n in SECONDARY_PAGES)[key])))
    return path

# The About page says what the menu's About block says, plus the counts.
def build_about():
    path = "/about/"
    body = f"""
<div class="doc-head"><h1>About Sensei</h1></div>
<div class="doc">
<p>Sensei is an independent guide to New York's licensed dispensaries. Prices and stock come from each shop's live menu, last checked {CHECKED_DATE}. We don't sell anything (<u>including your personal information</u>); you order on the dispensary's own site.</p>
<p>Right now that's {STATS["shops"]} licensed shops across {STATS["neighborhoods"]} neighborhoods.</p>
<p>21+ only · adults in New York State.</p>
<p>Questions or corrections? Email <a href="mailto:hello@sensei.nyc">hello@sensei.nyc</a>.</p>
</div>
"""
    desc = "Sensei is an independent guide to New York's licensed dispensaries for adults 21 and over."
    write(path, page("About | Sensei", desc, path, [breadcrumb([("Sensei", "/"), ("About", path)])], body, "legal", None,
                     secondary=("about", "About")))
    return path

# ---------- /start: the ad entry page ----------
# Paid ads link here instead of the home. It is the 21+ question and nothing
# else, and an ad reviewer reads its HTML as well as what's on screen, so the
# source must not name the product: build_start() refuses to write the page if
# any START_BANNED word appears anywhere in it (text, CSS, JS, meta, hrefs).
# "Yes" sets the app's own 21+ key and goes to / with the link's query string
# untouched, so the app visit keeps its utm_* / src / click id. Not in the
# sitemap and linked from nowhere. Written straight to app/public/start/.
START_PATH = "/start"
START_OUT = ROOT.parent / "app" / "public" / "start" / "index.html"
START_BANNED = ["cannabis", "thc", "cbd", "weed", "marijuana", "edible", "flower", "pre-roll", "preroll",
                "vape", "dispensar", "strain", "menu", "21+"]
START_TITLE = "Sensei — a guide to New York"
START_DESC = "Sensei is a guide to what's near you in New York. See today's deals and what's close."

def css_without(css, words):
    """The shared CSS minus comments and any rule (or @keyframes) that mentions
    one of `words`; @media blocks are filtered rule by rule."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, i = [], 0
    while True:
        j = css.find("{", i)
        if j < 0:
            break
        depth, k = 0, j
        while True:
            if css[k] == "{":
                depth += 1
            elif css[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        head, body = css[i:j].strip(), css[j + 1:k]
        if head.startswith("@media"):
            inner = css_without(body, words)
            if inner:
                out.append(f"{head}{{{inner}}}")
        elif not any(w in (head + body).lower() for w in words):
            out.append(f"{head}{{{body}}}")
        i = k + 1
    return "\n".join(out)

START_CSS = """
body{overflow:hidden}
.st{min-height:100vh;min-height:100dvh;display:flex;flex-direction:column;max-width:560px;margin:0 auto;padding:0 16px}
.st-main{flex:1;display:flex;flex-direction:column;justify-content:center;padding:36px 0 40px}
.st .bullets{margin:0;gap:10px}
.st .bullets .mb{width:44px;height:44px;font-size:24px}
.st h1{font-size:44px;line-height:1;letter-spacing:-.045em;margin:26px 0 0;text-wrap:balance}
.st-lede{margin:16px 0 0;font-size:18px;line-height:1.4;letter-spacing:-.015em;max-width:30ch}
.st-stats{display:flex;gap:22px;margin:22px 0 0}
.st-stats b{display:block;font-size:26px;letter-spacing:-.04em;line-height:1}
.st-stats span{display:block;margin-top:4px;font-size:13px;color:var(--mist)}
.st .cta{margin-top:30px;min-height:58px}
.st-small{margin:10px 0 0;font-size:13px;color:var(--mist)}
.st-foot{padding-bottom:20px}
.st-foot .rule{margin:0}
.st-legal{display:flex;align-items:center;gap:2px;margin-top:6px;font-size:13px;color:var(--mist)}
.st-legal a{display:inline-flex;align-items:center;min-height:48px;padding:0 6px;color:var(--mist)}
.st-legal a:first-child{padding-left:0}
.st-legal a:hover{color:var(--ink)}
.st-scrim{position:fixed;inset:0;z-index:40;background:rgba(11,11,11,.6)}
.st-sheet{position:fixed;left:0;right:0;bottom:0;z-index:50;background:var(--deep);border-top:2px solid var(--ink);padding:18px 16px calc(18px + env(safe-area-inset-bottom,0px))}
.st-sheet-in{max-width:528px;margin:0 auto}
.st-sheet h2{margin:0;font-size:26px;font-weight:700;letter-spacing:-.03em;line-height:1.1}
.st-sheet p{margin:6px 0 0;font-size:14px;line-height:1.35;color:var(--mist)}
.st-sheet .cta{margin-top:16px}
.st-no{display:inline-flex;align-items:center;min-height:48px;margin-top:4px}
.st .cta:focus-visible,.st a:focus-visible,.st-sheet .cta:focus-visible,.st-sheet a:focus-visible{outline:none}
[data-keys] .st .cta:focus-visible,[data-keys] .st a:focus-visible,[data-keys] .st-sheet .cta:focus-visible,[data-keys] .st-sheet a:focus-visible{outline:2px solid var(--ink);outline-offset:3px}
@media (max-width:370px){.st h1{font-size:38px}}
"""

# Runs first: a visitor who already said yes goes straight to the app (the
# page and its analytics see SENSEI_SKIP and stay quiet).
# Where a yes leads: the deals page, so the first thing a paid visitor sees
# is products with prices (the finder asked 4-5 questions first and nobody
# from the ads got through it). The ad's tags ride along for the app's own
# analytics.
START_NEXT_JS = "function next(){return '/deals'+location.search}"

# Runs first: a visitor who already said yes goes straight to the deals
# (the page and its analytics see SENSEI_SKIP and stay quiet).
START_SKIP_JS = ("<script>try{if(localStorage.getItem('sensei_age_ok')==='true'){window.SENSEI_SKIP=1;"
                 + START_NEXT_JS + ";location.replace(next())}}catch(e){}</script>")

# The pitch shows first. The one button asks the 21+ question in a bottom
# sheet (as the app's home does); yes goes to the deals page.
START_JS = """<script>(function(){if(window.SENSEI_SKIP)return;
""" + START_NEXT_JS + """
var go=document.getElementById('st-go'),sh=document.getElementById('st-sheet'),sc=document.getElementById('st-scrim'),
y=document.getElementById('st-yes'),n=document.getElementById('st-no'),main=document.querySelector('.st');
function send(name,p){try{var o={variant:'start'};for(var k in p)o[k]=p[k];return window.senseiEv?window.senseiEv(name,o):null}catch(e){return null}}
function open(){if(!sh.hidden)return;send('start_cta');send('age_gate_shown');sh.hidden=false;sc.hidden=false;
if(main)main.setAttribute('aria-hidden','true');try{y.focus({preventScroll:true})}catch(e){y.focus()}}
var done=false;
function close(how){sh.hidden=true;sc.hidden=true;if(main)main.removeAttribute('aria-hidden');send('age_gate_dismissed',{how:how});try{go.focus({preventScroll:true})}catch(e){}}
function left(){if(done||sh.hidden)return;done=true;send('age_gate_dismissed',{how:'left'})}
addEventListener('pagehide',left);document.addEventListener('visibilitychange',function(){if(document.visibilityState==='hidden')left()});
document.addEventListener('click',function(e){var el=e.target&&e.target.closest?e.target.closest('[data-tap]'):null;send('cta_tap',{target:el?el.getAttribute('data-tap'):'page'})},true);
go.addEventListener('click',open);sc.addEventListener('click',function(){close('outside')});
y.addEventListener('click',function(){done=true;try{localStorage.setItem('sensei_age_ok','true')}catch(e){}
var gone=false;function g(){if(gone)return;gone=true;location.assign(next())}
var w=send('age_gate_yes');if(w&&w.then)w.then(g,g);setTimeout(g,300)});
n.addEventListener('click',function(e){e.preventDefault();done=true;send('age_gate_no');setTimeout(function(){location.assign('https://www.google.com')},250)});
document.addEventListener('keydown',function(e){document.documentElement.setAttribute('data-keys','');
if(sh.hidden)return;if(e.key==='Escape'){close('escape');return}
if(e.key!=='Tab')return;var a=document.activeElement;
if(!e.shiftKey&&a===n){e.preventDefault();y.focus()}else if(e.shiftKey&&a===y){e.preventDefault();n.focus()}});
})();</script>"""

def build_start():
    START_STATS = (STATS['shops'], STATS['neighborhoods'], f"{STATS['in_stock'] // 1000}k+")
    url = SITE_URL + START_PATH
    og = f"{SITE_URL}/start/og.png"
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
{START_SKIP_JS}
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{esc(START_TITLE)}</title>
<meta name="description" content="{esc(START_DESC)}">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:title" content="{esc(START_TITLE)}">
<meta property="og:description" content="{esc(START_DESC)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{og}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{og}">
<meta name="theme-color" content="#0B0B0B">
<meta name="color-scheme" content="dark">
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;700&display=swap" rel="stylesheet">
<style>{css_without(CSS, START_BANNED)}{START_CSS}</style></head><body>
<div class="st">
<header class="top" data-tap="wordmark"><span class="wm">Sensei</span></header>
<main class="st-main">
<div class="bullets" aria-hidden="true" data-tap="bullets"><span class="mb" style="background:#00933C">N</span><span class="mb" style="background:#6CBE45">Y</span><span class="mb" style="background:#1B5E3A">C</span></div>
<h1 data-tap="headline">Every licensed shop in New York. One search.</h1>
<p class="st-lede" data-tap="lede">See what's in stock near you, what it costs and how far it is, before you go.</p>
<div class="st-stats" data-tap="stats"><div><b>{START_STATS[0]}</b><span>licensed shops</span></div><div><b>{START_STATS[1]}</b><span>neighborhoods</span></div><div><b>{START_STATS[2]}</b><span>items in stock</span></div></div>
<button class="cta" id="st-go" type="button" data-tap="see_deals"><span>See today&#39;s deals</span><span aria-hidden="true">→</span></button>
<p class="st-small" data-tap="small_print">For adults 21 and over. Free, no sign-up.</p>
</main>
<footer class="st-foot"><div class="rule"></div>
<nav class="st-legal" aria-label="Legal"><a href="/terms/" data-tap="terms">Terms</a><span aria-hidden="true">·</span><a href="/privacy/" data-tap="privacy">Privacy</a></nav></footer>
</div>
<div class="st-scrim" id="st-scrim" data-tap="outside_sheet" hidden></div>
<div class="st-sheet" id="st-sheet" data-tap="sheet" role="dialog" aria-modal="true" aria-labelledby="st-q" hidden><div class="st-sheet-in">
<h2 id="st-q">Are you 21 or older?</h2>
<p>Sensei is for adults 21 and over in New York State.</p>
<button class="cta" id="st-yes" type="button" data-tap="yes_21"><span>Yes, I'm 21 or older</span><span aria-hidden="true">→</span></button>
<a class="ghost st-no" id="st-no" href="https://www.google.com" data-tap="under_21">I'm under 21</a>
</div></div>
{analytics_js("start", None, lean=True)}{START_JS}</body></html>
"""
    low = html.lower()
    found = [w for w in START_BANNED if w in low]
    if found:
        raise SystemExit(f"/start: banned word(s) in the page source: {', '.join(found)}")
    START_OUT.parent.mkdir(parents=True, exist_ok=True)
    START_OUT.write_text(html)
    return START_PATH

# ---------- truthful sitemap dates ----------
# A page's <lastmod> moves only when what Google reads on it changes: its
# title, description and <main> content. Design-only rebuilds (CSS, menu,
# footer) keep the old date. State lives in seo/data/lastmod.json.
# The "Prices checked" date is part of <main> on every page that shows prices,
# so a new scrape date moves those pages' <lastmod> even if nothing else did.
# seo/data/changed.json lists the URLs whose entry differs from the last
# commit's lastmod.json, i.e. what changed since the pages that are live;
# seo/indexnow.py sends them to IndexNow after the deploy. Measuring against
# the commit (not the previous build) means rebuilding twice before a push
# loses nothing, and a rebuild after a push lists only what is new.
LASTMOD_FILE = ROOT / "data" / "lastmod.json"
CHANGED_FILE = ROOT / "data" / "changed.json"

def page_fingerprint(path, home_block):
    import hashlib
    if path == "/":
        text = home_block  # "/" is the app; Google reads the static block in app/index.html
    else:
        html = (DIST / path.strip("/") / "index.html").read_text()
        title = re.search(r"<title>(.*?)</title>", html, re.S)
        desc = re.search(r'<meta name="description" content="([^"]*)"', html)
        main = re.search(r"<main>(.*?)</main>", html, re.S)
        text = "\n".join(m.group(1) if m else "" for m in (title, desc, main))
    return hashlib.sha256(text.encode()).hexdigest()[:16]

def _committed_lastmod():
    import subprocess
    try:
        r = subprocess.run(["git", "show", "HEAD:seo/data/lastmod.json"], cwd=ROOT.parent,
                           capture_output=True, text=True, timeout=20)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except Exception:
        return None

def update_lastmod(paths, home_block):
    import datetime
    prev = json.loads(LASTMOD_FILE.read_text()) if LASTMOD_FILE.exists() else {}
    # First run: date every page by the snapshot it was built from.
    today = datetime.date.today().isoformat() if prev else SITE["generatedAt"]
    out, moved = {}, []
    for p in paths:
        h = page_fingerprint(p, home_block)
        old = prev.get(p)
        if old and old["hash"] == h:
            out[p] = old
        else:
            out[p] = {"hash": h, "date": today}
            moved.append(p)
    changed = len(moved)
    base = _committed_lastmod()
    if base is None:  # no git here: fall back to what this build moved
        urls = [SITE_URL + p for p in moved]
    else:
        urls = [SITE_URL + p for p in paths if base.get(p) != out[p]]
    CHANGED_FILE.write_text(json.dumps({"date": today, "urls": sorted(urls)}, indent=1) + "\n")
    # Keep entries for pages no longer built, so a page that returns keeps history.
    for p, v in prev.items():
        out.setdefault(p, v)
    LASTMOD_FILE.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    return out, changed

def build_sitemap(paths, lastmod):
    urls = "".join(f"<url><loc>{SITE_URL}{p}</loc><lastmod>{lastmod[p]['date']}</lastmod></url>" for p in paths)
    (DIST / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n')
    (DIST / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n")

# ---------- permanent URLs: every published page, forever ----------
# seo/data/published.json lists every URL the site has ever served. A URL in
# it that this build no longer produces gets a 301: a renamed shop to its new
# URL, a closed shop to its neighborhood, anything else to its hub. The
# redirects are written into app/vercel.json (Vercel's Root Directory is app/).
PUBLISHED_FILE = ROOT / "data" / "published.json"
VERCEL_FILE = ROOT.parent / "app" / "vercel.json"

def redirect_target(info):
    t = info.get("type")
    if t == "dispensary":
        if info.get("store") in STORE_SLUGS:
            return disp_path(info["store"])
        h = info.get("hood")
        return f"/neighborhoods/{h}/" if h in HOOD_SLUGS else "/neighborhoods/"
    return {"neighborhood": "/neighborhoods/", "borough": "/neighborhoods/", "brand": "/brands/", "category": "/nyc/",
            "deals": "/deals", "product": "/products/" if PRODUCT_PAGES else "/"}.get(t, "/")

def update_published(meta):
    prev = json.loads(PUBLISHED_FILE.read_text()) if PUBLISHED_FILE.exists() else {}
    built = set(meta)
    redirects = []
    for p, info in sorted(prev.items()):
        if p in built:
            continue
        dest = redirect_target(info)
        if dest == p or (dest not in built and dest not in ("/", "/neighborhoods/", "/brands/", "/nyc/", "/deals")):
            raise SystemExit(f"redirect for {p} points at {dest}, which this build does not produce")
        redirects.append((p, dest))
    allp = dict(prev)
    allp.update(meta)
    PUBLISHED_FILE.write_text(json.dumps(allp, indent=1, sort_keys=True) + "\n")
    cfg = json.loads(VERCEL_FILE.read_text())
    rules = []
    for src_path, dest in redirects:
        for s in (src_path, src_path.rstrip("/")):
            rules.append({"source": s, "destination": dest, "statusCode": 301})
    if rules:
        cfg["redirects"] = rules
    else:
        cfg.pop("redirects", None)
    VERCEL_FILE.write_text(json.dumps(cfg, indent=2) + "\n")
    return redirects

# ---------- the app home's crawlable block ----------
# "/" is the React app, whose HTML is otherwise an empty shell. This block is
# written into app/index.html between markers, inside <div id="root">: Google
# reads plain text and links, and React replaces it the moment the app loads.
APP_INDEX = ROOT.parent / "app" / "index.html"
HOME_START, HOME_END = "<!-- seo:home:start -->", "<!-- seo:home:end -->"

def home_block():
    # The numbers say what is covered; the lists link only pages that exist.
    n_shops = STATS["shops"]; n_hoods = STATS["neighborhoods"]
    hoods = "".join(
        f'<li><a href="/neighborhoods/{slugify(h["neighborhood"])}/">{esc(h["neighborhood"])}</a> '
        f'<span>{h["stores"]} shop{"s" if h["stores"] != 1 else ""}</span></li>'
        for h in sorted(HOOD_PAGES, key=lambda h: h["neighborhood"]))
    hood_note = ("" if len(HOOD_PAGES) == n_hoods else
                 f" Neighborhood guides so far: {len(HOOD_PAGES)} of the {n_hoods}.")
    cats = "".join(f'<li><a href="/nyc/{c["category"]}/">{esc(clabel(c["category"]))}</a></li>'
                   for c in sorted(SITE["categories"], key=lambda c: -c["in_stock"]))
    brands = "".join(f'<li><a href="/brands/{slugify(b["brand"])}/">{esc(b["brand"])}</a></li>'
                     for b in sorted(BRAND_PAGES, key=lambda b: -b["stores"]))
    boros = "".join(f'<li><a href="{borough_path(b["borough"])}">Dispensaries in {esc(b["borough"])}</a> <span>{b["shops"]} shops</span></li>'
                    for b in BOROUGH_PAGES)
    extra_browse = ((f'<li><a href="/dispensaries/">All {len(PAGE_DISPS)} dispensaries, A to Z</a></li>' if may_build("/dispensaries/") else "")
                    + ('<li><a href="/products/">Where to buy popular products</a></li>' if PRODUCT_PAGES and may_build("/products/") else ""))
    deals = "".join(f'<li><a href="{deal_path(g["key"])}">{esc(deal_h1(g))}</a></li>' for g in DEAL_PAGES)
    return (f'<div class="seo-home">\n'
            f'<h1>Every menu. One stop.</h1>\n'
            f"<p>One search across New York's licensed dispensaries. See who has it, what it costs and how far it is. "
            f'{n_shops} licensed shops across {n_hoods} neighborhoods in Manhattan, Brooklyn and Queens.{hood_note}</p>\n'
            f'<h2>Browse</h2><ul>{extra_browse}<li><a href="/neighborhoods/">Dispensaries by neighborhood</a></li>'
            f'<li><a href="/brands/">Cannabis brands in NYC</a></li><li><a href="/nyc/">Flower, pre-rolls, vapes and edibles</a></li></ul>\n'
            + (f'<h2>Boroughs</h2><ul>{boros}</ul>\n' if boros else '') +
            f'<h2>Neighborhoods</h2><ul>{hoods}</ul>\n'
            f'<h2>Products</h2><ul>{cats}</ul>\n'
            f'<h2>Brands</h2><ul>{brands}</ul>\n'
            + (f'<h2>Deals</h2><ul>{deals}</ul>\n' if deals else '') +
            f'</div>')

def write_home_block(block):
    html = APP_INDEX.read_text()
    a, b = html.find(HOME_START), html.find(HOME_END)
    if a < 0 or b < 0:
        raise SystemExit("app/index.html is missing the seo:home markers")
    APP_INDEX.write_text(html[:a + len(HOME_START)] + "\n" + block + "\n" + html[b:])

if __name__ == "__main__":
    import shutil
    if DIST.exists(): shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    paths = ["/"]
    for d in PAGE_DISPS: paths.append(build_dispensary(d))
    for n in HOOD_PAGES: paths.append(build_neighborhood(n))
    for b in BRAND_PAGES: paths.append(build_brand(b))
    for c in SITE["categories"]: paths.append(build_category(c))
    paths.append(build_index_neighborhoods())
    paths.append(build_index_brands())
    paths.append(build_index_categories())
    for g in DEAL_PAGES: paths.append(build_deal_page(g))
    for b in BOROUGH_PAGES: paths.append(build_borough(b))
    for p in PRODUCT_PAGES: paths.append(build_product(p))
    if PRODUCT_PAGES and may_build("/products/"): paths.append(build_index_products())
    if may_build("/dispensaries/"): paths.append(build_index_dispensaries())
    build_home(paths)
    for lp, lf, lc in LEGAL: paths.append(build_legal(lp, lf, lc))
    paths.append(build_about())
    build_start()  # app/public/start/ — not a sitemap page
    # Every built page with what a redirect needs if it ever disappears.
    meta = {"/": {"type": "home"}}
    for d in PAGE_DISPS:
        meta[disp_path(d["slug"])] = {"type": "dispensary", "store": d["slug"], "hood": slugify(d.get("neighborhood") or "")}
    for n in HOOD_PAGES: meta[f"/neighborhoods/{slugify(n['neighborhood'])}/"] = {"type": "neighborhood"}
    for b in BRAND_PAGES: meta[f"/brands/{slugify(b['brand'])}/"] = {"type": "brand"}
    for c in SITE["categories"]: meta[f"/nyc/{c['category']}/"] = {"type": "category"}
    for p in ("/neighborhoods/", "/brands/", "/nyc/"): meta[p] = {"type": "hub"}
    for g in DEAL_PAGES: meta[deal_path(g["key"])] = {"type": "deals"}
    for b in BOROUGH_PAGES: meta[borough_path(b["borough"])] = {"type": "borough"}
    for p in PRODUCT_PAGES: meta[product_path(p)] = {"type": "product"}
    for p in ("/products/", "/dispensaries/"):
        if p in paths: meta[p] = {"type": "hub"}
    for lp, _, _ in LEGAL: meta[lp] = {"type": "legal"}
    meta["/about/"] = {"type": "legal"}
    assert set(meta) == set(paths), sorted(set(meta) ^ set(paths))
    redirects = update_published(meta)
    block = home_block()
    write_home_block(block)
    lastmod, changed = update_lastmod(paths, block)
    # The app's fallback for its headline numbers until the live count answers.
    (ROOT.parent / "app" / "src" / "lib" / "snapshotStats.json").write_text(
        json.dumps({**STATS, "as_of": SITE.get("generatedAt"), "prices_checked": CHECKED_ISO,
                    "last_scrape": SITE.get("last_scrape")}, indent=1) + "\n")
    build_sitemap(paths, lastmod)
    # Hard guard: no page may ship with placeholder text or unrendered braces.
    bad = []
    for f in DIST.rglob("index.html"):
        t = f.read_text()
        body = t.split("<main", 1)[-1].split("</main>", 1)[0]
        if "{prose}" in t or "{{" in body or "}}" in body or "lorem ipsum" in t.lower():
            bad.append(str(f.relative_to(DIST)))
    if bad:
        raise SystemExit("placeholder text found in: " + ", ".join(bad))
    # Every page has exactly one <h1> and no age gate; every page that shows
    # prices says when they were checked, inside <main>.
    for f in DIST.rglob("index.html"):
        t = f.read_text(); rel = str(f.relative_to(DIST))
        h1s = len(re.findall(r"<h1[\s>]", t))
        if h1s != 1:
            bad.append(f"{rel}: {h1s} <h1>")
        # ("21 or older" alone is not the test: shop FAQs and the Terms say it.)
        if any(x in t for x in ('id="ag"', 'id="agy"', "sensei_age_ok", "ag-ok", "I'm under 21")):
            bad.append(f"{rel}: age gate")
        if rel.split("/")[0] in ("dispensaries", "neighborhoods", "brands", "nyc", "deals", "products"):
            main = t.split("<main>", 1)[-1].split("</main>", 1)[0]
            if PRICES_CHECKED not in main or f'"dateModified": "{CHECKED_ISO}"' not in t:
                bad.append(f"{rel}: no price date")
    if bad:
        raise SystemExit("page checks failed: " + "; ".join(bad))
    print(f"Built {len(paths)} pages → {DIST}")
    print(f"  sitemap dates changed on {changed} page(s) · {len(redirects)} redirect(s) in app/vercel.json")
    print(f"  {len(PAGE_DISPS)} of {len(SITE['dispensaries'])} live shops have pages "
          f"(no copy yet: {', '.join(sorted(STORE_NO_PAGE)) or 'none'})")
    print(f"  /start → {START_OUT.relative_to(ROOT.parent)} (word check passed)")
    print(f"  {len(PAGE_DISPS)} dispensaries · {len(HOOD_PAGES)} neighborhoods · "
          f"{len(SITE['brands'])} brands · {len(SITE['categories'])} categories · home · sitemap · robots")
