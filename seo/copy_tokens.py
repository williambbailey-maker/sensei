#!/usr/bin/env python3
"""Numbers in the editorial copy come from the data, never from the writer.

Copy in seo/data/copy/*.json writes counts and prices as tokens that build.py
fills from the page's own record in seo/data/site.json on every rebuild:

    "about {in_stock|about} products from {brands} brands, from {min_price}"
    -> "about 2,000 products from 245 brands, from $4"

Token syntax: {name} or {name|filter}. Dotted names reach into maps:
{cat.flower}, {shop.qube-manhattan}, {hood.Midtown}.

Rankings are text tokens, never hand-written names, because who leads changes
between refreshes: on a shop page {top_brands} ("Ayrloom (25), Florist Farms
(20) and Jaunty (19)"), {top_brand}, {top_brand_n} and {more_brands} (the
next three by name); on brand and product-type pages {top_shops}, {top_shop},
{low_shop}, {top_hoods}. A shop's sections and standing are text tokens too:
{cats_ranked} ("pre-rolls (181), edibles (159), flower (117) and vapes (99)"),
{top_cat}, {top_cat_n}, {second_cat}, {second_cat_n}, {small_cats},
{hood_place} and {city_place} ("the largest", "the second-largest", "the
smallest"). A token for a named brand or shop that has dropped out of the
page's data stops the build. A category count is different: {cat.<category>}
is 0 when the page has nothing in stock in a category the site knows, so a
shop selling out of one section does not stop the build (a misspelled
category still does). Copy that names a count should read well at zero, or
use {cats_ranked}, which lists only what is in stock.

Filters
    (none)  1,999 · prices as $4 or $4.50
    about   rounded for prose: under 10 exact, under 100 to the nearest 5,
            under 1,000 to the nearest 10, else to the nearest 50
            (prices round to the dollar)
    word    one..twelve spelled out, larger numbers as digits
    cap     text tokens only: first letter capitalised, to start a sentence

The guard (violations) rejects hand-typed data numbers left in copy: any $
price, any percentage, and any number or number word (two..twelve) followed
within two words by a count noun (products, brands, shops, listings, ...).
Addresses, ages, doses, ratios and brand names are not data counts and pass.

CLI
    python3 seo/copy_tokens.py vars <dispensary|neighborhood|brand|category> <key>
    python3 seo/copy_tokens.py check            # every copy file
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = json.loads((ROOT / "data" / "site.json").read_text())


def slugify(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (s or "").lower())).strip("-") or "x"


PRICE_VARS = {"min_price", "avg_price", "shop_min", "low_shop_min"}


def shop_name(n):
    """A menu's store name as people say it: the platform's account suffixes
    dropped ("Green Rise - Retail" -> "Green Rise", "Purple Buds, Inc -
    Recreational" -> "Purple Buds") and "Name | Place" read as "Name (Place)"."""
    n = (n or "").strip()
    prev = None
    while prev != n:
        prev = n
        n = re.sub(r"\s*-\s*New York,?\s*NY$", "", n)
        n = re.sub(r"\s*-\s*(?:Retail|Dispensary|Recreational)$", "", n, flags=re.I)
        n = re.sub(r",?\s+(?:LLC|Inc\.?)$", "", n)
    m = re.match(r"^(.*?)\s+\|\s+(.+)$", n)
    return f"{m.group(1)} ({m.group(2)})" if m else n


def brand_name(b):
    """A menu's brand string as prose: "ayrloom" -> "Ayrloom", "dompen™" ->
    "Dompen", "Dank By Definition." -> "Dank By Definition"."""
    b = (b or "").replace("™", "").strip()
    if b.endswith(".") and not b.endswith("Co."):
        b = b[:-1]
    return b[0].upper() + b[1:] if b.islower() else b


CAT_NOUN = {"flower": "flower", "pre-rolls": "pre-rolls", "vaporizers": "vapes", "edibles": "edibles",
            "concentrates": "concentrates", "tinctures": "tinctures", "topicals": "topicals"}
_ORD = ["", "", "second-", "third-", "fourth-", "fifth-", "sixth-", "seventh-", "eighth-", "ninth-", "tenth-"]


def _place(rank, of):
    """'the largest', 'the second-largest', ..., 'the 14th-largest', 'the smallest'."""
    if rank == of and of > 1:
        return "the smallest"
    if rank < len(_ORD):
        return f"the {_ORD[rank]}largest"
    suf = "th" if 10 <= rank % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(rank % 10, "th")
    return f"the {rank}{suf}-largest"


def _names(names):
    """'A, B and C' from a list of names."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _series(items):
    """'A (12), B (9) and C (7)' from (label, n) pairs."""
    parts = [f"{a} ({n:,})" for a, n in items]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _cat_counts(v, r):
    """{cat.<category>} for every category the site knows: this record's
    in-stock count, or 0 when it has none (the snapshot leaves empty
    categories out of a record's `categories`)."""
    for c in SITE["categories"]:
        v[f"cat.{c['category']}"] = 0
    for c, n in (r.get("categories") or {}).items():
        v[f"cat.{c}"] = n


def _rec(kind, key):
    if kind == "dispensary":
        return next((d for d in SITE["dispensaries"] if d["slug"] == key), None)
    if kind == "neighborhood":
        return next((n for n in SITE["neighborhoods"] if slugify(n["neighborhood"]) == key), None)
    if kind == "brand":
        return next((b for b in SITE["brands"] if slugify(b["brand"]) == key), None)
    if kind == "category":
        return next((c for c in SITE["categories"] if c["category"] == key), None)
    raise ValueError(kind)


def page_vars(kind, key):
    """Every token a page of this kind may use, with its current value."""
    r = _rec(kind, key)
    if r is None:
        return None
    # City-wide figures from the database's site_stats() (live shops only).
    st = SITE.get("stats") or {}
    v = {"city.shops": st.get("shops", len(SITE["dispensaries"])),
         "city.hoods": st.get("neighborhoods", len(SITE["neighborhoods"])),
         "city.in_stock": st.get("in_stock", sum(c["in_stock"] for c in SITE["categories"]))}
    for c in SITE["categories"]:
        v[f"city.cat.{c['category']}"] = c["in_stock"]
        v[f"city.cat_min.{c['category']}"] = c["min_price"]
    if kind == "dispensary":
        v.update(in_stock=r["in_stock"], brands=r["brands"], min_price=r["min_price"])
        _cat_counts(v, r)
        for b in r.get("top_brands") or []:
            v[f"brand.{b['brand']}"] = b["n"]
        # The shop's biggest brands, written from data: which brands lead a
        # menu changes from one refresh to the next, so copy must not name
        # them by hand. top_brands is the first three with counts, more_brands
        # the next ones by name (absent when the shop lists three or fewer).
        tb = r.get("top_brands") or []
        if tb:
            v["top_brands"] = _series([(brand_name(b["brand"]), b["n"]) for b in tb[:3]])
            v["top_brand"], v["top_brand_n"] = brand_name(tb[0]["brand"]), tb[0]["n"]
        if len(tb) > 3:
            v["more_brands"] = _names([brand_name(b["brand"]) for b in tb[3:6]])
        # The sections of the menu by size, written from data for the same
        # reason: cats_ranked is the four biggest with counts, top_cat and
        # second_cat the leaders by name, small_cats whatever is left.
        cs = sorted((r.get("categories") or {}).items(), key=lambda x: (-x[1], x[0]))
        if cs:
            v["cats_ranked"] = _series([(CAT_NOUN[c], n) for c, n in cs[:4]])
            v["top_cat"], v["top_cat_n"] = CAT_NOUN[cs[0][0]], cs[0][1]
        if len(cs) > 1:
            v["second_cat"], v["second_cat_n"] = CAT_NOUN[cs[1][0]], cs[1][1]
        if len(cs) > 4:
            v["small_cats"] = _names([CAT_NOUN[c] for c, _ in cs[4:]])
        hood = [d for d in SITE["dispensaries"] if d.get("neighborhood") == r.get("neighborhood")]
        v["hood_shops"] = len(hood)
        v["hood_rank"] = sorted(hood, key=lambda d: -d["in_stock"]).index(r) + 1
        v["city_rank"] = sorted(SITE["dispensaries"], key=lambda d: -d["in_stock"]).index(r) + 1
        # Where the menu stands by size: "the largest", "the second-largest",
        # "the smallest". hood_place needs at least two shops to compare.
        if len(hood) > 1:
            v["hood_place"] = _place(v["hood_rank"], len(hood))
        v["city_place"] = _place(v["city_rank"], len(SITE["dispensaries"]))
    elif kind == "neighborhood":
        v.update(shops=r["stores"], in_stock=r["in_stock"], categories=len(r.get("categories") or {}))
        _cat_counts(v, r)
        for s in r.get("stores_list") or []:
            v[f"shop.{s['slug']}"] = s["in_stock"]
        prices = [p["price_min"] for p in (r.get("featured") or []) if p.get("price_min")]
        if prices:
            v["min_price"] = min(prices)
    elif kind == "brand":
        v.update(shops=r["stores"], in_stock=r["in_stock"], min_price=r["min_price"], avg_price=r["avg_price"])
        _cat_counts(v, r)
        for s in r.get("stores_list") or []:
            v[f"shop.{s['slug']}"] = s["n"]
            if s.get("min_price") is not None:
                v[f"shop_min.{s['slug']}"] = s["min_price"]
        # Who carries the most, and the cheapest of those: written from data so
        # the copy never names a shop that has since slipped down the list.
        sl = r.get("stores_list") or []
        if sl:
            v["top_shops"] = _series([(shop_name(x["name"]), x["n"]) for x in sl[:3]])
            v["top_shop"], v["top_shop_n"] = shop_name(sl[0]["name"]), sl[0]["n"]
            priced = [x for x in sl if x.get("min_price") is not None]
            if priced:
                low = min(priced, key=lambda x: (x["min_price"], -x["n"]))
                v["low_shop"], v["low_shop_min"] = shop_name(low["name"]), low["min_price"]
    elif kind == "category":
        v.update(in_stock=r["in_stock"], shops=r["stores"], brands=r["brands"], min_price=r["min_price"])
        for b in r.get("top_brands") or []:
            v[f"brand.{b['brand']}"] = b["n"]
        for h in r.get("neighborhoods") or []:
            v[f"hood.{h['neighborhood']}"] = h["n"]
        tb = r.get("top_brands") or []
        if tb:
            v["top_brands"] = _series([(b["brand"].rstrip("."), b["n"]) for b in tb[:5]])
        cs = sorted((d for d in SITE["dispensaries"] if (d.get("categories") or {}).get(key)),
                    key=lambda d: (-d["categories"][key], d["slug"]))
        if cs:
            v["top_shops"] = _series([(shop_name(d["name"]), d["categories"][key]) for d in cs[:3]])
            v["top_shop"], v["top_shop_n"] = shop_name(cs[0]["name"]), cs[0]["categories"][key]
        hs = r.get("neighborhoods") or []
        if hs:
            v["top_hoods"] = _series([(h["neighborhood"], h["n"]) for h in hs[:3]])
    return v


WORDS = "zero one two three four five six seven eight nine ten eleven twelve".split()


def _is_price(name):
    return name.split(".")[0] in PRICE_VARS or name.startswith("city.cat_min.")


def _fmt(name, x, flt):
    price = _is_price(name)
    if flt == "about":
        if price:
            x = round(x)
        elif x >= 1000:
            x = int(round(x / 50.0) * 50)
        elif x >= 100:
            x = int(round(x / 10.0) * 10)
        elif x >= 10:
            x = int(round(x / 5.0) * 5)
    if flt == "word" and not price and float(x).is_integer() and 0 <= x <= 12:
        return WORDS[int(x)]
    if price:
        x = round(float(x), 2)
        return f"${int(x)}" if x == int(x) else f"${x:.2f}"
    return f"{int(round(x)):,}"


TOKEN_RE = re.compile(r"\{([a-z_]+(?:\.[^{}|]+)?)(?:\|([a-z]+))?\}")


def render(text, v, where=""):
    def sub(m):
        name, flt = m.group(1), m.group(2)
        if name not in v:
            raise SystemExit(f"unknown copy token {{{name}}} in {where}")
        if flt not in (None, "about", "word", "cap"):
            raise SystemExit(f"unknown filter |{flt} in {where}")
        if isinstance(v[name], str):
            if flt not in (None, "cap"):
                raise SystemExit(f"filter |{flt} on text token {{{name}}} in {where}")
            return v[name][0].upper() + v[name][1:] if flt == "cap" else v[name]
        if flt == "cap":
            raise SystemExit(f"filter |cap on number token {{{name}}} in {where}")
        return _fmt(name, v[name], flt)
    out = TOKEN_RE.sub(sub, text)
    # Numbers change, so "a" vs "an" can't be written by hand: "an 81-item",
    # "an 8", "an 11", "an 18,000" (spoken with a vowel sound).
    out = re.sub(r"\b([Aa]) (?=(?:8[\d,]*|11|18|11,\d{3}|18,\d{3})\b)",
                 lambda m: ("An" if m.group(1) == "A" else "an") + " ", out)
    # A name ending in "Co." at the end of a sentence must not print "Co..".
    out = re.sub(r"(?<!\.)\.\.(?!\.)", ".", out)
    if re.search(r"\{[^{}]*\}", out):
        raise SystemExit(f"malformed token left in {where}: {out[:120]}")
    return out


COUNT_NOUNS = (r"products?|items?|brands?|listings?|options?|skus?|shops?|stores?|dispensar(?:y|ies)|"
               r"menus?|lines?|strains?|categories|edibles?|vapes?|vaporizers?|carts?|cartridges?|pre-?rolls?|"
               r"flowers?|concentrates?|tinctures?|topicals?|gummies|eighths?|beverages?|drinks?|neighborhoods?|"
               r"locations?|choices|selections?|varieties|kinds|types|offerings?|picks?|jars?|pens?|packs?")
NUM_WORDS = r"two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
_GUARD = [
    re.compile(r"\$\s?\d"),
    re.compile(r"\b\d+(?:\.\d+)?\s?%"),
    re.compile(rf"(?<![\w.:/-])\d[\d,]*(?:\.\d+)?(?:-item|-strong|-shop)?\s+(?:[\w-]+\s+){{0,2}}?(?:{COUNT_NOUNS})\b", re.I),
    re.compile(rf"\b(?:{NUM_WORDS})\s+(?:[\w-]+\s+){{0,1}}?(?:shops?|stores?|dispensar(?:y|ies)|brands?|locations?)\b", re.I),
]
# Not data counts: doses, sizes, ratios, ages and addresses.
_OK = re.compile(r"\b\d+(?:\.\d+)?\s?(?:mg|g|oz|ml|fl\.? oz)\b|\b\d+:\d+\b|\b21\+?|\b\d+(?:st|nd|rd|th)\b", re.I)


def violations(text):
    """Hand-typed data numbers left in raw copy (tokens are ignored)."""
    raw = TOKEN_RE.sub("TOKEN", text)
    raw = _OK.sub("OK", raw)
    hits = []
    for g in _GUARD:
        hits += [m.group(0) for m in g.finditer(raw)]
    return hits


def _strings(c):
    for i, p in enumerate(c.get("intro") or []):
        yield f"intro[{i}]", p
    for i, k in enumerate(c.get("know") or []):
        yield f"know[{i}]", k
    for i, q in enumerate(c.get("faq") or []):
        yield f"faq[{i}].q", q.get("q", "")
        yield f"faq[{i}].a", q.get("a", "")


KIND_OF_FILE = {"dispensaries": "dispensary", "neighborhoods": "neighborhood", "brands": "brand", "categories": "category"}


def check_files(paths):
    bad = 0
    for path in paths:
        kind = KIND_OF_FILE[Path(path).stem.split("-")[0]]
        data = json.loads(Path(path).read_text())
        for key, c in data.items():
            if key.startswith("_"):
                continue
            v = page_vars(kind, key)
            for where, s in _strings(c):
                loc = f"{Path(path).name} {key} {where}"
                hits = violations(s)
                if hits:
                    bad += 1
                    print(f"NUMBER  {loc}: {hits}")
                if v is not None:
                    try:
                        render(s, v, loc)
                    except SystemExit as e:
                        bad += 1
                        print(f"TOKEN   {e}")
    return bad


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "vars":
        v = page_vars(sys.argv[2], sys.argv[3])
        if v is None:
            raise SystemExit("no such page")
        for k, x in sorted(v.items()):
            if isinstance(x, str):
                print(f"{{{k}}} = {x}")
            else:
                print(f"{{{k}}} = {_fmt(k, x, None)}   |about = {_fmt(k, x, 'about')}")
    elif len(sys.argv) >= 2 and sys.argv[1] == "check":
        files = sys.argv[2:] or sorted(str(p) for p in (ROOT / "data" / "copy").glob("*.json"))
        n = check_files(files)
        print(f"{n} problem(s)" if n else "copy clean: no hand-typed data numbers, all tokens resolve")
        sys.exit(1 if n else 0)
    else:
        print(__doc__)
