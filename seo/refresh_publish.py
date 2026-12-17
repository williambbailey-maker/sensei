#!/usr/bin/env python3
"""
The publish half of the one-go refresh. Runs on GitHub
(.github/workflows/refresh-publish.yml), never on the Mac.

  python3 seo/refresh_publish.py check   Is there a finished refresh that has
        not been published yet? Writes go=true|false to $GITHUB_OUTPUT. Cheap:
        one small read, a few seconds. Most scheduled runs end here.
  python3 seo/refresh_publish.py run     Publish it: guards, snapshot, build,
        copy into app/public, guards, commit and push, wait for the deploy,
        IndexNow, then the report email (reports/refresh_report.py).

A refresh is "finished" when its pipeline_runs note ends with "chain complete"
(written by pipeline/finish.mjs), or says CRASHED. Test runs (STORE=…,
STORE_LIMIT=…) are never published.

Guards. Any of these stops the publish; nothing is pushed and the report email
says which one and why:
  crashed    the run's note contains CRASHED
  drop       products seen fell more than 30% against the previous good run
  snapshot   the snapshot could not be taken or was not whole
  build      seo/build.py exited non-zero
  pages      more than 5 pages disappeared against the previous build
  app-build  the app no longer builds with the new numbers
  paths      a change fell outside the generated paths (ALLOWED below)

Environment:
  SUPABASE_SERVICE_ROLE_KEY   required
  REFRESH_MODE     live (default) | dry-run: build and check everything, push
                   nothing, send nothing; the email is written to disk
  REFRESH_TEST     bad-run: pretend the newest full run crashed (no data is
                   touched, nothing can be pushed) to see the "not published"
                   email
  REFRESH_FORCE    1: take the newest full run even if it was already handled
  REFRESH_OUT      where state and the email preview go. Must be outside the
                   repository (default: a folder in the system temp dir)
  GH_TOKEN, GITHUB_REPOSITORY   to look up which runs were already handled
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))
import sb  # noqa: E402
import snapshot  # noqa: E402

MODE = "dry-run" if (os.environ.get("REFRESH_MODE") or "live").strip() == "dry-run" else "live"
TEST = (os.environ.get("REFRESH_TEST") or "").strip()
TEST = TEST if TEST == "bad-run" else ""
FORCE = (os.environ.get("REFRESH_FORCE") or "").strip().lower() in ("1", "true", "yes")
OUT = Path(os.environ.get("REFRESH_OUT") or Path(tempfile.gettempdir()) / "sensei-refresh").resolve()
SITE_URL = "https://sensei.nyc"
DROP = 0.30          # products seen may fall this much against the previous good run
PAGES_GONE_MAX = 5   # "more than a handful" of pages disappearing stops the publish
# What a rebuild is allowed to change. Anything else stops the publish.
COPIED = ["about", "brands", "deals", "dispensaries", "neighborhoods", "nyc", "privacy", "products", "terms"]
COPIED_FILES = ["sitemap.xml", "robots.txt"]
ALLOWED = (["seo/data/", "seo/dist/", "app/index.html", "app/public/start/", "app/src/lib/snapshotStats.json", "app/vercel.json"]
           + [f"app/public/{d}/" for d in COPIED] + [f"app/public/{f}" for f in COPIED_FILES])
RUN_COLS = "id,ran_at,stores_ok,stores_failed,products_seen,products_tagged,notes"


def log(msg):
    print(msg, flush=True)


def sh(cmd, cwd=REPO, check=True, timeout=900, env=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:3])}… exited {r.returncode}: {(r.stderr or r.stdout).strip()[-400:]}")
    return r


# ---------- which run ----------

def is_test(r):
    return "test run" in (r.get("notes") or "")


def attempted(r):
    return (r.get("stores_ok") or 0) + (r.get("stores_failed") or 0)


def load_runs():
    return sb.get(f"pipeline_runs?select={RUN_COLS}&order=ran_at.desc&limit=30", timeout=30) or []


def previous_good(runs, run):
    """The last full run before this one worth comparing against (same rule as the scraper's drop guard)."""
    for r in runs:
        if r["id"] == run["id"] or r["ran_at"] >= run["ran_at"] or is_test(r):
            continue
        if "CRASHED" in (r.get("notes") or "") or attempted(r) < attempted(run) * 0.5:
            continue
        return r
    return None


def handled(run_id):
    """True if an earlier run of the workflow already dealt with this refresh (it leaves a marker artifact)."""
    token, repo = os.environ.get("GH_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        return False
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/artifacts?name=refresh-handled-{run_id}&per_page=1",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "sensei-build/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return (json.load(r).get("total_count") or 0) > 0


def pick():
    """(run, previous good run, why not) for the refresh to publish, or (None, None, reason)."""
    runs = load_runs()
    full = [r for r in runs if not is_test(r)]
    if not full:
        return None, None, "no full run in pipeline_runs"
    run = full[0]
    if TEST == "bad-run":
        fake = dict(run)
        fake["notes"] = (run.get("notes") or "") + " · CRASHED after scrape: simulated by the bad-run test flag"
        return fake, previous_good(runs, run), None
    if FORCE:
        return run, previous_good(runs, run), None
    notes = run.get("notes") or ""
    if "chain complete" not in notes and "CRASHED" not in notes:
        return None, None, f"newest full run ({run['ran_at'][:16]}) is not marked complete (still running, or from before the chain existed)"
    site = json.loads((ROOT / "data" / "site.json").read_text())
    if (site.get("run") or {}).get("id") == run["id"]:
        return None, None, "newest finished run is the one the live pages were built from"
    if run["ran_at"] <= str(site.get("last_scrape") or ""):
        return None, None, "newest finished run is not newer than the pages' last scrape"
    if handled(run["id"]):
        return None, None, "newest finished run was already handled (see its report email)"
    return run, previous_good(runs, run), None


def cmd_check():
    try:
        run, _, why = pick()
    except Exception as e:  # noqa: BLE001
        log(f"::error::Could not check for a new refresh: {type(e).__name__}: {str(e)[:200]}")
        return 1
    go = "true" if run else "false"
    log(f"New finished refresh: {'yes, ' + run['ran_at'][:16] + ' UTC' if run else 'no'}" + (f" ({why})" if why else ""))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"go={go}\n")
    return 0


# ---------- the publish ----------

class Stop(Exception):
    """A guard stopped the publish."""
    def __init__(self, name, why):
        super().__init__(why)
        self.name, self.why = name, why


def sitemap_urls(text):
    return set(re.findall(r"<loc>([^<]+)</loc>", text or ""))


def changed_paths():
    out = sh(["git", "status", "--porcelain", "--untracked-files=all"]).stdout
    paths = []
    for line in out.splitlines():
        p = line[3:]
        if " -> " in p:
            p = p.split(" -> ", 1)[1]
        paths.append(p.strip().strip('"'))
    return paths


def copy_into_public():
    """The built pages go where Vercel serves them from. Folders are replaced whole, so a removed page goes too."""
    pub = REPO / "app" / "public"
    for d in COPIED:
        src = ROOT / "dist" / d
        if not src.is_dir():
            raise Stop("build", f"the build produced no {d}/ folder")
        shutil.rmtree(pub / d, ignore_errors=True)
        shutil.copytree(src, pub / d)
    for f in COPIED_FILES:
        shutil.copy2(ROOT / "dist" / f, pub / f)


def scrape_time_et(iso):
    d = datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
    mon = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[d.month - 1]
    return f"{mon} {d.day} {d.hour % 12 or 12}:{d.minute:02d} {'am' if d.hour < 12 else 'pm'} ET"


def wait_for_deploy(minutes=10):
    """Live sitemap equals this build's, and the IndexNow key file is served (same test as indexnow.yml)."""
    want = (ROOT / "dist" / "sitemap.xml").read_bytes()
    keyfile = next((f.name for f in (REPO / "app" / "public").glob("*.txt") if re.fullmatch(r"[0-9a-f]{32}\.txt", f.name)), None)
    start = time.time()
    def fetch(path):
        req = urllib.request.Request(f"{SITE_URL}{path}?t={int(time.time())}", headers={"Cache-Control": "no-cache", "User-Agent": "sensei-build/1.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read()
    while time.time() - start < minutes * 60:
        try:
            if fetch("/sitemap.xml")[1] == want and (not keyfile or fetch(f"/{keyfile}")[1].decode().strip() == keyfile[:-4]):
                return True, int(time.time() - start)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(15)
    return False, int(time.time() - start)


def live_check(site):
    """A few live pages answer 200 and carry this build's price date."""
    date = str(site["last_scrape"])[:10]
    d = datetime.datetime.fromisoformat(str(site["last_scrape"]).replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
    date = d.date().isoformat()
    paths = ["/", "/neighborhoods/", "/nyc/flower/"]
    pub = json.loads((ROOT / "data" / "published.json").read_text())
    shop = next((p for p in sorted(pub) if p.startswith("/dispensaries/") and (ROOT / "dist" / p.strip("/") / "index.html").exists()), None)
    if shop:
        paths.append(shop)
    bad = []
    for p in paths:
        try:
            req = urllib.request.Request(f"{SITE_URL}{p}?t={int(time.time())}", headers={"Cache-Control": "no-cache", "User-Agent": "sensei-build/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                body = r.read().decode(errors="replace")
                if r.status != 200:
                    bad.append(f"{p} answered {r.status}")
                elif p != "/" and f'datetime="{date}"' not in body:
                    bad.append(f"{p} does not show the new price date")
        except Exception as e:  # noqa: BLE001
            bad.append(f"{p}: {str(e)[:60]}")
    return (not bad), ("; ".join(bad) if bad else f"{len(paths)} pages answer 200 with prices checked {date}")


def publish(state, run, prev):
    notes = run.get("notes") or ""
    # Guards on the run itself, before anything is built.
    if "CRASHED" in notes:
        m = re.search(r"CRASHED[^·]*", notes)
        raise Stop("crashed", f"the run's note says: {m.group(0).strip()[:160]}")
    if prev and prev.get("products_seen") and (run.get("products_seen") or 0) < prev["products_seen"] * (1 - DROP):
        raise Stop("drop", f"products seen fell to {run.get('products_seen') or 0:,} from {prev['products_seen']:,} "
                           f"in the previous good run (more than {int(DROP * 100)}% down)")

    old_urls = sitemap_urls((ROOT / "dist" / "sitemap.xml").read_text())

    log("Taking the snapshot (about 45 seconds)…")
    try:
        snap = snapshot.fetch()
    except Exception as e:  # noqa: BLE001
        raise Stop("snapshot", f"the snapshot could not be taken: {str(e)[:200]}") from e
    site = snapshot.write(snap, run={"id": run["id"], "ran_at": run["ran_at"]})
    state["site_new"] = str(ROOT / "data" / "site.json")
    log(f"  {site['stats']['shops']} shops, {site['stats']['in_stock']:,} in stock, last scrape {site['last_scrape']}")

    log("Building the pages…")
    b = sh([sys.executable, "seo/build.py"], check=False)
    log(b.stdout.strip()[-600:])
    if b.returncode != 0:
        raise Stop("build", f"seo/build.py stopped: {(b.stderr or b.stdout).strip().splitlines()[-1][:300]}")
    copy_into_public()

    new_urls = sitemap_urls((ROOT / "dist" / "sitemap.xml").read_text())
    removed = sorted(u.replace(SITE_URL, "") for u in old_urls - new_urls)
    added = sorted(u.replace(SITE_URL, "") for u in new_urls - old_urls)
    moved = json.loads((ROOT / "data" / "changed.json").read_text()).get("urls", [])
    state["pages"] = {"built": len(new_urls), "added": added, "removed": removed, "dates_moved": len(moved)}
    if len(removed) > PAGES_GONE_MAX:
        raise Stop("pages", f"{len(removed)} pages disappeared against the previous build "
                            f"(limit {PAGES_GONE_MAX}): {', '.join(removed[:8])}{'…' if len(removed) > 8 else ''}")

    if (os.environ.get("REFRESH_SKIP_APP_BUILD") or "") != "1":
        log("Checking that the app still builds…")
        a = sh(["npm", "run", "build"], cwd=REPO / "app", check=False, timeout=600)
        (REPO / "app" / "tsconfig.tsbuildinfo").unlink(missing_ok=True)
        if a.returncode != 0:
            raise Stop("app-build", f"the app did not build: {(a.stderr or a.stdout).strip().splitlines()[-1][:300]}")

    paths = changed_paths()
    stray = [p for p in paths if not any(p == a or (a.endswith("/") and p.startswith(a)) for a in ALLOWED)]
    if stray:
        raise Stop("paths", f"{len(stray)} change(s) outside the generated paths: {', '.join(stray[:6])}{'…' if len(stray) > 6 else ''}")
    log(f"{len(paths)} file(s) changed, all inside the generated paths.")

    if MODE != "live" or TEST:
        log("Dry run: nothing is committed or pushed.")
        return
    if not paths:
        log("Nothing changed; nothing to push.")
        state["published"] = True
        return

    today = datetime.datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    msg = f"SEO rebuild: {today}, data as of {scrape_time_et(site['last_scrape'])}"
    sh(["git", "config", "user.name", "github-actions[bot]"])
    sh(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"])
    sh(["git", "add", "-A", "--"] + [a.rstrip("/") for a in ALLOWED])
    sh(["git", "commit", "-q", "-m", msg])
    for attempt in range(3):
        p = sh(["git", "push", "origin", "HEAD:main"], check=False)
        if p.returncode == 0:
            break
        log(f"  push was refused ({p.stderr.strip().splitlines()[-1][:120] if p.stderr.strip() else 'no message'}); syncing with main and trying again")
        sh(["git", "pull", "--rebase", "origin", "main"])
    else:
        raise RuntimeError("could not push the rebuilt pages to main after 3 tries")
    state["commit"] = sh(["git", "rev-parse", "HEAD"]).stdout.strip()
    state["published"] = True
    log(f"Pushed: {msg} ({state['commit'][:8]})")

    log("Waiting for the deploy…")
    live, secs = wait_for_deploy()
    if not live:
        state["live"] = {"ok": False, "detail": f"sensei.nyc was not serving the new sitemap after {secs // 60} minutes"}
        return
    passed, detail = live_check(site)
    state["live"] = {"ok": passed, "detail": f"live after about {secs}s; {detail}"}
    i = sh([sys.executable, "seo/indexnow.py"], check=False, timeout=120)
    lines = [ln for ln in i.stdout.strip().splitlines() if ln]
    state["indexnow"] = " · ".join(lines[-2:]) if lines else f"exit {i.returncode}"
    log(f"IndexNow: {state['indexnow']}")


def cmd_run():
    if REPO in OUT.parents or OUT == REPO:
        log("REFRESH_OUT must be outside the repository (its files would count as stray changes).")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    state = {"mode": MODE, "test": TEST, "published": False, "guard": None, "commit": None, "pages": None,
             "live": None, "indexnow": None, "error": None, "site_old": str(OUT / "site.prev.json"), "site_new": None,
             "products_prev": str(OUT / "products.prev.json.gz"), "products_out": str(OUT / "products" / "products.json.gz")}
    run, prev, why = pick()
    if not run:
        log(f"Nothing to publish: {why}.")
        return 0
    state["run"], state["prev"] = run, prev
    log(f"Refresh of {run['ran_at'][:16]} UTC: {run.get('stores_ok')} shops ok, {run.get('products_seen') or 0:,} products seen"
        f"{' · TEST (bad-run)' if TEST else ''}{' · dry run' if MODE != 'live' else ''}")
    shutil.copy2(ROOT / "data" / "site.json", OUT / "site.prev.json")
    code = 0
    try:
        publish(state, run, prev)
    except Stop as s:
        state["guard"] = {"name": s.name, "why": s.why}
        log(f"::warning::Not published. Guard: {s.name}. {s.why}")
    except Exception as e:  # noqa: BLE001
        state["error"] = f"{type(e).__name__}: {str(e)[:300]}"
        log(f"::error::Publish failed: {state['error']}")
        code = 1

    # Marker for the workflow to upload, so this refresh is not picked up again.
    if MODE == "live" and not TEST:
        (OUT / "handled").mkdir(exist_ok=True)
        (OUT / "handled" / "run.txt").write_text(json.dumps(
            {"run": run["id"], "published": state["published"], "guard": state["guard"], "commit": state["commit"]}) + "\n")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write(f"run_id={run['id']}\n")

    (OUT / "state.json").write_text(json.dumps(state, indent=1) + "\n")
    report = [sys.executable, "reports/refresh_report.py", "--state", str(OUT / "state.json"), "--out", str(OUT / "email")]
    if MODE != "live":
        report.append("--no-send")
    r = sh(report, check=False, timeout=900)
    log(r.stdout.strip())
    if r.returncode != 0:
        log(f"::error::The report email was not sent. {r.stderr.strip()[-300:]}")
        code = 1
    elif os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("emailed=true\n")
    return code


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "check":
        sys.exit(cmd_check())
    if cmd == "run":
        sys.exit(cmd_run())
    print(__doc__)
    sys.exit(2)
