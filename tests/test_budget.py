"""The per-run token cap (rule S2) on a real event store."""

from __future__ import annotations

import pytest

from atlas_research_sdlc.adapters.sqlite_events import SqliteEventStore
from atlas_research_sdlc.domain.errors import BudgetExceeded
from atlas_research_sdlc.domain.models import ModelReply
from atlas_research_sdlc.harness.budget import RunBudget

RUN = "run-0001-abcd"


def reply(tokens: int) -> ModelReply:
    return ModelReply("", (), tokens, 0, "m")


@pytest.fixture
def budget(tmp_path):
    return RunBudget(SqliteEventStore(tmp_path / "state.db"), RUN, cap_tokens=100)


def test_spend_below_the_cap_passes_both_checks(budget):
    budget.charge(reply(60), "a", "chat")
    budget.check()
    budget.ensure_within()
    assert budget.remaining == 40


def test_check_raises_once_the_cap_is_spent(budget):
    budget.charge(reply(100), "a", "chat")
    with pytest.raises(BudgetExceeded):
        budget.check()


def test_a_call_that_overshoots_the_cap_is_rejected_after_it_is_charged(budget):
    budget.charge(reply(150), "a", "chat")
    with pytest.raises(BudgetExceeded):
        budget.ensure_within()
    assert budget.used == 150  # the spend stays on record


def test_a_raise_logged_before_the_budget_is_built_lowers_the_spend(tmp_path):
    events = SqliteEventStore(tmp_path / "state.db")
    RunBudget(events, RUN, cap_tokens=100).charge(reply(100), "a", "chat")
    events.append(RUN, "human", "budget.raised", {"tokens": 40})
    budget = RunBudget(events, RUN, cap_tokens=100)  # a new process after the human raised it
    assert budget.used == 60
    budget.check()
