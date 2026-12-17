---
title: "ATLAS-AI: research, implementation plan and architecture"
doc_id: KB-ARCH-001
version: 1.1.0
status: approved
approved_by: Primesh
approved_on: 2026-12-16
source: https://claude.ai/artifact/MyzzVuXbY39y3tkqb3FYck (revision 81)
---

> **Versioning.** This file is the canonical, versioned copy of the approved design. Change it only by
> pull request, bump `version` above (semver: major = a decision reversed, minor = a section added or
> changed, patch = wording), and add a line to [CHANGELOG.md](../CHANGELOG.md). The six diagrams in the
> source doc are shown here as captions only; open the source link to see them.

# ATLAS-AI: research, implementation plan and architecture

Dec 15, 2026 @Primesh

## Summary

Build ATLAS-AI as a small Python runtime that owns the workflow state, the human gates and the model layer, with 10 agents (one orchestrator and nine specialists), and ship a public v0.1 in 2 weeks, with 7 of the 10 agents taking work from research to a reviewed PR.

- **What exists today.** The 12 projects reviewed split into two kinds. Prompt packs (BMAD, Spec Kit, AIWG, autonomous-sdlc, krukovden/sdlc) install markdown agents into an AI IDE and rely on that IDE's model. Runtimes (MetaGPT, ChatDev, sdlc-harness, TheBotCompany, Agyn, adws) run the agents themselves. None targets R&D work plus software for a solo founder, and most either sprawl to 40 to 200 agents or cover only plan-to-code.
- **Where ATLAS fits.** A runtime that covers the whole loop, from research to support, with a deterministic state machine built on LangGraph, artifacts in git, and gates you approve from the CLI. It also exports its agents to Claude Code, Cursor, Codex and others, and exposes itself as an MCP server, so it works inside the tools people already use.
- **Language.** Python 3.11+, packaged with uv and published to PyPI. The R&D audience lives in Python, and the best model-agnostic agent libraries are Python-first. The package is `atlas-research-sdlc` with an `atlasai` command (`atlas-ai` is taken on PyPI).
- **Model-agnostic by design.** Agents ask for a tier (reasoning, coding or fast), not a model. A thin provider interface maps tiers to any provider, with Pydantic AI as the default backend and local models through Ollama.
- **Don't rebuild a coding agent.** The Engineer agent delegates code changes to an executor: a built-in one, or Claude Code, Codex CLI, opencode, Aider or OpenHands, each in its own container on a fresh clone of the repo.
- **From macroly-coordinator, keep** agent files as markdown with front matter, the BRD and ADR templates, agent labelling on commits and PRs, and the rule that only the owner merges. **Change** everything that ties it to Claude Code and Macroly, and replace manual agent hand-offs with an orchestrator.

## Landscape: 12 open-source AI SDLC projects

Every project reviewed picks one of two architectures: a prompt pack that runs inside someone else's agent, or a runtime that runs the agents itself. Your five links cover four projects (the dev.to article is the write-up of bitbitcodes/autonomous-sdlc) plus Agent OS from the Medium comparison. The last seven rows are new finds.

| Project | Kind | Agents | Stages covered | Human gates | Model coupling | Stack and install |
| --- | --- | --- | --- | --- | --- | --- |
| [autonomous-sdlc](https://github.com/bitbitcodes/autonomous-sdlc) ([article](https://dev.to/satinathnit/i-built-40-ai-agents-that-execute-the-entire-software-development-lifecycle-f5i)) | Prompt pack + CLI | 52 (1 orchestrator, 12 stage, 39 sub) | 13 phases, problem validation to retirement | Risk-policy approvals; escalate after 3 failed retries | Runs in 9 AI IDEs; 3 model tiers per agent | Python, `pip` / `uvx` |
| [krukovden/sdlc](https://github.com/krukovden/sdlc) | Prompt pack | 6: Lead, Coder, Tester, Reviewer, Security, Rubber Duck | Clarify, research, design, plan, implement | Approve after every phase (or `--auto-approve`) | Claude Code, Copilot, Codex; Rubber Duck reviews on a second model | Node `npx`, Python stdlib dashboard |
| [sdlc-harness](https://github.com/madhavmadupu/sdlc-harness) | Runtime | 4: Architect, Coder, QA, Stack Analyst | Feature to tasks to code | Automated quality gates only | Provider seam; opencode adapter routes to any LLM | TypeScript, Node 22, `npm` |
| [Spec Kit](https://github.github.com/spec-kit/) | Templates + CLI | 1 assistant, guided | Specify, plan, tasks, implement, converge | Developer reviews each artifact | 41 coding-agent integrations | `uv tool install specify-cli` |
| [BMAD Method](https://deepwiki.com/bmad-code-org/BMAD-METHOD) (v7) | Skill packages | Named personas: analyst, PM, UX, architect, dev, QA, plus a chief of staff | Clarify, plan, build, verify, learn; fast lane or full depth | Human drives each hand-off | Any AI coding tool | Node install, `_bmad/` runtime dir |
| [Agent OS](https://medium.com/@tim_wang/spec-kit-bmad-and-agent-os-e8536f6bf8a4) | Standards + MCP server | Custom | Custom workflows | Not described | Tool-agnostic | MCP server |
| [MetaGPT](https://unpkg.com/aiwg@2026.2.11/docs/references/REF-013-metagpt-multi-agent-framework.md) | Runtime | 5: PM, Architect, Project Manager, Engineer, QA | PRD to design to tasks to code and tests | None by default | Multi-provider config | Python, `pip` |
| [ChatDev 2.0](https://raw.githubusercontent.com/OpenBMB/ChatDev/HEAD/README.md) | Runtime + visual canvas | Any, defined as YAML graphs | Any (1.0's CEO/CTO/programmer company moved to a branch) | Configurable in the graph | Any OpenAI-compatible base URL | Python 3.12, FastAPI, Vue; PyPI `chatdev` |
| [OpenHands SDK](https://docs.openhands.dev/sdk/arch/llm) | Coding-agent library | 1 agent + tools | Coding only | Optional security analyzer | LiteLLM, 100+ providers | Python |
| [TheBotCompany](https://arxiv.org/html/2603.25928v1) | Runtime | 3 managers (plan, implement, verify) that hire markdown-defined workers | Milestone cycles: strategy, execution, verification | Async: dashboard, issues, emergency reset | Multi-provider with tiered routing; tested only on Claude | Node, SQLite tracker, PWA dashboard |
| [Agyn](https://arxiv.org/html/2602.01465v2) | Runtime platform | 4: manager, researcher, engineer, reviewer | Issue to reviewed PR | Reviewer approval is the only "done" | Model per role (GPT-5 vs GPT-5-Codex) | Sandboxes with Nix; agent per GitHub account |
| [AIWG](https://cdn.jsdelivr.net/npm/aiwg@2026.7.12/README.md) | Prompt pack deployer | 90+ in the SDLC framework | Concept, inception, elaboration, construction, transition, production | GO / CONDITIONAL\_GO / NO\_GO at each gate | 8 platforms | TypeScript, `npm i -g aiwg` |
| [adws](https://pypi.org/project/adws/2.3.0/) | Runtime + CLI | Slash-command agents; optional orchestrator | Plan, build, test, review | Risk model with escalation | Vendor-neutral goal; orchestrator is Claude-only in v1 | Python 3.10+, `uv` |

Agent OS is listed from the Medium comparison only; its own site was not reviewed.

### Patterns worth copying

- **An explicit state machine beats a prompt chain.** autonomous-sdlc keeps phase progress in `orchestrator.json` and a plain-English `CONTINUITY.md`, so a new session resumes where the last stopped. Its author lists this as a top lesson.
- **Artifacts are the hand-off, not chat.** MetaGPT, BMAD and Spec Kit pass structured documents (PRD, design, task list) between roles. MetaGPT lets each role subscribe only to the artifact types it needs.
- **Independent review.** autonomous-sdlc runs three reviewers in parallel with no shared context; krukovden's Rubber Duck reviews on a different model; Agyn counts a task done only when the reviewer approves the PR.
- **Model tiers per role.** autonomous-sdlc routes agents to reasoning, coding or fast tiers; Agyn and TheBotCompany pick a model per role.
- **An isolated workspace per task.** adws clones into `trees/<id>/`, krukovden offers a git worktree, Agyn gives each agent a sandbox.
- **Scale-adaptive tracks.** BMAD has a fast lane; krukovden has spike, feature, bugfix and refactor; autonomous-sdlc has lean and full presets.
- **One source, many IDEs.** krukovden generates `.claude/`, `.github/` and `.codex/` from `.sdlc/`; Spec Kit ships 41 integrations.
- **Traceability.** sdlc-harness stores every feature, task, decision and artifact in a SQLite property graph.

### Pitfalls to avoid

- **Agent sprawl.** 52 agents (autonomous-sdlc) or 90+ (AIWG, whose own README gives four different totals) are hard to debug and expensive for a one-person company.
- **Token cost.** TheBotCompany used about 1.65 times the output tokens of Claude Code per attempt, and workers took 70.6% of the spend. Budgets must be a first-class feature.
- **Hidden lock-in.** adws calls itself vendor-neutral but its orchestrator runs only on Claude. Prompt packs inherit whatever model their IDE uses.
- **Unified-API gaps.** Thoughtworks keeps LiteLLM at Trial, citing 25+ CVEs this year and a `drop_params` mode that silently drops unsupported parameters ([radar](https://www.thoughtworks.com/en-in/radar/languages-and-frameworks/litellm)).

## What to keep and change from macroly-coordinator

macroly-coordinator already has the right bones: role agents in markdown, a two-half requirements document, ADRs and owner-only merges. What it lacks is an engine: the owner calls each agent by hand, and everything assumes Claude Code and Macroly's three repos.

| Area | macroly-coordinator today | ATLAS-AI |
| --- | --- | --- |
| Agent definitions | `.claude/agents/*.md` with front matter (name, description, tools) | Keep the format; move to `agents/*.md` with portable fields (tier, allowed tools, input and output artifacts) and export to `.claude/`, `.cursor/`, `.codex/` |
| Requirements | `BRD/TEMPLATE.md`, business half by requirement-scout, technical half by architect, BR-IDs mapped to tasks | Keep, as the PRD template; add a Research Brief and Experiment template for R&D |
| Decisions | `decisions/NNNN-*.md` ADRs | Keep as is |
| Agent rules | Research cites sources and checks licences; requirements say what, not how; unknowns go to open questions | Keep as each agent's built-in rules |
| Labelling | `Agent:` commit trailer, `[agent]` PR prefix, `agent:<name>` label | Keep, applied by ATLAS automatically, not by prompt |
| Merge and release | Only the owner merges and releases | Keep as hard gates that no config can switch off |
| Write scope | `.claude/settings.json` deny rules block edits to sibling repos | Enforce in ATLAS's own policy layer, per agent, for any model |
| Multi-repo contracts | Contracts table and `docs/compatibility.md` | Keep as an optional workspace feature: `atlasai.yaml` lists repos and the contracts between them |
| Flow | Owner invokes requirement-scout, then architect, then each repo's agents | Orchestrator runs the playbook and stops at gates |
| Tools | Claude names: `WebSearch`, `mcp__claude_ai_Notion__*` | Capability names (`web.search`, `docs.read`) bound to any provider or MCP server |
| Stages | Research, requirements, architecture; development lived in each product repo | All nine of your stages, plus R&D experiments |
| State | None; status from `scripts/status.sh` | Event log and run state in `.atlasai/state.db`; `atlasai status` |
| Project facts | Hard-coded in `CLAUDE.md` (Macroly, proprietary weights, Notion workspace) | `atlasai.yaml` and a project `CONTEXT.md` that every agent reads |

Macroly can be the first real user: run ATLAS against macroly-coordinator's repos after v0.1 ships.

## Language and packaging: Python, published with uv

Python is the right call for ATLAS, for a better reason than "research people use it": the orchestrator's hard parts (model abstraction, typed agent outputs, durable workflows) have their most mature open-source libraries in Python.

| Option | For | Against | Verdict |
| --- | --- | --- | --- |
| Python 3.11+ | R&D users already have it; Pydantic AI, OpenHands SDK, MetaGPT, ChatDev and adws are Python; `uv tool install` / `uvx` gives a one-line install, as Spec Kit and autonomous-sdlc do; notebooks and ML tooling sit next to it | Slower start-up than Go; packaging was painful before uv | **Use** |
| TypeScript / Node | Most prompt packs (BMAD, AIWG, krukovden, sdlc-harness) and IDE extensions are Node; `npx` is easy | R&D audience less likely to have it; fewer typed, model-agnostic agent runtimes | Use only for a later VS Code extension or web dashboard |
| Go or Rust | Single static binary, fast | Thin LLM and agent ecosystem; slows a solo builder down | No |

Three choices keep Python from locking anyone in:

1. **Agent and playbook definitions are markdown and YAML**, not Python classes, so any tool can read them.
2. **ATLAS runs as an MCP server** (`atlasai mcp`), so Claude Code, Cursor, Codex or a TypeScript app can drive it.
3. **Coding is delegated through executors** that shell out to any CLI agent, whatever language it is written in.

**Name.** `atlas-ai` is taken on PyPI (a version 0.1.1 package exists) and on npm. The package is `atlas-research-sdlc`, which is free on PyPI and npm as of 2026-12-15: distribution `atlas-research-sdlc`, import package `atlas_research_sdlc`, command `atlasai`. The GitHub repo is ATLAS-AI under the syntek-systems organization.

**Licence.** Apache-2.0, provisionally. Both are permissive and let anyone use ATLAS commercially. Apache-2.0 adds an explicit patent grant from contributors and a patent-retaliation clause, which companies' legal teams like; MIT is shorter and is what most projects above use. Switching from MIT to Apache-2.0 later needs every contributor's agreement, so choosing Apache-2.0 at the start is the safer default.

## Architecture of the orchestrator

The orchestrator is deterministic code, not an LLM: ATLAS compiles each playbook into a LangGraph graph that dispatches each stage to an agent, checkpoints every step, and stops at gates. LLMs only do the work inside a stage. This is the lesson autonomous-sdlc, TheBotCompany and Agyn all point to: control flow you can test and resume beats a chain of prompts.

*Diagram: LangGraph runs the stages; ATLAS adds agents, policy and models (ATLAS-AI architecture · 5 layers)*

Each layer talks only to the one below it, so any provider, tool or executor can be swapped without touching the core.

### Code structure: ports and adapters

The code follows a hexagonal (ports and adapters) design; the layered diagram above shows the same parts by role. The core holds the entities (Run, Playbook, Stage, Agent spec, Artifact, Gate decision, Budget), the use cases (start, run stage, approve, reject, resume, status), the agents with their harness, and LangGraph behind a small `WorkflowEngine` interface. It reaches every outside service only through a port, so any adapter can be swapped, or replaced by a fake in tests, without touching the core. "Provider" names the model port only.

| Port | Side | Adapters | In v0.0.1 |
| --- | --- | --- | --- |
| `RunService` | Driving | CLI, later MCP server and dashboard | CLI |
| `ModelPort` | Driven | Pydantic AI: Anthropic, OpenAI, Gemini, Ollama | Yes |
| `SearchEnginePort` | Driven | Tavily | Yes |
| `TrackerPort` | Driven | GitHub Issues, later Jira and Linear | Yes |
| `CheckpointPort` | Driven | LangGraph SQLite saver, later Postgres | Yes |
| `ArtifactStorePort` | Driven | `.atlasai/` folder; only artifacts/ is committed to git | Yes |
| `RunRegistryPort`, `EventLogPort`, `SnapshotStorePort`, `RunLockPort` | Driven | One SQLite file (`state.db`): run records, append-only events, config snapshot, run lock | Yes |
| `TracerPort` | Driven | JSONL in OpenTelemetry GenAI format, later Langfuse or LangSmith | Yes |
| `RepositoryPort` | Driven | git, GitHub PRs | v0.1 |
| `ExecutorPort` | Driven | opencode, Claude Code | v0.1 |
| `ToolPort` | Driven | Any MCP server | v0.1 |
| `SecretStorePort` | Driven | Environment variables, later a keychain | Env vars |
| `ExportPort` | Driven | Agent files for Claude, Cursor, Codex | Later |

### Component map for v0.0.1

The same architecture, drawn as the files and parts you will build first, with the flow of one run: you start it from the CLI, the engine loads the inputs and hands each stage to an agent, every model, search, GitHub or file call goes through the policy layer, and the engine stops for you at each gate.

*Diagram: Every agent call runs in the harness; the engine stops for you (Component map for v0.0.1 · how a run flows)*

| Component | Where it sits | v0.0.1 |
| --- | --- | --- |
| `agents/*.md` | Agents layer: one file per agent, with front matter and rules | Yes, 4 agents |
| Agent rules | Inside each agent file, plus shared rules (cite sources, label work) prepended to every agent | Yes |
| Policy layer | Inside the agent harness, between agents and everything they call: models, tools, files, GitHub | Yes, minimal: allowed tools and write paths |
| Orchestrator engine | Core: workflow engine plus gate manager | Yes |
| Templates | Inputs the agents fill in | Yes |
| Decisions (ADRs) | Outputs the Architect writes into the artifact store | Yes |
| Run state | Core; LangGraph SqliteSaver checkpoints in .atlasai/state.db | Yes |
| `atlasai.yaml` | Project config: model tiers, playbooks, gate modes, budget; multi-repo contracts are an optional later section of it | Yes, without contracts |
| `CONTEXT.md` | Project facts every agent reads | Yes |
| Provider layer, web search, GitHub Issues | Runtime services behind the policy layer | Yes |
| Commit labelling | Applied by ATLAS when it commits code | No, v0.1 |
| Merge and release | Your gate, outside ATLAS | No, v0.1 and v0.3 |

### How a playbook runs in LangGraph

LangGraph is the engine: ATLAS compiles each YAML playbook into a LangGraph `StateGraph`, with an agent node and a gate node for every stage. Four LangGraph ideas carry the whole design.

- **State.** A typed dict (`RunState`) that every node reads and returns updates to: the idea, the approved artifacts so far, and your latest feedback.
- **Nodes.** Plain Python functions. An agent node calls ATLAS's own code (prompt from the agent file, policy, Pydantic AI model call, artifact write). LangChain's model classes are not used, so any provider still works.
- **Interrupts.** A gate node calls `interrupt(...)`. The graph stops, the CLI shows you the artifact, and `atlasai approve` or `atlasai reject -m "..."` resumes it with `Command(resume=...)`.
- **Checkpointer.** `SqliteSaver` writes the state to `.atlasai/state.db` after every node, keyed by `thread_id` (one per run). That is what makes `atlasai resume` work after you close the terminal.

*Diagram: Each stage is an agent node, then a gate node that pauses for you (How a playbook runs in LangGraph · plan playbook)*

Gates are separate nodes on purpose: on resume, LangGraph re-runs the interrupted node from its start. If the gate lived inside the agent node, every approval would pay for the model call again.

The core in about 40 lines. It ran on 2026-12-15 with langgraph 1.3.3 and langgraph-checkpoint-sqlite 3.2.0 (both MIT) and a stub agent: a reject re-ran the agent with your comments, an approval did not, and each resume worked from a fresh process.

```python
import sqlite3
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from langgraph.checkpoint.sqlite import SqliteSaver


class RunState(TypedDict):
    idea: str
    artifacts: dict[str, str]  # stage -> path of its approved artifact
    feedback: str | None  # your comments after a reject


def agent_node(stage):
    def run(state: RunState):
        path = run_agent(stage, state)  # ATLAS: agent file + policy + Pydantic AI + write artifact
        return {"artifacts": {**state["artifacts"], stage: path}, "feedback": None}

    return run


def gate_node(stage, next_node):
    def gate(state: RunState):
        decision = interrupt({"stage": stage, "artifact": state["artifacts"][stage]})
        if decision["action"] == "reject":
            return Command(goto=stage, update={"feedback": decision["comments"]})
        return Command(goto=next_node)  # approve, or you edited the file and approved

    return gate


def build_graph(stages, db_path=".atlasai/state.db"):
    g = StateGraph(RunState)
    for i, stage in enumerate(stages):
        next_node = stages[i + 1] if i + 1 < len(stages) else END
        g.add_node(stage, agent_node(stage))
        g.add_node(f"gate_{stage}", gate_node(stage, next_node))
        g.add_edge(stage, f"gate_{stage}")
    g.add_edge(START, stages[0])
    saver = SqliteSaver(sqlite3.connect(db_path, check_same_thread=False))
    return g.compile(checkpointer=saver)


# atlasai run plan "Add macro estimates"
graph = build_graph(["research", "product", "architect", "planner"])
config = {"configurable": {"thread_id": "run-0001"}}
graph.invoke({"idea": "Add macro estimates", "artifacts": {}, "feedback": None}, config)

# atlasai approve run-0001   (hours later, new process: state comes from .atlasai/state.db)
graph.invoke(Command(resume={"action": "approve"}), config)
```

Learning path, in order: the [interrupts guide](https://docs.langchain.com/oss/python/langgraph/interrupts) (gates), then the [checkpointers guide](https://docs.langchain.com/oss/python/langgraph/checkpointers) (resume).

### Agent harness: how one agent turn is made reliable

LangGraph is the outer harness (stages, gates, resume); the agent harness is the inner one. Each agent node calls `harness.run(agent, state)`, which returns either a verified artifact or an honest failure, never an unchecked claim of success. The design follows Tejas Kumar's [Harnesses in AI](https://ai.engineer/talks/C_GG5g38vLU-ai-agent-harnesses) talk: reliability comes from code around the model, not from the prompt.

*Diagram: An artifact reaches your gate only after the harness verifies it (Agent harness · inner loop, verifier, retries, trace)*

| Part | What ATLAS does | Why |
| --- | --- | --- |
| Tool registry | Tools named in the agent file, filtered by the policy layer | An agent can only call what it is allowed to |
| Agent loop | ATLAS's own loop; each model call goes through Pydantic AI's [direct model requests](https://pydantic.dev/docs/ai/core-concepts/direct/) | Every step is visible and hookable, and still model-agnostic |
| Context management | Context from the agent file, `CONTEXT.md` and approved artifacts; over the message limit, keep the system and task prompts plus recent messages, and summarise the middle with the `fast` tier | Long runs stay inside the context window, and the trace shows when compression happened |
| Guardrails | Max steps and max messages per attempt, max 3 attempts, token and cost caps, all enforced in code | The model never polices its own resource use |
| Verifier | Deterministic checks on the artifact and the tool history | Success is judged from evidence, not from the model saying it is done |
| Harness-performed steps | GitHub token and search key used by the harness, never put in prompts | Credentials stay out of the model's context |
| Trace | One JSONL file per run in `.atlasai/traces/` | You can replay exactly what happened |

**Verifiers per agent** (all plain code, no model calls):

| Agent | Verifier checks | Release |
| --- | --- | --- |
| Research Scout | Every cited URL appears in its own fetch log; every claim has a citation; the brief has all template sections | v0.0.1 |
| Product Scout | Every requirement has a BR-ID, a must/should/could priority and an acceptance criterion | v0.0.1 |
| Architect | Every ADR has context, decision and consequences; every task maps to at least one BR-ID | v0.0.1 |
| Planner | Every ticket maps to a BR-ID; every BR-ID has a ticket; after the push, the apply step confirms the issue numbers exist on GitHub | v0.0.1 |
| Engineer | Tests pass in the worktree; the diff touches only allowed paths; each acceptance criterion has a test | v0.1 |

The last row is ATLAS's grounded version of the talk's "dynamically generated harness": the acceptance criteria you approve at the PRD gate become the Engineer's verification checks, so the checks exist and are approved before any code is written. Coding executors such as Claude Code are full harnesses already; ATLAS wraps only the verifier and the trace around them.

### Audit trail: who did what, and when

Git is the record of who did what: every artifact version and every human decision is a commit, so `git log` tells the story even if ATLAS's own files are lost. This follows Levi Strauss's agentic SDLC rule "auditable always: every agent action and human override is logged", where each agent's change is a labelled commit and the merged spec PR is the approval record.

| Record | Where | Holds | Used for |
| --- | --- | --- | --- |
| Git commits | Project repo | Each artifact version and each gate decision, with trailers naming run, agent, agent version and model | The lasting audit trail |
| Events table | `events` in `.atlasai/state.db` | Append-only rows: time, run, actor, event, detail | Fast queries, `atlasai log run-0003` |
| Trace | `.atlasai/traces/<run>.jsonl` | Every prompt, response, tool call, tokens and cost, in OpenTelemetry GenAI format | Debugging, cost, later export to Langfuse or LangSmith |
| Checkpoints | LangGraph saver in `.atlasai/state.db` | State after every step | Resume and rework, not auditing |

An agent's commit carries its identity and the exact version of its prompt file:

```
docs(adr): ADR-007 v2 - calculate macros in server

Atlasai-Run: run-0003
Atlasai-Agent: architect
Atlasai-Agent-Version: 4f2c9a1  (git hash of agents/architect.md)
Atlasai-Model: anthropic:claude-opus-5-5
Atlasai-Trace: .atlasai/traces/run-0003.jsonl#span-41
```

- **Human decisions are logged.** `atlasai approve`, `reject` (with comments), your own edits to an artifact, and any skipped gate each become an event row and a commit under your git name. Agent commits use a fixed ATLAS author, so git log separates human and agent work.
- **Every version is kept.** A rejected ADR stays as `adr-007.v1.md`; the revision is `v2`, and the gate shows the diff between them.
- **One summary per gate.** `atlasai status` shows what changed, verifier results and retries, and cost, instead of raw logs.
- **Runs link to tickets.** The run ID goes on the GitHub Issue (later Jira) it works on, and the issue number goes in the run's events.
- **Agent files are versioned like code.** Changes to `agents/*.md` go through a commit or PR, so a bad output can be traced to the prompt version that produced it.

### Safety and consistency rules

These rules close the gaps found in the architecture review of 2026-12-16. Rules S1 to S10 ship in the v0.0.1 alpha and add about half a day to the two-day plan; S11 to S17 must be in place before v0.1 runs any code.

**In v0.0.1**

| # | Rule | How ATLAS enforces it |
| --- | --- | --- |
| S1 | Side effects happen only after a gate, in code | Agents never call GitHub or git. An apply node after each gate does the push or commit. Every write carries an idempotency key (run ID + stage + item ID, kept as a hidden marker in the issue body) and is an upsert, so a resume or retry never creates duplicates. Gate nodes do nothing before interrupt(), because LangGraph re-runs that code on resume. |
| S2 | Every run has a hard token cap | A per-run token cap is enforced in the harness and counts retries and context compression. Spend is saved in the events table, so a resume does not reset it. USD budgets apply only to models with a known price; an unpriced model needs a token cap. Model calls have an HTTP timeout and each agent turn has a wall-clock limit. |
| S3 | Only artifacts are committed | atlasai init writes a .gitignore that commits only .atlasai/artifacts/. Traces and state.db stay local. Known secret values are masked before a trace is written. Read tools refuse .env, key files and anything gitignored. The README states that CONTEXT.md and repo content are sent to the chosen model provider. |
| S4 | An approval covers exact content | The approval event and gate commit record the artifact's sha256. The next stage reads that version and stops if the file has changed. After a human edit, the verifier runs again and its result is shown before approval; an override is allowed and logged. |
| S5 | Agents cannot change their own rules | Each agent writes only its own artifact folder, set in code. atlasai.yaml, the playbook and every agent and rules file are snapshotted with hashes when a run starts, and the run uses only the snapshot. |
| S6 | Web content is untrusted | web.fetch only opens URLs returned by this run's search results, with GET. Tool output enters the prompt as quoted, untrusted data. The gate view strips terminal control characters and flags HTML comments, hidden Unicode and links whose text differs from their target. |
| S7 | A run resumes only on the version it started with | Each run stores a schema version and its playbook snapshot. The graph is compiled from the snapshot, and a resume across an incompatible version stops with a clear message. |
| S8 | Failure, crash and concurrency have one defined path | After 3 failed verifier attempts, the stage goes to a failure gate: retry, edit the artifact yourself, or abort. Writes follow one order: event row, then git commit, then checkpoint. On start-up, a reconcile step replays any logged decision that has no checkpoint. A per-run lock in state.db stops two processes resuming the same run. |
| S9 | ATLAS commits on its own branch | Artifacts are committed on atlasai/run-\<id>, never on the branch you have checked out. Agent commits use a fixed ATLAS author; gate decisions use your git name. |
| S10 | Run IDs are unique across machines | Run IDs carry a short random suffix (for example run-0003-k7f2), because state.db is not in git. |

**Before v0.1 runs code**

| # | Rule | How ATLAS enforces it |
| --- | --- | --- |
| S11 | Executors run in a container | Each task runs in Docker on a fresh clone, not a worktree, with only the model key it needs, no push credentials and no access to .atlasai/. ATLAS commits and pushes from outside with git hooks disabled. Each executor gets max turns, allowed tools and a wall-clock timeout. |
| S12 | Only a human approves | atlasai approve needs an interactive terminal and a short code shown only on the gate prompt. Each decision records how it was made. |
| S13 | Tests run inside the sandbox | The verifier runs tests in the executor's container. It fails if existing tests or assertions were removed, and maps each acceptance criterion to a test by an ID in the test name (for example test\_BR\_3\_ac1). |
| S14 | Reviewers see evidence, not claims | The Reviewer gets the diff, the ADR and the acceptance criteria, not the Engineer's PR text. Agents read GitHub comments only from the repo owner by default. |
| S15 | ATLAS cannot merge | The Repo port has no merge operation and refuses any push to the default branch. Setup uses a fine-grained token for one repo (contents, issues, pull requests; no admin), and the README recommends branch protection on main. |
| S16 | A new repo's config must be trusted once | On the first run in a repo, ATLAS shows its tools, executor command and gate modes and asks you to trust them, and asks again when they change. |
| S17 | Executor spend and MCP tools stay inside limits | The executor's reported usage counts against the run budget. Only MCP servers named in atlasai.yaml load, and their tool lists are written to the trace. |

Later releases: a tamper-evident audit trail (hash-chained events, signed commits), a stronger sandbox with a network allowlist, secret and dependency scans of agent output (Security Officer, v0.2), a monthly budget shared across machines, injection detection on fetched content, multiple approvers, a Postgres checkpointer for parallel runs, and PyPI Trusted Publishing (worth doing on the first publish if time allows).

### Core concepts

- **Playbook.** A YAML file listing stages, the agent for each, the artifacts it consumes and produces, and the gate after it. Built-ins: `spike` (research only), `feature`, `bugfix`, `release`, `maintenance`. Users copy and edit them.
- **Artifact.** A typed markdown file with front matter (type, version, status, author agent, links to parents) under `.atlasai/artifacts/`, committed to git. Types: research brief, experiment report, PRD, plan, ADR, design, test plan, test report, security report, release notes, incident. Agents subscribe to the types they read, as in MetaGPT.
- **Run.** One execution of a playbook. LangGraph checkpoints every step in `.atlasai/state.db` (SQLite), so `atlasai resume` continues after a crash, a closed laptop or a three-day wait for your approval. A generated `.atlasai/CONTINUITY.md` gives a plain-English status for humans and IDE agents (from v0.2).
- **Gate.** A pause for a human decision: approve, reject with comments (the agent revises), or edit the artifact yourself. Each gate has a mode: `manual` (wait), `notify` (proceed after a timeout unless you object) or `auto`. Merging and production deploys are always manual; no config can change that. In v0.1, any gate before an outside side effect (tracker push, branch push, pull request) also stays manual.
- **Policy.** Per agent: allowed tools, writable paths, allowed repos, max tokens and cost per run. This replaces macroly-coordinator's `.claude/settings.json` deny rules and works the same for every model.
- **Traceability.** Requirement IDs (BR-1, BR-2…) flow from the PRD into tickets, PRs, tests and release notes, so `atlasai trace BR-3` shows everything that touched a requirement.

### Model-agnostic provider layer

Agents never name a model. They name a tier, and `atlasai.yaml` maps tiers to models:

```yaml
models:
  reasoning: anthropic:claude-opus-5-5     # research, architecture, review
  coding:    openai:gpt-5-codex             # engineer
  fast:      ollama:qwen3:14b               # triage, summaries, labels
  second_opinion: google:gemini-2.5-pro     # cross-model review
budget:
  per_run_usd: 15
  per_month_usd: 200
```

- A small `ModelProvider` protocol (chat, tool calls, structured output, streaming, token count) is the only thing the core imports.
- The default backend is [Pydantic AI](https://pydantic.dev/docs/ai/durable-execution/overview/): typed, validated outputs, many native providers, and OpenAI-compatible endpoints for local models. A LiteLLM adapter ships as an optional extra, not the default, given the Thoughtworks caveats above.
- Each provider declares its capabilities (tool calling, JSON schema, vision, context size). Agents state what they need, and the router refuses or falls back instead of silently dropping parameters.
- If durable execution is needed later, Pydantic AI already integrates with Temporal, DBOS, Prefect and others; the LangGraph SQLite checkpointer is enough to start.

### Executors: how code actually gets written

The Engineer agent turns a ticket into a task spec, then hands it to an executor in a Docker container on a fresh clone, on a feature branch, with no push credentials (rule S11):

| Executor | When to use it |
| --- | --- |
| Built-in | No other tool installed; uses the `coding` tier with file, shell and git tools |
| Claude Code (`claude -p`) | You have a Claude subscription |
| Codex CLI (`codex exec`) | You have OpenAI access |
| opencode / Aider | Any model, including local ones |
| OpenHands SDK | Sandboxed, long-running tasks |

The executor returns a diff, test results and a log. ATLAS, not the executor, commits with the `Agent:` trailer, pushes and opens the PR, so labelling and policy are identical whichever tool wrote the code.

### Integrations

Integrations are MCP servers first: GitHub, Jira, Linear, Notion and Slack already have them, so ATLAS adds no custom client code. A small built-in fallback covers GitHub Issues and PRs through the REST API, because that is all a solo founder needs on day one. Ticket systems sit behind one `Tracker` interface, so the Planner writes the same plan to GitHub Issues, Jira or Linear.

## The 10 agents and where they work

Ten agents cover all nine of your stages: one orchestrator and nine specialists. The count stays at ten by merging roles a one-person company would never staff separately (release, DevOps and support become one Operator) and by running extra copies of an agent instead of adding new types (three blind reviewers are three Reviewer instances on different models).

*Diagram: Nine stages, seven human gates, one loop (ATLAS-AI SDLC loop · 9 stages, 7 gates)*

A failed test or security finding at stage 7 goes back to the Engineer as a new task; a rejected gate goes back to the same agent with your comments. Support findings start the next cycle at Research or Requirements.

| # | Agent | Stages | Produces | Model tier | Human gate on its work |
| --- | --- | --- | --- | --- | --- |
| 0 | Orchestrator | All | Status digests only (routing and gates are code, not this agent), `CONTINUITY.md`; never edits code | fast | None (it is the router) |
| 1 | Research Scout | 1, 9 | Research brief, sourced tables of papers, datasets, repos and licences, experiment proposals and reports | reasoning | G1 |
| 2 | Product Scout | 2, 9 | PRD business half: problem, users, BR-IDs, acceptance criteria, success metrics | reasoning | G2 |
| 3 | Planner | 3 | Epics, stories and tickets (GitHub Issues, Jira or Linear), milestones, estimates | reasoning | G3, before anything is written to the tracker |
| 4 | Architect | 4 | PRD technical half, ADRs, interface contracts, task breakdown | reasoning | G4 |
| 5 | Engineer | 5 | Branches, code, unit and integration tests, PRs; runs R&D experiments | coding | Via Reviewer, then G5 |
| 6 | Reviewer | 5 | PR review on a second model, PASS or FAIL with comments; checks code against ADRs | second\_opinion | G5: you merge |
| 7 | QA Engineer | 6, 7 | Test plans, E2E suites (for example Playwright), QA reports, benchmark and eval reports | coding | G6 |
| 8 | Security Officer | 5, 7 | Secret, dependency and static scans, threat model, pen-test checklist, sign-off pack | reasoning | G6 |
| 9 | Operator | 6, 8, 9 | CI/CD workflows, sandbox and production deploys, rollback runbooks, release notes, issue and alert triage, dependency updates | coding | G7 for production |

### Agent definition format

Each agent is one markdown file, the same idea as macroly-coordinator's agents, with portable fields:

```markdown
---
name: research-scout
description: Sourced answers to research questions; papers, datasets, prior art, licences.
tier: reasoning
tools: [web.search, web.fetch, docs.read, fs.write:.atlasai/artifacts/research]
reads: [project_context, prd]
writes: [research_brief, experiment_report]
max_cost_usd: 3
---
You are the research scout for {{project.name}} ...
Rules: every claim has a source link; report numbers with their conditions;
check licences; say clearly when nothing was found.
```

`atlasai export --ide claude|cursor|codex|copilot` renders the same files into each IDE's format, as krukovden/sdlc does, for people who prefer to drive agents by hand.

### Architect: required diagrams in each ADR

The Architect decides what its design changes, and a rules file turns that into the diagrams its ADR must contain. The Product Scout's PRD says what to build and why; the Architect's ADRs say how, with the diagrams as Mermaid text inside the ADR.

```yaml
# ADR front matter, set by the Architect
changes:
  data_model: true      # new or changed entities or tables
  api: true             # new or changed endpoints or contracts
  cross_service: true   # a flow spans 2+ services or repos
  lifecycle: false      # something gains statuses
  infra: false
```

```yaml
# rules/architect.yaml, editable per project
always: [c4_context]
when:
  data_model: [erd]
  api: [sequence]
  cross_service: [sequence, c4_container]
  lifecycle: [state]
  infra: [deployment]
```

The verifier checks that each required diagram is present (`erDiagram`, `sequenceDiagram` and so on) and that every Mermaid block parses. A failure goes back to the Architect with the exact error, up to 3 retries. You see the `changes` flags at the top of the ADR at the architecture gate.

### R&D specifics

- **The `spike` playbook** runs Research only and ends at an approved brief: no code, no tickets.
- **Experiments are artifacts.** The Research Scout writes a hypothesis, method and success metric; the Engineer runs it in a worktree; the QA Engineer reports the result against the metric. Results feed the PRD.
- **Honesty rules** carried over from Macroly: never claim a metric without a result to cite, and compare numbers only when dataset and metric match.

### What agents cannot do alone

A real penetration test and a security sign-off need a human, or a paid tester, to put their name on it. The Security Officer prepares the evidence (scan output, threat model, checklist results) so the sign-off takes minutes, not days.

## Implementation plan

Ship a public v0.1 in 2 weeks (10 working days) by cutting it to the core loop: research to a reviewed PR on GitHub, with 7 of the 10 agents. QA, security, deploys and support follow in v0.2 and v0.3. The days assume full-time work with AI coding help and leave no slack, so anything that slips moves to v0.2 instead of delaying the release.

*Diagram: Public v0.1 in 2 weeks; quality and operations follow (ATLAS-AI roadmap · v0.1 in 2 weeks, then v0.2 and v0.3)*

v0.1 is labelled experimental: it researches, plans and writes reviewed code, but does not yet run E2E tests, scan for security issues or deploy.

### Fastest option: v0.0.1 alpha in 2 days

In 2 days ATLAS can publicly ship the R&D front half of the loop: research, requirements, design and planning, with your approval between each step. It writes no code yet. This is the part no other project does well for R&D work, and it is pure model calls and markdown files, so little can go wrong in 2 days.

**What it does.** `pip install atlas-research-sdlc`, then:

```
atlasai init                       # writes atlasai.yaml (model per tier) and .atlasai/
atlasai run spike "Can a small VLM estimate portion size from one photo?"
atlasai run plan "Add macro estimates to the meal API"
atlasai resume                     # continue a run after closing the terminal
```

- `spike`: Research Scout writes a sourced research brief, then you approve, reject with comments, or edit it.
- `plan`: Research Scout, then Product Scout (PRD with BR-IDs and acceptance criteria), then Architect (ADR and task breakdown), then Planner (tickets). A gate follows each step. With `--push`, the approved tickets become GitHub Issues.
- Any model: tiers in `atlasai.yaml` map to any provider Pydantic AI supports, including local Ollama.

| In v0.0.1 | Cut until v0.1 |
| --- | --- |
| Orchestrator + 4 agents: Research Scout, Product Scout, Architect, Planner (ported from macroly-coordinator) | Engineer, Reviewer and code executors |
| Playbooks `spike` and `plan` | `feature` playbook (plan through to PR) |
| Gates as a prompt in the terminal: approve, reject with comments, or edit in `$EDITOR` | `atlasai approve` from a second terminal; `auto` mode |
| LangGraph engine with SQLite checkpoints, a per-run token cap, and `atlasai resume` | Run history view, USD budgets |
| Web search through one optional search API key (for example Tavily); without a key, the brief is marked "unsourced" | Search through MCP servers |
| GitHub Issues through the REST API | Labels, milestones, other trackers |

**Two-day plan.**

| Half-day | Build | Done when |
| --- | --- | --- |
| Day 1, morning | Repo under syntek-systems, `pyproject.toml`, Typer CLI, `atlasai.yaml` loader, tier router on Pydantic AI | `atlasai ask` answers on a hosted model and on Ollama |
| Day 1, afternoon | Engine on LangGraph: playbook YAML compiled to a graph, SqliteSaver checkpoints, gate nodes with interrupt() shown as terminal prompts, agent harness (own loop, step and message limits, retry up to 3, JSONL trace), artifact writer, `atlasai resume` | A test playbook pauses at a gate, survives a restart and finishes |
| Day 2, morning | The 4 agent files, templates (research brief, PRD, ADR, plan) and a verifier for each agent; search tool; GitHub Issues push | `atlasai run plan` on a real idea gives four approved artifacts and issues |
| Day 2, afternoon | Engine tests, README with a recorded example run, publish 0.0.1 to PyPI, tag the release | `pip install atlas-research-sdlc` works for someone else |

**Risks.** Web search is the shakiest part, because providers expose it differently; that is why one search API is the only option in v0.0.1. If day 1 slips, GitHub Issues push moves to v0.0.2 and the release still goes out with the markdown plan.

After v0.0.1, the day-by-day plan below becomes the road to v0.1, starting at day 6 (Planner and Engineer), because days 1 to 5 are mostly done.

### v0.1, day by day

| Days | Build | Done when |
| --- | --- | --- |
| 1 | Repo, `pyproject.toml` for `atlas-research-sdlc`, CI (ruff, pytest), ADRs for Python + uv, LangGraph as the engine, and the licence | CI is green on the empty package |
| 2 | `ModelProvider` protocol on Pydantic AI, tier router, `atlasai.yaml`, loader for `agents/*.md` | `atlasai ask --agent research-scout` works on a hosted model and on Ollama |
| 3 to 4 | Engine: YAML playbooks compiled to LangGraph, SqliteSaver checkpoints, per-run token cap, `atlasai run / status / resume`; gates with `atlasai approve / reject` (manual and auto modes); artifact store and templates | A two-stage test playbook pauses at a gate, survives a restart and finishes |
| 5 | Research Scout, Product Scout and Architect, ported from macroly-coordinator; `spike` playbook | **Gate 1:** `atlasai run spike "..."` produces an approved research brief |
| 6 | Planner writing to GitHub Issues through the REST API | An approved plan becomes labelled issues |
| 7 to 8 | Engineer and the executor interface with two adapters, opencode (any model) and Claude Code; a Docker container on a fresh clone per task; ATLAS commits with the `Agent:` trailer and opens the PR | One issue becomes a PR on a sample repo |
| 9 | Reviewer on the `second_opinion` model posts PASS or FAIL on the PR; `feature` playbook end to end; bug fixing | `atlasai run feature "Add CSV export"` goes from idea to a PR you merge |
| 10 | README and quick start, one example repo, install test on a clean machine, publish to PyPI, tag v0.1.0 | **Gate 2:** `uv tool install atlas-research-sdlc` and the quick start work for someone else |

### What ships when

| Release | When | Scope |
| --- | --- | --- |
| v0.1 | End of week 2 | Orchestrator, Research Scout, Product Scout, Planner, Architect, Engineer, Reviewer; `spike` and `feature` playbooks; GitHub only; opencode and Claude Code executors |
| v0.2 | Weeks 3 to 4 | QA Engineer and Security Officer; parallel blind reviews; escalation to you after 3 failed retries (the retries themselves ship in v0.0.1); `atlasai cost`; `atlasai mcp` server; `bugfix` playbook; `CONTINUITY.md` |
| v0.3 | Weeks 5 to 7 | Operator agent; generated CI/CD; sandbox and production deploys with rollback; Jira and Linear through MCP; support triage; `atlasai export` for IDEs; `notify` gate mode |
| Later | When users ask | Built-in coder executor; Codex, Aider and OpenHands executors; LiteLLM extra; eval suite across models; web dashboard; multi-repo contracts |

### Repository layout

```
atlas-ai/
  pyproject.toml              # distribution: atlas-research-sdlc, command: atlasai
  src/atlas_research_sdlc/
    cli/                      # Typer commands: init, run, status, approve, reject, resume, ask
    core/                     # playbook-to-LangGraph compiler, gate nodes, policy, token cap
    providers/                # ModelProvider protocol, tier router, pydantic-ai backend
    agents/                   # runtime + built-in agent specs (*.md)
    playbooks/                # spike.yaml, feature.yaml in v0.1
    artifacts/                # templates: research brief, PRD, plan, ADR
    executors/                # opencode, claude_code in v0.1
    integrations/             # tracker interface, GitHub REST
  tests/  docs/  examples/
```

Later releases add `exporters/`, `mcp_server/` and `evals/`, and more executors and playbooks.

In a user's project, `atlasai init` creates `atlasai.yaml`, `CONTEXT.md` (the facts that lived in macroly-coordinator's `CLAUDE.md`) and `.atlasai/`.

### Before day 1

- [ ] Create the ATLAS-AI repo under syntek-systems and give Claude access to it, so day 1 can start
- [ ] Pick the licence (Apache-2.0 or MIT)
- [ ] Tell me which hosted models to use for the reasoning and coding tiers, and whether Ollama is installed
- [ ] Install opencode or Claude Code on the machine that will run the Engineer

## Future work

These ideas are agreed in principle but kept out of the alpha; each is a candidate for v0.1 or later.

| Idea | What it adds | Source |
| --- | --- | --- |
| Skip a diagram only with a reason | The Architect must write "not needed because…" to drop a diagram; a bare `false` fails the verifier | ADR review discussion |
| Peer architect review | A second agent on a different model checks the ADR's flags and reasons before the gate, with one revision round | ADR review discussion |
| Code checks the ADR | If the Engineer's diff adds a migration or route the ADR did not plan for, the Reviewer flags it | ADR review discussion |
| `AgentRunner` port | Each agent runs either natively (harness plus provider) or on an executor such as opencode or Claude Code, set per agent in `atlasai.yaml` | Provider vs executor discussion |
| Agent track record | `atlasai stats`: first-try approval rate, rework rounds, verifier retries, cost per agent, from the events table | Agent evaluation discussion |
| Offline evals | `evals/<agent>/` test cases scored by the verifier plus a judge model, compared with the last score before a prompt or model change | Agent evaluation discussion |
| Five questions per agent | Agent files declare trigger, input, action, output and hand-off; the verifier checks all five | Levi Strauss talk |
| "Needs input" outcome | An agent can stop and ask a question when the request is ambiguous, instead of guessing | Levi Strauss talk |
| Many reviewers, one fixer | Review agents post comments in parallel; one helper agent applies all fixes, avoiding merge conflicts | Levi Strauss talk |
| Gates as GitHub PR reviews | Artifacts arrive as PRs; approve or request changes on GitHub | Levi Strauss talk |
| EARS requirements | PRD acceptance criteria written as "When X, the system shall Y", easy to turn into tests | Levi Strauss talk |
| Fixed gate order, security last | Test, accessibility, performance, code review, then security, so security sees every change | Levi Strauss talk |
| Delivery metrics | Throughput, first-pass rate, share of AI-assisted PRs | Levi Strauss talk |
| Trace export | Send the OpenTelemetry trace to Langfuse, LangSmith or Arize Phoenix | Trace discussion |
| Evidence validation | Review evidence tied to a commit SHA and rejected if synthetic; review the L400 workshop's lab for ideas | [agentic-sdlc-l400](https://github.com/ibranibeny/agentic-sdlc-l400) |

The Levi Strauss ideas come from Jenny Patchen's GitHub Universe 2026 talk, [17 agents, one SDLC](https://tech.hub.ms/github-copilot/videos/17-agents-one-sdlc-how-levi-strauss-reimagined-development-on-github).

## Risks and open questions

| Risk | Mitigation |
| --- | --- |
| Scope: nine stages and ten agents is a lot for one builder | v0.1 covers stages 1 to 5 only; testing, security and deploys come in v0.2 and v0.3 |
| Cost: multi-agent runs burn tokens (TheBotCompany: about 1.65 times Claude Code's output tokens) | Per-run and monthly budgets enforced by the core; `fast` tier for routing and triage; local models where quality allows |
| Rubber-stamp reviews when every agent uses the same model | Reviewer runs on a different provider; parallel blind reviews for risky changes |
| Prompt injection from issues, web pages or PR comments leading to harmful actions | Least-privilege tools per agent; side effects only in apply steps after a gate; fetched content treated as untrusted; executors sandboxed (Safety and consistency rules); merge and production gates are hard-wired |
| Provider differences (tool calling, JSON mode, context size) | Capability declarations per provider; fail loudly instead of dropping parameters; eval suite run on each supported model |
| Crowded space: Spec Kit and BMAD have large communities | Position on what they lack: a runtime with state and gates, R&D experiments as first-class work, and a 10-agent limit sized for one person |
| LangGraph and langchain-core change often and add dependencies | Pin version ranges; keep LangGraph behind ATLAS's own engine interface so it can be swapped; only nodes, interrupts and the checkpointer are used |

### Open questions for you

- [ ] Licence: Apache-2.0 or MIT?
- [ ] Reserve `atlas-research-sdlc` on PyPI now with a 0.0.1 placeholder, so nobody takes it before v0.1?
- [ ] Which tracker do you use day to day: GitHub Issues, Jira or Linear? v0.1 uses GitHub Issues; your answer decides what v0.3 adds first.
- [ ] Which model accounts do you have today? They decide the first two provider backends and the first external executor.
- [ ] Where should sandbox deploys go first (Fly.io, Render, a VPS with Docker)?
- [ ] Should Macroly be the pilot project, given it is private and proprietary?

## Sources

Pages opened on 2026-12-15; some were served from a cached copy a few weeks older.

- [bitbitcodes/autonomous-sdlc README](https://github.com/bitbitcodes/autonomous-sdlc) and [dev.to write-up](https://dev.to/satinathnit/i-built-40-ai-agents-that-execute-the-entire-software-development-lifecycle-f5i)
- [krukovden/sdlc](https://github.com/krukovden/sdlc)
- [madhavmadupu/sdlc-harness](https://github.com/madhavmadupu/sdlc-harness)
- [Spec Kit, BMAD and Agent OS (Medium)](https://medium.com/@tim_wang/spec-kit-bmad-and-agent-os-e8536f6bf8a4)
- [GitHub Spec Kit docs](https://github.github.com/spec-kit/)
- [BMAD Method on DeepWiki](https://deepwiki.com/bmad-code-org/BMAD-METHOD)
- [MetaGPT summary (AIWG reference)](https://unpkg.com/aiwg@2026.2.11/docs/references/REF-013-metagpt-multi-agent-framework.md)
- [ChatDev 2.0 README](https://raw.githubusercontent.com/OpenBMB/ChatDev/HEAD/README.md)
- [OpenHands SDK LLM architecture](https://docs.openhands.dev/sdk/arch/llm)
- [TheBotCompany paper](https://arxiv.org/html/2603.25928v1)
- [Agyn paper](https://arxiv.org/html/2602.01465v2)
- [AIWG README](https://cdn.jsdelivr.net/npm/aiwg@2026.7.12/README.md)
- [adws on PyPI](https://pypi.org/project/adws/2.3.0/)
- [Thoughtworks Radar: LiteLLM](https://www.thoughtworks.com/en-in/radar/languages-and-frameworks/litellm)
- [Pydantic AI durable execution](https://pydantic.dev/docs/ai/durable-execution/overview/)
- PyPI and npm name checks for `atlas-ai`, `atlas-sdlc` and `atlas-research-sdlc`, run 2026-12-15
- [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) and [checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)
- [17 agents, one SDLC: How Levi Strauss reimagined development on GitHub](https://tech.hub.ms/github-copilot/videos/17-agents-one-sdlc-how-levi-strauss-reimagined-development-on-github) (GitHub Universe 2026 talk; transcript supplied by Primesh)
- [From Copper Rivets to Agents: How Levi's Rebuilt Software Delivery](https://asdm.ai/en-us/blog/levi-agentic-sdlc)
- [agentic-sdlc-l400](https://github.com/ibranibeny/agentic-sdlc-l400), a community workshop inspired by the talk
