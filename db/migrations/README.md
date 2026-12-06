# Database migrations

Numbered SQL files, applied in order by hand with:

```
poetry run python scripts/apply_migration.py db/migrations/<file>.sql
```

Never from the Supabase dashboard. The script runs a file in one transaction and splits it on every `;`, so no semicolon inside a comment (a test guards this).

**0007 is missing on purpose.** It created `dvf_commune_counts`, a table for a monthly DVF API check that was replaced by loading Cerema's file before it shipped (PR #81, closed unmerged). It was applied once on Supabase, then dropped by 0010.
