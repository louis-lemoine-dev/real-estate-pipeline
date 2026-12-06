"""
Monthly check: has Cerema possibly published a new DVF+ release? (roadmap 7.3)

Exit code 0: nothing new. Exit code 1: the dataset changed (go and look) or the check itself
failed (data.gouv.fr unreachable or its answer changed shape). Either way the GitHub run fails,
so GitHub emails the repository owner. Reads one public page, writes nothing, needs no secret.
"""

import sys

import requests

from real_estate_pipeline.dvf.release_watch import (
    fetch_dataset,
    parse_last_modified,
    release_report,
)


def main() -> int:
    try:
        current = parse_last_modified(fetch_dataset())
    except (requests.RequestException, ValueError) as error:
        print(f"The release check could not run: {type(error).__name__}: {error}")
        return 1
    changed, message = release_report(current)
    print(message)
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
