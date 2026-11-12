import { describe, expect, it } from "vitest";

import type { ResultRecord } from "../api/types";
import { defaultEncoding } from "./defaultEncoding";
import { initialEncoding } from "./initialEncoding";

const record = (overrides: Partial<ResultRecord> = {}): ResultRecord => ({
  id: "kq_1", parent_id: null, question: "Revenue?", model_id: "fake", created_at: "", status: "ok",
  tables_used: ["orders"],
  columns: [
    { name: "month", duckdb_type: "DATE", kind: "time" },
    { name: "revenue", duckdb_type: "DOUBLE", kind: "num", computed: true },
  ],
  rows: [["2026-01-01", 10], ["2026-02-01", 20], ["2026-03-01", 30]], row_count: 3,
  truncated: false, ordered: true, sql: "SELECT", attempts: [], error: null, plan: null,
  warnings: [], timings_ms: {}, usage: {}, ...overrides,
});

describe("initialEncoding", () => {
  it("prefers a valid saved encoding over the server suggestion", () => {
    const encoding = { chartKind: "barV" as const, channels: { x: { field: "month", aggregate: "none" as const }, y: { field: "revenue", aggregate: "sum" as const } }, ordered: false };
    const chart_spec = { chartKind: "line" as const, channels: { x: { field: "month", aggregate: "none" as const }, y: { field: "revenue", aggregate: "none" as const } }, ordered: true, reason: "time series" };
    expect(initialEncoding(record({ encoding, chart_spec }))).toEqual(encoding);
  });

  it("uses a valid chart_spec without its reason", () => {
    const chart_spec = { chartKind: "line" as const, channels: { x: { field: "month", aggregate: "none" as const }, y: { field: "revenue", aggregate: "none" as const } }, ordered: true, reason: "time series" };
    expect(initialEncoding(record({ chart_spec }))).toEqual({ chartKind: "line", channels: chart_spec.channels, ordered: true });
  });

  it.each([
    {
      name: "missing English column",
      value: record({ chart_spec: { chartKind: "line", channels: { x: { field: "missing", aggregate: "none" }, y: { field: "revenue", aggregate: "none" } }, ordered: true } }),
    },
    {
      name: "wrong Vietnamese column kind",
      value: record({
        columns: [{ name: "Khu vực", duckdb_type: "VARCHAR", kind: "str" }, { name: "Tổng tiền", duckdb_type: "DOUBLE", kind: "num" }],
        rows: [["Bắc", 12], ["Nam", 18]], ordered: false,
        chart_spec: { chartKind: "scatter", channels: { x: { field: "Khu vực", aggregate: "none" }, y: { field: "Tổng tiền", aggregate: "none" } }, ordered: false },
      }),
    },
  ])("falls back to defaultEncoding for $name", ({ value }) => {
    expect(initialEncoding(value)).toEqual(defaultEncoding(value.columns, value.rows ?? [], value.ordered));
  });

  it("ignores a saved encoding with an unknown aggregate (review T17e)", () => {
    const value = record({
      encoding: { chartKind: "line", channels: { x: { field: "month", aggregate: "none" }, y: { field: "revenue", aggregate: "median" as never } }, ordered: true },
    });
    expect(initialEncoding(value)).toEqual(defaultEncoding(value.columns, value.rows ?? [], value.ordered));
  });

  it("supports legacy records without insight and encoding fields", () => {
    const legacy = record();
    expect(initialEncoding(legacy)).toEqual(defaultEncoding(legacy.columns, legacy.rows ?? [], legacy.ordered));
  });
});
