"""Context compression and the wall-clock limit, with fakes for the model and the clock."""

from __future__ import annotations

import pytest

from atlas_research_sdlc.adapters.sqlite_events import SqliteEventStore
from atlas_research_sdlc.config import LimitsCfg
from atlas_research_sdlc.domain.models import Message, ModelReply, ToolCall
from atlas_research_sdlc.harness.budget import RunBudget
from atlas_research_sdlc.harness.harness import AgentHarness, HarnessTask, _AttemptFailed
from atlas_research_sdlc.harness.tools import ToolRegistry
from atlas_research_sdlc.utils.agent_playbook_parser import parse_agent


class SummaryModel:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, tier, messages, tools=(), *, timeout_s=None):
        self.calls += 1
        return ModelReply("SUMMARY", (), 10, 5, "fake")

    def model_name(self, tier):
        return "fake"


class NullTrace:
    def span(self, *a, **k):
        raise NotImplementedError

    def event(self, *a, **k):
        pass


@pytest.fixture
def harness(tmp_path):
    events = SqliteEventStore(tmp_path / "state.db")
    budget = RunBudget(events, "run-0001-abcd", 1_000_000)
    return AgentHarness(SummaryModel(), NullTrace(), budget, LimitsCfg())


def turn_with_parallel_calls(n_calls: int, turn: int) -> list[Message]:
    calls = tuple(ToolCall(f"t{turn}-{i}", "web.search", {"query": "q"}) for i in range(n_calls))
    results = [Message("tool", "r", tool_call_id=c.id, tool_name=c.name) for c in calls]
    return [Message("assistant", "", tool_calls=calls), *results]


def test_short_conversations_are_left_alone(harness):
    messages = [Message("system", "s"), Message("user", "u")]
    assert harness._compress("r", _agent(), messages) is messages


def test_a_turn_with_many_parallel_tool_calls_is_still_compressed(harness):
    messages = [Message("system", "s"), Message("user", "u")]
    for turn in range(4):
        messages += turn_with_parallel_calls(9, turn)  # 4 x 10 = 40 more messages
    out = harness._compress("r", _agent(), messages)
    assert len(out) < len(messages)
    assert out[2].content.startswith("Summary of your earlier steps")


def test_compression_never_separates_a_tool_call_from_its_results(harness):
    messages = [Message("system", "s"), Message("user", "u")]
    for turn in range(4):
        messages += turn_with_parallel_calls(9, turn)
    out = harness._compress("r", _agent(), messages)
    assert out[3].role == "assistant"  # the kept tail starts at a whole turn


def _agent():
    return parse_agent("---\nname: a\ntier: fast\ntools: []\n---\nPrompt body\n", "a.md")


def test_wall_clock_limit_stops_the_attempt(tmp_path):
    events = SqliteEventStore(tmp_path / "state.db")
    budget = RunBudget(events, "run-0001-abcd", 1_000_000)
    ticks = iter([0.0, 10_000.0])  # start, then far past turn_timeout_s
    h = AgentHarness(SummaryModel(), NullTrace(), budget, LimitsCfg(), clock=lambda: next(ticks))
    with pytest.raises(_AttemptFailed, match="wall-clock limit"):
        h._attempt(_agent(), HarnessTask("idea", "brief", []), ToolRegistry(()), None, (), 1)
