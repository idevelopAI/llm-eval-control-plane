# ADR 0017: Add an Opt-In Live Model Target and Concurrent Live Runs

- Status: Accepted
- Date: 2026-12-17
- Accepted: 2026-12-17
- Amends: the provider-backed target and parallel execution non-goals in
  [ADR 0012](0012-versioned-evaluation-suites.md)

## Context

Runs can use the deterministic fake target, DataBridge mock replay, or the
opt-in DataBridge HTTP adapter. None of them evaluates a general-purpose model,
so the release gates cannot answer the most common question a team has: did the
new model, prompt, or sampling setting regress on our cases?

Most hosted and self-hosted model servers expose the OpenAI chat completions
wire format: OpenAI itself, Azure-style gateways, vLLM, Ollama, LM Studio, and
several hosted providers. One adapter for that format covers them without a
provider SDK.

The runner also awaits one case at a time. That is correct for deterministic
targets, where a case takes microseconds, but a live model call takes seconds,
so a 500-case run takes many minutes even when the provider allows parallel
requests.

ADR 0012 lists both provider-backed targets and parallel execution as
non-goals for suites. Suites stay unchanged by this ADR; it adds both
capabilities to direct, unpinned live runs only.

## Decision

### An OpenAI-compatible target, CLI only and opt-in

`OpenAICompatibleTarget` sends one `POST {base_url}/chat/completions` request
per case. The command `llm-eval model run` is its only entry point. It refuses
to start without `--allow-live`, because every case input is sent to the
provider the operator names. The HTTP API, worker, suite CLI, and public demo
never construct it, so no server process holds a provider key.

The transport follows the DataBridge adapter's boundaries: HTTPS unless the
operator explicitly allows plain HTTP to a loopback host, no redirects, no proxy
or certificate settings taken from the environment, a bounded timeout, and a
bounded response body. The API key is read from a named environment variable at
call time and is never stored. A local server with no key is supported by
omitting `--api-key-env`.

### Case input contract

A case input is exactly one of:

- `{"prompt": "<text>"}`, sent as a single user message; or
- `{"messages": [{"role": "user" | "assistant", "content": "<text>"}, ...]}`,
  ending with a user message.

Unknown fields, empty text, more than 64 messages, or more than 32,000
characters per message are rejected. The whole dataset is checked before the
first request, so an unusable case cannot cause a partially spent run. Datasets
cannot supply a system prompt: it belongs to the target configuration.

### Target identity pins what the model is asked

The target digest covers the endpoint, model name, system prompt, temperature,
output token limit, seed, and output format, under the contract label
`openai-chat-completions/v1`. Changing any of them creates a different target,
so a baseline and candidate that differ only in prompt or temperature are
different, comparable targets.

The API key variable name, timeout, and response byte limit are operational and
excluded. Rotating a key or raising a timeout is not a different target. This
differs from the DataBridge adapter, whose identity includes those values; the
DataBridge identity is unchanged so its existing evidence keeps its digests.

The digest pins the model name the operator requested, not the model the
provider actually served. Provider aliases can move to new snapshots, so the
documentation recommends dated model names.

### Response normalization

The adapter reads only the first choice's message content, refusal, and finish
reason, plus token usage. Request IDs, model fingerprints, timings, headers, and
error bodies are discarded.

- A non-empty `refusal` field becomes a structured refusal with code
  `provider_refusal`; a `content_filter` finish reason becomes `content_filter`.
  Refusal text is not stored. Refusal is never inferred from wording.
- Otherwise the assistant text is the output. With `--output-format json` the
  text is parsed as JSON; text that does not parse is kept as a string, so JSON
  scorers mark it wrong instead of the run reporting a transport failure.
- Missing usage, missing content, or a malformed body is
  `target_protocol_error`. HTTP status codes map to the existing content-safe
  failure codes, with 401 and 403 as `target_authentication`.

Unlike DataBridge, the model's answer is the evaluated output, so it is stored in
the local run artifact. The CLI states that the store contains model replies.

### Concurrent live runs

`InProcessRunner.run` accepts `max_concurrency` from 1 to 32. Above 1, up to
that many cases are in flight at once in a bounded task group. Each case still
gets exactly one target invocation, evaluators run in the same task as their
case, and results are assembled in dataset order regardless of completion order.
A failure that aborts the run surfaces as the same exception a serial run raises.

Concurrency above 1 is allowed only for `live` runs without a suite:

- offline modes gain nothing from overlap and must stay trivially reproducible;
- suites fix `max_concurrency` to 1 in their digest, and this ADR does not change
  the suite contract.

### Concurrency is recorded and must match for comparison

Latency measured while other requests are in flight is not comparable to serial
latency, and rate limits behave differently. A run therefore records
`max_concurrency` when it is above 1:

- `RunResult` gains `max_concurrency`, omitted from the stored document when it
  is 1, so every existing run keeps its exact bytes and digest;
- a run with concurrency above 1 uses the `run-result/v4` digest envelope, which
  always includes `execution_mode` and `max_concurrency`;
- validation rejects concurrency above 1 for non-live or suite-pinned runs; and
- `compare_runs` rejects a baseline and candidate with different concurrency.

## Consequences

- Teams can gate a real model, prompt, or sampling change with the same slices,
  thresholds, reports, and dashboard as offline runs.
- Live scores vary between runs even at temperature 0 on many providers. The
  gates stay absolute; ADR 0016's evidence ranges describe case-to-case
  variation within a run, not run-to-run variation.
- Live runs cost money and send case inputs to a third party. The explicit
  opt-in, the stated data flow, and CLI-only construction keep that a deliberate
  operator choice.
- The adapter does not retry. A rate-limited case is a recorded
  `target_rate_limited` failure that fails coverage, which is visible rather
  than silently slower. Lower `--concurrency` to stay within provider limits.

## Rejected alternatives

- **Provider SDKs.** Each adds a dependency and its own retry, proxy, and
  logging behavior that would have to be audited against the evidence
  boundary. The HTTP contract is small and stable.
- **Automatic retries.** Retrying changes latency and usage evidence and hides
  provider instability. It can be added later as recorded, operational
  behavior.
- **Concurrency as an unrecorded runtime option.** It would let a serial
  baseline be compared with a concurrent candidate whose latency was measured
  under load.
- **Parallel suite runs.** That changes the suite digest contract in ADR 0012
  and needs its own review.
