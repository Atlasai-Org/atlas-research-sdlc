"""The token-spend rule (S2) as a pure domain function: no database."""

from __future__ import annotations

from atlas_research_sdlc.domain.budget import tokens_spent
from atlas_research_sdlc.domain.models import Event


def usage(tokens: int | None) -> Event:
    detail = {} if tokens is None else {"total_tokens": tokens}
    return Event(1, "t", "run-1", "a", "model.usage", detail)


def raised(tokens: int | None) -> Event:
    detail = {} if tokens is None else {"tokens": tokens}
    return Event(2, "t", "run-1", "h", "budget.raised", detail)


def test_no_events_means_no_spend():
    assert tokens_spent([], []) == 0


def test_spend_is_usage_minus_raises():
    assert tokens_spent([usage(100), usage(50)], [raised(30)]) == 120


def test_an_event_without_its_token_key_counts_as_zero():
    assert tokens_spent([usage(None), usage(10)], [raised(None)]) == 10


def test_raises_larger_than_usage_give_a_negative_spend():
    assert tokens_spent([usage(10)], [raised(50)]) == -40
