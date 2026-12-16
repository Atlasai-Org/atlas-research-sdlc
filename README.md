# ATLAS-AI

An AI-native SDLC orchestrator for R&D and software work, built for small startups and solo
founders. Agents do the steps; you verify each one at a gate. Any model, plugged in by config.

> **Status: v0.0.1 alpha, in progress.** This repository is being built in small, reviewable pull
> requests. This README grows with them: install and usage instructions arrive together with the
> command line, in the last pull request of the Day 1 stack.

Package `atlas-research-sdlc`, import `atlas_research_sdlc`, command `atlasai`. Python 3.11+.

## Development

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Branch flow and contribution rules: [CLAUDE.md](CLAUDE.md).
Design: [knowledge-base/architecture/atlas-ai-architecture.md](knowledge-base/architecture/atlas-ai-architecture.md).

## Licence

Apache-2.0. See [LICENSE](LICENSE).
