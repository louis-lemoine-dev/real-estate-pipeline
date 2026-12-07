---
name: open-and-merge-pr
description: Run the three checks, push, open the PR, wait for CI, show the diff; after the Notion write-up and the notes, wait for my explicit go before merging.
disable-model-invocation: true
argument-hint: [pr title]
---

Open a pull request for the current branch and, only with my explicit confirmation, merge it. PR title (optional): $ARGUMENTS

Follow .claude/rules/git-workflow.md and .claude/rules/testing-and-quality.md.

1. Run `git branch --show-current`. If it is main, stop: we never work on main.
2. Run `git status`. If there are uncommitted changes, stop and show me; do not commit for me unless I say so.
3. Run the checks one by one and show the real results: `poetry run ruff check .`, `poetry run ruff format --check .`, `poetry run pyright`, `poetry run pytest`. If any fails, stop and explain; do not push.
4. Push with `git push -u origin HEAD`.
5. Write the PR description to a file in the scratchpad (what changed and why, in plain English), then `gh pr create --base main --title "<title>" --body-file <file>`. If no title was given, derive one from the commits, lowercase type prefix, under 72 characters.
6. Run `gh pr checks <number> --watch` and report the result.
7. Run `gh pr diff <number>` and summarise it for me in plain English: files touched, anything surprising.
8. STOP here. The merge comes later, after two steps on this same branch (order of work in CLAUDE.md): the Notion write-up (`/notion-task-page`) and the notes. The notes are: the task's entry in `docs/progress.md` (saying the write-up is on Notion) AND a refresh of its "Last updated" date, "State in one paragraph", "Next steps" and the phase heading's status; `docs/parking-lot.md` (new open items, and settled ones moved to Resolved); `docs/decisions.md` for any decision; and any doc, rule or skill that names something this PR changed or removed. Remind me of them if they are not done yet.
9. Once the notes are committed and pushed: run `gh pr checks <number> --watch` again and `gh pr diff <number> --name-only`, and tell me the result. If `docs/progress.md` and `docs/parking-lot.md` are not in the list, stop: the notes are missing. Re-read the state paragraph and Next steps: they must describe `main` as it will be after this merge.
10. Then ask me for an explicit confirmation to merge. Never merge on my earlier approval of other things. A confirmation counts only if I give it in this session after seeing the diff and green checks.
11. After I confirm: `gh pr merge <number> --squash --delete-branch`. Never use the admin override. If main moved and the PR is behind, run `gh pr update-branch <number>`, wait for the checks again, and ask me again.
12. Afterwards: `git switch main`, `git pull`, `git status`, `git log --oneline -3`. Then propose the next task in one sentence.
