from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import NoReturn

import httpx
from pytest import MonkeyPatch, fixture, mark, raises

from llm_eval_control_plane.adapters.model_judge import (
    JUDGE_OUTPUT_CONTRACT,
    ModelJudgeEvaluator,
)
from llm_eval_control_plane.domain import (
    ArtifactKind,
    CanonicalJson,
    ErrorObservation,
    EvaluationCase,
    ScoredObservation,
    TargetObservation,
    TargetOutcome,
    TargetResponse,
    TokenUsage,
)
from llm_eval_control_plane.domain.execution import MetricObservation

_SENTINEL = "sk-judge-sentinel-should-never-be-persisted"
_RUBRIC = "Score 1 when the response answers the question correctly, else 0."


@fixture(autouse=True)
def api_key(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("JUDGE_API_KEY", _SENTINEL)


def reply(
    content: object = '{"score": 1}',
    *,
    refusal: object = None,
    finish_reason: str = "stop",
) -> httpx.Response:
    message: dict[str, object] = {"role": "assistant", "content": content}
    if refusal is not None:
        message["refusal"] = refusal
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-private-judge-id",
            "choices": [{"message": message, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 5},
        },
    )


def judge(
    handler: Callable[[httpx.Request], httpx.Response], **options: object
) -> ModelJudgeEvaluator:
    settings: dict[str, object] = {
        "base_url": "https://judge.example.test/v1",
        "model": "judge-model-2026-01-01",
        "rubric": _RUBRIC,
        "api_key_env": "JUDGE_API_KEY",
        "transport": httpx.MockTransport(handler),
    }
    settings.update(options)
    return ModelJudgeEvaluator(**settings)  # type: ignore[arg-type]


def graded_case(expected: object = "Paris") -> EvaluationCase:
    return EvaluationCase(
        case_id="case-001",
        input=CanonicalJson.from_value({"prompt": "Capital of France?"}),
        expected=None if expected is None else CanonicalJson.from_value(expected),
    )


def observation(
    output: object = "Paris", outcome: TargetOutcome = TargetOutcome.COMPLETED
) -> TargetObservation:
    return TargetObservation(
        response=TargetResponse(
            output=CanonicalJson.from_value(output),
            outcome=outcome,
            refusal_code="policy_block" if outcome is TargetOutcome.REFUSED else None,
            usage=TokenUsage(input_units=1, output_units=1),
        ),
        latency_ms=1.0,
    )


def grade(
    evaluator: ModelJudgeEvaluator,
    case: EvaluationCase | None = None,
    target: TargetObservation | None = None,
) -> MetricObservation:
    (result,) = asyncio.run(
        evaluator.evaluate(case or graded_case(), target or observation())
    )
    return result


def test_sends_rubric_and_case_and_records_only_the_score() -> None:
    seen: list[httpx.Request] = []

    def handler(outgoing: httpx.Request) -> httpx.Response:
        seen.append(outgoing)
        return reply('{"score": 0.75, "reason": "mostly right"}')

    evaluator = judge(handler, seed=3, max_output_tokens=64, metric="judge.correct")
    result = grade(evaluator)

    assert isinstance(result, ScoredObservation)
    assert result.value == 0.75
    assert result.metric == "judge.correct"
    assert result.reason_code == "judge_scored"
    assert result.evaluator == evaluator.ref
    assert "mostly right" not in result.model_dump_json()
    assert evaluator.metric_names == ("judge.correct",)
    assert evaluator.requires_live is True

    (outgoing,) = seen
    assert str(outgoing.url) == "https://judge.example.test/v1/chat/completions"
    assert outgoing.headers["authorization"] == f"Bearer {_SENTINEL}"
    body = json.loads(outgoing.content)
    assert body["model"] == "judge-model-2026-01-01"
    assert body["temperature"] == 0.0
    assert body["max_tokens"] == 64
    assert body["seed"] == 3
    system, user = body["messages"]
    assert system == {
        "role": "system",
        "content": f"{_RUBRIC}\n\n{JUDGE_OUTPUT_CONTRACT}",
    }
    assert json.loads(user["content"]) == {
        "expected": "Paris",
        "input": {"prompt": "Capital of France?"},
        "outcome": "completed",
        "response": "Paris",
    }
    assert _SENTINEL not in repr(evaluator)


def test_refused_targets_and_missing_expectations_are_still_graded() -> None:
    seen: list[dict[str, object]] = []

    def handler(outgoing: httpx.Request) -> httpx.Response:
        seen.append(json.loads(json.loads(outgoing.content)["messages"][1]["content"]))
        return reply('{"score": 0}')

    result = grade(
        judge(handler),
        graded_case(expected=None),
        observation(None, TargetOutcome.REFUSED),
    )

    assert isinstance(result, ScoredObservation) and result.value == 0.0
    assert seen == [
        {
            "expected": None,
            "input": {"prompt": "Capital of France?"},
            "outcome": "refused",
            "response": None,
        }
    ]
    assert "seed" not in seen[0]


@mark.parametrize(
    ("content", "score"),
    [
        ('{"score": 1}', 1.0),
        ('  {"score": 0}  ', 0.0),
        ('```json\n{"score": 0.5}\n```', 0.5),
        ('```\n{"score": 0.25}\n```', 0.25),
    ],
)
def test_score_formats(content: str, score: float) -> None:
    result = grade(judge(lambda _: reply(content)))
    assert isinstance(result, ScoredObservation)
    assert result.value == score


@mark.parametrize(
    "content",
    [
        None,
        "",
        "1",
        "The score is 1",
        '{"score": 1.5}',
        '{"score": -0.1}',
        '{"score": true}',
        '{"score": "1"}',
        '{"grade": 1}',
        "[1]",
        '```json {"score": 1}```',
    ],
)
def test_unusable_scores_are_error_observations(content: object) -> None:
    result = grade(judge(lambda _: reply(content)))
    assert isinstance(result, ErrorObservation)
    assert result.error_code == "judge_invalid_score"
    assert result.message == "Model judge returned no valid score"


@mark.parametrize(
    "response",
    [
        reply(None, refusal="I won't grade this."),
        reply('{"score": 1}', finish_reason="content_filter"),
    ],
)
def test_judge_refusals_are_errors_without_refusal_text(
    response: httpx.Response,
) -> None:
    result = grade(judge(lambda _: response))
    assert isinstance(result, ErrorObservation)
    assert result.error_code == "judge_refused"
    assert "won't" not in result.model_dump_json()


def test_transport_failures_become_judge_error_codes(monkeypatch: MonkeyPatch) -> None:
    def status(code: int) -> Callable[[httpx.Request], httpx.Response]:
        return lambda _: httpx.Response(code, json={"error": {"message": _SENTINEL}})

    def timeout(_: httpx.Request) -> NoReturn:
        raise httpx.ReadTimeout("slow")

    cases: list[tuple[Callable[[httpx.Request], httpx.Response], str]] = [
        (status(429), "judge_rate_limited"),
        (status(503), "judge_unavailable"),
        (status(400), "judge_rejected"),
        (timeout, "judge_timeout"),
    ]
    for handler, code in cases:
        result = grade(judge(handler))
        assert isinstance(result, ErrorObservation)
        assert result.error_code == code
        assert result.message == "Model judge request failed"
        assert _SENTINEL not in result.model_dump_json()

    monkeypatch.delenv("JUDGE_API_KEY")
    result = grade(judge(lambda _: reply()))
    assert isinstance(result, ErrorObservation)
    assert result.error_code == "judge_authentication"


def test_identity_pins_the_grader_but_not_operations() -> None:
    def digest(**options: object) -> str | None:
        return judge(lambda _: reply(), **options).ref.digest

    base = digest()
    assert judge(lambda _: reply()).ref.kind is ArtifactKind.EVALUATOR
    for changed in (
        {"model": "judge-model-2026-02-01"},
        {"base_url": "https://other.example.test/v1"},
        {"rubric": "A different rubric."},
        {"metric": "judge.other"},
        {"temperature": 0.5},
        {"max_output_tokens": 32},
        {"seed": 1},
    ):
        assert digest(**changed) != base, changed
    for operational in (
        {"api_key_env": "OTHER_KEY"},
        {"timeout_seconds": 5.0},
        {"max_response_bytes": 1_024},
    ):
        assert digest(**operational) == base, operational


@mark.parametrize(
    ("options", "message"),
    [
        ({"rubric": ""}, "rubric"),
        ({"rubric": "x" * 32_001}, "rubric"),
        ({"metric": "1-starts-with-digit"}, "metric name"),
        ({"model": "bad model"}, "model name"),
        ({"temperature": 3}, "temperature"),
        ({"base_url": "http://judge.example.test/v1"}, "requires HTTPS"),
        ({"api_key_env": "lower"}, "environment name"),
    ],
)
def test_configuration_is_validated(options: dict[str, object], message: str) -> None:
    with raises(ValueError, match=message):
        judge(lambda _: reply(), **options)


def test_documented_example_rubric_builds_a_judge() -> None:
    from pathlib import Path

    rubric = (Path(__file__).parents[3] / "examples/model/judge-rubric.txt").read_text(
        encoding="utf-8"
    )
    evaluator = judge(lambda _: reply(), rubric=rubric)
    assert isinstance(grade(evaluator), ScoredObservation)
