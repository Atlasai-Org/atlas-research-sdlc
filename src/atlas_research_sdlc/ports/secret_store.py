"""Port for secret lookup."""

from __future__ import annotations

from typing import Protocol


class SecretStorePort(Protocol):
    def get(self, name: str) -> str | None: ...

    def known_values(self) -> list[str]:
        """Every secret value ATLAS knows about, so traces can mask them (rule S3)."""
        ...
