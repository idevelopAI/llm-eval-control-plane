"""Opt-in live target for OpenAI-compatible chat completion APIs.

The adapter sends one chat completion per case and normalizes the reply into the
provider-neutral target envelope. Provider request IDs, headers, timings, model
fingerprints, and error bodies never cross the adapter boundary. The assistant
reply itself is the evaluated output, so it is stored with the run evidence.
"""

from __future__ import annotations

import ipaddress
import math
import os
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Final, Literal, Self

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    ValidationError,
    model_validator,
)

from llm_eval_control_plane.application import TargetInvocationError
from llm_eval_control_plane.domain import (
    ArtifactKind,
    ArtifactRef,
    CanonicalJson,
    DatasetVersion,
    FailureCode,
    TargetOutcome,
    TargetRequest,
    TargetResponse,
    TokenUsage,
    sha256_digest,
)
from llm_eval_control_plane.domain.canonical import (
    CanonicalJsonError,
    JsonValue,
    canonical_json_bytes,
    parse_json,
)
from llm_eval_control_plane.domain.models import FrozenModel

MAX_MESSAGE_CHARS: Final = 32_000
MAX_MESSAGES: Final = 64
MAX_OUTPUT_TOKENS: Final = 32_768
MAX_TIMEOUT_SECONDS: Final = 300.0
HARD_MAX_RESPONSE_BYTES: Final = 1_024 * 1_024
_MAX_SEED: Final = 2**31 - 1
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}$")

MessageText = Annotated[StrictStr, Field(min_length=1, max_length=MAX_MESSAGE_CHARS)]


class ModelOutputFormat(StrEnum):
    """How the assistant reply becomes the stored target output."""

    TEXT = "text"
    JSON = "json"


class ChatMessage(FrozenModel):
    """One prior turn supplied by a reviewed dataset case."""

    role: Literal["user", "assistant"]
    content: MessageText


class ModelTargetInput(FrozenModel):
    """The only case input shape the model target accepts.

    A case supplies either a single ``prompt`` or a ``messages`` conversation
    that ends with a user turn. The system prompt belongs to the target
    configuration, never to the dataset.
    """

    prompt: MessageText | None = None
    messages: (
        Annotated[tuple[ChatMessage, ...], Field(min_length=1, max_length=MAX_MESSAGES)]
        | None
    ) = None

    @model_validator(mode="after")
    def validate_shape(self) -> Self:
        if (self.prompt is None) == (self.messages is None):
            raise ValueError("model input requires exactly one of prompt or messages")
        if self.messages is not None and self.messages[-1].role != "user":
            raise ValueError("model conversations must end with a user message")
        return self

    def chat_messages(self) -> list[dict[str, JsonValue]]:
        if self.prompt is not None:
            return [{"role": "user", "content": self.prompt}]
        # The validator guarantees messages when prompt is absent.
        assert self.messages is not None  # noqa: S101
        return [
            {"role": message.role, "content": message.content}
            for message in self.messages
        ]


class _WireModel(BaseModel):
    """Provider fields the adapter reads; everything else is discarded."""

    model_config = ConfigDict(extra="ignore", frozen=True)


class _WireMessage(_WireModel):
    content: StrictStr | None = None
    refusal: StrictStr | None = None


class _WireChoice(_WireModel):
    message: _WireMessage
    finish_reason: StrictStr | None = None


class _WireUsage(_WireModel):
    prompt_tokens: Annotated[StrictInt, Field(ge=0)]
    completion_tokens: Annotated[StrictInt, Field(ge=0)]


class _WireCompletion(_WireModel):
    choices: Annotated[tuple[_WireChoice, ...], Field(min_length=1)]
    usage: _WireUsage


@dataclass(frozen=True, slots=True)
class ChatReply:
    """The only parts of a chat completion that leave the transport."""

    content: str | None
    refusal: str | None
    finish_reason: str | None
    input_tokens: int
    output_tokens: int


class ChatCompletionsClient:
    """Bounded HTTP access to one OpenAI-compatible ``/chat/completions`` API.

    Shared by the live target and the model judge so both use the same
    transport rules: HTTPS unless loopback is explicitly allowed, no redirects,
    no environment proxies, verified TLS, and bounded time and response size.
    Failures raise :class:`TargetInvocationError` with a content-safe code.
    """

    _ENDPOINT_SUFFIX: Final = "/chat/completions"

    def __init__(
        self,
        *,
        base_url: str,
        api_key_env: str | None = None,
        timeout_seconds: float = 60.0,
        max_response_bytes: int = HARD_MAX_RESPONSE_BYTES,
        allow_insecure_loopback: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        endpoint = self._validated_endpoint(base_url, allow_insecure_loopback)
        if api_key_env is not None and not (
            isinstance(api_key_env, str) and _ENV_NAME.fullmatch(api_key_env)
        ):
            raise ValueError("model credential environment name is invalid")
        if not _is_number(timeout_seconds) or not (
            0 < timeout_seconds <= MAX_TIMEOUT_SECONDS
        ):
            raise ValueError("model timeout must be within 0 and 300 seconds")
        if not _is_int(max_response_bytes) or not (
            1 <= max_response_bytes <= HARD_MAX_RESPONSE_BYTES
        ):
            raise ValueError("model response limit must be within 1 MiB")
        self._endpoint = endpoint
        self._api_key_env = api_key_env
        self._timeout_seconds = float(timeout_seconds)
        self._max_response_bytes = max_response_bytes
        self._transport = transport

    @property
    def endpoint(self) -> httpx.URL:
        return self._endpoint

    @property
    def api_key_env(self) -> str | None:
        return self._api_key_env

    async def complete(self, body: dict[str, JsonValue]) -> ChatReply:
        """Send one non-streaming chat completion and return its first choice."""
        headers = {"Content-Type": "application/json"}
        if self._api_key_env is not None:
            api_key = os.environ.get(self._api_key_env)
            if not api_key:
                raise _invocation_error(FailureCode.TARGET_AUTHENTICATION)
            headers["Authorization"] = f"Bearer {api_key}"
        try:
            async with (
                httpx.AsyncClient(
                    follow_redirects=False,
                    timeout=httpx.Timeout(self._timeout_seconds),
                    transport=self._transport,
                    trust_env=False,
                    verify=True,
                ) as client,
                client.stream(
                    "POST",
                    self._endpoint,
                    content=canonical_json_bytes(body),
                    headers=headers,
                ) as response,
            ):
                return await self._read_reply(response)
        except TargetInvocationError:
            raise
        except httpx.TimeoutException:
            raise _invocation_error(FailureCode.TARGET_TIMEOUT) from None
        except httpx.TransportError:
            raise _invocation_error(FailureCode.TARGET_UNAVAILABLE) from None

    async def _read_reply(self, response: httpx.Response) -> ChatReply:
        failure = _status_failure(response.status_code)
        if failure is not None:
            raise failure
        content_type = response.headers.get("content-type", "")
        if content_type.split(";", 1)[0].strip().lower() != "application/json":
            raise _invocation_error(FailureCode.TARGET_PROTOCOL_ERROR)
        content_length = response.headers.get("content-length")
        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                raise _invocation_error(FailureCode.TARGET_PROTOCOL_ERROR) from None
            if declared < 0 or declared > self._max_response_bytes:
                raise _invocation_error(FailureCode.TARGET_PROTOCOL_ERROR)

        chunks: list[bytes] = []
        size = 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > self._max_response_bytes:
                raise _invocation_error(FailureCode.TARGET_PROTOCOL_ERROR)
            chunks.append(chunk)
        try:
            parsed = parse_json(b"".join(chunks).decode("utf-8"))
            wire = _WireCompletion.model_validate_json(
                canonical_json_bytes(parsed), strict=True
            )
        except (CanonicalJsonError, UnicodeDecodeError, ValidationError, ValueError):
            raise _invocation_error(FailureCode.TARGET_PROTOCOL_ERROR) from None
        choice = wire.choices[0]
        return ChatReply(
            content=choice.message.content,
            refusal=choice.message.refusal,
            finish_reason=choice.finish_reason,
            input_tokens=wire.usage.prompt_tokens,
            output_tokens=wire.usage.completion_tokens,
        )

    @classmethod
    def _validated_endpoint(
        cls, base_url: str, allow_insecure_loopback: bool
    ) -> httpx.URL:
        try:
            url = httpx.URL(base_url)
        except (TypeError, ValueError, httpx.InvalidURL):
            raise ValueError("model base URL is invalid") from None
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError(
                "model base URL must be an HTTP(S) URL without credentials, "
                "query, or fragment"
            )
        if url.scheme == "http" and not (
            allow_insecure_loopback and _is_loopback(url.host)
        ):
            raise ValueError("live model traffic requires HTTPS")
        path = url.path.rstrip("/")
        if path.endswith(cls._ENDPOINT_SUFFIX):
            raise ValueError("model base URL must not include /chat/completions")
        return url.copy_with(path=path + cls._ENDPOINT_SUFFIX)


def parse_json_reply(content: str) -> JsonValue:
    """Parse a model reply as JSON, tolerating one surrounding code fence.

    Models often wrap JSON in a Markdown block such as ```json ... ``` even
    when asked not to. Raises ``CanonicalJsonError`` when the reply is not
    JSON, so a literal ``null`` reply stays distinct from unparsable text.
    """
    text = content.strip()
    if text.startswith("```") and text.endswith("```") and "\n" in text:
        text = text[text.index("\n") + 1 : -3].strip()
    return parse_json(text)


def validated_model_settings(
    *,
    model: str,
    temperature: float,
    max_output_tokens: int,
    seed: int | None,
) -> None:
    """Check the sampling settings shared by the target and the judge."""
    if not isinstance(model, str) or not _MODEL_NAME.fullmatch(model):
        raise ValueError("model name is invalid")
    if not _is_number(temperature) or not 0 <= temperature <= 2:
        raise ValueError("temperature must be between 0 and 2")
    if not _is_int(max_output_tokens) or not (
        1 <= max_output_tokens <= MAX_OUTPUT_TOKENS
    ):
        raise ValueError("output token limit must be between 1 and 32,768")
    if seed is not None and (not _is_int(seed) or not 0 <= seed <= _MAX_SEED):
        raise ValueError("seed must be a non-negative 32-bit integer")


class OpenAICompatibleTarget:
    """Call one pinned model on an OpenAI-compatible ``/chat/completions`` API.

    The target digest covers everything that changes what the model is asked:
    the endpoint, model name, system prompt, sampling settings, output limit,
    and output format. Credentials, timeouts, and response byte limits are
    operational and excluded, so rotating a key or raising a timeout does not
    create a new target.
    """

    _CONTRACT_VERSION: Final = "openai-chat-completions/v1"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key_env: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.0,
        max_output_tokens: int = 1_024,
        seed: int | None = None,
        output_format: ModelOutputFormat = ModelOutputFormat.TEXT,
        name: str = "model/release",
        revision: int = 1,
        timeout_seconds: float = 60.0,
        max_response_bytes: int = HARD_MAX_RESPONSE_BYTES,
        allow_insecure_loopback: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        client = ChatCompletionsClient(
            base_url=base_url,
            api_key_env=api_key_env,
            timeout_seconds=timeout_seconds,
            max_response_bytes=max_response_bytes,
            allow_insecure_loopback=allow_insecure_loopback,
            transport=transport,
        )
        validated_model_settings(
            model=model,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            seed=seed,
        )
        if system_prompt is not None and not (
            isinstance(system_prompt, str)
            and 1 <= len(system_prompt) <= MAX_MESSAGE_CHARS
        ):
            raise ValueError("system prompt must be 1 to 32,000 characters")
        if not isinstance(output_format, ModelOutputFormat):
            raise ValueError("output format is invalid")

        self._client = client
        self._model = model
        self._system_prompt = system_prompt
        self._temperature = float(temperature)
        self._max_output_tokens = max_output_tokens
        self._seed = seed
        self._output_format = output_format
        self._ref = ArtifactRef(
            kind=ArtifactKind.TARGET,
            name=name,
            revision=revision,
            digest=sha256_digest(
                {
                    "contract": self._CONTRACT_VERSION,
                    "endpoint": str(client.endpoint),
                    "max_output_tokens": max_output_tokens,
                    "model": model,
                    "output_format": output_format.value,
                    "seed": seed,
                    "system_prompt": system_prompt,
                    "temperature": self._temperature,
                }
            ),
        )

    @property
    def ref(self) -> ArtifactRef:
        return self._ref

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(ref={self._ref!r}, "
            f"endpoint={str(self._client.endpoint)!r}, model={self._model!r}, "
            f"api_key_env={self._client.api_key_env!r})"
        )

    @staticmethod
    def preflight_dataset(dataset: DatasetVersion) -> None:
        """Reject a dataset before any provider call if a case input is unusable."""
        for case in dataset.cases:
            try:
                ModelTargetInput.model_validate_json(case.input.canonical, strict=True)
            except (ValidationError, ValueError, TypeError):
                raise ValueError(
                    "every case input must be a model prompt or conversation"
                ) from None

    async def invoke(self, request: TargetRequest) -> object:
        try:
            payload = ModelTargetInput.model_validate_json(
                request.input.canonical, strict=True
            )
        except (ValidationError, ValueError, TypeError):
            raise _invocation_error(FailureCode.TARGET_REJECTED) from None
        return self._normalized(
            await self._client.complete(self._request_body(payload))
        )

    def _request_body(self, payload: ModelTargetInput) -> dict[str, JsonValue]:
        messages: list[JsonValue] = []
        if self._system_prompt is not None:
            messages.append({"role": "system", "content": self._system_prompt})
        messages.extend(payload.chat_messages())
        body: dict[str, JsonValue] = {
            "max_tokens": self._max_output_tokens,
            "messages": messages,
            "model": self._model,
            "stream": False,
            "temperature": self._temperature,
        }
        if self._seed is not None:
            body["seed"] = self._seed
        return body

    def _normalized(self, reply: ChatReply) -> TargetResponse:
        usage = TokenUsage(
            input_units=reply.input_tokens,
            output_units=reply.output_tokens,
        )
        refusal_code: str | None = None
        if reply.refusal:
            refusal_code = "provider_refusal"
        elif reply.finish_reason == "content_filter":
            refusal_code = "content_filter"
        if refusal_code is not None:
            return TargetResponse(
                output=CanonicalJson.from_value(None),
                outcome=TargetOutcome.REFUSED,
                refusal_code=refusal_code,
                usage=usage,
            )
        if reply.content is None:
            raise _invocation_error(FailureCode.TARGET_PROTOCOL_ERROR)
        return TargetResponse(
            output=CanonicalJson.from_value(self._output_value(reply.content)),
            outcome=TargetOutcome.COMPLETED,
            usage=usage,
        )

    def _output_value(self, content: str) -> JsonValue:
        if self._output_format is ModelOutputFormat.TEXT:
            return content
        try:
            return parse_json_reply(content)
        except CanonicalJsonError:
            # A reply that is not JSON is a model quality result, not a
            # transport failure: keep the text so JSON scorers mark it wrong.
            return content


def _status_failure(status: int) -> TargetInvocationError | None:
    if status == 200:
        return None
    if status in {401, 403}:
        return _invocation_error(FailureCode.TARGET_AUTHENTICATION)
    if status == 429:
        return _invocation_error(FailureCode.TARGET_RATE_LIMITED)
    if status in {408, 504}:
        return _invocation_error(FailureCode.TARGET_TIMEOUT)
    if 500 <= status <= 599:
        return _invocation_error(FailureCode.TARGET_UNAVAILABLE)
    if 400 <= status <= 499:
        return _invocation_error(FailureCode.TARGET_REJECTED)
    return _invocation_error(FailureCode.TARGET_PROTOCOL_ERROR)


def _invocation_error(code: FailureCode) -> TargetInvocationError:
    return TargetInvocationError(
        code=code,
        retryable=code
        in {
            FailureCode.TARGET_RATE_LIMITED,
            FailureCode.TARGET_TIMEOUT,
            FailureCode.TARGET_UNAVAILABLE,
        },
    )


def _is_number(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def _is_int(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _is_loopback(host: str) -> bool:
    normalized = host.rstrip(".").lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False
