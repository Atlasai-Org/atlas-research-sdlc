# ATLAS-AI

An AI-native SDLC orchestrator for R&D and software work, built for small startups and solo
founders. Agents do the steps; you verify each one at a gate. Any model, plugged in by config.

> **Status: v0.0.1 alpha, in progress.** Day 1 is the core: engine, gates, harness and safety
> rules. The research-to-plan agents, `spike` and `plan` playbooks and GitHub Issues push land on
> day 2. Until then the built-in `demo` playbook exercises the engine.

## Install (from source, for now)

```bash
uv tool install git+https://github.com/Atlasai-Org/atlas-research-sdlc
```

Package `atlas-research-sdlc`, import `atlas_research_sdlc`, command `atlasai`. Python 3.11+.

## Quick start

```bash
cd your-project
atlasai init                       # atlasai.yaml, CONTEXT.md, .atlasai/, .gitignore rules
export ANTHROPIC_API_KEY=...       # or set other tiers in atlasai.yaml (openai:..., ollama:...)
atlasai ask "Say hello"            # check the model setup
atlasai run demo "A CLI that turns meeting notes into tickets"
# ... at each gate: [a]pprove, [r]eject with comments, [e]dit in $EDITOR, a[b]ort, [q]uit
atlasai resume                     # continue later, even from a new terminal
atlasai status run-0001-k7f2       # where a run is, tokens used, approved artifacts
atlasai log run-0001-k7f2          # every event: decisions, artifacts, token use
```

## How it works

```
CLI (driving adapter)
  -> RunService (use cases, safety rules)
     -> WorkflowEngine = LangGraph StateGraph, SqliteSaver at .atlasai/state.db
        per stage:  agent node -> gate node (interrupt) -> apply node (git, later GitHub)
     -> AgentHarness (own loop, tool policy, limits, compression, verifier, 3 retries, trace)
        -> ModelPort = Pydantic AI direct requests: Anthropic, OpenAI, Gemini, Ollama, ...
```

- **Hexagonal core.** `domain/` has no I/O. `ports/` defines every outside dependency as a Protocol.
  `adapters/` implement them; `app/wiring.py` is the only place that connects the two.
- **LangGraph is the outer harness** (stages, gates, resume). See the comments at the top of
  `engine/langgraph_engine.py` for a short LangGraph primer.
- **The agent harness is the inner one** (`harness/`): ATLAS, not the model, enforces steps, token
  cap, wall clock, tool policy and verification.

## Safety rules in this alpha (S1 to S10)

| Rule | Where |
|---|---|
| S1 Side effects only after a gate, idempotent | `apply_<stage>` node, idempotency keys in commit trailers |
| S2 Hard per-run token cap, kept across resumes | `harness/budget.py`, `model.usage` events |
| S3 Only `.atlasai/artifacts/` is committed; secrets masked | `atlasai init`, `adapters/jsonl_trace.py`, `utils/content_guard.py` |
| S4 Approvals pin the artifact's sha256 | `GateDecision.sha256`, `apply` node, `verify_pinned` |
| S5 Agents cannot change their own rules | run snapshot of config, playbook and agent files; per-stage write path |
| S6 Web content is untrusted | `<untrusted>` framing, fetch only searched URLs, gate view sanitiser |
| S7 Resume only on the same run schema | `RUN_SCHEMA_VERSION`, graph compiled from the snapshot |
| S8 One path for failure, crash and concurrency | failure gate, event -> commit -> checkpoint order, reconcile, run lock |
| S9 ATLAS commits on its own branch | `atlasai/<run-id>` via git plumbing; your branch is never touched |
| S10 Unique run IDs | `run-0003-k7f2` |

**Privacy note.** `CONTEXT.md`, your idea text and any repo file an agent reads are sent to the
model provider you configure. Read tools refuse `.env`, key files and anything gitignored.

## Audit trail

Every artifact version and every gate decision is a commit on `atlasai/<run-id>`, with trailers:

```
docs(brief): draft v1 for run-0001-k7f2

Atlasai-Run: run-0001-k7f2
Atlasai-Agent: scribe
Atlasai-Agent-Version: 4f2c9a1b2c3d
Atlasai-Model: anthropic:claude-opus-5-5
Atlasai-Artifact-Sha256: ...
Atlasai-Trace: .atlasai/traces/run-0001-k7f2.jsonl
Atlasai-Idempotency-Key: run-0001-k7f2:brief:v1:...
```

Traces (`.atlasai/traces/<run>.jsonl`) use OpenTelemetry GenAI attribute names.

## Development

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Design: [knowledge-base/architecture/atlas-ai-architecture.md](knowledge-base/architecture/atlas-ai-architecture.md).

## Licence

Apache-2.0. See [LICENSE](LICENSE).
