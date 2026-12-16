---
doc_id: ADR-0001
version: 1.0.0
status: accepted
date: 2026-12-15
---
# ADR-0001: Python 3.11+, packaged with uv

**Context.** ATLAS needs model-agnostic LLM calls, typed agent outputs and a durable workflow
engine, and its first users are R&D people. See KB-ARCH-001, "Language and packaging".

**Decision.** Python 3.11+, built with hatchling, managed and installed with uv. Distribution
`atlas-research-sdlc`, import `atlas_research_sdlc`, command `atlasai`.

**Consequences.** One-line install with `uv tool install`. A later VS Code extension or dashboard
may use TypeScript, talking to ATLAS through its MCP server.
