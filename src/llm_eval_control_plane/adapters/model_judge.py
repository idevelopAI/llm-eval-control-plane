"""Opt-in evaluator that asks a pinned model to grade each target reply.

The judge model, endpoint, rubric text, output contract, metric name, and
sampling settings are all part of the evaluator digest, so a run's evidence
names exactly which grader produced its scores. Judge replies are reduced to a
single score; the judge's explanation, request IDs, and error bodies are never
stored.
"""

from __future__ import annotations

from typing import Final

import httpx
from pydantic import TypeAdapter, ValidationError

from llm_eval_control_plane.adapters.openai_compatible import (
    HARD_MAX_RESPONSE_BYTES,
    MAX_MESSAGE_CHARS,
    ChatCompletionsClient,
    validated_model_settings,
)
from llm_eval_control_plane.application import TargetInvocationError
from llm_eval_control_plane.domain import (
    ArtifactKind,
    ArtifactRef,
    ErrorObservation,
    EvaluationCase,
    ScoredObservation,
    TargetObservation,
    sha256_digest,
)
from llm_eval_control_plane.domain.canonical import (
    CanonicalJsonError,
    JsonValue,
    canonical_json_bytes,
    parse_json,
)
from llm_eval_control_plane.domain.evaluation import MetricName
from llm_eval_control_plane.domain.execution import MetricObservation

JUDGE_OUTPUT_CONTRACT: Final = (
    "Grade the response using the rubric above. The user message is a JSON "
    'object with the case "input", the reviewed "expected" answer (or null), '
    'the target\'s "response", and its "outcome". Reply with only a JSON '
    'object of the form {"score": S}, where S is a number from 0 to 1.'
)
_METRIC_ADAPTER = TypeAdapter(MetricName)


class ModelJudgeEvaluator:
    """Score each completed target reply with one rubric and one judge model."""

    requires_live: Final = True
    _CONTRACT_VERSION: Final = "model-judge/v1"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        rubric: str,
        metric: str = "judge.score",
        api_key_env: str | None = None,
        temperature: float = 0.0,
        max_output_tokens: int = 256,
        seed: int | None = None,
        name: str = "judge/rubric",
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
        if not isinstance(rubric, str) or not 1 <= len(rubric) <= MAX_MESSAGE_CHARS:
            raise ValueError("judge rubric must be 1 to 32,000 characters")
        try:
            validated_metric = _METRIC_ADAPTER.validate_python(metric, strict=True)
        except ValidationError:
            raise ValueError("judge metric name is invalid") from None

        self._client = client
        self._model = model
        self._system_prompt = f"{rubric}\n\n{JUDGE_OUTPUT_CONTRACT}"
        self._metric = validated_metric
        self._temperature = float(temperature)
        self._max_output_tokens = max_output_tokens
        self._seed = seed
        self._ref = ArtifactRef(
            kind=ArtifactKind.EVALUATOR,
            name=name,
            revision=revision,
            digest=sha256_digest(
                {
                    "contract": self._CONTRACT_VERSION,
                    "endpoint": str(client.endpoint),
                    "max_output_tokens": max_output_tokens,
                    "metric": validated_metric,
                    "model": model,
                    "output_contract": JUDGE_OUTPUT_CONTRACT,
                    "rubric": rubric,
                    "seed": seed,
                    "temperature": self._temperature,
                }
            ),
        )

    @property
    def ref(self) -> ArtifactRef:
        return self._ref

    @property
    def metric_names(self) -> tuple[MetricName, ...]:
        return (self._metric,)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(ref={self._ref!r}, "
            f"endpoint={str(self._client.endpoint)!r}, model={self._model!r}, "
            f"api_key_env={self._client.api_key_env!r})"
        )

    async def evaluate(
        self, case: EvaluationCase, target: TargetObservation
    ) -> tuple[MetricObservation, ...]:
        try:
            reply = await self._client.complete(self._request_body(case, target))
        except TargetInvocationError as error:
            reason = error.code.value.removeprefix("target_")
            return (self._error(f"judge_{reason}", "Model judge request failed"),)
        if reply.refusal or reply.finish_reason == "content_filter":
            return (self._error("judge_refused", "Model judge refused to grade"),)
        score = _parse_score(reply.content)
        if score is None:
            return (
                self._error(
                    "judge_invalid_score", "Model judge returned no valid score"
                ),
            )
        return (
            ScoredObservation(
                metric=self._metric,
                evaluator=self._ref,
                value=score,
                reason_code="judge_scored",
            ),
        )

    def _request_body(
        self, case: EvaluationCase, target: TargetObservation
    ) -> dict[str, JsonValue]:
        graded: dict[str, JsonValue] = {
            "expected": None if case.expected is None else case.expected.to_value(),
            "input": case.input.to_value(),
            "outcome": target.response.outcome.value,
            "response": target.response.output.to_value(),
        }
        body: dict[str, JsonValue] = {
            "max_tokens": self._max_output_tokens,
            "messages": [
                {"role": "system", "content": self._system_prompt},
                {
                    "role": "user",
                    "content": canonical_json_bytes(graded).decode("utf-8"),
                },
            ],
            "model": self._model,
            "stream": False,
            "temperature": self._temperature,
        }
        if self._seed is not None:
            body["seed"] = self._seed
        return body

    def _error(self, code: str, message: str) -> MetricObservation:
        return ErrorObservation(
            metric=self._metric,
            evaluator=self._ref,
            error_code=code,
            message=message,
        )


def _parse_score(content: str | None) -> float | None:
    """Read ``{"score": S}`` with S in [0, 1], tolerating one code fence."""
    if content is None:
        return None
    text = content.strip()
    if text.startswith("```") and text.endswith("```") and "\n" in text:
        text = text[text.index("\n") + 1 : -3].strip()
    try:
        value = parse_json(text)
    except CanonicalJsonError:
        return None
    if not isinstance(value, dict):
        return None
    score = value.get("score")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return None
    if not 0 <= score <= 1:
        return None
    return float(score)
