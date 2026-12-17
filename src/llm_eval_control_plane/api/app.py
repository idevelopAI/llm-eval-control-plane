"""FastAPI application factory for the durable control-plane API."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import FastAPI, Header, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from llm_eval_control_plane.adapters.reports import ReportFormat, render_report
from llm_eval_control_plane.api.contracts import (
    ApiErrorDocument,
    ComparisonCreateRequest,
    ComparisonSubmissionResponse,
    DatasetCreateRequest,
    DatasetListItemResponse,
    DatasetPage,
    DatasetResponse,
    ErrorDetail,
    HealthResponse,
    JobAttemptListResponse,
    JobAttemptResponse,
    JobCancellationRequest,
    JobPage,
    JobResponse,
    ReleaseDecisionCasePage,
    ReleaseDecisionCaseResponse,
    ReleaseDecisionDistributionsResponse,
    ReleaseDecisionListItemResponse,
    ReleaseDecisionPage,
    ReleaseDecisionResponse,
    RunCreateRequest,
    RunListItemResponse,
    RunPage,
    RunResponse,
    RunSubmissionResponse,
    SuiteComparisonCreateRequest,
    SuiteCreateRequest,
    SuiteDecisionHistoryItemResponse,
    SuiteDecisionHistoryPage,
    SuiteListItemResponse,
    SuitePage,
    SuiteResponse,
    SuiteRunCreateRequest,
    SuiteRunHistoryItemResponse,
    SuiteRunHistoryPage,
    SuiteTargetGroupPage,
    SuiteTargetGroupResponse,
    SuiteTargetPairGroupPage,
    SuiteTargetPairGroupResponse,
)
from llm_eval_control_plane.api.middleware import (
    ApiBoundaryMiddleware,
    error_document,
    request_id_from_scope,
)
from llm_eval_control_plane.api.observability import (
    ApiObservabilityMiddleware,
    current_traceparent,
    set_error_code,
)
from llm_eval_control_plane.api.security import ControlPlaneAuthorizer
from llm_eval_control_plane.application.control_plane import (
    ComparisonSubmission,
    ControlPlaneService,
    ControlPlaneServiceError,
    ControlPlaneStoreError,
    IdempotencyConflictError,
    InvalidCursorError,
    InvalidSubmissionError,
    ResourceConflictError,
    ResourceNotFoundError,
    RunSubmission,
    SubmissionResult,
    SuiteComparisonSubmission,
    SuiteRunSubmission,
)
from llm_eval_control_plane.domain.artifacts import ArtifactKind, ArtifactRef
from llm_eval_control_plane.domain.comparison import CaseChange, ReleaseStatus
from llm_eval_control_plane.domain.control_plane import JobKind, JobStatus, ListOrder
from llm_eval_control_plane.observability import Observability

_DEFAULT_MAX_BODY_BYTES = 4 * 1024 * 1024
_IDEMPOTENCY_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"
_METRIC_PATTERN = r"^[A-Za-z][A-Za-z0-9._:/-]*$"
_SLICE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/=-]*$"
_STABLE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_RUN_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
_SAFE_ERROR_TYPE = re.compile(r"^[A-Za-z0-9_.-]{1,96}$")
_SAFE_LOCATIONS = frozenset(
    {
        "adapter",
        "artifact",
        "baseline_run_id",
        "body",
        "candidate_run_id",
        "cases",
        "case_slice",
        "change",
        "cursor",
        "dataset_name",
        "dataset",
        "dataset_revision",
        "evaluators",
        "execution",
        "execution_mode",
        "executor_name",
        "expected",
        "expected_refusal",
        "expected_schema",
        "gate_slice",
        "gates",
        "header",
        "idempotency-key",
        "input",
        "limit",
        "metric",
        "metrics",
        "name",
        "numeric_tolerance",
        "path",
        "query",
        "revision",
        "scenario_overrides",
        "schema_version",
        "slices",
        "status",
        "suite_name",
        "suite_revision",
        "spec",
        "target_name",
        "target_revision",
    }
)

IdempotencyHeader = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        pattern=_IDEMPOTENCY_PATTERN,
    ),
]
LimitQuery = Annotated[int, Query(ge=1, le=100)]
CursorQuery = Annotated[str | None, Query(min_length=1, max_length=2048)]
NameQuery = Annotated[
    str | None,
    Query(min_length=1, max_length=128, pattern=_NAME_PATTERN),
]
RequiredNameQuery = Annotated[
    str, Query(min_length=1, max_length=128, pattern=_NAME_PATTERN)
]
TargetRevisionQuery = Annotated[int | None, Query(gt=0)]
TargetDigestQuery = Annotated[str | None, Query(pattern=r"^sha256:[0-9a-f]{64}$")]


def _target_filter(
    name: str | None, revision: int | None, digest: str | None
) -> ArtifactRef | None:
    if name is None and revision is None and digest is None:
        return None
    if name is None or revision is None or digest is None:
        raise InvalidSubmissionError(
            "Target filters require name, revision, and digest"
        )
    return ArtifactRef(
        kind=ArtifactKind.TARGET, name=name, revision=revision, digest=digest
    )


JobKindQuery = Annotated[JobKind | None, Query()]
JobStatusQuery = Annotated[JobStatus | None, Query()]
ReleaseStatusQuery = Annotated[ReleaseStatus | None, Query()]
ListOrderQuery = Annotated[ListOrder, Query()]
MetricQuery = Annotated[
    str,
    Query(min_length=1, max_length=128, pattern=_METRIC_PATTERN),
]
GateSliceQuery = Annotated[
    str | None,
    Query(
        min_length=1,
        max_length=128,
        pattern=_SLICE_PATTERN,
        description="Exact gate slice; omission selects the global gate.",
    ),
]
CaseSliceQuery = Annotated[
    str | None,
    Query(
        min_length=1,
        max_length=128,
        pattern=_SLICE_PATTERN,
        description="Only include cases carrying this canonical slice label.",
    ),
]
CaseChangeQuery = Annotated[CaseChange | None, Query()]
ReportFormatQuery = Annotated[
    ReportFormat,
    Query(
        alias="format",
        description="Report rendering: canonical JSON, Markdown, or JUnit XML.",
    ),
]

_REPORT_MEDIA_TYPES: Mapping[ReportFormat, str] = {
    ReportFormat.JSON: "application/json",
    ReportFormat.MARKDOWN: "text/markdown; charset=utf-8",
    ReportFormat.JUNIT: "application/xml",
}
_REPORT_EXTENSIONS: Mapping[ReportFormat, str] = {
    ReportFormat.JSON: "json",
    ReportFormat.MARKDOWN: "md",
    ReportFormat.JUNIT: "xml",
}

_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ApiErrorDocument, "description": "Authentication required"},
    403: {"model": ApiErrorDocument, "description": "Permission denied"},
    400: {"model": ApiErrorDocument, "description": "Invalid request"},
    404: {"model": ApiErrorDocument, "description": "Resource not found"},
    409: {"model": ApiErrorDocument, "description": "Immutable conflict"},
    413: {"model": ApiErrorDocument, "description": "Request body too large"},
    415: {"model": ApiErrorDocument, "description": "Unsupported media type"},
    422: {"model": ApiErrorDocument, "description": "Contract validation failed"},
    500: {"model": ApiErrorDocument, "description": "Internal service error"},
    503: {"model": ApiErrorDocument, "description": "Service unavailable"},
}
_JOB_LOCATION_HEADERS: dict[str, dict[str, object]] = {
    "Location": {
        "description": "Canonical path of the durable submission job",
        "schema": {
            "type": "string",
            "pattern": r"^/v1/jobs/[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$",
        },
    }
}


def create_app(
    *,
    service: ControlPlaneService,
    authorizer: ControlPlaneAuthorizer,
    telemetry: Observability,
    max_body_bytes: int = _DEFAULT_MAX_BODY_BYTES,
) -> FastAPI:
    """Build an API with injected use cases and no implicit schema mutation."""
    app = FastAPI(
        title="LLM Evaluation Control Plane",
        summary="Durable, content-addressed evaluation and release decisions",
        version="1.9.0",
        openapi_url="/openapi.json",
        docs_url=None,
        redoc_url=None,
        # Only the injected, allowlisted telemetry may observe API requests.
        # Native instrumentation can capture raw input through global providers.
        telemetry={
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
        },
    )
    app.add_middleware(
        ApiBoundaryMiddleware,
        max_body_bytes=max_body_bytes,
        authorizer=authorizer,
    )
    app.add_middleware(ApiObservabilityMiddleware, telemetry=telemetry)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        details: list[dict[str, object]] = []
        for item in error.errors()[:32]:
            raw_location = item.get("loc", ())
            location = tuple(_safe_location(value) for value in raw_location)
            raw_type = item.get("type")
            error_type = (
                raw_type
                if isinstance(raw_type, str) and _SAFE_ERROR_TYPE.fullmatch(raw_type)
                else "validation_error"
            )
            details.append(
                ErrorDetail(location=location, type=error_type).model_dump(mode="json")
            )
        return _error_response(
            request=request,
            status_code=422,
            code="invalid_request",
            message="Request failed contract validation",
            details=details,
        )

    @app.exception_handler(ControlPlaneServiceError)
    async def service_error_handler(
        request: Request,
        error: ControlPlaneServiceError,
    ) -> JSONResponse:
        status_code = 500
        if isinstance(error, ResourceNotFoundError):
            status_code = 404
        elif isinstance(error, (IdempotencyConflictError, ResourceConflictError)):
            status_code = 409
        elif isinstance(error, InvalidCursorError):
            status_code = 400
        elif isinstance(error, InvalidSubmissionError):
            status_code = 422
        return _error_response(
            request=request,
            status_code=status_code,
            code=error.code,
            message=str(error),
        )

    @app.exception_handler(ControlPlaneStoreError)
    async def store_error_handler(
        request: Request,
        _error: ControlPlaneStoreError,
    ) -> JSONResponse:
        return _error_response(
            request=request,
            status_code=503,
            code="persistence_unavailable",
            message="Control-plane persistence is unavailable",
        )

    @app.exception_handler(HTTPException)
    async def http_error_handler(
        request: Request,
        error: HTTPException,
    ) -> JSONResponse:
        code, message = {
            404: ("route_not_found", "Route was not found"),
            405: ("method_not_allowed", "HTTP method is not allowed"),
        }.get(
            error.status_code,
            ("http_error", "HTTP request could not be completed"),
        )
        return _error_response(
            request=request,
            status_code=error.status_code,
            code=code,
            message=message,
            headers=_safe_http_exception_headers(error),
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(
        request: Request,
        _error: Exception,
    ) -> JSONResponse:
        return _error_response(
            request=request,
            status_code=500,
            code="internal_error",
            message="Request could not be completed",
        )

    @app.get(
        "/health/live",
        response_model=HealthResponse,
        operation_id="get_liveness",
        tags=["health"],
    )
    async def liveness() -> HealthResponse:
        return HealthResponse(status="ok")

    @app.get(
        "/health/ready",
        response_model=HealthResponse,
        operation_id="get_readiness",
        responses={503: {"model": HealthResponse, "description": "Not ready"}},
        tags=["health"],
    )
    async def readiness(request: Request, response: Response) -> HealthResponse:
        if service.ready():
            return HealthResponse(status="ok")
        set_error_code(request.scope, "readiness_unavailable")
        response.status_code = 503
        return HealthResponse(status="unavailable")

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        document = telemetry.render_metrics()
        return Response(content=document.body, media_type=document.content_type)

    @app.post(
        "/v1/datasets",
        response_model=DatasetResponse,
        status_code=201,
        operation_id="create_dataset_revision",
        responses=_ERROR_RESPONSES,
        tags=["datasets"],
    )
    async def create_dataset(body: DatasetCreateRequest) -> DatasetResponse:
        try:
            dataset = body.to_domain()
        except (ValidationError, ValueError) as error:
            raise InvalidSubmissionError("Dataset revision is invalid") from error
        return DatasetResponse.from_record(service.register_dataset(dataset))

    @app.get(
        "/v1/datasets",
        response_model=DatasetPage,
        operation_id="list_dataset_revisions",
        responses=_ERROR_RESPONSES,
        tags=["datasets"],
    )
    async def list_datasets(
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
        name: NameQuery = None,
    ) -> DatasetPage:
        page = service.list_datasets(limit=limit, cursor=cursor, name=name)
        return DatasetPage(
            items=tuple(
                DatasetListItemResponse.from_record(item) for item in page.items
            ),
            next_cursor=page.next_cursor,
        )

    @app.get(
        "/v1/dataset-revisions/{revision}/{name:path}",
        response_model=DatasetResponse,
        operation_id="get_dataset_revision",
        responses=_ERROR_RESPONSES,
        tags=["datasets"],
    )
    async def get_dataset(
        revision: Annotated[int, Path(gt=0)],
        name: Annotated[
            str,
            Path(min_length=1, max_length=128, pattern=_NAME_PATTERN),
        ],
    ) -> DatasetResponse:
        return DatasetResponse.from_record(service.get_dataset(name, revision))

    @app.post(
        "/v1/suites",
        response_model=SuiteResponse,
        status_code=201,
        operation_id="create_suite_revision",
        responses=_ERROR_RESPONSES,
        tags=["suites"],
        description=(
            "Register an immutable protocol with exact resolved dependencies. "
            "No target is invoked."
        ),
    )
    async def create_suite(body: SuiteCreateRequest) -> SuiteResponse:
        try:
            suite = body.to_domain()
        except (ValidationError, ValueError) as error:
            raise InvalidSubmissionError(
                "Evaluation suite revision is invalid"
            ) from error
        return SuiteResponse.from_record(service.register_suite(suite))

    @app.get(
        "/v1/suites",
        response_model=SuitePage,
        operation_id="list_suite_revisions",
        responses=_ERROR_RESPONSES,
        tags=["suites"],
    )
    async def list_suites(
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
        name: NameQuery = None,
    ) -> SuitePage:
        page = service.list_suites(limit=limit, cursor=cursor, name=name)
        return SuitePage(
            items=tuple(SuiteListItemResponse.from_record(item) for item in page.items),
            next_cursor=page.next_cursor,
        )

    @app.get(
        "/v1/suite-revisions/{revision}/{name:path}",
        response_model=SuiteResponse,
        operation_id="get_suite_revision",
        responses=_ERROR_RESPONSES,
        tags=["suites"],
    )
    async def get_suite(
        revision: Annotated[int, Path(gt=0)],
        name: Annotated[str, Path(min_length=1, max_length=128, pattern=_NAME_PATTERN)],
    ) -> SuiteResponse:
        return SuiteResponse.from_record(service.get_suite(name, revision))

    @app.get(
        "/v1/suite-runs",
        response_model=SuiteRunHistoryPage,
        operation_id="list_suite_run_history",
        responses=_ERROR_RESPONSES,
        tags=["suites"],
        description=(
            "Newest persisted runs under the exact registered suite pin. Metadata only."
        ),
    )
    async def list_suite_runs(
        suite_name: RequiredNameQuery,
        suite_revision: Annotated[int, Query(gt=0)],
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
        target_name: NameQuery = None,
        target_revision: TargetRevisionQuery = None,
        target_digest: TargetDigestQuery = None,
    ) -> SuiteRunHistoryPage:
        page = service.list_suite_runs(
            suite_name,
            suite_revision,
            limit=limit,
            cursor=cursor,
            target=_target_filter(target_name, target_revision, target_digest),
        )
        return SuiteRunHistoryPage(
            items=tuple(
                SuiteRunHistoryItemResponse.from_record(item) for item in page.items
            ),
            next_cursor=page.next_cursor,
        )

    @app.get(
        "/v1/suite-comparisons",
        response_model=SuiteDecisionHistoryPage,
        operation_id="list_suite_decision_history",
        responses=_ERROR_RESPONSES,
        tags=["suites"],
        description=(
            "Newest persisted release decisions under the exact registered suite pin. "
            "Metadata only."
        ),
    )
    async def list_suite_decisions(
        suite_name: RequiredNameQuery,
        suite_revision: Annotated[int, Query(gt=0)],
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
        baseline_target_name: NameQuery = None,
        baseline_target_revision: TargetRevisionQuery = None,
        baseline_target_digest: TargetDigestQuery = None,
        candidate_target_name: NameQuery = None,
        candidate_target_revision: TargetRevisionQuery = None,
        candidate_target_digest: TargetDigestQuery = None,
    ) -> SuiteDecisionHistoryPage:
        baseline = _target_filter(
            baseline_target_name, baseline_target_revision, baseline_target_digest
        )
        candidate = _target_filter(
            candidate_target_name, candidate_target_revision, candidate_target_digest
        )
        if (baseline is None) != (candidate is None):
            raise InvalidSubmissionError(
                "Target pair filters require both complete references"
            )
        page = service.list_suite_decisions(
            suite_name,
            suite_revision,
            limit=limit,
            cursor=cursor,
            baseline_target=baseline,
            candidate_target=candidate,
        )
        return SuiteDecisionHistoryPage(
            items=tuple(
                SuiteDecisionHistoryItemResponse.from_record(item)
                for item in page.items
            ),
            next_cursor=page.next_cursor,
        )

    @app.get(
        "/v1/suite-targets",
        response_model=SuiteTargetGroupPage,
        operation_id="list_suite_target_groups",
        responses=_ERROR_RESPONSES,
        tags=["suites"],
        description=(
            "Distinct resolved targets in persisted suite runs, "
            "ordered by exact identity. Metadata only."
        ),
    )
    async def list_suite_targets(
        suite_name: RequiredNameQuery,
        suite_revision: Annotated[int, Query(gt=0)],
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
    ) -> SuiteTargetGroupPage:
        page = service.list_suite_targets(
            suite_name, suite_revision, limit=limit, cursor=cursor
        )
        return SuiteTargetGroupPage(
            items=tuple(
                SuiteTargetGroupResponse.from_record(item) for item in page.items
            ),
            next_cursor=page.next_cursor,
        )

    @app.get(
        "/v1/suite-target-pairs",
        response_model=SuiteTargetPairGroupPage,
        operation_id="list_suite_target_pair_groups",
        responses=_ERROR_RESPONSES,
        tags=["suites"],
        description=(
            "Distinct baseline/candidate target pairs in persisted suite decisions, "
            "ordered by exact identity. Metadata only."
        ),
    )
    async def list_suite_target_pairs(
        suite_name: RequiredNameQuery,
        suite_revision: Annotated[int, Query(gt=0)],
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
    ) -> SuiteTargetPairGroupPage:
        page = service.list_suite_target_pairs(
            suite_name, suite_revision, limit=limit, cursor=cursor
        )
        return SuiteTargetPairGroupPage(
            items=tuple(
                SuiteTargetPairGroupResponse.from_record(item) for item in page.items
            ),
            next_cursor=page.next_cursor,
        )

    @app.post(
        "/v1/suite-runs",
        response_model=RunSubmissionResponse,
        status_code=202,
        operation_id="submit_suite_evaluation_run",
        responses={
            **_ERROR_RESPONSES,
            200: {
                "model": RunSubmissionResponse,
                "description": "Terminal replay",
                "headers": _JOB_LOCATION_HEADERS,
            },
            202: {
                "model": RunSubmissionResponse,
                "description": "Accepted new or nonterminal job",
                "headers": _JOB_LOCATION_HEADERS,
            },
        },
        tags=["suites"],
        description=(
            "Pin one complete suite snapshot and target contract for asynchronous "
            "worker execution."
        ),
    )
    async def submit_suite_run(
        body: SuiteRunCreateRequest,
        response: Response,
        idempotency_key: IdempotencyHeader,
    ) -> RunSubmissionResponse:
        outcome = await service.submit_suite_run(
            SuiteRunSubmission(
                idempotency_key=idempotency_key,
                suite_name=body.suite_name,
                suite_revision=body.suite_revision,
                target_name=body.target_name,
                target_revision=body.target_revision,
                scenario_overrides=body.scenario_overrides,
                traceparent=current_traceparent(),
            )
        )
        response.status_code = _submission_status(outcome)
        response.headers["Location"] = f"/v1/jobs/{outcome.job.job_id}"
        run = None
        if outcome.job.status is JobStatus.SUCCEEDED:
            run = RunResponse.from_record(service.get_run(outcome.job.resource_id))
        return RunSubmissionResponse(job=JobResponse.from_record(outcome.job), run=run)

    @app.post(
        "/v1/suite-comparisons",
        response_model=ComparisonSubmissionResponse,
        status_code=202,
        operation_id="submit_suite_release_comparison",
        responses={
            **_ERROR_RESPONSES,
            200: {
                "model": ComparisonSubmissionResponse,
                "description": "Terminal replay",
                "headers": _JOB_LOCATION_HEADERS,
            },
            202: {
                "model": ComparisonSubmissionResponse,
                "description": "Accepted new or nonterminal job",
                "headers": _JOB_LOCATION_HEADERS,
            },
        },
        tags=["suites"],
        description=(
            "Compare two runs pinned to the selected suite, using only its "
            "immutable policy."
        ),
    )
    async def submit_suite_comparison(
        body: SuiteComparisonCreateRequest,
        response: Response,
        idempotency_key: IdempotencyHeader,
    ) -> ComparisonSubmissionResponse:
        outcome = await service.submit_suite_comparison(
            SuiteComparisonSubmission(
                idempotency_key=idempotency_key,
                suite_name=body.suite_name,
                suite_revision=body.suite_revision,
                baseline_run_id=body.baseline_run_id,
                candidate_run_id=body.candidate_run_id,
                traceparent=current_traceparent(),
            )
        )
        response.status_code = _submission_status(outcome)
        response.headers["Location"] = f"/v1/jobs/{outcome.job.job_id}"
        decision = None
        if outcome.job.status is JobStatus.SUCCEEDED:
            decision = ReleaseDecisionResponse.from_record(
                service.get_release_decision(outcome.job.resource_id)
            )
        return ComparisonSubmissionResponse(
            job=JobResponse.from_record(outcome.job), decision=decision
        )

    @app.post(
        "/v1/runs",
        response_model=RunSubmissionResponse,
        status_code=202,
        operation_id="submit_evaluation_run",
        responses={
            **_ERROR_RESPONSES,
            200: {
                "model": RunSubmissionResponse,
                "description": "Terminal replay",
                "headers": _JOB_LOCATION_HEADERS,
            },
            202: {
                "model": RunSubmissionResponse,
                "description": "Accepted new or nonterminal job",
                "headers": _JOB_LOCATION_HEADERS,
            },
        },
        tags=["runs"],
        description=(
            "The API validates and durably enqueues immutable worker input. Execution "
            "is performed asynchronously by leased workers."
        ),
    )
    async def submit_run(
        body: RunCreateRequest,
        request: Request,
        response: Response,
        idempotency_key: IdempotencyHeader,
    ) -> RunSubmissionResponse:
        outcome = await service.submit_run(
            RunSubmission(
                idempotency_key=idempotency_key,
                dataset_name=body.dataset_name,
                dataset_revision=body.dataset_revision,
                target_name=body.target_name,
                target_revision=body.target_revision,
                adapter=body.adapter,
                evaluator_names=tuple(item.value for item in body.evaluators),
                scenario_overrides=body.scenario_overrides,
                traceparent=current_traceparent(),
            )
        )
        response.status_code = _submission_status(outcome)
        response.headers["Location"] = f"/v1/jobs/{outcome.job.job_id}"
        run = None
        if outcome.job.status is JobStatus.SUCCEEDED:
            run = RunResponse.from_record(service.get_run(outcome.job.resource_id))
        return RunSubmissionResponse(
            job=JobResponse.from_record(outcome.job),
            run=run,
        )

    @app.get(
        "/v1/jobs",
        response_model=JobPage,
        operation_id="list_jobs",
        responses=_ERROR_RESPONSES,
        tags=["jobs"],
    )
    async def list_jobs(
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
        kind: JobKindQuery = None,
        status: JobStatusQuery = None,
        order: ListOrderQuery = ListOrder.ASCENDING,
    ) -> JobPage:
        page = service.list_jobs(
            limit=limit,
            cursor=cursor,
            kind=kind,
            status=status,
            order=order,
        )
        return JobPage(
            items=tuple(JobResponse.from_record(item) for item in page.items),
            next_cursor=page.next_cursor,
        )

    @app.get(
        "/v1/jobs/{job_id}",
        response_model=JobResponse,
        operation_id="get_job",
        responses=_ERROR_RESPONSES,
        tags=["jobs"],
    )
    async def get_job(
        job_id: Annotated[
            str,
            Path(min_length=1, max_length=128, pattern=_STABLE_ID_PATTERN),
        ],
    ) -> JobResponse:
        return JobResponse.from_record(service.get_job(job_id))

    @app.get(
        "/v1/jobs/{job_id}/attempts",
        response_model=JobAttemptListResponse,
        operation_id="list_job_attempts",
        responses=_ERROR_RESPONSES,
        tags=["jobs"],
    )
    async def list_job_attempts(
        job_id: Annotated[
            str,
            Path(min_length=1, max_length=128, pattern=_STABLE_ID_PATTERN),
        ],
    ) -> JobAttemptListResponse:
        return JobAttemptListResponse(
            items=tuple(
                JobAttemptResponse.from_record(record)
                for record in service.list_job_attempts(job_id)
            )
        )

    @app.post(
        "/v1/jobs/{job_id}/cancellation",
        response_model=JobResponse,
        operation_id="request_job_cancellation",
        responses=_ERROR_RESPONSES,
        tags=["jobs"],
    )
    async def request_job_cancellation(
        body: JobCancellationRequest,
        job_id: Annotated[
            str,
            Path(min_length=1, max_length=128, pattern=_STABLE_ID_PATTERN),
        ],
    ) -> JobResponse:
        del body
        return JobResponse.from_record(service.cancel_job(job_id))

    @app.get(
        "/v1/runs",
        response_model=RunPage,
        operation_id="list_evaluation_runs",
        responses=_ERROR_RESPONSES,
        tags=["runs"],
    )
    async def list_runs(
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
        dataset_name: NameQuery = None,
        order: ListOrderQuery = ListOrder.ASCENDING,
    ) -> RunPage:
        page = service.list_runs(
            limit=limit,
            cursor=cursor,
            dataset_name=dataset_name,
            order=order,
        )
        return RunPage(
            items=tuple(RunListItemResponse.from_record(item) for item in page.items),
            next_cursor=page.next_cursor,
        )

    @app.get(
        "/v1/runs/{run_id}",
        response_model=RunResponse,
        operation_id="get_evaluation_run",
        responses=_ERROR_RESPONSES,
        tags=["runs"],
    )
    async def get_run(
        run_id: Annotated[
            str,
            Path(min_length=1, max_length=128, pattern=_RUN_ID_PATTERN),
        ],
    ) -> RunResponse:
        return RunResponse.from_record(service.get_run(run_id))

    @app.post(
        "/v1/comparisons",
        response_model=ComparisonSubmissionResponse,
        status_code=202,
        operation_id="submit_release_comparison",
        responses={
            **_ERROR_RESPONSES,
            200: {
                "model": ComparisonSubmissionResponse,
                "description": "Terminal replay",
                "headers": _JOB_LOCATION_HEADERS,
            },
            202: {
                "model": ComparisonSubmissionResponse,
                "description": "Accepted new or nonterminal job",
                "headers": _JOB_LOCATION_HEADERS,
            },
        },
        tags=["release decisions"],
        description=(
            "The API pins stored run evidence and durably enqueues an asynchronous "
            "release comparison."
        ),
    )
    async def submit_comparison(
        body: ComparisonCreateRequest,
        request: Request,
        response: Response,
        idempotency_key: IdempotencyHeader,
    ) -> ComparisonSubmissionResponse:
        outcome = await service.submit_comparison(
            ComparisonSubmission(
                idempotency_key=idempotency_key,
                dataset_name=body.dataset_name,
                dataset_revision=body.dataset_revision,
                baseline_run_id=body.baseline_run_id,
                candidate_run_id=body.candidate_run_id,
                spec=body.spec.to_domain(),
                traceparent=current_traceparent(),
            )
        )
        response.status_code = _submission_status(outcome)
        response.headers["Location"] = f"/v1/jobs/{outcome.job.job_id}"
        decision = None
        if outcome.job.status is JobStatus.SUCCEEDED:
            decision = ReleaseDecisionResponse.from_record(
                service.get_release_decision(outcome.job.resource_id)
            )
        return ComparisonSubmissionResponse(
            job=JobResponse.from_record(outcome.job),
            decision=decision,
        )

    @app.get(
        "/v1/release-decisions",
        response_model=ReleaseDecisionPage,
        operation_id="list_release_decisions",
        responses=_ERROR_RESPONSES,
        tags=["release decisions"],
    )
    async def list_release_decisions(
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
        status: ReleaseStatusQuery = None,
        order: ListOrderQuery = ListOrder.ASCENDING,
    ) -> ReleaseDecisionPage:
        page = service.list_release_decisions(
            limit=limit,
            cursor=cursor,
            status=status,
            order=order,
        )
        return ReleaseDecisionPage(
            items=tuple(
                ReleaseDecisionListItemResponse.from_record(item) for item in page.items
            ),
            next_cursor=page.next_cursor,
        )

    @app.get(
        "/v1/release-decisions/{decision_id}/cases",
        response_model=ReleaseDecisionCasePage,
        operation_id="list_release_decision_cases",
        responses=_ERROR_RESPONSES,
        tags=["release decisions"],
        description=(
            "Returns only bounded score transitions and canonical slice labels. "
            "Raw prompts, expectations, outputs, evaluator messages, SQL, and rows "
            "are excluded by contract."
        ),
    )
    async def list_release_decision_cases(
        decision_id: Annotated[
            str,
            Path(min_length=1, max_length=128, pattern=_STABLE_ID_PATTERN),
        ],
        metric: MetricQuery,
        limit: LimitQuery = 50,
        cursor: CursorQuery = None,
        gate_slice: GateSliceQuery = None,
        case_slice: CaseSliceQuery = None,
        change: CaseChangeQuery = None,
    ) -> ReleaseDecisionCasePage:
        page = service.list_release_decision_cases(
            decision_id,
            limit=limit,
            cursor=cursor,
            metric=metric,
            gate_slice=gate_slice,
            case_slice=case_slice,
            change=change,
        )
        return ReleaseDecisionCasePage(
            decision_id=decision_id,
            items=tuple(
                ReleaseDecisionCaseResponse.from_comparison(item) for item in page.items
            ),
            next_cursor=page.next_cursor,
        )

    @app.get(
        "/v1/release-decisions/{decision_id}/distributions",
        response_model=ReleaseDecisionDistributionsResponse,
        operation_id="get_release_decision_distributions",
        responses=_ERROR_RESPONSES,
        tags=["release decisions"],
        description=(
            "Returns fixed nearest-rank score, latency, and usage quantiles for "
            "one configured gate. Operational statistics for fewer than 20 "
            "measurements are suppressed. Raw samples and case-level operational "
            "values are never returned."
        ),
    )
    async def get_release_decision_distributions(
        decision_id: Annotated[
            str,
            Path(min_length=1, max_length=128, pattern=_STABLE_ID_PATTERN),
        ],
        metric: MetricQuery,
        gate_slice: GateSliceQuery = None,
    ) -> ReleaseDecisionDistributionsResponse:
        distributions = service.get_release_decision_distributions(
            decision_id,
            metric=metric,
            gate_slice=gate_slice,
        )
        return ReleaseDecisionDistributionsResponse.from_distributions(distributions)

    @app.get(
        "/v1/release-decisions/{decision_id}",
        response_model=ReleaseDecisionResponse,
        operation_id="get_release_decision",
        responses=_ERROR_RESPONSES,
        tags=["release decisions"],
    )
    async def get_release_decision(
        decision_id: Annotated[
            str,
            Path(min_length=1, max_length=128, pattern=_STABLE_ID_PATTERN),
        ],
    ) -> ReleaseDecisionResponse:
        return ReleaseDecisionResponse.from_record(
            service.get_release_decision(decision_id)
        )

    @app.get(
        "/v1/release-decisions/{decision_id}/report",
        operation_id="get_release_decision_report",
        response_class=Response,
        responses={
            200: {
                "description": "Rendered release decision report",
                "content": {
                    media_type.split(";", 1)[0]: {"schema": {"type": "string"}}
                    for media_type in _REPORT_MEDIA_TYPES.values()
                },
            },
            **_ERROR_RESPONSES,
        },
        tags=["release decisions"],
        description=(
            "Renders the same score-only report as `llm-eval suite compare`. "
            "Raw prompts, expectations, outputs, evaluator messages, SQL, and rows "
            "are excluded by contract."
        ),
    )
    async def get_release_decision_report(
        decision_id: Annotated[
            str,
            Path(min_length=1, max_length=128, pattern=_STABLE_ID_PATTERN),
        ],
        report_format: ReportFormatQuery,
    ) -> Response:
        record = service.get_release_decision(decision_id)
        filename = (
            f"release-decision-{decision_id.replace(':', '-')}."
            f"{_REPORT_EXTENSIONS[report_format]}"
        )
        return Response(
            content=render_report(record.decision, report_format),
            media_type=_REPORT_MEDIA_TYPES[report_format],
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    _install_openapi_security(app)
    return app


def _submission_status(outcome: SubmissionResult) -> int:
    if not outcome.created and outcome.job.status in {
        JobStatus.SUCCEEDED,
        JobStatus.FAILED,
        JobStatus.CANCELED,
    }:
        return 200
    return 202


def _safe_location(value: object) -> str | int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.casefold() in _SAFE_LOCATIONS:
        return value.casefold()
    return "item"


def _safe_http_exception_headers(error: HTTPException) -> dict[str, str] | None:
    """Preserve only bounded protocol headers from framework-generated errors."""
    if error.status_code != 405 or error.headers is None:
        return None
    allow = next(
        (value for name, value in error.headers.items() if name.casefold() == "allow"),
        None,
    )
    if allow is None or re.fullmatch(r"[A-Za-z, ]{1,128}", allow) is None:
        return None
    return {"Allow": allow}


def _error_response(
    *,
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, object]] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    set_error_code(request.scope, code)
    return JSONResponse(
        status_code=status_code,
        headers=headers,
        content=error_document(
            code=code,
            message=message,
            request_id=request_id_from_scope(request.scope),
            details=details,
        ),
    )


def _install_openapi_security(app: FastAPI) -> None:
    """Document the bearer and project headers on every protected operation."""
    document = app.openapi()
    components = document.setdefault("components", {})
    schemes = components.setdefault("securitySchemes", {})
    schemes["ProjectBearer"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "cpk_<base64url>",
        "description": "Project-bound opaque API credential",
    }
    project_header = {
        "name": "X-Project-ID",
        "in": "header",
        "required": True,
        "description": "Configured single-deployment project boundary",
        "schema": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128,
            "pattern": _STABLE_ID_PATTERN,
        },
    }
    for path, path_item in document.get("paths", {}).items():
        if not path.startswith("/v1") or not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            if method not in {
                "delete",
                "get",
                "head",
                "options",
                "patch",
                "post",
                "put",
            } or not isinstance(operation, dict):
                continue
            operation["security"] = [{"ProjectBearer": []}]
            parameters = operation.setdefault("parameters", [])
            if isinstance(parameters, list):
                parameters.append(project_header)
    app.openapi_schema = document


__all__ = ["create_app"]
