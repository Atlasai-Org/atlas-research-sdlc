"""atlasai.yaml: the per-project config. Loaded once, then snapshotted into each run (rule S5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError

from atlas_research_sdlc.domain.errors import ConfigError

CONFIG_FILE = "atlasai.yaml"
STATE_DIR = ".atlasai"


class ProjectCfg(BaseModel):
    name: str = "my-project"


class BudgetCfg(BaseModel):
    # Hard cap on input + output tokens for a whole run, retries and compression included (rule S2).
    per_run_tokens: int = Field(default=400_000, gt=0)


class LimitsCfg(BaseModel):
    max_steps: int = Field(default=12, gt=0)  # model calls per attempt
    max_messages: int = Field(default=24, ge=6)  # above this, the middle is summarised
    keep_recent: int = Field(default=8, ge=2)  # messages kept verbatim after compression
    max_attempts: int = Field(default=3, ge=1, le=10)  # verifier retries before the failure gate
    request_timeout_s: float = Field(default=120, gt=0)  # HTTP timeout per model call
    turn_timeout_s: float = Field(default=900, gt=0)  # wall-clock limit per agent attempt


class SearchCfg(BaseModel):
    provider: str = "none"  # "tavily" from day 2
    api_key_env: str = "TAVILY_API_KEY"


class AtlasConfig(BaseModel):
    project: ProjectCfg = ProjectCfg()
    models: dict[str, str] = Field(
        default_factory=lambda: {
            "reasoning": "anthropic:claude-opus-5-5",
            "coding": "anthropic:claude-sonnet-5-5",
            "fast": "anthropic:claude-haiku-5-5",
            "second_opinion": "openai:gpt-5",
        }
    )
    budget: BudgetCfg = BudgetCfg()
    limits: LimitsCfg = LimitsCfg()
    search: SearchCfg = SearchCfg()
    # Environment variables whose values must never reach a trace or a prompt (rule S3).
    secret_env: list[str] = Field(
        default_factory=lambda: [
            "ANTHROPIC_API_KEY",
            "OPENAI_API_KEY",
            "GOOGLE_API_KEY",
            "GEMINI_API_KEY",
            "TAVILY_API_KEY",
            "GITHUB_TOKEN",
        ]
    )


DEFAULT_CONFIG_YAML = """\
# ATLAS-AI project config. Agents ask for a tier; you choose the model for each tier.
# Any Pydantic AI model string works: anthropic:..., openai:..., google-gla:..., ollama:...
project:
  name: {name}

models:
  reasoning: anthropic:claude-opus-5-5
  coding: anthropic:claude-sonnet-5-5
  fast: anthropic:claude-haiku-5-5
  second_opinion: openai:gpt-5

budget:
  per_run_tokens: 400000   # hard cap per run, kept across resumes

limits:
  max_steps: 12            # model calls per agent attempt
  max_messages: 24         # compress the conversation above this
  max_attempts: 3          # verifier retries before the failure gate
  request_timeout_s: 120
  turn_timeout_s: 900

search:
  provider: none           # tavily (day 2)
"""


def parse_config(text: str) -> AtlasConfig:
    try:
        data: Any = yaml.safe_load(text) or {}
        return AtlasConfig.model_validate(data)
    except (yaml.YAMLError, ValidationError) as e:
        raise ConfigError(f"{CONFIG_FILE} is invalid: {e}") from e


def load_config(root: Path) -> tuple[AtlasConfig, str]:
    """Return the parsed config and its raw text (the text is what gets snapshotted)."""
    path = root / CONFIG_FILE
    if not path.exists():
        raise ConfigError(f"No {CONFIG_FILE} in {root}. Run `atlasai init` first.")
    text = path.read_text(encoding="utf-8")
    return parse_config(text), text
