"""The Day 1 'done when': a playbook pauses at a gate, survives a restart and finishes."""

from __future__ import annotations

from conftest import GOOD_DOC, Script, service

from atlas_research_sdlc.domain.models import GateDecision, sha256_bytes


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
    assert svc2.p.events.get_run(run_id).status == "done"


def test_reject_reruns_agent_with_feedback(project):
    seen = []

    def fn(messages, info):
        from conftest import last_user_text
        from pydantic_ai.messages import ModelResponse, TextPart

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
    assert svc.p.events.get_run(run_id).status == "aborted"


def test_run_ids_are_unique_and_sequenced(project):
    svc = service(project, Script())
    a, _ = svc.start("demo", "one")
    b, _ = svc.start("demo", "two")
    assert a.startswith("run-0001-") and b.startswith("run-0002-")
    assert len(a.split("-")[2]) == 4  # S10: random suffix
