#!/usr/bin/env python3
"""
Tell IndexNow (Bing, Yandex, Seznam, Naver and the engines that share with
them) which pages changed, so they recrawl without waiting for the sitemap.

  python3 seo/indexnow.py          the URLs whose <lastmod> moved in the latest
                                   build (seo/data/changed.json, written by
                                   build.py's update_lastmod)
  python3 seo/indexnow.py --all    every URL in seo/dist/sitemap.xml

The key is the name of app/public/<key>.txt (32 hex characters; the file holds
only the key), served at https://sensei.nyc/<key>.txt. It is public by design:
it only proves that whoever sends the list also controls the site.

Prints the HTTP status. Exit 0 on 200 or 202; otherwise prints the response
body and exits 1. Run it after the deploy is live (see
.github/workflows/indexnow.yml): the engines fetch the key file to verify.
"""

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "sensei.nyc"
ENDPOINT = "https://api.indexnow.org/indexnow"
CHANGED = ROOT / "data" / "changed.json"
SITEMAP = ROOT / "dist" / "sitemap.xml"
PUBLIC = ROOT.parent / "app" / "public"


def key():
    keys = [f.stem for f in PUBLIC.glob("*.txt")
            if re.fullmatch(r"[0-9a-f]{32}", f.stem) and f.read_text().strip() == f.stem]
    if len(keys) != 1:
        raise SystemExit(f"expected one IndexNow key file in app/public, found {len(keys)}")
    return keys[0]


def urls(send_all):
    if send_all:
        found = re.findall(r"<loc>([^<]+)</loc>", SITEMAP.read_text())
    else:
        found = json.loads(CHANGED.read_text()).get("urls", []) if CHANGED.exists() else []
    prefix = f"https://{HOST}/"
    stray = [u for u in found if not u.startswith(prefix)]
    if stray:
        raise SystemExit(f"not on {HOST}: {stray[:3]}")
    return found


def main():
    send_all = "--all" in sys.argv[1:]
    url_list = urls(send_all)
    print(f"{len(url_list)} URL(s) ({'every sitemap URL' if send_all else 'changed in the latest build'})")
    if not url_list:
        print("Nothing to send.")
        return 0
    k = key()
    body = json.dumps({"host": HOST, "key": k, "keyLocation": f"https://{HOST}/{k}.txt",
                       "urlList": url_list}).encode()
    req = urllib.request.Request(ENDPOINT, data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, text = r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode(errors="replace")
    print(f"HTTP {status}")
    if status in (200, 202):
        return 0
    print(text)
    return 1


if __name__ == "__main__":
    sys.exit(main())
