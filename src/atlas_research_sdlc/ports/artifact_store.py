"""Port for reading and writing run artifacts."""

from __future__ import annotations

from typing import Protocol

from atlas_research_sdlc.domain.models import ArtifactRef


class ArtifactStorePort(Protocol):
    def write(self, run_id: str, stage: str, writer: str, owner: str, content: str) -> ArtifactRef:
        """Write a new version. Raises PolicyViolation unless writer == owner (rule S5)."""
        ...

    def read(self, ref: ArtifactRef) -> str: ...

    def verify_pinned(self, ref: ArtifactRef) -> None:
        """Raise StaleApproval if the file no longer matches ref.sha256 (rule S4)."""
        ...

    def copy_for_edit(self, ref: ArtifactRef, author: str) -> ArtifactRef:
        """Copy a version to the next version number for a human to edit."""
        ...

    def rehash(self, ref: ArtifactRef) -> ArtifactRef: ...

    def abspath(self, ref: ArtifactRef) -> str: ...
