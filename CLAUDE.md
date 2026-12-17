# CLAUDE.md

Guidance for Claude (and any AI coding agent) working in this repository.

## Branches

There are four long-lived branches. Code moves up the chain only through pull requests.

| Branch | Purpose | Gets changes from |
|---|---|---|
| `develop` | Integration branch. Every work PR targets this branch. | `feat/*` and `fix/*` PRs |
| `uat` | Testing sandbox. | PR from `develop` |
| `stg` | Final testing before production. | PR from `uat` |
| `main` | Production. | PR from `stg` |

Flow: `feat/*` or `fix/*` → `develop` → `uat` → `stg` → `main`.

Rules:
- Never commit or push directly to `develop`, `uat`, `stg` or `main`. Open a PR.
- Open every work PR against `develop`, never against `uat`, `stg` or `main`.
- Promotion PRs (`develop` → `uat`, `uat` → `stg`, `stg` → `main`) are opened only when a human asks.
- A human merges. Agents never merge a PR or approve their own.

## Branch names for work

| Kind of work | Pattern | Example |
|---|---|---|
| Feature | `feat/<short-name>` | `feat/v0.0.1-alpha-core` |
| Bug fix | `fix/<ticket-id>-<short-name>` | `fix/42-resume-loses-feedback` |

Use lowercase words joined by hyphens. Start a new branch from the latest `develop`.
Use the tracker's ticket number (GitHub Issue number for now) as `<ticket-id>`.

## Pull request size

- Break work into pull requests as meaningfully as you can, so each one is easy to review.
- Keep a PR under about 1,000 changed lines. Lock files (`uv.lock`) and documents copied in
  unchanged (such as an exported design doc) do not count toward the limit.
- Go over the limit only when the change is one feature that cannot be split, and say why in
  the PR description.
- Split by layer or concern, for example: boilerplate, CI/CD, config, core, features, tests.
- When PRs depend on each other, stack them: each PR targets the branch of the one before it,
  and its description says the merge order. After a PR merges, retarget the next one to
  `develop`.
- Every PR in a stack must pass lint and tests on its own.

## Commits

- Write the subject in the imperative, prefixed by its kind: `feat: ...`, `fix: ...`, `docs: ...`,
  `test: ...`, `refactor: ...`, `ci: ...`, `chore: ...`.
- Keep one logical change per commit where practical.

## Project basics

- Python 3.11+, managed with `uv`. Package `atlas-research-sdlc`, import `atlas_research_sdlc`,
  command `atlasai`. Use "atlasai" (not "atlas") for files, CLI and config names.
- Before opening a PR, run:
  `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports && uv run pytest`.
- `lint-imports` enforces the hexagonal layers (see `[tool.importlinter]` in `pyproject.toml`).
- Code review follows [`REVIEW.md`](REVIEW.md): the rubric and severity scale that the Claude
  review workflow uses. Write code that would pass it.
- Code follows hexagonal architecture: `domain/` has no I/O, `ports/` holds the interfaces,
  `adapters/` implement them, and `app/wiring.py` is the only place the two meet.
- The design lives in `knowledge-base/`. A change to a knowledge-base document bumps its
  `version` in the front matter and adds a line to `knowledge-base/CHANGELOG.md`.
