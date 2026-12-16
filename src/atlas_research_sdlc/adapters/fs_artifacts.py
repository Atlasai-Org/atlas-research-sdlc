"""ArtifactStorePort on the file system: .atlasai/artifacts/<run>/<stage>/v<N>.md.

Every version is kept (a rejected v1 stays next to its revision v2), and each is pinned by sha256.
"""

from __future__ import annotations

import re
from pathlib import Path

from atlas_research_sdlc.domain.errors import PolicyViolation, StaleApproval
from atlas_research_sdlc.domain.models import ArtifactRef, sha256_bytes

_SAFE = re.compile(r"^[A-Za-z0-9._-]+$")


class FsArtifactStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.base = root / ".atlasai" / "artifacts"

    def _dir(self, run_id: str, stage: str) -> Path:
        if not (_SAFE.match(run_id) and _SAFE.match(stage)):
            raise PolicyViolation(f"unsafe artifact path: {run_id}/{stage}")
        return self.base / run_id / stage

    def _next_version(self, d: Path) -> int:
        nums = [int(p.stem[1:]) for p in d.glob("v*.md") if p.stem[1:].isdigit()]
        return max(nums, default=0) + 1

    def _ref(self, path: Path, stage: str, version: int, author: str) -> ArtifactRef:
        return ArtifactRef(
            stage=stage,
            path=path.relative_to(self.root).as_posix(),
            sha256=sha256_bytes(path.read_bytes()),
            version=version,
            author=author,
        )

    def write(self, run_id: str, stage: str, writer: str, owner: str, content: str) -> ArtifactRef:
        # Rule S5: an agent writes only into the folder of the stage it owns. The path is built
        # here, in code, from the run and stage; the model never chooses it.
        if writer != owner:
            raise PolicyViolation(f"agent '{writer}' may not write artifacts of stage '{stage}'")
        d = self._dir(run_id, stage)
        d.mkdir(parents=True, exist_ok=True)
        version = self._next_version(d)
        front = (
            f"---\nrun: {run_id}\nstage: {stage}\nversion: {version}\n"
            f"author: {writer}\nstatus: draft\n---\n\n"
        )
        path = d / f"v{version}.md"
        path.write_text(front + content.strip() + "\n", encoding="utf-8")
        return self._ref(path, stage, version, writer)

    def read(self, ref: ArtifactRef) -> str:
        return (self.root / ref.path).read_text(encoding="utf-8")

    def abspath(self, ref: ArtifactRef) -> str:
        return str(self.root / ref.path)

    def verify_pinned(self, ref: ArtifactRef) -> None:
        path = self.root / ref.path
        if not path.exists():
            raise StaleApproval(f"{ref.path} is missing")
        actual = sha256_bytes(path.read_bytes())
        if actual != ref.sha256:
            raise StaleApproval(
                f"{ref.path} changed after it was approved or shown "
                f"(expected sha256 {ref.sha256[:12]}, found {actual[:12]})"
            )

    def copy_for_edit(self, ref: ArtifactRef, author: str) -> ArtifactRef:
        src = self.root / ref.path
        d = src.parent
        version = self._next_version(d)
        text = src.read_text(encoding="utf-8")
        text = re.sub(r"(?m)^version: \d+$", f"version: {version}", text, count=1)
        text = re.sub(r"(?m)^author: .*$", f"author: {author}", text, count=1)
        dst = d / f"v{version}.md"
        dst.write_text(text, encoding="utf-8")
        return self._ref(dst, ref.stage, version, author)

    def rehash(self, ref: ArtifactRef) -> ArtifactRef:
        return self._ref(self.root / ref.path, ref.stage, ref.version, ref.author)
