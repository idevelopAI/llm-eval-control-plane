# Evaluate a Real Model

`llm-eval model run` evaluates a model through any API that speaks the OpenAI
chat completions format: OpenAI, a local Ollama or vLLM server, LM Studio, or a
hosted provider with a compatible endpoint. Results use the same scorers,
slices, release gates, and reports as offline runs.

Live runs send every case input to the provider you name, and providers may
charge for each request. The command refuses to start without `--allow-live`.
The design is recorded in
[ADR 0017](adr/0017-live-model-target-and-concurrent-runs.md).

## Dataset inputs

Each JSONL case input is either a single prompt:

```json
{"prompt": "What is the capital of France?"}
```

or a conversation that ends with a user turn:

```json
{"messages": [
  {"role": "user", "content": "Hi"},
  {"role": "assistant", "content": "Hello, how can I help?"},
  {"role": "user", "content": "What is the capital of France?"}
]}
```

The command checks every case before the first request, so a malformed case
cannot leave you with a partly paid run. Expected answers, schemas, and slices
stay outside the input, exactly as in offline datasets. A system prompt comes
from `--system-prompt-file`, never from the dataset.

## Run the example

[`examples/model`](../examples/model) holds six English and German questions, a
system prompt, a judge rubric, and a release policy. With a local Ollama server:

```bash
uv run llm-eval model run examples/model/prompts.jsonl \
  --run-id baseline \
  --base-url http://localhost:11434/v1 --allow-insecure-loopback \
  --model llama3.1:8b \
  --system-prompt-file examples/model/system-prompt.txt \
  --scorer normalized_match --scorer latency --scorer usage \
  --target-revision 1 --allow-live
```

With OpenAI, keep the key in an environment variable and name the variable, not
the key:

```bash
export OPENAI_API_KEY=...   # never commit or paste the key into a file in Git
uv run llm-eval model run examples/model/prompts.jsonl \
  --run-id candidate \
  --base-url https://api.openai.com/v1 --api-key-env OPENAI_API_KEY \
  --model gpt-4o-mini-2024-07-18 \
  --system-prompt-file examples/model/system-prompt.txt \
  --scorer normalized_match --scorer latency --scorer usage \
  --target-revision 2 --allow-live
```

Then gate the candidate against the baseline:

```bash
uv run llm-eval compare examples/model/release-spec.json \
  examples/model/prompts.jsonl \
  --baseline-run baseline --candidate-run candidate --format markdown
```

Exit code 0 means every gate passed, 1 means the policy blocked the candidate,
and 2 means the inputs could not be compared.

## What the target fingerprint covers

The target digest pins what the model is asked: the endpoint, `--model`, the
exact system prompt text, `--temperature` (default 0), `--max-output-tokens`,
`--seed`, and `--output-format`. Changing any of them makes a different target.
The API key variable, timeout, and response size limit are not part of it.

The digest records the model name you requested. Providers can move an alias
such as `gpt-4o-mini` to a new snapshot, so use a dated model name when you
want a run you can reproduce.

## Outputs, refusals, and failures

- The assistant's reply is the output. `--output-format json` parses it as JSON
  for schema and numeric scorers. One surrounding Markdown code block, such as
  ```` ```json … ``` ````, is removed first, because models often add one even
  when told not to. A reply that is still not valid JSON is kept as text and
  scores as wrong.
- A provider `refusal` field or a `content_filter` finish reason is recorded as
  a structured refusal. The refusal text is not stored, and refusals are never
  guessed from wording.
- HTTP and network problems become content-safe failure codes such as
  `target_authentication`, `target_rate_limited`, or `target_timeout`. Provider
  error bodies, request IDs, and headers are never stored.
- The local run store contains the model's replies. Keep it out of Git.

## Grade replies with a model judge

Exact and normalized matching mark a correct answer wrong when it is worded
differently. A model judge grades each reply against a rubric you write instead:

```bash
uv run llm-eval model run examples/model/prompts.jsonl \
  --run-id judged \
  --base-url https://api.openai.com/v1 --api-key-env OPENAI_API_KEY \
  --model gpt-4o-mini-2024-07-18 \
  --judge-rubric-file examples/model/judge-rubric.txt \
  --judge-model gpt-4o-2024-08-06 --judge-metric judge.correct \
  --scorer normalized_match --allow-live
```

- The judge receives your rubric plus a fixed instruction to reply with only
  `{"score": S}` from 0 to 1. Its user message holds the case input, the
  expected answer, the target's reply, and whether the target refused. Expected
  answers are therefore sent to the judge provider.
- Each score becomes the `--judge-metric` metric (default `judge.score`), which
  release gates can use like any other quality metric.
- The judge model, endpoint, exact rubric text, metric name, and sampling
  settings are pinned in the evaluator's fingerprint and listed in the run's
  evaluators, so you can always tell which grader produced a score.
- Only the score is stored. The judge's explanation is discarded.
- A reply the judge cannot score, a judge refusal, or a judge request failure is
  an error, not a zero, so it fails coverage instead of quietly lowering the
  mean.
- The judge uses the target's `--base-url` and `--api-key-env` unless you give
  `--judge-base-url` and `--judge-api-key-env`. Using a different model family
  from the target reduces the chance that the judge favors its own style.
- Judges add one model call per case and run only in live model runs. See
  [ADR 0018](adr/0018-pinned-model-judge-evaluators.md).

## Run cases in parallel

`--concurrency N` (1 to 32) sends up to N cases at once. Results stay in dataset
order, and the run records the concurrency it used. A comparison refuses a
baseline and candidate with different concurrency, because latency measured
under load is not comparable to serial latency. Choose one value for both runs.

There are no automatic retries. If the provider rate-limits you, those cases
fail with `target_rate_limited` and the run fails coverage. Lower
`--concurrency` and run again under a new run ID.

## Limits

- Live scores can change between runs even at temperature 0. Gates are still
  absolute; compare runs made with the same settings.
- Only the CLI runs live models. The HTTP API, workers, suite CLI, and public
  demo never contact a model provider.
- Suites stay serial and do not support this target or model judges yet.
