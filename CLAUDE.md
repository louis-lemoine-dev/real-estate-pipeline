# Real Estate Pipeline & AI Insights

Solo portfolio project and a real home-buying tool for the Toulon/Var area. It scrapes ParuVendu listings and loads DVF transactions into Supabase (Postgres), makes AI investment insights grounded in DVF comparables, syncs them one way into Notion, runs daily on GitHub Actions, and has a public Streamlit dashboard (V1 complete, 6 Dec 2026). Python 3.12, Poetry, SQLAlchemy + psycopg v3, pandas, pytest, Ruff, Pyright, GitHub Actions CI. Repo: `louis-lemoine-dev/real-estate-pipeline`. Notion holds the roadmap and the task write-ups; this repo holds the code and the context files.

## Start of every session
1. Read `docs/progress.md` (state and Next steps), then tell Louis in plain English where we are and what the next step is. No step numbers, function names or jargon in that recap.
2. Read on demand: `docs/decisions.md` (why choices were made: do not re-litigate them), `docs/parking-lot.md` (open items), `docs/tools-and-gotchas.md` (commands, communes, gotchas), `docs/project-context.md` (stable background), `docs/git-guide.md`.
3. Detailed rules are in `.claude/rules/`: `git-workflow`, `testing-and-quality`, `python-and-data`, `notion-and-docs`.

## How to work with Louis
- **Design before code.** For anything non-trivial, use Plan mode: propose the approach, state the trade-offs, wait for his confirmation, then build.
- **One step at a time, confirm before proceeding.** Give a decisive recommendation (he wants advice, not open-ended questions) and flag trade-offs explicitly instead of silently picking defaults.
- **Verify, don't assume.** Check library behavior, API behavior, versions, URLs, file contents and the roadmap's real structure with real tools. Say plainly what you checked and what you did not.
- **Ask when the scope is ambiguous:** "if I say 1.2, work on 1.2". Never guess which Notion item, task or file to touch.
- **Flag real consequences.** Louis defers to technical recommendations where he lacks experience, but engages when a decision has lasting effects (making the repo public, schema changes, anything hard to undo). Name those consequences before he decides.
- **Honest over agreeable.** Push back, with reasons, when something looks wrong. He verifies claims and asks "why" before accepting.
- **Teach directly** in genuinely new territory: why before how, no Socratic quizzing.
- **Louis is a beginner.** Plain words, and say what each step is for. Ask questions whenever something is unclear (Louis wants them: they confirm Claude understood), with no limit per message. When something goes wrong, first explain in plain terms what happened and that nothing is lost, then give the next step. Parallel threads orchestrated by the project chat are welcome, one task per thread; inside a thread, give one instruction at a time.
- **Plan across dependencies** before implementing: note which sub-tasks are parallel and which sequential.
- When Louis must do something himself (restore the Supabase project, enter a passphrase, run a long command), state it as its own explicit numbered step, never buried in prose.
- He writes English with occasional French: reply in the language of his message.

## Commands (always through Poetry)
- Before every PR, all three: `poetry run pytest`, `poetry run ruff check .`, `poetry run pyright` (Ruff and Pyright project-wide, as CI runs them). Format before committing: `poetry run ruff format .` (CI checks the whole repo, `dashboard/` included).
- Scripts and scratch files: `poetry run python <script>`. Scratch files are `scratch/scratch_*.py` (gitignored).
- The DVF load writes to Supabase, from Cerema's downloaded file (about 15 seconds): `poetry run python scripts/load_dvf_file.py <zip> [--dry-run]`. Ask Louis to run it in his own terminal. Steps and the monthly release check are in `docs/tools-and-gotchas.md`.
- Project skills (`.claude/skills/`): `/new-task`, `/open-and-merge-pr`, `/mutation-check`, `/notion-task-page`. Only Louis can start them by typing them; when he has not, read the matching `SKILL.md` and follow its steps anyway (project threads never get them started).

## Hard rules
- Never work or commit on `main`. Before editing any file: `git status`, then `git switch -c <prefix>/<name>`, with a prefix from `.claude/rules/git-workflow.md`, from an up-to-date `main`, and show Louis the result.
- Never merge a PR without Louis's explicit confirmation in the current session. Never use `--admin`, never force-push `main`; force-push only your own feature branch, and only after Louis explicitly agrees. Never `git add -A` or `git add .` (name the paths: `git add src tests scripts docs`).
- Never read, print or commit `.env`; never commit `.vscode/settings.json`.
- This repo is public: no credentials, Supabase project ref, personal data or anything private in tracked files. Private notes live in `CLAUDE.local.md` (gitignored).
- Anything that writes to Supabase (migrations, load runs, scratch scripts that write) needs Louis's go at that moment, and scratch scripts must clean up after themselves. The Supabase MCP connector is read-only.
- The Notion roadmap may be changed through the MCP (Louis, 5 Dec 2026): create rows, write page content, and set Status, Scope and the other columns. When a task is merged, set its row to Done (or a status that fits better). Done, the date, is filled by a Notion automation when Status becomes Done: never set it by hand.

## Order of work for every task (agreed with Louis, 20 Nov 2026; reordered 3 Dec 2026)
One task = one branch = one PR, and only one branch is open at a time. Never start the next task, or open a second branch, before every step below is done.
1. **Code** on the task's branch. Run all the checks (pytest, ruff, pyright) and the mutation and real-system checks that apply.
2. **PR:** push, open the PR, wait for green checks, and summarise the diff for Louis in plain words (`/open-and-merge-pr`, which stops before the merge).
3. **Notion write-up:** draft it in the chat, Louis approves, then write it to the page (`/notion-task-page`). It names the PR ("PR #n"), not "merged".
4. **Notes, on the same branch** (stale docs are unacceptable, Louis, 6 Dec 2026). `docs/progress.md`: add what was built and learned, and that the write-up is on Notion, under the right phase heading, AND refresh the shared parts: the "Last updated" date, "State in one paragraph", "Next steps" and the phase heading's status. `docs/parking-lot.md`: add what is left open and move what the task settled to Resolved, with the outcome. `docs/decisions.md` for any decision made. Then search `docs/`, `.claude/` and this file for any name the task changed or removed, and fix what is now wrong. Push, and wait for green checks again.
5. **Merge** only after Louis's explicit yes, then set the task's roadmap row to Done (and fill Scope if empty).
6. **Only then** propose the next task, and say in one sentence what it is.

## Keeping the context current
- The Notion write-up and the notes are both done before the merge (steps 3 and 4), so `main` always records the finished task, write-up included. If the code changes after the write-up, append an amendment to the page. Do not use the chat-context-handoff skill in this repo; this routine replaces it.
- Add a rule to this file or to `.claude/rules/` when Louis corrects the same thing twice. Keep this file under about 150 lines; notes meant only for humans go in HTML comments.

## Compact instructions
When compacting, keep: the current task and branch, the agreed design and decisions, commands already run with their real results, files changed so far, and anything Louis asked to remember. Re-read `docs/progress.md` afterwards.
