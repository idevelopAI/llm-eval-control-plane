import asyncio
from collections.abc import Iterator

from pytest import mark, raises

from llm_eval_control_plane.adapters import (
    BuiltInEvaluatorKind,
    DeterministicFakeTarget,
    build_evaluators,
)
from llm_eval_control_plane.application import (
    InProcessRunner,
    RunnerConfigurationError,
    TargetInvocationError,
)
from llm_eval_control_plane.domain import (
    ArtifactKind,
    ArtifactRef,
    CanonicalJson,
    CaseResultStatus,
    DatasetVersion,
    EvaluationCase,
    EvaluationSuiteVersion,
    ExecutionFailure,
    ExecutionMode,
    FailureCode,
    MetricDirection,
    MetricGate,
    RunResult,
    RunStatus,
    ScoredObservation,
    SuiteEvaluator,
    SuiteExecutionSettings,
    TargetObservation,
    sha256_digest,
)
from llm_eval_control_plane.domain.evaluation import MetricName
from llm_eval_control_plane.domain.execution import MetricObservation


class SequenceClock:
    def __init__(self, values: tuple[float, ...]) -> None:
        self._values: Iterator[float] = iter(values)

    def __call__(self) -> float:
        return next(self._values)


def case(case_id: str, scenario: str, **values: object) -> EvaluationCase:
    expected = values.pop("expected", values.get("value", "answer"))
    return EvaluationCase(
        case_id=case_id,
        input=CanonicalJson.from_value({"scenario": scenario, **values}),
        expected=CanonicalJson.from_value(expected),
    )


def dataset(*cases: EvaluationCase) -> DatasetVersion:
    return DatasetVersion.create(name="fixture", revision=1, cases=tuple(cases))


def execute(
    *,
    dataset_version: DatasetVersion,
    target: object | None = None,
    evaluators: object | None = None,
    clock: SequenceClock | None = None,
    run_id: str = "test-run",
    execution_mode: ExecutionMode = ExecutionMode.OFFLINE_DETERMINISTIC_FIXTURE,
    suite: EvaluationSuiteVersion | None = None,
) -> RunResult:
    selected_target = DeterministicFakeTarget() if target is None else target
    selected_evaluators = (
        build_evaluators(
            (
                BuiltInEvaluatorKind.EXACT_MATCH,
                BuiltInEvaluatorKind.LATENCY,
            )
        )
        if evaluators is None
        else evaluators
    )
    runner = InProcessRunner(clock=clock or SequenceClock((0.0, 0.005) * 100))
    return asyncio.run(
        runner.run(
            run_id=run_id,
            dataset=dataset_version,
            target=selected_target,  # type: ignore[arg-type]
            evaluators=selected_evaluators,  # type: ignore[arg-type]
            execution_mode=execution_mode,
            suite=suite,
        )
    )


def test_runner_executes_sorted_cases_once_and_aggregates_metrics() -> None:
    target = DeterministicFakeTarget()
    result = execute(
        dataset_version=dataset(
            case("case-b", "mismatch", actual="wrong", expected="answer"),
            case("case-a", "echo", value="answer"),
        ),
        target=target,
        clock=SequenceClock((0.0, 0.005, 1.0, 1.010)),
    )

    assert result.status is RunStatus.COMPLETED
    assert [item.case_id for item in result.cases] == ["case-a", "case-b"]
    assert target.invocations == ("case-a", "case-b")
    summaries = {summary.metric: summary for summary in result.metrics}
    assert summaries["quality.exact_match"].mean == 0.5
    assert summaries["quality.exact_match"].scored == 2
    assert summaries["performance.latency_ms"].mean == 7.5
    assert result.result_digest.startswith("sha256:")
    assert result.suite is None


def runner_suite(
    dataset_version: DatasetVersion, *, drift: str | None = None
) -> EvaluationSuiteVersion:
    evaluator = build_evaluators((BuiltInEvaluatorKind.EXACT_MATCH,))[0]
    evaluator_ref = evaluator.ref
    if drift == "evaluator":
        evaluator_ref = evaluator_ref.model_copy(
            update={"digest": sha256_digest({"changed": True})}
        )
    return EvaluationSuiteVersion.create(
        name="runner-suite",
        revision=1,
        dataset=(
            dataset_version.artifact_ref.model_copy(update={"revision": 2})
            if drift == "dataset"
            else dataset_version.artifact_ref
        ),
        evaluators=(
            SuiteEvaluator(
                executor_name="exact_match",
                artifact=evaluator_ref,
                metrics=(
                    (*evaluator.metric_names, "quality.extra")
                    if drift == "metrics"
                    else evaluator.metric_names
                ),
            ),
        ),
        slices=("language/missing",) if drift == "slices" else (),
        execution=SuiteExecutionSettings(
            adapter="deterministic_fake",
            execution_mode=(
                ExecutionMode.OFFLINE_MOCK
                if drift == "mode"
                else ExecutionMode.OFFLINE_DETERMINISTIC_FIXTURE
            ),
        ),
        gates=(
            MetricGate(
                metric="quality.exact_match",
                direction=MetricDirection.HIGHER_IS_BETTER,
                threshold=1.0,
                allowed_regression=0.0,
            ),
        ),
    )


def test_runner_pins_suite_to_complete_evidence() -> None:
    dataset_version = dataset(case("case-a", "echo", value="answer"))
    suite = runner_suite(dataset_version)
    target = DeterministicFakeTarget()
    result = execute(
        dataset_version=dataset_version,
        target=target,
        evaluators=build_evaluators((BuiltInEvaluatorKind.EXACT_MATCH,)),
        suite=suite,
    )

    assert target.invocations == ("case-a",)
    assert result.suite == suite.artifact_ref
    assert result.evaluators == suite.evaluator_refs
    legacy = execute(
        dataset_version=dataset_version,
        evaluators=build_evaluators((BuiltInEvaluatorKind.EXACT_MATCH,)),
    )
    assert result.cases == legacy.cases
    assert result.result_digest != legacy.result_digest


@mark.parametrize("drift", ["dataset", "evaluator", "metrics", "mode", "slices"])
def test_runner_rejects_suite_drift_before_target_invocation(drift: str) -> None:
    dataset_version = dataset(case("case-a", "echo", value="answer"))
    target = DeterministicFakeTarget()

    with raises(RunnerConfigurationError, match="suite"):
        execute(
            dataset_version=dataset_version,
            target=target,
            evaluators=build_evaluators((BuiltInEvaluatorKind.EXACT_MATCH,)),
            suite=runner_suite(dataset_version, drift=drift),
        )

    assert target.invocations == ()


@mark.parametrize("scenario", ["malformed", "missing_usage"])
def test_runner_persists_sanitized_invalid_target_output_and_continues(
    scenario: str,
) -> None:
    result = execute(
        dataset_version=dataset(
            case("case-a", scenario),
            case("case-b", "echo", value="answer"),
        ),
        clock=SequenceClock((0.0, 0.001, 1.0, 1.001)),
    )

    failed = result.cases[0]
    assert failed.status is CaseResultStatus.TARGET_FAILED
    assert failed.target_failure is not None
    assert failed.target_failure.code is FailureCode.INVALID_TARGET_OUTPUT
    assert failed.target_failure.latency_ms == 1.0
    assert "private-sentinel" not in failed.model_dump_json()
    assert result.cases[1].status is CaseResultStatus.COMPLETED
    assert all(summary.errors == 1 for summary in result.metrics)


def test_runner_sanitizes_target_exceptions_and_keeps_elapsed_time() -> None:
    result = execute(
        dataset_version=dataset(
            case("case-a", "raise"),
            case("case-b", "echo", value="answer"),
        ),
        clock=SequenceClock((0.0, 0.002, 1.0, 1.003)),
    )

    failure = result.cases[0].target_failure
    assert failure is not None
    assert failure.code is FailureCode.TARGET_EXCEPTION
    assert failure.message == "Target raised an exception"
    assert failure.latency_ms == 2.0
    assert result.status is RunStatus.COMPLETED_WITH_FAILURES


class UnavailableTarget(DeterministicFakeTarget):
    async def invoke(self, request: object) -> object:
        del request
        raise TargetInvocationError(
            code=FailureCode.TARGET_UNAVAILABLE,
            retryable=True,
        )


def test_runner_persists_typed_target_failures_without_provider_details() -> None:
    result = execute(
        dataset_version=dataset(case("case-a", "echo", value="answer")),
        target=UnavailableTarget(),
        execution_mode=ExecutionMode.LIVE,
        clock=SequenceClock((0.0, 0.025)),
    )

    failure = result.cases[0].target_failure
    assert failure is not None
    assert failure.code is FailureCode.TARGET_UNAVAILABLE
    assert failure.message == "Target was unavailable"
    assert failure.retryable is True
    assert failure.latency_ms == 25.0
    assert result.execution_mode is ExecutionMode.LIVE


def test_target_invocation_error_rejects_non_transport_codes() -> None:
    with raises(ValueError, match="target transport code"):
        TargetInvocationError(
            code=FailureCode.EVALUATOR_EXCEPTION,
            retryable=False,
        )


class BrokenEvaluator:
    def __init__(
        self,
        mode: str,
        *,
        name: str = "broken",
        metric: str = "quality.broken",
        metrics: tuple[str, ...] | None = None,
    ) -> None:
        self.mode = mode
        self.metrics = (metric,) if metrics is None else metrics
        self._ref = ArtifactRef(
            kind=ArtifactKind.EVALUATOR,
            name=name,
            revision=1,
            digest=sha256_digest({"mode": mode, "name": name}),
        )

    @property
    def ref(self) -> ArtifactRef:
        return self._ref

    @property
    def metric_names(self) -> tuple[MetricName, ...]:
        return self.metrics

    def evaluate(
        self, case: EvaluationCase, target: TargetObservation
    ) -> tuple[MetricObservation, ...]:
        del case, target
        if self.mode == "raise":
            raise RuntimeError("private-sentinel")
        if self.mode == "wrong_metric":
            return (
                ScoredObservation(
                    metric="quality.wrong",
                    evaluator=self.ref,
                    value=1.0,
                    reason_code="observed",
                ),
            )
        if self.mode == "wrong_ref":
            return (
                ScoredObservation(
                    metric=self.metric_names[0],
                    evaluator=ArtifactRef(
                        kind=ArtifactKind.EVALUATOR,
                        name="different",
                        revision=1,
                        digest=sha256_digest({"different": True}),
                    ),
                    value=1.0,
                    reason_code="observed",
                ),
            )
        return ("invalid",)  # type: ignore[return-value]


class ReverseMetricEvaluator:
    def __init__(self) -> None:
        self._ref = ArtifactRef(
            kind=ArtifactKind.EVALUATOR,
            name="reverse-metric",
            revision=1,
            digest=sha256_digest({"evaluator": "reverse-metric"}),
        )

    @property
    def ref(self) -> ArtifactRef:
        return self._ref

    @property
    def metric_names(self) -> tuple[MetricName, ...]:
        return ("quality.alpha", "quality.zeta")

    def evaluate(
        self, case: EvaluationCase, target: TargetObservation
    ) -> tuple[MetricObservation, ...]:
        del case, target
        return tuple(
            ScoredObservation(
                metric=metric,
                evaluator=self.ref,
                value=1.0,
                reason_code="observed",
            )
            for metric in reversed(self.metric_names)
        )


def test_runner_canonicalizes_multi_metric_evaluator_output() -> None:
    result = execute(
        dataset_version=dataset(case("case-a", "echo", value="answer")),
        evaluators=(ReverseMetricEvaluator(),),
        clock=SequenceClock((0.0, 0.001)),
    )

    assert [item.metric for item in result.cases[0].observations] == [
        "quality.alpha",
        "quality.zeta",
    ]


@mark.parametrize(
    ("mode", "expected_code"),
    [
        ("raise", FailureCode.EVALUATOR_EXCEPTION),
        ("wrong_metric", FailureCode.INVALID_EVALUATOR_OUTPUT),
        ("wrong_ref", FailureCode.INVALID_EVALUATOR_OUTPUT),
        ("invalid", FailureCode.INVALID_EVALUATOR_OUTPUT),
    ],
)
def test_runner_sanitizes_evaluator_failures(
    mode: str, expected_code: FailureCode
) -> None:
    good = build_evaluators((BuiltInEvaluatorKind.EXACT_MATCH,))[0]
    result = execute(
        dataset_version=dataset(case("case-a", "echo", value="answer")),
        evaluators=(BrokenEvaluator(mode), good),
        clock=SequenceClock((0.0, 0.001)),
    )

    item = result.cases[0]
    assert item.status is CaseResultStatus.COMPLETED_WITH_ERRORS
    assert len(item.evaluator_failures) == 1
    failure: ExecutionFailure = item.evaluator_failures[0]
    assert failure.code is expected_code
    assert "private-sentinel" not in failure.model_dump_json()
    summaries = {summary.metric: summary for summary in result.metrics}
    assert summaries["quality.broken"].errors == 1
    assert summaries["quality.exact_match"].mean == 1.0


class InvalidPlanTarget(DeterministicFakeTarget):
    def __init__(self, ref: ArtifactRef) -> None:
        super().__init__()
        self._ref = ref


def invalid_ref(kind: ArtifactKind, *, resolved: bool = True) -> ArtifactRef:
    return ArtifactRef(
        kind=kind,
        name="invalid",
        revision=1,
        digest="sha256:" + "a" * 64 if resolved else None,
    )


@mark.parametrize(
    "target_ref",
    [
        invalid_ref(ArtifactKind.DATASET),
        invalid_ref(ArtifactKind.TARGET, resolved=False),
    ],
)
def test_runner_rejects_unresolved_or_wrong_target_plan(
    target_ref: ArtifactRef,
) -> None:
    with raises(RunnerConfigurationError, match="resolved target"):
        execute(
            dataset_version=dataset(case("case-a", "echo", value="answer")),
            target=InvalidPlanTarget(target_ref),
        )


def test_runner_rejects_missing_duplicate_and_overlapping_evaluators() -> None:
    fixture = dataset(case("case-a", "echo", value="answer"))
    exact = build_evaluators((BuiltInEvaluatorKind.EXACT_MATCH,))[0]

    with raises(RunnerConfigurationError, match="at least one"):
        execute(dataset_version=fixture, evaluators=())
    with raises(RunnerConfigurationError, match="references must be unique"):
        execute(dataset_version=fixture, evaluators=(exact, exact))
    with raises(RunnerConfigurationError, match="metric names must be unique"):
        execute(
            dataset_version=fixture,
            evaluators=(
                exact,
                BrokenEvaluator(
                    "raise",
                    name="another",
                    metric="quality.exact_match",
                ),
            ),
        )


def test_runner_rejects_invalid_evaluator_identity_and_metric_declarations() -> None:
    fixture = dataset(case("case-a", "echo", value="answer"))
    wrong_kind = BrokenEvaluator("raise")
    wrong_kind._ref = invalid_ref(ArtifactKind.TARGET)
    unresolved = BrokenEvaluator("raise", name="unresolved")
    unresolved._ref = invalid_ref(ArtifactKind.EVALUATOR, resolved=False)

    for evaluator in (wrong_kind, unresolved):
        with raises(RunnerConfigurationError, match="resolved evaluator"):
            execute(dataset_version=fixture, evaluators=(evaluator,))
    with raises(RunnerConfigurationError, match="declare metrics"):
        execute(
            dataset_version=fixture,
            evaluators=(BrokenEvaluator("raise", metrics=()),),
        )
    with raises(RunnerConfigurationError, match="metrics must be unique"):
        execute(
            dataset_version=fixture,
            evaluators=(
                BrokenEvaluator(
                    "raise",
                    metrics=("quality.one", "quality.one"),
                ),
            ),
        )


def test_runner_counts_skipped_and_error_observations_explicitly() -> None:
    fixture = dataset(case("case-a", "echo", value=1, expected=1))
    evaluators = build_evaluators(
        (
            BuiltInEvaluatorKind.NORMALIZED_MATCH,
            BuiltInEvaluatorKind.NUMERIC_TOLERANCE,
        )
    )

    result = execute(
        dataset_version=fixture,
        evaluators=evaluators,
        clock=SequenceClock((0.0, 0.001)),
    )

    summaries = {summary.metric: summary for summary in result.metrics}
    assert summaries["quality.normalized_match"].errors == 1
    assert summaries["quality.numeric_within_tolerance"].skipped == 1
    assert result.status is RunStatus.COMPLETED_WITH_FAILURES


def test_runner_rejects_invalid_monotonic_clock() -> None:
    with raises(RunnerConfigurationError, match="monotonic clock"):
        execute(
            dataset_version=dataset(case("case-a", "echo", value="answer")),
            clock=SequenceClock((2.0, 1.0)),
        )


def test_run_content_is_reproducible_independently_from_run_id() -> None:
    fixture = dataset(case("case-a", "echo", value="answer"))
    first = execute(
        dataset_version=fixture,
        run_id="first",
        clock=SequenceClock((0.0, 0.005)),
    )
    second = execute(
        dataset_version=fixture,
        run_id="second",
        clock=SequenceClock((10.0, 10.005)),
    )

    assert first.run_id != second.run_id
    assert first.result_digest == second.result_digest
    assert first.cases == second.cases


class ConcurrencyProbeTarget:
    """Live-style target that records how many invocations overlap."""

    def __init__(self, *, fail_case: str | None = None) -> None:
        self._inner = DeterministicFakeTarget(name="probe/live")
        self.active = 0
        self.peak = 0
        self.started: list[str] = []
        self._fail_case = fail_case

    @property
    def ref(self) -> ArtifactRef:
        return self._inner.ref

    async def invoke(self, request: object) -> object:
        self.active += 1
        self.peak = max(self.peak, self.active)
        self.started.append(request.case_id)  # type: ignore[attr-defined]
        try:
            # Later cases finish first, so ordering cannot come from completion.
            await asyncio.sleep(0.001 * (10 - len(self.started) % 10))
            if request.case_id == self._fail_case:  # type: ignore[attr-defined]
                raise TargetInvocationError(
                    code=FailureCode.TARGET_RATE_LIMITED, retryable=True
                )
            return await self._inner.invoke(request)  # type: ignore[arg-type]
        finally:
            self.active -= 1


def run_concurrently(
    target: ConcurrencyProbeTarget,
    dataset_version: DatasetVersion,
    *,
    max_concurrency: int,
    execution_mode: ExecutionMode = ExecutionMode.LIVE,
    suite: EvaluationSuiteVersion | None = None,
    clock: object | None = None,
) -> RunResult:
    runner = (
        InProcessRunner() if clock is None else InProcessRunner(clock=clock)  # type: ignore[arg-type]
    )
    return asyncio.run(
        runner.run(
            run_id="parallel-run",
            dataset=dataset_version,
            target=target,
            evaluators=build_evaluators((BuiltInEvaluatorKind.EXACT_MATCH,)),
            execution_mode=execution_mode,
            suite=suite,
            max_concurrency=max_concurrency,
        )
    )


def many_cases(count: int) -> DatasetVersion:
    return dataset(
        *(
            case(f"case-{index:02d}", "echo", value=f"v{index}")
            for index in range(count)
        )
    )


def test_live_runs_overlap_cases_up_to_the_limit_and_keep_dataset_order() -> None:
    dataset_version = many_cases(12)
    target = ConcurrencyProbeTarget(fail_case="case-03")

    result = run_concurrently(target, dataset_version, max_concurrency=4)

    assert target.peak == 4
    assert sorted(target.started) == [case.case_id for case in dataset_version.cases]
    assert [item.case_id for item in result.cases] == [
        case.case_id for case in dataset_version.cases
    ]
    failed = result.cases[3].target_failure
    assert failed is not None and failed.code is FailureCode.TARGET_RATE_LIMITED
    assert result.max_concurrency == 4
    assert RunResult.model_validate_json(result.model_dump_json()) == result
    assert result.model_dump(mode="json")["max_concurrency"] == 4

    serial_target = ConcurrencyProbeTarget(fail_case="case-03")
    serial = run_concurrently(serial_target, dataset_version, max_concurrency=1)
    assert serial_target.peak == 1
    assert "max_concurrency" not in serial.model_dump(mode="json")
    assert serial.result_digest != result.result_digest


@mark.parametrize(
    ("max_concurrency", "mode", "with_suite", "message"),
    [
        (0, ExecutionMode.LIVE, False, "between 1 and 32"),
        (33, ExecutionMode.LIVE, False, "between 1 and 32"),
        (True, ExecutionMode.LIVE, False, "between 1 and 32"),
        (2, ExecutionMode.OFFLINE_DETERMINISTIC_FIXTURE, False, "require live"),
        (2, ExecutionMode.OFFLINE_MOCK, False, "require live"),
        (2, ExecutionMode.LIVE, True, "serially"),
    ],
)
def test_concurrency_is_validated_before_any_invocation(
    max_concurrency: int, mode: ExecutionMode, with_suite: bool, message: str
) -> None:
    dataset_version = dataset(case("case-a", "echo", value="answer"))
    suite = None
    if with_suite:
        suite = runner_suite(dataset_version, drift="mode")
    target = ConcurrencyProbeTarget()
    with raises(RunnerConfigurationError, match=message):
        run_concurrently(
            target,
            dataset_version,
            max_concurrency=max_concurrency,
            execution_mode=mode,
            suite=suite,
        )
    assert target.started == []


def test_concurrent_runs_raise_the_same_error_as_serial_runs() -> None:
    def broken_clock() -> float:
        return float("nan")

    with raises(RunnerConfigurationError, match="monotonic clock"):
        run_concurrently(
            ConcurrencyProbeTarget(),
            many_cases(3),
            max_concurrency=2,
            clock=broken_clock,
        )


class AsyncJudgeStub:
    """A live evaluator whose evaluate returns a coroutine, like a model judge."""

    requires_live = True

    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail
        self.graded: list[str] = []

    @property
    def ref(self) -> ArtifactRef:
        return ArtifactRef(
            kind=ArtifactKind.EVALUATOR,
            name="judge/stub",
            revision=1,
            digest=sha256_digest({"judge": "stub"}),
        )

    @property
    def metric_names(self) -> tuple[MetricName, ...]:
        return ("judge.score",)

    async def evaluate(
        self, case: EvaluationCase, target: TargetObservation
    ) -> tuple[MetricObservation, ...]:
        await asyncio.sleep(0)
        if self._fail:
            raise RuntimeError("judge crashed")
        self.graded.append(case.case_id)
        return (
            ScoredObservation(
                metric="judge.score",
                evaluator=self.ref,
                value=0.5,
                reason_code="judge_scored",
            ),
        )


def test_async_evaluators_are_awaited_in_live_runs() -> None:
    judge = AsyncJudgeStub()
    dataset_version = many_cases(4)
    result = asyncio.run(
        InProcessRunner().run(
            run_id="judged",
            dataset=dataset_version,
            target=ConcurrencyProbeTarget(),
            evaluators=(*build_evaluators((BuiltInEvaluatorKind.EXACT_MATCH,)), judge),
            execution_mode=ExecutionMode.LIVE,
            max_concurrency=2,
        )
    )

    assert sorted(judge.graded) == [case.case_id for case in dataset_version.cases]
    summary = next(item for item in result.metrics if item.metric == "judge.score")
    assert summary.mean == 0.5
    assert summary.scored == 4


def test_async_evaluator_exceptions_are_sanitized() -> None:
    result = asyncio.run(
        InProcessRunner().run(
            run_id="judge-crash",
            dataset=many_cases(1),
            target=ConcurrencyProbeTarget(),
            evaluators=(AsyncJudgeStub(fail=True),),
            execution_mode=ExecutionMode.LIVE,
        )
    )

    (failure,) = result.cases[0].evaluator_failures
    assert failure.code is FailureCode.EVALUATOR_EXCEPTION
    assert "crashed" not in result.model_dump_json()


@mark.parametrize(
    "mode", [ExecutionMode.OFFLINE_DETERMINISTIC_FIXTURE, ExecutionMode.OFFLINE_MOCK]
)
def test_live_evaluators_are_rejected_offline_before_any_call(
    mode: ExecutionMode,
) -> None:
    target = ConcurrencyProbeTarget()
    judge = AsyncJudgeStub()
    with raises(RunnerConfigurationError, match="model judges require live"):
        asyncio.run(
            InProcessRunner().run(
                run_id="offline-judge",
                dataset=many_cases(1),
                target=target,
                evaluators=(judge,),
                execution_mode=mode,
            )
        )
    assert target.started == []
    assert judge.graded == []
