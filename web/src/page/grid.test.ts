import { describe, expect, it } from "vitest";

import { autoPlace, clampRect, collides, compact, layoutAfter, resolveCollisions, widthFor, type Placed } from "./grid";

const p = (id: string, x: number, y: number, w: number, h: number): Placed => ({ id, x, y, w, h });

describe("autoPlace", () => {
  it("flows cards left to right in order and wraps after 12 columns", () => {
    const placed = autoPlace([
      { id: "k1", kind: "kpi", width: 2 }, { id: "k2", kind: "kpi", width: 2 }, { id: "c", kind: "chart", width: 3 },
      { id: "t", kind: "table", width: 6 }, { id: "n", kind: "note", width: 6 },
    ]);
    expect(placed).toEqual([p("k1", 0, 0, 3, 3), p("k2", 3, 0, 3, 3), p("c", 6, 0, 6, 8), p("t", 0, 8, 12, 8), p("n", 0, 16, 12, 3)]);
  });

  it("makes a half-width table 6 columns wide", () => {
    expect(autoPlace([{ id: "t", kind: "table", width: 3 }])[0]).toMatchObject({ w: 6, h: 8 });
  });

  it("keeps existing layouts and puts new cards below the lowest one", () => {
    const placed = autoPlace([
      { id: "a", kind: "chart", width: 3, layout: { x: 2, y: 1, w: 4, h: 5 } }, { id: "b", kind: "kpi", width: 2 },
    ]);
    expect(placed).toEqual([p("a", 2, 1, 4, 5), p("b", 0, 6, 3, 3)]);
  });

  it("never goes past 12 columns, even for a broken stored layout", () => {
    const placed = autoPlace([{ id: "a", kind: "note", width: 6, layout: { x: 10, y: 0, w: 9, h: 1 } }]);
    expect(placed[0].x + placed[0].w).toBeLessThanOrEqual(12);
    expect(placed[0].w).toBe(9);
  });
});

describe("clampRect", () => {
  it.each([
    [{ x: 5, y: 0, w: 30, h: 2 }, 12],
    [{ x: -3, y: -1, w: 1, h: 0 }, 2],
  ])("keeps %j inside the grid", (rect, width) => {
    const out = clampRect(rect);
    expect(out.w).toBe(width);
    expect(out.x).toBeGreaterThanOrEqual(0);
    expect(out.x + out.w).toBeLessThanOrEqual(12);
    expect(out.h).toBeGreaterThanOrEqual(2);
    expect(out.y).toBeGreaterThanOrEqual(0);
  });
});

describe("resolveCollisions", () => {
  it("pushes overlapped cards below the moved one, cascading", () => {
    const out = resolveCollisions([p("m", 0, 0, 6, 4), p("a", 0, 2, 6, 3), p("b", 0, 5, 6, 3)], "m");
    expect(out.find((item) => item.id === "a")!.y).toBe(4);
    expect(out.find((item) => item.id === "b")!.y).toBe(7);
    expect(out.find((item) => item.id === "m")).toEqual(p("m", 0, 0, 6, 4));
  });

  it("leaves cards that do not overlap alone", () => {
    const items = [p("m", 0, 0, 3, 3), p("a", 3, 0, 3, 3)];
    expect(resolveCollisions(items, "m")).toEqual(items);
  });
});

describe("compact", () => {
  it("removes vertical gaps", () => {
    const out = compact([p("a", 0, 5, 6, 2), p("b", 6, 9, 6, 2), p("c", 0, 12, 6, 2)]);
    expect(out).toEqual([p("a", 0, 0, 6, 2), p("b", 6, 0, 6, 2), p("c", 0, 2, 6, 2)]);
  });

  it("stops under a card that is in the way", () => {
    expect(compact([p("a", 0, 0, 12, 3), p("b", 4, 10, 4, 2)]).find((item) => item.id === "b")!.y).toBe(3);
  });
});

describe("layoutAfter", () => {
  it("drops, resolves collisions, compacts, and stays inside 12 columns", () => {
    const out = layoutAfter([p("a", 0, 0, 6, 4), p("b", 6, 0, 6, 4), p("c", 0, 4, 12, 2)], "a", { x: 6, y: 0, w: 6, h: 4 });
    expect(out.find((item) => item.id === "a")).toEqual(p("a", 6, 0, 6, 4));
    expect(out.find((item) => item.id === "b")!.y).toBe(4);
    expect(out.find((item) => item.id === "c")!.y).toBe(8);
    for (const item of out) expect(item.x + item.w).toBeLessThanOrEqual(12);
    for (const first of out) for (const second of out) if (first !== second) expect(collides(first, second)).toBe(false);
  });

  it("compacts after the drop so a card dropped into empty space floats up", () => {
    const out = layoutAfter([p("a", 0, 0, 6, 4), p("b", 6, 0, 6, 4), p("c", 0, 4, 12, 2)], "a", { x: 0, y: 10, w: 6, h: 4 });
    expect(out).toEqual([p("a", 0, 6, 6, 4), p("b", 6, 0, 6, 4), p("c", 0, 4, 12, 2)]);
  });

  it("limits a resize to 2 columns minimum and 12 columns maximum", () => {
    const board = [p("a", 0, 0, 6, 4)];
    expect(layoutAfter(board, "a", { x: 0, y: 0, w: 40, h: 4 })[0].w).toBe(12);
    expect(layoutAfter(board, "a", { x: 0, y: 0, w: -5, h: -5 })[0]).toMatchObject({ w: 2, h: 2 });
  });
});

describe("widthFor", () => {
  it.each([
    ["kpi", 3, 2], ["kpi", 4, 3], ["chart", 3, 3], ["note", 2, 3], ["chart", 6, 3], ["table", 7, 6], ["kpi", 12, 6],
  ] as const)("%s with w=%i gets width %i", (kind, w, width) => expect(widthFor(kind, w)).toBe(width));
});
