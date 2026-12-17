"""Web-search adapters. v0.0.1 day 1 ships only the "none" adapter; Tavily arrives on day 2."""

from __future__ import annotations

from atlas_research_sdlc.domain.errors import SearchUnavailable
from atlas_research_sdlc.ports import SearchHit


class NoSearch:
    """Used when no search key is configured. Agents are told search is off; briefs get marked
    'unsourced' by their verifier (day 2)."""

    configured = False

    def search(
        self,
        query: str,  # noqa: ARG002  (port signature)
        max_results: int = 5,  # noqa: ARG002  (port signature)
    ) -> list[SearchHit]:
        return []

    def fetch(self, url: str) -> str:  # noqa: ARG002  (port signature)
        raise SearchUnavailable("web search is not configured")
