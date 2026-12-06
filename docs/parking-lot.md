# Open questions & parking lot

_Last updated: 6 December 2026. Items resolved since the 3 November version are listed at the end, with the outcome._

## Open

### New since 6 December 2026 (public dashboard, PR #85)
- **The dashboard is public but shows aggregate listing figures** (counts, medians, price-drop shares) from ParuVendu data, on the Asking prices, Asking versus sold and Check a price pages. No individual listing, link or photo is shown. ParuVendu's terms forbid copying their content, so keep it that way and think again before adding any listing-level view.
- **Sleeping app:** Community Cloud puts the app to sleep after 12 hours without a visit. The first recruiter sees a "get this app back up" button. Accepted (Louis, 6 Dec 2026); a monthly or weekly visit from a scheduled check could keep it awake if it ever matters.
- **The top-bar fix is a stylesheet rule on `[data-testid="stHeader"]`.** Like the other Streamlit-internal rules, check it after a Streamlit upgrade.
- **The Inter font comes from Google Fonts**, so Google sees each visitor's address. Fine for a portfolio page; self-host the font if privacy ever matters.
- **Branch `feat/public-dashboard`:** Louis deletes it on GitHub after the app is switched to `main`.

### New since 5 December 2026 (7.2, daily run on GitHub)
- **No real (writing) run from GitHub yet.** Do the first one with the "Run workflow" button, box unticked, with Louis's go (7.1.3), before relying on the schedule; the schedule makes a real run from the morning after the merge.
- **Masking of a project id inside an error message is still unexercised:** the 7.4.3 test showed the database user is plain `postgres` (no id to hide) and the error leaks nothing private; the mask step only matters if the URL ever changes to a `postgres.<id>` user.
- **GitHub disables the schedule after 60 days without repo activity** (public repo): re-enable it in the Actions tab after a long pause (7.2.3).

### New since 5 December 2026 (6.3, sync run)
- **A card deleted in Notion comes back on the next run.** Use Triage "Écarté" to set a listing aside; a "hidden" rule could be added if deleting turns out to be a habit.
- **A listing that stops matching the criteria keeps its card and is no longer updated** (only listings with a successful insight are read). Decide whether such a card should be marked, if it happens.
- **A listing whose later insight attempts all fail keeps showing its last good insight,** because the newest `ok` insight is used.

### New since 5 December 2026 (7.1, daily run)
- **The dry run of the whole chain is partial by design:** the insight stage sees the database as before the scrape, so listings a real run would add are not shown. A full check of the chain is a real run (7.1.3).
- **The check of the database uses one `SELECT 1`;** a paused Supabase project (free tier, about a week idle) fails there with a connection error. 7.2.3 should confirm that error is clear after a long pause.
- **Failure alerts (7.4, PR #80):** GitHub's failure email works (confirmed). The missed-run watchdog needs one look after the first scheduled run: healthchecks.io must show the check as up.

### New since 5 December 2026 (6.2.2, card content)
- **The insight text is English under French headings.** Decide whether to switch the insight to French (a Phase 5 prompt change; redoing the 13 insights costs about $0.31).
- **Photos are hotlinks to ParuVendu images.** Check on the first real cards (6.2.3) that Notion keeps showing them; if not, the fallback is a link to the listing.
- **The sync cannot see the "Bien" field** (Biens is not shared with it, on purpose). Nothing to do unless a task ever needs to read it.

### New since 5 December 2026 (6.2.1, Notion client)
- **A create that fails with an unclear error may still have made the card.** The client never repeats it; the listing is marked failed and the next run's check by ID ParuVendu must find the card before creating another (6.3). Do not skip that check.
- **Field names are checked against the live database only by hand so far.** A test that compares the field-name constants with Notion's real fields is planned for 6.2.2.
- **The Quartiers list is still a copy in `insights/quartiers.py`;** the sync can now read it from Notion (the connection is shared with Quartiers). Decide at 6.2.2 whether to switch.

### New since 5 December 2026 (5.4.4, end-to-end run)
- **The neighbourhood list is a copy of Notion** (`insights/quartiers.py`). A quarter added or renamed in Notion must be copied there, or the model can only answer "unknown" for it. Phase 6 could read it from Notion instead.
- **The run is started by hand** (`scripts/run_insights.py`). Running it after each scrape belongs to Phase 7.
- **Corrections made by the answer check are only printed,** not stored (no column). None happened in the first real run; add a column if they turn out to matter.

### New since 5 December 2026 (5.3.1, model comparison)
- **Sonnet may be generous** (27 of 39 "attractive"; 8 of 13 in the first real run, 5.4.4). Check against Louis's own judgement once real insights reach Notion.

### New since 5 December 2026 (5.4, insight storage)
- **Old rows are never pruned.** Fine for a few dozen listings; revisit if the table grows into the thousands.

### New since 5 December 2026 (5.1, criteria filter)
- **Re-posts would be analysed and paid for twice.** In the real check, two pairs of matching studios share surface and price under different ids (1296447741 / 1298153823, 20 m² at 58,164 €; 1297703690 / 1297241656, 28 m² at 67,000 €). Same issue as "Duplicate and re-post listings" below (the next proposed task); certainty is impossible (Louis: two flats of one building can share area and price), so decide at 5.4 whether a likely re-post reuses an existing insight. **Decided at 5.4 (PR #70): for now a re-post gets its own insight (cheap); revisit when re-post detection exists.**
- **22 live Terrain/"Vente" listings carry a price before the commune** ("(534€/m²) Toulon (83)"), so `commune_code_from_location` finds no commune for them. No apartment is affected, so the studio filter is not hurt; it matters for a land criterion and for the dashboard's commune matching. Fix in the parser (`extract_location`).
- **The insight must follow any change to a listing, not only its price** (Louis, 5 Dec 2026), while the diff's "modified" means price only. **Resolved at 5.4.2 (PR #70): the fingerprint covers every fact the model sees, so any change regenerates.**

### New since 4 December 2026 (4.2.9, French/English)
- **The language dropdown is placed by CSS** (still true after 4.2.9c) (absolute position in the logo row, flags found through the list's `aria-label` and option order). A Streamlit upgrade can move or break it without any test failing; check it with the Playwright screenshots, as for the menu icons.
- **Typing in the closed dropdown filters the list invisibly** (the box's own text is painted transparent so the flag and code show instead). Harmless with two languages; revisit if the list grows.

### New since 5 December 2026 (4.0.4, photo links)
- **Photo links can rot.** A link works while the listing is live and the image proxy keeps it (cached about 90 days); nothing re-checks old links. Fine while the insights only read live listings, to revisit if photos are ever shown for delisted ones.
- **ParuVendu's terms forbid copying the site's content, photos included** (the same clause technically covers the text we already scrape). Links only and private use keep us at the lightest end; do not republish photos, and think again before the dashboard goes public.
- **Photos are not yet used.** The insights thread will read them (sending the links to the model is a lighter use than republishing, but still outside the terms); the model should treat what it sees as "visible in photos", not fact.

### New since 5 December 2026 (4.0.3, full Toulon coverage)
- **Duplicate and re-post listings.** 28 pairs of live listings (56, about 7%) share type, rooms, surface and price under different ids, often consecutive (one agency posting twice); re-posts also come back under new ids after the old one goes. They inflate the counts and would reach the Phase 5 AI step as "new". Proposed as the next task (design first).
- **Some locations carry extra text:** land and building listings show "(534€/m²) Toulon (83)" or "Immeuble 466 m 2 Toulon (83)" as their location (5 of 780 live). Check whether the commune matching of the listing statistics handles them (they have no segment today, so the figures are probably unaffected).
- **The first full run dated about 580 listings "first seen" 5 Dec 2026.** Monthly listing charts and "newest first" treat them as new that day; they were on the market before. Harmless after a few runs; mention it if the charts look odd for December 2026.
- **A listing with no price is never stored** (the parser skips it, and price bands cannot reach it): 1 of 781 on 5 Dec 2026.


### New since 3 December 2026 (4.2.7, Check a price)
- **The range does not adjust for size.** Totals are the commune's per-m² figures times the surface (decided in the design), but small flats usually sell for more per m² than large ones, so for a studio or a very large property the range can sit off. The sold-price functions do not filter by surface today; Opportunities (4.2.8) needs a size filter anyway, so look at a surface band for Check a price then.
- **A sidebar style rule probably no longer applies** (confirmed 4 Dec 2026: the language dropdown's page has no `data-baseweb="select"` element). `ui.py` sets the sidebar drop-downs' text through `[data-baseweb="select"]`, but Streamlit 1.67 builds a selectbox as a react-aria "group" without that attribute (found while styling page 4). Not checked on pages 1 to 3: compare their sidebar text size with the design, and fix or remove the rule.

### New since 3 December 2026 (4.2.6, checking the pages)
- **Our sale counts are lower than public sites' for the same medians.** Toulon apartments 2025: 2,582 sales here, about 3,000-3,100 on Habity and stephanelarue.com, while the medians agree within 1 % (2,692 against 2,672-2,713). We keep only ordinary resales of type 121 with a built surface; their rules are not published. Not a sign of an error; look into it only if a count ever matters on its own.
- **The page check is a scratch script only** (`scratch/scratch_validate_426.py`, gitignored, so not in the repo). It would be worth running again after the next DVF load (4.2.10) or a Streamlit upgrade. Decide then whether to turn it into a committed script.

### New since 2 December 2026 (dashboard design)
- **Area within Toulon (Mourillon versus Pont-du-Las).** Louis's priority for comparing like with like. Sold data stores only the commune; listing cards say only "Toulon (83)". To research: whether the listing description or the listing's own page names the area, and whether the DVF+ API offers a finer field (cadastral section). The design shows the filter greyed out until then.
- **Check for the October 2026 DVF release (4.2.10): step one done on 3 Dec 2026, the API has NOT picked it up yet.** DGFiP published its October release on 12 Oct 2026, and Cerema announced "DVF+ open-data 2026.2" on 15 Oct 2026 (January 2014 to 30 June 2026, with a warning that the latest quarters are incomplete), but as downloadable files (SQL dump, GeoPackage, CSV, GeoParquet); the announcement does not mention the API. A read-only count check (first page of each of the twelve communes, nothing written) gave **exactly the recorded counts for all twelve, total 125,569**, so a reload now would change nothing. Our inference, not stated by Cerema: the files came first and the API (`apidf-preprod`, labelled beta/preprod) lags. We call the right endpoint: `/dvf_opendata/` lists only `mutations`, no version parameter was found, and the API's swagger page answered 503 every time, so a hidden option is not ruled out. The check took about 15 minutes, with first requests of 6 to 271 s (Toulon needed 5 attempts). **To do:** repeat the count check around mid-December and again in January (a scratch script, about 10 minutes; if any count moves, a reload of only those communes is `caffeinate -i poetry run python scripts/load_dvf.py <codes>`, run by Louis, about 75 minutes for all twelve, Toulon alone about 28). Before reloading, check whether any count went DOWN: DGFiP's own files keep only five years, and our loader never deletes, so older rows would stay. Optional: ask datafoncier@cerema.fr when the API will serve 2026.2 (Louis's call). Fallback, only if the API stays stale for months: load from the downloadable files, which would overturn the "API as source" decision and needs its own design.
- **DPE filters work on listings only:** sold data has no energy rating.
- **Low-sample stretches of the trend are not dashed yet** (page 1): they show as hollow points, and the legend now says how many periods are thin. A dashed segment needs an extra Altair layer; add it if it reads better.
- **Monthly listing charts need regular scraping** to fill (one point today); scheduling is Phase 7. Runs so far: 20 Nov and 5 Dec 2026 (the second with full coverage, 4.0.3); a manual run is `poetry run python scripts/scrape_paruvendu.py` (Louis's go).
- **The month price after a price change is not checked on real data** (4.2.5b): no change is logged yet; tests only. Check it with the price-drop figures below once real changes exist.

### New since 3 December 2026 (page 3 and the design pass)
- **Page 2's subtitle and banner do not follow the design yet** (the design has a 15px subtitle under the title and a one-line banner, as on page 3). Small; do it when page 2 is next touched.
- **The design's page 3 offers "All types" and "All communes with listings"**, while its cards describe a single commune and type. Not built: one commune and one type at a time. Revisit if a combined view is wanted.
- **The design's line "Months below 30 sales carry the low-sample tag" (page 3 monthly chart) is not shown**: the chart does not tag thin months yet.
- **The "Toulon Market" logo is an image**, so its text uses the system font, not Inter. Draw the words as shapes if it ever looks wrong.
- **The stylesheet relies on Streamlit's `data-testid` names and keyed-container classes.** Re-check the pages with the Playwright screenshots after any Streamlit upgrade (the version is pinned to 1.67.x).
- **"Collecting since" shows the month only** ("Nov 2026"), not the day of the design: the monthly data does not carry the first day seen.
- **The page 2 monthly listing count can sit above the top gridline** (109 against a top line at 100); harmless, revisit when more months exist.

### New since 4 November 2026
- **The first-request retry budget is thin.** Hyères needed 4 of its 5 attempts in the second full load. A failed commune is recorded and can be re-run with the command the report prints, so a failure costs time, not data; consider raising the budget before scheduling (Phase 7).
- **`clean_transactions([])` raises `KeyError: 'price'`** (an empty list gives a DataFrame with no `price` column). The runner skips an empty fetch, so it is harmless today; decide whether to fix it at the source.
- **`transactions` has no address or neighbourhood, only `commune_code`.** "Toulon Centre" comparables (Phase 5) cannot be narrowed below the commune of Toulon (47,213 rows) with today's data. Check whether the DVF+ API offers a finer field before deciding; otherwise document the approximation.
- **The price-drop figures of the listing statistics are not checked on real data.** No price change has been logged yet (the price-changes table is empty), so only the tests cover them. Check them against the database once real changes exist, after a few more real scrapes.
- **Listings of other types get no price statistics** (Immeuble, Parking / Garage and any other label are counted as "unmatched"). If the dashboard needs buildings or other types, that belongs with the building-level analysis (4.1.4, V2).
- **"Gone" will include listings that only left the visible window.** Idea for Phase 7: before marking a listing gone, check its own page (does the URL still answer?), or require more misses.
- **New-build has no usable price per m2 since 2019.** Sales continue (300 to 1,000 a year in the twelve communes), but almost all lack a built surface, so new-build is left out of the market statistics (PR #38). A yearly count of new-build sales needs no surface and could be a dashboard extra: left out of V1 in `dashboard-structure.md`, revisit after the first dashboard works.
- **Asking-price pages will only have data for Toulon** (and one house in Le Revest). Decide, before or after the dashboard is built, whether to scrape more communes (other search URLs). The dashboard shows "no data" for the others meanwhile.
- **Unexplained, harmless:** one attempt (Six-Fours, second full load) logged a 65 s read timeout after only about 31 s.
- **No real DGFiP/Cerema refresh observed yet.** Counts were identical on 24 Oct, 3 Nov, 4 Nov and 3 Dec 2026 (after the October releases, see the 4.2.10 item above). The first real refresh will show how often an existing mutation is revised (the update branch of the loader has met no real revision).
- **Claude Code setup tasks** are listed in `progress.md` (Next steps). The terminal `claude` command is v2.1.159 and outdated; the VS Code extension updates itself. Update the terminal one only if it will be used (`claude update`, or `brew upgrade claude-code` on Homebrew).

### Carried over
- **Nothing orchestrates the daily/semi-annual run end to end** (Phase 7). The DVF refresh is a manual command for now (`poetry run python scripts/load_dvf.py`, about 75 minutes). When the whole flow is orchestrated, a loader of stored listings must include already-marked ones (else a returning listing looks new and its insert fails on the existing id), and must not send raw SQL containing `%` through pandas under psycopg (use `text()` or a SQLAlchemy select).
- Semi-annual DVF refresh idea: compare each commune's reported `count` before refetching it, to skip unchanged communes (parked for Phase 7).
- Filter delisted listings out of the dashboard and the AI analysis (Phases 4–5); decide what happens to the corresponding Notion entry (Phase 6). Phases 4–5 must also exclude null-price DVF rows from price aggregates and comparables (rule in `decisions.md`).
- Tune the two-misses threshold using the reinstated counts once real runs exist; consider an exact miss-counter if the daily-cadence assumption ever breaks.
- V2: exploit price-change history as an investment signal (repeated drops → lower-offer indicator); full field-level change history for listings; two-directional Supabase ↔ Notion sync.
- Nationwide commune resolution via `geo.api.gouv.fr`.
- Building/multi-unit price analysis via DVF's bucketed fields.
- Multi-commune/multi-parcel DVF mutations labelled as single-unit sales — root cause unresolved (`idmutation=141626`). `commune_code` is `l_codinsee[0]` (the primary commune), so it does not depend on which commune was queried. New data: 216 mutations were returned by two communes in the full load, and 49 rows have a primary commune outside the twelve.
- `price_per_terrain_m2` for land-only ParuVendu listings.
- `has_asterisk` meaning, still unresolved.
- Migration-tracking table (`schema_migrations`) — deferred until a second migration strains manual ordering (four migrations exist; still manageable).
- Git Guide additions: the new ones are in `git-guide.md` (section 14). The Notion copy of the Git Guide still needs them.
- FastAPI as a standalone learning project — kept as 3.1 on the Dev Roadmap, not part of this project.

## Resolved since 3 November 2026
- **The Notion sync is started by hand** (6.3): resolved 5 Dec 2026, it is stage 3 of the daily run (PR #79).
- **The default model was not in the code, and nothing wrote a real model answer to `listing_insights`:** Sonnet 5.5 is now `generate.DEFAULT_MODEL`, and the end-to-end run saved an insight for all 13 matching studios (5.4.4, PR #73).
- **Only about 140 of the Toulon listings were reachable** and **"gone" included listings that only left the visible window:** the scraper now reads every priced listing by price band (780 of 781; 4.0.3, PR #63). The real run brought 63 wrongly-gone listings back. "Gone" still does not mean "sold", and the idea of checking a listing's own page before marking it gone stays open for Phase 7.
- **The scraper had no retry and died on the 404 after the last page:** it now retries a timeout, a dropped connection or a 5xx (3 tries), and never asks for a page past the end of a band (4.0.3, PR #63).
- **Many listings shown as live were no longer on ParuVendu** (Louis, 3 Dec 2026): refreshed on 5 Dec 2026 and now with full coverage (4.0.3). Daily runs are still Phase 7.
- **Pages still in English on a French visit:** all five pages are translated (4.2.9a/b/c, PRs #60, #61, #62); the "English with a note" fallback and its note are removed.
- **"m²" starting a line on its own:** held to the word before it by a no-break space in both languages, in the text lookup (4.2.9c, PR #62).
- **The database connector not answering on 2 Dec 2026:** it was the free-tier pause; Louis restored the project the same day. The dashboard now shows a plain message when this happens (4.2.4).
- **Roadmap rows for the first scrape and the listing statistics:** created in Notion on 20 Nov 2026 as 4.0 (Listings data), 4.0.1 and 4.0.2, with Status and Scope filled at Louis's request; the 4.0.1 write-up is on its page.
- **The 49 rows whose primary commune is outside the twelve:** kept in the table but never returned, because the market queries accept only the twelve known communes (PR #38, 20 Nov 2026).
- **Notion fields for step 3.5:** Status, Done and Scope are all set (checked 20 Nov 2026, PR #37).
- **Which columns the load stores:** the 13 source fields only; the three derived columns are not stored (PR #28).
- **How inserted/updated/unchanged are counted:** by reading the stored rows, comparing, then writing in one transaction, which runs identically on the SQLite tests (PR #28).
- **NaN must reach Postgres as NULL:** implemented and protected by a pure test (SQLite cannot show a leak).
- **Cold-start worst case for the four biggest communes:** measured in two full loads; the failure is an HTTP 502 Proxy Error after about 60 s, and every commune succeeded within its attempts.
- **How often the count check fails:** zero times in 24 full walks, so no whole-commune retry is needed.
- **The "504 Gateway Time-out" wording in the test fakes:** corrected to 502 Proxy Error (PR #30).
- **Roadmap housekeeping:** checked 4 Nov 2026: steps 3.3 and 3.4 and all their tasks, and 3.4.4 (Scope V1), are Done. What remains is listed under "New since 4 November".
- **The empty `feat/dvf-load` branch:** deleted and recreated for PR #28.

- **RESOLVED 6 Dec 2026: 4.2.10 (October 2026 DVF release).** Loaded from Cerema's DVF+ PACA file instead of the API (see `decisions.md`, "Sales load from Cerema's files"). The API-based count check, `dvf_commune_counts` (migration 0007, applied on Supabase) and the API client are no longer needed: the table, the API code and `id_mutation` are removed in the cleanup branch `chore/remove-dvf-api-code` (migration 0010).
- **Cerema file load: left open.** Whether the Box download can be automated from GitHub (untested), and what to do with a future release that revises many sales (the loader updates them, never deletes).
