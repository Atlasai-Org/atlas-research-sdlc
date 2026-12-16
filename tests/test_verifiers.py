import pytest

from atlas_research_sdlc.domain.errors import ConfigError
from atlas_research_sdlc.harness.verifiers import run_verifiers, validate_spec


def test_verifiers():
    spec = {"sections": ["Summary", "Sources"], "min_words": 3, "no_placeholders": True}
    r = run_verifiers(spec, "## Summary\nTODO later\n")
    assert not r.ok
    assert any("Sources" in p for p in r.problems)
    assert any("placeholder" in p for p in r.problems)
    assert run_verifiers(spec, "## Summary\none two three\n## Sources\nx").ok
    with pytest.raises(ConfigError):
        validate_spec({"nope": 1}, "agent.md")


def test_contains_and_empty():
    assert not run_verifiers({}, "   ").ok
    assert not run_verifiers({"contains": ["BR-1"]}, "no ids").ok
