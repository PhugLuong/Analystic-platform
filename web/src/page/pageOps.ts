import type { PageCardInput, PageView, PageViewInput, ResultRecord } from "../api/types";
import { buildSpec } from "../chart/buildSpec";
import type { ChartEncoding } from "../chart/defaultEncoding";
import { autoPlace, layoutAfter, widthFor, type Placed } from "./grid";

export function cardFor(sid: string, record: ResultRecord, encoding: ChartEncoding): PageCardInput {
  const kind = encoding.chartKind === "kpi" ? "kpi" : buildSpec(encoding, record.columns, record.rows ?? []) ? "chart" : "table";
  return {
    id: `${record.id}-${sid.replace(/[^A-Za-z0-9]/g, "").slice(0, 12)}`,
    kind,
    width: kind === "kpi" ? 2 : 3,
    session_id: sid,
    result_id: record.id,
    encoding,
  };
}

export function hasResult(page: PageView | null, sid: string, rid: string): boolean {
  return page?.items.some((item) => item.session_id === sid && item.result_id === rid) ?? false;
}

/** PUT body: every card carries its grid `layout` (cards without one are auto-placed) and a `width` derived from it. */
export function toInput(page: PageView): PageViewInput {
  const placed = autoPlace(page.items);
  return {
    title: page.title,
    subtitle: page.subtitle,
    items: page.items.map((item, index) => {
      const { x, y, w, h } = placed[index];
      const layout = { x, y, w, h };
      return {
        id: item.id,
        kind: item.kind,
        width: widthFor(item.kind, layout.w),
        layout,
        ...(item.hidden !== undefined ? { hidden: item.hidden } : {}),
        ...(item.session_id !== undefined ? { session_id: item.session_id } : {}),
        ...(item.result_id !== undefined ? { result_id: item.result_id } : {}),
        ...(item.encoding !== undefined ? { encoding: item.encoding } : {}),
        ...(item.text !== undefined ? { text: item.text } : {}),
      };
    }),
  };
}

export function move(items: PageView["items"], id: string, direction: -1 | 1): PageView["items"] {
  const index = items.findIndex((item) => item.id === id);
  const target = index + direction;
  if (index < 0 || target < 0 || target >= items.length) return items;
  const next = [...items];
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}

export function remove(items: PageView["items"], id: string): PageView["items"] {
  return items.filter((item) => item.id !== id);
}

/** Writes the placed rectangles into the matching cards; cards that are not in `placed` (hidden ones) keep their own. */
export function applyLayouts(items: PageView["items"], placed: Placed[]): PageView["items"] {
  const byId = new Map(placed.map(({ id, ...layout }) => [id, layout]));
  return items.map((item) => byId.has(item.id) ? { ...item, layout: byId.get(item.id)! } : item);
}

/** Shows or hides a card on the board. A card that becomes visible is dropped into the grid like a moved one. */
export function toggleHidden(items: PageView["items"], id: string): PageView["items"] {
  const target = items.find((item) => item.id === id);
  if (!target) return items;
  const hidden = !target.hidden;
  const next = items.map((item) => item.id === id ? { ...item, hidden } : item);
  if (hidden) return next;
  const placed = autoPlace(next.filter((item) => !item.hidden));
  const spot = placed.find((item) => item.id === id);
  return spot ? applyLayouts(next, layoutAfter(placed, id, spot)) : next;
}

export function noteCard(text: string): PageCardInput {
  return { id: `n${Math.random().toString(36).slice(2, 12)}`, kind: "note", width: 6, text };
}
