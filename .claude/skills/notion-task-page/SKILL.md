---
name: notion-task-page
description: Draft and, after my approval, write the Notion write-up for a task whose PR is open, before its merge.
disable-model-invocation: true
argument-hint: <task name or number>
---

Write the Notion write-up for this task: $ARGUMENTS

Follow .claude/rules/notion-and-docs.md (collection, format, gotchas).

1. Find the task in the roadmap collection with notion-query-data-sources (see the rules file for the collection id). If several tasks match, list them and ask me which.
2. Gather the facts: the task's open PR (`gh pr view <n>`, `gh pr diff <n>`), `git log main..HEAD`, the checks run in this session, and docs/progress.md for context. The write-up comes before the notes and the merge (order of work in CLAUDE.md), so name the PR ("PR #n") and do not call it merged. Do not invent anything; if a fact is missing, ask me.
3. Draft the page in the format Context, What was done, What was learned, in plain English. If the page already has content, add amendments after a `---` line instead of rewriting.
4. Show me the full draft in the chat and wait for my approval.
5. After approval, write it to the Notion page. Once the PR is merged, set the task's Status to Done (or whatever fits better) and its Done date, and update the parent step if all its tasks are finished.
6. Confirm what was written and give me the page title. Then remind me that the notes come next, on the same branch, and that they record that the write-up is done.
