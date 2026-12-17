"""Port for run records: which runs exist, their schema version and status."""

from __future__ import annotations

from typing import Protocol

from atlas_research_sdlc.domain.models import RunRecord


class RunRegistryPort(Protocol):
    """Run records (rule S7: each carries the schema version that started it)."""

    def next_sequence(self) -> int: ...

    def create_run(self, record: RunRecord) -> None:
        """Record a new run. Raises RunExists if `record.run_id` is already recorded.

        The ID must come from `new_run_id`; anything else is a caller bug (ValueError).
        """
        ...

    def get_run(self, run_id: str) -> RunRecord: ...

    def list_runs(self) -> list[RunRecord]: ...

    def set_status(self, run_id: str, status: str) -> None: ...
