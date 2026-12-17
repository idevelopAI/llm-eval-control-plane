import { filterOptions, type FilterId, type GateView } from './view-model';

/**
 * Shareable dashboard state carried in the query string. The section stays in
 * the URL hash, so `?decision=…&metric=…#case-evidence` reopens one gate's
 * scoring evidence. Values are public identifiers only: decision IDs, metric
 * names, and canonical slice labels, never credentials or case content.
 */
export type ShareLink = Readonly<{
  decisionId: string;
  lens: FilterId;
  metric: string | null;
  slice: string | null;
}>;

const SHARE_KEYS = ['decision', 'metric', 'slice', 'lens'] as const;
const MAX_VALUE_LENGTH = 128;
const FILTER_IDS = new Set<string>(filterOptions.map((option) => option.id));

function boundedValue(params: URLSearchParams, key: string): string | null {
  const value = params.get(key);
  return value && value.length <= MAX_VALUE_LENGTH ? value : null;
}

/** Parse share parameters; anything malformed is ignored rather than trusted. */
export function readShareLink(search: string): ShareLink | null {
  const params = new URLSearchParams(search);
  const decisionId = boundedValue(params, 'decision');
  if (decisionId == null) return null;
  const lens = params.get('lens');
  const metric = boundedValue(params, 'metric');
  return {
    decisionId,
    lens: lens != null && FILTER_IDS.has(lens) ? (lens as FilterId) : 'all',
    metric,
    slice: metric == null ? null : boundedValue(params, 'slice'),
  };
}

export function hasShareParameters(search: string): boolean {
  const params = new URLSearchParams(search);
  return SHARE_KEYS.some((key) => params.has(key));
}

/** Find the gate a link names, matching metric and slice exactly. */
export function linkedGate(
  link: ShareLink,
  gates: readonly GateView[],
): GateView | undefined {
  if (link.metric == null) return undefined;
  return gates.find(
    (item) =>
      item.gate.metric === link.metric &&
      (item.gate.slice ?? null) === link.slice,
  );
}

/**
 * Return `href` with share parameters replaced; unrelated parameters are kept,
 * and so is the hash unless `hash` names a new one. Passing `null` removes
 * every share parameter.
 */
export function withShareLink(
  href: string,
  link: ShareLink | null,
  hash?: string,
): string {
  const url = new URL(href);
  for (const key of SHARE_KEYS) url.searchParams.delete(key);
  if (link) {
    url.searchParams.set('decision', link.decisionId);
    if (link.metric != null) {
      url.searchParams.set('metric', link.metric);
      if (link.slice != null) url.searchParams.set('slice', link.slice);
    }
    if (link.lens !== 'all') url.searchParams.set('lens', link.lens);
  }
  return `${url.pathname}${url.search}${hash ?? url.hash}`;
}

export function shareLinkFor(
  decisionId: string,
  gate: GateView | undefined,
  lens: FilterId,
): ShareLink {
  return {
    decisionId,
    lens,
    metric: gate?.gate.metric ?? null,
    slice: gate?.gate.slice ?? null,
  };
}

const SHARE_LINK_EVENT = 'release-share-link-change';

/** `useSyncExternalStore` source for the query string. */
export function subscribeToShareLink(onChange: () => void) {
  window.addEventListener('popstate', onChange);
  window.addEventListener(SHARE_LINK_EVENT, onChange);
  return () => {
    window.removeEventListener('popstate', onChange);
    window.removeEventListener(SHARE_LINK_EVENT, onChange);
  };
}

export function browserSearch() {
  return window.location.search;
}

/** Static prerendering has no URL; hydrate as an unlinked page. */
export function serverSearch() {
  return '';
}

/** Replace the current history entry's share state without navigating. */
export function replaceShareLink(link: ShareLink | null, hash?: string) {
  window.history.replaceState(
    null,
    '',
    withShareLink(window.location.href, link, hash),
  );
  window.dispatchEvent(new Event(SHARE_LINK_EVENT));
}
