"""Port for the config snapshot taken at run start (rule S5)."""

from __future__ import annotations

from typing import Protocol


class SnapshotStorePort(Protocol):
    """The config, playbook and agent files a run started with, kept so a resume uses them."""

    def save_snapshot(self, run_id: str, files: dict[str, str]) -> None: ...

    def load_snapshot(self, run_id: str) -> dict[str, str]: ...
