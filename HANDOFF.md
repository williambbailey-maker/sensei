# Sensei: handoff for the next Claude session

Written 18 Dec 2026 at the end of a long session. Read this, then `CLAUDE.md`
(design rules and the one-go refresh), then the README of whatever folder
you touch (`pipeline/`, `reports/`, `seo/`).

## Who and how William works

- William owns Sensei (sensei.nyc), an independent guide to New York's
  licensed cannabis dispensaries: every shop's live menu side by side.
- **Ship straight to production.** "Anytime you do something, I want it auto
  pushed to prod." Commit to `main` and push; Vercel deploys on push. Don't
  leave work on branches waiting for approval unless he asks.
- **He never wants to manually approve anything.** No "allow this?"
  prompts, no "should I proceed?" in chat, no asking him to approve a tool,
  a command or a file. Once a decision is made, just do it.
- **Every decision and every permission goes through the AskUserQuestion
  tool**, and only for substance: what to build, which option, whether a
  change to live data or the site is OK. Put the recommended option first
  and the details (the SQL, the before/after) in the question itself, so
  his one click is the approval. Ask only what you genuinely can't decide.
- If the session is not in Auto mode and tool prompts keep appearing, tell
  him once, briefly, to pick Auto in the mode dropdown, then carry on.
- **Reports and briefs go to hello@sensei.nyc by Gmail**, with the Gmail
  label "Sensei" (`Label_23`). Style: Ink Minimal (black and gray on white,
  hairline rules, no color, never cannabis-themed), readable on a phone.
- He sends work as briefs (`.md` files). Follow them; if something in one
  can't work as written, ask with AskUserQuestion rather than silently
  deviating.
- Keep replies short and plain. He asked for "concise overview" more than
  once.

## Rules that always apply

- The repo is **public**: no keys, tokens or personal addresses in code,
  logs or commits. Only the anon/publishable Supabase key goes in client
  code; the service key lives in GitHub secrets and the Mac's `.env`.
- Commits end with the trailers the session gives you. Never put a model
  name in a commit, PR or code.
- Database changes: for a change his brief asks for, just apply it and send
  him the SQL as a file afterwards. For any other change to live data or
  structure, ask once in AskUserQuestion (SQL in the question), then apply.
  Never delete or edit rows in `events` or `pageviews`.
- No design changes unless asked: the subway-sign system in `CLAUDE.md`.
  No noindex on production pages. Analytics event changes need
  `ANALYTICS-EVENTS.md` and `.github/workflows/analytics-check.yml` updated
  in the same commit.
- Never hand-edit `seo/dist/`; rebuild with `python3 seo/build.py`.

## The system in one screen

- **App:** React/Vite PWA in `app/`, deployed by Vercel from `app/`
  (`app/public` is served as-is). Home has the "Best deals" sign, deal
  cards and "See all deals"; `/deals` is the app's deals board.
- **Static SEO pages:** `seo/build.py` builds from `seo/data/site.json`
  into `seo/dist/`, which is copied into `app/public/` (folders: about,
  brands, deals, dispensaries, neighborhoods, nyc, privacy, products, terms
  + sitemap.xml, robots.txt). 245 pages today.
- **Database:** Supabase project `dywrisybvcorpfhbwgtg`. Key pieces:
  `products`, `stores`, `pipeline_runs`, `deals`/`live_deals`,
  `seo_snapshot(product_min_shops)` (one read-only call that returns the
  whole site.json), `normalize_products_batch()`, `traffic_sessions` view
  + `traffic_report()`.
- **Scraper:** `pipeline/` (Node + Playwright) runs **only on William's
  Mac** (menu platforms block cloud IPs). Started by hand; no schedule.
- **One-go refresh:** the Mac's `refresh-inventory.command` scrapes,
  normalizes and marks the run `chain complete`; then
  `.github/workflows/refresh-publish.yml` (every 15 min) takes the
  snapshot, rebuilds and pushes the pages, waits for the deploy, sends
  IndexNow and emails a `[Sensei · Refresh]` report. Guards stop bad runs.
  Don't rebuild SEO pages by hand after a refresh.

## What this environment can and can't reach

- **Can:** GitHub through `gh api` (REST only; GraphQL/porcelain commands
  fail), the Supabase MCP tools, Gmail MCP, npm/PyPI.
- **Can't:** sensei.nyc itself, Supabase's REST API, the menu platforms,
  or GitHub artifact downloads. Work-arounds:
  - live site checks: run the `site-check.yml` workflow and read its log;
  - a fresh `site.json`: run the `snapshot.yml` workflow, then
    `git fetch origin snapshot-data && git show FETCH_HEAD:site.json`;
  - anything needing a real browser on the live site: GitHub workflow.
- The Supabase MCP SQL tool stops at about 60 seconds. The full snapshot
  takes ~57 s, so run it through the workflow, not the MCP tool.
- Local UI screenshots: Playwright is installed; serve `app/dist` or
  `seo/dist` with a small Node server. Image hosts are blocked, so product
  photos render blank in screenshots only.

## Shipped 17–18 Dec (all live)

1. Home: "Best deals" sign, no "Start here" title, no small Deals row,
   "See all deals" as the big cream button, footer "Prices last checked
   <exact time> EST".
2. One-go refresh (Mac chain, publish workflow, guards, report email,
   batched normalize, snapshot function). Merged; untested with a real run.
3. SEO phase 2: shop titles "[Shop] Menu & Prices · [Neighborhood]
   Dispensary", real `<h2>` section headings, price lines on 124 of 126
   shop pages, `/dispensaries/` index, home block lists only built pages,
   thousands separators, shop-details code (hours/phone/website/pickup/
   delivery) waiting for data.
4. SEO phase 3, batch 1 (`seo/data/release.json`): 15 new neighborhoods
   (copy in `seo/data/copy/neighborhoods.json`), borough pages
   `/nyc/<borough>/`, 41 product pages `/products/<slug>/` + `/products/`
   index. New URLs publish only from the release list or `published.json`;
   pages that fall below threshold 301 to their hub.
5. Traffic: `deep_link` counts as passive, so deep-link bots are flagged
   suspect (16 Dec: 18 visitors → 6).

## Open items, in rough priority

**Blocked on William**
- **Email secrets:** repo secret `RESEND_API_KEY` holds an invalid value
  (Resend says "malformed"; a real key starts `re_`), and
  `REPORT_EMAIL_FROM` is missing (needs an address on a sensei.nyc domain
  verified in Resend). Until fixed, the refresh report can't send.
- **Shop details pass:** he needs to double-click
  `~/sensei/pipeline/refresh-details.command` on the Mac (~10 min, no
  menus). It fills `stores.info_raw`. Then **you** read the real records
  (`select slug, provider, info_raw from stores where info_raw is not
  null`), write the mapping into `hours/phone/website/pickup/delivery`
  (SQL, show him first), rebuild, and report coverage per field.
  Hours format the pages expect: `[{"day":"Monday","open":"10:00",
  "close":"22:00"}]` or `{"day":"Sunday","closed":true}`.
- **Foy grouping:** "Foy Sleep/Nighttime Chews" on one shop's menu is
  tagged brand "Florist Farms" at $9 (others $21–$34); likely the same
  mis-tagging as Brooklyn Bourne's Florist Farms items. Waiting on his call.
- **First real refresh:** confirm the one-go chain end to end (run marked
  `chain complete`, "SEO rebuild" commit appears, report arrives). Also
  confirm Vercel deploys a commit pushed by the workflow's bot.
- **Anthropic API credit:** the weekly report's account is out of credit,
  so the Monday summary email doesn't send.

**Next work when he asks**
- SEO phase 3, next batches: about 50 URLs at a time in `release.json`
  after Search Console shows batch 1 indexing. Next tiers: brand pages
  (20+ shops, need per-brand copy), products on 10+ menus (snapshot
  already includes them).
- Cadenced/automatic refresh and deals scoring (he deferred this).

**Known issues, not yet fixed**
- Pre-roll category page says "from $0.01" (one LEAL placeholder
  listing). New pages ignore prices under $1; older category pages don't.
- On neighborhood pages `{min_price}` is the cheapest of the four
  featured cards, not the neighborhood's cheapest item; the Jackson
  Heights and Park Slope copy calls it "the cheapest product in the
  neighborhood".
- Many older shop/neighborhood copy entries contain "largest/most"
  ranking claims that can go stale as data changes.
- Wednesday newsletter (`newsletter.yml`) has failed every week since
  25 Nov: a `products … order=last_seen` query times out (no index on
  `last_seen`). Needs a cheaper query or an index (ask before adding).
- `analytics-check.yml`'s `/start` step still expects Yes → `/`; the page
  now goes to `/deals`.

## Handy commands

```
python3 seo/build.py                         # rebuild pages (from seo/)
python3 seo/copy_tokens.py check             # copy files: tokens + no hand-typed numbers
python3 seo/copy_tokens.py vars neighborhood <slug>   # tokens a page can use
gh api -X POST repos/williambbailey-maker/sensei/actions/workflows/snapshot.yml/dispatches -f ref=main
gh api -X POST repos/williambbailey-maker/sensei/actions/workflows/site-check.yml/dispatches -f ref=main
gh api repos/williambbailey-maker/sensei/commits/<sha>/statuses --jq '.[0].state'   # Vercel deploy
```

After a manual SEO rebuild: copy the `seo/dist` folders listed above into
`app/public/`, run `npm --prefix app run build` (then delete
`app/tsconfig.tsbuildinfo`), commit "SEO rebuild: <date>, data as of
<last scrape ET>", push. The IndexNow workflow fires on its own.
