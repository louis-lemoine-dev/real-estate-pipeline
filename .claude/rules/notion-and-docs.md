# Notion and project docs

## Notion
- Notion is the roadmap and documentation layer; GitHub is the source of truth for implementation. Notion is reached through the Notion MCP connection (`/mcp`).
- The roadmap is a database. List the steps of a phase with `notion-query-data-sources` on `collection://03650849-ad7e-82b6-b391-07ebe1cf26cb` (`SELECT "Step", "Status", … WHERE "Phase" = '…'`). Never rely on `notion-search` or a page's children to know what exists: a whole step (3.4) was once missed that way.
- Every completed task gets a write-up in the order **Context → What was done → What was learned**. Later corrections are appended after a `---` as "Amendment (date, PR #n)". Draft the content, and write it to Notion once Louis agrees.
- Creating roadmap rows and editing page content or any property through the MCP is allowed, Status and Scope included (Louis, 5 Dec 2026; before that he set them himself). After a task's merge, set its Status to Done, or another status if it fits better (Review, Waiting, Skipped), and fill Scope if it is empty, matching its parent step. Only set Status: the Done date is filled by a Notion automation. When it is unclear which item to touch, ask ("if I say 1.2, work on 1.2").
- Page content is stored with inline markup (`<b>`, `<code>`): fetch the page first so that an `old_str` matches the stored form. `insert_content` with `position: {type: end}` appends; `replace_content` replaces the whole body, so use it with care.
- Notion `alter column` drops `COMMENT` annotations: re-add field descriptions in the UI afterwards.

## Repo docs (`docs/`)
- `progress.md` is the cumulative log, `decisions.md` holds decisions with their reasons, `parking-lot.md` open and resolved items, `tools-and-gotchas.md` reference material, `project-context.md` stable background, `git-guide.md` the git reference (the Notion copy is separate), and the dashboard's `dashboard-*.md` and `design-system.md`.
- Update the right file at the time, in the task's own PR. A decision goes into `decisions.md` with its reason, not only into the chat.
- Adding a task's entry is not enough: in `progress.md` also refresh the "Last updated" date, "State in one paragraph", "Next steps" and the phase heading's status; in `parking-lot.md` move what the task settled to Resolved. Before asking for the merge, re-read those parts: they must describe `main` as it will be after the merge. (They went stale for a whole phase once, 5–6 Dec 2026, because each PR only appended.)
- When code, a script or a table is renamed or removed, search `docs/`, `.claude/` and `CLAUDE.md` for its name in the same PR.
- Status recaps to Louis are in plain English.
- Auto memory (`/memory`) is a supplement, not the record. Anything durable goes into `docs/` or these rules.
