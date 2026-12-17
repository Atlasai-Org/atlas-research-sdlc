"""Port for events, run records, snapshots and run locks."""

from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class RunRecord:
    run_id: str
    playbook: str
    idea: str
    schema_version: int
    status: str
    created_at: str
    base_commit: str | None = None


@dataclass(frozen=True)
class Event:
    id: int
    ts: str
    run_id: str
    actor: str
    kind: str
    detail: dict[str, Any] = field(default_factory=dict)


class EventStorePort(Protocol):
    """Append-only events, run records, config snapshots and run locks (rules S2, S5, S7, S8)."""

    def next_sequence(self) -> int: ...

    def create_run(self, record: RunRecord) -> None: ...

    def get_run(self, run_id: str) -> RunRecord: ...

    def list_runs(self) -> list[RunRecord]: ...

    def set_status(self, run_id: str, status: str) -> None: ...

    def append(
        self, run_id: str, actor: str, kind: str, detail: dict[str, Any] | None = None
    ) -> int: ...

    def events(self, run_id: str, kind: str | None = None) -> list[Event]: ...

    def tokens_used(self, run_id: str) -> int: ...

    def save_snapshot(self, run_id: str, files: dict[str, str]) -> None: ...

    def load_snapshot(self, run_id: str) -> dict[str, str]: ...

    def lock(self, run_id: str) -> AbstractContextManager[None]: ...
