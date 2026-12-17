"""ModelPort adapter on Pydantic AI, tested with a scripted FunctionModel (no network)."""

import pytest
from pydantic_ai.exceptions import (
    ModelAuthenticationError,
    ModelConnectionError,
    ModelHTTPError,
    ModelOverloadedError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestTimeout,
    ModelServerError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from atlas_research_sdlc.adapters.pydantic_ai_model import PydanticAIModels
from atlas_research_sdlc.domain.errors import ConfigError, ModelCallFailed, ModelUnavailable
from atlas_research_sdlc.domain.models import Message, ToolCall, ToolSpec


def test_model_round_trip_with_tools():
    seen = {}

    def fn(messages, info):
        seen["tools"] = [t.name for t in info.function_tools]
        seen["n"] = len(messages)
        if seen["n"] == 1:
            return ModelResponse(parts=[ToolCallPart("fs.read", {"path": "a"}, "c1")])
        return ModelResponse(parts=[TextPart("final")])

    port = PydanticAIModels({"fast": "fake"}, {"fast": FunctionModel(fn)})
    tool = ToolSpec("fs.read", "read", {"type": "object", "properties": {}})
    msgs = [Message("system", "sys"), Message("user", "go")]
    r = port.complete("fast", msgs, [tool])
    assert r.tool_calls[0].name == "fs.read" and r.tool_calls[0].args == {"path": "a"}
    assert seen["tools"] == ["fs.read"]
    msgs += [
        Message("assistant", "", tool_calls=(ToolCall("c1", "fs.read", {"path": "a"}),)),
        Message("tool", "content", tool_call_id="c1", tool_name="fs.read"),
    ]
    r = port.complete("fast", msgs, [tool])
    assert r.text == "final" and seen["n"] == 3 and r.total_tokens > 0


def test_unknown_tier_or_provider_is_config_error():
    with pytest.raises(ConfigError):
        PydanticAIModels({}).model_name("reasoning")
    with pytest.raises(ConfigError):
        PydanticAIModels({"fast": "nosuchprovider:model"}).complete("fast", [Message("user", "x")])


def test_a_provider_failure_becomes_model_call_failed():
    def boom(messages, info):
        raise TimeoutError("slow")

    port = PydanticAIModels({"fast": "fake"}, {"fast": FunctionModel(boom)})
    with pytest.raises(ModelCallFailed, match="TimeoutError"):
        port.complete("fast", [Message("user", "x")])


def test_a_rejected_key_or_unknown_model_is_a_config_error_not_a_retryable_failure():
    def rejected(messages, info):
        raise ModelAuthenticationError("fake", "invalid API key")

    port = PydanticAIModels({"fast": "fake"}, {"fast": FunctionModel(rejected)})
    with pytest.raises(ConfigError, match="invalid API key"):
        port.complete("fast", [Message("user", "x")])


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_rate_limit_or_server_error_is_model_unavailable(status):
    def limited(messages, info):
        raise ModelHTTPError(status, "fake", "try later")

    port = PydanticAIModels({"fast": "fake"}, {"fast": FunctionModel(limited)})
    with pytest.raises(ModelUnavailable, match=str(status)):
        port.complete("fast", [Message("user", "x")])


def test_other_http_errors_stay_retryable_model_call_failures():
    def bad_request(messages, info):
        raise ModelHTTPError(400, "fake", "bad request")

    port = PydanticAIModels({"fast": "fake"}, {"fast": FunctionModel(bad_request)})
    with pytest.raises(ModelCallFailed):
        port.complete("fast", [Message("user", "x")])


@pytest.mark.parametrize(
    "error",
    [
        ModelRateLimitError,
        ModelQuotaExceededError,
        ModelServerError,
        ModelOverloadedError,
        ModelUnavailableError,
        ModelConnectionError,
        ModelTimeoutError,
    ],
)
def test_each_typed_provider_limit_or_outage_is_model_unavailable(error):
    def failing(messages, info):
        raise error("fake", "slow down")

    port = PydanticAIModels({"fast": "fake"}, {"fast": FunctionModel(failing)})
    with pytest.raises(ModelUnavailable):
        port.complete("fast", [Message("user", "x")])


def test_a_request_timeout_is_model_unavailable():
    def slow(messages, info):
        raise ModelRequestTimeout("fake", 30.0)

    port = PydanticAIModels({"fast": "fake"}, {"fast": FunctionModel(slow)})
    with pytest.raises(ModelUnavailable):
        port.complete("fast", [Message("user", "x")])
