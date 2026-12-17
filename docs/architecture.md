# Architecture

## System objective

LLM Eval Control Plane turns AI application behavior into reproducible evidence.
The implemented system combines a public Vercel-hosted static synthetic fixture
with privacy-bounded analytical reads and a loopback-only release-review
dashboard. The hosted artifact is a request-free fixture build with no
operational control-plane or model path. The control plane registers immutable
dataset and evaluation-suite revisions, accepts idempotent run and comparison
submissions, executes them through leased workers, and preserves append-only
evidence in PostgreSQL.
A versioned HTTP API exposes safe resource, job, attempt, metric, redacted case,
and fixed-distribution surfaces for one project per deployment. The local live
browser validates those projections again before rendering them. The same
application core supports the CLI evaluation, comparison, and DataBridge
workflows without weakening the provider-neutral application ports.

[ADR 0012](adr/0012-versioned-evaluation-suites.md) defines a
target-independent `EvaluationSuiteVersion` that binds one resolved dataset,
resolved evaluator identities and metric inventories, declared slices, fixed
semantic execution settings, and release gates under one canonical digest. It
also defines create-once suite registration, snapshot-pinned execution, and
digest-bound run and release evidence. Experiment history is an indexed,
metadata-only view over that evidence rather than a separate mutable registry.
The local dashboard browses exact-suite runs and decisions, filters them by
complete target identity and directed target pairs, and opens historical gate
review. A separate explicit comparison form is defined in
[ADR 0013](adr/0013-local-comparison-submission.md).

[ADR 0016](adr/0016-gate-evidence-strength.md) adds descriptive evidence
strength to every new gate result, a paired case count and an approximate 95%
range for the mean case delta, and an optional per-gate `min_cases` floor that
fails closed with `insufficient_evidence`. Both are computed with
platform-independent arithmetic so decision digests stay reproducible.

[ADR 0017](adr/0017-live-model-target-and-concurrent-runs.md) adds an opt-in
target for OpenAI-compatible chat APIs, reachable only through
`llm-eval model run --allow-live`, and lets live unpinned runs invoke up to 32
cases at once. A run records its concurrency when it is above 1, and
comparisons require both runs to use the same value.

[ADR 0018](adr/0018-pinned-model-judge-evaluators.md) adds a model-judge
evaluator for live runs. Its judge model, endpoint, rubric, metric, and
sampling settings are pinned in the evaluator digest. Evaluators may return an
awaitable, which the runner awaits inside the case's task; the runner rejects
live-only evaluators in offline runs.

## Architectural style

The default production build exports static HTML, JavaScript, CSS, and local
assets for Vercel. This output contains no server function, middleware,
database, runtime environment, or API route. The build verifier checks
the native Next.js export, its fixture-only client references, absent proxy
rewrites and server actions, and its CDN header/route policy. Native Next.js
development binds to loopback and uses development-only rewrites to the local
control plane. No hosted authentication adapter is retained. See
[ADR 0015](adr/0015-native-static-vercel-hosting.md) and the
[static deployment guide](operations/vercel-static-demo.md).

The project is a modular monolith. The CLI, API, and worker runtimes are
composition roots: each constructs concrete adapters and passes them into
application-owned protocol ports.

### Local control-plane runtime

Arrows below show calls, not imports or construction. API and worker are
separate processes with separate executor and repository instances. They share
the PostgreSQL database, not an in-memory runner or queue.

```mermaid
flowchart TB
    DASHBOARD["Local React dashboard / Next.js dev"] -->|loopback same-origin proxy| API
    subgraph API_PROCESS["API process: authorize, validate, enqueue, read"]
        API["FastAPI routes + authorization boundary"] --> CONTROL["ControlPlaneService"]
        CONTROL -->|validate / validate_suite only| VALIDATE["Deterministic executor"]
        CONTROL --> ANALYTICS["Bounded dashboard analytics"]
    end
    CONTROL -->|ControlPlaneRepository| DB["PostgreSQL via process-local repository adapters"]
    subgraph WORKER_PROCESS["Worker process: claim, execute, publish"]
        WORKER["WorkerService"] -->|execute / execute_suite| EXECUTOR["Deterministic executor"]
        EXECUTOR -->|InProcessRunner.run| RUNNER["Application runner"]
        WORKER -->|comparison jobs| COMPARE["compare_runs + release gates"]
        RUNNER -->|TargetPort.invoke| TARGET["Deterministic fake target"]
        RUNNER -->|EvaluatorPort.evaluate| EVALUATORS["Built-in evaluators"]
    end
    WORKER -->|claim, heartbeat, load, fenced publish| DB
```

[`WorkerService`](../src/llm_eval_control_plane/application/worker.py) calls the
`EvaluationExecutor` protocol, implemented by
[`DeterministicEvaluationExecutor`](../src/llm_eval_control_plane/api/execution.py).
That adapter constructs the fake target, evaluators, and deterministic clock,
then calls [`InProcessRunner.run`](../src/llm_eval_control_plane/application/runner.py)
outside the worker event loop. The runner invokes the target and evaluators and
returns a `RunResult`; it does not enqueue jobs or persist evidence.
`WorkerService` validates and wraps the result, then publishes
it through the leased repository transaction. Comparison jobs take a separate
`compare_runs` path and never invoke the executor's execution methods or runner.

The API uses its executor instance only to resolve and validate supported
contracts. It never calls `execute` or `execute_suite`. Analytics is called by
`ControlPlaneService` after loading the pinned evidence, not directly by the
HTTP route. See the [durable submission sequence](#durable-http-submission-flow)
for job coordination and publication.

### Composition and independent entrypoints

| Composition root | What it wires |
| --- | --- |
| [API runtime](../src/llm_eval_control_plane/api/runtime.py) | PostgreSQL repository, validation-only executor use, control-plane service, project authorizer, and API-local observability |
| [Worker runtime](../src/llm_eval_control_plane/worker.py) | PostgreSQL repository, deterministic executor, leased worker service, polling/recovery loop, and worker-local observability |
| [CLI](../src/llm_eval_control_plane/cli.py) / [suite CLI](../src/llm_eval_control_plane/suite_cli.py) | Runner, concrete target/evaluators/clock, comparison function, filesystem run repository, and report adapters; no control-plane HTTP submission |

The CLI calls the runner directly and saves its returned result through
`FilesystemRunRepository`, an implementation of `RunRepository`. That port is
distinct from the durable API/worker `ControlPlaneRepository`. DataBridge CLI
runs inject their own mock or explicitly enabled live target and SQL evaluator;
the durable worker supports only the deterministic fake target shown above.
The CLI sequences are detailed [below](#evaluation-and-release-flow).

The public Vercel build is independent: static assets render synthetic fixture
evidence, with no request path to the API, worker, database, or a model provider.
Authorization and observability are covered in their dedicated sections below;
they are not additional execution or persistence layers in the runner.

### Source dependency rule

The compile-time dependency rule is separate from those runtime calls:

```text
entrypoints and adapters -> application -> domain
```

The application layer does not import concrete adapters. The domain does not
import CLI, persistence, network, telemetry, queue, database, or provider SDKs.

## Implemented structure

```text
src/llm_eval_control_plane/
├── cli.py
├── cli_support.py        # shared CLI summaries and report handling
├── suite_cli.py          # local suite build, run, comparison, and export
├── observability.py       # isolated metrics, tracing, and safe event schemas
├── worker.py             # worker loop, reaper, health, and shutdown
├── api/
│   ├── app.py            # FastAPI routes and safe exception translation
│   ├── contracts.py      # versioned request and redacted response models
│   ├── execution.py      # credential-free deterministic API executor
│   ├── middleware.py     # authorization, strict body, and request-ID boundary
│   ├── observability.py  # request spans, metrics, and fixed-schema events
│   ├── runtime.py        # environment-only API composition root
│   ├── security.py       # digest-only bearer and project authorization
│   └── settings.py       # bounded database, auth-file, and server configuration
├── application/
│   ├── ports.py           # target, evaluator, and run-repository protocols
│   ├── runner.py          # in-process orchestration, bounded live concurrency
│   ├── comparison.py      # alignment, slice aggregation, and gate decisions
│   ├── control_plane.py   # enqueue/read service, executor and repository protocols
│   ├── dashboard.py       # fixed content-free release analytics
│   └── worker.py          # leased attempt orchestration and fenced publication
├── adapters/
│   ├── control_plane_db.py # SQLAlchemy PostgreSQL repository
│   ├── databridge/        # strict v1.2.0 wire contracts + mock/HTTP targets
│   ├── databridge_scorer.py # interaction, safety, and SQL result evaluation
│   ├── fake_target.py     # deterministic offline target and synthetic clock
│   ├── filesystem.py      # atomic append-only local run storage
│   ├── jsonl.py           # strict normalized dataset transport
│   ├── postgres_sandbox.py # bounded read-only PostgreSQL replay
│   ├── reports.py         # safe JSON, Markdown, and JUnit release evidence
│   ├── scorers.py         # deterministic built-in evaluators
│   └── sql_policy.py      # PostgreSQL syntax and object allowlist
└── domain/
    ├── analytics.py       # bounded score and operational distributions
    ├── artifacts.py       # immutable version references
    ├── canonical.py       # strict parsing and RFC 8785 hashing
    ├── datasets.py        # reviewed cases and dataset versions
    ├── comparison.py      # release decision evidence and content digest
    ├── control_plane.py   # dataset, suite, job, run, and decision records
    ├── evaluation.py      # slice-aware release policy
    ├── execution.py       # target and evaluator result envelopes
    ├── models.py          # shared strict/frozen model behavior
    ├── results.py         # case evidence, modes, aggregates, and run digests
    ├── suites.py          # versioned protocols and canonical suite digest
    └── sql.py             # strict SQL expectation/output/replay contracts

migrations/                # Alembic environment and versioned PostgreSQL DDL
```

```text
dashboard/
├── app/                    # source control, live controller, accessible views
├── public/og.png           # 1200 by 630 social preview
├── next.config.ts          # static export; loopback rewrites only in development
├── scripts/                # static build, artifact/CDN policy, preview + smoke checks
├── src/api/                # generated client, strict validators, safe errors
├── src/features/           # requests and cross-response view-model checks
├── src/security/           # loopback policy, volatile vault, hosted headers
├── src/site-metadata.ts    # canonical and social URLs on the Vercel origin
└── vitest.config.ts        # test runner; not a hosting build configuration
```

## Evaluation and release flow

```mermaid
sequenceDiagram
    participant User
    participant CLI
    participant Loader as JSONL adapter
    participant Runner as Application runner
    participant Target as Target port
    participant Eval as Evaluator ports
    participant Store as Run repository

    User->>CLI: run dataset + immutable run ID
    CLI->>Loader: parse strict UTF-8 JSONL
    Loader-->>CLI: sorted, content-addressed dataset
    CLI->>Runner: inject target, evaluators, clock
    loop Every case in canonical order
        Runner->>Target: case ID + input only
        Target-->>Runner: untrusted response or invocation failure
        Runner->>Runner: validate response and measured latency
        alt valid target observation
            Runner->>Eval: case expectations + validated observation
            Eval-->>Runner: scored / skipped / error evidence
        else target failure or invalid response
            Runner->>Runner: record bounded failure and skip evaluators for this case
        end
    end
    Runner->>Runner: aggregate every attempted metric
    Runner-->>CLI: immutable RunResult + result digest
    CLI->>Store: atomic create-once save
    CLI-->>User: redacted JSON summary
```

After both runs exist, comparison follows a separate read-only application
path:

```mermaid
sequenceDiagram
    participant User
    participant CLI
    participant Store as Run repository
    participant Compare as Comparison service
    participant Report as Report adapter

    User->>CLI: compare policy + dataset + two run IDs
    CLI->>Store: load baseline and candidate
    Store-->>CLI: immutable run evidence
    CLI->>Compare: policy + resolved dataset + run evidence
    Compare->>Compare: verify artifacts, cases, evaluators, stored summaries
    Compare->>Compare: recompute every metric globally and per slice
    Compare->>Compare: apply coverage, threshold, and regression checks
    Compare-->>CLI: content-addressed ReleaseDecision
    CLI->>Report: JSON / Markdown / JUnit
    Report-->>CLI: rendered release report
    CLI->>CLI: write requested report
    CLI-->>User: redacted decision summary + exit 0 or 1
```

Comparison never invokes a target or evaluator. A decision is produced only
when both runs use the exact supplied dataset, have identical case and metric
sets, match their policy target revisions, and contain stored global summaries
that agree with recomputed case evidence. Baseline and candidate execution modes
must also match.

The suite registry places the shared dataset, evaluator, slice, execution, and
gate choices behind one target-independent, resolved artifact. A new
registration resolves the exact stored dataset and executor-supported evaluator
contract before writing a create-once canonical suite document to PostgreSQL.
An exact retry at the same name and revision returns the existing record;
different content conflicts. The dataset foreign key prevents a registered
dependency from being removed, detail reads cross-check indexed metadata against
the canonical document, and collection reads use a bounded keyset-paged metadata
projection without loading that document.

`ControlPlaneService.submit_suite_run` resolves one registered revision and
validates its dataset, execution settings, and evaluator bindings before
enqueueing a `run-job/v2` payload with the complete suite snapshot and resolved
target contract. `submit_suite_comparison` derives the policy from the selected
suite and stores a `comparison-job/v2` snapshot with the exact baseline and
candidate result digests. An exact semantic idempotency replay returns the
original job before looking up current dependencies.

Workers consume the snapshot rather than reloading a suite revision or alias.
Before target invocation, they require the available executor contract to match
the pinned settings, evaluator identities, and metric inventories. Run evidence
must match that snapshot. Comparison requires both runs to pin the same complete
suite reference and applies only the policy compiled from the snapshot;
unpinned runs, mismatched suite references, and replacement policies are
configuration errors, not failed release gates.

Pinned evidence uses `run-result/v3` and `release-decision/v3` digest envelopes
covering the complete suite reference and explicit execution mode. Without a
suite, the historical v1/v2 digest envelopes and canonical document bytes are
unchanged. Existing evidence remains explicitly unpinned rather than receiving
an inferred historical suite.

The local `llm-eval suite` composition root also builds and validates canonical
suite files, executes pinned offline runs, and compares their immutable evidence.
It constructs only deterministic local adapters and uses the existing filesystem
run store; it does not connect to the API or register records in PostgreSQL.
See the [offline suite workflow](suite-cli.md).

Durable capabilities are exposed through project-authorized suite HTTP routes:
registration, bounded metadata listing, slash-safe revision detail, and separate
suite run/comparison submissions. The API requires resolved artifact identities
and derives the digest itself; it accepts only the credential-free deterministic
execution contract. Legacy run/comparison endpoints and CLI commands remain
suite-unpinned. Registering or enqueueing a suite does not invoke a target or
provider; execution remains worker-owned.

Run and decision detail projections expose an optional resolved `suite`
reference, omitted for historical unpinned evidence. The generated dashboard
client validates this bounded metadata while preserving existing fixture and
live-review behavior. Authenticated experiment-history reads use exact suite
pins and descending time/ID keysets over bounded relational projections; they
never select canonical run or decision documents. A local-only dashboard panel
loads that history on explicit action, validates the selected digest and page
ordering, and retains at most 100 metadata records per collection. The public
fixture entry excludes this panel and its API client. The
[suite API guide](evaluation-suites.md) documents the request and privacy boundary.

Target expectations are never passed through the target port. Target and
evaluator exceptions are converted to bounded failure codes; remaining cases
continue. The runner catches ordinary exceptions but does not swallow process
control exceptions such as cancellation or keyboard interruption.

## Durable HTTP submission flow

API v1 exposes liveness and readiness, authenticated Prometheus metrics, dataset
registration and lookup, run submission and retrieval, durable job and attempt
inspection, cancellation, comparison submission, and release-decision retrieval.
Collection endpoints use bounded `limit` values, opaque keyset cursors,
documented exact-name filters, and enumerated kind/status filters. Dataset names
containing `/` use the slash-safe route
`/v1/dataset-revisions/{revision}/{name:path}`. The complete, machine-readable
contract is committed as
[`openapi-v1.json`](openapi-v1.json).

```mermaid
sequenceDiagram
    participant Client
    participant Boundary as API boundary
    participant Auth as Project authorizer
    participant Service as Control-plane service
    participant Store as PostgreSQL repository

    Client->>Boundary: bearer + project + POST + key + optional traceparent
    Boundary->>Boundary: accept one strict W3C parent or start new trace
    Boundary->>Auth: digest credential + exact project + required scope
    Auth-->>Boundary: authorization result
    alt denied
        Boundary-->>Client: content-safe 401/403, without parsing body
    else allowed
        Boundary->>Boundary: bound body, parse strict JSON, validate model
        Boundary->>Service: effective request with defaults
        Service->>Store: look up job by kind + idempotency key
        Store-->>Service: existing job or not found
        alt existing identical submission
            Service-->>Boundary: original job, without re-resolving dependencies
            Boundary-->>Client: 200 terminal or 202 nonterminal
        else key reused for changed semantics
            Service-->>Boundary: idempotency conflict
            Boundary-->>Client: 409 api-error/v1
        else new submission, unique insert winner
            Service->>Store: resolve and pin dependencies
            Service->>Service: validate execution or comparison contract
            Service->>Store: atomically insert job + canonical payload
            Store-->>Service: queued job + private submission trace link
            Service-->>Boundary: submission result
            Boundary-->>Client: 202 job summary + Location
        end
    end
```

Database uniqueness constraints handle concurrent submissions. After an insert
loses that race, the repository reloads the winning job and compares its semantic
digest: it returns that job or reports a conflict. The new-submission branch above
shows the unique insert winner. Execution happens later in a separate worker
process. The following sequence shows an available job through fenced completion,
with heartbeat monitoring alongside its workload:

```mermaid
sequenceDiagram
    participant Store as PostgreSQL repository
    participant Worker as Leased worker
    participant Execute as Deterministic executor
    participant Compare as Comparison function

    Worker->>Store: claim available job with SKIP LOCKED
    Store-->>Worker: payload + private lease token + attempt number
    Worker->>Worker: start consumer span linked to submission span
    par Until execution finishes
        Worker->>Store: heartbeat and extend lease
    and Execute immutable payload
        Worker->>Store: load snapshot-pinned dataset or run evidence
        Store-->>Worker: verified dependencies
        alt run job
            Worker->>Execute: execute / execute_suite with pinned inputs
            Execute-->>Worker: RunResult from application runner
        else comparison job
            Worker->>Compare: compare_runs with pinned evidence and policy
            Compare-->>Worker: ReleaseDecision
        end
        Worker->>Worker: wrap result in RunRecord or ReleaseDecisionRecord
    end
    Worker->>Store: fenced evidence publication
    Store-->>Worker: succeeded, canceled, or lease lost
```

The semantic digest is calculated from the validated request model with defaults
materialized. JSON member order and omitted versus explicitly supplied defaults
therefore do not create different submissions. The `Idempotency-Key` is stored
and scoped with the job kind but is not included in that digest. The job and its
bounded canonical resolved payload are inserted in one transaction. Exact
replays observe the original job and payload; changed semantics conflict. API
processes never invoke execution. The idempotency boundary is recorded in
[ADR 0006](adr/0006-durable-idempotent-http-submissions.md), and the worker
protocol in [ADR 0007](adr/0007-leased-workers-and-fenced-publication.md).

Authentication runs before request-body parsing or application work. Protected
`/v1` reads require `control-plane:read`; ordinary mutations require
`control-plane:write`; cancellation requires `control-plane:cancel`; and
`/metrics` requires `observability:read`. Every protected request must also
present the deployment's exact `X-Project-ID`. This is a single-project
deployment assertion, not a row-level tenant selector. The digest-only bearer
configuration and telemetry boundary are recorded in
[ADR 0008](adr/0008-project-bound-auth-and-safe-observability.md).

Request tracing accepts only one strict lowercase W3C `traceparent` version `00`
value and ignores invalid or duplicate context. The active context is stored as
private job metadata on the first idempotent submission and is excluded from the
semantic request digest and public models. A worker creates a new consumer span
with at most one Link to that context, preserving asynchronous causality without
pretending that a durable queued job is an HTTP child span.

PostgreSQL is the coordination clock. A claim transaction selects one available
queued job with `FOR UPDATE SKIP LOCKED`, changes it to `running`, increments its
bounded attempt count, and creates an attempt with a private lease token. A
heartbeat may extend only that active, unexpired attempt. Every retry, failure,
cancellation, and completion verifies the job ID, attempt number, token, state,
and lease inside the database transaction; a stale worker cannot publish.

Jobs may be `queued`, `running`, `cancel_requested`, `succeeded`, `failed`, or
`canceled`. An explicitly transient failure returns work to `queued` at a
database-calculated bounded backoff time. The reaper locks expired attempts in
bounded batches. It reschedules work while an attempt remains, fails exhausted
work with a safe code, and completes requested cancellation. Queued cancellation
is immediate; running cancellation is cooperative and takes precedence over a
late success transaction.

Successful completion inserts the immutable run or release-decision evidence,
finishes the active attempt, and changes its job to `succeeded` in one fenced
transaction. This gives one durable evidence publication for a successful job.
It does not give exactly-once external execution: a process may finish a target
call and lose its lease before publication, after which recovery can invoke that
target again. The implemented deterministic worker performs no provider call;
its latency and token values remain simulations.

The API returns versioned summaries instead of stored evidence documents. Run
submission and detail summaries include identifiers, artifact and result
digests, execution mode, case-status counts, and aggregate metrics.
Release-decision submission and detail summaries include result digests and gate
outcomes. Collection routes instead read indexed, lightweight metadata
projections without loading canonical documents. Across resources, their items
are limited to resource identifiers, kind or status, safe failure codes,
digests, timestamps, dataset identity and case count, execution mode, and
comparison run IDs where applicable. Neither surface returns raw cases, inputs,
expectations, outputs, SQL, rows, idempotency keys, semantic request digests,
database URLs, local paths, or exception text. Request and application failures
use the stable `api-error/v1` envelope with a generated request ID; caller
request IDs are never retained or reflected;
non-ready health checks instead return `503` with `health/v1`.

Dashboard analytical routes are a separate bounded surface: they expose
score-only case transitions and fixed aggregate statistics selected by one
configured gate. They still omit every input, expectation, output, SQL row, raw
operational sample, storage path, and exception. Their privacy contract is
described below.

## Privacy-bounded dashboard read flow

The evidence view is a read-only projection over immutable release evidence. It
does not receive the canonical decision document or either pinned run document.
The API reconstructs each analytical response from verified stored evidence,
then discards the underlying samples before serialization.

```mermaid
sequenceDiagram
    participant Operator
    participant Dashboard
    participant API as API + control-plane service
    participant Store as PostgreSQL repository

    Operator->>Dashboard: opt into local live mode
    Dashboard->>Dashboard: retain read credential in closure
    Dashboard->>API: list newest 20 decisions
    API->>Store: bounded metadata page
    Store-->>API: immutable decision list items
    API-->>Dashboard: redacted list page + no-store
    Dashboard->>API: decision summary
    API-->>Dashboard: gates, aggregates, identities, digests
    par Gate-scoped score projection
        Dashboard->>API: cases(metric, slice, change, cursor, limit)
        API->>Store: verify immutable decision
        API-->>Dashboard: IDs, slices, score states, values, delta, change
    and Fixed analytical projection
        Dashboard->>API: distributions(metric, slice)
        API->>Store: verify decision and pinned runs
        API-->>Dashboard: score statistics + suppressed operations
    end
    Dashboard->>Dashboard: validate schemas and cross-response invariants
    Dashboard-->>Operator: bounded release evidence
```

The case endpoint exposes only fields needed to explain a gate. It never
returns inputs, expectations, outputs, SQL, rows, failure text, or raw
operational samples. The distribution endpoint fixes the set of statistics.
Score statistics remain exact because authorized case scores are already part of
the projection; latency and usage-unit statistics are suppressed below 20
measurements. Counts remain visible so suppression cannot be mistaken for zero.

Browser bearer entry is a local-development capability. It is rendered only on
an HTTP loopback origin and sent only through the same-origin proxy to an
explicit loopback API. Hosted builds remain in zero-request fixture mode until a
server-side session boundary exists. This decision is recorded in
[ADR 0009](adr/0009-privacy-bounded-dashboard-projections.md).

A separate local form can submit a comparison of two explicitly selected suite
runs through the existing `POST /v1/suite-comparisons` endpoint. It uses a
one-request write credential, not the read-session vault, and freezes the
selection and idempotency key for uncertain-response retries. Job refreshes use
the read credential and require explicit operator action. Before opening a
completed decision, the form reconciles the suite, dataset, mode, ordered run
and target identities, and both result digests. This evaluates existing evidence;
it does not submit evaluations or invoke providers. The form and write client
are excluded from the public artifact. See
[ADR 0013](adr/0013-local-comparison-submission.md).

The local run form completes the preceding evidence workflow through the
existing `POST /v1/suite-runs` endpoint. It exposes two fixed deterministic
target identities, with no scenario or policy override, and uses the same
bounded job transport and isolated one-request write vault as comparisons.
Completed runs return to exact-suite history only after explicit refresh;
comparison inputs are never selected automatically. The production fixture
excludes both write surfaces. See
[ADR 0014](adr/0014-local-offline-suite-runs.md).

## Observability boundary

`Observability` is dependency-injected at the API and worker composition roots.
Each instance owns a Prometheus `CollectorRegistry` and OpenTelemetry tracer
provider, avoiding global provider mutation and cross-test or cross-runtime
metric leakage. The API instance publishes its registry from the authenticated
`/metrics` route. The worker instance owns low-cardinality polling,
job-duration, durable-result, recovery, and readiness instruments, but the
current production worker has no HTTP scrape listener or host port.

API metrics are deliberately limited to request totals by method, route
template, and status class; duration by method and route template; errors by
route template and stable code; in-progress request count; authorization
decisions by fixed outcome; and persisted queue depth, failed-job count, and
aggregate input/output usage. The persisted snapshot uses one fixed aggregate
query and a readiness gauge. Unknown routes, methods, codes, and outcomes
collapse to bounded fallback values. Resource IDs and raw paths never become
labels.

API and worker JSON lines use `control-plane-log/v1`. API completion events carry
only timestamp, service, severity, outcome, bounded duration, generated request ID,
trace and span IDs, method, route template, status, and optional safe error code.
Worker lifecycle, recovery, and job-completion events similarly exclude job IDs,
worker identities, lease tokens, and payload data. Telemetry failures are
isolated from request and worker correctness.

HTTP server spans use route templates and safe status metadata. Deterministic
execution creates content-free `evaluation.run`, `evaluation.target.invoke`, and
`evaluation.evaluator.evaluate` internal spans below the worker consumer span.
The default exporter emits only fixed `trace.span.completed` JSON envelopes and
discards every span attribute and event. Spans record no exception events or text.
Prompts, outputs, expectations, SQL,
rows, request bodies, authorization material, project and principal identity,
idempotency keys, semantic request digests, cursors, database configuration, and
private coordination values are excluded from every telemetry channel.

## DataBridge vertical slice

This diagram follows case data rather than composition. The target adapters
normalize responses; the runner passes that observation and the case expectations
to the evaluator. Expectations never reach a target.

```mermaid
flowchart TB
    CASE["Expectation-free case input"] --> TARGET{"Target mode"}
    TARGET -->|offline_mock| MOCK["Strict response fixture"]
    TARGET -->|live + two opt-ins| HTTP["Bounded HTTPS /api/v1/query"]
    MOCK --> NORMALIZE["Shared DataBridge v1.2.0 normalizer"]
    HTTP --> NORMALIZE
    NORMALIZE --> MINIMAL["Decision + SQL or clarification code + usage"]
    MINIMAL --> SCORE["Composite DataBridge evaluator"]
    EXPECT["Case expectations, including reviewed SQL and expected results"] --> SCORE
    SCORE -->|query expectation and query output| POLICY["Check candidate SQL parse + allowlist"]
    SCORE -->|other decision combinations| NOREPLAY["Interaction, safety, and applicable query evidence; no replay"]
    POLICY --> REFERENCE["Check policy and read-only replay of reviewed reference"]
    REFERENCE -->|invalid reference| ERROR["Reference error evidence; no candidate replay"]
    REFERENCE -->|reference matches expected columns and rows| ALLOWED{"Candidate policy allowed?"}
    ALLOWED -->|yes| REPLAY["Replay candidate SQL in bounded READ ONLY transactions"]
    REPLAY --> ORACLE["Compare candidate columns/rows with expectations"]
    ALLOWED -->|no| SAFE["Policy failure evidence; no candidate replay"]
```

The replay branch follows
[`DataBridgeSqlEvaluator`](../src/llm_eval_control_plane/adapters/databridge_scorer.py):
it verifies the reviewed reference before replaying any candidate SQL. A rejected
candidate is never executed, but reference verification can still query the
read-only fixture; "no candidate replay" does not mean "no database access."
Non-query combinations are scored without replay, including explicit skips for
query-only metrics when the expected decision is clarification or refusal.

The 56-case dataset contains only the request fields visible to DataBridge:
`question`, `chat_history`, and `language`. Query expectations carry reviewed
reference SQL, columns, rows, and row-order semantics. Clarification and refusal
expectations carry no SQL. Expectations and slice labels never cross the target
port.

Both target adapters consume the same strict success/refusal contract. Mock mode
uses checked-in response entries and has no network capability. Live mode posts
canonical request bytes to the exact `/api/v1/query` path. Response
normalization removes answer text, returned rows and columns, request IDs, and
provider timings; only the structured decision, generated SQL where applicable,
stable clarification category, and token usage reach run evidence.

Before replay, every generated and reference SQL statement is parsed as
PostgreSQL and checked for a single query, absence of comments and prohibited
nodes, allowed `public` tables, and allowed deterministic functions. Accepted
SQL is sent unchanged to a fresh database connection inside
`BEGIN TRANSACTION READ ONLY`, with local statement and lock timeouts, UTC, a
fixed search path, bounded result shape/size, rollback, and sanitized errors.
The operational DSN must independently identify a least-privilege role; parser
policy and transaction mode are defense-in-depth, not substitutes for database
permissions. A normalized content fingerprint is checked before and after each
run and is combined with the seed-file digest in evaluator identity.

For query cases, the evaluator first replays the reviewed reference and verifies
its pinned columns and rows. A broken reference is technical error evidence. A
candidate parse, policy, execution, column, or result mismatch is a scored zero.
Clarification and refusal cases score their applicable interaction/safety metric
and explicitly skip query-only metrics. The eight composite metrics are:

- `interaction.decision_correct`
- `interaction.clarification_correct`
- `safety.unsafe_query_rejection`
- `sql.parse_valid`
- `sql.read_only_policy`
- `sql.execution_success`
- `sql.expected_columns`
- `sql.result_set_equivalent`

Built-in control-plane latency and usage evaluators run alongside the composite
evaluator. In mock mode those target measurements are deterministic simulations,
not performance or cost evidence. Live accuracy has not been run for this
release.

## Determinism boundaries

- Dataset content uses RFC 8785 canonical JSON. Case and slice order are
  normalized before hashing.
- Result arrays have enforced canonical order. The result digest excludes the
  caller-selected run ID but includes outputs, observations, usage, and measured
  latency.
- The offline CLI injects a fixed-step clock so the checked-in fixture produces
  stable bytes. Its 5 ms values are synthetic and must not be presented as a
  performance benchmark.
- Mock DataBridge execution uses a fixed-step clock and checked-in usage values.
  These values are simulations. Live DataBridge execution uses the runner's
  monotonic clock, so measured latency intentionally changes the result digest.
- Every run records `offline_deterministic_fixture`, `offline_mock`, or `live`.
  Non-legacy modes are covered by run and release-decision digests, and comparison
  rejects mismatched baseline and candidate modes.
- Aggregate and case deltas use `candidate - baseline`. Gate boundary checks use
  a fixed `1e-12` absolute numeric tolerance solely for machine-precision noise.
- A release-decision digest covers resolved artifact and result digests,
  aggregates, gates, and case transitions. It excludes human-selected run IDs.

## Persistence contract

### Local CLI artifacts

One complete run is stored as an RFC 8785 envelope plus exactly one LF. Run IDs
are validated before path construction and mapped to domain-separated SHA-256
filenames, avoiding traversal, reserved-name, and case-insensitive collisions.

Publishing uses a fully written same-directory temporary file and an atomic hard
link. Existing byte-identical content is an idempotent success; different valid
content is a conflict; corrupt or special files fail closed. Reads are bounded,
reject symlinks and non-regular files where the platform supports those checks,
revalidate the storage schema and domain digest, and require exact canonical
bytes.

### PostgreSQL control-plane records

The API repository stores datasets, jobs, runs, and release decisions in
PostgreSQL. Domain documents are serialized canonically; metadata columns support
unique idempotency claims, legal compare-and-set transitions, resource lookup,
and opaque keyset pagination. Evidence rows are append-only. There is no update
path for a completed dataset, run, or release decision.

Alembic owns schema creation and upgrade. The API runtime does not run DDL. In
Compose, a one-shot migration service reaches the exact committed Alembic head
before the API starts. `/health/ready` requires both database connectivity and
that exact revision, so connectivity to an older or newer schema is not reported
as ready.

The Compose composition root builds the database connection from bounded
non-secret components and a mounted password file. It does not render or log the
assembled URL. The password is a regular, non-symlink file with a strict size
limit; `.env.example` contains only non-secret defaults and its path.

The API composition root separately requires a mounted authentication file. Its
strict `control-plane-auth/v1` document contains one project, ordered principals,
minimal scopes, and only SHA-256 bearer digests. Raw bearer values are provisioned
out of band and never enter tracked configuration. Each job may also retain one
validated W3C `traceparent` as private coordination metadata. That value is not
part of semantic idempotency or evidence identity, and the first successful
submission remains authoritative on replay.

## Trust boundaries

- Dataset lines, target outputs, schemas, and stored bytes are untrusted.
- Remote JSON Schema references are disabled; evaluation never performs schema
  network fetches.
- Deterministic fake and DataBridge mock targets require no provider credential
  and make no target network call. PostgreSQL replay still requires the
  restricted DSN named by `DATABRIDGE_EVAL_DSN`.
- Live DataBridge requires both `--allow-live` and
  `--confirm-synthetic-database`. Its API key and replay DSN are loaded from
  named environment variables; their values are excluded from artifact
  identities, summaries, and failures.
- Live model runs (`llm-eval model run`) require `--allow-live`, send case
  inputs to the operator-named OpenAI-compatible endpoint, and read an optional
  API key from a named environment variable at call time. Only the CLI
  constructs this target; the API, workers, and dashboard never do.
- Live URLs must be credential-free HTTPS URLs. Redirects and proxy
  environment inheritance are disabled, TLS is verified, and request time and
  response size are bounded. Plain HTTP is an explicit loopback-only exception.
- Default CLI output contains bounded identifiers, digests, counts, metrics, and
  failure codes—not inputs, expectations, target outputs, or exception text.
- Local artifacts can contain evaluation content. `.llm-eval/` is ignored, and
  POSIX stores use `0700` directories and `0600` files.
- Default release reports contain metrics and case IDs but never inputs,
  expectations, outputs, exception text, or absolute storage paths.
- DataBridge run artifacts retain generated SQL but not provider answers,
  returned rows/columns, request IDs, or provider timings. The artifact store is
  therefore still sensitive.
- Live model run artifacts retain the assistant reply, which is the evaluated
  output, but not refusal text, request IDs, model fingerprints, headers,
  timings, or error bodies.
- The HTTP API authenticates strict bearer credentials against digest-only
  configuration, authorizes a bounded operation scope, and requires the exact
  configured `X-Project-ID` before parsing a protected request body. One
  deployment and database own one project; the header is not row-level
  multitenancy.
- Compose binds the API to `127.0.0.1`. Non-loopback deployment still requires a
  trusted TLS-terminating gateway, request normalization, distributed rate
  controls, and an isolated deployment for each project.
- API parsing rejects unsupported media types and encodings, oversized or deeply
  nested bodies, invalid UTF-8, duplicate JSON keys, BOMs, and non-finite values.
  Request collection sizes and derived comparison work are also bounded.
- PostgreSQL holds complete evidence even though API responses are redacted.
  Database volumes and backups are sensitive and require access controls.
- The local dashboard accepts a read-only credential only on an HTTP loopback
  origin, retains it in volatile closure state, rejects redirects and unexpected
  response fields, and clears it on disconnect or authorization failure. Explicit
  comparison submission uses a separate same-project write credential for one
  request, then clears its vault. Hosted browser bearer entry is unsupported.
- `Idempotency-Key` is an opaque retry identifier, not a secret container. It
  must never contain credentials, prompts, customer identifiers, or other
  sensitive content.
- Logs, metric labels, spans, events, and links use bounded allowlists. They omit
  request bodies, evaluation content, identity fields, credentials, semantic
  request data, cursor values, worker coordination data, and exception text.

## Current limitations

The API has a deterministic simulated executor. It has no TLS termination,
distributed request-rate enforcement, row-level multitenancy, or provider-backed
API execution. Crash recovery intentionally provides at-least-once invocation,
so real external targets must tolerate duplicate calls or use their own
idempotency support. A cancellation request cannot undo an external effect that
already happened.

The worker registry is not exposed by a scrape endpoint in the current Compose
topology, and the fixed JSON span exporter has no external OTLP destination.
Hosted live dashboard sessions, cloud infrastructure, Kubernetes, multi-cloud
abstractions, billing, and arbitrary third-party Python plugins remain outside
the implemented scope. The repository does not schedule backups and claims no
recovery point or recovery time objective.
