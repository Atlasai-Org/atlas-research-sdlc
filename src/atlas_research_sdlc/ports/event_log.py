"""Port for the append-only event log (audit index and the source of token spend)."""

from __future__ import annotations

from typing import Any, Protocol

from atlas_research_sdlc.domain.models import Event


class EventLogPort(Protocol):
    """Append-only events (rules S2 and S8). Nothing here updates or deletes a row."""

    def append(
        self, run_id: str, actor: str, kind: str, detail: dict[str, Any] | None = None
    ) -> int: ...

    def events(self, run_id: str, kind: str | None = None) -> list[Event]: ...
