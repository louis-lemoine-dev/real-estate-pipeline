"""apply_migration.py splits a file on ';', so a ';' inside a comment breaks it."""

from pathlib import Path

import pytest

MIGRATIONS = sorted((Path(__file__).parent.parent / "db" / "migrations").glob("*.sql"))
KEYWORDS = ("CREATE", "ALTER", "DROP", "INSERT", "UPDATE", "COMMENT", "GRANT")


@pytest.mark.parametrize("path", MIGRATIONS, ids=lambda p: p.name)
def test_every_statement_starts_with_sql(path):
    for statement in (s.strip() for s in path.read_text().split(";") if s.strip()):
        code = "\n".join(ln for ln in statement.splitlines() if not ln.strip().startswith("--"))
        if not code.strip():
            continue
        assert code.strip().upper().startswith(KEYWORDS), f"{path.name}: {statement[:60]!r}"
