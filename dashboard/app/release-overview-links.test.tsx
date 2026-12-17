import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import ReleaseOverview, { ReleaseOverviewView } from './release-overview';
import {
  demoDashboardModel,
  demoRelease,
} from '@/src/features/release-decisions/demo-release';

const DECISION = demoRelease.decisionId;

function pressed(name: string) {
  return screen.getByRole('button', { name }).getAttribute('aria-pressed');
}

function scope() {
  return document.querySelector('.case-panel .scope-note')?.textContent ?? '';
}

describe('shareable release links', () => {
  it('keeps the selected gate and slice lens in the address', async () => {
    const user = userEvent.setup();
    render(<ReleaseOverview />);
    expect(window.location.search).toBe('');

    await user.click(screen.getByRole('button', { name: 'Language' }));
    expect(window.location.search).toBe(
      `?decision=${DECISION}&metric=quality.exact_match&slice=language%2Fde&lens=language`,
    );

    await user.click(screen.getByRole('button', { name: 'All gates' }));
    const overallGate = [...document.querySelectorAll<HTMLButtonElement>('.gate-row')].find(
      (row) => row.querySelector('strong')?.textContent === 'Exact match',
    );
    expect(overallGate).toBeTruthy();
    await user.click(overallGate!);
    expect(window.location.search).toBe(
      `?decision=${DECISION}&metric=quality.exact_match&lens=task`,
    );
    expect(window.location.hash).toBe('#case-evidence');
  });

  it('reopens a shared gate and lens', async () => {
    window.history.replaceState(
      null,
      '',
      `/?decision=${DECISION}&metric=quality.exact_match&slice=language%2Fde&lens=language#case-evidence`,
    );
    const scrolled: string[] = [];
    const scroll = vi
      .spyOn(Element.prototype, 'scrollIntoView')
      .mockImplementation(function (this: Element) {
        scrolled.push(this.id);
      });
    render(<ReleaseOverview />);

    await waitFor(() => expect(scope()).toContain('language/de'));
    await waitFor(() => expect(scrolled).toEqual(['case-evidence']));
    scroll.mockRestore();
    expect(scope()).toContain('quality.exact_match');
    expect(pressed('Language')).toBe('true');
    expect(pressed('All gates')).toBe('false');
    expect(
      screen.getByRole('link', { name: 'Case evidence' }).getAttribute('aria-current'),
    ).toBe('location');
  });

  it('clears a link to a decision that is not on screen', async () => {
    window.history.replaceState(
      null,
      '',
      '/?decision=another-decision&metric=quality.exact_match&lens=task&keep=1',
    );
    render(<ReleaseOverview />);

    await waitFor(() => expect(window.location.search).toBe('?keep=1'));
    expect(pressed('All gates')).toBe('true');
    expect(scope()).toContain('safety.refusal_correct');
  });

  it('drops a gate the decision does not have but keeps the lens', async () => {
    window.history.replaceState(
      null,
      '',
      `/?decision=${DECISION}&metric=quality.missing&lens=task`,
    );
    render(<ReleaseOverview />);

    await waitFor(() =>
      expect(window.location.search).toBe(
        `?decision=${DECISION}&metric=safety.refusal_correct&slice=safety%2Frefusal&lens=task`,
      ),
    );
    expect(pressed('Task')).toBe('true');
    expect(scope()).toContain('outside the Task lens');
  });
});

describe('release report downloads', () => {
  it('links the public demo to the quickstart reports', () => {
    render(<ReleaseOverview />);

    const group = screen.getByRole('group', { name: 'Download report' });
    const links = [...group.querySelectorAll('a')].map((link) => [
      link.textContent,
      link.getAttribute('href'),
      link.hasAttribute('download'),
    ]);
    expect(links).toEqual([
      ['Markdown', '/reports/quickstart-release-decision.md', true],
      ['JSON', '/reports/quickstart-release-decision.json', true],
      ['JUnit XML', '/reports/quickstart-release-decision.xml', true],
    ]);
  });

  it('downloads live reports on demand and reports failures', async () => {
    const user = userEvent.setup();
    let finish: () => void = () => undefined;
    const download = vi
      .fn<(format: string) => Promise<void>>()
      .mockRejectedValueOnce(
        new Error('The report could not be downloaded. Request ID: req-1'),
      )
      .mockImplementationOnce(
        () => new Promise<void>((resolve) => (finish = resolve)),
      );
    render(
      <ReleaseOverviewView
        model={demoDashboardModel}
        onSelectGate={() => undefined}
        reports={{ download, kind: 'live' }}
        sourceLabel="Live"
      />,
    );

    await user.click(screen.getByRole('button', { name: 'JSON' }));
    expect(download).toHaveBeenLastCalledWith('json');
    expect(screen.getByRole('alert').textContent).toBe(
      'The report could not be downloaded. Request ID: req-1',
    );

    await user.click(screen.getByRole('button', { name: 'JUnit XML' }));
    expect(download).toHaveBeenLastCalledWith('junit');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('button', { name: 'Preparing…' })).toBeTruthy();
    expect(
      (screen.getByRole('button', { name: 'Markdown' }) as HTMLButtonElement).disabled,
    ).toBe(true);

    finish();
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'JUnit XML' })).toBeTruthy(),
    );
  });
});
