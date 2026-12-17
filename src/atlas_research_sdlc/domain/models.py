"""Entities of the domain core: runs, playbooks, agents, artifacts, gate decisions, messages.

These are plain dataclasses so the core never depends on LangGraph, Pydantic AI or the file system.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass, field
from typing import Any, Literal

# Bump when RunState or the graph shape changes incompatibly (rule S7).
RUN_SCHEMA_VERSION = 1

Tier = Literal["reasoning", "coding", "fast", "second_opinion"]
TIERS: tuple[str, ...] = ("reasoning", "coding", "fast", "second_opinion")

# Fixed author for agent commits, so `git log` separates agent and human work (rule S9).
AGENT_AUTHOR_NAME = "ATLAS-AI"
AGENT_AUTHOR_EMAIL = "atlasai@users.noreply.github.com"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def new_run_id(sequence: int) -> str:
    """Run IDs carry a random suffix so two machines never collide (rule S10)."""
    return f"run-{sequence:04d}-{secrets.token_hex(2)}"


def run_sequence(run_id: str) -> int:
    """The sequence number inside a run ID made by `new_run_id` (`run-0007-ab12` gives 7)."""
    prefix, _, rest = run_id.partition("-")
    number, _, suffix = rest.partition("-")
    if prefix != "run" or not number.isdecimal() or not suffix:
        raise ValueError(f"not a run id: {run_id!r}")
    return int(number)


# ---------------------------------------------------------------- specs (loaded from files)


@dataclass(frozen=True)
class AgentSpec:
    """One agents/<name>.md file: front matter plus the prompt body."""

    name: str
    description: str
    tier: str
    prompt: str
    tools: tuple[str, ...] = ()
    verify: dict[str, Any] = field(default_factory=dict)
    max_steps: int | None = None
    sha256: str = ""


@dataclass(frozen=True)
class StageSpec:
    name: str
    agent: str
    gate: Literal["manual"] = "manual"


@dataclass(frozen=True)
class Playbook:
    name: str
    description: str
    stages: tuple[StageSpec, ...]

    def stage(self, name: str) -> StageSpec:
        for s in self.stages:
            if s.name == name:
                return s
        raise KeyError(name)


# ---------------------------------------------------------------- run-time values


@dataclass(frozen=True)
class ArtifactRef:
    """A version of a stage's artifact on disk, pinned by its sha256 (rule S4)."""

    stage: str
    path: str  # relative to the project root
    sha256: str
    version: int
    author: str  # agent name, or "human:<git name>" for an edit

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ArtifactRef:
        return cls(**d)


@dataclass(frozen=True)
class VerifierReport:
    ok: bool
    problems: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "problems": list(self.problems)}


GateAction = Literal["approve", "reject", "retry", "abort"]


@dataclass(frozen=True)
class GateDecision:
    """What a human decided at a gate. `sha256` pins exactly what they saw (rule S4)."""

    action: GateAction
    stage: str
    decided_by: str
    sha256: str | None = None
    comments: str | None = None
    edited: ArtifactRef | None = None
    verifier_override: bool = False
    via: str = "cli-prompt"
    decision_id: str = field(default_factory=lambda: secrets.token_hex(6))

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["edited"] = self.edited.to_dict() if self.edited else None
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> GateDecision:
        d = dict(d)
        if d.get("edited"):
            d["edited"] = ArtifactRef.from_dict(d["edited"])
        return cls(**d)


# ---------------------------------------------------------------- model conversation (port-neutral)


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class Message:
    """A provider-neutral chat message. The model adapter converts these to its own types."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    tool_name: str | None = None


@dataclass(frozen=True)
class ModelReply:
    text: str
    tool_calls: tuple[ToolCall, ...]
    input_tokens: int
    output_tokens: int
    model_name: str

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class RunRecord:
    run_id: str
    playbook: str
    idea: str
    schema_version: int
    status: str
    created_at: str
    base_commit: str | None = None


@dataclass(frozen=True)
class Event:
    """One fact appended to a run's log: who did what, when, with a small detail payload."""

    id: int
    ts: str
    run_id: str
    actor: str
    kind: str
    detail: dict[str, Any] = field(default_factory=dict)
