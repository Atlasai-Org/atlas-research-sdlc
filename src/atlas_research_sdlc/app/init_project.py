"""`atlasai init`: creates atlasai.yaml, CONTEXT.md, .atlasai/ and .gitignore rules (rule S3)."""

from __future__ import annotations

from pathlib import Path

from atlas_research_sdlc.config import CONFIG_FILE, DEFAULT_CONFIG_YAML, STATE_DIR

GITIGNORE_BLOCK = """\
# ATLAS-AI: commit only approved-run artifacts; traces and state.db stay local (rule S3)
.atlasai/*
!.atlasai/artifacts/
"""

CONTEXT_TEMPLATE = """\
# Project context

Facts every ATLAS agent reads. Keep it short and true. Note: this file and any repo content an agent
reads are sent to the model provider you configure in atlasai.yaml.

## What this project is

## Users

## Constraints (stack, budget, compliance)
"""


def init_project(root: Path, name: str | None = None) -> list[str]:
    created: list[str] = []
    root.mkdir(parents=True, exist_ok=True)
    cfg = root / CONFIG_FILE
    if not cfg.exists():
        cfg.write_text(
            DEFAULT_CONFIG_YAML.format(name=name or root.resolve().name), encoding="utf-8"
        )
        created.append(CONFIG_FILE)
    ctx = root / "CONTEXT.md"
    if not ctx.exists():
        ctx.write_text(CONTEXT_TEMPLATE, encoding="utf-8")
        created.append("CONTEXT.md")
    for sub in ("artifacts", "traces"):
        d = root / STATE_DIR / sub
        if not d.exists():
            d.mkdir(parents=True)
            created.append(f"{STATE_DIR}/{sub}/")
    keep = root / STATE_DIR / "artifacts" / ".gitkeep"
    keep.touch()
    gi = root / ".gitignore"
    existing = gi.read_text(encoding="utf-8") if gi.exists() else ""
    if "!.atlasai/artifacts/" not in existing:
        sep = "" if not existing or existing.endswith("\n") else "\n"
        gi.write_text(
            existing + sep + ("\n" if existing else "") + GITIGNORE_BLOCK, encoding="utf-8"
        )
        created.append(".gitignore (ATLAS rules)")
    return created
