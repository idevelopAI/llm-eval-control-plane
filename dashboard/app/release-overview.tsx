'use client';

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';

import DistributionComparison from './distribution-comparison';
import {
  demoDashboardModel,
  demoModelForGate,
  demoReportDownloads,
} from '@/src/features/release-decisions/demo-release';
import {
  browserSearch,
  hasShareParameters,
  linkedGate,
  readShareLink,
  replaceShareLink,
  serverSearch,
  shareLinkFor,
  subscribeToShareLink,
} from '@/src/features/release-decisions/share-link';
import type { ReleaseCaseChangeFilter } from '@/src/features/release-decisions/use-live-release';
import {
  filterOptions,
  reportFormats,
  type FilterId,
  type GateView,
  type ReleaseDashboardModel,
  type ReportFormatId,
} from '@/src/features/release-decisions/view-model';

const REPOSITORY_URL = 'https://github.com/idevelopAI/llm-eval-control-plane';
const ARCHITECTURE_URL = `${REPOSITORY_URL}/blob/main/docs/architecture.md`;
const SECURITY_URL = `${REPOSITORY_URL}/blob/main/docs/security/threat-model.md`;

const evidenceSectionIds = [
  'overview',
  'gate-ledger',
  'case-evidence',
  'distribution-evidence',
] as const;

type EvidenceSectionId = (typeof evidenceSectionIds)[number];

function formatScore(value: number | null | undefined) {
  return value == null ? '—' : value.toFixed(3);
}

function formatDelta(value: number | null | undefined) {
  if (value == null) return '—';
  if (value === 0) return '0.000';
  return `${value > 0 ? '+' : '−'}${Math.abs(value).toFixed(3)}`;
}

type ScoreScale = Readonly<{ max: number; threshold: number }>;

/**
 * Bars start at zero so their lengths stay proportional. Scores bounded by one
 * share a fixed 0–1 axis; larger metrics such as latency get per-gate headroom.
 */
function scoreScale(gate: GateView['gate']): ScoreScale {
  const largest = Math.max(
    gate.threshold,
    gate.aggregate.baseline.mean ?? 0,
    gate.aggregate.candidate.mean ?? 0,
  );
  return { max: largest <= 1 ? 1 : largest * 1.1, threshold: gate.threshold };
}

function scorePercent(value: number, scale: ScoreScale) {
  const percent = (value / scale.max) * 100;
  return `${Math.min(100, Math.max(0, percent)).toFixed(2)}%`;
}

/** Decorative: the adjacent text carries the same values for assistive tech. */
function ScoreBar({
  scale,
  value,
}: Readonly<{ scale: ScoreScale; value: number | null | undefined }>) {
  const threshold = scorePercent(scale.threshold, scale);
  return (
    <svg
      aria-hidden="true"
      className="score-bar"
      focusable="false"
      height="12"
      width="100%"
    >
      <rect className="score-bar-track" height="6" rx="3" width="100%" y="3" />
      {value == null ? null : (
        <rect
          className="score-bar-fill"
          height="6"
          rx="3"
          width={scorePercent(value, scale)}
          y="3"
        />
      )}
      <line
        className="score-bar-threshold"
        x1={threshold}
        x2={threshold}
        y1="0"
        y2="12"
      />
    </svg>
  );
}

function gateScope(gate: GateView) {
  return gate.gate.slice ?? 'all cases';
}

const failureLabels: Readonly<
  Record<GateView['gate']['failure_codes'][number], string>
> = {
  coverage: 'coverage failed',
  insufficient_evidence: 'not enough cases',
  regression: 'regression failed',
  threshold: 'threshold failed',
};

/** Below this many scored cases, the ledger says how much one case weighs. */
const SMALL_SAMPLE_CASES = 20;

function caseWeight(scored: number) {
  const percent = 100 / scored;
  return `${Number.isInteger(percent) ? percent : percent.toFixed(1)}%`;
}

function changeLabel(
  value: NonNullable<ReleaseDashboardModel['cases']>[number]['change'],
) {
  return value.replaceAll('_', ' ');
}

function passLabel(value: boolean | null) {
  if (value == null) return 'unavailable';
  return value ? 'passed' : 'failed';
}

function passClass(value: boolean | null) {
  if (value == null) return 'neutral-text';
  return value ? 'pass-text' : 'fail-text';
}

const caseChangeOptions: readonly Readonly<{
  id: ReleaseCaseChangeFilter;
  label: string;
}>[] = [
  { id: 'all', label: 'All transitions' },
  { id: 'newly_failing', label: 'Newly failing' },
  { id: 'newly_passing', label: 'Newly passing' },
  { id: 'unchanged_failing', label: 'Unchanged failing' },
  { id: 'unchanged_passing', label: 'Unchanged passing' },
  { id: 'incomparable', label: 'Incomparable' },
];

/**
 * Where decision reports come from: pre-rendered files for the public demo, or
 * an authenticated download for live decisions. A live download rejects with an
 * Error whose message is safe to show.
 */
export type ReportDownloads =
  | Readonly<{ kind: 'static'; href: (format: ReportFormatId) => string }>
  | Readonly<{
      download: (format: ReportFormatId) => Promise<void>;
      kind: 'live';
    }>;

function ReportDownloadList({
  reports,
}: Readonly<{ reports: ReportDownloads }>) {
  const [pending, setPending] = useState<ReportFormatId | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  async function download(format: ReportFormatId) {
    if (reports.kind !== 'live') return;
    setPending(format);
    setFailure(null);
    try {
      await reports.download(format);
    } catch (error) {
      setFailure(
        error instanceof Error && error.message
          ? error.message
          : 'The report could not be downloaded.',
      );
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="report-downloads">
      <span id="report-downloads-label">Download report</span>
      <div aria-labelledby="report-downloads-label" role="group">
        {reportFormats.map((format) =>
          reports.kind === 'static' ? (
            <a
              download
              href={reports.href(format.id)}
              key={format.id}
            >
              {format.label}
            </a>
          ) : (
            <button
              aria-busy={pending === format.id}
              disabled={pending != null}
              key={format.id}
              onClick={() => void download(format.id)}
              type="button"
            >
              {pending === format.id ? 'Preparing…' : format.label}
            </button>
          ),
        )}
      </div>
      {failure ? (
        <p className="report-download-error" role="alert">
          {failure}
        </p>
      ) : null}
    </div>
  );
}

export type SectionChrome = Readonly<{
  activeSection: EvidenceSectionId;
  setActiveSection: (section: EvidenceSectionId) => void;
}>;

/** Tracks the evidence section named by the URL hash. */
export function useSectionChrome(): SectionChrome {
  const [activeSection, setActiveSection] =
    useState<EvidenceSectionId>('overview');

  useEffect(() => {
    function syncSectionFromHash() {
      const hash = window.location.hash?.slice(1) ?? '';
      setActiveSection(
        evidenceSectionIds.includes(hash as EvidenceSectionId)
          ? (hash as EvidenceSectionId)
          : 'overview',
      );
    }

    syncSectionFromHash();
    window.addEventListener('hashchange', syncSectionFromHash);
    return () => window.removeEventListener('hashchange', syncSectionFromHash);
  }, []);

  return useMemo(
    () => ({ activeSection, setActiveSection }),
    [activeSection],
  );
}

export function AppHeader({
  activeSection,
  onNavigate,
  standalone = false,
}: Readonly<{
  activeSection: EvidenceSectionId;
  onNavigate: (section: EvidenceSectionId) => void;
  /** Rendered outside the dashboard shell, so it supplies its own page gutter. */
  standalone?: boolean;
}>) {
  const sectionNavRef = useRef<HTMLElement>(null);

  // On narrow screens the tabs scroll sideways; keep the current one in view
  // without moving the page itself.
  useEffect(() => {
    const nav = sectionNavRef.current;
    const current = nav?.querySelector<HTMLElement>('[aria-current="location"]');
    if (!nav || !current) return;
    const bounds = nav.getBoundingClientRect();
    const tab = current.getBoundingClientRect();
    if (tab.right > bounds.right) nav.scrollLeft += tab.right - bounds.right + 4;
    else if (tab.left < bounds.left) nav.scrollLeft -= bounds.left - tab.left + 4;
  }, [activeSection]);

  return (
    <>
      <a className="skip-link" href="#overview">
        Skip to release evidence
      </a>
      <aside
        aria-label="Product navigation"
        className={standalone ? 'app-sidebar is-standalone' : 'app-sidebar'}
      >
        <a
          className="brand"
          href="#overview"
          aria-label="LLM Eval Control Plane overview"
          onClick={() => onNavigate('overview')}
        >
          <span className="brand-mark" aria-hidden="true">
            EC
          </span>
          <span>
            <strong>Eval Control</strong>
            <small>LLM release system</small>
          </span>
        </a>

        <nav
          aria-label="Evidence sections"
          className="sidebar-nav"
          ref={sectionNavRef}
        >
          <p>Evidence</p>
          <a
            aria-current={activeSection === 'overview' ? 'location' : undefined}
            className={activeSection === 'overview' ? 'is-active' : undefined}
            href="#overview"
            onClick={() => onNavigate('overview')}
          >
            <span aria-hidden="true">01</span>
            Overview
          </a>
          <a
            aria-current={activeSection === 'gate-ledger' ? 'location' : undefined}
            className={activeSection === 'gate-ledger' ? 'is-active' : undefined}
            href="#gate-ledger"
            onClick={() => onNavigate('gate-ledger')}
          >
            <span aria-hidden="true">02</span>
            Release gates
          </a>
          <a
            aria-current={activeSection === 'case-evidence' ? 'location' : undefined}
            className={activeSection === 'case-evidence' ? 'is-active' : undefined}
            href="#case-evidence"
            onClick={() => onNavigate('case-evidence')}
          >
            <span aria-hidden="true">03</span>
            Case evidence
          </a>
          <a
            aria-current={
              activeSection === 'distribution-evidence' ? 'location' : undefined
            }
            className={
              activeSection === 'distribution-evidence' ? 'is-active' : undefined
            }
            href="#distribution-evidence"
            onClick={() => onNavigate('distribution-evidence')}
          >
            <span aria-hidden="true">04</span>
            Distributions
          </a>
        </nav>

        <nav className="sidebar-nav sidebar-resources" aria-label="Project resources">
          <p>Resources</p>
          <a href={REPOSITORY_URL} rel="noreferrer" target="_blank">
            <span aria-hidden="true">↗</span>
            Source code
          </a>
          <a href={ARCHITECTURE_URL} rel="noreferrer" target="_blank">
            <span aria-hidden="true">↗</span>
            Architecture
          </a>
          <a href={SECURITY_URL} rel="noreferrer" target="_blank">
            <span aria-hidden="true">↗</span>
            Security model
          </a>
        </nav>

        <div className="sidebar-assurance">
          <span aria-hidden="true">✓</span>
          <p>
            <strong>No API or model requests</strong>
            Synthetic evidence only. No credentials or backend dependency.
          </p>
        </div>
      </aside>
    </>
  );
}

export type ReleaseOverviewViewProps = Readonly<{
  busy?: boolean;
  caseChangeFilter?: ReleaseCaseChangeFilter;
  caseDisplayLimitReached?: boolean;
  caseEvidenceIssue?: Readonly<{
    message: string;
    requestId: string | null;
  }> | null;
  caseLoadMoreAvailable?: boolean;
  distributionEvidenceIssue?: Readonly<{
    message: string;
    requestId: string | null;
  }> | null;
  model: ReleaseDashboardModel;
  onLoadMoreCases?: () => void;
  onRetryCaseEvidence?: () => void;
  onRetryDistributionEvidence?: () => void;
  onSelectCaseChange?: (change: ReleaseCaseChangeFilter) => void;
  /**
   * Section state owned by a parent that renders {@link AppHeader} itself, so
   * the header can sit above controls placed before this view.
   */
  chrome?: SectionChrome;
  onSelectGate: (gateId: string) => void;
  /** Report download source; omitted when no report can be produced. */
  reports?: ReportDownloads;
  sourceLabel: string;
}>;

export function ReleaseOverviewView({
  busy = false,
  caseChangeFilter,
  caseDisplayLimitReached = false,
  caseEvidenceIssue = null,
  caseLoadMoreAvailable = false,
  chrome,
  distributionEvidenceIssue = null,
  model,
  onLoadMoreCases,
  onRetryCaseEvidence,
  onRetryDistributionEvidence,
  onSelectCaseChange,
  onSelectGate,
  reports,
  sourceLabel,
}: ReleaseOverviewViewProps) {
  // The query string owns the slice lens so the address bar is always a
  // shareable link to what is on screen.
  const search = useSyncExternalStore(
    subscribeToShareLink,
    browserSearch,
    serverSearch,
  );
  const shareLink = useMemo(() => readShareLink(search), [search]);
  const activeFilter: FilterId =
    shareLink?.decisionId === model.release.decisionId ? shareLink.lens : 'all';
  const ownChrome = useSectionChrome();
  const { activeSection, setActiveSection } = chrome ?? ownChrome;
  const [expandedCaseId, setExpandedCaseId] = useState<string | null>(null);
  const caseHeadingRef = useRef<HTMLHeadingElement>(null);
  const shareLinkApplied = useRef(false);

  // Restore a shared gate and lens once, after hydration. A link to another
  // decision is cleared so the address bar never names evidence not on screen.
  useEffect(() => {
    if (shareLinkApplied.current) return;
    shareLinkApplied.current = true;
    const link = readShareLink(window.location.search);
    if (link == null || link.decisionId !== model.release.decisionId) {
      if (hasShareParameters(window.location.search)) replaceShareLink(null);
      return;
    }
    const gate = linkedGate(link, model.gates);
    const current = model.gates.find((item) => item.id === model.selectedGateId);
    if (gate && gate.id !== model.selectedGateId) onSelectGate(gate.id);
    // Normalize: drop a metric or slice that names no gate in this decision.
    replaceShareLink(
      shareLinkFor(model.release.decisionId, gate ?? current, link.lens),
    );
    // The browser scrolled to the hash before the lens hid any gate rows;
    // scroll again once the restored selection has rendered.
    const section = window.location.hash.slice(1);
    if (evidenceSectionIds.includes(section as EvidenceSectionId)) {
      window.requestAnimationFrame(() =>
        document.getElementById(section)?.scrollIntoView(),
      );
    }
  }, [model, onSelectGate]);

  const visibleGates = useMemo(
    () =>
      activeFilter === 'all'
        ? model.gates
        : model.gates.filter((gate) => gate.filter === activeFilter),
    [activeFilter, model.gates],
  );
  const visibleCases = useMemo(
    () =>
      model.cases?.filter((item) =>
        item.gateIds.some((gateId) => gateId === model.selectedGateId),
      ) ?? [],
    [model.cases, model.selectedGateId],
  );
  const selectedGate = model.gates.find(
    (gate) => gate.id === model.selectedGateId,
  );
  // An empty slice lens leaves the previous gate selected; say so instead of
  // presenting its evidence as if it belonged to the lens.
  const selectedGateOutsideLens =
    selectedGate != null &&
    !visibleGates.some((gate) => gate.id === selectedGate.id);
  const activeFilterLabel =
    filterOptions.find((option) => option.id === activeFilter)?.label ?? '';
  const failedGates = model.gates.filter((gate) => gate.gate.status === 'failed');
  const reviewGate = failedGates[0] ?? model.gates[0];
  const newlyFailingCases =
    model.cases == null
      ? null
      : visibleCases.filter((item) => item.change === 'newly_failing').length;
  const releaseFailed = model.release.status === 'failed';
  const passedGateCount = model.gates.length - failedGates.length;
  const candidateAttempted =
    selectedGate?.gate.aggregate.candidate.attempted ?? 0;
  const candidateScored = selectedGate?.gate.aggregate.candidate.scored ?? 0;

  function focusCaseInbox() {
    setActiveSection('case-evidence');
    window.requestAnimationFrame(() => caseHeadingRef.current?.focus());
  }

  function rememberSelection(
    gate: GateView | undefined,
    lens: FilterId,
    hash?: string,
  ) {
    replaceShareLink(shareLinkFor(model.release.decisionId, gate, lens), hash);
  }

  function selectFilter(filter: FilterId) {
    setExpandedCaseId(null);
    const candidates =
      filter === 'all'
        ? model.gates
        : model.gates.filter((gate) => gate.filter === filter);
    const next = candidates.find((gate) => gate.gate.status === 'failed') ?? candidates[0];
    if (next && next.id !== model.selectedGateId) onSelectGate(next.id);
    rememberSelection(next ?? selectedGate, filter);
  }

  function selectGate(gate: GateView) {
    setExpandedCaseId(null);
    onSelectGate(gate.id);
    rememberSelection(gate, gate.filter, '#case-evidence');
    focusCaseInbox();
  }

  return (
    <div className="dashboard-shell" aria-busy={busy}>
      {chrome ? null : (
        <AppHeader activeSection={activeSection} onNavigate={setActiveSection} />
      )}

      <div className="dashboard-workspace">
        <header className="masthead">
          <div className="workspace-heading">
            <p className="eyebrow">LLM Eval Control Plane</p>
            <h1>Release evidence</h1>
            <p>
              Compare a candidate against an immutable baseline and trace every
              policy decision to bounded evidence.
            </p>
          </div>

          <div className="workspace-context">
            <div className="project-context" aria-label="Current project">
              <span>Project</span>
              <strong>{model.release.project}</strong>
            </div>

            <div className="mode-pill">
              <span className="mode-dot" aria-hidden="true" />
              <span>
                <strong>{model.release.executionMode}</strong>
                <small>
                  {model.release.simulated
                    ? 'Synthetic latency and usage'
                    : 'Observed latency and usage'}
                </small>
              </span>
            </div>
          </div>
        </header>

        <main id="overview" tabIndex={-1}>
          <section className="metric-grid" aria-label="Release summary">
            <article className="metric-card metric-card-primary">
              <p>Gates passed</p>
              <strong>
                {passedGateCount}<small> / {model.gates.length}</small>
              </strong>
              <span>
                {failedGates.length} {failedGates.length === 1 ? 'gate' : 'gates'}{' '}
                {failedGates.length === 1 ? 'requires' : 'require'} review
              </span>
            </article>
            <article className={`metric-card decision-metric ${releaseFailed ? 'is-failed' : 'is-passed'}`}>
              <p>Release decision</p>
              <strong>{releaseFailed ? 'Blocked' : 'Passed'}</strong>
              <span>{releaseFailed ? 'Policy prevented regression' : 'Policy requirements met'}</span>
            </article>
            <article className="metric-card">
              <p>Newly failing cases</p>
              <strong>{newlyFailingCases ?? '—'}</strong>
              <span>Selected gate projection</span>
            </article>
            <article className="metric-card">
              <p>Selected gate coverage</p>
              <strong>
                {candidateScored}<small> / {candidateAttempted}</small>
              </strong>
              <span>Scored / attempted cases</span>
            </article>
          </section>

        <section
          className={`decision-hero ${releaseFailed ? 'is-failed' : 'is-passed'}`}
          id="decision"
        >
          <div className="hero-copy">
            <p className="eyebrow">
              Decision · {model.release.createdAt} · {model.release.spec}
            </p>
            <div className="verdict-line">
              <span className="verdict-icon" aria-hidden="true">
                {releaseFailed ? '×' : '✓'}
              </span>
              <div>
                <h2>{releaseFailed ? 'Release blocked' : 'Release passed'}</h2>
                <p>
                  {releaseFailed
                    ? `Blocked by ${failedGates.length} of ${model.gates.length} configured gates.`
                    : `All ${model.gates.length} configured gates passed the release policy.`}
                </p>
              </div>
            </div>
            <div className="comparison-identity" aria-label="Run comparison">
              <span>
                <small>Baseline</small>
                <strong>{model.release.baseline}</strong>
              </span>
              <span className="comparison-arrow" aria-hidden="true">
                →
              </span>
              <span>
                <small>Candidate</small>
                <strong>{model.release.candidate}</strong>
              </span>
              <span className="dataset-label">
                <small>Dataset</small>
                <strong>{model.release.dataset}</strong>
              </span>
            </div>
            {reports ? <ReportDownloadList reports={reports} /> : null}
          </div>

          <div className="decision-summary">
            <p className="eyebrow">First review</p>
            <strong className="review-gate-name">
              {reviewGate?.label ?? 'No configured gate'}
            </strong>
            {reviewGate ? <code>{reviewGate.gate.metric}</code> : null}
            <p>
              {releaseFailed
                ? 'Inspect the blocked gate, then follow its case-level score transitions.'
                : 'Inspect the strongest available gate evidence for this decision.'}
            </p>
            {reviewGate ? (
              <button
                className="primary-action"
                type="button"
                onClick={() => selectGate(reviewGate)}
              >
                {releaseFailed ? 'Review failed gate' : 'Review gate evidence'}
                <span aria-hidden="true">→</span>
              </button>
            ) : null}
          </div>
        </section>

        <section className="filter-strip" aria-labelledby="filter-heading">
          <div>
            <p className="eyebrow" id="filter-heading">
              Slice lens
            </p>
            <div className="filter-list">
              {filterOptions.map((filter) => (
                <button
                  aria-pressed={activeFilter === filter.id}
                  className={activeFilter === filter.id ? 'is-active' : ''}
                  key={filter.id}
                  onClick={() => selectFilter(filter.id)}
                  type="button"
                >
                  {filter.label}
                </button>
              ))}
            </div>
          </div>
          <p className="delta-definition">
            Delta is always <strong>candidate − baseline</strong>
          </p>
        </section>

        <div className="decision-grid">
          <section
            className="ledger-panel"
            id="gate-ledger"
            aria-labelledby="ledger-heading"
          >
            <div className="panel-heading">
              <div>
                <p className="eyebrow">Decision evidence</p>
                <h2 id="ledger-heading">Gate ledger</h2>
              </div>
              <span className="result-count">
                {visibleGates.length} shown · failed first
              </span>
            </div>

            <div className="gate-list">
              {visibleGates.length ? (
                visibleGates.map((item) => {
                  const { aggregate } = item.gate;
                  const isFailed = item.gate.status === 'failed';
                  const isSelected = item.id === model.selectedGateId;
                  const scale = scoreScale(item.gate);
                  return (
                    <button
                      aria-pressed={isSelected}
                      className={`gate-row ${isFailed ? 'is-failed' : 'is-passed'} ${isSelected ? 'is-selected' : ''}`}
                      key={item.id}
                      onClick={() => selectGate(item)}
                      type="button"
                    >
                      <span className="gate-status" aria-hidden="true">
                        {isFailed ? '×' : '✓'}
                      </span>
                      <span className="gate-identity">
                        <strong>{item.label}</strong>
                        <code>{item.gate.metric}</code>
                        <small>{gateScope(item)}</small>
                      </span>
                      <span className="score-comparison">
                        <span className="score-row">
                          <small>Baseline</small>
                          <ScoreBar scale={scale} value={aggregate.baseline.mean} />
                          <strong>{formatScore(aggregate.baseline.mean)}</strong>
                        </span>
                        <span className="score-row is-candidate">
                          <small>Candidate</small>
                          <ScoreBar scale={scale} value={aggregate.candidate.mean} />
                          <strong>{formatScore(aggregate.candidate.mean)}</strong>
                        </span>
                        <small className="score-threshold">
                          Pass at {item.gate.direction === 'higher_is_better' ? '≥' : '≤'}{' '}
                          {formatScore(item.gate.threshold)}
                        </small>
                      </span>
                      <span className="delta-cell">
                        <small>Delta</small>
                        <strong>{formatDelta(aggregate.delta)}</strong>
                        {item.gate.evidence?.delta_interval ? (
                          <em
                            className="delta-range"
                            title="Approximate 95% range for the mean case delta. It does not change the gate result."
                          >
                            <span>95% range</span>{' '}
                            <span className="delta-range-values">
                              {formatDelta(item.gate.evidence.delta_interval.lower)} to{' '}
                              {formatDelta(item.gate.evidence.delta_interval.upper)}
                            </span>
                          </em>
                        ) : null}
                      </span>
                      <span className="coverage-cell">
                        <small>Scored / attempted</small>
                        <strong>
                          {aggregate.baseline.scored}/{aggregate.baseline.attempted}
                          <span aria-hidden="true"> ↔ </span>
                          {aggregate.candidate.scored}/{aggregate.candidate.attempted}
                        </strong>
                        {aggregate.candidate.scored > 0 &&
                        aggregate.candidate.scored < SMALL_SAMPLE_CASES ? (
                          <em>
                            Small sample · each case is{' '}
                            {caseWeight(aggregate.candidate.scored)} of the mean
                          </em>
                        ) : null}
                        {item.gate.min_cases != null ? (
                          <em>Needs at least {item.gate.min_cases} scored cases</em>
                        ) : null}
                      </span>
                      <span className="gate-outcome">
                        <strong>{isFailed ? 'Failed' : 'Passed'}</strong>
                        {isFailed ? (
                          <span>
                            {item.gate.failure_codes.map((code) => (
                              <small key={code}>{failureLabels[code]}</small>
                            ))}
                          </span>
                        ) : (
                          <small>Within release policy</small>
                        )}
                      </span>
                    </button>
                  );
                })
              ) : (
                <div className="empty-state">
                  <p>No configured gate uses this slice family yet.</p>
                  <button onClick={() => selectFilter('all')} type="button">
                    Show all gates
                  </button>
                </div>
              )}
            </div>
          </section>

          <aside
            className="case-panel"
            id="case-evidence"
            aria-labelledby="case-heading"
          >
            <div className="panel-heading case-heading">
              <div>
                <p className="eyebrow">Regression inbox</p>
                <h2 id="case-heading" ref={caseHeadingRef} tabIndex={-1}>
                  Scoring evidence
                </h2>
              </div>
              <span className="case-count">
                {model.cases == null
                  ? 'Unavailable'
                  : `${visibleCases.length} shown · selected gate${model.casePageTruncated ? ' · more available' : ''}`}
              </span>
            </div>

            {selectedGate ? (
              <p className="scope-note">
                Scoped to <strong>{selectedGate.gate.metric}</strong> ·{' '}
                {gateScope(selectedGate)}
                {selectedGateOutsideLens ? (
                  <span className="scope-outside">
                    {' '}
                    · outside the {activeFilterLabel} lens
                  </span>
                ) : null}
              </p>
            ) : (
              <p className="scope-note">Select a gate to inspect scoring evidence.</p>
            )}

            {caseChangeFilter && onSelectCaseChange ? (
              <div className="case-filter">
                <label htmlFor="case-change-filter">Case transition</label>
                <select
                  disabled={busy}
                  id="case-change-filter"
                  onChange={(event) =>
                    onSelectCaseChange(
                      event.currentTarget.value as ReleaseCaseChangeFilter,
                    )
                  }
                  value={caseChangeFilter}
                >
                  {caseChangeOptions.map((option) => (
                    <option key={option.id} value={option.id}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}

            {model.cases == null ? (
              <div className="panel-evidence-error" role="alert">
                <strong>Case evidence is unavailable.</strong>
                <p>
                  {caseEvidenceIssue?.message ??
                    'The case projection could not be loaded.'}
                </p>
                {caseEvidenceIssue?.requestId ? (
                  <small>Request ID: {caseEvidenceIssue.requestId}</small>
                ) : null}
                {onRetryCaseEvidence ? (
                  <button
                    disabled={busy}
                    onClick={onRetryCaseEvidence}
                    type="button"
                  >
                    Retry case evidence
                  </button>
                ) : null}
              </div>
            ) : (
              <div className="case-list">
                {visibleCases.length ? (
                  visibleCases.map((item) => {
                    const expanded = expandedCaseId === item.id;
                    const evidenceId = `case-evidence-${encodeURIComponent(item.id)}`;
                    return (
                      <article className="case-card" key={item.id}>
                        <div className="case-title">
                          <div>
                            <span className="transition-badge">
                              {changeLabel(item.change)}
                            </span>
                            <h3>{item.id}</h3>
                          </div>
                          <span className="case-transition">
                            <span className={passClass(item.baselinePassed)}>
                              {passLabel(item.baselinePassed)}
                            </span>
                            <span aria-hidden="true">→</span>
                            <span className={passClass(item.candidatePassed)}>
                              {passLabel(item.candidatePassed)}
                            </span>
                          </span>
                        </div>

                        <code className="case-metric">{item.metric}</code>
                        <div className="slice-tags" aria-label="Case slices">
                          {item.slices.length ? (
                            item.slices.map((slice) => (
                              <span key={slice}>{slice}</span>
                            ))
                          ) : (
                            <span>no slice labels</span>
                          )}
                        </div>

                        <button
                          aria-controls={evidenceId}
                          aria-expanded={expanded}
                          aria-label={`${expanded ? 'Hide' : 'Inspect'} scoring evidence for ${item.id}`}
                          className="evidence-toggle"
                          onClick={() =>
                            setExpandedCaseId(expanded ? null : item.id)
                          }
                          type="button"
                        >
                          {expanded
                            ? 'Hide scoring evidence'
                            : 'Inspect scoring evidence'}
                          <span aria-hidden="true">{expanded ? '−' : '+'}</span>
                        </button>

                        {expanded ? (
                          <div className="case-evidence" id={evidenceId}>
                            <dl>
                              <div>
                                <dt>Baseline value</dt>
                                <dd>
                                  {formatScore(item.baselineValue)} ·{' '}
                                  {passLabel(item.baselinePassed)}
                                </dd>
                              </div>
                              <div>
                                <dt>Candidate value</dt>
                                <dd>
                                  {formatScore(item.candidateValue)} ·{' '}
                                  {passLabel(item.candidatePassed)}
                                </dd>
                              </div>
                              <div>
                                <dt>Case delta</dt>
                                <dd>{formatDelta(item.delta)}</dd>
                              </div>
                            </dl>
                            <p>
                              Score-only projection. Prompt, expected value,
                              target output, SQL, and stored rows are not present.
                            </p>
                          </div>
                        ) : null}
                      </article>
                    );
                  })
                ) : (
                  <div className="empty-state">
                    No cases are attached to this bounded gate projection.
                  </div>
                )}
              </div>
            )}

            {caseLoadMoreAvailable && onLoadMoreCases ? (
              <button
                className="load-more-cases"
                disabled={busy}
                onClick={onLoadMoreCases}
                type="button"
              >
                {busy ? 'Loading more cases…' : 'Load more cases'}
              </button>
            ) : null}
            {caseDisplayLimitReached ? (
              <p className="case-display-limit" role="status">
                This view reached its 500-case in-memory display limit.
              </p>
            ) : null}

            <div className="evidence-boundary">
              <span aria-hidden="true">i</span>
              <p>
                <strong>Safe evidence boundary</strong>
                Raw evaluation content is never transferred to this view.
              </p>
            </div>
          </aside>
        </div>

        {model.distributions ? (
          <DistributionComparison distributions={model.distributions} />
        ) : (
          <section
            className="distribution-panel panel-evidence-error"
            id="distribution-evidence"
            aria-labelledby="distribution-unavailable-heading"
            role="alert"
          >
            <p className="eyebrow">Privacy-bounded analytics</p>
            <h2 id="distribution-unavailable-heading">
              Distribution evidence is unavailable
            </h2>
            <p>
              {distributionEvidenceIssue?.message ??
                'The distribution projection could not be loaded.'}
            </p>
            {distributionEvidenceIssue?.requestId ? (
              <small>Request ID: {distributionEvidenceIssue.requestId}</small>
            ) : null}
            {onRetryDistributionEvidence ? (
              <button
                disabled={busy}
                onClick={onRetryDistributionEvidence}
                type="button"
              >
                Retry distribution evidence
              </button>
            ) : null}
          </section>
        )}

        <footer className="provenance-strip">
          <p>
            Decision <code>{model.release.decisionId}</code>
          </p>
          <p>
            Dataset digest <code>{model.release.datasetDigest}</code>
          </p>
          <p>
            Decision digest <code>{model.release.decisionDigest}</code>
          </p>
          <p>{sourceLabel}</p>
        </footer>
        </main>
      </div>
    </div>
  );
}

export default function ReleaseOverview() {
  const [model, setModel] = useState(demoDashboardModel);
  return (
    <ReleaseOverviewView
      model={model}
      onSelectGate={(gateId) => setModel(demoModelForGate(gateId))}
      reports={demoReportDownloads}
      sourceLabel="Synthetic release evidence · zero API or model calls"
    />
  );
}
