# Open questions & parking lot

_Last updated: 7 December 2026 (7.2.3 notes; V1 review: open items regrouped by topic, finished ones moved to Resolved). Each task updates this file in its own PR: add what it leaves open, and move what it settles to Resolved with the outcome._

## Open

### Daily run (Phase 7)
- **GitHub starts the scheduled run late:** the run due 6 Dec 05:17 UTC began at 14:26 UTC (9 hours late), and the 7 Dec one began at 17:00 UTC (almost 12 hours late); both finished OK. The start time stays as it is (decision, 7 Dec 2026). The missed-run watchdog (healthchecks.io) expects a check-in within 2 hours: Louis widens its allowed delay to about 12 hours there, or late runs raise false "down" emails.
- **The dry run of the whole chain is partial by design:** the insight stage sees the database as before the scrape, so listings a real run would add are not shown.
- **GitHub disables the schedule after 60 days without repo activity** (public repo): re-enable it in the Actions tab after a long pause.
- **Masking of a Supabase project id inside an error message is unexercised:** the database user is plain `postgres`, so there is no id to hide; the mask step matters only if the URL ever changes to a `postgres.<id>` user. The raw connection error does print the pooler's public address.
- **V1 review follow-up waiting for PR #82:** `pipeline.py` still has an unused "not built yet" stage slot (all three stages are built) and public result classes without docstrings.
- **After a pause, listings that went during it get the resume date as `delisted_at`** (days on market overstated), and the insight backlog is spread over several runs by the $1 cap.

### Sales data (DVF)
- **Next release: load it by hand** with `scripts/load_dvf_file.py` when the monthly release watch emails (Cerema publishes about twice a year). After loading, update the constants in `dvf/release_watch.py`. The watch reads the data.gouv.fr dataset date, a weak signal: expect an occasional false alarm.
- **The download stays manual:** whether Cerema's Box folder can be fetched from GitHub is untested.
- **The loader never deletes.** DGFiP's own files keep only five years; if a later file drops old sales, ours stay. Decide then whether that matters.
- **`clean_transactions([])` raises `KeyError: 'price'`** (an empty list gives a DataFrame with no `price` column). The runner skips an empty commune, so it is harmless today.
- **Multi-commune and multi-parcel sales labelled as single-unit sales:** root cause unresolved. `commune_code` is the first commune listed; 54 sales have a first commune outside the twelve (checked 6 Dec 2026; stored, never returned by the market queries).
- **Our sale counts are lower than public sites' for the same medians** (Toulon apartments 2025: 2,582 here, about 3,000 elsewhere, medians within 1 %). We keep only ordinary resales with a built surface; not a sign of an error.
- **New-build has no usable price per m² since 2019** (no built surface), so it is left out. A yearly count of new-build sales could be a dashboard extra.

### Listings (ParuVendu)
- **Duplicate and re-post listings.** About 7% of live listings share type, rooms, surface and price under different ids, and re-posts come back under new ids. They inflate counts, distort days on market, and each gets its own insight (cheap; decided at 5.4). Certainty is impossible (two flats of one building can match). Proposed as the next task, design first.
- **Some locations carry extra text** ("(534€/m²) Toulon (83)", "Immeuble 466 m 2 Toulon (83)"), so no commune is found for them (about 22 land and building listings; no apartment). Fix in `extract_location` if a land criterion or those types are ever needed.
- **"Gone" does not mean "sold".** Idea: check a listing's own page before marking it gone. Tune the two-misses threshold with the reinstated counts from the daily runs.
- **A listing with no price is never stored** (1 of 781 on 5 Dec 2026).
- **The first full run dated about 580 listings "first seen" 5 Dec 2026;** they were on the market before. Harmless after a few weeks of daily runs.
- **Price-drop figures and the month price after a change are checked by tests only.** Real price-change events now exist (3 on 5 Dec 2026, more from the daily runs): compare the figures with the database once there are a few dozen.
- **Asking prices exist only for Toulon** (and one house in Le Revest). Decide whether to scrape other communes.
- **ParuVendu's terms forbid copying the site's content, photos included.** Photo links are sent to the model and shown in Louis's private Notion cards, never republished. Photo links can rot (cached about 90 days); nothing re-checks them.

### Insights and Notion
- **The insight text is English under French Notion headings.** Decide whether to switch the insight to French (a prompt change; redoing the 13 insights costs about $0.31).
- **Sonnet may be generous** (27 of 39 "attractive" in the comparison, 8 of 13 in the first real run). Check against Louis's own judgement on the cards.
- **The neighbourhood list is a copy of Notion** (`insights/quartiers.py`): a quarter added or renamed in Notion must be copied there, or the model can only answer "unknown". The sync could read it from Notion instead.
- **Corrections made by the answer check are only printed,** not stored. Add a column if they turn out to matter.
- **Old insight rows are never pruned.** Fine for a few dozen listings.
- **A card deleted in Notion comes back on the next run** (use Triage "Écarté" instead). **A listing that stops matching keeps its card,** no longer updated. **A listing whose later attempts all fail keeps its last good insight.**
- **Photos in Notion are hotlinks;** if Notion stops showing them, the fallback is a link to the listing. **The sync cannot see the "Bien" field** (not shared, on purpose).

### Dashboard
- **Public since 6 Dec 2026 (PR #85), aggregates only:** no individual listing, link or photo; keep it that way (ParuVendu's terms). The app sleeps after 12 hours without a visit (accepted). The Inter font comes from Google Fonts. Branch `feat/public-dashboard`: Louis deletes it after the app is switched to `main`.
- **Area within Toulon (Mourillon versus Pont-du-Las):** sold data stores only the commune and listing cards say only "Toulon (83)". To research: whether Cerema's file has a finer field (cadastral section). The design shows the filter greyed out.
- **The Check a price range does not adjust for size** (commune per-m² figures times the surface); small flats usually sell for more per m².
- **The stylesheet relies on Streamlit internals** (`data-testid` names, keyed-container classes, the top-bar rule, the CSS-placed language dropdown, a sidebar rule on `[data-baseweb="select"]` that probably no longer applies). Re-check with the Playwright screenshots after any Streamlit upgrade (pinned to 1.67.x).
- **Small design gaps:** page 2's subtitle and banner, "All types / All communes" on page 3, the low-sample tag on page 3's monthly chart, dashed low-sample stretches on page 1, the logo text as an image, "Collecting since" shows the month only, the monthly listing count can sit above the top gridline, typing in the closed language dropdown filters invisibly.
- **The page check against Postgres is a scratch script** (`scratch/scratch_validate_426.py`, gitignored); worth re-running after a DVF load or a Streamlit upgrade.
- **Listings of other types get no price statistics** (buildings, parking): belongs with building-level analysis (V2).

### README
- **The README's numbers go stale** (tests 1,652, 130,217 sales, 13 studios, 4 dashboard pages, screenshots of 6 Dec 2026): refresh them when a PR changes one of them. A script that fills them in was considered and left out as overkill.

### Later (V2 and ideas)
- Price-change history as an investment signal; full field-level change history for listings; two-way Supabase and Notion sync (6.3.4).
- Nationwide commune resolution via `geo.api.gouv.fr`; building and multi-unit price analysis; `price_per_terrain_m2` for land listings; the meaning of `has_asterisk`.
- A migration-tracking table (`schema_migrations`): eleven numbered migrations are applied by hand in order; add one if ordering ever becomes error-prone.
- The Notion copy of the Git Guide still lacks the additions in `git-guide.md` (section 14).
- Claude Code setup checks never done: run `/doctor`, confirm that `Read(./.env)` is denied and that `gh pr merge` always asks.
- The terminal `claude` command is outdated (the VS Code extension updates itself); update it only if it will be used.

## Resolved since 3 November 2026
- **RESOLVED 6 Dec 2026: V1 code review findings** (https://claude.ai/artifact/Q2j3CuWZcMpATfnehLzPmE): the sales-load re-run hint fixed and dead code removed (PR #87), the notes and rules refreshed (PR #88), code comments, docstrings and a shared number helper tidied (`chore/tidy-docstrings`). Only the `pipeline.py` item above is left.
- **RESOLVED 6 Dec 2026 (V1 review): docs out of date.** `progress.md` and this file had stopped being refreshed after Phase 5 (each PR only added its own entry). Both rewritten; the rule to refresh them in every task's PR is in `CLAUDE.md`, `.claude/rules/notion-and-docs.md` and the `open-and-merge-pr` skill.
- **No real (writing) run from GitHub, nothing orchestrating the run, the run and the sync started by hand:** resolved 5–6 Dec 2026. `scripts/run_daily.py` runs scrape, insights and Notion sync (PR #76), daily on GitHub Actions (PR #79); the first real run (manual, 6 Dec 07:54 UTC) wrote to the database and Notion. Monthly listing charts now fill from the daily runs.
- **"The scheduled run of 6 Dec 2026 never started":** it did start, 9 hours late (14:26 UTC), after the disable/enable test, as a real run that finished OK. The cause was GitHub's lateness, not the pause test (7.2.3, PR #82, 7 Dec 2026).
- **A paused Supabase project gives an unclear error:** tested 6 Dec 2026 (7.2.3, PR #82): the preflight fails with a hint to restore the project, nothing is written.
- **A Notion create that fails unclearly may still have made the card; field names checked only by hand:** the sync checks by ParuVendu id before creating (6.3, PR #77), and the field names are tested against a copy of the real schema (`tests/fixtures/notion_pipeline_schema.json`).
- **Delisted listings in the dashboard, the AI step and Notion:** the dashboard and the insight run read live listings only; a delisted listing's card is kept with a Delisted status (Phase 6).
- **The insight must follow any change to a listing, not only its price:** the fingerprint covers every fact the model sees, so any change regenerates (5.4.2, PR #70).
- **DVF+ API problems** (thin first-request retry budget, unexplained timeouts, counts never moving, comparing counts before a refresh): moot since 6 Dec 2026, the API is no longer used (sales come from Cerema's file, PRs #83 and #84). The first file load revised no stored sale and found 6 that Cerema had corrected or dropped.
- **RESOLVED 6 Dec 2026: 4.2.10 (October 2026 DVF release).** Loaded from Cerema's DVF+ PACA file instead of the API (see `decisions.md`, "Sales load from Cerema's files"). The API-based count check, `dvf_commune_counts` (migration 0007, applied on Supabase) and the API client are no longer needed: the table, the API code and `id_mutation` were removed in PR #84 (migration 0010, applied: checked 6 Dec 2026).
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
