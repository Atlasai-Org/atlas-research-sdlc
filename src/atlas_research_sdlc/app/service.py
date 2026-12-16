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
from atlas_research_sdlc.domain.errors import AtlasError, SchemaMismatch, StaleApproval
from atlas_research_sdlc.domain.models import (
    AGENT_AUTHOR_EMAIL,
    AGENT_AUTHOR_NAME,
    RUN_SCHEMA_VERSION,
    ArtifactRef,
    GateDecision,
    Message,
    VerifierReport,
    new_run_id,
)
from atlas_research_sdlc.engine.langgraph_engine import END_NODE, LangGraphEngine, RunState
from atlas_research_sdlc.harness.budget import RunBudget
from atlas_research_sdlc.harness.harness import AgentHarness, HarnessTask
from atlas_research_sdlc.harness.tools import ToolContext, ToolRegistry
from atlas_research_sdlc.harness.verifiers import run_verifiers
from atlas_research_sdlc.ports import (
    ArtifactStorePort,
    EngineStatus,
    Event,
    EventStorePort,
    ModelPort,
    RepoPort,
    RunRecord,
    SearchPort,
    TracePort,
)

from . import catalog


@dataclass
class Ports:
    """Everything the service needs from the outside, as ports. Built by `app.wiring`."""

    root: Path
    model: ModelPort  # tiers from the current atlasai.yaml (used by `ask`)
    model_factory: Callable[[dict[str, str]], ModelPort]  # tiers from a run's snapshot (S5)
    store: ArtifactStorePort
    events: EventStorePort
    trace: TracePort
    search: SearchPort
    repo: RepoPort


class RunService:
    def __init__(self, ports: Ports, config_text: str | None = None) -> None:
        self.p = ports
        self.config_text = config_text
        self._engines: dict[str, LangGraphEngine] = {}
        self._models: dict[str, ModelPort] = {}

    # ================================================================ helpers
    @property
    def db_path(self) -> Path:
        return self.p.root / STATE_DIR / "state.db"

    def _branch(self, run_id: str) -> str:
        return f"atlasai/{run_id}"

    def _human(self) -> tuple[str, str]:
        human = getattr(self.p.repo, "human_author", None)
        return human() if human else (self.p.repo.user_name(), "human@localhost")

    def _engine(self, run_id: str) -> LangGraphEngine:
        if run_id in self._engines:
            return self._engines[run_id]
        record = self.p.events.get_run(run_id)
        if record.schema_version != RUN_SCHEMA_VERSION:
            # Rule S7: never resume a graph whose shape this version does not understand.
            raise SchemaMismatch(
                f"{run_id} was started with run schema v{record.schema_version}; this ATLAS "
                f"uses v{RUN_SCHEMA_VERSION}. Finish it with the version that started it, or start "
                "a new run."
            )
        snap = self.p.events.load_snapshot(run_id)
        config, playbook, agents, context_md = catalog.load_snapshot(snap)
        stages = [s.name for s in playbook.stages]
        budget = RunBudget(self.p.events, run_id, config.budget.per_run_tokens)
        model = self.p.model_factory(config.models)  # the run's own tiers, from its snapshot
        self._models[run_id] = model
        harness = AgentHarness(model, self.p.trace, budget, config.limits)

        # ------------------------------------------------ agent node body
        def run_stage(stage: str, state: RunState) -> dict[str, Any]:
            spec = playbook.stage(stage)
            agent = agents[spec.agent]
            idx = stages.index(stage)
            inputs: dict[str, ArtifactRef] = {}
            for prev in stages[:idx]:
                ref = ArtifactRef.from_dict(state["approved"][prev])
                try:
                    self.p.store.verify_pinned(ref)  # rule S4: inputs are the approved bytes
                except StaleApproval as e:
                    return {"failure": {"stage": stage, "reason": str(e)}}
                inputs[prev] = ref
            ctx = ToolContext(
                run_id=run_id,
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
                project_context=context_md,
            )
            self.p.events.append(run_id, agent.name, "stage.started", {"stage": stage})
            result = harness.run(agent, task, ToolRegistry(agent.tools), ctx)
            update: dict[str, Any] = {"notice": None}
            if result.content:
                # The harness, not the model, writes the file, into the stage's own folder (S5).
                ref = self.p.store.write(run_id, stage, agent.name, spec.agent, result.content)
                self.p.events.append(
                    run_id,
                    agent.name,
                    "artifact.written",
                    {
                        "stage": stage,
                        "path": ref.path,
                        "sha256": ref.sha256,
                        "version": ref.version,
                    },
                )
                update["artifacts"] = {**(state.get("artifacts") or {}), stage: ref.to_dict()}
            if result.report:
                update["verifier"] = {
                    **(state.get("verifier") or {}),
                    stage: result.report.to_dict(),
                }
            if result.ok:
                update["failure"] = None
                self.p.events.append(
                    run_id,
                    agent.name,
                    "stage.verified",
                    {"stage": stage, "attempts": result.attempts},
                )
            else:
                update["failure"] = {
                    "stage": stage,
                    "reason": result.reason,
                    "attempts": result.attempts,
                }
                self.p.events.append(
                    run_id,
                    agent.name,
                    "stage.failed",
                    {"stage": stage, "reason": result.reason, "attempts": result.attempts},
                )
            return update

        # ------------------------------------------------ apply node body (post-gate, rule S1)
        def apply(
            stage: str, state: RunState, d: GateDecision, next_node: str
        ) -> tuple[str, dict[str, Any]]:
            spec = playbook.stage(stage)
            agent = agents[spec.agent]
            art = (state.get("artifacts") or {}).get(stage)
            ref = ArtifactRef.from_dict(art) if art else None

            if d.action == "abort":
                self._commit_decision(run_id, stage, d, None)
                self.p.events.set_status(run_id, "aborted")
                return END_NODE, {"status": "aborted"}

            if d.action == "retry":
                self._commit_decision(run_id, stage, d, None)
                return stage, {"failure": None}

            if d.action == "reject":
                if ref:
                    self._commit_artifact(run_id, ref, agent.name, agent.sha256, agent.tier)
                self._commit_decision(run_id, stage, d, ref)
                fb = {**(state.get("feedback") or {}), stage: d.comments or ""}
                return stage, {"feedback": fb, "failure": None}

            # approve: the decision must pin exactly the bytes that will be used (rule S4)
            target = d.edited or ref
            try:
                if target is None:
                    raise StaleApproval("there is no artifact to approve")
                if d.sha256 != target.sha256:
                    raise StaleApproval("the approval does not match the artifact shown")
                self.p.store.verify_pinned(target)
            except StaleApproval as e:
                self.p.events.append(
                    run_id, "atlasai", "gate.approval_rejected", {"stage": stage, "reason": str(e)}
                )
                return f"gate_{stage}", {"notice": f"Approval not applied: {e}"}
            if ref and (d.edited is None or ref.path != d.edited.path):
                self._commit_artifact(run_id, ref, agent.name, agent.sha256, agent.tier)
            if d.edited:
                self._commit_artifact(run_id, d.edited, f"human:{d.decided_by}", None, None)
            self._commit_decision(run_id, stage, d, target)
            approved = {**(state.get("approved") or {}), stage: target.to_dict()}
            update: dict[str, Any] = {
                "approved": approved,
                "failure": None,
                "artifacts": {**(state.get("artifacts") or {}), stage: target.to_dict()},
            }
            if next_node == END_NODE:
                update["status"] = "done"
                self.p.events.set_status(run_id, "done")
                self.p.events.append(run_id, "atlasai", "run.finished", {})
            return next_node, update

        engine = LangGraphEngine(self.db_path, stages, run_stage, apply)
        self._engines[run_id] = engine
        return engine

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
            self.p.events.get_run(run_id).base_commit,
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
            self.p.events.get_run(run_id).base_commit,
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
        run_id = new_run_id(self.p.events.next_sequence())
        base = self.p.repo.head_commit() if self.p.repo.is_repo() else None
        self.p.events.create_run(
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
        self.p.events.save_snapshot(run_id, snap)
        self.p.events.append(
            run_id,
            self._human()[0],
            "run.started",
            {"playbook": playbook, "idea": idea, "base_commit": base},
        )
        with self.p.events.lock(run_id):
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
        with self.p.events.lock(run_id):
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
        """Replay a logged decision whose checkpoint never landed (crash between steps, rule S8)."""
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
        with self.p.events.lock(run_id):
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
        replayed = self.reconcile(run_id)
        if replayed is not None:
            return replayed
        st = self.status(run_id)
        if st.pending or st.finished:
            return st
        with self.p.events.lock(run_id):  # interrupted mid-node: continue from the checkpoint
            engine = self._engine(run_id)
            engine.graph.invoke(None, engine._config(run_id), durability="sync")
            return engine.status(run_id)

    def prepare_edit(self, run_id: str, stage: str) -> ArtifactRef:
        st = self.status(run_id)
        if not st.pending or st.pending.stage != stage or not st.pending.artifact:
            raise AtlasError(f"{run_id} has no artifact to edit at '{stage}'")
        return self.p.store.copy_for_edit(st.pending.artifact, f"human:{self._human()[0]}")

    def verify_edit(
        self, run_id: str, stage: str, ref: ArtifactRef
    ) -> tuple[ArtifactRef, VerifierReport]:
        """Re-run the agent's verifier on a human edit, so its result is shown before approval."""
        snap = self.p.events.load_snapshot(run_id)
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
        self.p.events.append(run_id, self._human()[0], "budget.raised", {"tokens": tokens})

    def tokens(self, run_id: str) -> tuple[int, int]:
        snap = self.p.events.load_snapshot(run_id)
        config, *_ = catalog.load_snapshot(snap)
        return self.p.events.tokens_used(run_id), config.budget.per_run_tokens

    def runs(self) -> list[RunRecord]:
        return self.p.events.list_runs()

    def log(self, run_id: str) -> list[Event]:
        self.p.events.get_run(run_id)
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
