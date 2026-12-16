import pytest

from atlas_research_sdlc.config import parse_config
from atlas_research_sdlc.domain.errors import ConfigError
from atlas_research_sdlc.domain.specs import parse_agent, parse_playbook
from atlas_research_sdlc.harness.verifiers import run_verifiers, validate_spec


def test_parse_agent():
    a = parse_agent("---\nname: x\ntier: fast\ntools: [fs.read]\n---\nDo it.\n")
    assert a.name == "x" and a.tools == ("fs.read",) and a.sha256
    with pytest.raises(ConfigError):
        parse_agent("---\nname: x\ntier: huge\n---\nbody")
    with pytest.raises(ConfigError):
        parse_agent("---\nname: x\ntier: fast\n---\n")


def test_parse_playbook():
    p = parse_playbook("name: t\nstages:\n  - {name: a, agent: x}\n  - {name: b, agent: y}\n")
    assert [s.name for s in p.stages] == ["a", "b"]
    for bad in (
        "stages: []",
        "stages:\n  - {name: gate_a, agent: x}",
        "stages:\n  - {name: a, agent: x, gate: auto}",
    ):
        with pytest.raises(ConfigError):
            parse_playbook(bad)


def test_config_defaults_and_errors():
    c = parse_config("project: {name: p}\n")
    assert c.limits.max_attempts == 3 and c.budget.per_run_tokens > 0
    with pytest.raises(ConfigError):
        parse_config("limits: {max_attempts: 0}")


def test_verifiers():
    spec = {"sections": ["Summary", "Sources"], "min_words": 3, "no_placeholders": True}
    r = run_verifiers(spec, "## Summary\nTODO later\n")
    assert not r.ok
    assert any("Sources" in p for p in r.problems)
    assert any("placeholder" in p for p in r.problems)
    assert run_verifiers(spec, "## Summary\none two three\n## Sources\nx").ok
    with pytest.raises(ConfigError):
        validate_spec({"nope": 1}, "agent.md")
