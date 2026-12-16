"""Finds playbooks and agent files: built-ins shipped in the package, overridden by the project's
own `playbooks/*.yaml` and `agents/*.md`. At run start everything used is snapshotted (S5, S7)."""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path

from atlas_research_sdlc import __version__
from atlas_research_sdlc.config import CONFIG_FILE, AtlasConfig, parse_config
from atlas_research_sdlc.domain.errors import ConfigError
from atlas_research_sdlc.domain.models import RUN_SCHEMA_VERSION, AgentSpec, Playbook
from atlas_research_sdlc.harness.tools import BUILTIN_TOOLS
from atlas_research_sdlc.harness.verifiers import validate_spec
from atlas_research_sdlc.utils.agent_playbook_parser import parse_agent, parse_playbook

META = "__meta__.json"


def _builtin_dir(kind: str) -> Path:
    return Path(str(files("atlas_research_sdlc") / "builtins" / kind))


def _find(root: Path, kind: str, name: str, ext: str) -> Path:
    for d in (root / kind, _builtin_dir(kind)):
        p = d / f"{name}{ext}"
        if p.is_file():
            return p
    raise ConfigError(f"no {kind[:-1]} named '{name}' in ./{kind}/ or the built-ins")


def available_playbooks(root: Path) -> list[str]:
    names = {
        p.stem for d in (root / "playbooks", _builtin_dir("playbooks")) for p in d.glob("*.yaml")
    }
    return sorted(names)


def build_snapshot(root: Path, config_text: str, playbook_name: str) -> dict[str, str]:
    """Collect the exact text of every file a run depends on. The run uses only this snapshot."""
    pb_text = _find(root, "playbooks", playbook_name, ".yaml").read_text(encoding="utf-8")
    playbook = parse_playbook(pb_text, f"playbooks/{playbook_name}.yaml")
    snap = {CONFIG_FILE: config_text, f"playbooks/{playbook_name}.yaml": pb_text}
    for agent in sorted({s.agent for s in playbook.stages}):
        snap[f"agents/{agent}.md"] = _find(root, "agents", agent, ".md").read_text(encoding="utf-8")
    ctx = root / "CONTEXT.md"
    if ctx.is_file():
        snap["CONTEXT.md"] = ctx.read_text(encoding="utf-8")
    snap[META] = json.dumps(
        {
            "schema_version": RUN_SCHEMA_VERSION,
            "atlasai_version": __version__,
            "playbook": playbook_name,
        }
    )
    load_snapshot(snap)  # validate everything before the run starts
    return snap


def load_snapshot(snap: dict[str, str]) -> tuple[AtlasConfig, Playbook, dict[str, AgentSpec], str]:
    meta = json.loads(snap[META])
    config = parse_config(snap[CONFIG_FILE])
    pb_path = f"playbooks/{meta['playbook']}.yaml"
    playbook = parse_playbook(snap[pb_path], pb_path)
    agents: dict[str, AgentSpec] = {}
    for stage in playbook.stages:
        path = f"agents/{stage.agent}.md"
        if path not in snap:
            raise ConfigError(f"snapshot is missing {path}")
        spec = parse_agent(snap[path], path)
        validate_spec(spec.verify, path)
        unknown = [t for t in spec.tools if t not in BUILTIN_TOOLS]
        if unknown:
            raise ConfigError(f"{path}: unknown tool(s) {unknown}; known: {sorted(BUILTIN_TOOLS)}")
        if spec.tier not in config.models:
            raise ConfigError(f"{path}: tier '{spec.tier}' has no model in {CONFIG_FILE}")
        agents[stage.agent] = spec
    return config, playbook, agents, snap.get("CONTEXT.md", "")
