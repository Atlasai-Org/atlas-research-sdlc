import pytest

from atlas_research_sdlc.domain.errors import ConfigError
from atlas_research_sdlc.harness.verifiers import run_verifiers, validate_spec


def test_a_report_lists_every_failed_check():
    spec = {"sections": ["Summary", "Sources"], "min_words": 3, "no_placeholders": True}
    r = run_verifiers(spec, "## Summary\nTODO later\n")
    assert not r.ok
    assert any("Sources" in p for p in r.problems)
    assert any("placeholder" in p for p in r.problems)
    assert run_verifiers(spec, "## Summary\none two three\n## Sources\nx").ok
    with pytest.raises(ConfigError):
        validate_spec({"nope": 1}, "agent.md")


def test_contains_and_an_empty_artifact_fail():
    assert not run_verifiers({}, "   ").ok
    assert not run_verifiers({"contains": ["BR-1"]}, "no ids").ok


@pytest.mark.parametrize(
    "spec",
    [
        {"min_words": "100"},  # a string, not a number
        {"min_words": 0},
        {"min_words": True},  # bool is an int in Python, but not what is meant
        {"sections": "Summary"},  # a string would be iterated letter by letter
        {"contains": [1, 2]},
        {"no_placeholders": "yes"},
    ],
)
def test_a_wrongly_typed_verifier_argument_is_refused_when_the_agent_loads(spec):
    with pytest.raises(ConfigError, match="needs"):
        validate_spec(spec, "agent.md")


def test_well_typed_arguments_pass_validation():
    validate_spec(
        {"sections": ["A"], "min_words": 5, "contains": ["x"], "no_placeholders": True}, "agent.md"
    )
