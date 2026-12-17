"""Port for OpenTelemetry-style trace spans."""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Any, Protocol


class TracerPort(Protocol):
    """OpenTelemetry-style spans written as JSONL, one file per run."""

    def span(
        self, run_id: str, name: str, attributes: dict[str, Any] | None = None
    ) -> AbstractContextManager[dict[str, Any]]:
        """Yields a dict; anything put in it is added to the span's attributes on exit."""
        ...

    def event(self, run_id: str, name: str, attributes: dict[str, Any] | None = None) -> None: ...
