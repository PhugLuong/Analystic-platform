import { compile } from "vega-lite";
import { describe, expect, it } from "vitest";

import type { Column } from "../api/types";
import { buildSpec, limitCategories } from "./buildSpec";
import type { ChartEncoding, ChartKind, Channel } from "./chartTypes";

const columns: Column[] = [
  { name: "category", kind: "str", duckdb_type: "VARCHAR" },
  { name: "group", kind: "str", duckdb_type: "VARCHAR" },
  { name: "value", kind: "num", duckdb_type: "BIGINT", computed: true },
  { name: "amount", kind: "num", duckdb_type: "DOUBLE" },
  { name: "date", kind: "time", duckdb_type: "DATE" },
];
const rows = [["A", "G1", 10, 2, "2025-01-01"], ["B", "G2", 6, 3, "2025-02-01"]];
const enc = (chartKind: ChartKind, fields: Partial<Record<Channel, string>>): ChartEncoding => ({
  chartKind,
  channels: Object.fromEntries(Object.entries(fields).map(([channel, field]) => [channel, { field, aggregate: "none" }])) as ChartEncoding["channels"],
  ordered: false,
});

const cases: Array<[ChartKind, Partial<Record<Channel, string>>]> = [
  ["barV", { x: "category", y: "value" }],
  ["barH", { x: "value", y: "category" }],
  ["stackedBar", { x: "category", y: "value", color: "group" }],
  ["groupedBar", { x: "category", y: "value", color: "group" }],
  ["line", { x: "date", y: "value", color: "group" }],
  ["area", { x: "date", y: "value", color: "group" }],
  ["scatter", { x: "value", y: "amount", color: "group", size: "amount" }],
  ["pie", { y: "value", color: "category" }],
  ["heatmap", { x: "category", y: "group", color: "value" }],
  ["histogram", { x: "value" }],
  ["boxplot", { x: "category", y: "value" }],
];

describe("buildSpec", () => {
  it.each(cases)("builds and compiles %s", (kind, fields) => {
    const spec = buildSpec(enc(kind, fields), columns, rows);
    expect(spec).not.toBeNull();
    expect(() => compile(spec! as unknown as Parameters<typeof compile>[0])).not.toThrow();
  });

  it("sets the distinguishing Vega-Lite properties", () => {
    expect(buildSpec(enc("stackedBar", { x: "category", y: "value", color: "group" }), columns, rows)?.encoding.y).toMatchObject({ stack: "zero" });
    expect(buildSpec(enc("groupedBar", { x: "category", y: "value", color: "group" }), columns, rows)?.encoding.xOffset).toMatchObject({ field: "group" });
    expect(buildSpec(enc("histogram", { x: "value" }), columns, rows)?.encoding.x).toMatchObject({ bin: { maxbins: 20 } });
    expect(buildSpec(enc("histogram", { x: "value" }), columns, rows)?.encoding.y).toMatchObject({ aggregate: "count" });
    expect(buildSpec(enc("heatmap", { x: "category", y: "group", color: "value" }), columns, rows)?.mark).toMatchObject({ type: "rect" });
    expect(buildSpec(enc("boxplot", { x: "category", y: "value" }), columns, rows)?.mark).toMatchObject({ type: "boxplot" });
  });

  it("preserves monthly axes and numeric formats", () => {
    const spec = buildSpec(enc("line", { x: "date", y: "value" }), columns, rows)!;
    expect(spec.encoding.x).toMatchObject({ type: "temporal", timeUnit: "yearmonth", format: "%m/%Y" });
    expect(spec.encoding.y).toMatchObject({ format: ",d" });
  });

  it("applies configured aggregates", () => {
    const encoding = enc("barV", { x: "category", y: "value" });
    encoding.channels.y!.aggregate = "sum";
    expect(buildSpec(encoding, columns, rows)?.encoding.y).toMatchObject({ aggregate: "sum" });
  });

  it("limits pie categories to seven plus Khác without changing the total", () => {
    const manyRows = Array.from({ length: 10 }, (_, index) => [`C${index}`, "G", index + 1, 0, "2025-01-01"]);
    const limited = limitCategories(manyRows, columns, "category", "value");
    expect(limited).toHaveLength(8);
    expect(limited.some((row) => row[0] === "Khác")).toBe(true);
    expect(limited.reduce((sum, row) => sum + Number(row[2]), 0)).toBe(55);
  });

  it("returns null for table and KPI", () => {
    expect(buildSpec(enc("table", {}), columns, rows)).toBeNull();
    expect(buildSpec(enc("kpi", { y: "value" }), columns, rows)).toBeNull();
  });
});
