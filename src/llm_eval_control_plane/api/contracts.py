"""Strict public request and redacted response contracts for API v1."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    JsonValue,
    SerializerFunctionWrapHandler,
    StrictBool,
    field_validator,
    model_serializer,
    model_validator,
)

from llm_eval_control_plane.adapters.scorers import BuiltInEvaluatorKind
from llm_eval_control_plane.domain.analytics import (
    DeltaDistribution,
    MeasurementDistribution,
    QuantileSummary,
    ReleaseDecisionDistributions,
    RunOperationalDistribution,
    ScoreDistribution,
    ScoreValueDistribution,
)
from llm_eval_control_plane.domain.artifacts import (
    ArtifactKind,
    ArtifactRef,
    Sha256Digest,
)
from llm_eval_control_plane.domain.canonical import CanonicalJson
from llm_eval_control_plane.domain.comparison import (
    AggregateComparison,
    CaseChange,
    ComparisonValueStatus,
    GateCaseComparison,
    GateResult,
    ReleaseStatus,
)
from llm_eval_control_plane.domain.control_plane import (
    DatasetListRecord,
    DatasetRecord,
    JobAttemptRecord,
    JobAttemptStatus,
    JobKind,
    JobRecord,
    JobStatus,
    ReleaseDecisionListRecord,
    ReleaseDecisionRecord,
    RunListRecord,
    RunRecord,
    SuiteDecisionHistoryRecord,
    SuiteListRecord,
    SuiteRecord,
    SuiteRunHistoryRecord,
    SuiteTargetGroupRecord,
    SuiteTargetPairGroupRecord,
)
from llm_eval_control_plane.domain.datasets import DatasetVersion, EvaluationCase
from llm_eval_control_plane.domain.evaluation import (
    EvaluationSpec,
    GateMinCases,
    MetricDirection,
    MetricGate,
    MetricName,
)
from llm_eval_control_plane.domain.results import (
    CaseResultStatus,
    ExecutionMode,
    RunStatus,
)
from llm_eval_control_plane.domain.suites import (
    EvaluationSuiteVersion,
    SuiteEvaluator,
    SuiteExecutionSettings,
)

_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"
_CASE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"
_SLICE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/=-]*$"

ArtifactNameInput = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=_NAME_PATTERN, strict=True),
]
PositiveIntInput = Annotated[int, Field(gt=0, strict=True)]
CaseIdInput = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=_CASE_ID_PATTERN, strict=True),
]
SliceInput = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=_SLICE_PATTERN, strict=True),
]
ScenarioOverridesInput = Annotated[
    dict[
        CaseIdInput,
        Literal[
            "echo",
            "malformed",
            "mismatch",
            "missing_usage",
            "offset",
            "raise",
            "refuse",
            "uppercase",
        ],
    ],
    Field(max_length=1_000),
]
RunIdInput = Annotated[
    str,
    Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
        strict=True,
    ),
]


class ApiModel(BaseModel):
    """Reject unknown public fields and keep serialization deterministic."""

    model_config = ConfigDict(extra="forbid", validate_default=True)


class EvaluationCaseInput(ApiModel):
    """Authoring-friendly case input; raw values never appear in responses."""

    schema_version: Literal["1"] = "1"
    case_id: CaseIdInput
    input: JsonValue = Field(repr=False)
    expected: JsonValue = Field(default=None, repr=False)
    expected_refusal: StrictBool = False
    expected_schema: JsonValue = Field(default=None, repr=False)
    numeric_tolerance: Annotated[FiniteFloat, Field(ge=0)] | None = None
    slices: Annotated[tuple[SliceInput, ...], Field(max_length=32)] = ()

    @field_validator("slices")
    @classmethod
    def validate_slices(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("slice labels must be unique")
        return tuple(sorted(value))

    def to_domain(self) -> EvaluationCase:
        expected = (
            CanonicalJson.from_value(self.expected)
            if "expected" in self.model_fields_set
            else None
        )
        return EvaluationCase(
            schema_version=self.schema_version,
            case_id=self.case_id,
            input=CanonicalJson.from_value(self.input),
            expected=expected,
            expected_refusal=self.expected_refusal,
            expected_schema=(
                None
                if self.expected_schema is None
                else CanonicalJson.from_value(self.expected_schema)
            ),
            numeric_tolerance=self.numeric_tolerance,
            slices=self.slices,
        )


class DatasetCreateRequest(ApiModel):
    name: ArtifactNameInput
    revision: PositiveIntInput
    cases: Annotated[
        tuple[EvaluationCaseInput, ...],
        Field(min_length=1, max_length=1_000),
    ]

    @model_validator(mode="after")
    def validate_unique_slices(self) -> Self:
        slices = {label for case in self.cases for label in case.slices}
        if len(slices) > 128:
            raise ValueError("dataset contains too many unique slices")
        return self

    def to_domain(self) -> DatasetVersion:
        return DatasetVersion.create(
            name=self.name,
            revision=self.revision,
            cases=tuple(case.to_domain() for case in self.cases),
        )


class DatasetResponse(ApiModel):
    schema_version: Literal["dataset-summary/v1"] = "dataset-summary/v1"
    name: str
    revision: int
    digest: str
    case_count: int
    created_at: datetime

    @classmethod
    def from_record(cls, record: DatasetRecord) -> Self:
        return cls(
            name=record.dataset.name,
            revision=record.dataset.revision,
            digest=record.dataset.digest,
            case_count=len(record.dataset.cases),
            created_at=record.created_at,
        )


class DatasetListItemResponse(ApiModel):
    schema_version: Literal["dataset-list-item/v1"] = "dataset-list-item/v1"
    name: str
    revision: int
    digest: str
    case_count: int
    created_at: datetime

    @classmethod
    def from_record(cls, record: DatasetListRecord) -> Self:
        return cls(**record.model_dump())


class DatasetPage(ApiModel):
    schema_version: Literal["dataset-page/v1"] = "dataset-page/v1"
    items: tuple[DatasetListItemResponse, ...]
    next_cursor: str | None = None


class RunCreateRequest(ApiModel):
    dataset_name: ArtifactNameInput
    dataset_revision: PositiveIntInput
    target_name: ArtifactNameInput = "fake/deterministic"
    target_revision: PositiveIntInput = 1
    adapter: Literal["deterministic_fake"] = "deterministic_fake"
    evaluators: Annotated[
        tuple[BuiltInEvaluatorKind, ...],
        Field(min_length=1, max_length=len(BuiltInEvaluatorKind)),
    ]
    scenario_overrides: ScenarioOverridesInput = Field(default_factory=dict)

    @field_validator("evaluators")
    @classmethod
    def validate_evaluators(
        cls,
        value: tuple[BuiltInEvaluatorKind, ...],
    ) -> tuple[BuiltInEvaluatorKind, ...]:
        if len(value) != len(set(value)):
            raise ValueError("evaluator kinds must be unique")
        return tuple(sorted(value, key=lambda item: item.value))


class SuiteRunCreateRequest(ApiModel):
    """Select a suite revision without permitting replacement evaluation policy."""

    suite_name: ArtifactNameInput
    suite_revision: PositiveIntInput
    target_name: ArtifactNameInput = "fake/deterministic"
    target_revision: PositiveIntInput = 1
    scenario_overrides: ScenarioOverridesInput = Field(default_factory=dict, repr=False)


class SuiteComparisonCreateRequest(ApiModel):
    suite_name: ArtifactNameInput
    suite_revision: PositiveIntInput
    baseline_run_id: RunIdInput
    candidate_run_id: RunIdInput


class JobResponse(ApiModel):
    schema_version: Literal["job/v2"] = "job/v2"
    job_id: str
    kind: JobKind
    status: JobStatus
    resource_id: str
    attempt_count: int
    max_attempts: int
    available_at: datetime
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: JobRecord) -> Self:
        return cls(
            job_id=record.job_id,
            kind=record.kind,
            status=record.status,
            resource_id=record.resource_id,
            attempt_count=record.attempt_count,
            max_attempts=record.max_attempts,
            available_at=record.available_at,
            error_code=record.error_code,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class JobPage(ApiModel):
    schema_version: Literal["job-page/v2"] = "job-page/v2"
    items: tuple[JobResponse, ...]
    next_cursor: str | None = None


class JobAttemptResponse(ApiModel):
    """Public attempt metadata with worker and lease identities excluded."""

    schema_version: Literal["job-attempt/v1"] = "job-attempt/v1"
    attempt_number: int
    status: JobAttemptStatus
    error_code: str | None = None
    started_at: datetime
    heartbeat_at: datetime
    lease_expires_at: datetime
    finished_at: datetime | None = None

    @classmethod
    def from_record(cls, record: JobAttemptRecord) -> Self:
        return cls(
            attempt_number=record.attempt_number,
            status=record.status,
            error_code=record.error_code,
            started_at=record.started_at,
            heartbeat_at=record.heartbeat_at,
            lease_expires_at=record.lease_expires_at,
            finished_at=record.finished_at,
        )


class JobAttemptListResponse(ApiModel):
    schema_version: Literal["job-attempt-list/v1"] = "job-attempt-list/v1"
    items: tuple[JobAttemptResponse, ...]


class JobCancellationRequest(ApiModel):
    """Strict empty command body reserved for future compatible versions."""


class MetricSummaryResponse(ApiModel):
    metric: MetricName
    evaluator: ArtifactRef
    attempted: int
    scored: int
    skipped: int
    errors: int
    mean: float | None = None


class CaseStatusCounts(ApiModel):
    completed: int
    completed_with_errors: int
    target_failed: int


class _SuiteEvidenceResponse(ApiModel):
    """Expose optional provenance without changing legacy response documents."""

    suite: ArtifactRef | None = None

    @model_serializer(mode="wrap")
    def serialize_evidence(  # type: ignore[no-untyped-def]
        self, handler: SerializerFunctionWrapHandler
    ):
        # A return annotation would replace the model's serialization JSON Schema.
        document: dict[str, object] = handler(self)
        if self.suite is None:
            document.pop("suite", None)
        return document


class RunResponse(_SuiteEvidenceResponse):
    schema_version: Literal["run-summary/v1"] = "run-summary/v1"
    run_id: str
    status: RunStatus
    execution_mode: ExecutionMode
    dataset: ArtifactRef
    target: ArtifactRef
    evaluators: tuple[ArtifactRef, ...]
    case_status_counts: CaseStatusCounts
    metrics: tuple[MetricSummaryResponse, ...]
    result_digest: str
    created_at: datetime

    @classmethod
    def from_record(cls, record: RunRecord) -> Self:
        result = record.result
        counts = dict.fromkeys(CaseResultStatus, 0)
        for case in result.cases:
            counts[case.status] += 1
        return cls(
            run_id=result.run_id,
            status=result.status,
            execution_mode=result.execution_mode,
            suite=result.suite,
            dataset=result.dataset,
            target=result.target,
            evaluators=result.evaluators,
            case_status_counts=CaseStatusCounts(
                completed=counts[CaseResultStatus.COMPLETED],
                completed_with_errors=counts[CaseResultStatus.COMPLETED_WITH_ERRORS],
                target_failed=counts[CaseResultStatus.TARGET_FAILED],
            ),
            metrics=tuple(
                MetricSummaryResponse.model_validate(summary.model_dump())
                for summary in result.metrics
            ),
            result_digest=result.result_digest,
            created_at=record.created_at,
        )


class RunListItemResponse(ApiModel):
    schema_version: Literal["run-list-item/v1"] = "run-list-item/v1"
    run_id: str
    status: RunStatus
    execution_mode: ExecutionMode
    dataset_name: str
    dataset_revision: int
    result_digest: str
    created_at: datetime

    @classmethod
    def from_record(cls, record: RunListRecord) -> Self:
        return cls(**record.model_dump())


class RunPage(ApiModel):
    schema_version: Literal["run-page/v1"] = "run-page/v1"
    items: tuple[RunListItemResponse, ...]
    next_cursor: str | None = None


class RunSubmissionResponse(ApiModel):
    schema_version: Literal["run-submission/v2"] = "run-submission/v2"
    job: JobResponse
    run: RunResponse | None = None


class ResolvedArtifactRefInput(ApiModel):
    """Public artifact reference that cannot omit its content identity."""

    kind: ArtifactKind
    name: ArtifactNameInput
    revision: PositiveIntInput
    digest: Sha256Digest

    def to_domain(self) -> ArtifactRef:
        return ArtifactRef.model_validate(self.model_dump())


class SuiteEvaluatorInput(ApiModel):
    executor_name: BuiltInEvaluatorKind
    artifact: ResolvedArtifactRefInput
    metrics: Annotated[tuple[MetricName, ...], Field(min_length=1, max_length=32)]

    def to_domain(self) -> SuiteEvaluator:
        return SuiteEvaluator(
            executor_name=self.executor_name.value,
            artifact=self.artifact.to_domain(),
            metrics=self.metrics,
        )


class SuiteExecutionInput(ApiModel):
    """Only the credential-free serial executor is exposed over HTTP."""

    adapter: Literal["deterministic_fake"] = "deterministic_fake"
    execution_mode: Literal["offline_mock"] = "offline_mock"
    case_order: Literal["case_id_ascending"] = "case_id_ascending"
    invocations_per_case: Annotated[int, Field(strict=True, ge=1, le=1)] = 1
    max_concurrency: Annotated[int, Field(strict=True, ge=1, le=1)] = 1

    def to_domain(self) -> SuiteExecutionSettings:
        return SuiteExecutionSettings.model_validate(self.model_dump())


class SuiteGateInput(ApiModel):
    metric: MetricName
    direction: MetricDirection
    threshold: Annotated[FiniteFloat, Field(strict=True)]
    allowed_regression: Annotated[FiniteFloat, Field(strict=True, ge=0)] = 0
    slice: SliceInput | None = None
    min_cases: GateMinCases | None = None

    def to_domain(self) -> MetricGate:
        return MetricGate.model_validate(self.model_dump())


class SuiteCreateRequest(ApiModel):
    """Explicit resolved dependencies; the server computes the canonical digest."""

    name: ArtifactNameInput
    revision: PositiveIntInput
    dataset: ResolvedArtifactRefInput
    evaluators: Annotated[
        tuple[SuiteEvaluatorInput, ...], Field(min_length=1, max_length=32)
    ]
    execution: SuiteExecutionInput = Field(default_factory=SuiteExecutionInput)
    slices: Annotated[tuple[SliceInput, ...], Field(max_length=128)] = ()
    gates: Annotated[tuple[SuiteGateInput, ...], Field(min_length=1, max_length=64)]

    def to_domain(self) -> EvaluationSuiteVersion:
        return EvaluationSuiteVersion.create(
            name=self.name,
            revision=self.revision,
            dataset=self.dataset.to_domain(),
            evaluators=tuple(item.to_domain() for item in self.evaluators),
            execution=self.execution.to_domain(),
            slices=self.slices,
            gates=tuple(gate.to_domain() for gate in self.gates),
        )


class SuiteEvaluatorResponse(ApiModel):
    executor_name: str
    artifact: ArtifactRef
    metrics: tuple[MetricName, ...]


class SuiteResponse(ApiModel):
    """Allowlisted protocol metadata, never a raw canonical document or payload."""

    schema_version: Literal["suite-summary/v1"] = "suite-summary/v1"
    name: str
    revision: int
    digest: str
    dataset: ArtifactRef
    evaluators: tuple[SuiteEvaluatorResponse, ...]
    execution: SuiteExecutionSettings
    slices: tuple[str, ...]
    gates: tuple[MetricGate, ...]
    created_at: datetime

    @classmethod
    def from_record(cls, record: SuiteRecord) -> Self:
        suite = record.suite
        return cls(
            name=suite.name,
            revision=suite.revision,
            digest=suite.digest,
            dataset=suite.dataset,
            evaluators=tuple(
                SuiteEvaluatorResponse(
                    executor_name=item.executor_name,
                    artifact=item.artifact,
                    metrics=item.metrics,
                )
                for item in suite.evaluators
            ),
            execution=suite.execution,
            slices=suite.slices,
            gates=suite.gates,
            created_at=record.created_at,
        )


class SuiteListItemResponse(ApiModel):
    schema_version: Literal["suite-list-item/v1"] = "suite-list-item/v1"
    name: str
    revision: int
    digest: str
    dataset_name: str
    dataset_revision: int
    evaluator_count: int
    metric_count: int
    slice_count: int
    gate_count: int
    execution_mode: ExecutionMode
    created_at: datetime

    @classmethod
    def from_record(cls, record: SuiteListRecord) -> Self:
        return cls(**record.model_dump())


class SuitePage(ApiModel):
    schema_version: Literal["suite-page/v1"] = "suite-page/v1"
    items: tuple[SuiteListItemResponse, ...]
    next_cursor: str | None = None


class SuiteRunHistoryItemResponse(ApiModel):
    schema_version: Literal["suite-run-history-item/v1"] = "suite-run-history-item/v1"
    run_id: str
    status: RunStatus
    execution_mode: ExecutionMode
    dataset_name: str
    dataset_revision: int
    result_digest: str
    created_at: datetime
    suite: ArtifactRef
    target: ArtifactRef

    @classmethod
    def from_record(cls, record: SuiteRunHistoryRecord) -> Self:
        return cls(**record.model_dump())


class SuiteRunHistoryPage(ApiModel):
    schema_version: Literal["suite-run-history-page/v1"] = "suite-run-history-page/v1"
    items: tuple[SuiteRunHistoryItemResponse, ...]
    next_cursor: str | None = None


class SuiteDecisionHistoryItemResponse(ApiModel):
    schema_version: Literal["suite-decision-history-item/v1"] = (
        "suite-decision-history-item/v1"
    )
    decision_id: str
    status: ReleaseStatus
    baseline_run_id: str
    candidate_run_id: str
    decision_digest: str
    created_at: datetime
    suite: ArtifactRef

    @classmethod
    def from_record(cls, record: SuiteDecisionHistoryRecord) -> Self:
        return cls(**record.model_dump())


class SuiteDecisionHistoryPage(ApiModel):
    schema_version: Literal["suite-decision-history-page/v1"] = (
        "suite-decision-history-page/v1"
    )
    items: tuple[SuiteDecisionHistoryItemResponse, ...]
    next_cursor: str | None = None


class SuiteTargetGroupResponse(ApiModel):
    schema_version: Literal["suite-target-group/v1"] = "suite-target-group/v1"
    suite: ArtifactRef
    target: ArtifactRef

    @classmethod
    def from_record(cls, record: SuiteTargetGroupRecord) -> Self:
        return cls(**record.model_dump())


class SuiteTargetGroupPage(ApiModel):
    schema_version: Literal["suite-target-group-page/v1"] = "suite-target-group-page/v1"
    items: tuple[SuiteTargetGroupResponse, ...]
    next_cursor: str | None = None


class SuiteTargetPairGroupResponse(ApiModel):
    schema_version: Literal["suite-target-pair-group/v1"] = "suite-target-pair-group/v1"
    suite: ArtifactRef
    baseline_target: ArtifactRef
    candidate_target: ArtifactRef

    @classmethod
    def from_record(cls, record: SuiteTargetPairGroupRecord) -> Self:
        return cls(**record.model_dump())


class SuiteTargetPairGroupPage(ApiModel):
    schema_version: Literal["suite-target-pair-group-page/v1"] = (
        "suite-target-pair-group-page/v1"
    )
    items: tuple[SuiteTargetPairGroupResponse, ...]
    next_cursor: str | None = None


class EvaluationSpecInput(ApiModel):
    """Public comparison policy over fully resolved immutable evidence."""

    schema_version: Literal["1"] = "1"
    name: ArtifactNameInput
    dataset: ResolvedArtifactRefInput
    candidate: ResolvedArtifactRefInput
    baseline: ResolvedArtifactRefInput
    gates: Annotated[
        tuple[MetricGate, ...],
        Field(min_length=1, max_length=64),
    ]

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        self.to_domain()
        return self

    def to_domain(self) -> EvaluationSpec:
        return EvaluationSpec(
            schema_version=self.schema_version,
            name=self.name,
            dataset=self.dataset.to_domain(),
            candidate=self.candidate.to_domain(),
            baseline=self.baseline.to_domain(),
            gates=self.gates,
        )


class ComparisonCreateRequest(ApiModel):
    dataset_name: ArtifactNameInput
    dataset_revision: PositiveIntInput
    baseline_run_id: Annotated[
        str,
        Field(
            min_length=1,
            max_length=128,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
            strict=True,
        ),
    ]
    candidate_run_id: Annotated[
        str,
        Field(
            min_length=1,
            max_length=128,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
            strict=True,
        ),
    ]
    spec: EvaluationSpecInput


class ReleaseDecisionResponse(_SuiteEvidenceResponse):
    schema_version: Literal["release-decision-summary/v1"] = (
        "release-decision-summary/v1"
    )
    decision_id: str
    status: ReleaseStatus
    spec_name: str
    execution_mode: ExecutionMode
    dataset: ArtifactRef
    baseline: ArtifactRef
    candidate: ArtifactRef
    baseline_run_id: str
    candidate_run_id: str
    baseline_result_digest: str
    candidate_result_digest: str
    aggregates: tuple[AggregateComparison, ...]
    gates: tuple[GateResult, ...]
    decision_digest: str
    created_at: datetime

    @classmethod
    def from_record(cls, record: ReleaseDecisionRecord) -> Self:
        decision = record.decision
        return cls(
            decision_id=record.decision_id,
            status=decision.status,
            spec_name=decision.spec_name,
            execution_mode=decision.execution_mode,
            suite=decision.suite,
            dataset=decision.dataset,
            baseline=decision.baseline,
            candidate=decision.candidate,
            baseline_run_id=decision.baseline_run_id,
            candidate_run_id=decision.candidate_run_id,
            baseline_result_digest=decision.baseline_result_digest,
            candidate_result_digest=decision.candidate_result_digest,
            aggregates=decision.aggregates,
            gates=decision.gates,
            decision_digest=decision.decision_digest,
            created_at=record.created_at,
        )


class ReleaseDecisionListItemResponse(ApiModel):
    schema_version: Literal["release-decision-list-item/v1"] = (
        "release-decision-list-item/v1"
    )
    decision_id: str
    status: ReleaseStatus
    baseline_run_id: str
    candidate_run_id: str
    decision_digest: str
    created_at: datetime

    @classmethod
    def from_record(cls, record: ReleaseDecisionListRecord) -> Self:
        return cls(**record.model_dump())


class ComparisonValueResponse(ApiModel):
    """One redacted score state with no evaluator reason or raw evidence."""

    status: ComparisonValueStatus
    value: FiniteFloat | None = None


class ReleaseDecisionCaseResponse(ApiModel):
    """Allowlisted case-level scoring evidence for authorized dashboard reads."""

    schema_version: Literal["release-decision-case/v1"] = "release-decision-case/v1"
    case_id: str
    metric: MetricName
    gate_slice: str | None = None
    slices: tuple[str, ...]
    baseline: ComparisonValueResponse
    candidate: ComparisonValueResponse
    delta: FiniteFloat | None = None
    baseline_passed: bool | None = None
    candidate_passed: bool | None = None
    change: CaseChange

    @classmethod
    def from_comparison(cls, comparison: GateCaseComparison) -> Self:
        return cls(
            case_id=comparison.case_id,
            metric=comparison.metric,
            gate_slice=comparison.slice,
            slices=comparison.slices,
            baseline=ComparisonValueResponse(
                status=comparison.baseline.status,
                value=comparison.baseline.value,
            ),
            candidate=ComparisonValueResponse(
                status=comparison.candidate.status,
                value=comparison.candidate.value,
            ),
            delta=comparison.delta,
            baseline_passed=comparison.baseline_passed,
            candidate_passed=comparison.candidate_passed,
            change=comparison.change,
        )


class ReleaseDecisionCasePage(ApiModel):
    schema_version: Literal["release-decision-case-page/v1"] = (
        "release-decision-case-page/v1"
    )
    decision_id: str
    items: tuple[ReleaseDecisionCaseResponse, ...]
    next_cursor: str | None = None


class QuantileSummaryResponse(ApiModel):
    sample_count: int
    small_sample: bool
    suppressed: bool
    minimum: float | None = None
    p50: float | None = None
    p95: float | None = None
    maximum: float | None = None
    mean: float | None = None

    @classmethod
    def from_summary(cls, summary: QuantileSummary) -> Self:
        return cls(
            sample_count=summary.sample_count,
            small_sample=summary.small_sample,
            suppressed=summary.suppressed,
            minimum=summary.minimum,
            p50=summary.p50,
            p95=summary.p95,
            maximum=summary.maximum,
            mean=summary.mean,
        )


class ScoreValueDistributionResponse(ApiModel):
    attempted: int
    scored: int
    skipped: int
    errors: int
    statistics: QuantileSummaryResponse

    @classmethod
    def from_distribution(cls, distribution: ScoreValueDistribution) -> Self:
        return cls(
            attempted=distribution.attempted,
            scored=distribution.scored,
            skipped=distribution.skipped,
            errors=distribution.errors,
            statistics=QuantileSummaryResponse.from_summary(distribution.statistics),
        )


class DeltaDistributionResponse(ApiModel):
    attempted: int
    compared: int
    incomparable: int
    statistics: QuantileSummaryResponse

    @classmethod
    def from_distribution(cls, distribution: DeltaDistribution) -> Self:
        return cls(
            attempted=distribution.attempted,
            compared=distribution.compared,
            incomparable=distribution.incomparable,
            statistics=QuantileSummaryResponse.from_summary(distribution.statistics),
        )


class ScoreDistributionResponse(ApiModel):
    metric: MetricName
    gate_slice: str | None = None
    baseline: ScoreValueDistributionResponse
    candidate: ScoreValueDistributionResponse
    delta: DeltaDistributionResponse

    @classmethod
    def from_distribution(cls, distribution: ScoreDistribution) -> Self:
        return cls(
            metric=distribution.metric,
            gate_slice=distribution.gate_slice,
            baseline=ScoreValueDistributionResponse.from_distribution(
                distribution.baseline
            ),
            candidate=ScoreValueDistributionResponse.from_distribution(
                distribution.candidate
            ),
            delta=DeltaDistributionResponse.from_distribution(distribution.delta),
        )


class MeasurementDistributionResponse(ApiModel):
    attempted: int
    measured: int
    unavailable: int
    target_failures: int
    statistics: QuantileSummaryResponse

    @classmethod
    def from_distribution(cls, distribution: MeasurementDistribution) -> Self:
        return cls(
            attempted=distribution.attempted,
            measured=distribution.measured,
            unavailable=distribution.unavailable,
            target_failures=distribution.target_failures,
            statistics=QuantileSummaryResponse.from_summary(distribution.statistics),
        )


class RunOperationalDistributionResponse(ApiModel):
    role: Literal["baseline", "candidate"]
    run_id: str
    execution_mode: ExecutionMode
    simulated: bool
    latency_ms: MeasurementDistributionResponse
    input_units: MeasurementDistributionResponse
    output_units: MeasurementDistributionResponse
    total_units: MeasurementDistributionResponse

    @classmethod
    def from_distribution(cls, distribution: RunOperationalDistribution) -> Self:
        return cls(
            role=distribution.role,
            run_id=distribution.run_id,
            execution_mode=distribution.execution_mode,
            simulated=distribution.execution_mode is not ExecutionMode.LIVE,
            latency_ms=MeasurementDistributionResponse.from_distribution(
                distribution.latency_ms
            ),
            input_units=MeasurementDistributionResponse.from_distribution(
                distribution.input_units
            ),
            output_units=MeasurementDistributionResponse.from_distribution(
                distribution.output_units
            ),
            total_units=MeasurementDistributionResponse.from_distribution(
                distribution.total_units
            ),
        )


class ReleaseDecisionDistributionsResponse(ApiModel):
    schema_version: Literal["release-decision-distributions/v1"] = (
        "release-decision-distributions/v1"
    )
    decision_id: str
    score: ScoreDistributionResponse
    baseline: RunOperationalDistributionResponse
    candidate: RunOperationalDistributionResponse

    @classmethod
    def from_distributions(cls, distributions: ReleaseDecisionDistributions) -> Self:
        return cls(
            decision_id=distributions.decision_id,
            score=ScoreDistributionResponse.from_distribution(distributions.score),
            baseline=RunOperationalDistributionResponse.from_distribution(
                distributions.baseline
            ),
            candidate=RunOperationalDistributionResponse.from_distribution(
                distributions.candidate
            ),
        )


class ReleaseDecisionPage(ApiModel):
    schema_version: Literal["release-decision-page/v1"] = "release-decision-page/v1"
    items: tuple[ReleaseDecisionListItemResponse, ...]
    next_cursor: str | None = None


class ComparisonSubmissionResponse(ApiModel):
    schema_version: Literal["comparison-submission/v2"] = "comparison-submission/v2"
    job: JobResponse
    decision: ReleaseDecisionResponse | None = None


class ErrorDetail(ApiModel):
    location: tuple[str | int, ...]
    type: str


class ApiError(ApiModel):
    code: str
    message: str
    request_id: str
    details: tuple[ErrorDetail, ...] = ()


class ApiErrorDocument(ApiModel):
    schema_version: Literal["api-error/v1"] = "api-error/v1"
    error: ApiError


class HealthResponse(ApiModel):
    schema_version: Literal["health/v1"] = "health/v1"
    status: Literal["ok", "unavailable"]


__all__ = [
    "ApiErrorDocument",
    "ComparisonCreateRequest",
    "ComparisonSubmissionResponse",
    "DatasetCreateRequest",
    "DatasetListItemResponse",
    "DatasetPage",
    "DatasetResponse",
    "ErrorDetail",
    "EvaluationSpecInput",
    "HealthResponse",
    "JobAttemptListResponse",
    "JobAttemptResponse",
    "JobCancellationRequest",
    "JobPage",
    "JobResponse",
    "ReleaseDecisionCasePage",
    "ReleaseDecisionCaseResponse",
    "ReleaseDecisionDistributionsResponse",
    "ReleaseDecisionListItemResponse",
    "ReleaseDecisionPage",
    "ReleaseDecisionResponse",
    "ResolvedArtifactRefInput",
    "RunCreateRequest",
    "RunListItemResponse",
    "RunPage",
    "RunResponse",
    "RunSubmissionResponse",
    "SuiteComparisonCreateRequest",
    "SuiteCreateRequest",
    "SuiteDecisionHistoryItemResponse",
    "SuiteDecisionHistoryPage",
    "SuiteListItemResponse",
    "SuitePage",
    "SuiteResponse",
    "SuiteRunCreateRequest",
    "SuiteRunHistoryItemResponse",
    "SuiteRunHistoryPage",
    "SuiteTargetGroupPage",
    "SuiteTargetGroupResponse",
    "SuiteTargetPairGroupPage",
    "SuiteTargetPairGroupResponse",
]
