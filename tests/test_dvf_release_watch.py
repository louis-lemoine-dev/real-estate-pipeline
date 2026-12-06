"""The release watch: pure decision logic, plus the script's exit codes with a fake fetch."""

from datetime import UTC, datetime

import pytest
import requests

from real_estate_pipeline.dvf import release_watch
from real_estate_pipeline.dvf.release_watch import (
    DATASET_MODIFIED_SEEN,
    parse_last_modified,
    release_report,
)


def test_same_date_is_no_change():
    changed, message = release_report(DATASET_MODIFIED_SEEN)
    assert changed is False and "No change" in message


def test_later_date_is_a_change_and_names_the_next_step():
    changed, message = release_report(datetime(2027, 4, 20, tzinfo=UTC))
    assert changed is True
    assert "cerema.app.box.com" in message and "load_dvf_file.py" in message


def test_earlier_date_is_not_a_change():
    assert release_report(datetime(2026, 1, 1, tzinfo=UTC))[0] is False


def test_parse_reads_the_real_data_gouv_format():
    parsed = parse_last_modified({"last_modified": "2026-11-24T14:49:00.890000+00:00"})
    assert parsed == DATASET_MODIFIED_SEEN


@pytest.mark.parametrize(
    "bad", [{}, {"last_modified": None}, {"last_modified": "2026-11-24T14:49:00"}]
)
def test_parse_refuses_missing_or_naive_dates(bad):
    with pytest.raises(ValueError):
        parse_last_modified(bad)


def _run(monkeypatch, fetch):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parent.parent / "scripts" / "check_dvf_release.py"
    spec = importlib.util.spec_from_file_location("check_dvf_release", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "fetch_dataset", fetch)
    return module.main()


def test_script_exit_codes(monkeypatch, capsys):
    same = {"last_modified": release_watch.DATASET_MODIFIED_SEEN.isoformat()}
    newer = {"last_modified": "2027-04-20T10:00:00+00:00"}
    assert _run(monkeypatch, lambda: same) == 0
    assert _run(monkeypatch, lambda: newer) == 1

    def down():
        raise requests.ConnectionError("boom")

    assert _run(monkeypatch, down) == 1
    assert "could not run" in capsys.readouterr().out
    assert _run(monkeypatch, lambda: {}) == 1
