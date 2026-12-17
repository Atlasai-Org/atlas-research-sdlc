"""Deterministic verifiers: plain code that judges an artifact from evidence, never a model call.

An agent's front matter names the checks it needs, for example:

    verify:
      sections: [Summary, Findings, Sources]
      min_words: 150
      no_placeholders: true

Agent-specific verifiers (citations match the fetch log, BR-IDs, Mermaid diagrams) register here
on day 2 with `@verifier("name")`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from atlas_research_sdlc.domain.errors import ConfigError
from atlas_research_sdlc.domain.models import VerifierReport


@dataclass
class VerifyContext:
    """Evidence a verifier may use besides the artifact text, such as the tool history."""

    tool_calls: list[dict[str, Any]] = field(default_factory=list)


Check = Callable[[str, Any, VerifyContext], list[str]]
_REGISTRY: dict[str, Check] = {}


def verifier(name: str) -> Callable[[Check], Check]:
    def deco(fn: Check) -> Check:
        _REGISTRY[name] = fn
        return fn

    return deco


def known_verifiers() -> list[str]:
    return sorted(_REGISTRY)


def validate_spec(spec: dict[str, Any], source: str) -> None:
    unknown = [k for k in spec if k not in _REGISTRY]
    if unknown:
        raise ConfigError(f"{source}: unknown verifier(s) {unknown}; known: {known_verifiers()}")


def _headings(text: str) -> list[str]:
    return [m.group(1).strip().lower() for m in re.finditer(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$", text)]


@verifier("nonempty")
def _nonempty(text: str, arg: Any, ctx: VerifyContext) -> list[str]:  # noqa: ARG001  (verifier signature)
    return [] if text.strip() else ["the artifact is empty"]


@verifier("sections")
def _sections(text: str, arg: Any, ctx: VerifyContext) -> list[str]:  # noqa: ARG001  (verifier signature)
    heads = _headings(text)
    return [
        f"missing section heading '{s}'"
        for s in arg
        if not any(h == s.lower() or h.startswith(s.lower()) for h in heads)
    ]


@verifier("min_words")
def _min_words(text: str, arg: Any, ctx: VerifyContext) -> list[str]:  # noqa: ARG001  (verifier signature)
    n = len(re.findall(r"\w+", text))
    return [] if n >= int(arg) else [f"only {n} words; at least {arg} required"]


@verifier("no_placeholders")
def _no_placeholders(text: str, arg: Any, ctx: VerifyContext) -> list[str]:  # noqa: ARG001  (verifier signature)
    if not arg:
        return []
    hits = sorted(set(re.findall(r"\b(TODO|TBD|FIXME|lorem ipsum)\b", text, re.I)))
    return [f"placeholder text left in: {', '.join(hits)}"] if hits else []


@verifier("contains")
def _contains(text: str, arg: Any, ctx: VerifyContext) -> list[str]:  # noqa: ARG001  (verifier signature)
    return [f"must contain '{s}'" for s in arg if s not in text]


def run_verifiers(
    spec: dict[str, Any], text: str, ctx: VerifyContext | None = None
) -> VerifierReport:
    ctx = ctx or VerifyContext()
    problems: list[str] = []
    for name, arg in {"nonempty": True, **spec}.items():
        check = _REGISTRY.get(name)
        if check is None:
            problems.append(f"unknown verifier '{name}'")
            continue
        problems.extend(check(text, arg, ctx))
    return VerifierReport(ok=not problems, problems=tuple(problems))
