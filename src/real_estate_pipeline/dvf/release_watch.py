"""Detect that Cerema may have published a new DVF+ release.

Cerema publishes DVF+ twice a year as files on its own download space, and data.gouv.fr only
links to that space. The one usable signal on data.gouv.fr is the dataset's `last_modified`
(the resources' dates change every time data.gouv's crawler re-reads the link, so they are
noise). It is a weak signal: it moves when the dataset page is edited as well as when a release
lands. So a change means "go and look at Cerema's download space", never "load now".

After a release has been loaded, update the two constants below to the new values.
"""

from datetime import datetime

import requests

DATASET_URL = "https://www.data.gouv.fr/api/1/datasets/dvf-open-data/"
DOWNLOAD_PAGE = "https://cerema.app.box.com/v/dvfplus-opendata"

# The release we have loaded, and the dataset's last_modified when we last looked.
LOADED_RELEASE = "DVF_PLUS_2026_2 (octobre_2026)"
DATASET_MODIFIED_SEEN = datetime.fromisoformat("2026-11-24T14:49:00.890000+00:00")


def parse_last_modified(dataset: dict) -> datetime:
    """The dataset's last_modified as a timezone-aware datetime; ValueError if absent."""
    value = dataset.get("last_modified")
    if not isinstance(value, str):
        raise ValueError("data.gouv.fr dataset has no last_modified: did the API change?")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError(f"last_modified has no timezone: {value!r}")
    return parsed


def fetch_dataset(url: str = DATASET_URL, timeout: float = 30) -> dict:
    """Read the data.gouv.fr dataset record (public JSON); raise on an HTTP error."""
    response = requests.get(url, timeout=timeout)
    response.raise_for_status()
    return response.json()


def release_report(current: datetime, seen: datetime = DATASET_MODIFIED_SEEN) -> tuple[bool, str]:
    """(changed, message). changed is True when the dataset was modified after `seen`."""
    if current > seen:
        return True, (
            f"The data.gouv.fr dataset 'DVF+ open-data' changed on {current.isoformat()} "
            f"(we last looked at {seen.isoformat()}, with {LOADED_RELEASE} loaded). "
            f"Check Cerema's download space for a newer release: {DOWNLOAD_PAGE}. "
            "If there is one, download the PACA (R93) CSV zip and load it with "
            "scripts/load_dvf_file.py, then update the constants in dvf/release_watch.py."
        )
    return False, (
        f"No change: the dataset was last modified {current.isoformat()}, "
        f"{LOADED_RELEASE} is the latest we know."
    )
