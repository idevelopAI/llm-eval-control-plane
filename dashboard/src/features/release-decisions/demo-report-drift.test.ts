// @vitest-environment node
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import { demoGates, demoRelease } from './demo-release';

type ReportGate = Readonly<{
  aggregate: Readonly<Record<string, unknown>>;
  allowed_regression: number;
  evidence: unknown;
  failure_codes: readonly string[];
  metric: string;
  slice?: string | null;
  status: string;
  threshold: number;
}>;

const report = JSON.parse(
  readFileSync(
    join(process.cwd(), 'public/reports/quickstart-release-decision.json'),
    'utf8',
  ),
) as { decision_digest: string; gates: readonly ReportGate[] };

describe('demo gates mirror the committed quickstart report', () => {
  it('uses the same decision digest', () => {
    const digest = report.decision_digest.replace('sha256:', '');
    expect(demoRelease.decisionDigest).toBe(
      `${digest.slice(0, 8)}…${digest.slice(-7)}`,
    );
  });

  it.each(demoGates.map((item) => [item.id, item.gate] as const))(
    'matches %s',
    (_id, gate) => {
      const slice = 'slice' in gate ? gate.slice : null;
      const expected = report.gates.find(
        (item) => item.metric === gate.metric && (item.slice ?? null) === slice,
      );
      expect(expected).toBeDefined();
      expect(gate.evidence).toEqual(expected?.evidence);
      expect(gate.failure_codes).toEqual(expected?.failure_codes);
      expect(gate.status).toBe(expected?.status);
      expect(gate.threshold).toBe(expected?.threshold);
      expect(gate.allowed_regression).toBe(expected?.allowed_regression);
      expect(gate.aggregate.delta).toBe(expected?.aggregate.delta);
      expect(gate.aggregate.baseline).toEqual(expected?.aggregate.baseline);
      expect(gate.aggregate.candidate).toEqual(expected?.aggregate.candidate);
    },
  );
});
