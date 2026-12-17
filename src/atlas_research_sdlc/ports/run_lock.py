"""Port for the per-run lock (rule S8)."""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Protocol


class RunLockPort(Protocol):
    """One process works on a run at a time. Re-entrant within the process holding it."""

    def lock(self, run_id: str) -> AbstractContextManager[None]: ...
