"""ModelPort on Pydantic AI's direct API (`pydantic_ai.direct.model_request_sync`).

We use the *direct* API, not `pydantic_ai.Agent`, because ATLAS owns the agent loop (see
`harness/`). Pydantic AI still gives us one interface over Anthropic, OpenAI, Gemini, Ollama and
others, so any model string in atlasai.yaml works.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pydantic_ai.direct import model_request_sync
from pydantic_ai.exceptions import (
    ModelAuthenticationError,
    ModelConnectionError,
    ModelHTTPError,
    ModelNotFoundError,
    ModelOverloadedError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestTimeout,
    ModelServerError,
    ModelUnavailableError,
    UserError,
)
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelRequestPart,
    ModelResponse,
    ModelResponsePart,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters, infer_model
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import ToolDefinition

from atlas_research_sdlc.domain.errors import ConfigError, ModelCallFailed, ModelUnavailable
from atlas_research_sdlc.domain.models import Message, ModelReply, ToolCall, ToolSpec

# Provider limits and outages. A request sent right away hits the same wall: do not retry.
_TRANSIENT = (
    ModelRateLimitError,
    ModelQuotaExceededError,
    ModelServerError,
    ModelOverloadedError,
    ModelUnavailableError,
    ModelConnectionError,  # includes ModelTimeoutError
    ModelRequestTimeout,
)
_RATE_LIMITED = 429
_SERVER_ERROR = 500


def to_pydantic_messages(messages: Sequence[Message]) -> list[ModelMessage]:
    """Translate ATLAS `Message`s into Pydantic AI's message objects.

    Pydantic AI groups system, user and tool-result parts into one `ModelRequest`, and puts each
    assistant turn (text plus tool calls) in its own `ModelResponse`. So consecutive non-assistant
    messages are batched, and an assistant message flushes the batch first. Order is preserved.
    """
    out: list[ModelMessage] = []
    pending: list[ModelRequestPart] = []

    def flush() -> None:
        if pending:
            out.append(ModelRequest(parts=list(pending)))
            pending.clear()

    for m in messages:
        if m.role == "system":
            pending.append(SystemPromptPart(content=m.content))
        elif m.role == "user":
            pending.append(UserPromptPart(content=m.content))
        elif m.role == "tool":
            pending.append(
                ToolReturnPart(
                    tool_name=m.tool_name or "",
                    content=m.content,
                    tool_call_id=m.tool_call_id or "",
                )
            )
        else:  # assistant
            flush()
            parts: list[ModelResponsePart] = []
            if m.content:
                parts.append(TextPart(content=m.content))
            parts.extend(
                ToolCallPart(tool_name=c.name, args=c.args, tool_call_id=c.id) for c in m.tool_calls
            )
            out.append(ModelResponse(parts=parts))
    flush()
    return out


def from_pydantic_response(resp: ModelResponse, model_name: str) -> ModelReply:
    """Translate a Pydantic AI `ModelResponse` into an ATLAS `ModelReply`.

    Text parts are joined into one string, tool-call parts become `ToolCall`s (arguments as a
    dict), and token usage is copied across with the name of the model that answered.
    """
    texts: list[str] = []
    calls: list[ToolCall] = []
    for p in resp.parts:
        if isinstance(p, TextPart):
            texts.append(p.content)
        elif isinstance(p, ToolCallPart):
            calls.append(ToolCall(id=p.tool_call_id, name=p.tool_name, args=p.args_as_dict()))
    usage = resp.usage
    return ModelReply(
        text="".join(texts),
        tool_calls=tuple(calls),
        input_tokens=int(usage.input_tokens or 0),
        output_tokens=int(usage.output_tokens or 0),
        model_name=resp.model_name or model_name,
    )


class PydanticAIModels:
    """Maps tiers to models. `overrides` lets tests inject Pydantic AI test models per tier."""

    def __init__(
        self, tiers: Mapping[str, str], overrides: Mapping[str, Model] | None = None
    ) -> None:
        self._tiers = dict(tiers)
        self._models: dict[str, Model] = dict(overrides or {})

    def model_name(self, tier: str) -> str:
        if tier in self._models and tier not in self._tiers:
            return self._models[tier].model_name
        try:
            return self._tiers[tier]
        except KeyError:
            raise ConfigError(f"no model is set for tier '{tier}' in atlasai.yaml") from None

    def _model(self, tier: str) -> Model:
        if tier not in self._models:
            name = self.model_name(tier)
            try:
                self._models[tier] = infer_model(name)
            except Exception as e:  # unknown provider, missing SDK or API key
                raise ConfigError(f"cannot load model '{name}' for tier '{tier}': {e}") from e
        return self._models[tier]

    def complete(
        self,
        tier: str,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] = (),
        *,
        timeout_s: float | None = None,
    ) -> ModelReply:
        model = self._model(tier)
        params = ModelRequestParameters(
            function_tools=[
                ToolDefinition(
                    name=t.name, description=t.description, parameters_json_schema=t.parameters
                )
                for t in tools
            ]
        )
        settings: ModelSettings = {"timeout": timeout_s} if timeout_s else {}
        try:
            resp = model_request_sync(
                model,
                to_pydantic_messages(messages),
                model_settings=settings,
                model_request_parameters=params,
            )
        except (ModelAuthenticationError, ModelNotFoundError, UserError) as e:
            # These fail the same way every time, so a retry only wastes calls: a setup error.
            raise ConfigError(f"model '{self.model_name(tier)}' for tier '{tier}': {e}") from e
        except _TRANSIENT as e:
            raise ModelUnavailable(f"{self.model_name(tier)}: {type(e).__name__}: {e}") from e
        except ModelHTTPError as e:
            if e.status_code == _RATE_LIMITED or e.status_code >= _SERVER_ERROR:
                raise ModelUnavailable(f"{self.model_name(tier)}: HTTP {e.status_code}: {e}") from e
            raise ModelCallFailed(f"{type(e).__name__}: {e}") from e
        except Exception as e:  # provider SDKs raise many types; report them as one domain error
            raise ModelCallFailed(f"{type(e).__name__}: {e}") from e
        return from_pydantic_response(resp, self.model_name(tier))
