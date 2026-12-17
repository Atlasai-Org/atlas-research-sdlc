"""Compiles a playbook into a LangGraph StateGraph and runs it durably.

LangGraph in four ideas (you will see each one below):

1. **State** - a TypedDict (`RunState`) that every node reads. A node returns only the keys it
   changes, and LangGraph merges them into the state.
2. **Nodes and edges** - nodes are plain Python functions; edges say which node runs next.
   A node can also return `Command(goto=..., update=...)` to pick the next node itself at run time.
3. **Interrupts** - `interrupt(payload)` pauses the graph and hands `payload` to the caller. Later,
   `graph.invoke(Command(resume=value))` continues, and `interrupt()` returns `value`. Important:
   on resume LangGraph re-runs the interrupted node *from its start*, so code before `interrupt()`
   must be free of side effects.
4. **Checkpointer** - `SqliteSaver` writes the state to .atlasai/state.db after every node, keyed by
   `thread_id` (we use the run ID). That is why `atlasai resume` works from a fresh process.

For each stage ATLAS adds three nodes:

    <stage>  ->  gate_<stage>  ->  apply_<stage>  ->  next stage (or back to <stage> on reject)
    agent        interrupt()       side effects after the human decided (rule S1)

The gate is separate from the agent node so that resuming never pays for the model call again, and
the apply node is separate from the gate so that git commits (and day 2's issue pushes) happen only
after a decision, each with an idempotency key.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from atlas_research_sdlc.domain.models import ArtifactRef, GateDecision
from atlas_research_sdlc.ports import EngineStatus, GatePrompt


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


# A stage runner does the agent's work; an applier performs post-gate side effects and routes.
StageRunner = Callable[[str, RunState], dict[str, Any]]
Applier = Callable[[str, RunState, GateDecision, str], tuple[str, dict[str, Any]]]

END_NODE = END


def build_graph(
    stages: list[str], run_stage: StageRunner, apply: Applier
) -> StateGraph[RunState, None, RunState, RunState]:
    g = StateGraph(RunState)

    for i, stage in enumerate(stages):
        next_node = stages[i + 1] if i + 1 < len(stages) else END

        def agent_node(state: RunState, _stage: str = stage) -> dict[str, Any]:
            return run_stage(_stage, state)

        def gate_node(state: RunState, _stage: str = stage) -> Command[Any]:
            # Nothing before interrupt() may have side effects: this code re-runs on every resume.
            failure = state.get("failure")
            art = (state.get("artifacts") or {}).get(_stage)
            payload = {
                "kind": "failure" if failure else "review",
                "stage": _stage,
                "artifact": art,
                "verifier": (state.get("verifier") or {}).get(_stage),
                "reason": (failure or {}).get("reason") or state.get("notice"),
            }
            decision = interrupt(payload)  # <- the graph pauses here until a human decides
            return Command(goto=f"apply_{_stage}", update={"decision": decision})

        def apply_node(
            state: RunState, _stage: str = stage, _next: str = next_node
        ) -> Command[Any]:
            decision = GateDecision.from_dict(state["decision"] or {})
            goto, update = apply(_stage, state, decision, _next)
            return Command(goto=goto, update={"decision": None, **update})

        g.add_node(stage, agent_node)
        g.add_node(f"gate_{stage}", gate_node)
        g.add_node(f"apply_{stage}", apply_node)
        g.add_edge(stage, f"gate_{stage}")
    g.add_edge(START, stages[0])
    return g


class LangGraphEngine:
    """WorkflowEngine for one compiled playbook. One SQLite file holds every run's checkpoints."""

    def __init__(
        self, db_path: Path, stages: list[str], run_stage: StageRunner, apply: Applier
    ) -> None:
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._saver = SqliteSaver(self._conn)
        self.graph = build_graph(stages, run_stage, apply).compile(checkpointer=self._saver)

    @staticmethod
    def config(run_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": run_id}}

    def start(self, run_id: str, initial: dict[str, Any]) -> EngineStatus:
        # durability="sync": the checkpoint is on disk before invoke() returns (write order, S8).
        self.graph.invoke(cast("RunState", initial), self.config(run_id), durability="sync")
        return self.status(run_id)

    def resume(self, run_id: str, decision: GateDecision) -> EngineStatus:
        self.graph.invoke(
            Command(resume=decision.to_dict()), self.config(run_id), durability="sync"
        )
        return self.status(run_id)

    def status(self, run_id: str) -> EngineStatus:
        snap = self.graph.get_state(self.config(run_id))
        values = dict(snap.values or {})
        pending = None
        for task in snap.tasks:
            if task.interrupts:
                p = task.interrupts[0].value
                art = p.get("artifact")
                pending = GatePrompt(
                    kind=p["kind"],
                    stage=p["stage"],
                    artifact=ArtifactRef.from_dict(art) if art else None,
                    verifier=p.get("verifier"),
                    reason=p.get("reason"),
                )
                break
        finished = not snap.next
        return EngineStatus(
            finished=finished,
            aborted=values.get("status") == "aborted",
            pending=pending,
            values=values,
        )

    def close(self) -> None:
        self._conn.close()
