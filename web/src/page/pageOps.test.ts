import { describe, expect, it, vi } from "vitest";

import type { PageView, ResultRecord } from "../api/types";
import type { ChartEncoding } from "../chart/defaultEncoding";
import { cardFor, move, toInput } from "./pageOps";

const record = (overrides: Partial<ResultRecord> = {}): ResultRecord => ({
  id: "kq_1", parent_id: null, question: "Kết quả", model_id: "fake", created_at: "", status: "ok",
  tables_used: [], columns: [{ name: "Giá trị", duckdb_type: "BIGINT", kind: "num" }], rows: [[42]],
  row_count: 1, truncated: false, ordered: false, sql: "SELECT 42", attempts: [], error: null,
  plan: null, warnings: [], timings_ms: {}, usage: {}, ...overrides,
});
const encoding = (chartKind: ChartEncoding["chartKind"], channels: ChartEncoding["channels"] = {}): ChartEncoding => ({ chartKind, channels, ordered: false });

describe("pageOps", () => {
  it.each([
    ["kpi", encoding("kpi", { y: { field: "Giá trị", aggregate: "none" } }), "kpi", 2],
    ["chart", encoding("barV", { x: { field: "Nhóm", aggregate: "none" }, y: { field: "Giá trị", aggregate: "none" } }), "chart", 3],
    ["table", encoding("table"), "table", 3],
  ] as const)("creates a valid %s card", (_label, value, kind, width) => {
    const source = kind === "chart" ? record({ columns: [
      { name: "Nhóm", duckdb_type: "VARCHAR", kind: "str" },
      { name: "Giá trị", duckdb_type: "BIGINT", kind: "num" },
    ], rows: [["A", 2]] }) : record();
    const card = cardFor("phiên / đặc biệt", source, value);
    expect(card).toMatchObject({ kind, width, session_id: "phiên / đặc biệt", result_id: "kq_1", encoding: value });
    expect(card.id).toMatch(/^[A-Za-z0-9_-]{1,40}$/);
  });

  it("does not move beyond either boundary", () => {
    const items = [
      { id: "a", kind: "note" as const, width: 6 as const, text: "A", missing: false, result: null },
      { id: "b", kind: "note" as const, width: 6 as const, text: "B", missing: false, result: null },
    ];
    expect(move(items, "a", -1)).toBe(items);
    expect(move(items, "b", 1)).toBe(items);
  });

  it("strips resolved fields when creating PUT input", () => {
    const page: PageView = { title: "Trang", subtitle: "Mô tả", updated_at: null, items: [{
      id: "kq_1-sid", kind: "kpi", width: 2, session_id: "sid", result_id: "kq_1",
      encoding: encoding("kpi"), missing: false, result: record(),
    }] };
    expect(toInput(page)).toEqual({ title: "Trang", subtitle: "Mô tả", items: [{
      id: "kq_1-sid", kind: "kpi", width: 2, session_id: "sid", result_id: "kq_1", encoding: encoding("kpi"),
    }] });
    expect(vi.isMockFunction(toInput)).toBe(false);
  });
});
