from __future__ import annotations

from conftest import Script, service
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
