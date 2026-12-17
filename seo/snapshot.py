#!/usr/bin/env python3
"""
Take the SEO snapshot and write seo/data/site.json.

  SUPABASE_SERVICE_ROLE_KEY=… python3 seo/snapshot.py            write site.json
  SUPABASE_SERVICE_ROLE_KEY=… python3 seo/snapshot.py --check    compare with the
        site.json on disk and print whether the data is the same (writes nothing)

One read-only call to public.seo_snapshot() (seo/snapshot.sql). It takes about
45 seconds. Nothing is written to the database.

site.json is the function's JSON plus three keys added here: generatedAt (today,
New York), source, and optionally run (the pipeline_runs row this build is
for, so the publish workflow can tell which run the live pages came from).
"""

import datetime
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sb  # noqa: E402

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "data" / "site.json"
SOURCE = "Supabase live snapshot (project dywrisybvcorpfhbwgtg), seo/snapshot.sql"
# The order the keys are written in, so a new snapshot diffs cleanly against the old.
ORDER = ["generatedAt", "source", "run", "stats", "brands", "coords", "categories", "last_scrape",
         "dispensaries", "neighborhoods", "deals"]
NEEDED = ["stats", "brands", "coords", "categories", "last_scrape", "dispensaries", "neighborhoods", "deals"]


def fetch():
    """The snapshot as the database returns it. Raises if it is not whole."""
    snap = sb.rpc("seo_snapshot", timeout=170, tries=3)
    if not isinstance(snap, dict):
        raise RuntimeError("seo_snapshot() did not return an object")
    missing = [k for k in NEEDED if snap.get(k) in (None, [], {})]
    if missing:
        raise RuntimeError(f"snapshot is missing: {', '.join(missing)}")
    return snap


def assemble(snap, run=None, today=None):
    today = today or datetime.datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    site = {"generatedAt": today, "source": SOURCE}
    if run:
        site["run"] = run
    site.update(snap)
    return {k: site[k] for k in ORDER if k in site} | {k: v for k, v in site.items() if k not in ORDER}


def dumps(site):
    # Same layout as the file has always had (indent 1, no trailing newline).
    return json.dumps(site, indent=1, ensure_ascii=False)


def write(snap, run=None):
    site = assemble(snap, run)
    SITE.write_text(dumps(site))
    return site


def data_only(site):
    """A site.json without the keys this script adds: just what the database returned."""
    return {k: v for k, v in site.items() if k not in ("generatedAt", "source", "run")}


def main():
    snap = fetch()
    if "--check" in sys.argv[1:]:
        old = data_only(json.loads(SITE.read_text()))
        new = json.loads(json.dumps(snap))
        if old == new:
            print("snapshot check: identical to seo/data/site.json (every key, every value)")
            return 0
        diff = [k for k in sorted(set(old) | set(new)) if old.get(k) != new.get(k)]
        print(f"snapshot check: DIFFERENT from seo/data/site.json in: {', '.join(diff)}")
        return 1
    site = write(snap)
    s = site["stats"]
    print(f"Wrote {SITE.relative_to(ROOT.parent)}: {s['shops']} shops, {s['in_stock']} in stock, "
          f"last scrape {site['last_scrape']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
