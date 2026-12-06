# Real Estate Pipeline & AI Insights

[![CI](https://github.com/louis-lemoine-dev/real-estate-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/louis-lemoine-dev/real-estate-pipeline/actions/workflows/ci.yml)
[![Daily run](https://github.com/louis-lemoine-dev/real-estate-pipeline/actions/workflows/daily-run.yml/badge.svg)](https://github.com/louis-lemoine-dev/real-estate-pipeline/actions/workflows/daily-run.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

A data pipeline I built to buy my first home around Toulon (Var, France). Every morning it scrapes
the asking prices of listings, compares them with **130,000 real sold prices** from the French
state's DVF records, asks Claude for an investment opinion grounded in those comparable sales, and
drops the result into the Notion board I use to triage properties. A bilingual (FR/EN) Streamlit
dashboard sits on top of the same data, and you can try it live:
**[toulon-market.streamlit.app](https://toulon-market.streamlit.app/?lang=en)**.

It is a real tool I use, built solo, and a showcase of data engineering with an AI step that is
**checked and costed**, not just called.

<p align="center">
  <a href="https://toulon-market.streamlit.app/?lang=en"><img src="docs/images/01-sold-prices.png" alt="Toulon Market dashboard: sold prices" width="900"></a>
</p>

## Dashboard tour

Live at [toulon-market.streamlit.app](https://toulon-market.streamlit.app/?lang=en) (it sleeps after
12 hours without a visitor: one click wakes it). Screenshots below are from 6 Dec 2026.

| Asking prices | Asking versus sold |
| --- | --- |
| [![Asking prices](docs/images/02-asking-prices-full.png)](docs/images/02-asking-prices-full.png) | [![Asking versus sold](docs/images/03-asking-vs-sold-full.png)](docs/images/03-asking-vs-sold-full.png) |

| Check a price | Same page in French |
| --- | --- |
| [![Check a price](docs/images/04-check-a-price-full.png)](docs/images/04-check-a-price-full.png) | [![Prix de vente](docs/images/05-sold-prices-fr.png)](docs/images/05-sold-prices-fr.png) |

## What it does

- **Scrapes ParuVendu** for Toulon listings, politely (robots.txt respected), and tracks each
  listing over time: first seen, price changes, withdrawn from the site.
- **Loads DVF sales** (Cerema's DVF+ file, 12 communes of the Toulon metropolitan area, 2014 to
  mid-2026) into Postgres.
- **Generates an AI insight** for listings that match fixed investment criteria (a studio in Toulon
  at or under 3,000 €/m²): verdict, strengths and weaknesses, suggested action. The model reads the
  listing text and photos plus the real comparable sales; the numbers (median, range, gap) are
  computed in code, never by the model.
- **Syncs to Notion** one way: one card per listing, updated in place, never duplicated.
- **Shows it all in a dashboard** ([live](https://toulon-market.streamlit.app/?lang=en)): sold
  prices, asking prices, asking versus sold and a "check a price" tool.
- **Runs itself** on GitHub Actions every day, with failure alerts and a missed-run watchdog.

## Architecture

```mermaid
flowchart LR
    PV[ParuVendu<br/>listings] -->|daily scrape| SCR[Scraper + diff<br/>new / changed / gone]
    CE[Cerema DVF+ file<br/>sold prices] -->|twice a year| DVF[DVF loader]
    SCR --> DB[(Supabase<br/>Postgres)]
    DVF --> DB
    DB --> CMP[Comparable sales<br/>median, range, gap]
    CMP --> LLM[Claude Sonnet 5.5<br/>listing + photos + comparables]
    LLM --> CHK[Answer checker<br/>validate, correct, refuse]
    CHK -->|append-only| DB
    DB --> SYNC[Notion sync<br/>create or update cards]
    SYNC --> NOTION[Notion board]
    DB --> DASH[Streamlit dashboard<br/>FR / EN]
    GHA{{GitHub Actions<br/>daily 05:17 UTC}} -.runs.-> SCR
    GHA -.runs.-> LLM
    GHA -.runs.-> SYNC
    GHA -.alerts.-> HC[Failure email +<br/>healthchecks.io]
```

One command runs the daily chain (`scripts/run_daily.py`): a preflight check, then scrape, insights,
Notion sync. A failed scrape stops the run so no money is spent on stale data. A failed Notion sync
never loses an insight that was already paid for.

## Tech stack

| Area | Choice |
| --- | --- |
| Language and tooling | Python 3.12, Poetry, Ruff, Pyright, pytest |
| Data | pandas, SQLAlchemy, psycopg 3, Supabase (Postgres, Zurich) |
| Scraping | requests, BeautifulSoup, Protego (robots.txt) |
| AI | Anthropic API (Claude Sonnet 5.5, structured JSON output, image inputs) |
| Dashboard | Streamlit 1.67, custom CSS and an i18n layer (FR/EN) |
| Integration | Notion API, plain `requests` client |
| Automation | GitHub Actions (CI, daily run, monthly DVF release check), healthchecks.io |

## Key design decisions

The full log, with reasons and the alternatives rejected, is in [`docs/decisions.md`](docs/decisions.md).
The ones I would defend in an interview:

- **Diff-aware ingestion, not delete-and-reload.** Each scrape is classified as new, changed or
  unchanged, so price history is kept as an append-only event log and the AI is never called twice
  for the same listing. Delisting needs two consecutive misses, because a search shows only part of
  the market and "gone" is not "sold".
- **The model judges, code computes.** Medians, ranges and gaps are calculated in SQL and pandas
  with the same rules as the dashboard, so the insight and the dashboard can never disagree. The
  model only returns a verdict, reasons and an action from fixed lists.
- **Every model answer is checked before it is stored.** A validator refuses malformed answers,
  corrects a neighbourhood that is not on the list, drops a "quote" that is not word for word in the
  listing, and forces "cannot judge" when the sales sample is small. Listing text and photos are
  treated as untrusted input.
- **Model chosen by experiment.** 117 calls (3 models, 13 studios, 3 runs each, $3.05) compared
  consistency, photo reading and cost. Sonnet gave the same verdict on every run for every studio at
  about 2.4 cents a listing; the smaller model contradicted itself, the larger one cost twice as much.
- **Regenerate only when something changed.** An insight is keyed by a fingerprint of the listing
  facts, description, photos and sales figures. A third run over 13 unchanged studios cost $0.
  Insights are append-only, and failed attempts are stored and capped at three.
- **Stable keys for sold prices.** Cerema renumbers sale ids with each release, so sales are keyed
  by the stable `idmutinvar` and reloaded from the official file; reloads change nothing that has not
  changed (0 inserted, 0 updated on a repeat).
- **Spending guard.** Each run has a dollar cap, checked before every call against a worst-case
  estimate. The first real run of 13 studios cost 31 cents.
- **Honest labels.** Medians always come with their sample size and a small-sample flag, and the
  dashboard says plainly that a "live" listing is not certain to still be for sale.

## Results

- **130,217** sold-price records for 12 communes, loaded and verified against the source file
  (99.995% match on the overlap with the earlier API load).
- **About 780** live Toulon listings tracked daily; the scrape of all price bands takes about two
  minutes on a GitHub runner.
- **13** listings currently match the investment criteria; all 13 have an insight (8 "attractive",
  5 "fair"), each 3% to 24% below the comparable median, for **31 cents** in total.
- **1,652 tests**, Ruff and Pyright clean on every PR, many protected logic tests mutation-checked
  by hand (a deliberately broken line must make a test fail).
- Over 80 pull requests, each one task, with a written Notion write-up per task.

## Run it yourself

You need Python 3.12, [Poetry](https://python-poetry.org/), a Postgres database (the project uses a
free Supabase one) and, for the full chain, Anthropic and Notion API keys.

```bash
git clone https://github.com/louis-lemoine-dev/real-estate-pipeline.git
cd real-estate-pipeline
poetry install
cp .env.example .env          # then fill in DATABASE_URL, ANTHROPIC_API_KEY, NOTION_API_KEY
poetry run pytest             # tests need no database or keys
```

| Goal | Command |
| --- | --- |
| Create the tables | `poetry run python scripts/apply_migration.py db/migrations/<file>.sql` |
| Load sold prices (download the PACA DVF+ file from Cerema first) | `poetry run python scripts/load_dvf_file.py <file.zip> --dry-run` |
| Daily chain, read only | `poetry run python scripts/run_daily.py --dry-run` |
| Daily chain, for real (writes, calls the API, capped at $1 by default) | `poetry run python scripts/run_daily.py --max-cost 1` |
| Dashboard | `poetry run streamlit run dashboard/app.py` |

On GitHub, add `DATABASE_URL`, `ANTHROPIC_API_KEY` and `NOTION_API_KEY` as repository secrets (and
optionally `HEALTHCHECK_URL`); `.github/workflows/daily-run.yml` does the rest. More commands and
gotchas are in [`docs/tools-and-gotchas.md`](docs/tools-and-gotchas.md).

## Repository map

```
src/real_estate_pipeline/
  paruvendu/   scraper, parser, diff, insert, price events, delisting
  dvf/         Cerema file reader, cleaning, loader, release watch
  analysis/    sold-price and asking-price statistics, price check
  insights/    criteria, comparables, prompt, model call, answer checker, storage, run
  notion/      API client, card mapping, sync
  pipeline.py, monitoring.py   the daily chain, run summary and watchdog
dashboard/     Streamlit app (4 pages, FR/EN)
db/migrations/ numbered SQL migrations
scripts/       command-line entry points
tests/         pytest suite (fixtures are real saved pages and files)
docs/          progress log, decisions, design notes
```

## Notes and limits

- It covers the Toulon area only, and the investment criteria are one fixed profile by design.
- Asking prices come from a scrape of one public site that exposes only part of its results;
  the code respects its robots.txt and no listing data is stored in this repository.
- The AI opinion supports a decision, it does not make one: it sees the whole town's sales, not the
  neighbourhood, and cannot judge a flat's condition beyond what the photos show.

## About

Built by [Louis Lemoine](https://github.com/louis-lemoine-dev), working with Claude Code as a
pair-programming partner (the working rules are in [`CLAUDE.md`](CLAUDE.md) and `.claude/`).

Released under the [MIT license](LICENSE).
