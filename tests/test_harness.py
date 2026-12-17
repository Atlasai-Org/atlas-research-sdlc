"""Inner harness: tool policy, verifier retries, honest failure, token cap, compression."""

from __future__ import annotations

from conftest import GOOD_DOC, Script, last_user_text, service
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.usage import RequestUsage

from atlas_research_sdlc.domain.models import GateDecision, sha256_bytes


def test_verifier_retry_then_success(project):
    def fn(messages, info):
        if "failed these automatic checks" in last_user_text(messages):
            return ModelResponse(parts=[TextPart(GOOD_DOC)])
        return ModelResponse(parts=[TextPart("## Summary\nonly this")])

    script = Script(fn)
    svc = service(project, script)
    run_id, st = svc.start("demo", "idea")
    assert st.pending.kind == "review" and st.pending.verifier["ok"]
    assert script.calls == 2
    kinds = [e.kind for e in svc.log(run_id)]
    assert "stage.verified" in kinds


def test_three_failures_go_to_failure_gate(project):
    script = Script(lambda m, i: ModelResponse(parts=[TextPart("no headings at all")]))
    svc = service(project, script)
    run_id, st = svc.start("demo", "idea")
    assert st.pending.kind == "failure"
    assert "missing section heading" in st.pending.reason
    assert script.calls == 3  # max_attempts
    # the last draft is kept so the human can fix it; retry runs the agent again
    assert st.pending.artifact is not None
    st = svc.decide(run_id, GateDecision("retry", "brief", "Test Human"))
    assert script.calls == 6 and st.pending.kind == "failure"


def test_tool_policy_denies_unlisted_tool(project):
    def fn(messages, info):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("web.fetch", {"url": "http://x"}, "c1")])
        return ModelResponse(parts=[TextPart(GOOD_DOC)])

    svc = service(project, Script(fn))
    run_id, _st = svc.start("demo", "idea")
    denied = [e for e in svc.log(run_id) if e.kind == "policy.denied"]
    assert denied and "not allowed" in denied[0].detail["error"]


def test_fs_read_refuses_secrets_and_ignored(project):
    (project / ".env").write_text("SECRET=1")
    (project / "notes.txt").write_text("plain notes")
    outputs = []

    def fn(messages, info):
        n = len(messages)
        if n == 1:
            return ModelResponse(parts=[ToolCallPart("fs.read", {"path": ".env"}, "c1")])
        if n == 3:
            outputs.append(messages[-1].parts[0].content)
            return ModelResponse(
                parts=[ToolCallPart("fs.read", {"path": ".atlasai/state.db"}, "c2")]
            )
        if n == 5:
            outputs.append(messages[-1].parts[0].content)
            return ModelResponse(parts=[ToolCallPart("fs.read", {"path": "notes.txt"}, "c3")])
        outputs.append(messages[-1].parts[0].content)
        return ModelResponse(parts=[TextPart(GOOD_DOC)])

    svc = service(project, Script(fn))
    svc.start("demo", "idea")
    assert outputs[0].startswith("DENIED")
    assert outputs[1].startswith("DENIED")
    assert "<untrusted" in outputs[2] and "plain notes" in outputs[2]


def test_token_cap_persists_across_resume(project):
    cfg = project / "atlasai.yaml"
    cfg.write_text(cfg.read_text().replace("per_run_tokens: 400000", "per_run_tokens: 200"))
    script = Script(
        lambda m, i: ModelResponse(
            parts=[TextPart(GOOD_DOC)], usage=RequestUsage(input_tokens=100, output_tokens=50)
        )
    )
    svc = service(project, script)
    run_id, st = svc.start("demo", "idea")
    assert svc.tokens(run_id) == (150, 200)
    svc.close()

    # New process: spend is read back from the events table, not reset.
    svc = service(project, script)
    st = svc.resume(run_id)
    data = (project / st.pending.artifact.path).read_bytes()
    st = svc.decide(
        run_id, GateDecision("approve", "brief", "Test Human", sha256=sha256_bytes(data))
    )
    # 'outline' is allowed one call (50 tokens left), then the cap is spent: honest failure,
    # and no retries are wasted on it.
    assert st.pending.kind == "failure" and "token cap" in (st.pending.reason or "")
    assert script.calls == 2
    svc.raise_budget(run_id, 1_000)  # logged as a human event
    st = svc.decide(run_id, GateDecision("retry", "outline", "Test Human"))
    assert st.pending.kind == "review"
    assert any(e.kind == "budget.raised" for e in svc.log(run_id))


def test_compression_keeps_conversation_bounded(project):
    cfg = project / "atlasai.yaml"
    text = (
        cfg.read_text()
        .replace("max_messages: 24", "max_messages: 6")
        .replace("max_steps: 12", "max_steps: 10")
    )
    cfg.write_text(text)
    lengths = []

    def fn(messages, info):
        lengths.append(len(messages))
        if info.function_tools == [] and "Summarise" in str(messages[0].parts[0].content):
            return ModelResponse(parts=[TextPart("summary of steps")])
        if sum(1 for _ in lengths) < 8:
            return ModelResponse(parts=[ToolCallPart("fs.list", {"path": "."}, f"c{len(lengths)}")])
        return ModelResponse(parts=[TextPart(GOOD_DOC)])

    svc = service(project, Script(fn))
    run_id, st = svc.start("demo", "idea")
    assert st.pending.kind == "review"
    trace = (project / ".atlasai/traces" / f"{run_id}.jsonl").read_text()
    assert "context.compressed" in trace
