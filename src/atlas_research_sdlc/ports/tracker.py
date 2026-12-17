"""Port for the issue tracker."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class IssueRef:
    number: int
    url: str
    created: bool  # False when an existing issue with the same idempotency key was updated


class TrackerPort(Protocol):
    """Issue tracker. Writes are upserts keyed by an idempotency key (rule S1). Adapter: day 2."""

    def upsert_issue(
        self, idempotency_key: str, title: str, body: str, labels: Sequence[str] = ()
    ) -> IssueRef: ...
