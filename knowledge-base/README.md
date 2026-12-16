# Knowledge base

Long-lived project knowledge for ATLAS-AI: designs, decisions and research that the code follows.

| ID | Document | Status |
|---|---|---|
| KB-ARCH-001 | [ATLAS-AI: research, implementation plan and architecture](architecture/atlas-ai-architecture.md) | Approved 2026-12-16 |
| ADR-0001 | [Python 3.11+, packaged with uv](decisions/ADR-0001-python-uv.md) | Accepted |
| ADR-0002 | [LangGraph is the workflow engine, behind a port](decisions/ADR-0002-langgraph-engine.md) | Accepted |
| ADR-0003 | [Apache-2.0 licence](decisions/ADR-0003-licence.md) | Accepted |

## Rules

- Every document has YAML front matter with `doc_id`, `version` and `status`.
- Documents change only through pull requests. Each change bumps `version` (semver) in the
  document's front matter and adds a row to [CHANGELOG.md](CHANGELOG.md), the single place where
  versions and changes are listed.
- Git history is the full version record; there are no `-v2` copies of files.
