#!/bin/bash
# Refresh Sensei's inventory: the go button. One run, no further input:
#   1. scrapes every active store into Supabase (and re-picks the deals board)
#   2. makes sure normalize finished, then marks the run complete
# GitHub then takes over on its own (.github/workflows/refresh-publish.yml):
# rebuilds the SEO pages, publishes them and emails the report.
#
# Run it from Terminal (works on any Mac, no security prompt):
#   bash ~/Downloads/sensei-main/pipeline/refresh-inventory.command
# or double-click it in Finder (macOS may ask you to allow it in System
# Settings → Privacy & Security the first time, since it came from a download).
#
# It checks Node, sets up .env (your Supabase service_role key) if missing,
# installs the scraper the first time, keeps the Mac awake for the whole run,
# and saves a copy of the output to logs/. If the scrape stops with an error,
# nothing is normalized or marked complete.
cd "$(dirname "$0")" || exit 1

# SENSEI_NO_PAUSE=1 (set by sensei.sh) skips the "press any key" at the end.
pause() { [ -n "$SENSEI_NO_PAUSE" ] && return 0; echo; read -n 1 -r -s -p "Press any key to close this window."; echo; }

echo "== Sensei inventory refresh =="
echo

# Node 22+ (the scraper reads .env with --env-file-if-exists).
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
[ -s "$HOME/.nvm/nvm.sh" ] && . "$HOME/.nvm/nvm.sh" >/dev/null 2>&1
if ! command -v node >/dev/null 2>&1; then
  echo "Node.js isn't installed. Install the LTS version from https://nodejs.org,"
  echo "then run this again."
  open "https://nodejs.org"
  pause; exit 1
fi
if ! node --env-file-if-exists=/dev/null -e 0 >/dev/null 2>&1; then
  echo "Your Node.js ($(node -v)) is too old. Install the LTS version from https://nodejs.org,"
  echo "then run this again."
  open "https://nodejs.org"
  pause; exit 1
fi

# The Supabase key lives in .env next to this file and is never committed (the
# repo is public). It is also saved once to ~/.config/sensei/pipeline.env, so a
# freshly downloaded copy picks it up with no setup. On first run the key comes
# from, in order: that saved file, the .env of an older copy of the code on this
# Mac, or a one-time paste in this window.
SAVED="$HOME/.config/sensei/pipeline.env"
has_key() { [ -f "$1" ] && grep -Eq '^SUPABASE_SERVICE_ROLE_KEY=.{20,}' "$1" && ! grep -q '^SUPABASE_SERVICE_ROLE_KEY=your-service-role-key' "$1"; }

if ! has_key .env; then
  if has_key "$SAVED"; then
    cp "$SAVED" .env
    echo "Using your saved Supabase key."
  else
    OLD=""
    while IFS= read -r f; do
      d="$(dirname "$f")"
      [ "$d" = "$PWD" ] && continue
      if has_key "$d/.env"; then OLD="$d/.env"; break; fi
    done < <({ mdfind -name scrape.mjs 2>/dev/null; find "$HOME/Downloads" "$HOME/Desktop" "$HOME/Documents" "$HOME" -maxdepth 4 -name scrape.mjs -path '*pipeline*' 2>/dev/null; } | awk '!seen[$0]++')
    if [ -n "$OLD" ]; then
      cp "$OLD" .env
      echo "Found your Supabase key in your old copy: $OLD"
    else
      echo "Couldn't find your Supabase key on this Mac."
      echo "Copy the secret key (starts sb_secret_) from Supabase → Project Settings → API Keys (opening it now),"
      echo "then paste it here and press Return. It won't show on screen as you paste."
      open "https://supabase.com/dashboard/project/dywrisybvcorpfhbwgtg/settings/api-keys"
      read -r -s KEY; echo
      printf 'SUPABASE_SERVICE_ROLE_KEY=%s\n' "$(printf '%s' "$KEY" | tr -d '[:space:]')" > .env
    fi
  fi
fi
if ! has_key .env; then
  echo "That doesn't look like a key. Run this again and paste the secret key (sb_secret_…)."
  rm -f .env
  pause; exit 1
fi
# Remember it for the next download (readable only by you).
mkdir -p "$(dirname "$SAVED")" && chmod 700 "$(dirname "$SAVED")" && cp .env "$SAVED" && chmod 600 "$SAVED" .env

# First run only: install the scraper and its browser.
if [ ! -d node_modules/playwright ]; then
  echo "Installing the scraper (first run only, a few minutes)..."
  npm install || { echo; echo "Install failed — send Claude the lines above."; pause; exit 1; }
  echo
fi

mkdir -p logs
LOG="logs/scrape-$(date +%Y%m%d-%H%M%S).log"
CHAIN_STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# Disk space: say how much is free and warn when it is low. Never stops the run.
free_kb=$(df -Pk . 2>/dev/null | awk 'NR==2 {print $4}')
if [ -n "$free_kb" ]; then
  echo "Free disk space: $(awk -v k="$free_kb" 'BEGIN { printf "%.1f GB", k / 1048576 }')"
  if [ "$free_kb" -lt 2097152 ]; then
    echo "  That is low. The run goes ahead anyway; if it stops with a \"no space\" error, free some space and run it again."
  fi
fi
# Keep this run's own footprint small, and touch nothing else: scrape logs
# older than 30 days, and temp downloads of the code that an interrupted
# launch left behind (a temp folder of yours holding sensei.zip or sensei-main,
# untouched for 3 hours or more).
find logs -maxdepth 1 -type f -name 'scrape-*.log' -mtime +30 -delete 2>/dev/null
while IFS= read -r d; do
  if [ -f "$d/sensei.zip" ] || [ -d "$d/sensei-main" ]; then rm -rf "$d"; fi
done < <(find "${TMPDIR:-/tmp}" -maxdepth 1 -type d -name 'tmp.*' -user "$(id -un)" -mmin +180 2>/dev/null)

# Keep the Mac awake for the whole chain (display, idle, disk and system
# sleep; ends when the chain does, or if this window is closed).
CAF=""
if command -v caffeinate >/dev/null 2>&1; then
  caffeinate -dimsu -w $$ &
  CAF=$!
fi
echo "Keeping this Mac awake until the run ends. Keep the lid open and the charger plugged in:"
echo "closing the lid on battery still puts it to sleep."
echo
echo "Scraping every active store. A Chrome window will open — leave it alone until this finishes."
echo "Output is also saved to pipeline/$LOG"
echo

# 1. Scrape (which also sweeps sold-out items, normalizes and re-picks the deals).
npm run scrape 2>&1 | tee "$LOG"
rc=${PIPESTATUS[0]}

# 2. Only after a clean scrape: make sure normalize finished and mark the run
#    complete, which is what the publish workflow waits for. A dry run or an
#    address-only run writes no run row, so there is nothing to mark.
frc=0
marked=""
truthy() { case "$1" in 1|true|TRUE|True|yes|YES|Yes) return 0;; *) return 1;; esac; }
if [ "$rc" -eq 0 ] && ! truthy "$DRY_RUN" && ! truthy "$INFO_ONLY" && [ -z "$DEBUG_API" ]; then
  echo | tee -a "$LOG"
  CHAIN_STARTED="$CHAIN_STARTED" npm run --silent finish 2>&1 | tee -a "$LOG"
  frc=${PIPESTATUS[0]}
  marked=1
fi

[ -n "$CAF" ] && kill "$CAF" 2>/dev/null

{
  echo
  if [ "$rc" -ne 0 ]; then
    echo "The scrape stopped with an error (code $rc). Nothing was normalized or marked complete, so no pages will be rebuilt. Copy the last lines above and send them to Claude."
  elif [ -z "$marked" ]; then
    echo "Done."
  elif [ "$frc" -ne 0 ] && [ "$frc" -ne 3 ]; then
    echo "The scrape stopped with an error: the scrape itself finished, but the run could not be marked complete (code $frc), so the pages will not rebuild on their own. Copy the last lines above and send them to Claude."
  else
    if [ "$frc" -eq 3 ]; then
      echo "Done. One thing to know: normalize did not finish (see above). The report email will flag it."
    else
      echo "Done. Scrape and normalize finished and the run is marked complete."
    fi
    if [ -n "$STORE" ] || [ -n "$STORE_LIMIT" ]; then
      echo "This was a test run, so nothing is published and no report is sent."
    else
      echo "Pages rebuild and the report email follow automatically within about 20 minutes."
    fi
  fi
} | tee -a "$LOG"

final=0
[ "$rc" -ne 0 ] && final=$rc
[ "$rc" -eq 0 ] && [ "$frc" -ne 0 ] && [ "$frc" -ne 3 ] && final=$frc
pause
exit $final
