"""RunService: the driving port. Every CLI command is one method here.

It owns the use cases (start, decide at a gate, resume, status) and the safety rules that span
several adapters: snapshots (S5, S7), sha256-pinned approvals (S4), post-gate side effects with
idempotency keys (S1), write order and reconcile (S8), the run branch (S9) and run IDs (S10).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from atlas_research_sdlc.config import STATE_DIR
from atlas_research_sdlc.domain.budget import RAISED_EVENT
from atlas_research_sdlc.domain.errors import (
    AtlasError,
    PolicyViolation,
    SchemaMismatch,
    StaleApproval,
)
from atlas_research_sdlc.domain.models import (
    AGENT_AUTHOR_EMAIL,
    AGENT_AUTHOR_NAME,
    RUN_SCHEMA_VERSION,
    AgentSpec,
    ArtifactRef,
    Event,
    GateDecision,
    Message,
    Playbook,
    RunRecord,
    VerifierReport,
    new_run_id,
)
from atlas_research_sdlc.harness.budget import RunBudget
from atlas_research_sdlc.harness.harness import AgentHarness, HarnessResult, HarnessTask
from atlas_research_sdlc.harness.tools import ToolContext, ToolRegistry
from atlas_research_sdlc.harness.verifiers import run_verifiers
from atlas_research_sdlc.ports import (
    END_NODE,
    ArtifactStorePort,
    EngineFactory,
    EngineStatus,
    EventLogPort,
    ModelPort,
    RepositoryPort,
    RunLockPort,
    RunRegistryPort,
    RunState,
    SearchEnginePort,
    SnapshotStorePort,
    TracerPort,
    WorkflowEngine,
)

from . import catalog


@dataclass
class Ports:
    """Everything the service needs from the outside, as ports. Built by `app.wiring`."""

    root: Path
    model: ModelPort  # tiers from the current atlasai.yaml (used by `ask`)
    model_factory: Callable[[dict[str, str]], ModelPort]  # tiers from a run's snapshot (S5)
    store: ArtifactStorePort
    runs: RunRegistryPort
    events: EventLogPort
    snapshots: SnapshotStorePort
    locks: RunLockPort
    trace: TracerPort
    search: SearchEnginePort
    repo: RepositoryPort
    engine_factory: EngineFactory


@dataclass
class _RunCtx:
    """What the node bodies of one run need. Built once per run from its snapshot."""

    run_id: str
    playbook: Playbook
    agents: dict[str, AgentSpec]
    stages: list[str]
    harness: AgentHarness
    context_md: str


class RunService:
    """The application service for runs: the one entry point the CLI (and later an MCP server or
    dashboard) uses to do anything with a run.

    A run is one playbook executed for one idea. This class is not the workflow itself. It
    coordinates the pieces around it, each reached through a port:

    - starts a run (`start`), and reports where it stands (`status`, `runs`, `log`, `tokens`);
    - applies the human's decision at a gate (`decide`), after checking it is allowed (S4, S8);
    - recovers from a crash or a stopped stage (`resume`, `reconcile`);
    - lets a human edit an artifact and re-checks it (`prepare_edit`, `verify_edit`);
    - runs the work of each stage for the workflow engine (`_run_stage`: agent harness, then the
      artifact write) and its post-gate step (`_apply`: git commit and other side effects).

    It decides nothing about how a graph runs (the `WorkflowEngine` does) or how a model is called
    (the `ModelPort` does). Operations that advance a run (`start`, `decide`, `resume`,
    `reconcile`) hold the per-run lock, so two processes cannot move the same run at once.
    Built once by `app/wiring.py`, which supplies the adapters as `Ports`.
    """

    def __init__(self, ports: Ports, config_text: str | None = None) -> None:
        self.p = ports
        self.config_text = config_text
        self._engines: dict[str, WorkflowEngine] = {}
        self._models: dict[str, ModelPort] = {}

    # ================================================================ helpers
    @property
    def db_path(self) -> Path:
        return self.p.root / STATE_DIR / "state.db"

    def _branch(self, run_id: str) -> str:
        return f"atlasai/{run_id}"

    def _human(self) -> tuple[str, str]:
        return self.p.repo.human_author()

    def _engine(self, run_id: str) -> WorkflowEngine:
        if run_id in self._engines:
            return self._engines[run_id]
        record = self.p.runs.get_run(run_id)
        if record.schema_version != RUN_SCHEMA_VERSION:
            # Rule S7: never resume a graph whose shape this version does not understand.
            raise SchemaMismatch(
                f"{run_id} was started with run schema v{record.schema_version}; this ATLAS "
                f"uses v{RUN_SCHEMA_VERSION}. Finish it with the version that started it, or start "
                "a new run."
            )
        snap = self.p.snapshots.load_snapshot(run_id)
        config, playbook, agents, context_md = catalog.load_snapshot(snap)
        stages = [s.name for s in playbook.stages]
        budget = RunBudget(self.p.events, run_id, config.budget.per_run_tokens)
        model = self.p.model_factory(config.models)  # the run's own tiers, from its snapshot
        self._models[run_id] = model
        harness = AgentHarness(model, self.p.trace, budget, config.limits)

        run = _RunCtx(run_id, playbook, agents, stages, harness, context_md)
        engine = self.p.engine_factory(
            self.db_path,
            stages,
            lambda stage, state: self._run_stage(run, stage, state),
            lambda stage, state, d, nxt: self._apply(run, stage, state, d, nxt),
        )
        self._engines[run_id] = engine
        return engine

    # ================================================================ agent node body
    def _pinned_inputs(
        self, run: _RunCtx, stage: str, state: RunState
    ) -> tuple[dict[str, ArtifactRef], str | None]:
        """The approved artifacts of earlier stages, each re-checked against its hash (rule S4)."""
        inputs: dict[str, ArtifactRef] = {}
        for prev in run.stages[: run.stages.index(stage)]:
            ref = ArtifactRef.from_dict(state["approved"][prev])
            try:
                self.p.store.verify_pinned(ref)
            except StaleApproval as e:
                return inputs, str(e)
            inputs[prev] = ref
        return inputs, None

    def _write_artifact(self, run: _RunCtx, stage: str, author: str, content: str) -> ArtifactRef:
        """Rule S5: only the agent the playbook names for a stage writes its artifact.

        The harness, not the model, writes the file, into the stage's own folder. The playbook
        (domain) says who owns the stage, so the check lives here and not in the store adapter.
        """
        owner = run.playbook.stage(stage).agent
        if author != owner:
            raise PolicyViolation(f"agent '{author}' may not write artifacts of stage '{stage}'")
        return self.p.store.write(run.run_id, stage, author, content)

    def _run_stage(self, run: _RunCtx, stage: str, state: RunState) -> dict[str, Any]:
        spec = run.playbook.stage(stage)
        agent = run.agents[spec.agent]
        inputs, stale = self._pinned_inputs(run, stage, state)
        if stale:
            failure = {"stage": stage, "reason": stale}
            self.p.events.append(run.run_id, agent.name, "stage.failed", failure)
            return {"failure": failure, "notice": None}
        ctx = ToolContext(
            run_id=run.run_id,
            stage=stage,
            agent=agent.name,
            root=self.p.root,
            inputs=inputs,
            store=self.p.store,
            events=self.p.events,
            search=self.p.search,
            repo=self.p.repo,
        )
        task = HarnessTask(
            idea=state["idea"],
            stage=stage,
            inputs=list(inputs),
            feedback=(state.get("feedback") or {}).get(stage),
            project_context=run.context_md,
        )
        self.p.events.append(run.run_id, agent.name, "stage.started", {"stage": stage})
        result = run.harness.run(agent, task, ToolRegistry(agent.tools), ctx)
        update: dict[str, Any] = {"notice": None}
        if result.content:
            ref = self._write_artifact(run, stage, agent.name, result.content)
            self.p.events.append(
                run.run_id,
                agent.name,
                "artifact.written",
                {"stage": stage, "path": ref.path, "sha256": ref.sha256, "version": ref.version},
            )
            update["artifacts"] = {**(state.get("artifacts") or {}), stage: ref.to_dict()}
        if result.report:
            update["verifier"] = {**(state.get("verifier") or {}), stage: result.report.to_dict()}
        update["failure"] = self._record_outcome(run, stage, agent.name, result)
        return update

    def _record_outcome(
        self, run: _RunCtx, stage: str, agent_name: str, result: HarnessResult
    ) -> dict[str, Any] | None:
        """Log verified/failed and return the failure to put in the state (None when it passed)."""
        if result.ok:
            detail = {"stage": stage, "attempts": result.attempts}
            self.p.events.append(run.run_id, agent_name, "stage.verified", detail)
            return None
        failure = {"stage": stage, "reason": result.reason, "attempts": result.attempts}
        self.p.events.append(run.run_id, agent_name, "stage.failed", failure)
        return failure

    # ================================================================ apply node body (rule S1)
    def _apply(
        self, run: _RunCtx, stage: str, state: RunState, d: GateDecision, next_node: str
    ) -> tuple[str, dict[str, Any]]:
        """Post-gate step: the only place a decision causes side effects."""
        agent = run.agents[run.playbook.stage(stage).agent]
        art = (state.get("artifacts") or {}).get(stage)
        ref = ArtifactRef.from_dict(art) if art else None

        if d.action == "abort":
            self._commit_decision(run.run_id, stage, d, None)
            self.p.runs.set_status(run.run_id, "aborted")
            return END_NODE, {"status": "aborted"}
        if d.action == "retry":
            self._commit_decision(run.run_id, stage, d, None)
            return stage, {"failure": None}
        if d.action == "reject":
            if ref:
                self._commit_artifact(run.run_id, ref, agent.name, agent.sha256, agent.tier)
            self._commit_decision(run.run_id, stage, d, ref)
            fb = {**(state.get("feedback") or {}), stage: d.comments or ""}
            return stage, {"feedback": fb, "failure": None}
        return self._apply_approve(run, stage, state, d, ref, next_node)

    @staticmethod
    def _approval_problem(d: GateDecision, target: ArtifactRef | None) -> str | None:
        """Why an approval cannot be applied (rule S4), or None when it pins exactly `target`."""
        if target is None:
            return "there is no artifact to approve"
        if d.sha256 != target.sha256:
            return "the approval does not match the artifact shown"
        return None

    def _apply_approve(
        self,
        run: _RunCtx,
        stage: str,
        state: RunState,
        d: GateDecision,
        ref: ArtifactRef | None,
        next_node: str,
    ) -> tuple[str, dict[str, Any]]:
        agent = run.agents[run.playbook.stage(stage).agent]
        target = d.edited or ref  # the decision must pin exactly the bytes that will be used
        problem = self._approval_problem(d, target)
        if problem is None and target is not None:
            try:
                self.p.store.verify_pinned(target)
            except StaleApproval as e:
                problem = str(e)
        if problem is not None or target is None:
            self.p.events.append(
                run.run_id, "atlasai", "gate.approval_rejected", {"stage": stage, "reason": problem}
            )
            return f"gate_{stage}", {"notice": f"Approval not applied: {problem}"}
        if ref and (d.edited is None or ref.path != d.edited.path):
            self._commit_artifact(run.run_id, ref, agent.name, agent.sha256, agent.tier)
        if d.edited:
            self._commit_artifact(run.run_id, d.edited, f"human:{d.decided_by}", None, None)
        self._commit_decision(run.run_id, stage, d, target)
        update: dict[str, Any] = {
            "approved": {**(state.get("approved") or {}), stage: target.to_dict()},
            "failure": None,
            "artifacts": {**(state.get("artifacts") or {}), stage: target.to_dict()},
        }
        if next_node == END_NODE:
            update["status"] = "done"
            self.p.runs.set_status(run.run_id, "done")
            self.p.events.append(run.run_id, "atlasai", "run.finished", {})
        return next_node, update

    # ================================================================ git audit trail
    def _git_ok(self, run_id: str) -> bool:
        if self.p.repo.is_repo():
            return True
        if not self.p.events.events(run_id, "git.skipped"):
            self.p.events.append(run_id, "atlasai", "git.skipped", {"reason": "not a git repo"})
        return False

    def _commit_artifact(
        self, run_id: str, ref: ArtifactRef, author: str, agent_sha: str | None, tier: str | None
    ) -> None:
        if not self._git_ok(run_id):
            return
        human = author.startswith("human:")
        trailers = [f"Atlasai-Run: {run_id}", f"Atlasai-Stage: {ref.stage}"]
        if human:
            trailers.append(f"Atlasai-Edited-By: {author[6:]}")
        else:
            trailers += [
                f"Atlasai-Agent: {author}",
                f"Atlasai-Agent-Version: {(agent_sha or '')[:12]}",
                f"Atlasai-Model: {self._models[run_id].model_name(tier or 'reasoning')}",
            ]
        trailers += [
            f"Atlasai-Artifact-Sha256: {ref.sha256}",
            f"Atlasai-Trace: {STATE_DIR}/traces/{run_id}.jsonl",
        ]
        verb = "edit" if human else "draft"
        msg = f"docs({ref.stage}): {verb} v{ref.version} for {run_id}\n\n" + "\n".join(trailers)
        data = (self.p.root / ref.path).read_bytes()
        who = self._human() if human else (AGENT_AUTHOR_NAME, AGENT_AUTHOR_EMAIL)
        self.p.repo.commit_files(
            self._branch(run_id),
            self.p.runs.get_run(run_id).base_commit,
            {ref.path: data},
            msg,
            who,
            idempotency_key=f"{run_id}:{ref.stage}:v{ref.version}:{ref.sha256[:16]}",
        )

    def _commit_decision(
        self, run_id: str, stage: str, d: GateDecision, ref: ArtifactRef | None
    ) -> None:
        if not self._git_ok(run_id):
            return
        record_path = f"{STATE_DIR}/artifacts/{run_id}/{stage}/decision-{d.decision_id}.json"
        body = json.dumps(d.to_dict(), indent=2, sort_keys=True).encode()
        trailers = [
            f"Atlasai-Run: {run_id}",
            f"Atlasai-Gate: {stage}",
            f"Atlasai-Decision: {d.action}",
            f"Atlasai-Decision-Id: {d.decision_id}",
            f"Atlasai-Decided-Via: {d.via}",
        ]
        if ref and d.action == "approve":
            trailers.append(f"Atlasai-Approved-Sha256: {ref.sha256}")
        if d.verifier_override:
            trailers.append("Atlasai-Verifier-Override: true")
        subject = f"gate({stage}): {d.action}" + (f" v{ref.version}" if ref else "")
        comments = f"\n\n{d.comments}" if d.comments else ""
        self.p.repo.commit_files(
            self._branch(run_id),
            self.p.runs.get_run(run_id).base_commit,
            {record_path: body},
            f"{subject}{comments}\n\n" + "\n".join(trailers),
            self._human(),
            idempotency_key=f"{run_id}:{stage}:decision:{d.decision_id}",
        )

    # ================================================================ use cases
    def start(self, playbook: str, idea: str) -> tuple[str, EngineStatus]:
        if self.config_text is None:
            raise AtlasError("no atlasai.yaml loaded")
        snap = catalog.build_snapshot(self.p.root, self.config_text, playbook)
        run_id = new_run_id(self.p.runs.next_sequence())
        base = self.p.repo.head_commit() if self.p.repo.is_repo() else None
        self.p.runs.create_run(
            RunRecord(
                run_id,
                playbook,
                idea,
                RUN_SCHEMA_VERSION,
                "running",
                datetime.now(UTC).isoformat(timespec="seconds"),
                base,
            )
        )
        self.p.snapshots.save_snapshot(run_id, snap)
        self.p.events.append(
            run_id,
            self._human()[0],
            "run.started",
            {"playbook": playbook, "idea": idea, "base_commit": base},
        )
        with self.p.locks.lock(run_id):
            st = self._engine(run_id).start(
                run_id,
                {
                    "run_id": run_id,
                    "idea": idea,
                    "artifacts": {},
                    "approved": {},
                    "verifier": {},
                    "feedback": {},
                    "failure": None,
                    "decision": None,
                    "notice": None,
                    "status": "running",
                },
            )
        return run_id, st

    def status(self, run_id: str) -> EngineStatus:
        return self._engine(run_id).status(run_id)

    def decide(self, run_id: str, decision: GateDecision) -> EngineStatus:
        with self.p.locks.lock(run_id):
            engine = self._engine(run_id)
            st = engine.status(run_id)
            if not st.pending or st.pending.stage != decision.stage:
                raise AtlasError(f"{run_id} is not waiting at the '{decision.stage}' gate")
            allowed = {
                "review": {"approve", "reject", "abort"},
                "failure": {"retry", "abort", "approve"},
            }[st.pending.kind]
            if decision.action not in allowed:
                raise AtlasError(f"'{decision.action}' is not possible at a {st.pending.kind} gate")
            if (
                st.pending.kind == "failure"
                and decision.action == "approve"
                and not decision.edited
            ):
                raise AtlasError("at a failure gate you can approve only an artifact you edited")
            # Rule S8 write order: 1) event row, 2) git commit (apply node), 3) checkpoint.
            self.p.events.append(
                run_id,
                decision.decided_by,
                "gate.decision",
                {
                    **decision.to_dict(),
                    "shown_sha256": st.pending.artifact.sha256 if st.pending.artifact else None,
                },
            )
            st = engine.resume(run_id, decision)
            self.p.events.append(
                run_id, "atlasai", "gate.decision.applied", {"decision_id": decision.decision_id}
            )
        return st

    def reconcile(self, run_id: str) -> EngineStatus | None:
        """Replay a logged decision whose checkpoint never landed (crash between steps, rule S8).

        The whole check-then-act runs under the run lock. Without it, another process could be
        half-way through `decide()` (decision logged, not yet applied), and we would replay that
        decision into whatever gate the graph has since reached. The lock is re-entrant.
        """
        with self.p.locks.lock(run_id):
            applied = {
                e.detail.get("decision_id")
                for e in self.p.events.events(run_id, "gate.decision.applied")
            }
            pending = [
                e
                for e in self.p.events.events(run_id, "gate.decision")
                if e.detail.get("decision_id") not in applied
            ]
            if not pending:
                return None
            last = pending[-1]
            st = self.status(run_id)
            shown = last.detail.get("shown_sha256")
            same_gate = (
                st.pending is not None
                and st.pending.stage == last.detail.get("stage")
                and (st.pending.artifact.sha256 if st.pending.artifact else None) == shown
            )
            detail = {k: v for k, v in last.detail.items() if k != "shown_sha256"}
            if not same_gate:
                # The checkpoint already moved past that gate; mark the decision as applied.
                self.p.events.append(
                    run_id,
                    "atlasai",
                    "gate.decision.applied",
                    {"decision_id": detail.get("decision_id"), "reconciled": "noop"},
                )
                return None
            decision = GateDecision.from_dict(detail)
            st = self._engine(run_id).resume(run_id, decision)
            self.p.events.append(
                run_id,
                "atlasai",
                "gate.decision.applied",
                {"decision_id": decision.decision_id, "reconciled": "replayed"},
            )
            return st

    def resume(self, run_id: str) -> EngineStatus:
        """Continue a run: reconcile first, then re-run a node that crashed, if any."""
        with self.p.locks.lock(run_id):  # one lock around reconcile, status and continue
            replayed = self.reconcile(run_id)
            if replayed is not None:
                return replayed
            st = self.status(run_id)
            if st.pending or st.finished:
                return st
            return self._engine(run_id).continue_run(run_id)  # interrupted mid-node

    def prepare_edit(self, run_id: str, stage: str) -> ArtifactRef:
        st = self.status(run_id)
        if not st.pending or st.pending.stage != stage or not st.pending.artifact:
            raise AtlasError(f"{run_id} has no artifact to edit at '{stage}'")
        return self.p.store.copy_for_edit(st.pending.artifact, f"human:{self._human()[0]}")

    def verify_edit(
        self, run_id: str, stage: str, ref: ArtifactRef
    ) -> tuple[ArtifactRef, VerifierReport]:
        """Re-run the agent's verifier on a human edit, so its result is shown before approval."""
        snap = self.p.snapshots.load_snapshot(run_id)
        _, playbook, agents, _ = catalog.load_snapshot(snap)
        ref = self.p.store.rehash(ref)
        text = self.p.store.read(ref)
        report = run_verifiers(agents[playbook.stage(stage).agent].verify, text)
        self.p.events.append(
            run_id,
            self._human()[0],
            "artifact.edited",
            {"stage": stage, "path": ref.path, "sha256": ref.sha256, "verifier": report.to_dict()},
        )
        return ref, report

    def raise_budget(self, run_id: str, tokens: int) -> None:
        self.p.events.append(run_id, self._human()[0], RAISED_EVENT, {"tokens": tokens})

    def tokens(self, run_id: str) -> tuple[int, int]:
        snap = self.p.snapshots.load_snapshot(run_id)
        config, *_ = catalog.load_snapshot(snap)
        cap = config.budget.per_run_tokens
        return RunBudget(self.p.events, run_id, cap).used, cap

    def runs(self) -> list[RunRecord]:
        return self.p.runs.list_runs()

    def log(self, run_id: str) -> list[Event]:
        self.p.runs.get_run(run_id)
        return self.p.events.events(run_id)

    def human_name(self) -> str:
        return self._human()[0]

    def ask(self, question: str, tier: str = "reasoning") -> str:
        reply = self.p.model.complete(tier, [Message("user", question)])
        return reply.text

    def close(self) -> None:
        for e in self._engines.values():
            e.close()
        self._engines.clear()
