"""The token-spend rule (S2), kept in the domain so no storage adapter owns it.

Spend is derived from the event log, not held in the graph state, so a resume never resets it.
"""

from __future__ import annotations

from collections.abc import Iterable

from atlas_research_sdlc.domain.models import Event

USAGE_EVENT = "model.usage"
RAISED_EVENT = "budget.raised"


def tokens_spent(usage: Iterable[Event], raised: Iterable[Event]) -> int:
    """Tokens used so far: the sum of model calls, minus what a human raised the cap by."""
    used = sum(int(e.detail.get("total_tokens", 0)) for e in usage)
    extra = sum(int(e.detail.get("tokens", 0)) for e in raised)
    return used - extra
