"""Driven adapters, each tested on its own (no engine, no service)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from atlas_research_sdlc.adapters.fs_artifacts import FsArtifactStore
from atlas_research_sdlc.adapters.git_repo import GitRepo
from atlas_research_sdlc.adapters.jsonl_trace import JsonlTrace
from atlas_research_sdlc.adapters.sqlite_events import SqliteEventStore
from atlas_research_sdlc.domain.errors import (
    PolicyViolation,
    RunLocked,
    StaleApproval,
)
from atlas_research_sdlc.ports import RunRecord


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)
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


# ------------------------------------------------------------------ artifacts (rules S4, S5)


def test_store_versions_pins_and_policy(tmp_path):
    store = FsArtifactStore(tmp_path)
    v1 = store.write("run-0001-abcd", "brief", "scribe", "scribe", "# hi")
    store.verify_pinned(v1)
    v2 = store.copy_for_edit(v1, "human:T")
    assert v2.version == 2 and v1.path != v2.path
    (tmp_path / v1.path).write_text("changed")
    with pytest.raises(StaleApproval):
        store.verify_pinned(v1)
    with pytest.raises(PolicyViolation):
        store.write("run-0001-abcd", "brief", writer="planner", owner="scribe", content="x")
    with pytest.raises(PolicyViolation):
        store.write("run-0001-abcd", "../x", writer="scribe", owner="scribe", content="x")


# ------------------------------------------------------------------ events (rules S2, S8)


def test_events_tokens_and_lock(tmp_path):
    ev = SqliteEventStore(tmp_path / "state.db")
    ev.create_run(RunRecord("run-0001-abcd", "demo", "idea", 1, "running", "now"))
    ev.append("run-0001-abcd", "a", "model.usage", {"total_tokens": 100})
    ev.append("run-0001-abcd", "a", "model.usage", {"total_tokens": 50})
    ev.append("run-0001-abcd", "h", "budget.raised", {"tokens": 30})
    assert ev.tokens_used("run-0001-abcd") == 120
    assert ev.next_sequence() == 2
    with ev.lock("run-0001-abcd"):
        pass
    ev.db.execute("INSERT INTO atlasai_locks VALUES (?,?,?,?)", ("run-0001-abcd", 1, "h2", "t"))
    with pytest.raises(RunLocked), ev.lock("run-0001-abcd"):
        pass


# ------------------------------------------------------------------ trace (rule S3)


def test_trace_spans_nest_and_mask(tmp_path):
    secret = "sk-SUPERSECRET-123456"
    tr = JsonlTrace(tmp_path, lambda: [secret])
    with tr.span("r1", "outer") as attrs:
        attrs["x"] = f"key {secret}"
        with tr.span("r1", "inner"):
            pass
    lines = [json.loads(x) for x in (tmp_path / "r1.jsonl").read_text().splitlines()]
    inner, outer = lines
    assert inner["parent_span_id"] == outer["span_id"]
    assert secret not in json.dumps(lines) and outer["attributes"]["x"] == "key ***"
