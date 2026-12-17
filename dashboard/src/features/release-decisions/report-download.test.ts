import { afterEach, describe, expect, it, vi } from 'vitest';

import { reportFilename, saveReport } from './report-download';

describe('report downloads', () => {
  const original = {
    createObjectURL: Object.getOwnPropertyDescriptor(URL, 'createObjectURL'),
    revokeObjectURL: Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL'),
  };

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    for (const [name, descriptor] of Object.entries(original)) {
      if (descriptor) Object.defineProperty(URL, name, descriptor);
      else Reflect.deleteProperty(URL, name);
    }
  });

  it('names files like the report endpoint', () => {
    expect(reportFilename('decision:001', 'markdown')).toBe(
      'release-decision-decision-001.md',
    );
    expect(reportFilename('d', 'junit')).toBe('release-decision-d.xml');
    expect(reportFilename('d', 'json')).toBe('release-decision-d.json');
  });

  it('saves report text through a temporary object URL', async () => {
    vi.useFakeTimers();
    const createObjectURL = vi.fn((blob: Blob) => {
      void blob;
      return 'blob:report';
    });
    const revokeObjectURL = vi.fn();
    // jsdom has no object URLs; define them for this test only.
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      value: createObjectURL,
    });
    Object.defineProperty(URL, 'revokeObjectURL', {
      configurable: true,
      value: revokeObjectURL,
    });
    const clicked: HTMLAnchorElement[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(function (this: HTMLAnchorElement) {
        clicked.push(this);
      });

    saveReport('# Report\n', 'decision-001', 'markdown');

    expect(clicked).toHaveLength(1);
    expect(clicked[0]?.download).toBe('release-decision-decision-001.md');
    expect(clicked[0]?.getAttribute('href')).toBe('blob:report');
    expect(clicked[0]?.isConnected).toBe(false);
    const blob = createObjectURL.mock.calls[0]?.[0];
    expect(blob?.type).toBe('text/markdown;charset=utf-8');
    expect(await blob?.text()).toBe('# Report\n');
    expect(revokeObjectURL).not.toHaveBeenCalled();
    vi.runAllTimers();
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:report');
  });
});
