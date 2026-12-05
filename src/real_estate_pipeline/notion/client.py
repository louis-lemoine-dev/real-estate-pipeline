"""Talking to the Notion API (roadmap 6.2.1): create a card, update it, add text, look up cards.

This module only speaks HTTP to Notion. Turning a listing into card fields is 6.2.2 and the
check-before-write by "ID ParuVendu" is 6.3; both build on the calls here.

**Plain `requests`, no Notion library** (design approved by Louis, 5 Dec 2026): four kinds of
call, `requests` is already a dependency, and the DVF client works the same way.

**API version pinned to 2026-12-01**, the newest when this was written. Its one effect here:
a data source query returns only the title unless the properties wanted are named
(`filter_properties`).

**Speed:** Notion allows 180 requests a minute on Louis's plan, so calls are spaced at least
MIN_INTERVAL_SECONDS apart (about 3 a second).

**Retries follow Notion's own guidance** (developers.notion.com/reference/request-limits):

- 429 ("too busy") and 529 ("overloaded") were not carried out, so every call retries them
  after the `Retry-After` wait Notion gives, except a 429 that says the connection is blocked.
- Server errors (500, 502, 503, 504), timeouts and dropped connections are retried only for
  calls that are safe to repeat: reads, queries and field updates (setting the same values twice
  gives the same card).
- Creating a card and adding text are never repeated after one of those: Notion may already
  have done it, and a repeat would give two cards or a doubled section. The error says so
  (`may_have_applied`), the caller marks that listing failed, and the next run's check by
  ID ParuVendu finds the card if it was made.
- Anything else (bad key, database not shared, wrong field name) fails at once: retrying cannot
  fix it.

The key comes from NOTION_API_KEY (`.env`) and is never logged or put in an error message.
"""

from __future__ import annotations

import logging
import os
import random
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

import requests
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

BASE_URL = "https://api.notion.com/v1"
NOTION_VERSION = "2026-12-01"

MIN_INTERVAL_SECONDS = 0.35  # about 3 requests a second: Notion allows 180 a minute
MAX_ATTEMPTS = 5
REQUEST_TIMEOUT_SECONDS = 30
BACKOFF_BASE_SECONDS = 1.0  # doubles each retry when Notion gives no Retry-After
MAX_BACKOFF_SECONDS = 30.0
# Retry-After for the per-connection limit is at most 60 s; the shared workspace limit can ask
# for longer. Past this cap the call gives up and the listing waits for the next run.
MAX_RETRY_AFTER_SECONDS = 120.0
MAX_JITTER_SECONDS = 0.25

MAX_BLOCKS_PER_REQUEST = 100  # Notion's limit for children in one create or append
QUERY_PAGE_SIZE = 100

RATE_LIMIT_STATUSES = frozenset({429, 529})
SERVER_ERROR_STATUSES = frozenset({500, 502, 503, 504})
BLOCKED_REASON = "public_api_request_blocked"


class NotionError(RuntimeError):
    """A Notion call that did not succeed.

    `status` is the HTTP status (None when no answer came back), `code` Notion's error code
    (such as "object_not_found" or "validation_error", or "network_error"), and
    `may_have_applied` is True when a create or append may have been carried out even though
    no success answer arrived.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None,
        code: str,
        may_have_applied: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.may_have_applied = may_have_applied


def _hint(status: int | None, code: str) -> str:
    """A plain next step for the errors a person has to fix."""
    if status == 401:
        return " Check NOTION_API_KEY in .env."
    if status == 404 or code == "object_not_found":
        return (
            " If this is the Pipeline or Quartiers database, share it with the"
            " 'Real Estate Pipeline' connection in Notion."
        )
    return ""


def _error_from_response(
    response: requests.Response, method: str, path: str, *, may_have_applied: bool
) -> NotionError:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    code = str(body.get("code") or "http_error")
    detail = str(body.get("message") or response.reason or "no message").rstrip(".")
    status = response.status_code
    message = f"Notion {method} {path} failed: {status} {code}: {detail}.{_hint(status, code)}"
    return NotionError(message, status=status, code=code, may_have_applied=may_have_applied)


def _rate_limit_reason(response: requests.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    extra = body.get("additional_data")
    if isinstance(extra, dict):
        reason = extra.get("rate_limit_reason")
        return str(reason) if reason is not None else None
    return None


def _retry_after_seconds(response: requests.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def chunks[T](items: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    """Consecutive slices of at most `size` items."""
    for start in range(0, len(items), size):
        yield items[start : start + size]


class NotionClient:
    """The few Notion calls the sync needs, with pacing and the retry rules above.

    `session`, `sleep`, `clock` and `jitter` are there so tests can run without the network and
    without waiting.
    """

    def __init__(
        self,
        token: str,
        *,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = lambda: random.uniform(0, MAX_JITTER_SECONDS),
        min_interval: float = MIN_INTERVAL_SECONDS,
        max_attempts: int = MAX_ATTEMPTS,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        if not token:
            raise ValueError("A Notion token is required")
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._session = session if session is not None else requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Notion-Version": NOTION_VERSION,
                "Content-Type": "application/json",
            }
        )
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter
        self._min_interval = min_interval
        self._max_attempts = max_attempts
        self._timeout = timeout
        self._last_request_at: float | None = None

    @classmethod
    def from_env(cls, **kwargs: Any) -> NotionClient:
        """A client with the key from `.env` or the environment; stops early when it is missing."""
        load_dotenv()
        token = os.environ.get("NOTION_API_KEY")
        if not token:
            raise ValueError("NOTION_API_KEY is not set (put it in .env)")
        return cls(token, **kwargs)

    # --- the calls -------------------------------------------------------------------------

    def retrieve_data_source(self, data_source_id: str) -> dict[str, Any]:
        """The data source's fields (names, types, options). Used to check field names."""
        return self._request("GET", f"/data_sources/{data_source_id}", repeatable=True)

    def query_data_source(
        self,
        data_source_id: str,
        *,
        properties: Sequence[str],
        filter: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Every page of the data source that matches `filter`, all result pages read.

        `properties` names the fields to return: with API version 2026-12-01 a page carries
        only its title otherwise. A query only reads, so it is safe to retry.
        """
        results: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            body: dict[str, Any] = {"page_size": QUERY_PAGE_SIZE, "result_type": "page"}
            if filter is not None:
                body["filter"] = dict(filter)
            if cursor is not None:
                body["start_cursor"] = cursor
            answer = self._request(
                "POST",
                f"/data_sources/{data_source_id}/query",
                json=body,
                params={"filter_properties": list(properties)},
                repeatable=True,
            )
            results.extend(answer.get("results", []))
            cursor = answer.get("next_cursor")
            if not answer.get("has_more") or not cursor:
                return results

    def create_page(
        self,
        data_source_id: str,
        properties: Mapping[str, Any],
        *,
        cover_url: str | None = None,
        children: Sequence[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        """Create one card in the data source. Never repeated after an unclear failure."""
        if len(children) > MAX_BLOCKS_PER_REQUEST:
            raise ValueError(
                f"At most {MAX_BLOCKS_PER_REQUEST} blocks when creating a page; "
                "append the rest with append_blocks"
            )
        body: dict[str, Any] = {
            "parent": {"type": "data_source_id", "data_source_id": data_source_id},
            "properties": dict(properties),
        }
        if cover_url:
            body["cover"] = {"type": "external", "external": {"url": cover_url}}
        if children:
            body["children"] = [dict(block) for block in children]
        return self._request("POST", "/pages", json=body, repeatable=False)

    def update_page(
        self,
        page_id: str,
        properties: Mapping[str, Any],
        *,
        cover_url: str | None = None,
    ) -> dict[str, Any]:
        """Set the given fields (and the cover). Fields not named are left as they are.

        Safe to retry: setting the same values twice gives the same card.
        """
        body: dict[str, Any] = {"properties": dict(properties)}
        if cover_url:
            body["cover"] = {"type": "external", "external": {"url": cover_url}}
        return self._request("PATCH", f"/pages/{page_id}", json=body, repeatable=True)

    def append_blocks(self, block_id: str, children: Sequence[Mapping[str, Any]]) -> int:
        """Add blocks at the end of a page, 100 per request. Returns how many were added.

        Never repeated after an unclear failure. If a later batch fails, the earlier ones stay
        on the page; the error message says how many were added before it.
        """
        added = 0
        for batch in chunks(children, MAX_BLOCKS_PER_REQUEST):
            try:
                self._request(
                    "PATCH",
                    f"/blocks/{block_id}/children",
                    json={"children": [dict(block) for block in batch]},
                    repeatable=False,
                )
            except NotionError as error:
                if added:
                    error.args = (f"{error.args[0]} ({added} blocks were added before this)",)
                    error.may_have_applied = True
                raise
            added += len(batch)
        return added

    # --- plumbing --------------------------------------------------------------------------

    def _wait_for_turn(self) -> None:
        if self._last_request_at is not None:
            elapsed = self._clock() - self._last_request_at
            if elapsed < self._min_interval:
                self._sleep(self._min_interval - elapsed)
        self._last_request_at = self._clock()

    def _backoff(self, attempt: int) -> float:
        return min(BACKOFF_BASE_SECONDS * (2**attempt), MAX_BACKOFF_SECONDS)

    def _request(
        self,
        method: str,
        path: str,
        *,
        repeatable: bool,
        json: Mapping[str, Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = BASE_URL + path
        for attempt in range(self._max_attempts):
            last_attempt = attempt == self._max_attempts - 1
            self._wait_for_turn()
            try:
                response = self._session.request(
                    method, url, json=json, params=params, timeout=self._timeout
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                # No answer: Notion may or may not have received the request.
                if repeatable and not last_attempt:
                    wait = self._backoff(attempt) + self._jitter()
                    logger.warning(
                        "Notion %s %s: no answer (%s), retrying in %.1fs (attempt %d/%d)",
                        method,
                        path,
                        type(error).__name__,
                        wait,
                        attempt + 1,
                        self._max_attempts,
                    )
                    self._sleep(wait)
                    continue
                raise NotionError(
                    f"Notion {method} {path} failed: no answer ({type(error).__name__})",
                    status=None,
                    code="network_error",
                    may_have_applied=not repeatable,
                ) from error

            status = response.status_code
            if 200 <= status < 300:
                return response.json()

            if status in RATE_LIMIT_STATUSES and _rate_limit_reason(response) != BLOCKED_REASON:
                retry_after = _retry_after_seconds(response)
                too_long = retry_after is not None and retry_after > MAX_RETRY_AFTER_SECONDS
                if not last_attempt and not too_long:
                    base = retry_after if retry_after is not None else self._backoff(attempt)
                    wait = base + self._jitter()
                    logger.warning(
                        "Notion %s %s: %d (too busy), retrying in %.1fs (attempt %d/%d)",
                        method,
                        path,
                        status,
                        wait,
                        attempt + 1,
                        self._max_attempts,
                    )
                    self._sleep(wait)
                    continue
                # Not carried out by Notion, so it is never "may have applied".
                raise _error_from_response(response, method, path, may_have_applied=False)

            if status in SERVER_ERROR_STATUSES:
                if repeatable and not last_attempt:
                    wait = self._backoff(attempt) + self._jitter()
                    logger.warning(
                        "Notion %s %s: %d, retrying in %.1fs (attempt %d/%d)",
                        method,
                        path,
                        status,
                        wait,
                        attempt + 1,
                        self._max_attempts,
                    )
                    self._sleep(wait)
                    continue
                raise _error_from_response(response, method, path, may_have_applied=not repeatable)

            raise _error_from_response(response, method, path, may_have_applied=False)

        raise AssertionError("unreachable: the last attempt always returns or raises")
