"""Tests for the Notion client (roadmap 6.2.1), with a fake HTTP session: no network, no waiting.

Answers are real `requests.Response` objects carrying the status, headers and error body
Notion documents (developers.notion.com/reference/request-limits), so the code reads the
same fields as in production. Sleeps go into a list instead of waiting.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
import requests

from real_estate_pipeline.notion import client as client_module
from real_estate_pipeline.notion.client import (
    MAX_ATTEMPTS,
    MAX_BLOCKS_PER_REQUEST,
    MAX_RETRY_AFTER_SECONDS,
    MIN_INTERVAL_SECONDS,
    NOTION_VERSION,
    NotionClient,
    NotionError,
    chunks,
)

TOKEN = "ntn_test_token_never_shown"
DATA_SOURCE = "42d50849-ad7e-8154-a173-000b14d593c8"
PAGE = "11111111-2222-3333-4444-555555555555"
JITTER = 0.1


def response(
    status: int, body: Any = None, headers: dict[str, str] | None = None
) -> requests.Response:
    """A real requests.Response, as the session would return it."""
    answer = requests.Response()
    answer.status_code = status
    answer.reason = {200: "OK", 400: "Bad Request", 500: "Internal Server Error"}.get(status, "")
    answer.headers.update(headers or {})
    if isinstance(body, bytes):
        answer._content = body
    else:
        answer._content = json.dumps(body if body is not None else {}).encode()
    return answer


def notion_error(
    status: int, code: str, message: str = "details", **extra: Any
) -> requests.Response:
    body: dict[str, Any] = {"object": "error", "status": status, "code": code, "message": message}
    headers = {}
    if "retry_after" in extra:
        headers["Retry-After"] = str(extra["retry_after"])
        body["additional_data"] = {"retry_after": str(extra["retry_after"])}
    if "reason" in extra:
        body.setdefault("additional_data", {})["rate_limit_reason"] = extra["reason"]
    return response(status, body, headers)


def ok(body: Any = None) -> requests.Response:
    return response(200, body if body is not None else {"object": "page", "id": PAGE})


class FakeSession(requests.Session):
    """Scripted session: each request consumes the next outcome (a Response to return or an
    exception to raise) and is recorded."""

    def __init__(self, *outcomes: Any) -> None:
        super().__init__()
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    def request(self, method, url, **kwargs):  # type: ignore[override]
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.outcomes:
            raise AssertionError("unexpected extra request")
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(
    *outcomes: Any, min_interval: float = 0.0
) -> tuple[NotionClient, FakeSession, FakeClock]:
    session = FakeSession(*outcomes)
    clock = FakeClock()
    notion = NotionClient(
        TOKEN,
        session=session,
        sleep=clock.sleep,
        clock=clock,
        jitter=lambda: JITTER,
        min_interval=min_interval,
    )
    return notion, session, clock


# --- set-up ----------------------------------------------------------------------------------


def test_every_request_carries_the_key_and_the_pinned_version():
    notion, session, _ = make_client(ok())
    notion.update_page(PAGE, {})
    assert session.headers["Authorization"] == f"Bearer {TOKEN}"
    assert session.headers["Notion-Version"] == NOTION_VERSION == "2026-12-01"


def test_from_env_stops_early_without_a_key(monkeypatch):
    monkeypatch.setattr(client_module, "load_dotenv", lambda: None)
    monkeypatch.delenv("NOTION_API_KEY", raising=False)
    with pytest.raises(ValueError, match="NOTION_API_KEY is not set"):
        NotionClient.from_env()


def test_from_env_reads_the_key(monkeypatch):
    monkeypatch.setattr(client_module, "load_dotenv", lambda: None)
    monkeypatch.setenv("NOTION_API_KEY", TOKEN)
    session = FakeSession()
    NotionClient.from_env(session=session)
    assert session.headers["Authorization"] == f"Bearer {TOKEN}"


def test_an_empty_token_is_refused():
    with pytest.raises(ValueError):
        NotionClient("")


# --- the calls -------------------------------------------------------------------------------


def test_create_page_sends_parent_fields_cover_and_body():
    notion, session, _ = make_client(ok())
    blocks = [{"type": "paragraph", "paragraph": {"rich_text": []}}]
    notion.create_page(
        DATA_SOURCE, {"Nom": {"title": []}}, cover_url="https://img/1.jpg", children=blocks
    )
    (call,) = session.calls
    assert call["method"] == "POST"
    assert call["url"] == "https://api.notion.com/v1/pages"
    assert call["json"] == {
        "parent": {"type": "data_source_id", "data_source_id": DATA_SOURCE},
        "properties": {"Nom": {"title": []}},
        "cover": {"type": "external", "external": {"url": "https://img/1.jpg"}},
        "children": blocks,
    }


def test_create_page_without_cover_or_body_sends_neither():
    notion, session, _ = make_client(ok())
    notion.create_page(DATA_SOURCE, {"Nom": {"title": []}})
    assert set(session.calls[0]["json"]) == {"parent", "properties"}


def test_create_page_refuses_more_blocks_than_notion_accepts():
    notion, session, _ = make_client()
    too_many = [{"type": "divider", "divider": {}}] * (MAX_BLOCKS_PER_REQUEST + 1)
    with pytest.raises(ValueError, match="append_blocks"):
        notion.create_page(DATA_SOURCE, {}, children=too_many)
    assert session.calls == []


def test_update_page_patches_only_the_given_fields():
    notion, session, _ = make_client(ok())
    notion.update_page(PAGE, {"Prix affiché": {"number": 89000}})
    (call,) = session.calls
    assert call["method"] == "PATCH"
    assert call["url"] == f"https://api.notion.com/v1/pages/{PAGE}"
    assert call["json"] == {"properties": {"Prix affiché": {"number": 89000}}}


def test_update_page_can_set_the_cover():
    notion, session, _ = make_client(ok())
    notion.update_page(PAGE, {}, cover_url="https://img/2.jpg")
    assert session.calls[0]["json"]["cover"] == {
        "type": "external",
        "external": {"url": "https://img/2.jpg"},
    }


def test_append_blocks_sends_at_most_100_per_request():
    notion, session, _ = make_client(ok(), ok(), ok())
    blocks = [{"type": "paragraph", "paragraph": {"rich_text": [], "n": i}} for i in range(250)]
    assert notion.append_blocks(PAGE, blocks) == 250
    assert [len(call["json"]["children"]) for call in session.calls] == [100, 100, 50]
    assert all(call["url"].endswith(f"/blocks/{PAGE}/children") for call in session.calls)
    assert all(call["method"] == "PATCH" for call in session.calls)
    sent = [block for call in session.calls for block in call["json"]["children"]]
    assert sent == blocks  # same blocks, same order


def test_append_blocks_failing_after_a_first_batch_says_what_was_added():
    notion, session, _ = make_client(ok(), notion_error(400, "validation_error"))
    blocks = [{"type": "divider", "divider": {}}] * 150
    with pytest.raises(NotionError) as caught:
        notion.append_blocks(PAGE, blocks)
    assert caught.value.may_have_applied is True
    assert "100 blocks were added before this" in str(caught.value)
    assert len(session.calls) == 2


def test_append_blocks_failing_on_the_first_batch_added_nothing():
    notion, _, _ = make_client(notion_error(400, "validation_error"))
    with pytest.raises(NotionError) as caught:
        notion.append_blocks(PAGE, [{"type": "divider", "divider": {}}])
    assert caught.value.may_have_applied is False
    assert "added before" not in str(caught.value)


def test_append_nothing_sends_nothing():
    notion, session, _ = make_client()
    assert notion.append_blocks(PAGE, []) == 0
    assert session.calls == []


def test_query_reads_every_result_page_and_names_the_fields():
    first = ok({"results": [{"id": "a"}, {"id": "b"}], "has_more": True, "next_cursor": "c2"})
    second = ok({"results": [{"id": "c"}], "has_more": False, "next_cursor": None})
    notion, session, _ = make_client(first, second)
    wanted = {"property": "ID ParuVendu", "rich_text": {"equals": "123"}}
    pages = notion.query_data_source(
        DATA_SOURCE, properties=["ID ParuVendu", "Prix affiché"], filter=wanted
    )
    assert [page["id"] for page in pages] == ["a", "b", "c"]
    assert [call["url"] for call in session.calls] == [
        f"https://api.notion.com/v1/data_sources/{DATA_SOURCE}/query"
    ] * 2
    assert session.calls[0]["params"] == {"filter_properties": ["ID ParuVendu", "Prix affiché"]}
    assert session.calls[0]["json"] == {"page_size": 100, "result_type": "page", "filter": wanted}
    assert session.calls[1]["json"]["start_cursor"] == "c2"
    assert "start_cursor" not in session.calls[0]["json"]


def test_query_without_filter_sends_none():
    notion, session, _ = make_client(ok({"results": [], "has_more": False}))
    assert notion.query_data_source(DATA_SOURCE, properties=["title"]) == []
    assert "filter" not in session.calls[0]["json"]


def test_retrieve_data_source_is_a_get():
    notion, session, _ = make_client(ok({"object": "data_source", "properties": {}}))
    assert notion.retrieve_data_source(DATA_SOURCE)["object"] == "data_source"
    assert session.calls[0]["method"] == "GET"
    assert session.calls[0]["url"] == f"https://api.notion.com/v1/data_sources/{DATA_SOURCE}"


def test_chunks():
    assert [list(part) for part in chunks([1, 2, 3, 4, 5], 2)] == [[1, 2], [3, 4], [5]]
    assert list(chunks([], 2)) == []


# --- "too busy": every call waits and retries ------------------------------------------------


@pytest.mark.parametrize("status", [429, 529])
def test_too_busy_is_retried_after_the_wait_notion_asks_for_even_for_a_create(status):
    code = "rate_limited" if status == 429 else "service_overload"
    notion, session, clock = make_client(notion_error(status, code, retry_after=7), ok())
    notion.create_page(DATA_SOURCE, {})
    assert len(session.calls) == 2
    assert clock.sleeps == [7 + JITTER]


def test_too_busy_without_retry_after_backs_off_doubling():
    notion, session, clock = make_client(
        notion_error(529, "service_overload"), notion_error(529, "service_overload"), ok()
    )
    notion.update_page(PAGE, {})
    assert clock.sleeps == [1 + JITTER, 2 + JITTER]
    assert len(session.calls) == 3


def test_too_busy_every_time_gives_up_after_max_attempts():
    outcomes = [notion_error(429, "rate_limited", retry_after=1)] * MAX_ATTEMPTS
    notion, session, clock = make_client(*outcomes)
    with pytest.raises(NotionError) as caught:
        notion.create_page(DATA_SOURCE, {})
    assert len(session.calls) == MAX_ATTEMPTS
    assert len(clock.sleeps) == MAX_ATTEMPTS - 1
    assert caught.value.status == 429
    assert caught.value.may_have_applied is False  # Notion did not carry it out


def test_a_blocked_connection_is_not_retried():
    blocked = notion_error(429, "rate_limited", retry_after=1, reason="public_api_request_blocked")
    notion, session, clock = make_client(blocked)
    with pytest.raises(NotionError) as caught:
        notion.update_page(PAGE, {})
    assert len(session.calls) == 1
    assert clock.sleeps == []
    assert caught.value.code == "rate_limited"


def test_a_wait_longer_than_the_cap_gives_up_for_this_run():
    too_long = notion_error(429, "rate_limited", retry_after=int(MAX_RETRY_AFTER_SECONDS) + 1)
    notion, session, clock = make_client(too_long)
    with pytest.raises(NotionError):
        notion.update_page(PAGE, {})
    assert len(session.calls) == 1
    assert clock.sleeps == []


def test_a_wait_at_the_cap_is_still_honoured():
    at_cap = notion_error(429, "rate_limited", retry_after=int(MAX_RETRY_AFTER_SECONDS))
    notion, _, clock = make_client(at_cap, ok())
    notion.update_page(PAGE, {})
    assert clock.sleeps == [MAX_RETRY_AFTER_SECONDS + JITTER]


# --- server errors and no answer: only repeatable calls retry ---------------------------------


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_server_error_on_an_update_is_retried(status):
    notion, session, clock = make_client(notion_error(status, "internal_server_error"), ok())
    notion.update_page(PAGE, {})
    assert len(session.calls) == 2
    assert clock.sleeps == [1 + JITTER]


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_server_error_on_a_query_and_a_get_is_retried(status):
    notion, session, _ = make_client(
        notion_error(status, "service_unavailable"),
        ok({"results": [], "has_more": False}),
        notion_error(status, "service_unavailable"),
        ok({"object": "data_source"}),
    )
    notion.query_data_source(DATA_SOURCE, properties=["title"])
    notion.retrieve_data_source(DATA_SOURCE)
    assert len(session.calls) == 4


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_server_error_on_a_create_is_not_repeated_and_may_have_applied(status):
    notion, session, clock = make_client(notion_error(status, "internal_server_error"))
    with pytest.raises(NotionError) as caught:
        notion.create_page(DATA_SOURCE, {})
    assert len(session.calls) == 1
    assert clock.sleeps == []
    assert caught.value.may_have_applied is True
    assert caught.value.status == status


def test_server_error_on_an_append_is_not_repeated():
    notion, session, _ = make_client(notion_error(503, "service_unavailable"))
    with pytest.raises(NotionError) as caught:
        notion.append_blocks(PAGE, [{"type": "divider", "divider": {}}])
    assert len(session.calls) == 1
    assert caught.value.may_have_applied is True


def test_server_error_every_time_on_an_update_gives_up_after_max_attempts():
    notion, session, _ = make_client(*[notion_error(502, "bad_gateway")] * MAX_ATTEMPTS)
    with pytest.raises(NotionError) as caught:
        notion.update_page(PAGE, {})
    assert len(session.calls) == MAX_ATTEMPTS
    assert caught.value.may_have_applied is False


@pytest.mark.parametrize(
    "failure", [requests.Timeout("read timed out"), requests.ConnectionError("reset")]
)
def test_no_answer_on_a_query_is_retried(failure):
    notion, session, clock = make_client(failure, ok({"results": [], "has_more": False}))
    notion.query_data_source(DATA_SOURCE, properties=["title"])
    assert len(session.calls) == 2
    assert clock.sleeps == [1 + JITTER]


@pytest.mark.parametrize(
    "failure", [requests.Timeout("read timed out"), requests.ConnectionError("reset")]
)
def test_no_answer_on_a_create_is_not_repeated_and_may_have_applied(failure):
    notion, session, _ = make_client(failure)
    with pytest.raises(NotionError) as caught:
        notion.create_page(DATA_SOURCE, {})
    assert len(session.calls) == 1
    assert caught.value.code == "network_error"
    assert caught.value.status is None
    assert caught.value.may_have_applied is True


def test_no_answer_every_time_on_an_update_gives_up():
    notion, session, _ = make_client(*[requests.Timeout("slow")] * MAX_ATTEMPTS)
    with pytest.raises(NotionError) as caught:
        notion.update_page(PAGE, {})
    assert len(session.calls) == MAX_ATTEMPTS
    assert caught.value.may_have_applied is False


# --- errors a person has to fix: never retried ------------------------------------------------


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "validation_error"),
        (401, "unauthorized"),
        (403, "restricted_resource"),
        (404, "object_not_found"),
        (409, "conflict_error"),
    ],
)
def test_errors_retrying_cannot_fix_fail_at_once(status, code):
    notion, session, clock = make_client(notion_error(status, code, "Nom is not a property"))
    with pytest.raises(NotionError) as caught:
        notion.update_page(PAGE, {})
    assert len(session.calls) == 1
    assert clock.sleeps == []
    assert caught.value.status == status
    assert caught.value.code == code
    assert caught.value.may_have_applied is False
    assert "Nom is not a property" in str(caught.value)


def test_not_shared_says_how_to_fix_it():
    notion, _, _ = make_client(notion_error(404, "object_not_found"))
    with pytest.raises(NotionError, match="share it with the 'Real Estate Pipeline' connection"):
        notion.retrieve_data_source(DATA_SOURCE)


def test_bad_key_says_how_to_fix_it():
    notion, _, _ = make_client(notion_error(401, "unauthorized"))
    with pytest.raises(NotionError, match="Check NOTION_API_KEY"):
        notion.retrieve_data_source(DATA_SOURCE)


def test_an_error_body_that_is_not_json_still_gives_a_clear_error():
    notion, _, _ = make_client(response(400, b"<html>oops</html>"))
    with pytest.raises(NotionError) as caught:
        notion.update_page(PAGE, {})
    assert caught.value.code == "http_error"
    assert "400" in str(caught.value)


def test_the_key_never_appears_in_errors_or_logs(caplog):
    caplog.set_level(logging.DEBUG)
    notion, _, _ = make_client(
        notion_error(503, "service_unavailable"), notion_error(401, "unauthorized")
    )
    with pytest.raises(NotionError) as caught:
        notion.update_page(PAGE, {})
    assert caplog.records  # the retry was logged
    assert TOKEN not in caplog.text
    assert TOKEN not in str(caught.value)


# --- pacing ----------------------------------------------------------------------------------


def test_calls_close_together_are_spaced_out():
    notion, _, clock = make_client(ok(), ok(), min_interval=MIN_INTERVAL_SECONDS)
    notion.update_page(PAGE, {})
    clock.now += 0.1
    notion.update_page(PAGE, {})
    assert clock.sleeps == [pytest.approx(MIN_INTERVAL_SECONDS - 0.1)]


def test_calls_already_far_apart_do_not_wait():
    notion, _, clock = make_client(ok(), ok(), min_interval=MIN_INTERVAL_SECONDS)
    notion.update_page(PAGE, {})
    clock.now += 5
    notion.update_page(PAGE, {})
    assert clock.sleeps == []


def test_the_spacing_keeps_under_notions_limit():
    assert 60 / MIN_INTERVAL_SECONDS <= 180


def test_a_message_ending_with_a_full_stop_is_not_doubled():
    notion, _, _ = make_client(notion_error(400, "validation_error", "Nom is not a property."))
    with pytest.raises(NotionError) as caught:
        notion.update_page(PAGE, {})
    assert "Nom is not a property." in str(caught.value)
    assert ".." not in str(caught.value)
