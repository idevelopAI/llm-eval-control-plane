import { describe, expect, it } from 'vitest';

import { releaseDecision } from '../test/release-evidence';
import { isReleaseDecision } from './validation';

const suite = {
  kind: 'suite',
  name: 'release/core',
  revision: 1,
  digest: `sha256:${'a'.repeat(64)}`,
};

describe('optional suite evidence provenance', () => {
  it('accepts historical and explicitly pinned release summaries', () => {
    expect(isReleaseDecision(releaseDecision)).toBe(true);
    expect(isReleaseDecision({ ...releaseDecision, suite: null })).toBe(true);
    expect(isReleaseDecision({ ...releaseDecision, suite })).toBe(true);
  });

  it.each([
    { ...suite, kind: 'target' },
    { ...suite, digest: null },
    { ...suite, digest: 'private-invalid-digest' },
    { ...suite, revision: 0 },
    { ...suite, revision: true },
    { ...suite, name: 'a'.repeat(129) },
    { ...suite, name: 'private name' },
    { ...suite, document: 'private canonical content' },
    { ...suite, credentials: 'private value' },
  ])('rejects malformed or expanded suite metadata: %j', (invalid) => {
    expect(isReleaseDecision({ ...releaseDecision, suite: invalid })).toBe(false);
  });
});

describe('gate evidence strength', () => {
  const [gate] = releaseDecision.gates;
  const evidence = {
    confidence_level: 0.95,
    delta_interval: { lower: -0.42, upper: 0.17 },
    paired_cases: 8,
  };
  const withGate = (update: Record<string, unknown>) => ({
    ...releaseDecision,
    gates: [{ ...gate, ...update }],
  });

  it('accepts historical gates and gates with evidence and a case floor', () => {
    expect(isReleaseDecision(withGate({ evidence }))).toBe(true);
    expect(isReleaseDecision(withGate({ evidence: null, min_cases: null }))).toBe(true);
    expect(
      isReleaseDecision(
        withGate({
          evidence: { confidence_level: 0.95, paired_cases: 1 },
          failure_codes: ['insufficient_evidence', 'threshold', 'regression'],
          min_cases: 5,
        }),
      ),
    ).toBe(true);
  });

  it.each([
    { evidence: { ...evidence, confidence_level: 0.9 } },
    { evidence: { ...evidence, delta_interval: null } },
    { evidence: { ...evidence, delta_interval: { lower: 1, upper: 0 } } },
    { evidence: { ...evidence, paired_cases: 1 } },
    { evidence: { ...evidence, paired_cases: -1 } },
    { evidence: { ...evidence, cases: ['private'] } },
    { evidence: 'strong' },
    { min_cases: 0 },
    { min_cases: 1001 },
    { min_cases: 2.5 },
    { failure_codes: ['not_enough'] },
  ])('rejects malformed gate evidence: %j', (invalid) => {
    expect(isReleaseDecision(withGate(invalid))).toBe(false);
  });
});
