"""Port for calling a language model."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from atlas_research_sdlc.domain.models import Message, ModelReply, ToolSpec


@runtime_checkable
class ModelPort(Protocol):
    """Sends one request to the model mapped to a tier. "Provider" names this port only."""

    def complete(
        self,
        tier: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] = (),
        *,
        timeout_s: float | None = None,
    ) -> ModelReply: ...

    def model_name(self, tier: str) -> str: ...
