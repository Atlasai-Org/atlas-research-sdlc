from __future__ import annotations

import re
from pathlib import Path

from conftest import GOOD_DOC, Script, git, service
from pydantic_ai.messages import ModelResponse, TextPart
from typer.testing import CliRunner

import atlas_research_sdlc.cli.main as cli

runner = CliRunner()


def test_init_creates_files(tmp_path):
    r = runner.invoke(cli.app, ["init", "--root", str(tmp_path)])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "atlasai.yaml").exists()
    assert (tmp_path / "CONTEXT.md").exists()
    assert (tmp_path / ".atlasai" / "artifacts").is_dir()
    r = runner.invoke(cli.app, ["init", "--root", str(tmp_path)])  # idempotent
    assert r.exit_code == 0 and "created" not in r.output


def test_run_gate_prompts_to_finish(project, monkeypatch):
    script = Script()
    monkeypatch.setattr(cli, "_service", lambda root: service(project, script))
    r = runner.invoke(cli.app, ["run", "demo", "an idea", "--root", str(project)], input="a\na\n")
    assert r.exit_code == 0, r.output
    assert "gate: brief (review)" in r.output
    assert "verifier: passed" in r.output
    assert "finished" in r.output
    r = runner.invoke(cli.app, ["status", "--root", str(project)])
    assert "done" in r.output


def test_quit_then_resume(project, monkeypatch):
    script = Script()
    monkeypatch.setattr(cli, "_service", lambda root: service(project, script))
    r = runner.invoke(cli.app, ["run", "demo", "an idea", "--root", str(project)], input="q\n")
    assert "paused at the 'brief' gate" in r.output
    r = runner.invoke(cli.app, ["resume", "--root", str(project)], input="r\nmore detail\nq\n")
    assert r.exit_code == 0, r.output
    assert script.calls == 2
    r = runner.invoke(cli.app, ["resume", "--root", str(project)], input="b\ny\n")
    assert "aborted" in r.output


def test_unknown_playbook(project, monkeypatch):
    monkeypatch.setattr(cli, "_service", lambda root: service(project, Script()))
    r = runner.invoke(cli.app, ["run", "nope", "x", "--root", str(project)])
    assert r.exit_code == 1 and "unknown playbook" in r.output


def test_missing_config(tmp_path):
    r = runner.invoke(cli.app, ["status", "--root", str(tmp_path)])
    assert r.exit_code == 1 and "atlasai init" in r.output


# ------------------------------------------------------------------ the edit flow and failure gates


def _edit_with(text):
    def fake_edit(filename=None, editor=None, **_):
        Path(filename).write_text(text)

    return fake_edit


def _start(project, monkeypatch, script, text_for_edit=None):
    monkeypatch.setattr(cli, "_service", lambda root: service(project, script))
    if text_for_edit is not None:
        monkeypatch.setattr(cli.click, "edit", _edit_with(text_for_edit))


def _run_id(output):
    return re.search(r"started (run-\S+)", output).group(1)


def _decisions(project, run_id):
    events = service(project, Script()).log(run_id)
    return [e.detail for e in events if e.kind == "gate.decision"]


def test_a_passing_human_edit_is_committed_with_the_editor_trailer(project, monkeypatch):
    _start(project, monkeypatch, Script(), GOOD_DOC + "\nEdited by a human.\n")
    r = runner.invoke(cli.app, ["run", "demo", "idea", "--root", str(project)], input="e\ny\nq\n")
    assert "verifier on your edit: passed" in r.output
    log = git(project, "log", f"atlasai/{_run_id(r.output)}", "--format=%B")
    assert "Atlasai-Edited-By: Test Human" in log
    assert _decisions(project, _run_id(r.output))[0]["verifier_override"] is False


def test_approving_a_failing_edit_is_logged_as_a_verifier_override(project, monkeypatch):
    _start(project, monkeypatch, Script(), "no headings here")
    r = runner.invoke(cli.app, ["run", "demo", "idea", "--root", str(project)], input="e\ny\nq\n")
    assert "verifier on your edit: failed" in r.output
    decisions = _decisions(project, _run_id(r.output))
    assert decisions[0]["action"] == "approve" and decisions[0]["verifier_override"] is True


def test_declining_to_approve_a_failing_edit_leaves_the_run_at_the_gate(project, monkeypatch):
    _start(project, monkeypatch, Script(), "no headings here")
    r = runner.invoke(cli.app, ["run", "demo", "idea", "--root", str(project)], input="e\nn\nq\n")
    assert "paused at the 'brief' gate" in r.output
    assert _decisions(project, _run_id(r.output)) == []


def test_r_at_a_failure_gate_retries_instead_of_rejecting(project, monkeypatch):
    script = Script(lambda m, i: ModelResponse(parts=[TextPart("no headings at all")]))
    _start(project, monkeypatch, script)
    r = runner.invoke(cli.app, ["run", "demo", "idea", "--root", str(project)], input="r\nq\n")
    assert "gate: brief (failure)" in r.output
    assert script.calls == 6  # three attempts, then three more after the retry
    assert _decisions(project, _run_id(r.output))[0]["action"] == "retry"


def test_an_unknown_choice_says_so_and_does_not_redraw_the_gate(project, monkeypatch):
    _start(project, monkeypatch, Script())
    r = runner.invoke(cli.app, ["run", "demo", "idea", "--root", str(project)], input="z\nq\n")
    assert "unknown choice 'z'" in r.output
    assert r.output.count("=== ") == 1  # the gate header was drawn once


def test_editing_again_after_declining_continues_your_edit_and_adds_no_new_version(
    project, monkeypatch
):
    _start(project, monkeypatch, Script())
    opened: list[str] = []

    def editor(filename=None, editor=None, **_):
        opened.append(filename)
        path = Path(filename)
        if len(opened) == 1:
            path.write_text("no headings here")  # the first edit fails the verifier
        else:
            assert path.read_text() == "no headings here"  # the second edit starts from the first
            path.write_text(GOOD_DOC + "\nFixed.\n")

    monkeypatch.setattr(cli.click, "edit", editor)
    r = runner.invoke(
        cli.app, ["run", "demo", "idea", "--root", str(project)], input="e\nn\ne\ny\nq\n"
    )
    assert len(opened) == 2 and opened[0] == opened[1]  # the same file both times
    decision = _decisions(project, _run_id(r.output))[0]
    assert decision["action"] == "approve" and decision["verifier_override"] is False
    versions = list((project / ".atlasai" / "artifacts").glob("*/brief/v*.md"))
    assert sorted(p.name for p in versions) == ["v1.md", "v2.md"]  # agent's, and your one copy
