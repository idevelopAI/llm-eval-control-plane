import type { ReportFormatId } from './view-model';
import { reportFormats } from './view-model';

const MEDIA_TYPES: Readonly<Record<ReportFormatId, string>> = {
  json: 'application/json',
  junit: 'application/xml',
  markdown: 'text/markdown;charset=utf-8',
};

/** Same name the report endpoint suggests in its Content-Disposition header. */
export function reportFilename(decisionId: string, format: ReportFormatId) {
  const extension =
    reportFormats.find((item) => item.id === format)?.extension ?? 'txt';
  return `release-decision-${decisionId.replaceAll(':', '-')}.${extension}`;
}

/** Hand report text to the browser as a file without leaving the page. */
export function saveReport(
  text: string,
  decisionId: string,
  format: ReportFormatId,
  document: Document = globalThis.document,
) {
  const url = URL.createObjectURL(new Blob([text], { type: MEDIA_TYPES[format] }));
  const link = document.createElement('a');
  link.href = url;
  link.download = reportFilename(decisionId, format);
  link.rel = 'noopener';
  document.body.append(link);
  try {
    link.click();
  } finally {
    link.remove();
    // Revoke after the click has been dispatched so the download can start.
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}
