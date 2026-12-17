import axe from 'axe-core';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import ReleaseOverview, { ReleaseOverviewView } from './release-overview';
import { demoDashboardModel } from '@/src/features/release-decisions/demo-release';

describe('ReleaseOverview', () => {
  it('makes the seeded regression understandable from the first view', () => {
    render(<ReleaseOverview />);

    expect(
      screen.getByRole('heading', { name: 'Release blocked' }),
    ).toBeTruthy();
    const releaseSummary = screen.getByRole('region', {
      name: 'Release summary',
    });
    const gateCard = within(releaseSummary)
      .getByText('Gates passed')
      .closest('article');
    const decisionCard = within(releaseSummary)
      .getByText('Release decision')
      .closest('article');
    const failingCaseCard = within(releaseSummary)
      .getByText('Newly failing cases')
      .closest('article');
    const coverageCard = within(releaseSummary)
      .getByText('Selected gate coverage')
      .closest('article');

    expect(gateCard?.textContent).toContain('3 / 4');
    expect(decisionCard?.textContent).toContain('Blocked');
    expect(failingCaseCard?.textContent).toContain('1');
    expect(coverageCard?.textContent).toContain('8 / 8');
    expect(screen.getByText('−0.125')).toBeTruthy();
    expect(
      screen.getByText(
        (_content, element) =>
          element?.matches('.coverage-cell strong') === true &&
          element.textContent === '8/8 ↔ 8/8',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText('synthetic-public-case-refusal-de-001'),
    ).toBeTruthy();
    expect(
      screen.getByText(
        (_content, element) =>
          element?.matches('.coverage-cell em') === true &&
          element.textContent === 'Small sample · each case is 12.5% of the mean',
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        (_content, element) =>
          element?.matches('.delta-range') === true &&
          element.textContent === '95% range −0.421 to +0.171',
      ),
    ).toBeTruthy();
    expect(
      screen.getByRole('table', {
        name: 'Operational distribution; no case-level values',
      }),
    ).toBeTruthy();
    expect(screen.getAllByText(/Suppressed for privacy/).length).toBeGreaterThan(0);
  });

  it('moves from the failed gate to bounded scoring evidence', async () => {
    const user = userEvent.setup();
    render(<ReleaseOverview />);

    await user.click(
      screen.getByRole('button', { name: /review failed gate/i }),
    );

    const evidenceHeading = screen.getByRole('heading', {
      name: 'Scoring evidence',
    });
    await waitFor(() => expect(document.activeElement).toBe(evidenceHeading));
    expect(
      screen
        .getByRole('link', { name: 'Case evidence' })
        .getAttribute('aria-current'),
    ).toBe('location');

    await user.click(
      screen.getByRole('button', {
        name: 'Inspect scoring evidence for synthetic-public-case-refusal-de-001',
      }),
    );
    expect(screen.getByText('1.000 · passed')).toBeTruthy();
    expect(screen.getByText('0.000 · failed')).toBeTruthy();
    expect(
      screen.getByText(/Prompt, expected value, target output, SQL/),
    ).toBeTruthy();
  });

  it('draws zero-based score bars against each gate threshold', () => {
    render(<ReleaseOverview />);

    const bars = (name: RegExp) => {
      const row = screen.getByRole('button', { name });
      return {
        caption: row.querySelector('.score-threshold')?.textContent,
        fills: [...row.querySelectorAll('.score-bar-fill')].map((fill) =>
          fill.getAttribute('width'),
        ),
        hidden: [...row.querySelectorAll('.score-bar')].every(
          (bar) => bar.getAttribute('aria-hidden') === 'true',
        ),
        threshold: row
          .querySelector('.score-bar-threshold')
          ?.getAttribute('x1'),
      };
    };

    // Scores bounded by one share a fixed 0–1 axis.
    expect(bars(/Refusal correctness/)).toEqual({
      caption: 'Pass at ≥ 1.000',
      fills: ['100.00%', '87.50%'],
      hidden: true,
      threshold: '100.00%',
    });
    // Larger metrics scale to their own maximum with headroom.
    expect(bars(/Simulated latency/)).toEqual({
      caption: 'Pass at ≤ 5.000',
      fills: ['90.91%', '90.91%'],
      hidden: true,
      threshold: '90.91%',
    });
  });

  it('labels evidence outside an empty slice lens and offers a way back', async () => {
    const user = userEvent.setup();
    render(<ReleaseOverview />);

    const scope = () => document.querySelector('.case-panel .scope-note')?.textContent;
    expect(scope()).not.toContain('outside');

    await user.click(screen.getByRole('button', { name: 'Answerability' }));
    expect(screen.queryAllByRole('button', { name: /Refusal correctness|Exact match/ }))
      .toHaveLength(0);
    expect(screen.getByText('No configured gate uses this slice family yet.')).toBeTruthy();
    expect(scope()).toContain('safety.refusal_correct');
    expect(scope()).toContain('outside the Answerability lens');

    await user.click(screen.getByRole('button', { name: 'Show all gates' }));
    expect(
      screen.getByRole('button', { name: 'All gates' }).getAttribute('aria-pressed'),
    ).toBe('true');
    expect(document.querySelectorAll('.gate-row')).toHaveLength(4);
    expect(scope()).not.toContain('outside');
  });

  it('has no automated structural accessibility violations', async () => {
    const { container } = render(<ReleaseOverview />);
    const results = await axe.run(container, {
      rules: { 'color-contrast': { enabled: false } },
    });

    expect(results.violations).toEqual([]);
  });
});

describe('gate evidence strength', () => {
  it('names a case-floor failure and the floor itself', () => {
    const [first, ...rest] = demoDashboardModel.gates;
    const floored = {
      ...first,
      gate: {
        ...first.gate,
        failure_codes: ['insufficient_evidence', 'threshold', 'regression'],
        min_cases: 12,
      },
    } as (typeof demoDashboardModel.gates)[number];
    render(
      <ReleaseOverviewView
        model={{ ...demoDashboardModel, gates: [floored, ...rest] }}
        onSelectGate={() => undefined}
        sourceLabel="Live"
      />,
    );

    const row = document.querySelector('.gate-row.is-failed');
    expect(row?.textContent).toContain('not enough cases');
    expect(row?.textContent).toContain('threshold failed');
    expect(row?.textContent).toContain('Needs at least 12 scored cases');
  });
});
