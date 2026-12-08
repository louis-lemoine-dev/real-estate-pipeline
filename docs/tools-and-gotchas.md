# Tools, commands and gotchas

_Last updated: 6 December 2026. Reference material: tooling in use, commands, and hard-won gotchas. Principles and rules are in `CLAUDE.md` and `.claude/rules/`._

## The twelve communes (Métropole Toulon Provence Méditerranée)

| Code | Commune | Sales stored (6 Dec 2026, by first commune listed) |
|---|---|---|
| 83034 | Carqueiranne | 3,274 |
| 83047 | La Crau | 3,967 |
| 83062 | La Garde | 6,271 |
| 83069 | Hyères | 18,811 |
| 83090 | Ollioules | 3,136 |
| 83098 | Le Pradet | 3,184 |
| 83103 | Le Revest-les-Eaux | 798 |
| 83126 | La Seyne-sur-Mer | 18,587 |
| 83129 | Six-Fours-les-Plages | 13,979 |
| 83137 | Toulon | 49,033 |
| 83144 | La Valette-du-Var | 6,522 |
| 83153 | Saint-Mandrier-sur-Mer | 2,601 |

Defined once in `dvf/communes.py` (`DEFAULT_COMMUNE_CODES`); the loader and the market queries accept only these. 54 more sales (130,217 in total) have a neighbouring commune listed first: stored, never returned.

## Commands

- Checks, all three before every PR: `poetry run pytest`, `poetry run ruff check .`, and project-wide `poetry run pyright` (matches CI; a scoped run hides errors). Ruff: line length 100, rules E/F/I/UP/B/SIM, target py312.
- Load DVF into Supabase from Cerema's file: `poetry run python scripts/load_dvf_file.py <zip> [commune codes] [--dry-run]` (about 15 seconds; see "Loading DVF from Cerema's file" below). Safe to re-run: unchanged rows are left alone.
- Scrape ParuVendu into Supabase (all of Toulon, by price band): `poetry run python scripts/scrape_paruvendu.py [--dry-run]`. The real run writes to the database (ask Louis first); `--dry-run` writes nothing. Safe to re-run. About 53 requests, 2 minutes. It refuses to write below 85% of the site's own total.
- Apply a migration: `poetry run python scripts/apply_migration.py db/migrations/<file>.sql`. The script splits the file on every `;`, so a semicolon inside a migration comment can break it (a `;` at the very end of a comment line is harmless).
- Scratch scripts: `scratch/scratch_*.py` (gitignored, never collected by pytest), run with `poetry run python`, read-only unless they write and clean up after themselves.
- Run the dashboard: `poetry run streamlit run dashboard/app.py` **from the repo root** (Streamlit reads `.streamlit/config.toml` from the folder it is started in, so the theme is lost if started elsewhere). It opens http://localhost:8501; Ctrl+C stops it. It answers only on this computer (`server.address = "localhost"`). It only reads the database.
- Check the running app without a browser (Streamlit agent API, from the Streamlit skill): `poetry run streamlit run dashboard/app.py --server.headless=true --server.address=127.0.0.1 --server.port=8765 --server.enableAgentApi=true`, then `POST http://127.0.0.1:8765/_stcore/agent/interact` with `{}` (then `{"session_id": ..., "page": "<url_path>"}` to change page). Pass the flag on the command line only, never in `config.toml`.
- Streamlit agent skill (Claude Code reads it as `/developing-with-streamlit`): `poetry run streamlit skills --yes` links `.agents/skills/` and `.claude/skills/` to the skill bundled in the installed Streamlit (gitignored). Re-run it after rebuilding `.venv` or upgrading Streamlit if the links break. Its advice never overrides `CLAUDE.md`.

- Screenshot the running app (Playwright, installed in a scratch virtual environment outside the project, with Chromium and WebKit): `<venv>/bin/python scratch/scratch_shot.py "" asking_prices asking_vs_sold` (gitignored script; `WAIT_MS=12000` for the slow page 1 commune chart). Check Safari layout with WebKit, not only Chromium.
## Pausing and resuming the daily run (7.2.3, checked 5 to 7 Dec 2026)

- **Pause:** GitHub, Actions tab > "Daily run" (left list) > "..." (top right) > Disable workflow. **Resume:** same place, Enable workflow. Nothing is rebuilt and the secrets stay. The same switch through the API: `PUT repos/<owner>/<repo>/actions/workflows/daily-run.yml/disable` (or `/enable`); the state reads `disabled_manually`, then `active`.
- **Pause the watchdog too:** with the daily run off, healthchecks.io gets no check-in and emails "down" after a day plus the grace time (about 12 hours). Pause the check there (healthchecks.io > the check > Pause) when pausing on purpose; a ping resumes it, so the first run back un-pauses it (unless the check's "manual resume" option is on).
- **While paused the "Run workflow" button does not work either:** GitHub refuses it ("Cannot trigger a 'workflow_dispatch' on a disabled workflow"). Enable first, then test with a dry run.
- **No catch-up after a resume:** missed days are not run; the next run is the next 05:17 UTC.
- **First run back after a long pause:**
  - Listings that disappeared during the pause are marked gone with that day's date, not the day they really went, so their days on market are too long.
  - Listings that appeared during the pause all get an insight at once; the $1 per-run cap spreads them over a few runs (reaching the cap is a warning, not a failure).
  - The scrape's safety check compares today's total with the stored live total (it stops below half), so a pause alone does not trip it.
  - If Supabase paused itself (free plan, about a week without use), the run stops before reading anything, with "The database did not answer. If the Supabase project is paused ... restore it in the Supabase dashboard, then start the run again". Restore the project (Supabase dashboard), then press Run workflow.
- **GitHub starts the scheduled run late, not at 05:17 sharp:** 9 hours late on 6 Dec 2026, almost 12 hours late on 7 Dec. The time is "not before". A manual run from the Actions tab starts at once. The healthchecks.io check needs an allowed delay of about 12 hours.
- **GitHub disables the schedule itself after 60 days without activity in a public repo.** Re-enable it the same way.

## Tools and resources

- **Supabase:** project ref in `CLAUDE.local.md` (the repo is public, so it stays out of tracked files), region `eu-central-2` (Zurich), Session pooler. MCP connector scoped read-only with the custom URL `https://mcp.supabase.com/mcp?project_ref=<project-ref>&read_only=true` (the directory connector grants org-wide access with no way to restrict it). It supports `list_tables` (`verbose=True` for full column metadata) and `execute_sql` for SELECT queries; it cannot write. Writes go through the project's own committed scripts.
- **Notion MCP tools:** `notion-search`, `notion-fetch` (page ID or full URL), `notion-update-page` (`replace_content` replaces the whole body; `insert_content` with `position: {type: end}` appends), `notion-create-pages`, `notion-query-data-sources`, `notion-move-pages`, `notion-update-data-source`.
- **GitHub CLI (`gh`):** repo creation, PR management, branch protection, run log inspection.
- **CI:** three parallel jobs (Ruff, Pyright, pytest) on push and PRs to `main`; `actions/checkout@v7`, `actions/setup-python@v7`, `actions/cache@v5`. Branch protection on `main`: all three checks required, `enforce_admins: true`, no force pushes, branch must be up to date, 0 mandatory approvals.
- **DVF+ API (no longer used, code removed 6 Dec 2026):** `apidf-preprod.cerema.fr` was a beta/preprod endpoint with real unreliability (timeouts, 502s, no October 2026 data). The load now reads Cerema's file instead (see `decisions.md`).
- HackerRank is used for Python practice alongside each roadmap phase.

## Technical gotchas

- Pyright `exclude` replaces the defaults entirely rather than extending them: re-add standard defaults (e.g. `.venv`) explicitly, or the type checker hangs crawling the venv.
- Never use `is True` / `is False` against pandas values: use truthy / `not` checks (`numpy.bool_` is not Python's `bool`).
- `gh api -f` always serialises as strings: use `gh api --input -` with a heredoc for booleans and integers.
- `Protego.can_fetch` takes `(url, useragent)`, the reverse of `urllib.robotparser`'s `(useragent, url)`.
- `rooms` from DVF's bucketed fields needs exactly one bucket = 1, all others = 0, AND `nblocmut == 1`; otherwise `None`. A value of 5 means "5 or more".
- `.where(pd.notna(df), None)` silently leaves NaN in a float64 column: cast to object first so a missing value reaches Postgres as NULL (SQLite binds NaN as NULL by itself, so only a pure test catches a leak).
- A literal `%` in a raw SQL string breaks under psycopg; wrap it in `text()`.
- Any ParuVendu search serves at most 5 pages of 30, sorted by last update (`dateMiseAJour|desc`); a page past the end answers 404 (with some cards in it). The public pages accept `px0`/`px1` (price, both ends included), `nbp0`/`nbp1` (rooms), `sur0`/`sur1` (surface) and `ddlTri`/`ddlOrd` (sort); the total is in `div.nbannonces` ("781 annonces"), and a search with no result says "Aucune annonce ne correspond". robots.txt disallows `/immobilier/annonceimmofo/` and `/immobilier/annoncefo/`: read only `/immobilier/vente/` pages.
- ParuVendu photos: each card holds 2 to 6 links on `img.paruvendu.fr/media_ext/...` (the proxy has no robots.txt, 404), with the width in the link (`w=320`; `w=1000` works, cached 90 days). The first card of a page leaves its main `<img>` as a placeholder (`transparent_1x1.png`) and sets the real link in an inline script (`imageElement.src = '...'`). A card with no photo shows `novisu-320x200.jpg`. The last slide is blurred in CSS (`blur-sm`) but is a real photo. Do not take the `imgPart` / `imgOffice` images (seller logo) for photos.
- Python reuses cached compiled code when a file keeps the same size and mtime (whole seconds): a hand mutation check can wrongly report a same-size mutant as killed. Delete the `.pyc` files and set `PYTHONDONTWRITEBYTECODE=1` for mutation runs.
- pytest collects any `*_test.py` / `test_*.py` it finds and runs top-level code on import: hence `testpaths = ["tests"]` (PR #23) and the `scratch_*.py` naming.
- Small samples do not generalise: conclusions drawn from 6–7 items (e.g. the `lazyload_bloc` filter) can be wrong at full scale, and a NOT NULL on a source-derived column needs the full dataset behind it, not 200 rows (the null-price lesson, PR #25).
- Free-tier Supabase pauses after about a week of inactivity (it happened three times, the last on 2 Dec 2026; the dashboard then shows a "database is not reachable" message instead of crashing) and must be restored from the dashboard. Data and schema come back intact, but while it is paused or still loading the read-only connector fails with "Database is possibly not accessible at the moment", and a query run too early can look like "no tables".
- Streamlit puts only the app's own folder (`dashboard/`) on the import path, not the repo root, so dashboard modules import each other as siblings (`import data_access`). Pyright (`extraPaths`) and pytest (`pythonpath`) are told about `dashboard/` in `pyproject.toml`.
- Streamlit pages go in `dashboard/app_pages/`, never `pages/`: a `pages/` folder switches on Streamlit's older automatic menu, which clashes with `st.navigation`.
- `AppTest.from_file` resolves a relative path against the test file, not the repo root: pass an absolute path. Clear `st.cache_resource` and `st.cache_data` between tests, or an engine or result from one test leaks into the next.
- `pd.Timestamp("...")` is typed as `Timestamp | NaTType`: Pyright refuses it where a `Timestamp` is expected. Check `isinstance` inside a small helper that returns `pd.Timestamp`; a module-level `assert` does not narrow the type inside other functions.
- Streamlit's agent API takes the labels people see, not the values behind them: `{"sold_commune": "Saint-Mandrier-sur-Mer"}`, not the code `83153` (a code gives HTTP 400 `invalid_value`). In the headless tester, `app.warning` counts the sidebar too: use `app.main.warning` for the main area.
- In a hand mutation script, copy the search text from the file after `ruff format`: the formatter reflows long lines, and a stale search text stops the script (nothing is changed, but the remaining mutants do not run).
- Streamlit's "install the Watchdog module" message at startup is optional (it only makes the app reload on code changes).
- Merging can be refused with green checks if `main` moved: `gh pr update-branch <number>`, then re-check and merge (never `--admin`).
- Notion `alter column` drops `COMMENT` annotations: field descriptions must be re-added in the UI afterwards.
- VS Code/Poetry: if VS Code says no interpreter is selected, pick the Poetry one (`.venv`), not the bare pyenv 3.12.4. Picking pyenv rewrites `.vscode/settings.json`, a tracked file: never commit it (use `git add src tests`, not `git add -A`).

- Streamlit layout (1.67): every markdown block has a hidden `margin-bottom: -16px` that pulls an HTML block into the next element (cancelled in `dashboard/ui.py`); `st.html` strips SVG (use markdown for drawings); Altair charts get the page colour as background unless the chart sets `configure(background=...)`; Safari ignores `scrollbar-gutter`, so the sidebar's padding is fixed in the stylesheet. In the headless tester, `st.html` blocks are read with `app.get("html")`, markdown with `app.markdown`.

## Terminal and macOS gotchas (learned 3–8 Nov 2026)

- zsh: an unquoted glob such as `--include=*.py` fails with "no matches found" and searches nothing, which looks like a clean result. Quote it (`--include="*.py"`) and check that the command actually ran.
- macOS `sed` needs an empty backup suffix: `sed -i '' 's/old/new/g' file`.
- `git commit` without `-m` opens vim. Leave it with `Esc` then `:wq` (save) or `:q!` (abort). Always use `git commit -m "message"`.
- After `gh pr merge --squash --delete-branch`, an SSH drop can leave the local `main` behind even though the PR merged: run `git pull origin main`.
- Pushing needs the SSH key unlocked (passphrase prompt otherwise); under Claude Code it must be loaded in ssh-agent or the macOS Keychain.
- The Claude Code guard hook (`.claude/hooks/guard-git.sh`) reads the whole command text, so a command line containing phrases like the forbidden `git add` forms or the admin merge flag is blocked even inside a commit message or PR text. Put such text in a file (`git commit -F`, `gh pr create --body-file`).

## Notion gotchas

- Page content is stored with inline markup (`<b>`, `<code>`): an `old_str` for `update_content` must match the stored markup, not the plain-text rendering. Fetch the page first to see its literal form.
- For an authoritative list of steps, query the roadmap database (`notion-query-data-sources` on its `collection://` URL with `SELECT "Step", "Status", ... WHERE "Phase" = '...'`). Relying on `notion-search` or a parent page's children once hid a whole step (3.4).

## Loading DVF from Cerema's file (6 Dec 2026)
- Download `DVF_PLUS_<year>_<n>_CSV_R093_ED<..>.zip` (region 93, PACA, about 142 MB) from Cerema's open-data page (cerema.app.box.com/v/dvfplus-opendata, then the latest release folder, csv, R93). Then: `poetry run python scripts/load_dvf_file.py <zip> --dry-run` (reads, writes nothing), then without `--dry-run` to load. Safe to re-run.
- The CSV is `|`-separated, no quoting, one row per sale, `valeurfonc` empty when the price is missing, `vefa` the text "True"/"False". Reader: `dvf/cerema_file.py`.
- `apply_migration.py` splits a file on every `;`, comments included. Never put a `;` in a migration comment (`tests/test_migration_files.py` checks it).
- A script that lives only on a feature branch cannot be run from `main`: run it from a worktree with `PYTHONPATH=<worktree>/src`.
