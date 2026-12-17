"""Port for the workflow engine that runs a playbook."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypedDict

from atlas_research_sdlc.domain.models import ArtifactRef, GateDecision


class RunState(TypedDict, total=False):
    """Everything a run carries between nodes. Values must be JSON-friendly (checkpointed)."""

    run_id: str
    idea: str
    artifacts: dict[str, dict[str, Any]]  # stage -> latest ArtifactRef (as dict)
    approved: dict[str, dict[str, Any]]  # stage -> approved ArtifactRef, pinned by sha256
    verifier: dict[str, dict[str, Any]]  # stage -> latest verifier report
    feedback: dict[str, str]  # stage -> human comments from the last reject
    failure: dict[str, Any] | None  # set when the harness gave up (failure gate)
    decision: dict[str, Any] | None  # the last gate decision, consumed by the apply node
    notice: str | None  # message for the next gate view, e.g. a stale approval
    status: str  # running | done | aborted


# The routing target that ends a run. It must equal the engine's own end marker; a test pins it.
END_NODE = "__end__"

# A stage runner does the agent's work; an applier performs post-gate side effects and routes.
StageRunner = Callable[[str, RunState], dict[str, Any]]
Applier = Callable[[str, RunState, GateDecision, str], tuple[str, dict[str, Any]]]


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
    """Runs a playbook as a durable graph. Today the LangGraph adapter implements it."""

    def start(self, run_id: str, initial: dict[str, Any]) -> EngineStatus: ...

    def resume(self, run_id: str, decision: GateDecision) -> EngineStatus: ...

    def continue_run(self, run_id: str) -> EngineStatus:
        """Carry on from the last checkpoint, for a run interrupted in the middle of a node."""
        ...

    def status(self, run_id: str) -> EngineStatus: ...

    def close(self) -> None: ...


# Builds the engine for one playbook: (state db path, stage names, stage runner, applier).
EngineFactory = Callable[[Path, list[str], StageRunner, Applier], WorkflowEngine]
