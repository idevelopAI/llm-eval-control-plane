from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import NoReturn

import httpx
from pytest import MonkeyPatch, fixture, mark, raises

from llm_eval_control_plane.adapters.openai_compatible import (
    ModelOutputFormat,
    OpenAICompatibleTarget,
)
from llm_eval_control_plane.application import TargetInvocationError
from llm_eval_control_plane.domain import (
    ArtifactKind,
    CanonicalJson,
    DatasetVersion,
    EvaluationCase,
    FailureCode,
    TargetOutcome,
    TargetRequest,
    TargetResponse,
)

_SENTINEL = "sk-private-sentinel-should-never-be-persisted"
_BASE = "https://models.example.test/v1"


@fixture(autouse=True)
def api_key(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_API_KEY", _SENTINEL)


def request(value: object = None, case_id: str = "case-001") -> TargetRequest:
    payload = {"prompt": "What is 2 + 2?"} if value is None else value
    return TargetRequest(case_id=case_id, input=CanonicalJson.from_value(payload))


def completion(
    content: object = "4",
    *,
    refusal: object = None,
    finish_reason: object = "stop",
    usage: object | None = None,
) -> dict[str, object]:
    message: dict[str, object] = {"role": "assistant", "content": content}
    if refusal is not None:
        message["refusal"] = refusal
    return {
        "id": "chatcmpl-private-provider-id",
        "object": "chat.completion",
        "created": 1_765_000_000,
        "model": "gpt-test-2026-01-01",
        "system_fingerprint": "fp_private",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": (
            {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}
            if usage is None
            else usage
        ),
    }


def target(
    handler: Callable[[httpx.Request], httpx.Response],
    **options: object,
) -> OpenAICompatibleTarget:
    settings: dict[str, object] = {
        "base_url": _BASE,
        "model": "gpt-test-2026-01-01",
        "api_key_env": "MODEL_API_KEY",
        "transport": httpx.MockTransport(handler),
    }
    settings.update(options)
    return OpenAICompatibleTarget(**settings)  # type: ignore[arg-type]


def respond(body: object, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


def recording(
    calls: list[httpx.Request],
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(outgoing: httpx.Request) -> httpx.Response:
        calls.append(outgoing)
        return respond(completion())

    return handler


def invoke(adapter: OpenAICompatibleTarget, value: TargetRequest) -> object:
    return asyncio.run(adapter.invoke(value))


def failure_code(adapter: OpenAICompatibleTarget, value: TargetRequest) -> FailureCode:
    with raises(TargetInvocationError) as error:
        invoke(adapter, value)
    return error.value.code


def test_sends_pinned_request_and_keeps_only_the_reply(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("MODEL_API_KEY", _SENTINEL)
    seen: list[httpx.Request] = []

    def handler(outgoing: httpx.Request) -> httpx.Response:
        seen.append(outgoing)
        return respond(completion("  4  "))

    adapter = target(
        handler,
        system_prompt="Answer with a number.",
        temperature=0.25,
        max_output_tokens=16,
        seed=7,
    )
    response = invoke(adapter, request())

    assert isinstance(response, TargetResponse)
    assert response.output.to_value() == "  4  "
    assert response.outcome is TargetOutcome.COMPLETED
    assert response.usage.input_units == 12
    assert response.usage.output_units == 3
    assert "private" not in response.model_dump_json()

    (outgoing,) = seen
    assert str(outgoing.url) == f"{_BASE}/chat/completions"
    assert outgoing.headers["authorization"] == f"Bearer {_SENTINEL}"
    assert json.loads(outgoing.content) == {
        "max_tokens": 16,
        "messages": [
            {"role": "system", "content": "Answer with a number."},
            {"role": "user", "content": "What is 2 + 2?"},
        ],
        "model": "gpt-test-2026-01-01",
        "seed": 7,
        "stream": False,
        "temperature": 0.25,
    }
    assert _SENTINEL not in repr(adapter)


def test_conversation_inputs_and_keyless_local_servers() -> None:
    seen: list[dict[str, object]] = []

    def handler(outgoing: httpx.Request) -> httpx.Response:
        assert "authorization" not in outgoing.headers
        seen.append(json.loads(outgoing.content))
        return respond(completion())

    adapter = target(
        handler,
        base_url="http://127.0.0.1:11434/v1/",
        api_key_env=None,
        allow_insecure_loopback=True,
    )
    messages = [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hello"},
        {"role": "user", "content": "2 + 2?"},
    ]
    invoke(adapter, request({"messages": messages}))

    assert seen[0]["messages"] == messages
    assert "seed" not in seen[0]


def test_json_output_parses_and_falls_back_to_the_reply_text() -> None:
    replies = iter(['{"answer": 4}', "not json"])
    adapter = target(
        lambda _: respond(completion(next(replies))),
        output_format=ModelOutputFormat.JSON,
    )

    parsed = invoke(adapter, request())
    raw = invoke(adapter, request())

    assert isinstance(parsed, TargetResponse) and isinstance(raw, TargetResponse)
    assert parsed.output.to_value() == {"answer": 4}
    assert raw.output.to_value() == "not json"


@mark.parametrize(
    ("reply", "expected"),
    [
        ('```json\n{\n  "answer": 42\n}\n```', {"answer": 42}),
        ('```\n["a", "b"]\n```', ["a", "b"]),
        ('  ```json\n{"answer": 42}\n```\n', {"answer": 42}),
        ("null", None),
        ('```json {"answer": 42}```', '```json {"answer": 42}```'),
        (
            '```json\n{"answer": 42}\n``` trailing',
            '```json\n{"answer": 42}\n``` trailing',
        ),
    ],
)
def test_json_output_tolerates_one_surrounding_code_fence(
    reply: str, expected: object
) -> None:
    # Real models wrap JSON in a Markdown block even when told not to.
    adapter = target(
        lambda _: respond(completion(reply)),
        output_format=ModelOutputFormat.JSON,
    )

    response = invoke(adapter, request())

    assert isinstance(response, TargetResponse)
    assert response.output.to_value() == expected


@mark.parametrize(
    ("message", "expected_code"),
    [
        ({"refusal": "I can't help with that."}, "provider_refusal"),
        ({"finish_reason": "content_filter"}, "content_filter"),
    ],
)
def test_structured_refusals_never_store_the_refusal_text(
    message: dict[str, object], expected_code: str
) -> None:
    body = completion(None, **message)
    response = invoke(target(lambda _: respond(body)), request())

    assert isinstance(response, TargetResponse)
    assert response.outcome is TargetOutcome.REFUSED
    assert response.refusal_code == expected_code
    assert response.output.to_value() is None


@mark.parametrize(
    ("status", "code"),
    [
        (401, FailureCode.TARGET_AUTHENTICATION),
        (403, FailureCode.TARGET_AUTHENTICATION),
        (429, FailureCode.TARGET_RATE_LIMITED),
        (408, FailureCode.TARGET_TIMEOUT),
        (504, FailureCode.TARGET_TIMEOUT),
        (503, FailureCode.TARGET_UNAVAILABLE),
        (400, FailureCode.TARGET_REJECTED),
        (302, FailureCode.TARGET_PROTOCOL_ERROR),
    ],
)
def test_http_status_maps_to_content_safe_codes(status: int, code: FailureCode) -> None:
    adapter = target(lambda _: respond({"error": {"message": _SENTINEL}}, status))
    with raises(TargetInvocationError) as error:
        invoke(adapter, request())
    assert error.value.code is code
    assert error.value.retryable is (
        code
        in {
            FailureCode.TARGET_RATE_LIMITED,
            FailureCode.TARGET_TIMEOUT,
            FailureCode.TARGET_UNAVAILABLE,
        }
    )
    assert _SENTINEL not in str(error.value)


@mark.parametrize(
    "response",
    [
        httpx.Response(200, text="4", headers={"content-type": "text/plain"}),
        httpx.Response(200, content=b"{", headers={"content-type": "application/json"}),
        httpx.Response(
            200,
            content=b"{}",
            headers={"content-type": "application/json", "content-length": "bad"},
        ),
        respond({"choices": [], "usage": completion()["usage"]}),
        respond(completion(usage={"prompt_tokens": 1})),
        respond(completion(usage={"prompt_tokens": -1, "completion_tokens": 0})),
        respond(completion(None)),
        respond(completion(["not", "text"])),
    ],
)
def test_malformed_replies_are_protocol_errors(response: httpx.Response) -> None:
    assert (
        failure_code(target(lambda _: response), request())
        is FailureCode.TARGET_PROTOCOL_ERROR
    )


def test_response_size_is_bounded_with_and_without_a_declared_length() -> None:
    big = json.dumps(completion("x" * 200)).encode()

    async def stream() -> AsyncIterator[bytes]:
        yield big

    declared = httpx.Response(
        200, content=big, headers={"content-type": "application/json"}
    )
    streamed = httpx.Response(
        200, content=stream(), headers={"content-type": "application/json"}
    )
    for response in (declared, streamed):
        adapter = target(lambda _, r=response: r, max_response_bytes=64)  # type: ignore[misc]
        assert failure_code(adapter, request()) is FailureCode.TARGET_PROTOCOL_ERROR


def test_missing_key_and_transport_failures(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    calls: list[httpx.Request] = []
    adapter = target(recording(calls))
    assert failure_code(adapter, request()) is FailureCode.TARGET_AUTHENTICATION
    assert calls == []

    monkeypatch.setenv("MODEL_API_KEY", _SENTINEL)

    def timeout(_: httpx.Request) -> NoReturn:
        raise httpx.ReadTimeout("slow")

    def unavailable(_: httpx.Request) -> NoReturn:
        raise httpx.ConnectError("down")

    assert failure_code(target(timeout), request()) is FailureCode.TARGET_TIMEOUT
    assert (
        failure_code(target(unavailable), request()) is FailureCode.TARGET_UNAVAILABLE
    )


@mark.parametrize(
    "value",
    [
        {},
        {"prompt": ""},
        {"prompt": "a", "messages": [{"role": "user", "content": "b"}]},
        {"messages": []},
        {"messages": [{"role": "assistant", "content": "last turn is not user"}]},
        {"messages": [{"role": "system", "content": "datasets cannot set this"}]},
        {"prompt": "a", "scenario": "echo"},
        "bare string",
    ],
)
def test_invalid_case_inputs_are_rejected_before_any_call(value: object) -> None:
    calls: list[httpx.Request] = []
    adapter = target(recording(calls))
    assert failure_code(adapter, request(value)) is FailureCode.TARGET_REJECTED
    assert calls == []
    cases = (EvaluationCase(case_id="case-001", input=CanonicalJson.from_value(value)),)
    with raises(ValueError, match="model prompt or conversation"):
        adapter.preflight_dataset(
            DatasetVersion.create(name="model", revision=1, cases=cases)
        )


def test_identity_pins_what_the_model_is_asked_but_not_operations() -> None:
    def build(**options: object) -> str | None:
        return target(lambda _: respond(completion()), **options).ref.digest

    base = build()
    assert target(lambda _: respond(completion())).ref.kind is ArtifactKind.TARGET
    for changed in (
        {"model": "gpt-test-2026-02-01"},
        {"base_url": "https://other.example.test/v1"},
        {"system_prompt": "Be brief."},
        {"temperature": 0.5},
        {"max_output_tokens": 8},
        {"seed": 1},
        {"output_format": ModelOutputFormat.JSON},
    ):
        assert build(**changed) != base, changed
    for operational in (
        {"api_key_env": "OTHER_KEY"},
        {"timeout_seconds": 5.0},
        {"max_response_bytes": 1_024},
    ):
        assert build(**operational) == base, operational


@mark.parametrize(
    ("options", "message"),
    [
        ({"base_url": "http://models.example.test/v1"}, "requires HTTPS"),
        ({"base_url": "http://localhost:11434/v1"}, "requires HTTPS"),
        (
            {
                "base_url": "http://models.example.test/v1",
                "allow_insecure_loopback": True,
            },
            "requires HTTPS",
        ),
        ({"base_url": "https://user:pass@models.example.test/v1"}, "credentials"),
        ({"base_url": "https://models.example.test/v1?x=1"}, "credentials"),
        ({"base_url": "ftp://models.example.test"}, "credentials"),
        ({"base_url": "https://models.example.test/v1/chat/completions"}, "must not"),
        ({"base_url": "http://[::1"}, "invalid"),
        ({"model": "bad model"}, "model name"),
        ({"api_key_env": "lowercase"}, "environment name"),
        ({"system_prompt": ""}, "system prompt"),
        ({"temperature": 2.5}, "temperature"),
        ({"temperature": True}, "temperature"),
        ({"max_output_tokens": 0}, "output token"),
        ({"seed": -1}, "seed"),
        ({"output_format": "yaml"}, "output format"),
        ({"timeout_seconds": 0}, "timeout"),
        ({"max_response_bytes": 2 * 1_024 * 1_024}, "response limit"),
    ],
)
def test_configuration_is_validated(options: dict[str, object], message: str) -> None:
    with raises(ValueError, match=message):
        target(lambda _: respond(completion()), **options)


def test_valid_datasets_pass_preflight_and_localhost_may_use_http() -> None:
    adapter = target(
        lambda _: respond(completion()),
        base_url="http://localhost:11434/v1",
        allow_insecure_loopback=True,
    )
    cases = (
        EvaluationCase(
            case_id="case-001", input=CanonicalJson.from_value({"prompt": "Hi"})
        ),
    )
    adapter.preflight_dataset(DatasetVersion.create(name="m", revision=1, cases=cases))
    assert isinstance(invoke(adapter, request()), TargetResponse)
