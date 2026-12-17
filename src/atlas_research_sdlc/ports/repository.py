"""Port for git operations."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol


class RepositoryPort(Protocol):
    """Git, used only by post-gate apply steps (rule S1). Never merges or touches your branch."""

    def is_repo(self) -> bool: ...

    def head_commit(self) -> str | None: ...

    def user_name(self) -> str: ...

    def human_author(self) -> tuple[str, str]:
        """The (name, email) put on commits that record a human's decision or edit."""
        ...

    def is_ignored(self, path: str) -> bool: ...

    def commit_files(
        self,
        branch: str,
        base: str | None,
        files: dict[str, bytes],
        message: str,
        author: tuple[str, str],
        idempotency_key: str,
    ) -> str:
        """Commit files on `branch` without checking it out. Returns the commit sha, or the existing
        commit's sha if one with the same idempotency key is already on the branch."""
        ...

    def log(self, branch: str) -> Iterator[str]: ...
