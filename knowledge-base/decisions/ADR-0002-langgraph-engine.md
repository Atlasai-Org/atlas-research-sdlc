---
doc_id: ADR-0002
version: 1.0.0
status: accepted
date: 2026-12-15
---
# ADR-0002: LangGraph (OSS library) is the workflow engine, behind a port

**Context.** Runs must pause at human gates for hours or days and resume in a new process.

**Decision.** Compile each playbook into a LangGraph `StateGraph` with an agent node, a gate node
(`interrupt()`) and an apply node per stage, checkpointed by `SqliteSaver` in `.atlasai/state.db`
with `thread_id` = run ID. Only the open-source library is used, not LangGraph Platform. The core
reaches it only through the `WorkflowEngine` port. Model calls do not use LangChain: they go
through Pydantic AI's direct API inside ATLAS's own agent harness.

**Consequences.** Resume, rework loops and crash recovery come from LangGraph. Gate nodes must
have no side effects before `interrupt()`. A graph-shape change bumps `RUN_SCHEMA_VERSION` (S7).
