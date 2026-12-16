"""Per-run token cap (rule S2). Spend is read from the events table, so it survives resumes."""

from __future__ import annotations

from atlas_research_sdlc.domain.errors import BudgetExceeded
from atlas_research_sdlc.domain.models import ModelReply
from atlas_research_sdlc.ports import EventStorePort


class RunBudget:
    def __init__(self, events: EventStorePort, run_id: str, cap_tokens: int) -> None:
        self.events, self.run_id, self.cap = events, run_id, cap_tokens

    @property
    def used(self) -> int:
        return self.events.tokens_used(self.run_id)

    @property
    def remaining(self) -> int:
        return self.cap - self.used

    def check(self) -> None:
        if self.remaining <= 0:
            raise BudgetExceeded(
                f"token cap reached: {self.used:,} of {self.cap:,} tokens used by {self.run_id}"
            )

    def ensure_within(self) -> None:
        """After a call: if it pushed spend past the cap, its output is not used."""
        if self.remaining < 0:
            raise BudgetExceeded(
                f"token cap exceeded: {self.used:,} of {self.cap:,} tokens used by {self.run_id}"
            )

    def charge(self, reply: ModelReply, actor: str, purpose: str) -> None:
        self.events.append(
            self.run_id,
            actor,
            "model.usage",
            {
                "model": reply.model_name,
                "purpose": purpose,
                "input_tokens": reply.input_tokens,
                "output_tokens": reply.output_tokens,
                "total_tokens": reply.total_tokens,
            },
        )
