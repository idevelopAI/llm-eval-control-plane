# ADR 0016: Report Gate Evidence Strength and Allow Minimum Case Counts

- Status: Accepted
- Date: 2026-12-17
- Accepted: 2026-12-17
- Amends: the statistical non-goal in
  [ADR 0012](0012-versioned-evaluation-suites.md) and the gate contract in
  [ADR 0004](0004-absolute-slice-aware-release-gates.md)

## Context

A gate compares two means. When a slice holds few cases, each case carries a
large share of that mean. The demo's refusal gate scores 8 cases, so one changed
answer moves its score by 12.5 points. The decision shows that delta next to a
40-case gate with no sign that the two are backed by very different amounts of
evidence.

Reviewers then have to count cases by hand to judge whether a regression is
likely real or within case-to-case variation. Policy authors also cannot say
"this gate needs at least N scored cases before it may pass", so a gate whose
slice shrank to one or two cases can still pass on a mean that says very little.

ADR 0012 listed statistical-significance claims as a non-goal. That is still
right for the release decision itself: gates stay absolute and deterministic.
This ADR adds descriptive evidence-strength information and one explicit,
author-chosen evidence floor without turning gates into hypothesis tests.

## Decision

### Every new gate result carries paired evidence

Each new `GateResult` includes a `GateEvidence` value:

- `paired_cases`: the number of cases in the gate scope that are scored on both
  sides, which is the number of case deltas the gate compares;
- `confidence_level`: fixed at `0.95`; and
- `delta_interval`: an approximate 95% interval for the mean
  `candidate - baseline` case delta, or `null` when fewer than two paired cases
  exist.

The interval is the paired Student-t interval
`mean(d) ± t(0.975, n - 1) · sd(d) / √n` over the case deltas `d` already stored
in the decision's gate case comparisons, with the sample standard deviation
`sd`. It treats cases as a sample from the population the slice is meant to
represent.

Critical values come from a fixed table rounded to three decimals for
`n - 1 = 1..30, 40, 50, 60, 80, 100, 120, 200, 500, 1000`. Other degrees of
freedom interpolate linearly in `1 / (n - 1)` between neighbouring entries;
the dataset bound of 1,000 cases keeps every lookup inside the table, with an
error below `0.0005` against the exact quantile. Interval arithmetic uses only
IEEE addition, subtraction, multiplication, division, correctly rounded square
root, and `math.fsum`, so the result is bit-identical on every supported
platform and Python version. No transcendental library function enters a
digest-covered value.

The interval is descriptive. It never changes a gate's status. When every case
delta is equal, its width is zero; this means the cases agreed, not that the
slice is large enough. The minimum case count below is the policy tool for
that concern.

### Gates may require a minimum number of scored cases

`MetricGate.min_cases` is an optional positive integer, at most 1,000. When it
is set, the gate also requires that both baseline and candidate score at least
that many cases in its scope. A shortfall adds the failure code
`insufficient_evidence` after `coverage` and before `threshold`, so the gate
fails closed. The gate keeps its existing two statuses; automation that only
reads `passed` or `failed` behaves safely without change.

`min_cases` is available in suite files, the suite registration API, legacy
comparison specifications, and pinned suite snapshots. The value is copied into
the gate result so the decision is self-describing.

### Digest and document compatibility

Absent values are omitted from canonical documents, so historical suites,
specifications, job payloads, and decisions keep their exact bytes and
digests.

- A suite whose gates set no `min_cases` keeps the `evaluation-suite/v1`
  envelope. A suite with at least one `min_cases` uses `evaluation-suite/v2`,
  which materializes `min_cases` on every gate, with `null` where unset.
- A decision whose gates carry evidence uses the `release-decision/v4`
  envelope. It always records the execution mode and records the suite when
  one is pinned. Evidence is all-or-none across a decision's gates.
- Decision validation recomputes each gate's evidence from its stored case
  comparisons and rejects a document whose evidence does not match.

Decisions produced before this change carry no evidence. They stay valid,
render without the new values, and are never assigned recomputed evidence,
because that would change their digests.

### Presentation

Reports add the paired case count and the 95% delta range to each gate. The
API returns both inside the existing gate result, so the contract version moves
to 1.9.0. The dashboard shows the range and how far one case moves the gate's
mean, and labels `insufficient_evidence` failures as "not enough cases".

## Consequences

- Reviewers can see when a regression sits inside the range that case-to-case
  variation produces, and how much one case moves a small gate.
- Policy authors can stop a thin slice from passing a gate by setting
  `min_cases`, with a failure code that names the reason.
- New decision digests differ from those produced by earlier versions for the
  same inputs. Reproducing an old decision byte-for-byte requires the release
  that produced it.
- The interval assumes cases are exchangeable draws and ignores clustering, and
  the t approximation is rough for bounded metrics with very few cases. It is
  labelled approximate and is not a significance test.

## Non-goals

- Changing a gate's outcome based on the interval, p-values, or any other
  significance test.
- Repeated sampling of a target, bootstrap resampling, or per-metric interval
  methods such as Wilson scores for binary metrics.
- Multiple-comparison correction across gates.
- Recomputing evidence for historical decisions.

## Rejected alternatives

### Bootstrap intervals

A bootstrap needs a random number generator inside a digest-covered value, adds
seconds of work for large datasets, and still collapses to zero width when all
case deltas agree. The closed-form interval is cheaper and reproducible.

### Wilson intervals on the candidate pass rate

Wilson intervals do not collapse at 0% or 100%, but they apply only to binary
metrics and describe one side rather than the paired change the gate checks.
Mixing methods by metric type would make ranges harder to compare across gates.

### A third `insufficient` gate status

A new status would force every consumer to handle a value that today's
contract does not have. A failure code keeps the two-status contract and fails
closed.
