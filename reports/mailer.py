"""
The one way Sensei's reports send mail: Resend, with the key in RESEND_API_KEY.
Used by the weekly report (summarize.py) and the refresh report
(refresh_report.py). Standard library only.

The sender must be an address on a domain verified in Resend. There is no
fallback sender here: a caller that has none should not send.
"""

import json
import os
import urllib.error
import urllib.request


def send(subject, text, sender, to, html=None, key=None, timeout=30):
    """Send one email. Returns (ok, detail). Never raises and never prints the key."""
    key = (key if key is not None else os.environ.get("RESEND_API_KEY", "")).strip()
    recipients = [x.strip() for x in (to if isinstance(to, (list, tuple)) else str(to).split(",")) if x.strip()]
    if not key:
        return False, "RESEND_API_KEY is not set"
    if not sender:
        return False, "no sender address"
    if not recipients:
        return False, "no recipient"
    body = {"from": sender, "to": recipients, "subject": subject, "text": text}
    if html:
        body["html"] = html
    req = urllib.request.Request(
        "https://api.resend.com/emails", method="POST", data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "User-Agent": "sensei-reports/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code} {e.read().decode(errors='replace')[:200]}"
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {str(e)[:160]}"
