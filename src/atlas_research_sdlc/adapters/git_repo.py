"""RepositoryPort on the git CLI.

Commits are written with git plumbing (hash-object, a temporary index, commit-tree, update-ref), so
ATLAS commits on its own branch `atlasai/run-<id>` without ever checking it out: your working tree,
index and current branch are never touched (rule S9). There is deliberately no merge or push here.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

from atlas_research_sdlc.domain.errors import AtlasError, ConcurrentWrite


class GitRepo:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _git(
        self,
        *args: str,
        env: dict[str, str] | None = None,
        input: bytes | None = None,
        check: bool = True,
    ) -> str:
        full_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})}
        # Hooks are disabled for every ATLAS commit: a repo's hooks are code we did not approve.
        cmd = ["git", "-c", "core.hooksPath=/dev/null", *args]
        p = subprocess.run(  # noqa: S603  (fixed argv, no shell; values are passed as arguments)
            cmd, cwd=self.root, env=full_env, input=input, capture_output=True, check=False
        )
        if check and p.returncode != 0:
            raise AtlasError(f"git {' '.join(args)} failed: {p.stderr.decode().strip()}")
        return p.stdout.decode().strip()

    def is_repo(self) -> bool:
        try:
            return self._git("rev-parse", "--is-inside-work-tree", check=False) == "true"
        except FileNotFoundError:
            return False

    def head_commit(self) -> str | None:
        out = self._git("rev-parse", "--verify", "-q", "HEAD", check=False)
        return out or None

    def user_name(self) -> str:
        return self._git("config", "user.name", check=False) or os.environ.get("USER", "human")

    def _user_email(self) -> str:
        return self._git("config", "user.email", check=False) or "human@localhost"

    def human_author(self) -> tuple[str, str]:
        return self.user_name(), self._user_email()

    def is_ignored(self, path: str) -> bool:
        p = subprocess.run(  # noqa: S603  (fixed argv, no shell)
            ["git", "check-ignore", "-q", "--", path],  # noqa: S607  (git is looked up on PATH)
            cwd=self.root,
            capture_output=True,
            check=False,
        )
        return p.returncode == 0

    def _branch_tip(self, branch: str) -> str | None:
        return self._git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False) or None

    def find_by_key(self, branch: str, idempotency_key: str) -> str | None:
        """The commit on `branch` whose Atlasai-Idempotency-Key trailer equals the key exactly.

        Matching is exact on purpose: a text search would let key `k-1` match a commit made for
        `k-10` and silently skip the write.
        """
        if not self._branch_tip(branch):
            return None
        out = self._git(
            "log",
            f"refs/heads/{branch}",
            "--format=%x1e%H%x00%(trailers:key=Atlasai-Idempotency-Key,valueonly,unfold)",
        )
        for record in out.split("\x1e"):
            sha, _, key = record.partition("\x00")
            if sha and key.strip() == idempotency_key:
                return sha.strip()
        return None

    def commit_files(
        self,
        branch: str,
        base: str | None,
        files: dict[str, bytes],
        message: str,
        author: tuple[str, str],
        idempotency_key: str,
    ) -> str:
        # Rule S1: a resume or retry must never duplicate a side effect. The key is in the message.
        existing = self.find_by_key(branch, idempotency_key)
        if existing:
            return existing
        tip = self._branch_tip(
            branch
        )  # read once: used as the parent AND as the expected old value
        parent = tip or base
        with tempfile.TemporaryDirectory() as tmp:
            env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
            if parent:
                self._git("read-tree", parent, env=env)
            for rel, data in files.items():
                blob = self._git("hash-object", "-w", "--stdin", input=data)
                self._git("update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}", env=env)
            tree = self._git("write-tree", env=env)
        name, email = author
        cenv = {
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email,
        }
        full = f"{message}\n\nAtlasai-Idempotency-Key: {idempotency_key}\n"
        args = ["commit-tree", tree, "-F", "-"]
        if parent:
            args[2:2] = ["-p", parent]
        sha = self._git(*args, env=cenv, input=full.encode())
        # Compare-and-swap against the tip we built on: if another process moved the branch since,
        # git refuses and we fail instead of dropping their commit. An empty old value means
        # "the branch must not exist yet".
        try:
            self._git("update-ref", f"refs/heads/{branch}", sha, tip or "")
        except AtlasError as e:
            raise ConcurrentWrite(f"{branch} changed while committing; retry the step") from e
        return sha

    def log(self, branch: str) -> Iterator[str]:
        if not self._branch_tip(branch):
            return iter(())
        out = self._git("log", f"refs/heads/{branch}", "--format=%H%x00%an%x00%B%x1e")
        return iter(r.strip() for r in out.split("\x1e") if r.strip())
