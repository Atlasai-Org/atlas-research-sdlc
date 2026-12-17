"""One SQLite file (.atlasai/state.db, next to LangGraph's checkpoint tables) behind four ports.

It implements RunRegistryPort, EventLogPort, SnapshotStorePort and RunLockPort. They share
storage and lifecycle, so one class serves all four; callers still depend only on the port they
need. The token-spend rule is not here: it lives in `domain.budget`.
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from atlas_research_sdlc.domain.errors import RunExists, RunLocked, RunNotFound
from atlas_research_sdlc.domain.models import Event, RunRecord, run_sequence

_SCHEMA = """
CREATE TABLE IF NOT EXISTS atlasai_runs (
    run_id TEXT PRIMARY KEY, seq INTEGER NOT NULL, playbook TEXT NOT NULL, idea TEXT NOT NULL,
    schema_version INTEGER NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
    base_commit TEXT
);
CREATE TABLE IF NOT EXISTS atlasai_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, run_id TEXT NOT NULL,
    actor TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS atlasai_events_run ON atlasai_events(run_id, kind);
CREATE TABLE IF NOT EXISTS atlasai_snapshots (
    run_id TEXT NOT NULL, path TEXT NOT NULL, content TEXT NOT NULL, PRIMARY KEY (run_id, path)
);
CREATE TABLE IF NOT EXISTS atlasai_locks (
    run_id TEXT PRIMARY KEY, pid INTEGER NOT NULL, host TEXT NOT NULL, acquired_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class SqliteEventStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript(_SCHEMA)
        self._held: dict[str, int] = {}  # run_id -> nesting depth, for locks held by this process

    # ------------------------------------------------------------ runs
    def next_sequence(self) -> int:
        row = self.db.execute("SELECT COALESCE(MAX(seq), 0) FROM atlasai_runs").fetchone()
        return int(row[0]) + 1

    def create_run(self, record: RunRecord) -> None:
        try:
            self.db.execute(
                "INSERT INTO atlasai_runs VALUES (?,?,?,?,?,?,?,?)",
                (
                    record.run_id,
                    run_sequence(record.run_id),
                    record.playbook,
                    record.idea,
                    record.schema_version,
                    record.status,
                    record.created_at,
                    record.base_commit,
                ),
            )
        except sqlite3.IntegrityError as e:
            if e.sqlite_errorname != "SQLITE_CONSTRAINT_PRIMARYKEY":
                raise  # some other constraint: not a duplicate run
            raise RunExists(f"run '{record.run_id}' already exists") from e

    def _record(self, row: tuple[Any, ...]) -> RunRecord:
        return RunRecord(
            run_id=row[0],
            playbook=row[2],
            idea=row[3],
            schema_version=row[4],
            status=row[5],
            created_at=row[6],
            base_commit=row[7],
        )

    def get_run(self, run_id: str) -> RunRecord:
        row = self.db.execute("SELECT * FROM atlasai_runs WHERE run_id=?", (run_id,)).fetchone()
        if not row:
            raise RunNotFound(f"no run '{run_id}' in this project")
        return self._record(row)

    def list_runs(self) -> list[RunRecord]:
        rows = self.db.execute("SELECT * FROM atlasai_runs ORDER BY seq").fetchall()
        return [self._record(r) for r in rows]

    def set_status(self, run_id: str, status: str) -> None:
        self.db.execute("UPDATE atlasai_runs SET status=? WHERE run_id=?", (status, run_id))

    # ------------------------------------------------------------ events
    def append(
        self, run_id: str, actor: str, kind: str, detail: dict[str, Any] | None = None
    ) -> int:
        cur = self.db.execute(
            "INSERT INTO atlasai_events (ts, run_id, actor, kind, detail) VALUES (?,?,?,?,?)",
            (_now(), run_id, actor, kind, json.dumps(detail or {}, default=str)),
        )
        return int(cur.lastrowid or 0)

    def events(self, run_id: str, kind: str | None = None) -> list[Event]:
        q = "SELECT id, ts, run_id, actor, kind, detail FROM atlasai_events WHERE run_id=?"
        args: list[Any] = [run_id]
        if kind:
            q += " AND kind=?"
            args.append(kind)
        rows = self.db.execute(q + " ORDER BY id", args).fetchall()
        return [Event(r[0], r[1], r[2], r[3], r[4], json.loads(r[5])) for r in rows]

    # ------------------------------------------------------------ snapshots
    def save_snapshot(self, run_id: str, files: dict[str, str]) -> None:
        self.db.executemany(
            "INSERT INTO atlasai_snapshots VALUES (?,?,?)",
            [(run_id, p, c) for p, c in sorted(files.items())],
        )

    def load_snapshot(self, run_id: str) -> dict[str, str]:
        rows = self.db.execute(
            "SELECT path, content FROM atlasai_snapshots WHERE run_id=?", (run_id,)
        ).fetchall()
        return {p: c for p, c in rows}

    # ------------------------------------------------------------ locks
    def _claim(self, run_id: str, host: str, pid: int) -> None:
        """Take the lock row, or raise RunLocked if a live process on another host/pid has it."""
        row = self.db.execute(
            "SELECT pid, host FROM atlasai_locks WHERE run_id=?", (run_id,)
        ).fetchone()
        if row:
            held_pid, held_host = row
            if held_host != host or (held_pid != pid and _pid_alive(held_pid)):
                raise RunLocked(
                    f"{run_id} is in use by process {held_pid} on {held_host}. "
                    "Wait for it to finish, or delete the lock if that process is gone."
                )
        self.db.execute(
            "INSERT OR REPLACE INTO atlasai_locks VALUES (?,?,?,?)", (run_id, pid, host, _now())
        )

    @contextmanager
    def lock(self, run_id: str) -> Iterator[None]:
        # Re-entrant inside one process: a nested `with lock(run)` only counts up, and the row is
        # deleted when the outermost block exits, so the inner exit cannot free the outer lock.
        if self._held.get(run_id, 0) > 0:
            self._held[run_id] += 1
            try:
                yield
            finally:
                self._held[run_id] -= 1
            return
        host, pid = socket.gethostname(), os.getpid()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self._claim(run_id, host, pid)
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self._held[run_id] = 1
        try:
            yield
        finally:
            del self._held[run_id]
            self.db.execute("DELETE FROM atlasai_locks WHERE run_id=? AND pid=?", (run_id, pid))

    def close(self) -> None:
        self.db.close()
