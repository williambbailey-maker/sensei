"""
Small Supabase REST helper for the build and report scripts (standard library
only, so the workflows need no pip install).

The key comes from SUPABASE_SERVICE_ROLE_KEY and is never printed. Legacy keys
(eyJ…) also go in Authorization; the newer sb_secret_… keys go in the apikey
header only (Supabase rejects them in Authorization). Same rule as
pipeline/lib/keys.mjs.
"""

import json
import os
import time
import urllib.error
import urllib.request

URL = (os.environ.get("SUPABASE_URL") or "https://dywrisybvcorpfhbwgtg.supabase.co").rstrip("/")


def key():
    return (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()


def _headers(extra=None):
    k = key()
    if not k:
        raise RuntimeError("SUPABASE_SERVICE_ROLE_KEY is not set")
    h = {"apikey": k, "Content-Type": "application/json", "User-Agent": "sensei-build/1.0"}
    if k.startswith("eyJ"):
        h["Authorization"] = f"Bearer {k}"
    h.update(extra or {})
    return h


def request(path, method="GET", body=None, timeout=60, tries=3, headers=None):
    """One REST call, retried on a timeout or a 5xx. Returns parsed JSON (or None)."""
    last = None
    for attempt in range(tries):
        req = urllib.request.Request(
            f"{URL}/rest/v1/{path}", method=method, headers=_headers(headers),
            data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                text = r.read().decode()
                return json.loads(text) if text else None
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code} {e.read().decode(errors='replace')[:200]}"
            if e.code < 500:
                break
        except Exception as e:  # noqa: BLE001  (timeouts, resets)
            last = f"{type(e).__name__}: {str(e)[:160]}"
        if attempt < tries - 1:
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"{method} {path.split('?')[0]}: {last}")


def get(path, **kw):
    return request(path, **kw)


def rpc(name, args=None, **kw):
    return request(f"rpc/{name}", method="POST", body=args or {}, **kw)
