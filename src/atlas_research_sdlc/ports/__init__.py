"""Ports: the interfaces the core uses to reach the outside world (hexagonal architecture).

Driving side (who calls the core): the CLI calls `app.service.RunService`.
Driven side (what the core calls): every Protocol below. Adapters in `atlas_research_sdlc.adapters`
implement them, and tests swap in fakes. The core imports only these Protocols, never an adapter.

Checkpointing has no Protocol of its own: LangGraph's `BaseCheckpointSaver` already is that port,
and the engine adapter picks `SqliteSaver` (later Postgres) behind `WorkflowEngine`.
"""

from atlas_research_sdlc.ports.artifact_store import ArtifactStorePort
from atlas_research_sdlc.ports.event_log import EventLogPort
from atlas_research_sdlc.ports.model import ModelPort
from atlas_research_sdlc.ports.repository import RepositoryPort
from atlas_research_sdlc.ports.run_lock import RunLockPort
from atlas_research_sdlc.ports.run_registry import RunRegistryPort
from atlas_research_sdlc.ports.search_engine import SearchEnginePort, SearchHit
from atlas_research_sdlc.ports.secret_store import SecretStorePort
from atlas_research_sdlc.ports.snapshot_store import SnapshotStorePort
from atlas_research_sdlc.ports.tracer import TracerPort
from atlas_research_sdlc.ports.tracker import IssueRef, TrackerPort
from atlas_research_sdlc.ports.workflow_engine import (
    END_NODE,
    Applier,
    EngineFactory,
    EngineStatus,
    GatePrompt,
    RunState,
    StageRunner,
    WorkflowEngine,
)

__all__ = [
    "END_NODE",
    "Applier",
    "ArtifactStorePort",
    "EngineFactory",
    "EngineStatus",
    "EventLogPort",
    "GatePrompt",
    "IssueRef",
    "ModelPort",
    "RepositoryPort",
    "RunLockPort",
    "RunRegistryPort",
    "RunState",
    "SearchEnginePort",
    "SearchHit",
    "SecretStorePort",
<<<<<<< HEAD
    "SnapshotStorePort",
    "StageRunner",
=======
    "SnapshotStorePort",
>>>>>>> feat/model-adapter-and-agent-harness
    "TracerPort",
    "TrackerPort",
    "WorkflowEngine",
]
