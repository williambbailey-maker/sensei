#!/usr/bin/env python3
"""
The refresh report: one email per inventory refresh, to hello@sensei.nyc.

Sent by the publish workflow (.github/workflows/refresh-publish.yml, through
seo/refresh_publish.py) after the new pages are confirmed live, and also when
a guard stops the publish. Every number comes from a query or from the two
site.json snapshots (the previous build's and this one's). A section that
cannot be computed says so, and the email still goes out.

  python3 reports/refresh_report.py --state state.json --out DIR [--no-send]

--no-send (a dry run) writes email.html, email.txt and email.json to DIR and
sends nothing. state.json is written by seo/refresh_publish.py; see build()
for the keys it reads.

Sender: the REPORT_EMAIL_FROM secret, which must be an address on a domain
verified in Resend. There is no fallback sender: without it the email is not
sent and this exits 1. Recipient: REFRESH_EMAIL_TO (hello@sensei.nyc).
"""

import argparse
import datetime
import gzip
import html as html_lib
import json
import os
import re
import statistics
import sys
import urllib.parse
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "seo"))
import mailer  # noqa: E402
import sb  # noqa: E402

NY = ZoneInfo("America/New_York")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
CAT_LABEL = {"pre-rolls": "Pre-rolls", "vaporizers": "Vapes", "edibles": "Edibles", "flower": "Flower",
             "concentrates": "Concentrates", "tinctures": "Tinctures", "topicals": "Topicals"}
CATS = ["flower", "pre-rolls", "vaporizers", "edibles", "concentrates", "tinctures", "topicals"]
CAT_ZERO_MIN = 5  # a shop's category counts as "fell to zero" if it had at least this many items


# ---------- the run note ----------
# pipeline_runs.notes is segments joined by " · " (pipeline/README.md, "The run note").

def parse_note(notes):
    notes = notes or ""
    def num(pat):
        m = re.search(pat, notes)
        return int(m.group(1)) if m else None
    def names(kind):
        m = re.search(rf"\b{kind}\((\d+)\): ([^·]*)", notes)
        return [x.strip().rstrip("…") for x in m.group(2).split(",") if x.strip().rstrip("…")] if m else []
    def stamp(word):
        m = re.search(rf"\b{word} (\d{{4}}-\d\d-\d\dT[0-9:.]+Z?)", notes)
        return m.group(1) if m else None
    tallies = re.findall(r"(\w+) (\d+) ok/(\d+) empty/(\d+) failed", notes)
    norm = None
    if "normalize finished" in notes:
        norm = {"finished": True, "why": None}
    else:
        m = re.search(r"normalize (?:NOT finished|failed): ([^·]*)", notes)
        if m:
            norm = {"finished": False, "why": m.group(1).strip()}
    match = re.search(r"match ([\d.]+)% \((\d+)/(\d+)\)", notes)
    return {
        "ok": sum(int(t[1]) for t in tallies) if tallies else None,
        "empty": sum(int(t[2]) for t in tallies) if tallies else None,
        "failed": sum(int(t[3]) for t in tallies) if tallies else None,
        "empty_names": names("empty"), "failed_names": names("failed"),
        "empty_n": num(r"\bempty\((\d+)\)"), "failed_n": num(r"\bfailed\((\d+)\)"),
        "swept": num(r"swept (\d+) sold out"),
        "normalize": norm,
        "unbranded": num(r"(\d+) in stock without clean_brand"),
        "match": {"pct": float(match.group(1)), "matched": int(match.group(2)), "in_stock": int(match.group(3))} if match else None,
        "started": stamp("started"), "finished": stamp("finished"),
        "crashed": "CRASHED" in notes, "guard": "GUARD:" in notes, "test": "test run" in notes,
        "chain_complete": "chain complete" in notes,
    }


# ---------- small helpers ----------

def when(iso):
    if not iso:
        return None
    try:
        return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None


def clock(dt):
    """9:04 pm, New York."""
    d = dt.astimezone(NY)
    return f"{d.hour % 12 or 12}:{d.minute:02d} {'am' if d.hour < 12 else 'pm'}"


def day(dt):
    d = dt.astimezone(NY)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def span(seconds):
    m = int(round(seconds / 60))
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def n(x):
    return "—" if x is None else f"{x:,}"


def delta(now, before):
    if now is None or before is None:
        return ""
    d = now - before
    if d == 0:
        return "no change"
    pct = f", {d / before * 100:+.1f}%" if before else ""
    return f"{d:+,}{pct}"


def money(x):
    return f"${x:,.2f}".replace(".00", "") if x is not None else "—"


def unavailable(why):
    return {"unavailable": why}


def ok(section):
    return isinstance(section, dict) and "unavailable" not in section


# ---------- data ----------

def fetch_in_stock():
    """Every in-stock product (a few columns), paged by id."""
    rows, last = [], None
    cols = "id,store_id,category,clean_brand,brand,clean_name,name,price_min,first_seen"
    while True:
        q = f"products?select={cols}&in_stock=eq.true&order=id&limit=1000" + (f"&id=gt.{last}" if last else "")
        page = sb.get(q, timeout=40, tries=4)
        if not page:
            return rows
        rows += page
        last = page[-1]["id"]


def load_list(path):
    if not path or not Path(path).exists():
        return None
    try:
        with gzip.open(path, "rt") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def save_list(path, run, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    items = {r["id"]: [r.get("price_min"), r.get("category")] for r in rows}
    with gzip.open(path, "wt") as f:
        json.dump({"run_id": run.get("id"), "ran_at": run.get("ran_at"), "items": items}, f, separators=(",", ":"))


def brand_of(r):
    return (r.get("clean_brand") or r.get("brand") or "").strip()


def build(state):
    """Collect every section. Each is a dict of values, or {"unavailable": why}."""
    run, prev = state["run"], state.get("prev")
    note, pnote = parse_note(run.get("notes")), parse_note((prev or {}).get("notes"))
    old = json.loads(Path(state["site_old"]).read_text()) if state.get("site_old") and Path(state["site_old"]).exists() else None
    new = json.loads(Path(state["site_new"]).read_text()) if state.get("site_new") and Path(state["site_new"]).exists() else None
    no_new = "the pages were not rebuilt for this run, so there is no new snapshot to compare"
    names = {d["slug"]: d["name"] for s in (old, new) if s for d in s.get("dispensaries", [])}
    shop = lambda slug: names.get(slug, slug)  # noqa: E731
    d = {"state": state, "note": note}

    # Run
    start = when(note["started"])
    end = when(note["finished"]) or when(run.get("ran_at"))
    attempted = (run.get("stores_ok") or 0) + (run.get("stores_failed") or 0)
    newly_empty = [s for s in note["empty_names"] if s not in pnote["empty_names"]] if prev else None
    d["run"] = {
        "start": start, "end": end,
        "duration": (end - start).total_seconds() if start and end and end > start else None,
        "ok": run.get("stores_ok"), "attempted": attempted,
        "empty": note["empty"] if note["empty"] is not None else note["empty_n"],
        "failed": note["failed"] if note["failed"] is not None else note["failed_n"],
        "failed_names": [shop(s) for s in note["failed_names"]],
        "empty_names": [shop(s) for s in note["empty_names"]],
        "newly_empty": [shop(s) for s in newly_empty] if newly_empty is not None else None,
    }

    # Products (from the database)
    rows = stores = None
    products_error = None
    try:
        fixture = os.environ.get("REFRESH_FIXTURE_PRODUCTS")  # tests only: a saved product list instead of the database
        if fixture:
            fx = json.loads(Path(fixture).read_text())
            rows, stores = fx["rows"], {s["id"]: s for s in fx["stores"]}
        else:
            rows = fetch_in_stock()
            stores = {s["id"]: s for s in sb.get("stores?select=id,slug,name", timeout=30)}
    except Exception as e:  # noqa: BLE001
        products_error = f"the product list could not be read ({str(e)[:120]})"
    for s in (stores or {}).values():  # shops with no live menu are not in site.json; name them from the stores table
        names.setdefault(s.get("slug"), s.get("name") or s.get("slug"))
    for key in ("failed_names", "empty_names"):
        d["run"][key] = [shop(x) for x in note[key]]
    if newly_empty is not None:
        d["run"]["newly_empty"] = [shop(x) for x in newly_empty]
    prev_at = when((prev or {}).get("ran_at"))
    listed = load_list(state.get("products_prev"))
    if listed and listed.get("run_id") == run.get("id"):
        listed = None  # the saved list is from this same run: nothing to compare against
    no_list = ("no price list was saved by an earlier report yet; this comparison starts with the next refresh"
               if not listed else None)

    cat = {"seen": run.get("products_seen"), "seen_prev": (prev or {}).get("products_seen"),
           "in_stock": (new or {}).get("stats", {}).get("in_stock") if new else (len(rows) if rows is not None else None),
           "in_stock_prev": (old or {}).get("stats", {}).get("in_stock") if old else None,
           "gone": note["swept"], "new": None, "by_cat": None, "note_new": None, "note_gone_cat": None}
    if rows is None:
        cat["note_new"] = products_error
    elif not prev_at:
        cat["note_new"] = "there is no earlier full run to compare with"
    else:
        fresh = [r for r in rows if (when(r.get("first_seen")) or prev_at) > prev_at]
        cat["new"] = len(fresh)
        # In stock by category: the new snapshot's count (same definition as the
        # previous build's), or the product list when the pages were not rebuilt.
        now_cat = ({c["category"]: c["in_stock"] for c in new.get("categories", [])} if new
                   else Counter(r.get("category") for r in rows))
        new_cat = Counter(r.get("category") for r in fresh)
        gone_cat = None
        if listed:
            here = {r["id"] for r in rows}
            gone_cat = Counter(v[1] for k, v in listed["items"].items() if k not in here)
        else:
            cat["note_gone_cat"] = no_list
        old_cat = {c["category"]: c["in_stock"] for c in (old or {}).get("categories", [])}
        cat["by_cat"] = [{"cat": c, "now": now_cat.get(c, 0), "before": old_cat.get(c),
                          "new": new_cat.get(c, 0), "gone": gone_cat.get(c, 0) if gone_cat is not None else None}
                         for c in CATS]
    d["catalog"] = cat

    # Prices (this run against the list the previous report saved)
    if rows is None:
        d["prices"] = unavailable(products_error)
    elif not listed:
        d["prices"] = unavailable(no_list)
    else:
        changes = []
        for r in rows:
            was = (listed["items"].get(r["id"]) or [None])[0]
            now = r.get("price_min")
            if was and now and was > 0 and now > 0 and abs(now - was) >= 0.005:
                changes.append((now / was * 100 - 100, was, now, r))
        drops = sorted((c for c in changes if c[0] < 0), key=lambda c: c[0])[:5]
        d["prices"] = {
            "compared": sum(1 for r in rows if r["id"] in listed["items"]),
            "changed": len(changes),
            "down": sum(1 for c in changes if c[0] < 0), "up": sum(1 for c in changes if c[0] > 0),
            "median": statistics.median(c[0] for c in changes) if changes else None,
            "drops": [{"pct": c[0], "was": c[1], "now": c[2],
                       "name": (c[3].get("clean_name") or c[3].get("name") or "").strip(),
                       "brand": brand_of(c[3]),
                       "shop": (stores.get(c[3].get("store_id")) or {}).get("name", "")} for c in drops],
        }

    # Deals
    if new and old:
        a, b = new.get("deals", {}).get("total") or {}, old.get("deals", {}).get("total") or {}
        d["deals"] = {"n": a.get("n"), "n_prev": b.get("n"), "shops": a.get("shops"), "shops_prev": b.get("shops"),
                      "avg_pct": a.get("avg_pct")}
    else:
        d["deals"] = unavailable(no_new)

    # Brands
    if rows is None:
        d["brands"] = unavailable(products_error)
    elif not prev_at:
        d["brands"] = unavailable("there is no earlier full run to compare with")
    else:
        fresh = [r for r in rows if (when(r.get("first_seen")) or prev_at) > prev_at]
        top = [(b, c) for b, c in Counter(brand_of(r) for r in fresh).most_common(8) if b][:5]
        per = {}
        for r in rows:
            b = brand_of(r)
            if b:
                e = per.setdefault(b, [0, None])
                e[0] += 1
                fs = when(r.get("first_seen"))
                e[1] = fs if e[1] is None or (fs and fs < e[1]) else e[1]
        first_time = []
        for b, (count, first) in sorted(per.items(), key=lambda kv: -kv[1][0]):
            if count < 10 or not first or first <= prev_at or len(first_time) >= 8:
                continue
            confirmed = None
            try:  # no older listing of this brand anywhere, in stock or not
                if os.environ.get("REFRESH_FIXTURE_PRODUCTS"):
                    raise RuntimeError("fixture")
                q = (f"products?select=id&limit=1&first_seen=lte.{urllib.parse.quote(prev['ran_at'])}"
                     f"&clean_brand=eq.{urllib.parse.quote(b)}")
                confirmed = not sb.get(q, timeout=20, tries=1)
            except Exception:  # noqa: BLE001
                pass
            if confirmed is not False:
                first_time.append({"brand": b, "n": count, "confirmed": bool(confirmed)})
        d["brands"] = {"top_new": top, "first_time": first_time}

    # Shops: a menu or a whole category at zero, against the previous build
    if new and old:
        now_shops = {x["slug"]: x for x in new.get("dispensaries", [])}
        gone_shops = [x["name"] for x in old.get("dispensaries", []) if (x.get("in_stock") or 0) > 0 and x["slug"] not in now_shops]
        cat_zero = []
        for x in old.get("dispensaries", []):
            y = now_shops.get(x["slug"])
            if not y:
                continue
            for c, before in sorted((x.get("categories") or {}).items()):
                if before >= CAT_ZERO_MIN and not (y.get("categories") or {}).get(c):
                    cat_zero.append({"shop": y["name"], "cat": c, "before": before})
        d["shops"] = {"menu_zero": gone_shops, "cat_zero": cat_zero,
                      "live": len(now_shops), "live_prev": len(old.get("dispensaries", []))}
    else:
        d["shops"] = unavailable(no_new)

    # Normalize
    lacking = note["unbranded"]
    if lacking is None and rows is not None:
        lacking = sum(1 for r in rows if not r.get("clean_brand"))
    d["normalize"] = {"finished": (note["normalize"] or {}).get("finished"), "why": (note["normalize"] or {}).get("why"),
                      "unbranded": lacking,
                      "in_stock": (note["match"] or {}).get("in_stock") or (len(rows) if rows is not None else None)}

    d["pages"] = state.get("pages") or unavailable(
        "the pages were not rebuilt" if not state.get("published") else "page counts were not recorded")
    d["live"] = state.get("live")
    d["look"] = look(d)

    if rows is not None and state.get("products_out"):
        try:
            save_list(state["products_out"], run, rows)
        except Exception:  # noqa: BLE001
            pass
    return d


def look(d):
    """At most three things worth a look, each with its number. Fixed rules, in order of weight."""
    st, run, out = d["state"], d["run"], []
    if not st.get("published") and st.get("mode") != "dry-run":
        g = st.get("guard") or {}
        out.append(f"Not published: {g.get('why') or st.get('error') or 'see above'}.")
    nz = d["normalize"]
    if nz["finished"] is False:
        out.append(f"Normalize did not finish; {n(nz['unbranded'])} in-stock products have no clean brand.")
    elif nz["unbranded"] and nz["in_stock"] and nz["unbranded"] / nz["in_stock"] > 0.02:
        out.append(f"{n(nz['unbranded'])} in-stock products have no clean brand ({nz['unbranded'] / nz['in_stock'] * 100:.1f}% of {n(nz['in_stock'])}).")
    if run["failed"]:
        out.append(f"{run['failed']} shop{'s' if run['failed'] != 1 else ''} failed: {', '.join(run['failed_names']) or 'names not recorded'}.")
    if run["newly_empty"]:
        out.append(f"{len(run['newly_empty'])} shop{'s' if len(run['newly_empty']) != 1 else ''} newly empty: {', '.join(run['newly_empty'])}.")
    sh = d["shops"]
    if ok(sh) and sh["menu_zero"]:
        out.append(f"{len(sh['menu_zero'])} shop menu{'s' if len(sh['menu_zero']) != 1 else ''} fell to zero: {', '.join(sh['menu_zero'][:6])}.")
    if ok(sh) and sh["cat_zero"]:
        first = sh["cat_zero"][0]
        more = f", and {len(sh['cat_zero']) - 1} more" if len(sh["cat_zero"]) > 1 else ""
        out.append(f"A whole category went to zero: {first['shop']} {CAT_LABEL.get(first['cat'], first['cat']).lower()} ({first['before']} before){more}.")
    c = d["catalog"]
    if c["seen"] is not None and c["seen_prev"]:
        ch = (c["seen"] - c["seen_prev"]) / c["seen_prev"] * 100
        if abs(ch) >= 10:
            out.append(f"Products seen moved {ch:+.1f}%: {n(c['seen'])} against {n(c['seen_prev'])} last run.")
    dl = d["deals"]
    if ok(dl) and dl["n"] is not None and dl["n_prev"]:
        ch = (dl["n"] - dl["n_prev"]) / dl["n_prev"] * 100
        if abs(ch) >= 25:
            out.append(f"Deal items moved {ch:+.0f}%: {n(dl['n'])} against {n(dl['n_prev'])}.")
    pg = d["pages"]
    if ok(pg) and pg.get("removed"):
        out.append(f"{len(pg['removed'])} page{'s' if len(pg['removed']) != 1 else ''} removed: {', '.join(pg['removed'][:4])}.")
    lv = d["live"]
    if lv and not lv.get("ok"):
        out.append(f"Live check did not pass: {lv.get('detail')}.")
    return out[:3]


# ---------- rendering ----------
# A report is a list of sections; a section is a title and lines; a line is
# (label, value, note) or a plain string. The same list renders to text and HTML.

def subject_of(d):
    st, run = d["state"], d["run"]
    date = day(run["end"]) if run["end"] else day(datetime.datetime.now(datetime.timezone.utc))
    outcome = "published" if st.get("published") else ("dry run, not published" if st.get("mode") == "dry-run" else "not published")
    test = "TEST · " if st.get("test") else ""
    return f"[Sensei · Refresh] {test}{date} · {n(run['ok'])} of {n(run['attempted'])} shops ok · {outcome}"


def sections(d):
    st, run, c = d["state"], d["run"], d["catalog"]
    out = []
    g = st.get("guard") or {}

    # Outcome
    lines = []
    if st.get("test"):
        lines.append("This is a test. A bad run was simulated with the test flag; no data was changed and nothing was pushed.")
    if st.get("published"):
        lines.append(("Result", "Published", f"commit {st['commit'][:8]}" if st.get("commit") else ""))
    elif st.get("mode") == "dry-run" and not g:
        lines.append(("Result", "Dry run", "everything was built and checked; nothing was pushed or sent"))
    else:
        lines.append(("Result", "Not published", ""))
        lines.append(("Stopped by", g.get("name") or "an error", ""))
        lines.append(("Why", g.get("why") or st.get("error") or "unknown", ""))
        lines.append("The site keeps the pages from the last good build. Nothing was pushed.")
    out.append(("Outcome", lines))

    # What to look at
    out.append(("What to look at", d["look"] or ["Nothing stands out."]))

    # Run
    lines = []
    if run["start"] and run["end"]:
        same = day(run["start"]) == day(run["end"])
        lines.append(("Started", f"{clock(run['start'])} ET", day(run["start"])))
        lines.append(("Ended", f"{clock(run['end'])} ET", "" if same else day(run["end"])))
        lines.append(("Duration", span(run["duration"]) if run["duration"] else "—", ""))
    elif run["end"]:
        lines.append(("Scrape ended", f"{clock(run['end'])} ET", day(run["end"])))
        lines.append("Start and duration were not recorded for this run.")
    lines.append(("Shops returning menus", f"{n(run['ok'])} of {n(run['attempted'])}", ""))
    lines.append(("Empty", n(run["empty"]), ", ".join(run["empty_names"])))
    lines.append(("Failed", n(run["failed"]), ", ".join(run["failed_names"])))
    if run["newly_empty"] is not None:
        lines.append(("Newly empty", n(len(run["newly_empty"])), ", ".join(run["newly_empty"])))
    out.append(("Run", lines))

    # Catalog
    lines = [("Products seen", n(c["seen"]), delta(c["seen"], c["seen_prev"])),
             ("In stock now", n(c["in_stock"]), delta(c["in_stock"], c["in_stock_prev"])),
             ("New since the previous run", n(c["new"]), c["note_new"] or "first seen after the previous run"),
             ("Gone since the previous run", n(c["gone"]), "marked sold out in this run")]
    table = None
    if c["by_cat"]:
        table = (["", "In stock", "Change", "New", "Gone"],
                 [[CAT_LABEL.get(r["cat"], r["cat"]), n(r["now"]),
                   (f"{r['now'] - r['before']:+,}" if r["before"] is not None else "—"),
                   n(r["new"]), n(r["gone"])] for r in c["by_cat"]])
        if c["note_gone_cat"]:
            lines.append(f"Gone by category: not available ({c['note_gone_cat']}).")
    else:
        lines.append(f"By category: not available ({c['note_new'] or 'no data'}).")
    out.append(("Catalog", lines, table))

    # Prices
    p = d["prices"]
    if ok(p):
        lines = [("Products that changed price", n(p["changed"]), f"{n(p['down'])} down, {n(p['up'])} up, of {n(p['compared'])} compared"),
                 ("Median change", f"{p['median']:+.1f}%" if p["median"] is not None else "—", "")]
        for x in p["drops"]:
            lines.append((f"{x['pct']:.0f}%", f"{money(x['was'])} to {money(x['now'])}",
                          " · ".join(v for v in (x["name"], x["brand"], x["shop"]) if v)))
        if not p["drops"]:
            lines.append("No price drops.")
        out.append(("Prices", lines))
    else:
        out.append(("Prices", [f"Not available: {p['unavailable']}."]))

    # Deals
    x = d["deals"]
    out.append(("Deals", [("Deal items", n(x["n"]), delta(x["n"], x["n_prev"])),
                          ("Shops with deals", n(x["shops"]), delta(x["shops"], x["shops_prev"])),
                          ("Average markdown", f"{x['avg_pct']:.0f}%" if x.get("avg_pct") is not None else "—", "")]
                if ok(x) else [f"Not available: {x['unavailable']}."]))

    # Brands
    x = d["brands"]
    if ok(x):
        lines = [(b, f"{k:,} new", "") for b, k in x["top_new"]] or ["No new listings."]
        if x["first_time"]:
            for b in x["first_time"]:
                lines.append((b["brand"], f"{b['n']:,} products", "new brand" if b["confirmed"] else "new brand (older listings could not be ruled out)"))
        else:
            lines.append("No brand is new with 10 or more products.")
        out.append(("Brands: most new listings", lines))
    else:
        out.append(("Brands", [f"Not available: {x['unavailable']}."]))

    # Shops
    x = d["shops"]
    if ok(x):
        lines = [("Shops with a live menu", n(x["live"]), delta(x["live"], x["live_prev"]))]
        lines.append(("Menu fell to zero", n(len(x["menu_zero"])), ", ".join(x["menu_zero"])))
        lines.append(("Category fell to zero", n(len(x["cat_zero"])), f"categories that had {CAT_ZERO_MIN} or more items"))
        for z in x["cat_zero"][:12]:
            lines.append(f"{z['shop']}: {CAT_LABEL.get(z['cat'], z['cat']).lower()}, {z['before']} before")
        if len(x["cat_zero"]) > 12:
            lines.append(f"and {len(x['cat_zero']) - 12} more")
        out.append(("Shops", lines))
    else:
        out.append(("Shops", [f"Not available: {x['unavailable']}."]))

    # Normalize
    x = d["normalize"]
    state_word = "Finished" if x["finished"] else ("Did not finish" if x["finished"] is False else "Not recorded")
    out.append(("Normalize", [("Normalize", state_word, x["why"] or ""),
                              ("In stock without a clean brand", n(x["unbranded"]), f"of {n(x['in_stock'])}" if x["in_stock"] else "")]))

    # Pages
    x = d["pages"]
    if ok(x):
        lines = [("Pages built", n(x.get("built")), ""),
                 ("Added", n(len(x.get("added") or [])), ", ".join((x.get("added") or [])[:6])),
                 ("Removed", n(len(x.get("removed") or [])), ", ".join((x.get("removed") or [])[:6])),
                 ("Sitemap dates moved", n(x.get("dates_moved")), "")]
    else:
        lines = [f"Not available: {x['unavailable']}."]
    lv = d["live"]
    if lv:
        lines.append(("Live check", "Passed" if lv.get("ok") else "Did not pass", lv.get("detail") or ""))
    elif st.get("mode") == "dry-run":
        lines.append(("Live check", "Skipped", "dry run"))
    else:
        lines.append(("Live check", "Not run", "nothing was published"))
    if st.get("indexnow"):
        lines.append(("IndexNow", st["indexnow"], ""))
    out.append(("Pages", lines))
    return out


def to_text(d):
    out = [subject_of(d), ""]
    for sec in sections(d):
        title, lines = sec[0], sec[1]
        out += [title.upper(), "-" * len(title)]
        for ln in lines:
            if isinstance(ln, str):
                out.append(ln)
            else:
                label, value, note = ln
                out.append(f"{label}: {value}" + (f"  ({note})" if note else ""))
        if len(sec) > 2 and sec[2]:
            head, body = sec[2]
            widths = [max(len(str(r[i])) for r in [head] + body) for i in range(len(head))]
            for r in [head] + body:
                out.append("  ".join(str(v).ljust(widths[i]) if i == 0 else str(v).rjust(widths[i]) for i, v in enumerate(r)))
        out.append("")
    out.append("Every number is from the database or from the page snapshots of this build and the one before.")
    return "\n".join(out)


def to_html(d):
    e = html_lib.escape
    ink, gray, rule = "#111111", "#6b6b6b", "#d9d9d9"
    sans = "-apple-system,BlinkMacSystemFont,'Helvetica Neue',Helvetica,Arial,sans-serif"
    serif = "Georgia,'Times New Roman',serif"
    run, st = d["run"], d["state"]
    date = day(run["end"]) if run["end"] else ""
    outcome = "Published" if st.get("published") else ("Dry run" if st.get("mode") == "dry-run" and not st.get("guard") else "Not published")
    c = d["catalog"]
    parts = [
        f'<div style="font:400 12px/1.4 {sans};letter-spacing:.08em;text-transform:uppercase;color:{gray}">Sensei · Refresh{" · Test" if st.get("test") else ""}</div>',
        f'<div style="font:400 30px/1.15 {serif};color:{ink};margin:6px 0 4px">{e(outcome)}</div>',
        f'<div style="font:400 14px/1.5 {sans};color:{gray}">{e(date)}</div>',
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:22px 0 4px;border-top:1px solid {ink};border-bottom:1px solid {rule}"><tr>',
    ]
    for label, value in (("Shops ok", f"{n(run['ok'])} of {n(run['attempted'])}"), ("Products seen", n(c["seen"])),
                         ("In stock", n(c["in_stock"])), ("New", n(c["new"]))):
        parts.append(f'<td style="padding:14px 8px 14px 0;vertical-align:top"><div style="font:400 22px/1.2 {serif};color:{ink}">{e(value)}</div>'
                     f'<div style="font:400 11px/1.4 {sans};letter-spacing:.06em;text-transform:uppercase;color:{gray};margin-top:3px">{e(label)}</div></td>')
    parts.append("</tr></table>")
    for sec in sections(d):
        title, lines = sec[0], sec[1]
        parts.append(f'<div style="font:600 11px/1.4 {sans};letter-spacing:.1em;text-transform:uppercase;color:{gray};margin:26px 0 6px">{e(title)}</div>')
        parts.append(f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-top:1px solid {rule}">')
        for ln in lines:
            if isinstance(ln, str):
                parts.append(f'<tr><td colspan="2" style="padding:8px 0;border-bottom:1px solid {rule};font:400 14px/1.5 {sans};color:{ink}">{e(ln)}</td></tr>')
            else:
                label, value, note = ln
                note_html = f'<div style="font:400 12px/1.45 {sans};color:{gray};margin-top:2px">{e(note)}</div>' if note else ""
                parts.append(f'<tr><td style="padding:8px 12px 8px 0;border-bottom:1px solid {rule};font:400 14px/1.5 {sans};color:{ink};vertical-align:top">{e(str(label))}{note_html}</td>'
                             f'<td align="right" style="padding:8px 0;border-bottom:1px solid {rule};font:600 14px/1.5 {sans};color:{ink};vertical-align:top;white-space:nowrap">{e(str(value))}</td></tr>')
        parts.append("</table>")
        if len(sec) > 2 and sec[2]:
            head, body = sec[2]
            parts.append(f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:10px">')
            parts.append("<tr>" + "".join(
                f'<td align="{"left" if i == 0 else "right"}" style="padding:6px 0 6px {0 if i == 0 else 8}px;border-bottom:1px solid {ink};font:600 10px/1.4 {sans};letter-spacing:.08em;text-transform:uppercase;color:{gray}">{e(h)}</td>'
                for i, h in enumerate(head)) + "</tr>")
            for r in body:
                parts.append("<tr>" + "".join(
                    f'<td align="{"left" if i == 0 else "right"}" style="padding:7px 0 7px {0 if i == 0 else 8}px;border-bottom:1px solid {rule};font:{"400" if i == 0 else "600"} 13px/1.4 {sans};color:{ink}">{e(str(v))}</td>'
                    for i, v in enumerate(r)) + "</tr>")
            parts.append("</table>")
    parts.append(f'<div style="font:400 12px/1.5 {sans};color:{gray};margin-top:28px;padding-top:12px;border-top:1px solid {ink}">'
                 "Every number is from the database or from the page snapshots of this build and the one before.</div>")
    return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="color-scheme" content="light only"></head>'
            f'<body style="margin:0;padding:0;background:#ffffff"><div style="max-width:600px;margin:0 auto;padding:28px 20px 40px;background:#ffffff">'
            + "".join(parts) + "</div></body></html>")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-send", action="store_true")
    a = ap.parse_args()
    state = json.loads(Path(a.state).read_text())
    d = build(state)
    subject, text, page = subject_of(d), to_text(d), to_html(d)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "email.html").write_text(page)
    (out / "email.txt").write_text(text + "\n")
    (out / "email.json").write_text(json.dumps({"subject": subject, "look": d["look"]}, indent=1) + "\n")
    print(f"Subject: {subject}")
    if a.no_send:
        print("Dry run: the email was written to disk and not sent.")
        return 0
    sender = (os.environ.get("REPORT_EMAIL_FROM") or "").strip()
    to = (os.environ.get("REFRESH_EMAIL_TO") or "").strip()
    if not sender:
        print("NOT SENT: the REPORT_EMAIL_FROM secret is not set. Add it (an address on a domain verified in Resend).")
        return 1
    if not to:
        print("NOT SENT: REFRESH_EMAIL_TO is not set.")
        return 1
    sent, detail = mailer.send(subject, text, sender, to, html=page)
    print("Report email sent." if sent else f"NOT SENT: {detail}")
    return 0 if sent else 1


if __name__ == "__main__":
    sys.exit(main())
