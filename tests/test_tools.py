"""Tool policy: what an agent may read and fetch (rules S3 and S6). Real adapters, no mocks."""

from __future__ import annotations

import pytest

from atlas_research_sdlc.adapters.fs_artifacts import FsArtifactStore
from atlas_research_sdlc.adapters.sqlite_events import SqliteEventStore
from atlas_research_sdlc.harness.tools import MAX_READ_BYTES, ToolContext, ToolRegistry
from atlas_research_sdlc.ports import SearchHit
from atlas_research_sdlc.utils.content_guard import is_refused_path

RUN = "run-0001-abcd"


class FakeSearch:
    configured = True

    def __init__(self) -> None:
        self.max_results_seen: list[int] = []

    def search(self, query: str, max_results: int = 5) -> list[SearchHit]:
        self.max_results_seen.append(max_results)
        return [SearchHit("https://example.com/a", "A", "snippet")]

    def fetch(self, url: str) -> str:
        return f"page at {url}"


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "notes.md").write_text("hello")
    (tmp_path / ".env").write_text("API_KEY=sk-secret")
    (tmp_path / "docs" / "link.md").symlink_to(tmp_path / ".env")
    return ToolContext(
        run_id=RUN,
        stage="brief",
        agent="scribe",
        root=tmp_path,
        inputs={},
        store=FsArtifactStore(tmp_path),
        events=SqliteEventStore(tmp_path / "state.db"),
        search=FakeSearch(),
        repo=None,
    )


def call(ctx, tool, **args):
    return ToolRegistry((tool,)).call(tool, args, ctx)


def test_fs_read_returns_file_content_framed_as_untrusted(ctx):
    out, ok = call(ctx, "fs.read", path="docs/notes.md")
    assert ok and "hello" in out and '<untrusted source="file:docs/notes.md">' in out


def test_fs_read_refuses_dotenv(ctx):
    out, ok = call(ctx, "fs.read", path=".env")
    assert not ok and out.startswith("DENIED") and "sk-secret" not in out


def test_fs_read_refuses_a_symlink_that_points_at_dotenv(ctx):
    out, ok = call(ctx, "fs.read", path="docs/link.md")
    assert not ok and "sk-secret" not in out


def test_fs_read_refuses_a_path_outside_the_project(ctx):
    out, ok = call(ctx, "fs.read", path="../outside.txt")
    assert not ok and out.startswith("DENIED")


@pytest.mark.parametrize("name", [".ENV", ".Env.local", "KEY.PEM", ".Git/config", ".AtlasAI/x"])
def test_refused_paths_match_case_insensitively(name):
    assert is_refused_path(name)


@pytest.mark.parametrize(
    "name", [".env ", ".env.", ".env::$DATA", ".git./config", ".git /config", "KEY.pem:stream"]
)
def test_refused_paths_match_windows_name_folding(name):
    assert is_refused_path(name)


def test_ordinary_names_are_not_refused():
    assert not is_refused_path("src/app.py")
    assert not is_refused_path("notes/readme.md")


def test_fs_read_keeps_only_the_first_bytes_of_a_large_file(ctx):
    (ctx.root / "big.txt").write_text("Z" * (MAX_READ_BYTES * 2))
    out, ok = call(ctx, "fs.read", path="big.txt")
    assert ok and out.count("Z") == MAX_READ_BYTES


def test_fs_list_hides_refused_entries(ctx):
    out, ok = call(ctx, "fs.list", path=".")
    assert ok and "docs/" in out and ".env" not in out


def test_tool_not_in_the_agents_list_is_denied_and_logged(ctx):
    out, ok = ToolRegistry(("fs.list",)).call("fs.read", {"path": "docs/notes.md"}, ctx)
    assert not ok and out.startswith("DENIED")
    assert [e.kind for e in ctx.events.events(RUN)] == ["policy.denied"]


def test_web_fetch_refuses_a_url_the_search_did_not_return(ctx):
    out, ok = call(ctx, "web.fetch", url="https://evil.example/x")
    assert not ok and out.startswith("DENIED")


def test_web_fetch_allows_a_url_from_this_runs_search(ctx):
    call(ctx, "web.search", query="q")
    out, ok = call(ctx, "web.fetch", url="https://example.com/a")
    assert ok and "page at https://example.com/a" in out


@pytest.mark.parametrize(("asked", "used"), [(1000, 10), (0, 1), (3, 3)])
def test_web_search_clamps_max_results(ctx, asked, used):
    call(ctx, "web.search", query="q", max_results=asked)
    assert ctx.search.max_results_seen == [used]
