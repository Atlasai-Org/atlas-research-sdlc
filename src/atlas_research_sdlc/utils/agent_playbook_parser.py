"""Parsers for agent files (markdown + front matter) and playbooks (YAML). Text in, specs out."""

from __future__ import annotations

from typing import Any

import yaml

from atlas_research_sdlc.domain.errors import ConfigError
from atlas_research_sdlc.domain.models import (
    TIERS,
    AgentSpec,
    Playbook,
    StageSpec,
    sha256_text,
)

# "", the YAML block, and the body after the closing "---".
_FRONT_MATTER_PARTS = 3


def split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < _FRONT_MATTER_PARTS:
        raise ConfigError("front matter is not closed with '---'")
    meta = yaml.safe_load(parts[1]) or {}
    if not isinstance(meta, dict):
        raise ConfigError("front matter must be a mapping")
    return meta, parts[2].lstrip("\n")


def parse_agent(text: str, source: str = "<agent>") -> AgentSpec:
    try:
        meta, body = split_front_matter(text)
    except (ConfigError, yaml.YAMLError) as e:
        raise ConfigError(f"{source}: {e}") from e
    for key in ("name", "tier"):
        if key not in meta:
            raise ConfigError(f"{source}: front matter needs '{key}'")
    if meta["tier"] not in TIERS:
        raise ConfigError(f"{source}: tier must be one of {', '.join(TIERS)}")
    if not body.strip():
        raise ConfigError(f"{source}: the prompt body is empty")
    return AgentSpec(
        name=str(meta["name"]),
        description=str(meta.get("description", "")),
        tier=str(meta["tier"]),
        prompt=body,
        tools=tuple(meta.get("tools") or ()),
        verify=dict(meta.get("verify") or {}),
        max_steps=meta.get("max_steps"),
        sha256=sha256_text(text),
    )


def parse_playbook(text: str, source: str = "<playbook>") -> Playbook:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"{source}: {e}") from e
    stages_raw = data.get("stages") or []
    if not stages_raw:
        raise ConfigError(f"{source}: a playbook needs at least one stage")
    stages: list[StageSpec] = []
    seen: set[str] = set()
    for s in stages_raw:
        name, agent = s.get("name"), s.get("agent")
        if not name or not agent:
            raise ConfigError(f"{source}: every stage needs 'name' and 'agent'")
        if name in seen or name.startswith(("gate_", "apply_")):
            raise ConfigError(f"{source}: stage name '{name}' is duplicated or reserved")
        if s.get("gate", "manual") != "manual":
            raise ConfigError(f"{source}: only manual gates exist in v0.0.1")
        seen.add(name)
        stages.append(StageSpec(name=name, agent=agent))
    return Playbook(
        name=str(data.get("name", source)),
        description=str(data.get("description", "")),
        stages=tuple(stages),
    )
