"""Tests for the live call (roadmap 5.3.3), with a fake client: no network, no cost.

Responses are real `anthropic.types.Message` objects and errors are the real
exception classes with a real HTTP response, so the code reads the same fields
as in production.
"""

from __future__ import annotations

from typing import Any

import anthropic
import httpx2
import pytest
from anthropic.types import Message

from real_estate_pipeline.insights import generate
from real_estate_pipeline.insights.generate import (
    DEFAULT_EFFORT,
    MAX_RETRIES,
    MAX_TOKENS,
    estimate_cost,
    generate_insight,
    make_client,
)
from real_estate_pipeline.insights.prompt import OUTPUT_SCHEMA, SYSTEM_PROMPT, InsightPrompt

MODEL = "claude-haiku-5-5"
PROMPT = InsightPrompt(
    system=SYSTEM_PROMPT,
    content=[{"type": "text", "text": "hello"}],
    photos_sent=0,
)


def message(
    text: str | None = '{"verdict": "fair"}',
    stop_reason: str = "end_turn",
    stop_details: dict[str, Any] | None = None,
    input_tokens: int = 1200,
    output_tokens: int = 300,
) -> Message:
    return Message.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": MODEL,
            "content": [] if text is None else [{"type": "text", "text": text}],
            "stop_reason": stop_reason,
            "stop_details": stop_details,
            "stop_sequence": None,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
        }
    )


def api_error(cls: type[anthropic.APIStatusError], status: int, text: str):
    response = httpx2.Response(
        status,
        request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"),
        json={"type": "error", "error": {"type": "x", "message": text}},
        headers={"request-id": "req_42"},
    )
    return cls(text, response=response, body=None)


class FakeMessages:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


class FakeClient:
    def __init__(self, outcome: Any) -> None:
        self.messages = FakeMessages(outcome)


def run(outcome: Any, **kwargs: Any):
    client = FakeClient(outcome)
    return generate_insight(client, PROMPT, MODEL, **kwargs), client.messages.calls  # type: ignore[arg-type]


# --- a good answer ---


def test_good_answer_is_returned_with_its_tokens():
    result, _ = run(message())
    assert result.ok is True
    assert result.text == '{"verdict": "fair"}'
    assert result.error is None
    assert result.stop_reason == "end_turn"
    assert (result.input_tokens, result.output_tokens) == (1200, 300)
    assert result.model == MODEL


def test_request_carries_system_content_schema_and_effort():
    _, calls = run(message())
    (call,) = calls
    assert call["model"] == MODEL
    assert call["system"] == SYSTEM_PROMPT
    assert call["messages"] == [{"role": "user", "content": PROMPT.content}]
    assert call["max_tokens"] == MAX_TOKENS
    assert call["output_config"] == {
        "effort": DEFAULT_EFFORT,
        "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
    }
    assert "fallbacks" not in call
    assert "betas" not in call


def test_effort_and_max_tokens_can_be_chosen():
    _, calls = run(message(), effort="high", max_tokens=123)
    assert calls[0]["output_config"]["effort"] == "high"
    assert calls[0]["max_tokens"] == 123


def test_defaults_match_the_design():
    assert DEFAULT_EFFORT == "medium"
    assert MAX_RETRIES == 4


# --- failures never raise ---


def test_refusal_is_a_failed_insight_with_its_category():
    outcome = message(
        text=None,
        stop_reason="refusal",
        stop_details={"type": "refusal", "category": "cyber", "explanation": "x"},
        output_tokens=0,
    )
    result, _ = run(outcome)
    assert result.ok is False
    assert result.text is None
    assert result.stop_reason == "refusal"
    assert result.error == "refused by the model (category: cyber)"
    assert result.input_tokens == 1200


def test_refusal_without_details_says_unknown():
    result, _ = run(message(text=None, stop_reason="refusal"))
    assert result.error == "refused by the model (category: unknown)"


def test_answer_cut_short_is_failed_even_if_it_has_text():
    result, _ = run(message(text='{"verdict": "fa', stop_reason="max_tokens"))
    assert result.ok is False
    assert result.text is None
    assert result.error == "stopped before finishing (max_tokens)"
    assert result.output_tokens == 300


def test_empty_or_blank_text_is_failed():
    for text in (None, "", "   "):
        result, _ = run(message(text=text))
        assert result.ok is False
        assert result.error == "the answer has no text"


@pytest.mark.parametrize(
    ("cls", "status"),
    [
        (anthropic.RateLimitError, 429),
        (anthropic.BadRequestError, 400),
        (anthropic.AuthenticationError, 401),
        (anthropic.InternalServerError, 500),
    ],
)
def test_api_status_errors_become_failed_results(cls, status):
    result, _ = run(api_error(cls, status, "something went wrong"))
    assert result.ok is False
    assert result.text is None
    assert result.error == f"API error {status}: something went wrong"
    assert result.request_id == "req_42"
    assert (result.input_tokens, result.output_tokens) == (0, 0)


def test_connection_problems_become_failed_results():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    result, _ = run(anthropic.APIConnectionError(request=request))
    assert result.ok is False
    assert result.error is not None
    assert result.error.startswith("APIConnectionError")


def test_a_programming_error_is_not_hidden():
    with pytest.raises(KeyError):
        run(KeyError("bug"))


# --- cost ---


def test_cost_estimates_use_the_price_list():
    assert estimate_cost("claude-haiku-5-5", 1_000_000, 1_000_000) == pytest.approx(0.60)
    assert estimate_cost("claude-sonnet-5-5", 1_000_000, 1_000_000) == pytest.approx(12.0)
    assert estimate_cost("claude-opus-5-5", 7000, 1000) == pytest.approx(0.048)
    assert estimate_cost("claude-unknown", 10, 10) is None


# --- the client ---


def test_client_stops_early_without_a_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(generate, "load_dotenv", lambda: None)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        make_client()


def test_client_uses_the_key_and_the_retry_budget(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(generate, "load_dotenv", lambda: None)
    client = make_client()
    assert client.max_retries == MAX_RETRIES
    assert client.api_key == "sk-ant-test"
