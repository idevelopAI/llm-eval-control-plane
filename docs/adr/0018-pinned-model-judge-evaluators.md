# ADR 0018: Add Pinned Model-Judge Evaluators for Live Runs

- Status: Accepted
- Date: 2026-12-18
- Accepted: 2026-12-18
- Amends: [ADR 0001](0001-deterministic-evaluators-first.md) and the
  model-based judge non-goal in [ADR 0012](0012-versioned-evaluation-suites.md)

## Context

The built-in scorers check exact, normalized, schema, numeric, and refusal
correctness. Open-ended replies, such as explanations or summaries, often have
many correct wordings, so those scorers mark good answers wrong or cannot score
them at all.

ADR 0001 chose deterministic evaluators first because model graders add
provider dependence, cost, latency, variance, and prompt sensitivity. Those
costs remain. What changed is that ADR 0017 added live model runs, which
already carry provider dependence and variance. A judge used only in live runs
adds no new kind of non-determinism to offline evidence.

The immutable-artifact design (ADR 0002) also gives a judge something most
judge setups lack: its model, rubric, and settings can be pinned in the
evaluator's identity, so every score names exactly which grader produced it.

## Decision

### A judge is an evaluator with a pinned identity

`ModelJudgeEvaluator` grades each completed target reply with one rubric and
one judge model on an OpenAI-compatible chat API. Its evaluator digest covers,
under the contract label `model-judge/v1`:

- the endpoint and judge model name;
- the exact rubric text;
- the fixed output contract the adapter appends to the rubric;
- the metric name; and
- temperature, output token limit, and seed.

Changing any of these creates a different evaluator, so two runs graded by
different rubrics or judge models cannot be mistaken for the same metric. The
API key variable, timeout, and response byte limit are operational and excluded,
matching the live target in ADR 0017.

### What the judge sees and returns

The system message is the operator's rubric followed by a fixed contract that
asks for only `{"score": S}` with S from 0 to 1. The user message is canonical
JSON holding the case `input`, the reviewed `expected` answer or `null`, the
target's `response`, and its `outcome`. Expected answers therefore go to the
judge provider; the documentation says so.

The reply is reduced to one number:

- a JSON object whose `score` is a number in [0, 1] becomes a scored
  observation with reason code `judge_scored`. Other keys, such as an
  explanation, are ignored and never stored. One surrounding Markdown code fence
  is tolerated;
- anything else is an error observation, `judge_invalid_score`;
- a judge refusal or content filter is `judge_refused`; and
- transport failures are `judge_<code>`, such as `judge_rate_limited`.

Judge problems are error observations, not low scores, so they fail coverage
gates instead of silently lowering a mean.

### Judges run only in live runs, through the CLI

The evaluator declares `requires_live`. The runner rejects any such evaluator
outside `live` mode before the first target call, so offline evidence stays
deterministic. `llm-eval model run --judge-rubric-file … --judge-model …` is
the only entry point. The judge's endpoint and key default to the target's and
can point elsewhere. The HTTP API and worker run only built-in evaluators and
reject an asynchronous evaluator explicitly.

### Evaluators may be asynchronous

`EvaluatorPort.evaluate` may now return an awaitable. The runner awaits it in
the same task as its case, so judge calls overlap under `--concurrency` exactly
as target calls do. Exceptions from an awaited evaluator are sanitized like
synchronous ones.

### One shared transport

The target and judge share `ChatCompletionsClient`, which holds every transport
rule from ADR 0017: endpoint validation, no redirects, no environment proxies,
verified TLS, bounded time and size, and content-safe failure codes. A fix to
the transport applies to both.

## Consequences

- Open-ended replies can be gated with rubric scores next to deterministic
  scores, with the grader recorded in each run's evaluator list.
- Judge scores vary between runs and between judge models. Gates stay absolute;
  compare runs graded by the same pinned judge.
- Each case costs one more model call, and judge token usage is not recorded in
  run evidence.
- A judge can be wrong or biased toward its own model family. Use a different
  judge model from the target where that matters, and spot-check rubric scores
  against reviewed answers.

## Rejected alternatives

- **Storing the judge's explanation.** It is free text from a third party and
  would make run artifacts much larger and harder to keep content-safe. The
  score and the pinned rubric are the evidence.
- **Multi-criteria or pairwise judges in one evaluator.** Several metrics per
  call or A/B preference judging need their own contracts. One rubric per
  metric keeps each score's meaning pinned.
- **Judges in offline or suite runs.** That would make offline evidence
  non-deterministic and change the suite contract.
- **Retrying invalid judge output.** A retry changes cost and hides judge
  unreliability; an error observation makes it visible.
