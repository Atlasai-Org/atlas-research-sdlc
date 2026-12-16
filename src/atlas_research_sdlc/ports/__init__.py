"""Ports: the interfaces the core uses to reach the outside world (hexagonal architecture).

Driving side (who calls the core): the CLI calls `app.service.RunService`.
Driven side (what the core calls): every Protocol below. Adapters in `atlas_research_sdlc.adapters`
implement them, and tests swap in fakes. The core imports only these Protocols, never an adapter.

Checkpointing has no Protocol of its own: LangGraph's `BaseCheckpointSaver` already is that port,
and the engine adapter picks `SqliteSaver` (later Postgres) behind `WorkflowEngine`.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from atlas_research_sdlc.domain.models import (
    ArtifactRef,
    GateDecision,
    Message,
    ModelReply,
    ToolSpec,
)

# ---------------------------------------------------------------- models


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


# ---------------------------------------------------------------- search and tracker


@dataclass(frozen=True)
class SearchHit:
    url: str
    title: str
    snippet: str = ""


class SearchPort(Protocol):
    configured: bool

    def search(self, query: str, max_results: int = 5) -> list[SearchHit]: ...

    def fetch(self, url: str) -> str: ...


@dataclass(frozen=True)
class IssueRef:
    number: int
    url: str
    created: bool  # False when an existing issue with the same idempotency key was updated


class TrackerPort(Protocol):
    """Issue tracker. Writes are upserts keyed by an idempotency key (rule S1). Adapter: day 2."""

    def upsert_issue(
        self, idempotency_key: str, title: str, body: str, labels: Sequence[str] = ()
    ) -> IssueRef: ...


# ---------------------------------------------------------------- artifacts


class ArtifactStorePort(Protocol):
    def write(self, run_id: str, stage: str, writer: str, owner: str, content: str) -> ArtifactRef:
        """Write a new version. Raises PolicyViolation unless writer == owner (rule S5)."""
        ...

    def read(self, ref: ArtifactRef) -> str: ...

    def verify_pinned(self, ref: ArtifactRef) -> None:
        """Raise StaleApproval if the file no longer matches ref.sha256 (rule S4)."""
        ...

    def copy_for_edit(self, ref: ArtifactRef, author: str) -> ArtifactRef:
        """Copy a version to the next version number for a human to edit."""
        ...

    def rehash(self, ref: ArtifactRef) -> ArtifactRef: ...

    def abspath(self, ref: ArtifactRef) -> str: ...


# ---------------------------------------------------------------- events, locks, snapshots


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


# ---------------------------------------------------------------- trace and secrets


class TracePort(Protocol):
    """OpenTelemetry-style spans written as JSONL, one file per run."""

    def span(
        self, run_id: str, name: str, attributes: dict[str, Any] | None = None
    ) -> AbstractContextManager[dict[str, Any]]:
        """Yields a dict; anything put in it is added to the span's attributes on exit."""
        ...

    def event(self, run_id: str, name: str, attributes: dict[str, Any] | None = None) -> None: ...


class SecretsPort(Protocol):
    def get(self, name: str) -> str | None: ...

    def known_values(self) -> list[str]:
        """Every secret value ATLAS knows about, so traces can mask them (rule S3)."""
        ...


# ---------------------------------------------------------------- repository (git)


class RepoPort(Protocol):
    """Git, used only by post-gate apply steps (rule S1). Never merges or touches your branch."""

    def is_repo(self) -> bool: ...

    def head_commit(self) -> str | None: ...

    def user_name(self) -> str: ...

    def is_ignored(self, path: str) -> bool: ...

    def commit_files(
        self,
        branch: str,
        base: str | None,
        files: dict[str, bytes],
        message: str,
        author: tuple[str, str],
        idempotency_key: str,
    ) -> str | None:
        """Commit files on `branch` without checking it out. Returns the commit sha, or the existing
        commit's sha if one with the same idempotency key is already on the branch."""
        ...

    def log(self, branch: str) -> Iterator[str]: ...


# ---------------------------------------------------------------- workflow engine


@dataclass(frozen=True)
class GatePrompt:
    """What the engine is paused on: a review gate or a failure gate (rule S8)."""

    kind: str  # "review" | "failure"
    stage: str
    artifact: ArtifactRef | None
    verifier: dict[str, Any] | None
    reason: str | None = None


@dataclass(frozen=True)
class EngineStatus:
    finished: bool
    aborted: bool
    pending: GatePrompt | None
    values: dict[str, Any]


class WorkflowEngine(Protocol):
    """Runs a playbook as a durable graph. The LangGraph adapter is the only implementation."""

    def start(self, run_id: str, initial: dict[str, Any]) -> EngineStatus: ...

    def resume(self, run_id: str, decision: GateDecision) -> EngineStatus: ...

    def status(self, run_id: str) -> EngineStatus: ...
