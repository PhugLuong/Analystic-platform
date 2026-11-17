import type { CardLayout, PageKind } from "../api/types";

/** Pure geometry of the Page View board: a 12-column grid, rows of ROW_HEIGHT px, gaps of GAP px. */
export const COLS = 12;
export const ROW_HEIGHT = 40;
export const GAP = 12;
export const MIN_W = 2;
export const MIN_H = 2;
export const MAX_H = 40;
export const MAX_Y = 999;

export type Rect = CardLayout;
export interface Placed extends Rect { id: string }
export interface Placeable { id: string; kind: PageKind; width: 2 | 3 | 6; layout?: CardLayout | null }

export function defaultSize(kind: PageKind, width: 2 | 3 | 6): { w: number; h: number } {
  if (kind === "kpi") return { w: 3, h: 3 };
  if (kind === "chart") return { w: 6, h: 8 };
  if (kind === "table") return { w: width === 3 ? 6 : 12, h: 8 };
  return { w: 12, h: 3 };
}

const bound = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

/** Keeps a rectangle inside the grid: w in [MIN_W, 12], h in [MIN_H, MAX_H], x + w <= 12. */
export function clampRect(rect: Rect): Rect {
  const w = bound(Math.round(rect.w), MIN_W, COLS);
  const h = bound(Math.round(rect.h), MIN_H, MAX_H);
  return { x: bound(Math.round(rect.x), 0, COLS - w), y: bound(Math.round(rect.y), 0, MAX_Y), w, h };
}

export function collides(a: Rect, b: Rect): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

/** Cards that have a layout keep it; the others flow left to right below the lowest placed card, wrapping at 12 columns. */
export function autoPlace(items: Placeable[]): Placed[] {
  const bottom = items.reduce((low, item) => item.layout ? Math.max(low, item.layout.y + item.layout.h) : low, 0);
  let cursorX = 0;
  let rowY = bottom;
  let rowHeight = 0;
  return items.map((item) => {
    if (item.layout) return { id: item.id, ...clampRect(item.layout) };
    const size = defaultSize(item.kind, item.width);
    if (cursorX + size.w > COLS) { rowY += rowHeight; cursorX = 0; rowHeight = 0; }
    const placed = { id: item.id, x: cursorX, y: Math.min(rowY, MAX_Y), w: size.w, h: size.h };
    cursorX += size.w;
    rowHeight = Math.max(rowHeight, size.h);
    return placed;
  });
}

/** Every card overlapped by the moved one (or by a card pushed before it) is moved down just below its blocker. */
export function resolveCollisions(items: Placed[], movedId: string): Placed[] {
  const moved = items.find((item) => item.id === movedId);
  if (!moved) return items;
  const settled: Placed[] = [moved];
  const rest = items.filter((item) => item.id !== movedId).sort((a, b) => a.y - b.y || a.x - b.x);
  for (const item of rest) {
    let y = item.y;
    for (let hit = settled.find((other) => collides({ ...item, y }, other)); hit; hit = settled.find((other) => collides({ ...item, y }, other))) y = hit.y + hit.h;
    settled.push({ ...item, y });
  }
  return items.map((item) => settled.find((other) => other.id === item.id)!);
}

/** Vertical compaction: every card floats up until the top of the board or another card stops it. */
export function compact(items: Placed[], priorityId = ""): Placed[] {
  const order = [...items].sort((a, b) => a.y - b.y || Number(b.id === priorityId) - Number(a.id === priorityId) || a.x - b.x);
  const settled: Placed[] = [];
  for (const item of order) {
    let y = item.y;
    while (y > 0 && !settled.some((other) => collides({ ...item, y: y - 1 }, other))) y -= 1;
    settled.push({ ...item, y });
  }
  return items.map((item) => settled.find((other) => other.id === item.id)!);
}

/** The board after `id` is dropped on `rect`: clamp, push the overlapped cards down, then compact. */
export function layoutAfter(items: Placed[], id: string, rect: Rect): Placed[] {
  const next = items.map((item) => item.id === id ? { id, ...clampRect(rect) } : item);
  return compact(resolveCollisions(next, id), id);
}

export function widthFor(kind: PageKind, w: number): 2 | 3 | 6 {
  if (w <= 3) return kind === "kpi" ? 2 : 3;
  return w <= 6 ? 3 : 6;
}

export function boardRows(items: Rect[]): number {
  return items.reduce((low, item) => Math.max(low, item.y + item.h), 0);
}
