"""The live call to the model for one listing (roadmap task 5.3.3).

`generate_insight` sends the request prepared by `prompt.build_prompt` and hands
back a plain `InsightResult`: the model's raw JSON answer, the real token counts,
the stop reason and the request id. Reading and checking the answer is task
5.3.4, not this module's.

**A failed insight never stops a run.** A refused request, an answer cut short,
a rate limit that outlasts the retries, a photo the API cannot download: each
comes back as a result with `ok=False` and the reason, so the listings after it
are still analysed. The official library already retries temporary errors with
a growing wait (`max_retries`), so there is no hand-written retry loop here.

The model and the effort are parameters, because task 5.3.1 compares models.
After that comparison Louis chose Sonnet 5.5 at medium effort (5 Dec 2026):
DEFAULT_MODEL and DEFAULT_EFFORT.
The server-side refusal fallback is deliberately not used: a refusal is
reported as it is, so it is visible in the comparison and never silently served
by another model.

The key is read from `ANTHROPIC_API_KEY` (a local `.env` file, or the
environment in CI), the same way as the database address.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Literal

import anthropic
from dotenv import load_dotenv

from real_estate_pipeline.insights.prompt import OUTPUT_SCHEMA, InsightPrompt

Effort = Literal["low", "medium", "high", "xhigh", "max"]

DEFAULT_MODEL = "claude-sonnet-5-5"  # chosen by Louis after the 5.3.1 comparison
DEFAULT_EFFORT: Effort = "medium"
MAX_TOKENS = 8000  # thinking is billed as output: leave room for it and the JSON
MAX_RETRIES = 4  # the library's own retries on rate limits, overload and network errors

# US dollars per million tokens (input, output), from Anthropic's price list on
# 3 Nov 2026. Haiku 5.5 is quoted for prompts up to 100,000 tokens. Used only to
# estimate a cost, never to bill.
PRICES_PER_MILLION: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}


@dataclass(frozen=True)
class InsightResult:
    """What came back for one listing: the answer text, or why there is none."""

    model: str
    ok: bool
    text: str | None
    error: str | None
    stop_reason: str | None
    request_id: str | None
    input_tokens: int
    output_tokens: int


def make_client() -> anthropic.Anthropic:
    """A client with the key from `.env` or the environment; stops early when it is missing."""
    load_dotenv()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise ValueError("ANTHROPIC_API_KEY is not set (put it in .env)")
    return anthropic.Anthropic(max_retries=MAX_RETRIES)


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Dollars for these tokens, or None when the model's price is not known."""
    prices = PRICES_PER_MILLION.get(model)
    if prices is None:
        return None
    return (input_tokens * prices[0] + output_tokens * prices[1]) / 1_000_000


def _failed(
    model: str,
    error: str,
    *,
    stop_reason: str | None = None,
    request_id: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> InsightResult:
    return InsightResult(
        model, False, None, error, stop_reason, request_id, input_tokens, output_tokens
    )


def _refusal_text(response: Any) -> str:
    details = getattr(response, "stop_details", None)
    category = getattr(details, "category", None)
    return f"refused by the model (category: {category or 'unknown'})"


def generate_insight(
    client: anthropic.Anthropic,
    prompt: InsightPrompt,
    model: str = DEFAULT_MODEL,
    effort: Effort = DEFAULT_EFFORT,
    max_tokens: int = MAX_TOKENS,
) -> InsightResult:
    """Ask `model` for the insight of one listing; never raises for an API problem."""
    try:
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=prompt.system,
            messages=[{"role": "user", "content": prompt.content}],  # type: ignore[arg-type]
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
            },
        )
    except anthropic.APIStatusError as error:
        return _failed(
            model,
            f"API error {error.status_code}: {error.message}",
            request_id=getattr(error, "request_id", None),
        )
    except anthropic.APIError as error:  # connection problems and timeouts
        return _failed(model, f"{type(error).__name__}: {error}")

    tokens = {
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
    }
    stop = response.stop_reason
    request_id = getattr(response, "_request_id", None)
    if stop == "refusal":
        return _failed(
            model, _refusal_text(response), stop_reason=stop, request_id=request_id, **tokens
        )
    if stop != "end_turn":
        return _failed(
            model,
            f"stopped before finishing ({stop})",
            stop_reason=stop,
            request_id=request_id,
            **tokens,
        )
    text = next((block.text for block in response.content if block.type == "text"), None)
    if not text or not text.strip():
        return _failed(
            model, "the answer has no text", stop_reason=stop, request_id=request_id, **tokens
        )
    return InsightResult(model, True, text, None, stop, request_id, **tokens)
