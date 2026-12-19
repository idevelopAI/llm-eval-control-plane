# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.1] - 2026-12-19

### Fixed

- `llm-eval model run --output-format json` now removes one surrounding
  Markdown code block before parsing a reply. Real models, such as
  `qwen2.5:1.5b` on Ollama, wrap JSON in ```` ```json … ``` ```` even when told
  not to, so correct answers were stored as text and scored as wrong. Model
  judges already accepted one code block and now share the same parser. Target
  digests are unchanged; runs made with v0.2.0 that stored a fenced reply as
  text keep it, so rerun them to compare against new runs.

## [0.2.0] - 2026-12-18

### Added

- `llm-eval model run --judge-rubric-file … --judge-model …` grades each reply
  with a model judge against your rubric. The judge model, endpoint, rubric
  text, metric name, and sampling settings are pinned in the evaluator digest;
  only the score is stored, and unusable judge replies are errors that fail
  coverage. Judges run only in live runs. See ADR 0018.
- `llm-eval model run` evaluates a real model through any OpenAI-compatible
  chat completions API, such as OpenAI, Ollama, or vLLM. It requires
  `--allow-live`, reads the API key from a named environment variable, and pins
  the endpoint, model, system prompt, and sampling settings in the target
  digest. `examples/model` holds a bilingual example dataset and release
  policy. See ADR 0017 and `docs/model-evaluation.md`.
- Live runs accept `--concurrency N` (up to 32) to send several cases at once.
  Results keep dataset order, the run records its concurrency, and comparisons
  require both runs to use the same value.
- `pnpm run port:next-patch <version>` ports the Next.js lint-plugin security
  patch to a new Next.js release in one step and proves it still applies.
- `pnpm run deploy:demo` checks, deploys, and verifies the static demo on both
  Vercel origins and prints the release-record entry. `--dry-run` and
  `--verify-only` deploy nothing.
- Dashboard links are shareable: the address keeps the decision, selected gate,
  and slice lens (`?decision=…&metric=…&slice=…&lens=…`) beside the section
  hash, so a copied link reopens the same gate's evidence.
- The dashboard downloads release reports in Markdown, JSON, and JUnit XML. The
  public demo serves reports rendered from the README quickstart by
  `scripts/export_demo_reports.py`, which a test keeps byte-identical to the
  CLI; live mode reads them from the new endpoint below.
- `GET /v1/release-decisions/{decision_id}/report?format=json|markdown|junit`
  returns the same score-only report as `llm-eval suite compare`. The API
  contract version moves from 1.7.0 to 1.8.0 for this addition.
- Every new gate result records its evidence strength: the number of paired
  cases and an approximate 95% range for the mean case delta. Reports and the
  dashboard show it, so a regression that sits inside case-to-case variation is
  visible. The range never changes a gate's status. See
  [ADR 0016](docs/adr/0016-gate-evidence-strength.md).
- Gates accept an optional `min_cases`. A gate whose baseline or candidate
  scores fewer cases fails with the new `insufficient_evidence` code. The API
  contract version moves to 1.9.0.

### Changed

- New release decisions use the `release-decision/v4` digest envelope, so their
  digests differ from earlier releases for the same inputs. Existing decisions,
  and suites without `min_cases`, keep their bytes and digests.
- The run runner is no longer strictly serial: live runs may overlap cases.
  Runs with concurrency above 1 use the `run-result/v4` digest envelope; serial
  runs, including every existing run, keep their bytes and digests.

## [0.1.3] - 2026-12-17

### Changed

- Updated PostgreSQL to 18.7 in Compose, every database-backed CI gate, and
  the local test guide.
- Updated Python dependencies: FastAPI 0.165.2, httpx 0.29.0, OpenTelemetry
  1.46.1, pydantic 2.14.4, Ruff 0.17.6, SQLAlchemy 2.1.10, sqlglot 30.38.0
  (upper bound widened to `<30.39`), Typer 0.29.3, and uvicorn 0.55.0.
- Updated dashboard dependencies: Next.js and `eslint-config-next` 16.5.0,
  Vite 8.4.2, Vitest 5.1.2, jsdom 31.3.0, axe-core 4.14.1,
  `@testing-library/user-event` 14.6.15, and the IBM Plex fonts. The lint-plugin
  `fast-glob` security patch and its override are ported to
  `@next/eslint-plugin-next` 16.5.0.
- Updated the `astral-sh/uv` container image to 0.13.10 and the current Python
  3.14 base image digest. Every CI workflow now installs uv 0.13.10, and a
  hardening test fails when a workflow's uv differs from the container's.
- Updated `astral-sh/setup-uv` to 10.4.2 and the CodeQL actions.

### Security

- Required `filelock` 4.3.0 or later for the December 2026 advisory set that
  failed the scheduled Security Gate; the lockfile resolves 4.6.1.
- Added dashboard floors for `cross-spawn` 7.1.1, `minimatch` 11.0.13, `terser`
  5.51.3, and `semver` 6.3.2 / 7.8.6, and removed the `picomatch` audit
  exception, which npm no longer reports.

### Fixed

- Next.js 16.5 builds no longer write an `AGENTS.md` instruction file into
  `dashboard/`; its new `experimental.agentUpgrade` default is turned off.
- The PostgreSQL `SKIP LOCKED` claim test now relies on PostgreSQL's
  `lock_timeout` instead of a 3-second timer, so slow CI runners no longer fail
  it.

## [0.1.2] - 2026-11-18

### Added

- Gate rows draw zero-based baseline and candidate score bars with a threshold
  marker and a "Pass at" caption. Scores bounded by one share a 0–1 axis;
  larger metrics such as latency scale to their own maximum. The bars are
  decorative for assistive technology, which reads the unchanged values.
- `/v1/runs` and `/v1/jobs` accept `order=desc` for newest-first pages, like
  `/v1/release-decisions`. The default stays ascending. The API contract
  version moves to 1.7.0 for this addition.

### Changed

- The social preview image and README screenshot show the current dashboard.
- The favicon matches the dark design: a charcoal tile with a grey baseline
  bar, a shorter violet candidate bar, and a white threshold line.
- The public demo fixture mirrors the README quickstart's real output: the
  same thresholds, regression budgets, names, decision digest, case slices, and
  distribution statistics, with identifiers kept in the synthetic namespaces.
- The dashboard header stays pinned while scrolling, and in local live mode it
  renders above the suite history and decision picker. The suite forms and
  the three operator-guide screenshots use the dark design.
- Updated the `astral-sh/uv` container base image to 0.13.7. Dependabot no
  longer proposes Python minor upgrades for the container image; the runtime
  stays on Python 3.14 until every locked dependency ships 3.15 wheels.
- Successful health probes are counted in metrics but no longer logged or
  traced; failed probes are still logged.
- Updated Python dependencies: FastAPI 0.162.2, Pydantic 2.14.3, SQLAlchemy
  2.1.8, Typer 0.28.0, sqlglot 30.30.0 (upper bound widened to `<30.31`),
  OpenTelemetry 1.45.2, Ruff 0.17.4, mypy 2.4.1, and pytest 9.2.0.
- Updated dashboard dependencies: Next.js 16.4.5, Vite 8.3.6, Tailwind CSS
  4.3.5, Vitest 5.1.0, and jsdom 31.0.0.
- Updated the current Python 3.14 container base image digest and the pinned
  CodeQL, `setup-uv` 10.3.3, and `pnpm/action-setup` 6.1.1 Actions.

### Fixed

- Suite CLI commands name the cause of a failure (missing or invalid run,
  mismatched dataset, existing output path, identical baseline and candidate)
  using only fixed messages, instead of one generic line.
- An empty slice lens no longer presents the previous gate's evidence as its
  own: the scope note marks it as outside the lens, and the empty ledger offers
  a way back to all gates.
- The README stack table lists the dashboard test tools in use (Testing
  Library and axe-core) instead of Playwright.
- Removed the cause of Dependabot's failing weekly dashboard updates.
  `eslint-config-next` moves to 16.4.5 to match Next.js, and the lint-plugin
  security patch and its `fast-glob` override are ported to
  `@next/eslint-plugin-next` 16.4.5, which still pins the affected
  `fast-glob`. The stale 16.4.2 patch had stopped every dashboard update with
  `ERR_PNPM_UNUSED_PATCH`.

### Security

- The dashboard lint toolchain requires `minimatch` 11.0.5
  (GHSA-g3hv-75wg-m249). The package is not part of the static demo.
- The dashboard audit ignores GHSA-fc5q-39xc-vjpf (`picomatch` <=4.0.7) only.
  GitHub withdrew that advisory on 2026-11-18 and no fixed release exists, but
  npm's audit service still reported it. Every other advisory still fails the
  gate, and the entry is removed once npm stops reporting it.

## [0.1.1] - 2026-10-30

### Changed

- The dashboard uses a single dark visual system: a black canvas with charcoal
  cards, a top bar with segmented pill navigation and slice filters, headline
  metrics as cards, one violet accent, and status colors reserved for pass and
  fail. One stylesheet replaces the layered base and override themes; markup,
  class names, and tests are unchanged. The README screenshot shows the new view.
- The public demo is served at <https://evalcontrol.vercel.app/>. Canonical and
  social metadata use the short origin; the original project domain still
  serves the same deployment.
- Updated FastAPI to 0.162.0, SQLAlchemy to 2.1.6, Alembic to 1.20.1, Ruff to
  0.17.3, and sqlglot to 30.25.0 (upper bound widened to `<30.26`); Next.js to
  16.4.3 and Vite to 8.3.5; the `astral-sh/uv` container base image to 0.13.6;
  and the pinned CodeQL and `setup-uv` Actions.

### Fixed

- Phone-width dashboards no longer clip the operational distribution table or
  long panel counts, and the verdict card no longer overflows the page between
  700 and 920px.
- The deployment-hardening contract allows slow CI runners up to 30 seconds to
  probe Docker Compose and 60 seconds to render its configuration.

### Security

- Security floors for the audit toolchain require `filelock` 4.2.1
  (CVE-2026-112907, CVE-2026-112913, CVE-2026-112940) and `msgpack` 1.2.3
  (CVE-2026-114613); both enter only through `pip-audit`'s cache.
- The dashboard lint toolchain requires `zod` 4.6.6 (GHSA-mrhx-c7xc-m3w5).
  Neither the runtime image nor the static demo includes these packages.

## [0.1.0] - 2026-10-23

### Removed

- Retired Sites hosting metadata, plugin and Worker dependencies, the alternate
  Vinext build, and the unused platform-authenticated hosted-read prototype.
  The Vercel static export is now the default production build, while native
  Next.js development retains the loopback-only local workflow. Build and proxy
  regression checks replace the obsolete runtime checks. Current documentation
  describes Vercel; former-host records are explicitly historical.

### Added

- A verified static-only Vercel export of the public synthetic dashboard, with
  CDN security headers, denied API/write routes, no server functions, and
  deployment instructions that exclude source and local credentials.

- Explicit local offline suite runs with two fixed deterministic target choices,
  one-request write credentials, safe same-key retries, manual job refresh, and
  return to completed suite history. A one-case echo starter and interactive
  registration helper complete the run → compare → gate-review walkthrough.
  No provider integration or hosted write surface is enabled.

- Explicit local baseline/candidate selection from suite history, a separate
  one-request write credential for comparison submission, same-key retries,
  manual job refresh, and result-provenance checks before detailed gate review.
  The read-only session and hosted fixture remain separate from this capability.

- Reproducible Python development environment with a committed `uv.lock`.
- Immutable artifact references and evaluation specifications.
- Target-independent, content-addressed evaluation suite versions that bind a
  resolved dataset, evaluator metric inventories, declared slices, fixed
  execution semantics, and release gates.
- A create-once evaluation-suite registry with exact dataset and executor
  validation, canonical PostgreSQL records, integrity-checked detail reads, and
  bounded keyset-paged metadata projections.
- Application-level suite-backed run and comparison submissions with semantic
  idempotency, full immutable snapshots in `run-job/v2` and
  `comparison-job/v2`, and worker execution independent of suite-registry lookup.
- Suite-pinned run and release evidence using `run-result/v3` and
  `release-decision/v3` digests, exact evaluator-contract validation, and
  comparisons that reject mixed suite identities or replacement policies.
  Historical unpinned evidence retains its canonical serialization and v1/v2
  digest contracts.
- An offline `llm-eval suite` authoring, validation, execution, and comparison
  workflow with bounded strict documents, resolved dependency checks, create-only
  canonical suite files, immutable run retries, and suite provenance in JSON,
  Markdown, JUnit, and safe run summaries. No server or provider key is required.
- Project-authorized suite registration, bounded metadata listing, slash-safe
  revision detail, and asynchronous suite run/comparison HTTP endpoints.
  Optional suite provenance is exposed on run and decision details without
  changing historical unpinned response documents; generated clients and strict
  dashboard validation accept only the resolved metadata projection.
- Deterministic metric gates with direction, threshold, and regression budget.
- Indexed, newest-first suite run and release-decision history with bounded,
  exact-pin cursor pages and project-authorized read endpoints. The maintenance
  migration projects only existing explicit suite pins, preserves canonical
  evidence bytes, and leaves legacy unpinned runs outside suite history.
- A local-only suite-history dashboard with exact revision/digest checks,
  independent catalog/run/decision pagination, strict metadata validation,
  stale-request cancellation, and session clearing on lost authorization.
  Each collection retains at most 100 records; the hosted fixture build remains
  request-free and excludes the history client and interface.
- Direct gate review from suite history, including decisions outside the recent
  collection. Detail reads must match the selected immutable evidence and suite
  pin before cases or distributions load; stale requests are canceled and failed
  selections retain only previously verified evidence.
- Project-authorized discovery of exact suite target groups and directed
  baseline/candidate target pairs, plus complete-identity filters on existing
  run and decision history. Group pages deduplicate persisted metadata and bind
  cursors to the suite and stream; filtered history cursors bind the complete
  target selection. No evaluation execution, new migration, or hosted capability
  is added.
- Local dashboard target and directed-pair selectors with full-identity filters,
  bounded group catalogs, cursor resets, stale-request cancellation, and exact
  pair verification before historical gate evidence loads. Group responses are
  metadata-only, lost authorization clears the local session, and the hosted
  fixture remains unchanged. The operator guide includes a synthetic-data
  screenshot of the grouped history view.
- RFC 8785 canonical JSON, strict JSONL datasets, and content-derived dataset
  identities.
- Provider-neutral target, evaluator, failure, case-result, metric-summary, and
  run-result contracts.
- A serial in-process runner with one invocation per case, sanitized failure
  continuation, canonical ordering, and coverage-aware aggregation.
- Exact, normalized-text, JSON-schema, numeric-tolerance, structured-refusal,
  latency, and usage evaluators.
- A credential-free deterministic target and synthetic clock for offline tests
  and demos.
- Atomic create-once local run persistence with owner-only POSIX permissions,
  opaque storage keys, bounded reads, and integrity validation.
- CLI commands to run offline datasets and inspect redacted run or case evidence,
  alongside JSON Schema inspection and specification validation.
- A normalized 100-case fixture with pinned dataset and result digests.
- Immutable aggregate, gate, case-transition, and release-decision contracts.
- Baseline comparison that verifies artifact alignment, recomputes stored
  evidence, and calculates global and slice aggregates.
- Absolute threshold, regression-budget, and coverage release gates for both
  higher-is-better and lower-is-better metrics.
- JSON, Markdown, and JUnit reports plus CI-safe `compare` exit codes.
- A pinned 40-case bilingual release fixture and credential-free GitHub Action
  that proves a seeded safety regression is blocked.
- Explicit `offline_mock` and `live` execution modes covered by run and release
  evidence digests.
- Strict DataBridge v1.2.0 mock and bounded HTTP target adapters for query,
  clarification, and policy-refusal decisions.
- A composite DataBridge evaluator for interaction decisions, clarification,
  unsafe-query rejection, PostgreSQL parsing and safety, execution success,
  expected columns, and result-set equivalence.
- SQLGlot PostgreSQL parsing plus allowlisted schemas, tables, functions, and
  syntax before database replay.
- Fresh, bounded read-only PostgreSQL transactions with normalized JSON-safe
  scalar evidence and content-safe failure codes.
- A pinned 56-case English/German DataBridge fixture, strict mock responses,
  four deliberate interaction/quality/safety regression overrides, the 12
  upstream adversarial SQL probes, a synthetic PostgreSQL seed, and source
  provenance with artifact digests.
- A `llm-eval databridge run` command for deterministic mock execution and
  explicitly opted-in live requests against synthetic DataBridge databases.
- Pre/post normalized PostgreSQL content verification tied to the reviewed seed
  digest, plus an offline CI gate backed by a digest-pinned PostgreSQL image and
  a no-write, no-temporary-table role.
- A versioned FastAPI control plane for registering dataset revisions,
  submitting evaluation and comparison jobs, inspecting job state, and paging
  redacted run and release-decision summaries.
- Durable PostgreSQL records for datasets, evaluation suites, jobs, runs, and
  release decisions, with SQLAlchemy repository ports and versioned Alembic
  migrations.
- Atomic semantic idempotency claims for run and comparison submissions,
  compare-and-set job transitions, and transactional evidence insertion with
  terminal job completion.
- A credential-free deterministic API executor, stable `api-error/v1`
  responses, sanitized request IDs, strict JSON handling, and bounded derived
  comparison work.
- A deterministic committed OpenAPI v1 document and a drift-checking export
  command that does not require a database or credentials.
- A hardened local Compose stack with a one-shot migration service, exact-schema
  readiness, loopback API binding, and file-mounted PostgreSQL secrets.
- Immutable resolved run and comparison payloads stored atomically with queued
  jobs, plus a six-state lifecycle with bounded attempt budgets and availability.
- PostgreSQL leased-worker claims using database time and
  `FOR UPDATE SKIP LOCKED`, durable redacted attempt history, heartbeats, bounded
  transient retry backoff, and concurrent expired-lease recovery.
- Fenced transactional run and release-decision publication, cooperative
  cancellation, and response-lost completion retry without stale-worker writes.
- A production worker runtime with graceful shutdown, a private fixed-content
  readiness file, a recovery loop, scale-safe identity, and hardened Compose
  deployment with no exposed worker port.
- A credential-free PostgreSQL worker recovery gate covering competing claims,
  crash recovery, cancellation races, attempt exhaustion, and evidence fencing.
- Project-bound bearer authentication with digest-only configuration, exact
  `X-Project-ID` assertion, and separate read, write, cancellation, and
  observability scopes.
- Privacy-safe `control-plane-log/v1` API and worker events, an authenticated
  API Prometheus endpoint, isolated low-cardinality worker instruments, and
  dependency-injected OpenTelemetry tracing.
- Strict W3C request-context acceptance, durable private submission trace
  metadata, asynchronous worker spans linked to their submission span, and
  content-free deterministic run, target, and evaluator spans.
- A least-privilege security workflow with locked dependency audit, Ruff
  security analysis, full-history redacted secret scanning, container
  vulnerability and configuration gates, and CodeQL `security-extended`
  analysis.
- Weekly uv, GitHub Actions, and Docker dependency updates, an
  implementation-specific threat model, an incident and recovery runbook, and
  static deployment-hardening tests.
- A responsive release-evidence workspace with accessible slice lenses,
  release-gate review, bounded case evidence, and fixed score, latency, and
  usage distributions.
- A dedicated fixture-only production graph for the public synthetic Site,
  backed by an accepted access decision and an exact deployed-artifact release
  record.

### Changed

- The offline target supports versioned, validated per-case scenario overrides
  for deterministic candidate-regression evidence.
- Documentation now describes the implemented Phase 2 release workflow and
  clearly separates synthetic fixture measurements from performance claims.
- Run and release comparison evidence now records execution mode and rejects a
  baseline/candidate comparison across different modes.
- Documentation now distinguishes deterministic DataBridge mock evidence from
  local PostgreSQL replay and unexecuted live-model accuracy.
- The API is now a second composition root alongside the CLI; both depend on
  application protocols rather than concrete persistence or execution adapters.
- Local service documentation now distinguishes simulated deterministic worker
  evidence from live-model measurements and documents the at-least-once external
  invocation boundary.
- Dataset, run, and release-decision collection routes now read bounded indexed
  metadata projections without loading complete canonical evidence documents;
  detail reads continue to validate the stored document against its indexes.
- Run and comparison submission handlers now validate and enqueue only. New or
  nonterminal submissions return `202`, terminal replays return `200`, and
  leased workers execute the pinned payload asynchronously.
- Durable replay coordination now combines semantic HTTP idempotency with
  exactly-once successful evidence publication while explicitly retaining
  at-least-once target or provider invocation.
- API v1 is now an authenticated single-project boundary. One deployment and
  database own one project; the exact project header is a routing assertion and
  does not provide row-level multitenancy.
- Accepted or generated request trace context is stored on the first durable job
  without changing the semantic request digest. Exact idempotency replays retain
  the original trace link.
- Production access logging now uses fixed-schema application events rather than
  raw Uvicorn access lines. Telemetry accepts only bounded route, outcome,
  duration, safe-error, and trace metadata.
- The dashboard now uses a solid-fill visual system with responsive navigation,
  failed-first review flow, keyboard-preserving interactions, and an updated
  release screenshot.
- The hosted fixture is publicly reachable while search indexing and every
  hosted-live data path remain separately disabled.
- Local Compose and every database-backed CI gate now use PostgreSQL 18.6 with
  its parent-directory volume layout; the recovery runbook defines the required
  major-version migration for existing PostgreSQL 17 volumes.
- Coupled CodeQL Action updates are grouped, and unsupported dashboard tooling
  majors are held until their plugin and runtime contracts are compatible.

### Security

- Pin transitive dashboard dependencies to patched `sharp` 0.35.4 and `js-yaml`
  4.3.2, addressing GHSA-rgj7-g3m4-5g8c and GHSA-2883-xcg3-v3hh without disabling
  the vulnerability gate or changing the hosted fixture boundary.
- Local evaluation artifacts are ignored by Git and target output disclosure is
  opt-in for one explicitly selected case.
- Default release reports omit case inputs, expectations, target outputs, and
  absolute local storage paths; report files use create-once semantics.
- DataBridge live credentials and replay DSNs are resolved only from named
  environment variables; their values are excluded from target identities,
  summaries, and sanitized failures.
- DataBridge HTTP calls require an explicit synthetic-database confirmation,
  HTTPS by default, disabled redirects and proxy inheritance, verified TLS,
  bounded time and response size, and strict response parsing.
- DataBridge response normalization drops answers, returned rows and columns,
  request IDs, and provider timings before persistence; generated SQL remains
  sensitive evidence in the ignored local artifact store.
- Live configuration rejects a shared API-key/DSN environment reference;
  response manifests are size-bounded before allocation and must align exactly
  with the reviewed dataset.
- API bodies require strict unencoded JSON and are bounded by raw size, nesting,
  collection cardinality, slice fan-out, comparison gates, and derived work.
- Default API summaries and errors omit raw cases, prompts, expectations,
  outputs, SQL, rows, database URLs, semantic request digests, and exception
  text.
- Public job and attempt contracts also omit canonical payloads, worker
  identities, lease tokens, idempotency keys, and private coordination metadata.
- Worker errors, readiness state, and configuration validation use fixed safe
  content; database engines hide parameters, and payloads or lease credentials
  never enter logs or health files.
- Compose keeps the API on loopback, drops container capabilities, uses
  read-only filesystems where practical, and obtains the database password from
  a gitignored mounted file rather than an environment value.
- Raw bearer credentials are never stored in runtime configuration; only strict
  SHA-256 digests are accepted from a bounded, regular, non-symlink file.
- Protected API operations fail closed on missing or malformed authentication,
  wrong project assertion, and insufficient scope without echoing credential,
  digest, project, principal, or request content.
- Logs, metrics, traces, span links, errors, and scanner output exclude prompts,
  outputs, SQL, rows, request bodies, authorization material, identity fields,
  idempotency metadata, lease data, raw cursors, and exception text.
- Security automation uses full-SHA Action pins, checksum-verifies the Gitleaks
  release, scans complete history with redaction, and grants CodeQL only the
  permission required to upload security events.
- The public build gate rejects live-dashboard modules, credential and model
  markers, persistence APIs, gradients, source maps, secrets, route handlers,
  and unexpected runtime bindings, then probes representative `/api` and `/v1`
  methods against the built server.
- The accepted public Site retains `private, no-store`, restrictive browser
  headers, `noindex` and `nofollow`, empty hosted environment and resource
  bindings, and zero application API or model requests across the verified
  interaction flow.
- The service still has no TLS termination, distributed request-rate
  enforcement, or row-level multitenancy. Non-loopback use requires an external
  trusted edge and a separately isolated deployment for every project.

[Unreleased]: https://github.com/idevelopAI/llm-eval-control-plane/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/idevelopAI/llm-eval-control-plane/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/idevelopAI/llm-eval-control-plane/compare/v0.1.3...v0.2.0
[0.1.3]: https://github.com/idevelopAI/llm-eval-control-plane/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/idevelopAI/llm-eval-control-plane/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/idevelopAI/llm-eval-control-plane/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/idevelopAI/llm-eval-control-plane/releases/tag/v0.1.0
