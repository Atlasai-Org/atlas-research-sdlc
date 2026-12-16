"""RepoPort on the git CLI.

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

from atlas_research_sdlc.domain.errors import AtlasError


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
        p = subprocess.run(cmd, cwd=self.root, env=full_env, input=input, capture_output=True)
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
        p = subprocess.run(
            ["git", "check-ignore", "-q", "--", path], cwd=self.root, capture_output=True
        )
        return p.returncode == 0

    def _branch_tip(self, branch: str) -> str | None:
        return self._git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False) or None

    def find_by_key(self, branch: str, idempotency_key: str) -> str | None:
        if not self._branch_tip(branch):
            return None
        out = self._git(
            "log",
            f"refs/heads/{branch}",
            "--format=%H",
            "--fixed-strings",
            f"--grep=Atlasai-Idempotency-Key: {idempotency_key}",
        )
        return out.splitlines()[0] if out else None

    def commit_files(
        self,
        branch: str,
        base: str | None,
        files: dict[str, bytes],
        message: str,
        author: tuple[str, str],
        idempotency_key: str,
    ) -> str | None:
        # Rule S1: a resume or retry must never duplicate a side effect. The key is in the message.
        existing = self.find_by_key(branch, idempotency_key)
        if existing:
            return existing
        parent = self._branch_tip(branch) or base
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
        old = self._branch_tip(branch) or ""
        # Compare-and-swap: fails rather than overwrites if someone else moved the branch.
        self._git("update-ref", f"refs/heads/{branch}", sha, old)
        return sha

    def log(self, branch: str) -> Iterator[str]:
        if not self._branch_tip(branch):
            return iter(())
        out = self._git("log", f"refs/heads/{branch}", "--format=%H%x00%an%x00%B%x1e")
        return iter(r.strip() for r in out.split("\x1e") if r.strip())
