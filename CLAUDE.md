# Sensei — project notes

## The one-go refresh

A refresh is started by hand on the Sensei Mac and then needs nothing more.
The go button is `pipeline/refresh-inventory.command` (opened by
`~/sensei/Sensei Refresh.command`, which lives outside the repo; the Mac has
no git and no schedule, on purpose). Under `caffeinate` it runs the scrape,
then `pipeline/finish.mjs`, which makes sure the batched normalize finished
and ends the run's `pipeline_runs` note with `chain complete`. From there
`.github/workflows/refresh-publish.yml` (every 15 minutes, a few seconds when
there is nothing new) takes over: guards, `seo/snapshot.py` (one read-only
call to `public.seo_snapshot()`), `seo/build.py`, the copy into `app/public`,
a commit "SEO rebuild: …" pushed to `main`, the wait for the deploy, IndexNow,
and the `[Sensei · Refresh]` report email to hello@sensei.nyc
(`reports/refresh_report.py`). A tripped guard pushes nothing and sends a
"not published" email. So after a refresh, do not rebuild the SEO pages by
hand; check the report or the workflow run instead. Details:
`pipeline/README.md`, "Runs are manual".

## Design checkpoints

Named, revertable snapshots of the app's visual design. Each checkpoint is a
**git branch** frozen at the production commit where that design shipped, so it
can always be restored cleanly.

- **knicks-design** — branch `knicks-design` (commit `a96e711`). The
  "swatch-poster" system: cream/navy paper (`#F5EFDF` / `#1B2A4A`), royal blue +
  orange as the only accents (Knicks colors), Poppins throughout, 2px ink
  borders, hard offset shadows, and a big **static masthead** (the blue `sensei`
  wordmark with its 3px orange rule). The selection journey renders as
  alternating blue/orange **colorblock swatch blocks** with real store counts.

- **sign-barlow** — branch `sign-barlow`. The "Sign" system: black condensed
  caps on mustard paper (`#F2C230` field / `#141414` ink, with `deep`, `mist`,
  `line`, `line-strong` as the only other tokens; reading surfaces — the app's
  results/detail/cart screens and every SEO page but the home — sit on cream
  `#F7F3EA` with the yellow kept for the action block, footer band and age
  gate), **Barlow Condensed** 600/700
  throughout, `body { text-transform: uppercase }` except editorial copy,
  descriptions and inputs. No shadows, blur,
  gradients, rounded cards or colors beyond the six tokens; product images are
  the only color and sit on the field with `mix-blend-mode: multiply`. Devices:
  the masthead (96px SENSEI → "A guide to New York" → a sentence-case
  description → one line of counts), the numbered "Start here" `.ways` block
  (Near me / Pick a borough / Search in your words / See everything, each a
  full-width row with heavy ink rules and an arrow), `.row` lists with 2px rules
  and a 10px marker circle, 44px circle `.thumb`s, underlined inputs/selects/tabs,
  the `—01—` `.rule`, and exactly one `.dotcta` (poster text + →) per screen with
  everything else a `.ghost` text button. Same system on the SEO pages via
  `seo/build.py` (`CSS`, `AGE_GATE`, `page()`, `build_home()`; `main` no
  longer has `AGE_GATE`, see the note under subway-sign).

- **subway-sign** — branch `subway-sign`. The "Subway signage" system: white
  Helvetica Neue (Inter fallback) on near-black (`#0B0B0B` field / `#FFFFFF`
  ink, with `deep #1E1E1E`, `mist`, `line`, `line-strong`), sentence case,
  body tracking −.01em, and the eight MTA line colors used only in the `.mb`
  line bullets and the `.route` station lines. Source of truth for the home is
  `design/subway-landing.html` (minus its 10px bar and 21+ line: the header is
  a 42px "Sensei" left, three-bar "Menu" right, hairline under, scrolling
  with the page), `.mark` "Every menu. One stop.", `.lede`, three line bullets
  spelling `T H C`, one white `.cta` per screen ("Shops near me"), `.stats`, 2px `.rule`
  and 1px `.hair`, grey and red `.route` stop lists, the `.notice` box, the
  `.board`, the `.exit` bar and the demo footer. Option A kept the "Start here"
  block (centered 32px title, rows with 40px lettered bullets B / S / E and 2px
  rules; the menu's Find group uses the same letters), the burger menu, the
  three index pages and
  the swipeable product detail (full-height sheet with a spec grid and colored
  effect pills). Hairline `.row` lists, 44px untreated circle `.thumb`s,
  underlined inputs/selects/tabs. No radius except circles, no shadows, blur or
  gradients. Same system on the SEO pages via `seo/build.py`.
  Since Nov 10, 2026 `main` sets the ink in cream `#F8F4E9` instead of white
  (mist/line/line-strong follow it; bullet letters stay `#FFFFFF`, text on
  cream fills is `#0B0B0B`). The `subway-sign` branch keeps the white version.
  Since Dec 2026 the static SEO pages on `main` have no 21+ gate (decided
  27 Oct 2026): `AGE_GATE`, its `#ag` CSS and the `ag-ok` class are gone from
  `seo/build.py`, and the build fails if a page ships gate markup or more
  than one `<h1>`. The app's 21+ bottom sheet and the `/start` ad page keep
  theirs. The checkpoint branches still carry the old gate, but it lives in
  `seo/`, so restoring a checkpoint's `app/` does not bring it back. Every
  page that shows prices prints `Prices checked {date}` (the snapshot's
  `last_scrape`, New York time) under its lead card.
  Since Dec 17, 2026 the home carries deals: a "Best deals"
  sign (`.deals-title`: the orange D line bullet and the words at 46px, 68px
  on desktop) under the masthead (on desktop, a full row under the masthead
  and the ways-in rows, which no longer carry a "Start here" title or a Deals row; Deals stays in the menu's Find group) with
  three `.dcard`s (112px untreated square
  photo with the `.deal-pct` tag on it, name, brand, 26px sale price beside
  the struck regular price, shop; stacked on phones, three across on
  desktop), the first tagged "Deal of the day", then "See all deals" as the home's
  one cream `.cta` (24px, 28px on desktop). Same
  tokens, no new colors. `seo/build.py` also writes static deal pages at
  `/deals/<borough|type|under-20>/` (`/deals` itself stays the app); when
  copying a build into `app/public`, copy `deals` and `products` with the
  other folders.
  Since Dec 17, 2026 (SEO phases 2 and 3) section labels on the static pages
  are real `<h2 class="sh">` headings with the old look; shop pages carry
  hours/phone/website/pickup-delivery when the menu platform gives them
  (`.hours`, `.addr.det`) and up to two price lines (`.pline`); there is a
  `/dispensaries/` index, borough pages at `/nyc/<borough>/` and product pages
  at `/products/<slug>/` with a `/products/` index. New URLs publish only from
  `seo/data/release.json` (batches of about 50) or `published.json`.

### How to revert to a checkpoint

Design lives entirely in `app/` (components, `tailwind.config.js`, `index.css`,
`index.html`). Reverting the look does **not** touch Supabase data or the
scraper. To restore a checkpoint onto `main` without rewriting history:

```
git checkout <checkpoint-branch> -- app/
git commit -m "Revert to <checkpoint-branch>"
git push
```

When the user names a design ("save this as X design"), create a
`git branch X` at the current production commit and push it.
