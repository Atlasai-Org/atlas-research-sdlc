"""Composition root: the only place that knows which adapter implements which port."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from atlas_research_sdlc.adapters.env_secrets import EnvSecrets
from atlas_research_sdlc.adapters.fs_artifacts import FsArtifactStore
from atlas_research_sdlc.adapters.git_repo import GitRepo
from atlas_research_sdlc.adapters.jsonl_trace import JsonlTrace
from atlas_research_sdlc.adapters.pydantic_ai_model import PydanticAIModels
from atlas_research_sdlc.adapters.search import NoSearch
from atlas_research_sdlc.adapters.sqlite_events import SqliteEventStore
from atlas_research_sdlc.app.service import Ports, RunService
from atlas_research_sdlc.config import STATE_DIR, load_config
from atlas_research_sdlc.engine.langgraph_engine import LangGraphEngine


def build_service(root: Path, model_overrides: Mapping[str, Any] | None = None) -> RunService:
    config, text = load_config(root)
    secrets = EnvSecrets(config.secret_env)
    state = SqliteEventStore(root / STATE_DIR / "state.db")  # one file behind four ports
    ports = Ports(
        root=root,
        model=PydanticAIModels(config.models, model_overrides),
        model_factory=lambda tiers: PydanticAIModels(tiers, model_overrides),
        store=FsArtifactStore(root),
        runs=state,
        events=state,
        snapshots=state,
        locks=state,
        trace=JsonlTrace(root / STATE_DIR / "traces", secrets.known_values),
        search=NoSearch(),
        repo=GitRepo(root),
        engine_factory=LangGraphEngine,
    )
    return RunService(ports, text)
