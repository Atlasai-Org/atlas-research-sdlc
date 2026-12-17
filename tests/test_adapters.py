"""Driven adapters, each tested on its own (no engine, no service)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from atlas_research_sdlc.adapters.fs_artifacts import FsArtifactStore
from atlas_research_sdlc.adapters.git_repo import GitRepo
from atlas_research_sdlc.adapters.jsonl_trace import JsonlTrace
from atlas_research_sdlc.adapters.search import NoSearch
from atlas_research_sdlc.adapters.sqlite_events import SqliteEventStore
from atlas_research_sdlc.domain.budget import RAISED_EVENT, USAGE_EVENT, tokens_spent
from atlas_research_sdlc.domain.errors import (
    ConcurrentWrite,
    PolicyViolation,
    RunExists,
    RunLocked,
    SearchUnavailable,
    StaleApproval,
)
from atlas_research_sdlc.domain.models import RunRecord


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(  # noqa: S603  (test helper, fixed argv)
        ["git", *args],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.name", "T")
    _git(tmp_path, "config", "user.email", "t@x")
    (tmp_path / "a").write_text("a")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "init")
    return tmp_path


# ------------------------------------------------------------------ git (rules S1, S9)


def test_commit_on_branch_is_idempotent_and_leaves_head(repo):
    g = GitRepo(repo)
    head = g.head_commit()
    a = g.commit_files("atlasai/x", head, {"f.txt": b"1"}, "m", ("A", "a@x"), "key-1")
    b = g.commit_files("atlasai/x", head, {"f.txt": b"1"}, "m", ("A", "a@x"), "key-1")
    assert a == b
    assert len(_git(repo, "log", "atlasai/x", "--format=%H").splitlines()) == 2
    assert g.head_commit() == head and _git(repo, "branch", "--show-current") == "main"
    assert not (repo / "f.txt").exists()  # working tree untouched


def test_idempotency_key_must_match_exactly_not_as_a_prefix(repo):
    g = GitRepo(repo)
    head = g.head_commit()
    ten = g.commit_files("atlasai/x", head, {"f.txt": b"10"}, "m", ("A", "a@x"), "k-10")
    one = g.commit_files("atlasai/x", head, {"f.txt": b"1"}, "m", ("A", "a@x"), "k-1")
    assert one != ten
    assert g.find_by_key("atlasai/x", "k-1") == one
    assert g.find_by_key("atlasai/x", "k-10") == ten


def test_commit_refuses_when_branch_moved_and_keeps_the_other_commit(repo):
    g, other = GitRepo(repo), GitRepo(repo)
    head = g.head_commit()
    g.commit_files("atlasai/x", head, {"f.txt": b"0"}, "m", ("A", "a@x"), "k-0")
    real_git = g._git
    raced = []

    def git_then_race(*args, **kw):
        if args[0] == "commit-tree" and not raced:  # after our commit was built on the old tip
            raced.append(1)
            other.commit_files("atlasai/x", head, {"g.txt": b"x"}, "m", ("B", "b@x"), "k-other")
        return real_git(*args, **kw)

    g._git = git_then_race
    with pytest.raises(ConcurrentWrite):
        g.commit_files("atlasai/x", head, {"f.txt": b"1"}, "m", ("A", "a@x"), "k-1")
    assert other.find_by_key("atlasai/x", "k-other") is not None


# ------------------------------------------------------------------ artifacts (rules S4, S5)


def test_store_versions_pins_and_refuses_unsafe_paths(tmp_path):
    store = FsArtifactStore(tmp_path)
    v1 = store.write("run-0001-abcd", "brief", "scribe", "# hi")
    store.verify_pinned(v1)
    v2 = store.copy_for_edit(v1, "human:T")
    assert v2.version == 2 and v1.path != v2.path
    (tmp_path / v1.path).write_text("changed")
    with pytest.raises(StaleApproval):
        store.verify_pinned(v1)
    with pytest.raises(PolicyViolation):
        store.write("run-0001-abcd", "../x", author="scribe", content="x")


# ------------------------------------------------------------------ events (rules S2, S8)


def test_event_log_run_registry_and_lock(tmp_path):
    ev = SqliteEventStore(tmp_path / "state.db")
    ev.create_run(RunRecord("run-0001-abcd", "demo", "idea", 1, "running", "now"))
    ev.append("run-0001-abcd", "a", "model.usage", {"total_tokens": 100})
    ev.append("run-0001-abcd", "a", "model.usage", {"total_tokens": 50})
    ev.append("run-0001-abcd", "h", "budget.raised", {"tokens": 30})
    usage = ev.events("run-0001-abcd", USAGE_EVENT)
    raised = ev.events("run-0001-abcd", RAISED_EVENT)
    assert tokens_spent(usage, raised) == 120
    assert ev.next_sequence() == 2
    with ev.lock("run-0001-abcd"):
        pass
    ev.db.execute("INSERT INTO atlasai_locks VALUES (?,?,?,?)", ("run-0001-abcd", 1, "h2", "t"))
    with pytest.raises(RunLocked), ev.lock("run-0001-abcd"):
        pass


def test_nested_lock_in_one_process_stays_held_until_the_outer_block_exits(tmp_path):
    ev = SqliteEventStore(tmp_path / "state.db")
    with ev.lock("run-1"):
        with ev.lock("run-1"):
            pass
        row = ev.db.execute("SELECT 1 FROM atlasai_locks WHERE run_id='run-1'").fetchone()
        assert row is not None
    assert ev.db.execute("SELECT 1 FROM atlasai_locks WHERE run_id='run-1'").fetchone() is None


def test_no_search_fetch_raises_a_domain_error():
    with pytest.raises(SearchUnavailable):
        NoSearch().fetch("https://example.com")


# ------------------------------------------------------------------ trace (rule S3)


def test_trace_spans_nest_and_mask(tmp_path):
    leaked = "sk-SUPERSECRET-123456"
    tr = JsonlTrace(tmp_path, lambda: [leaked])
    with tr.span("r1", "outer") as attrs:
        attrs["x"] = f"key {leaked}"
        with tr.span("r1", "inner"):
            pass
    lines = [json.loads(x) for x in (tmp_path / "r1.jsonl").read_text().splitlines()]
    inner, outer = lines
    assert inner["parent_span_id"] == outer["span_id"]
    assert leaked not in json.dumps(lines) and outer["attributes"]["x"] == "key ***"


def test_a_duplicate_run_is_a_domain_error_and_the_sequence_is_read_from_the_id(tmp_path):
    ev = SqliteEventStore(tmp_path / "state.db")
    record = RunRecord("run-0007-abcd", "demo", "idea", 1, "running", "now")
    ev.create_run(record)
    assert ev.next_sequence() == 8
    with pytest.raises(RunExists):
        ev.create_run(record)
    with pytest.raises(ValueError, match="not a run id"):
        ev.create_run(RunRecord("oddly-named", "demo", "idea", 1, "running", "now"))
