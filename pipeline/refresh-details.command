#!/bin/bash
# Read every shop's hours, phone, website and pickup/delivery from its menu
# platform's info page. No menus are scraped and no products change: a few
# seconds per shop, about 10 minutes in all. Run it once, then whenever shop
# details look stale. (Shops on Blaze, Dispense and Jane get theirs during the
# normal refresh; this pass covers the Dutchie shops.)
#   bash ~/sensei/pipeline/refresh-details.command   or double-click it in Finder.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
[ -s "$HOME/.nvm/nvm.sh" ] && . "$HOME/.nvm/nvm.sh" >/dev/null 2>&1
pause() { [ -n "$SENSEI_NO_PAUSE" ] && return 0; echo; read -n 1 -r -s -p "Press any key to close this window."; echo; }

# Same saved key as refresh-inventory.command.
SAVED="$HOME/.config/sensei/pipeline.env"
[ -f .env ] || { [ -f "$SAVED" ] && cp "$SAVED" .env; }
if [ ! -f .env ]; then
  echo "No Supabase key saved yet. Run refresh-inventory.command once first."
  pause; exit 1
fi
[ -d node_modules/playwright ] || npm install --no-audit --no-fund --loglevel=error || { echo "Install failed."; pause; exit 1; }

mkdir -p logs
LOG="logs/details-$(date +%Y%m%d-%H%M%S).log"
echo "== Sensei shop details refresh =="
echo "A Chrome window will open. Leave it alone until this finishes. Output is also saved to pipeline/$LOG"
echo
CAF=""
if command -v caffeinate >/dev/null 2>&1; then caffeinate -dimsu -w $$ & CAF=$!; fi
INFO_ONLY=1 DETAILS=1 npm run scrape 2>&1 | tee "$LOG"
rc=${PIPESTATUS[0]}
[ -n "$CAF" ] && kill "$CAF" 2>/dev/null
echo
if [ "$rc" -eq 0 ]; then echo "Done."; else echo "The details refresh stopped with an error (code $rc). Send Claude the last lines above."; fi
pause
exit $rc
