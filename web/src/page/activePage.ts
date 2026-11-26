import type { PageSummary } from "../api/types";

const key = (wid: string) => `viqa.active-page.${wid}`;

/** The page last open in this workspace, or "" when nothing is remembered. */
export function recalledPage(wid: string): string {
  try { return localStorage.getItem(key(wid)) ?? ""; } catch { return ""; }
}

export function rememberPage(wid: string, pid: string): void {
  try { localStorage.setItem(key(wid), pid); } catch { /* private mode */ }
}

/** The remembered page when it still exists, otherwise the first page. */
export function pickPage(wid: string, pages: PageSummary[]): string | undefined {
  const saved = recalledPage(wid);
  return pages.some((entry) => entry.id === saved) ? saved : pages[0]?.id;
}
