"""Context compression, the wall-clock limit and setup errors, through `AgentHarness.run`."""

from __future__ import annotations

import itertools

import pytest

from atlas_research_sdlc.adapters.fs_artifacts import FsArtifactStore
from atlas_research_sdlc.adapters.jsonl_trace import JsonlTrace
from atlas_research_sdlc.adapters.search import NoSearch
from atlas_research_sdlc.adapters.sqlite_events import SqliteEventStore
from atlas_research_sdlc.config import LimitsCfg
from atlas_research_sdlc.domain.errors import ConfigError, ModelCallFailed, ModelUnavailable
from atlas_research_sdlc.domain.models import ModelReply, ToolCall
from atlas_research_sdlc.harness.budget import RunBudget
from atlas_research_sdlc.harness.harness import AgentHarness, HarnessTask
from atlas_research_sdlc.harness.tools import ToolContext, ToolRegistry
from atlas_research_sdlc.utils.agent_playbook_parser import parse_agent

RUN = "run-0001-abcd"
AGENT = parse_agent("---\nname: a\ntier: reasoning\ntools: [fs.list]\n---\nPrompt body\n", "a.md")
TASK = HarnessTask(idea="idea", stage="brief", inputs=[])


class ScriptedModel:
    """Replays a list of turns: an int means that many parallel fs.list calls, a str is the answer.

    Records every request so tests can see which tier was used and how long the history was.
    """

    def __init__(self, turns: list[int | str]) -> None:
        self.turns = iter(turns)
        self.requests: list[tuple[str, int]] = []  # (tier, number of messages)
        self.ids = itertools.count()

    def complete(self, tier, messages, tools=(), *, timeout_s=None):
        self.requests.append((tier, len(messages)))
        if tier == "fast":
            return ModelReply("SUMMARY", (), 10, 5, "fake")
        turn = next(self.turns)
        if isinstance(turn, str):
            return ModelReply(turn, (), 10, 5, "fake")
        calls = tuple(ToolCall(f"c{next(self.ids)}", "fs.list", {"path": "."}) for _ in range(turn))
        return ModelReply("", calls, 10, 5, "fake")

    def model_name(self, tier):
        return "fake"

    def tiers(self) -> list[str]:
        return [t for t, _ in self.requests]


@pytest.fixture
def parts(tmp_path):
    events = SqliteEventStore(tmp_path / "state.db")
    ctx = ToolContext(
        run_id=RUN,
        stage="brief",
        agent="a",
        root=tmp_path,
        inputs={},
        store=FsArtifactStore(tmp_path),
        events=events,
        search=NoSearch(),
        repo=None,
    )
    trace = JsonlTrace(tmp_path / "traces", list)
    budget = RunBudget(events, RUN, 1_000_000)
    return ctx, trace, budget


def harness(parts, model, **kw):
    ctx, trace, budget = parts
    return AgentHarness(model, trace, budget, LimitsCfg(), **kw), ctx


def test_a_turn_with_many_parallel_tool_calls_still_triggers_compression(parts):
    model = ScriptedModel([9, 9, 9, 9, 9, "# done"])
    h, ctx = harness(parts, model)
    result = h.run(AGENT, TASK, ToolRegistry(AGENT.tools), ctx)
    assert result.ok and result.content == "# done"
    assert "fast" in model.tiers()
    assert max(n for tier, n in model.requests if tier != "fast") <= LimitsCfg().max_messages


def test_a_long_tail_does_not_make_every_step_summarise_the_old_summary(parts):
    model = ScriptedModel([3, 30, 1, 1, "# done"])
    h, ctx = harness(parts, model)
    result = h.run(AGENT, TASK, ToolRegistry(AGENT.tools), ctx)
    assert result.ok
    assert model.tiers().count("fast") == 1


def test_wall_clock_limit_fails_the_attempt_with_a_clear_reason(parts):
    model = ScriptedModel([1] * 50)
    ticks = itertools.count(step=1_000.0)  # every look at the clock is 1,000s later
    h, ctx = harness(parts, model, clock=lambda: next(ticks))
    result = h.run(AGENT, TASK, ToolRegistry(AGENT.tools), ctx)
    assert not result.ok and "wall-clock limit" in result.reason
    assert result.attempts == LimitsCfg().max_attempts


def test_a_config_error_from_the_model_is_raised_once_not_retried(parts):
    class BrokenModel:
        calls = 0

        def complete(self, tier, messages, tools=(), *, timeout_s=None):
            BrokenModel.calls += 1
            raise ConfigError("no API key")

        def model_name(self, tier):
            return "broken"

    h, ctx = harness(parts, BrokenModel())
    with pytest.raises(ConfigError):
        h.run(AGENT, TASK, ToolRegistry(AGENT.tools), ctx)
    assert BrokenModel.calls == 1


def test_an_unavailable_provider_is_raised_once_not_retried_at_once(parts):
    class BusyModel:
        calls = 0

        def complete(self, tier, messages, tools=(), *, timeout_s=None):
            BusyModel.calls += 1
            raise ModelUnavailable("rate limited")

        def model_name(self, tier):
            return "busy"

    h, ctx = harness(parts, BusyModel())
    with pytest.raises(ModelUnavailable):
        h.run(AGENT, TASK, ToolRegistry(AGENT.tools), ctx)
    assert BusyModel.calls == 1


def test_a_failed_model_request_is_a_failed_attempt_and_a_bug_is_not_swallowed(parts):
    class FlakyModel:
        def __init__(self, error):
            self.error, self.calls = error, 0

        def complete(self, tier, messages, tools=(), *, timeout_s=None):
            self.calls += 1
            raise self.error

        def model_name(self, tier):
            return "flaky"

    network = FlakyModel(ModelCallFailed("TimeoutError: slow"))
    h, ctx = harness(parts, network)
    result = h.run(AGENT, TASK, ToolRegistry(AGENT.tools), ctx)
    assert not result.ok and "model call failed" in result.reason
    assert network.calls == LimitsCfg().max_attempts  # retried, then an honest failure

    bug = FlakyModel(KeyError("a bug in our own code"))
    h, ctx = harness(parts, bug)
    with pytest.raises(KeyError):
        h.run(AGENT, TASK, ToolRegistry(AGENT.tools), ctx)
    assert bug.calls == 1  # not retried and not hidden as "model call failed"
