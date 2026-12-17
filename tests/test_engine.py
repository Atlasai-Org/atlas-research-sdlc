"""The Day 1 'done when': a playbook pauses at a gate, survives a restart and finishes."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from conftest import GOOD_DOC, Script, last_user_text, service
from langgraph.graph import END
from pydantic_ai.messages import ModelResponse, TextPart

from atlas_research_sdlc.app import catalog
from atlas_research_sdlc.domain.budget import USAGE_EVENT
from atlas_research_sdlc.domain.errors import PolicyViolation
from atlas_research_sdlc.domain.models import GateDecision, sha256_bytes
from atlas_research_sdlc.ports import END_NODE


def approve(svc, run_id, st):
    data = (svc.p.root / st.pending.artifact.path).read_bytes()
    d = GateDecision("approve", st.pending.stage, "Test Human", sha256=sha256_bytes(data))
    return svc.decide(run_id, d)


def test_pause_restart_finish(project):
    script = Script()
    svc = service(project, script)
    run_id, st = svc.start("demo", "Meeting notes to tickets")
    assert st.pending and st.pending.stage == "brief" and st.pending.kind == "review"
    assert st.pending.verifier["ok"]
    assert script.calls == 1
    svc.close()

    # A new process: everything comes back from .atlasai/state.db.
    svc2 = service(project, script)
    st = svc2.resume(run_id)
    assert st.pending.stage == "brief"
    st = approve(svc2, run_id, st)
    assert st.pending.stage == "outline"
    assert script.calls == 2  # approving did not re-run the brief agent
    st = approve(svc2, run_id, st)
    assert st.finished and not st.aborted
    assert set(st.values["approved"]) == {"brief", "outline"}
    assert svc2.p.runs.get_run(run_id).status == "done"


def test_reject_reruns_agent_with_feedback(project):
    seen = []

    def fn(messages, info):
        seen.append(last_user_text(messages))
        return ModelResponse(parts=[TextPart(GOOD_DOC)])

    script = Script(fn)
    svc = service(project, script)
    run_id, st = svc.start("demo", "idea")
    st = svc.decide(run_id, GateDecision("reject", "brief", "Test Human", comments="Add costs"))
    assert st.pending.stage == "brief"
    assert st.pending.artifact.version == 2
    assert "Add costs" in seen[-1]
    # v1 is kept next to v2
    assert (project / ".atlasai/artifacts" / run_id / "brief" / "v1.md").exists()


def test_abort(project):
    svc = service(project, Script())
    run_id, st = svc.start("demo", "idea")
    st = svc.decide(run_id, GateDecision("abort", "brief", "Test Human"))
    assert st.finished and st.aborted
    assert svc.p.runs.get_run(run_id).status == "aborted"


def test_run_ids_are_unique_and_sequenced(project):
    svc = service(project, Script())
    a, _ = svc.start("demo", "one")
    b, _ = svc.start("demo", "two")
    assert a.startswith("run-0001-") and b.startswith("run-0002-")
    assert len(a.split("-")[2]) == 4  # S10: random suffix


def test_end_node_is_what_langgraph_ends_a_graph_with():
    assert END_NODE == END


def test_reconcile_ignores_a_logged_decision_for_a_gate_the_run_has_passed(project):
    svc = service(project, Script())
    run_id, st = svc.start("demo", "idea")
    st = approve(svc, run_id, st)  # the run has moved on to the next gate
    later_stage = st.pending.stage
    svc.p.events.append(
        run_id,
        "human",
        "gate.decision",
        {"decision_id": "old", "stage": "brief", "action": "abort", "shown_sha256": None},
    )
    assert svc.reconcile(run_id) is None
    assert svc.status(run_id).pending.stage == later_stage  # nothing was replayed
    applied = svc.p.events.events(run_id, "gate.decision.applied")
    assert applied[-1].detail == {"decision_id": "old", "reconciled": "noop"}


def test_only_the_stage_owner_may_write_its_artifact(project):
    """S5: the core refuses an artifact from any agent the playbook does not name for the stage."""
    svc = service(project, Script())
    run_id, _ = svc.start("demo", "Meeting notes to tickets")
    _, playbook, _, _ = catalog.load_snapshot(svc.p.snapshots.load_snapshot(run_id))
    run = SimpleNamespace(run_id=run_id, playbook=playbook)
    with pytest.raises(PolicyViolation):
        svc._write_artifact(run, "brief", "planner", "x")
    ref = svc._write_artifact(run, "brief", playbook.stage("brief").agent, "# ok")
    assert ref.stage == "brief"


def test_raising_the_budget_lowers_the_spend_the_cap_check_sees(project):
    """The event `raise_budget` writes is the one `RunBudget` subtracts, so a raise takes effect."""
    svc = service(project, Script())
    run_id, _ = svc.start("demo", "Meeting notes to tickets")
    spent_by_the_first_stage, cap = svc.tokens(run_id)
    svc.p.events.append(run_id, "scribe", USAGE_EVENT, {"total_tokens": 500})
    used_before, _ = svc.tokens(run_id)
    assert used_before == spent_by_the_first_stage + 500  # the usage event is counted
    svc.raise_budget(run_id, 200)
    used_after, cap_after = svc.tokens(run_id)
    assert used_after == used_before - 200
    assert cap_after == cap  # the configured cap is unchanged; the raise reduces counted spend
