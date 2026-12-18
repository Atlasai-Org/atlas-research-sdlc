"""`atlasai` command line. Gates are prompts in the terminal: approve, reject, edit, or quit."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import click
import typer

from atlas_research_sdlc import __version__
from atlas_research_sdlc.app.catalog import available_playbooks
from atlas_research_sdlc.app.init_project import init_project
from atlas_research_sdlc.app.service import RunService
from atlas_research_sdlc.app.wiring import build_service
from atlas_research_sdlc.domain.errors import AtlasError
from atlas_research_sdlc.domain.models import ArtifactRef, GateDecision, sha256_bytes
from atlas_research_sdlc.ports import EngineStatus, GatePrompt
from atlas_research_sdlc.utils.content_guard import sanitize_for_terminal

app = typer.Typer(
    help="ATLAS-AI: an AI-native SDLC orchestrator. Agents do the steps, you approve each gate.",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)

Root = Annotated[Path, typer.Option("--root", help="Project directory.", show_default=False)]
NoInput = Annotated[
    bool, typer.Option("--no-input", help="Do not prompt at gates; leave the run paused.")
]


def _service(root: Path) -> RunService:
    return build_service(root.resolve())


def _fail(e: Exception) -> None:
    typer.secho(f"error: {e}", fg="red", err=True)
    raise typer.Exit(1)


# ---------------------------------------------------------------- gate view


def _show_gate(svc: RunService, run_id: str, st: EngineStatus) -> bytes | None:
    """Print what the run is waiting on, so a human can decide. Returns the artifact's bytes.

    There are two kinds of gate (`g.kind`):
    - "review": an agent produced an artifact and you approve, reject or edit it.
    - "failure": the agent could not produce an artifact that passed its checks (or hit a limit),
      so there may be no artifact, or only the last failed attempt, and you retry, edit or abort.
    """
    g = st.pending
    if g is None:
        raise AtlasError(f"{run_id} is not waiting at a gate")
    used, cap = svc.tokens(run_id)
    typer.secho(f"\n=== {run_id} | gate: {g.stage} ({g.kind}) ===", bold=True)
    typer.echo(f"tokens used: {used:,} of {cap:,}")
    if g.reason:
        # Why we are here when it is not a plain review: a failure, or a notice from the engine.
        typer.secho(f"note: {g.reason}", fg="yellow")
    data = None
    if g.artifact:
        # Read the file's exact bytes: the approval is pinned to their sha256 (rule S4).
        path = Path(svc.p.store.abspath(g.artifact))
        data = path.read_bytes() if path.exists() else b""
        # The text is agent output, so strip terminal control codes and flag hidden content
        # (invisible Unicode, HTML comments, misleading links) before it reaches your screen (S6).
        text, warnings = sanitize_for_terminal(data.decode("utf-8", errors="replace"))
        typer.echo(f"artifact: {g.artifact.path}  (sha256 {sha256_bytes(data)[:12]})")
        typer.echo("-" * 72)
        typer.echo(text.rstrip())
        typer.echo("-" * 72)
        for w in warnings:
            typer.secho(f"warning: {w}", fg="yellow")
    if g.verifier:
        # The automatic checks (word count, required sections...) that ran on this artifact.
        if g.verifier.get("ok"):
            typer.secho("verifier: passed", fg="green")
        else:
            typer.secho("verifier: failed", fg="red")
            for p in g.verifier.get("problems", []):
                typer.echo(f"  - {p}")
    return data


@dataclass
class _Draft:
    """Your edited copy at this gate, so a declined edit is not lost when you press `e` again."""

    ref: ArtifactRef | None = None


def _edit_flow(svc: RunService, run_id: str, stage: str, draft: _Draft) -> GateDecision | None:
    ref = draft.ref or svc.prepare_edit(run_id, stage)  # a first edit copies; later ones continue
    path = svc.p.store.abspath(ref)
    # Open your $EDITOR on the copy. Your change never overwrites the agent's original file.
    click.edit(filename=path, editor=os.environ.get("EDITOR"))
    ref, report = svc.verify_edit(run_id, stage, ref)
    draft.ref = ref  # remember the edit: pressing `e` again reopens this file, not a fresh copy
    if report.ok:
        typer.secho("verifier on your edit: passed", fg="green")
    else:
        typer.secho("verifier on your edit: failed", fg="red")
        for p in report.problems:
            typer.echo(f"  - {p}")
    # Two cases once the edit is checked:
    # - verifier passed: a plain "approve your edit?" confirmation.
    # - verifier failed: you may still approve, but it is logged as a verifier override.
    override = not report.ok
    if override and not typer.confirm("Approve anyway (logged as a verifier override)?"):
        return None  # you declined: the gate stays open and your edit is kept in `draft`
    if not override and not typer.confirm(f"Approve your edit {ref.path}?", default=True):
        return None  # you declined: the gate stays open and your edit is kept in `draft`
    return GateDecision(
        action="approve",
        stage=stage,
        decided_by=svc.human_name(),
        sha256=ref.sha256,
        edited=ref,
        verifier_override=override,
    )


class _Quit(Exception):
    pass


def _ask(
    svc: RunService, run_id: str, g: GatePrompt, shown: bytes | None, draft: _Draft
) -> GateDecision | None:
    """Prompt once. Returns a decision, or None when nothing was decided (typo, declined).

    Raises _Quit when the user chooses to stop and come back later.
    """
    who = svc.human_name()
    if g.kind == "review":
        choice = typer.prompt("[a]pprove, [r]eject, [e]dit, a[b]ort, [q]uit", default="q")
    else:
        opts = (
            "[r]etry, [e]dit it yourself, a[b]ort, [q]uit"
            if g.artifact
            else "[r]etry, a[b]ort, [q]uit"
        )
        choice = typer.prompt(opts, default="q")
    choice = choice.strip().lower()[:1]
    if choice == "q":
        raise _Quit
    if choice == "b":
        confirmed = typer.confirm("Abort this run?")
        return GateDecision(action="abort", stage=g.stage, decided_by=who) if confirmed else None
    if choice == "a" and g.kind == "review" and shown is not None:
        # The approval pins the exact bytes you just saw (rule S4).
        return GateDecision(
            action="approve", stage=g.stage, decided_by=who, sha256=sha256_bytes(shown)
        )
    if choice == "r" and g.kind == "review":
        comments = typer.prompt("What should change?")
        return GateDecision(action="reject", stage=g.stage, decided_by=who, comments=comments)
    if choice == "r":
        return GateDecision(action="retry", stage=g.stage, decided_by=who)
    if choice == "e" and g.artifact:
        return _edit_flow(svc, run_id, g.stage, draft)
    typer.secho(f"unknown choice '{choice}' for this gate", fg="yellow")
    return None


def _drive(svc: RunService, run_id: str, st: EngineStatus, no_input: bool) -> None:
    while st.pending and not no_input:
        g = st.pending
        shown = _show_gate(svc, run_id, st)
        decision = None
        draft = _Draft()
        try:
            while decision is None:  # ask again without drawing the whole gate again
                decision = _ask(svc, run_id, g, shown, draft)
        except _Quit:
            break
        st = svc.decide(run_id, decision)
    _report(run_id, st)


def _report(run_id: str, st: EngineStatus) -> None:
    if st.aborted:
        typer.secho(f"{run_id} aborted.", fg="yellow")
    elif st.finished:
        typer.secho(f"{run_id} finished. Artifacts are on branch atlasai/{run_id}.", fg="green")
    elif st.pending:
        typer.echo(
            f"{run_id} is paused at the '{st.pending.stage}' gate. "
            f"Continue with: atlasai resume {run_id}"
        )


# ---------------------------------------------------------------- commands


@app.command()
def init(root: Root = Path("."), name: Annotated[str | None, typer.Option()] = None) -> None:
    """Create atlasai.yaml, CONTEXT.md and .atlasai/ in a project."""
    created = init_project(root.resolve(), name)
    for c in created:
        typer.echo(f"created {c}")
    typer.echo('ATLAS is ready. Set your model tiers in atlasai.yaml, then: atlasai run demo "..."')


@app.command()
def ask(
    question: str,
    tier: Annotated[str, typer.Option(help="Model tier from atlasai.yaml.")] = "reasoning",
    root: Root = Path("."),
) -> None:
    """Ask the model behind a tier one question (checks your model setup)."""
    try:
        typer.echo(_service(root).ask(question, tier))
    except AtlasError as e:
        _fail(e)


def _require_playbook(root: Path, playbook: str) -> None:
    available = available_playbooks(root.resolve())
    if playbook not in available:
        raise AtlasError(f"unknown playbook '{playbook}'; available: {', '.join(available)}")


def _latest_open_run(svc: RunService) -> str:
    open_runs = [r for r in svc.runs() if r.status == "running"]
    if not open_runs:
        raise AtlasError("no open runs")
    return open_runs[-1].run_id


@app.command()
def run(
    playbook: Annotated[str, typer.Argument(help="Playbook name, e.g. demo.")],
    idea: Annotated[str, typer.Argument(help="What this run is about.")],
    root: Root = Path("."),
    no_input: NoInput = False,
) -> None:
    """Start a playbook run. Stops at each gate for your decision."""
    try:
        svc = _service(root)
        _require_playbook(root, playbook)
        run_id, st = svc.start(playbook, idea)
        typer.echo(f"started {run_id}")
        _drive(svc, run_id, st, no_input)
    except AtlasError as e:
        _fail(e)


@app.command()
def resume(
    run_id: Annotated[str | None, typer.Argument(help="Run ID; default: latest open run.")] = None,
    add_tokens: Annotated[int, typer.Option(help="Raise this run's token cap (logged).")] = 0,
    root: Root = Path("."),
    no_input: NoInput = False,
) -> None:
    """Continue a paused or interrupted run, for example after closing the terminal."""
    try:
        svc = _service(root)
        if run_id is None:
            run_id = _latest_open_run(svc)
        if add_tokens:
            svc.raise_budget(run_id, add_tokens)
        _drive(svc, run_id, svc.resume(run_id), no_input)
    except AtlasError as e:
        _fail(e)


@app.command()
def status(run_id: Annotated[str | None, typer.Argument()] = None, root: Root = Path(".")) -> None:
    """List runs, or show one run's state."""
    try:
        svc = _service(root)
        if run_id is None:
            for r in svc.runs():
                typer.echo(f"{r.run_id}  {r.status:<8} {r.playbook:<8} {r.idea[:60]}")
            return
        st = svc.status(run_id)
        used, cap = svc.tokens(run_id)
        approved = st.values.get("approved") or {}
        typer.echo(
            f"{run_id}: {'aborted' if st.aborted else 'finished' if st.finished else 'open'}"
        )
        typer.echo(f"tokens: {used:,} of {cap:,}")
        for stage, ref in approved.items():
            typer.echo(f"  approved {stage}: {ref['path']} (sha256 {ref['sha256'][:12]})")
        _report(run_id, st)
    except AtlasError as e:
        _fail(e)


@app.command()
def log(run_id: str, root: Root = Path(".")) -> None:
    """Show a run's event log (decisions, artifacts, token use)."""
    try:
        for e in _service(root).log(run_id):
            typer.echo(f"{e.ts}  {e.actor:<14} {e.kind:<22} {e.detail}")
    except AtlasError as e:
        _fail(e)


@app.command()
def version() -> None:
    """Print the ATLAS-AI version."""
    typer.echo(__version__)


if __name__ == "__main__":
    app()
