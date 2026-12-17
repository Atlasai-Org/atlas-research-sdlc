"""Port for the workflow engine that runs a playbook."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from atlas_research_sdlc.domain.models import ArtifactRef, GateDecision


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
