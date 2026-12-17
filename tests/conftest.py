from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from atlas_research_sdlc.app.init_project import init_project
from atlas_research_sdlc.app.service import RunService
from atlas_research_sdlc.app.wiring import build_service
from atlas_research_sdlc.domain.models import TIERS

GOOD_DOC = (
    "## Summary\nA short brief.\n\n## Details\nSome details.\n\n## Open questions\nNone yet.\n"
)


def git(root: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603  (test helper, fixed argv)
        ["git", *args],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Test Human")
    git(root, "config", "user.email", "human@example.com")
    init_project(root, "proj")
    (root / "README.md").write_text("hello\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "initial")
    return root


class Script:
    """A fake model: `fn(messages, info)` returns a ModelResponse; every call is counted."""

    def __init__(self, fn: Callable[[list, AgentInfo], ModelResponse] | None = None) -> None:
        self.calls = 0
        self.fn = fn or (lambda m, i: ModelResponse(parts=[TextPart(GOOD_DOC)]))

    def __call__(self, messages: list, info: AgentInfo) -> ModelResponse:
        self.calls += 1
        return self.fn(messages, info)

    def model(self) -> FunctionModel:
        return FunctionModel(self, model_name="fake-model")


def service(root: Path, script: Script) -> RunService:
    m = script.model()
    return build_service(root, {t: m for t in TIERS})


def last_user_text(messages: list) -> str:
    for msg in reversed(messages):
        for part in getattr(msg, "parts", []):
            if getattr(part, "part_kind", "") == "user-prompt":
                return str(part.content)
    return ""
