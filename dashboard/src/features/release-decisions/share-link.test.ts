import { describe, expect, it } from 'vitest';

import { demoGates } from './demo-release';
import {
  hasShareParameters,
  linkedGate,
  readShareLink,
  shareLinkFor,
  withShareLink,
} from './share-link';

describe('share links', () => {
  it('reads a decision, gate, and lens from the query string', () => {
    expect(
      readShareLink('?decision=d-1&metric=quality.exact_match&slice=language%2Fde&lens=language'),
    ).toEqual({
      decisionId: 'd-1',
      lens: 'language',
      metric: 'quality.exact_match',
      slice: 'language/de',
    });
  });

  it('ignores links without a decision and malformed values', () => {
    expect(readShareLink('?metric=quality.exact_match')).toBeNull();
    expect(readShareLink(`?decision=${'d'.repeat(129)}`)).toBeNull();
    expect(readShareLink('?decision=d-1&lens=private&slice=orphan')).toEqual({
      decisionId: 'd-1',
      lens: 'all',
      metric: null,
      slice: null,
    });
    expect(hasShareParameters('?lens=task')).toBe(true);
    expect(hasShareParameters('?utm=x')).toBe(false);
  });

  it('replaces only share parameters and keeps the section hash', () => {
    const link = shareLinkFor('d-1', demoGates[2], 'language');

    expect(
      withShareLink('https://demo.test/?keep=1&metric=old#gate-ledger', link),
    ).toBe(
      '/?keep=1&decision=d-1&metric=quality.exact_match&slice=language%2Fde&lens=language#gate-ledger',
    );
    expect(withShareLink('https://demo.test/?decision=d-1#x', link, '#case-evidence'))
      .toMatch(/#case-evidence$/);
    expect(
      withShareLink('https://demo.test/?keep=1&decision=d-1&lens=task#x', null),
    ).toBe('/?keep=1#x');
    expect(withShareLink('https://demo.test/', shareLinkFor('d-1', demoGates[1], 'all')))
      .toBe('/?decision=d-1&metric=quality.exact_match');
  });

  it('matches a gate by exact metric and slice', () => {
    const overall = readShareLink('?decision=d&metric=quality.exact_match');
    const german = readShareLink(
      '?decision=d&metric=quality.exact_match&slice=language%2Fde',
    );
    const missing = readShareLink('?decision=d&metric=quality.exact_match&slice=x');

    expect(overall && linkedGate(overall, demoGates)?.label).toBe('Exact match');
    expect(german && linkedGate(german, demoGates)?.label).toBe(
      'Exact match · German',
    );
    expect(missing && linkedGate(missing, demoGates)).toBeUndefined();
  });
});
