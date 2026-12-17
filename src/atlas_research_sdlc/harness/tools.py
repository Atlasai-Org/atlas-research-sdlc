"""Tool registry and policy. An agent sees only the tools its front matter lists (policy layer).

Tools never get credentials in their arguments: anything secret (search key, later the GitHub
token) is held by the adapter the tool calls, so it never enters the model's context.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from atlas_research_sdlc.domain.errors import PolicyViolation
from atlas_research_sdlc.domain.models import ArtifactRef, ToolSpec
from atlas_research_sdlc.ports import (
    ArtifactStorePort,
    EventStorePort,
    RepositoryPort,
    SearchEnginePort,
)
from atlas_research_sdlc.utils.content_guard import as_untrusted, is_refused_path

MAX_READ_BYTES = 60_000
MAX_SEARCH_RESULTS = 10


@dataclass
class ToolContext:
    run_id: str
    stage: str
    agent: str
    root: Path
    inputs: dict[str, ArtifactRef]  # approved artifacts of earlier stages, pinned by sha256
    store: ArtifactStorePort
    events: EventStorePort
    search: SearchEnginePort
    repo: RepositoryPort | None
    calls: list[dict[str, Any]] = field(default_factory=list)  # evidence for verifiers


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    run: Callable[[dict[str, Any], ToolContext], str]


def _obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required}


# ------------------------------------------------------------------ built-in tools


def _artifacts_read(args: dict[str, Any], ctx: ToolContext) -> str:
    stage = str(args.get("stage", ""))
    ref = ctx.inputs.get(stage)
    if ref is None:
        return f"No approved artifact for stage '{stage}'. Available: {sorted(ctx.inputs)}"
    ctx.store.verify_pinned(ref)  # rule S4: read exactly the approved version
    return ctx.store.read(ref)


def _resolve_in_project(rel: str, ctx: ToolContext) -> tuple[Path, str]:
    """Resolve `rel` and return (real path, its path relative to the root).

    The refusal and gitignore checks must also run on the resolved path, otherwise a symlink
    inside the project that points at `.env` would pass them (rule S3).
    """
    root = ctx.root.resolve()
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise PolicyViolation(f"'{rel}' is outside the project")
    real_rel = path.relative_to(root).as_posix()
    for candidate in {rel, real_rel}:
        if candidate != "." and is_refused_path(candidate):
            raise PolicyViolation(f"reading '{rel}' is not allowed")
    return path, real_rel


def _fs_read(args: dict[str, Any], ctx: ToolContext) -> str:
    rel = str(args.get("path", ""))
    path, real_rel = _resolve_in_project(rel, ctx)
    if ctx.repo and ctx.repo.is_repo():
        for candidate in {rel, real_rel}:
            if ctx.repo.is_ignored(candidate):
                raise PolicyViolation(f"'{rel}' is gitignored, so it is not readable by agents")
    if not path.is_file():
        return f"'{rel}' is not a file"
    with path.open("rb") as f:
        data = f.read(MAX_READ_BYTES)  # read only what is kept, not the whole file
    return as_untrusted(f"file:{rel}", data.decode("utf-8", errors="replace"))


def _fs_list(args: dict[str, Any], ctx: ToolContext) -> str:
    rel = str(args.get("path", ".")) or "."
    try:
        path, _ = _resolve_in_project(rel, ctx)
    except PolicyViolation:
        raise PolicyViolation(f"listing '{rel}' is not allowed") from None
    if not path.is_dir():
        return f"'{rel}' is not a directory in the project"
    names = sorted(
        p.name + ("/" if p.is_dir() else "")
        for p in path.iterdir()
        if not is_refused_path((Path(rel) / p.name).as_posix())
    )
    return "\n".join(names[:500])


def _allowed_urls(ctx: ToolContext) -> set[str]:
    urls: set[str] = set()
    for e in ctx.events.events(ctx.run_id, "search.results"):
        urls.update(e.detail.get("urls", []))
    return urls


def _web_search(args: dict[str, Any], ctx: ToolContext) -> str:
    if not ctx.search.configured:
        return "Web search is not configured for this project. Say so in your output."
    query = str(args.get("query", ""))
    max_results = max(1, min(int(args.get("max_results", 5)), MAX_SEARCH_RESULTS))
    hits = ctx.search.search(query, max_results)
    ctx.events.append(
        ctx.run_id, ctx.agent, "search.results", {"query": query, "urls": [h.url for h in hits]}
    )
    body = "\n".join(f"- {h.title}\n  {h.url}\n  {h.snippet}" for h in hits) or "No results."
    return as_untrusted(f"search:{query}", body)


def _web_fetch(args: dict[str, Any], ctx: ToolContext) -> str:
    url = str(args.get("url", ""))
    # Rule S6: fetch only URLs this run's searches returned, so injected text cannot send the agent
    # to an arbitrary address. The adapter uses GET only.
    if url not in _allowed_urls(ctx):
        raise PolicyViolation("web.fetch may only open URLs returned by this run's web.search")
    ctx.events.append(ctx.run_id, ctx.agent, "web.fetched", {"url": url})
    return as_untrusted(f"web:{url}", ctx.search.fetch(url)[:MAX_READ_BYTES])


BUILTIN_TOOLS: dict[str, Tool] = {
    t.spec.name: t
    for t in [
        Tool(
            ToolSpec(
                "artifacts.read",
                "Read the approved artifact of an earlier stage of this run.",
                _obj({"stage": {"type": "string"}}, ["stage"]),
            ),
            _artifacts_read,
        ),
        Tool(
            ToolSpec(
                "fs.read",
                "Read a text file in the project, by path relative to the project root.",
                _obj({"path": {"type": "string"}}, ["path"]),
            ),
            _fs_read,
        ),
        Tool(
            ToolSpec(
                "fs.list",
                "List a directory in the project, by path relative to the project root.",
                _obj({"path": {"type": "string"}}, []),
            ),
            _fs_list,
        ),
        Tool(
            ToolSpec(
                "web.search",
                "Search the web. Returns titles, URLs and snippets.",
                _obj({"query": {"type": "string"}, "max_results": {"type": "integer"}}, ["query"]),
            ),
            _web_search,
        ),
        Tool(
            ToolSpec(
                "web.fetch",
                "Fetch a page. Only URLs returned by web.search in this run are allowed.",
                _obj({"url": {"type": "string"}}, ["url"]),
            ),
            _web_fetch,
        ),
    ]
}


class ToolRegistry:
    """The policy-filtered view of tools for one agent."""

    def __init__(self, allowed: tuple[str, ...], tools: dict[str, Tool] | None = None) -> None:
        catalog = tools if tools is not None else BUILTIN_TOOLS
        unknown = [n for n in allowed if n not in catalog]
        if unknown:
            raise PolicyViolation(f"unknown tool(s) in agent file: {unknown}")
        self._tools = {n: catalog[n] for n in allowed}

    @property
    def specs(self) -> list[ToolSpec]:
        return [t.spec for t in self._tools.values()]

    def _run(self, name: str, args: dict[str, Any], ctx: ToolContext) -> str:
        if name not in self._tools:
            raise PolicyViolation(f"tool '{name}' is not allowed for this agent")
        return self._tools[name].run(args, ctx)

    def call(self, name: str, args: dict[str, Any], ctx: ToolContext) -> tuple[str, bool]:
        """Run a tool. Returns (output, ok). Errors go back to the model as text, not exceptions."""
        record: dict[str, Any] = {"tool": name, "args": args}
        try:
            out = self._run(name, args, ctx)
        except PolicyViolation as e:
            record.update(ok=False, error=str(e))
            ctx.events.append(ctx.run_id, ctx.agent, "policy.denied", record)
            return f"DENIED: {e}", False
        except Exception as e:  # noqa: BLE001  (a tool failure goes back to the model as text)
            record.update(ok=False, error=f"{type(e).__name__}: {e}")
            return f"ERROR: {type(e).__name__}: {e}", False
        else:
            record["ok"] = True
            return out, True
        finally:
            ctx.calls.append(record)
