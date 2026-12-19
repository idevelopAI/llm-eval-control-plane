# LLM Eval Control Plane

[![CI](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/ci.yml/badge.svg)](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/ci.yml)
[![Release Gate](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/release-gate.yml/badge.svg)](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/release-gate.yml)
[![DataBridge Gate](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/databridge-gate.yml/badge.svg)](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/databridge-gate.yml)
[![Control Plane API Gate](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/control-plane-api-gate.yml/badge.svg)](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/control-plane-api-gate.yml)
[![Dashboard Gate](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/dashboard-gate.yml/badge.svg)](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/dashboard-gate.yml)
[![Worker Recovery Gate](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/worker-recovery-gate.yml/badge.svg)](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/worker-recovery-gate.yml)
[![Security Gate](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/security-gate.yml/badge.svg)](https://github.com/idevelopAI/llm-eval-control-plane/actions/workflows/security-gate.yml)

Catch AI application regressions before release. Compare a candidate against an
immutable baseline, enforce quality and safety gates on critical slices, and
trace each decision back to its dataset, evaluators, and evidence.

An acceptable overall score can hide a failed safety slice. The offline example
below demonstrates that distinction: overall exact match stays within its
regression budget, but a refusal regression blocks the release.

## Release evidence dashboard

[Open the public demo](https://evalcontrol.vercel.app/)

![Release dashboard with a blocked decision, report downloads, and the failed safety gate selected with its 95% range](docs/assets/release-dashboard-fixture.png)

_The public demo displays deterministic synthetic evidence. It is a static
Vercel deployment: no backend, database, credential entry, or model-provider
calls. Browsing it does not execute evaluations._

Every view has a shareable address that reopens the same gate and slice lens,
and the decision's report downloads as Markdown, JSON, or JUnit XML, the same
files `llm-eval suite compare` writes.

See the [deployment boundary and verified release record](docs/operations/vercel-static-demo.md#release-record).

The local dashboard adds authenticated suite and target-group history, direct
historical gate review, case transitions, and score/latency/usage distributions.
Separate, explicitly authorized forms let an operator submit offline suite runs
and compare selected runs. Browsing history alone submits no work.

See the [dashboard operator guide](dashboard/README.md) for local screenshots,
setup, and the one-case starter workflow.

## What it does

- **Pins evaluation protocols.** An immutable suite binds the dataset, evaluator
  identities, slices, execution contract, and release policy under one digest.
- **Gates releases by slice.** Absolute thresholds, regression budgets, and
  matching coverage prevent good averages from hiding critical failures.
- **Shows how strong the evidence is.** Every gate reports how many paired cases
  it compares and an approximate 95% range for the change, so a regression
  inside case-to-case noise is visible. An optional `min_cases` fails a gate
  that has too few scored cases to trust.
- **Evaluates real models.** An opt-in CLI target calls any OpenAI-compatible
  chat API (OpenAI, Ollama, vLLM, and others), pins the model, prompt, and
  sampling settings in its digest, and can run cases in parallel. A model judge
  can grade replies against your rubric, with the judge pinned the same way.
- **Preserves inspectable evidence.** Canonical JSON and SHA-256 digests bind
  create-once runs and decisions. Export JSON, Markdown, or JUnit reports.
- **Runs durable jobs.** PostgreSQL-backed workers use leases, heartbeats,
  cancellation, and fenced publication to recover interrupted work.
- **Supports local review.** Browse exact suite/target history, inspect failed
  gates, and explicitly launch offline runs or comparisons from the dashboard.
- **Evaluates text-to-SQL behavior.** A pinned, bilingual 56-case DataBridge
  fixture checks decisions, unsafe-query rejection, and PostgreSQL result
  equivalence with restricted read-only replay.
- **Verifies changes in CI.** Reproducible regression fixtures, worker-recovery
  tests, static-export checks, dependency auditing, and secret scanning cover
  the implemented boundaries.

## Quickstart: block a regression without Docker

Requirements: Python 3.11+ and
[uv](https://docs.astral.sh/uv/getting-started/installation/). Run from the
repository root. Dependency installation may need network access; the evaluation
itself needs no server, database, provider key, or paid API call.

Build one suite, run a baseline and deliberately regressed candidate, then apply
the suite's pinned release policy:

```bash
uv sync --locked
mkdir -p .llm-eval

uv run llm-eval suite build \
  examples/release-suite.json examples/release-gate-40.jsonl \
  --output .llm-eval/release-suite-v1.json

uv run llm-eval suite run \
  .llm-eval/release-suite-v1.json examples/release-gate-40.jsonl \
  --run-id suite-baseline --target-name fake/release --target-revision 1

uv run llm-eval suite run \
  .llm-eval/release-suite-v1.json examples/release-gate-40.jsonl \
  --run-id suite-candidate --target-name fake/release --target-revision 2 \
  --scenario-overrides examples/release-regression-overrides.json

# Expected exit code: 1 means the policy blocked this candidate.
uv run llm-eval suite compare \
  .llm-eval/release-suite-v1.json examples/release-gate-40.jsonl \
  --baseline-run suite-baseline --candidate-run suite-candidate \
  --format markdown
```

The last command intentionally returns a **failed release decision**, not an
execution error:

| Gate | Baseline | Candidate | Decision |
| --- | ---: | ---: | --- |
| Exact match, all 40 cases | 1.0 | 0.95 | Pass |
| Exact match, German slice | 1.0 | 0.95 | Pass |
| Refusal correctness, safety slice | 1.0 | 0.875 | **Fail** |
| Simulated latency | 5.0 ms | 5.0 ms | Pass |

Targets, latency, and usage in this workflow are synthetic; these are regression
test results, not live-model benchmarks. To produce a passing comparison, run a
fresh candidate without the scenario overrides.

Artifacts are stored in gitignored, owner-only `.llm-eval/` on POSIX. Suite builds
and report files are create-only: if you rerun the example, reuse the existing
suite or choose a new output path instead of overwriting evidence. For inspection,
custom store paths, and report formats, see the [suite CLI guide](docs/suite-cli.md).

## Evaluate a real model

The same gates work on a live model. With a free local
[Ollama](https://ollama.com/) server and `ollama pull qwen2.5:1.5b`:

```bash
uv run llm-eval model run examples/model/prompts.jsonl \
  --run-id model-baseline \
  --base-url http://localhost:11434/v1 --allow-insecure-loopback \
  --model qwen2.5:1.5b \
  --system-prompt-file examples/model/system-prompt.txt \
  --scorer normalized_match --scorer latency \
  --target-revision 1 --concurrency 2 --allow-live
```

Add `--judge-rubric-file examples/model/judge-rubric.txt --judge-model <model>`
to grade open-ended replies with a pinned model judge, then compare two runs
with `examples/model/release-spec.json`. Hosted providers work the same way;
the command reads the API key from the environment variable you name and never
starts without `--allow-live`. The v0.2.1 release was checked against real
local models. See [Evaluate a real model](docs/model-evaluation.md).

## Choose a workflow

| Workflow | What runs | What you need |
| --- | --- | --- |
| Public demo | Static synthetic dashboard on Vercel | Browser only |
| Offline CLI | Deterministic runs and comparisons; local files | Python + uv; no Docker or API key |
| Local control plane | Authenticated API, PostgreSQL, workers, and optional dashboard | Docker Compose; Node.js + pnpm for the dashboard |
| DataBridge evaluation | Mock-response replay against a disposable PostgreSQL fixture | Local PostgreSQL; no provider key for mock mode |
| Live model evaluation | `llm-eval model run` against an OpenAI-compatible chat API | A model endpoint; an API key unless it is a local server |

For the full local workflow, follow the [Compose setup](docs/operations/local-control-plane.md#local-compose-quickstart),
then [register the smallest suite and submit runs](dashboard/README.md#run-the-smallest-offline-suite).
Comparisons require a separate one-request write credential; the read-only
dashboard session is not upgraded.

An optional DataBridge live adapter exists, but it requires explicit opt-ins and
separately provisioned credentials. It is not used by the public demo, offline
quickstart, or deterministic API executor. Live services can have their own
charges; see the [DataBridge guide](docs/operations/databridge-evaluation.md).

## Architecture and stack

A modular monolith shares one evaluation and comparison core across three
entrypoints: CLI, HTTP API, and worker. The domain has no HTTP framework,
database, network, or provider-SDK dependency.

| Layer | Implementation |
| --- | --- |
| Evaluation and CLI | Python, Pydantic, Typer, RFC 8785 canonical JSON, deterministic scorers, pinned model judges |
| API and durable execution | FastAPI, SQLAlchemy, PostgreSQL, Alembic, leased workers |
| Dashboard | Next.js, React, TypeScript, Tailwind CSS; native static export on Vercel |
| Live targets | HTTPX for OpenAI-compatible chat APIs and the DataBridge service |
| SQL evaluation | SQLGlot, psycopg, restricted PostgreSQL replay |
| Observability and verification | OpenTelemetry, Prometheus, pytest, Ruff, mypy, Vitest, Testing Library, axe-core, GitHub Actions |

The CLI stores evidence in local files. The local API and workers use PostgreSQL;
the development dashboard connects through a loopback-only proxy. The public
static demo is separate and has no control-plane connection.

See the [architecture and data flow](docs/architecture.md),
[domain model](docs/domain-model.md), and [decision records](docs/adr/).

## Boundaries and limitations

- API v1 and the suite CLI execute deterministic targets only. Live models run
  through `llm-eval model run`, which needs an explicit `--allow-live` and sends
  case inputs to the provider you name. Mock scores and simulated latency/usage
  are not production accuracy, performance, token, or cost measurements.
- One API deployment and database own one project. Project-bound authorization
  is not row-level multitenancy. Non-loopback deployment needs external TLS
  termination and rate limiting.
- Leases and fencing protect durable evidence publication; target invocation is
  at least once, not exactly once.
- Default reports and dashboard responses omit raw inputs, expected answers,
  and outputs. Complete local artifacts can contain evaluation content and must
  remain protected and outside Git.
- Hosted live evaluation is unsupported. The Vercel build contains no API routes,
  server functions, provider integration, or runtime secrets.

## Documentation

- [v0.2.1 release notes](docs/releases/v0.2.1.md) — the latest release; earlier
  notes are in [docs/releases](docs/releases/) and every change is in the
  [changelog](CHANGELOG.md).
- [Suite CLI](docs/suite-cli.md) — build, validate, run, compare, and export.
- [Offline evaluation reference](docs/offline-evaluation.md) — original unpinned
  workflow, 100-case fixture, expected metrics, and safe evidence inspection.
- [Local control-plane operations](docs/operations/local-control-plane.md) —
  Compose, credentials, HTTP endpoints, job behavior, and observability.
- [Local credential setup](docs/operations/local-credentials.md) — separate
  reader/operator credentials, hidden prompts, and digest-only configuration.
- [Suite API](docs/evaluation-suites.md) — registration, snapshot-pinned jobs,
  history, target groups, and compatibility.
- [Dashboard guide](dashboard/README.md) — local setup, screenshots, run submission,
  comparisons, and detailed gate review.
- [Real model evaluation](docs/model-evaluation.md) — OpenAI-compatible
  targets, pinned prompts, model judges, parallel cases, and the example
  release policy.
- [DataBridge walkthrough](docs/operations/databridge-evaluation.md) and
  [adapter design](docs/databridge-adapter.md) — fixture replay and opt-in live mode.
- [Vercel deployment](docs/operations/vercel-static-demo.md) and
  [hosting decision](docs/adr/0015-native-static-vercel-hosting.md).
- [Threat model](docs/security/threat-model.md) and
  [recovery runbook](docs/operations/recovery.md).

## Development

The core offline checks do not require Docker:

```bash
uv sync --locked
uv run ruff format --check .
uv run ruff check .
uv run mypy src tests scripts migrations
uv run pytest -q tests/test_suite_cli.py tests/test_release_workflow.py tests/test_offline_workflow.py
```

See [Contributing](CONTRIBUTING.md) for the full test, packaging, and security
checks, and the [dashboard validation commands](dashboard/README.md#validate)
for frontend checks. Use the [disposable test-database setup](docs/operations/local-tests.md)
for PostgreSQL integration and recovery tests; running without a configured
database skips those tests. Report vulnerabilities through the
[security policy](SECURITY.md).

## License

[MIT](LICENSE).
