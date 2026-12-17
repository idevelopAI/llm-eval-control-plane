"""Contracts for reproducible evaluation specifications and release gates."""

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    Field,
    FiniteFloat,
    NonNegativeFloat,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from llm_eval_control_plane.domain.artifacts import (
    ArtifactKind,
    ArtifactName,
    ArtifactRef,
)
from llm_eval_control_plane.domain.datasets import SliceLabel
from llm_eval_control_plane.domain.models import FrozenModel

MAX_GATE_MIN_CASES = 1_000
"""Matches the dataset case bound; a larger floor could never be met."""

GateMinCases = Annotated[int, Field(strict=True, ge=1, le=MAX_GATE_MIN_CASES)]

MetricName = Annotated[
    str,
    Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z][A-Za-z0-9._:/-]*$",
    ),
]


class MetricDirection(StrEnum):
    """Whether a metric improves as its value rises or falls."""

    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"


class MetricGate(FrozenModel):
    """Deterministic acceptance rule for one aggregate metric."""

    metric: MetricName
    slice: SliceLabel | None = None
    direction: MetricDirection
    threshold: FiniteFloat
    allowed_regression: NonNegativeFloat = 0.0
    min_cases: GateMinCases | None = None

    # A return annotation would replace the model's serialization JSON Schema.
    @model_serializer(mode="wrap")
    def serialize_gate(  # type: ignore[no-untyped-def]
        self, handler: SerializerFunctionWrapHandler
    ):
        """Keep historical gate documents byte-compatible without a case floor."""
        record: dict[str, object] = handler(self)
        if self.min_cases is None:
            record.pop("min_cases", None)
        return record


class EvaluationSpec(FrozenModel):
    """Resolved inputs and release criteria for a future evaluation run."""

    schema_version: Literal["1"] = "1"
    name: ArtifactName
    dataset: ArtifactRef
    candidate: ArtifactRef
    baseline: ArtifactRef | None = None
    gates: Annotated[tuple[MetricGate, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        """Enforce artifact roles and unambiguous gate definitions."""
        if self.dataset.kind is not ArtifactKind.DATASET:
            raise ValueError("dataset must reference a dataset artifact")
        if self.candidate.kind is not ArtifactKind.TARGET:
            raise ValueError("candidate must reference a target artifact")
        if self.baseline is not None:
            if self.baseline.kind is not ArtifactKind.TARGET:
                raise ValueError("baseline must reference a target artifact")
            if self.baseline.logical_key == self.candidate.logical_key:
                raise ValueError("baseline and candidate must be different revisions")

        gate_keys = [(gate.metric, gate.slice) for gate in self.gates]
        if len(gate_keys) != len(set(gate_keys)):
            raise ValueError("gate metric and slice combinations must be unique")
        return self
