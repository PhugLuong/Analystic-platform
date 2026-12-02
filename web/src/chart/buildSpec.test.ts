import { compile } from "vega-lite";
import { describe, expect, it } from "vitest";

import type { Column } from "../api/types";
import { buildSpec, compactSpec, limitCategories, lumpColor } from "./buildSpec";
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

describe("buildSpec size (T60a)", () => {
  const size = { width: 480, height: 300 };
  it("uses the fixed numeric width and height with fit autosize", () => {
    const spec = buildSpec(enc("barV", { x: "category", y: "value" }), columns, rows, { width: 528, height: 330 })!;
    expect(spec.width).toBe(528);
    expect(spec.height).toBe(330);
    expect(spec.autosize).toEqual({ type: "fit", contains: "padding" });
  });
  it("keeps the container width without a size", () => {
    const spec = buildSpec(enc("barV", { x: "category", y: "value" }), columns, rows)!;
    expect(spec.width).toBe("container");
    expect(spec.height).toBe(300);
  });
  it("stretches horizontal bars with the row count and the zoom", () => {
    const many = Array.from({ length: 40 }, (_, index) => [`C${index}`, "G", index, 1, "2025-01-01"]);
    const encoding = enc("barH", { x: "value", y: "category" });
    expect(buildSpec(encoding, columns, many, size)!.height).toBe(40 * 22);
    expect(buildSpec(encoding, columns, many, { width: 960, height: 600 })!.height).toBe(40 * 22 * 2);
    expect(buildSpec(encoding, columns, rows, size)!.height).toBe(300);
  });
});

describe("buildSpec", () => {
  it("compacts a chart without changing its data or encoding", () => {
    const spec = buildSpec(enc("barV", { x: "category", y: "value" }), columns, rows)!;
    const compact = compactSpec(spec);

    expect(compact.height).toBe(140);
    expect(compact.config).toEqual({ axis: { title: null }, legend: { disable: true } });
    expect(compact.data).toBe(spec.data);
    expect(compact.encoding).toBe(spec.encoding);
  });

  it.each(cases)("builds and compiles %s", (kind, fields) => {
    const spec = buildSpec(enc(kind, fields), columns, rows);
    expect(spec).not.toBeNull();
    expect(() => compile(spec! as unknown as Parameters<typeof compile>[0])).not.toThrow();
  });

  it("sets the distinguishing Vega-Lite properties", () => {
    expect(buildSpec(enc("stackedBar", { x: "category", y: "value", color: "group" }), columns, rows)?.encoding.y).toMatchObject({ stack: "zero" });
    const spec = buildSpec(enc("barV", { x: "category", y: "value" }), columns, rows)!;
    expect(spec).toMatchObject({ width: "container", autosize: { type: "fit", contains: "padding" } });
    expect(JSON.stringify(spec)).not.toMatch(/FontSize/);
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

  it("lumps categorical colors to seven plus Khác and preserves totals for each x", () => {
    const manyRows = Array.from({ length: 10 }, (_, index) => [
      index % 2 === 0 ? "A" : "B",
      `G${index}`,
      index + 1,
      0,
      "2025-01-01",
    ]);
    const encoding = enc("stackedBar", { x: "category", y: "value", color: "group" });
    const lumped = lumpColor(manyRows, columns, encoding);

    expect(new Set(lumped.map((row) => row[1]))).toEqual(new Set(["G3", "G4", "G5", "G6", "G7", "G8", "G9", "Khác"]));
    for (const category of ["A", "B"]) {
      const total = (source: unknown[][]) => source.filter((row) => row[0] === category).reduce((sum, row) => sum + Number(row[2]), 0);
      expect(total(lumped)).toBe(total(manyRows));
      expect(lumped.filter((row) => row[0] === category && row[1] === "Khác")).toHaveLength(1); // merged, not only relabeled
    }
  });

  it("only relabels colors for mean aggregation", () => {
    const manyRows = Array.from({ length: 10 }, (_, index) => ["A", `G${index}`, index + 1, 0, "2025-01-01"]);
    const encoding = enc("line", { x: "date", y: "value", color: "group" });
    encoding.channels.y!.aggregate = "mean";
    const lumped = lumpColor(manyRows, columns, encoding);

    expect(lumped).toHaveLength(manyRows.length);
    expect(new Set(lumped.map((row) => row[1])).size).toBe(8);
  });

  it("returns the original rows for at most eight colors and ignores barV", () => {
    const eightRows = Array.from({ length: 8 }, (_, index) => ["A", `G${index}`, index + 1, 0, "2025-01-01"]);
    expect(lumpColor(eightRows, columns, enc("area", { x: "date", y: "value", color: "group" }))).toBe(eightRows);

    const tenRows = Array.from({ length: 10 }, (_, index) => ["A", `G${index}`, index + 1, 0, "2025-01-01"]);
    expect(lumpColor(tenRows, columns, enc("barV", { x: "category", y: "value", color: "group" }))).toBe(tenRows);
  });

  it.each(["stackedBar", "line"] as const)("builds %s with no more than eight color values", (kind) => {
    const manyRows = Array.from({ length: 10 }, (_, index) => ["A", `G${index}`, index + 1, 0, "2025-01-01"]);
    const x = kind === "line" ? "date" : "category";
    const spec = buildSpec(enc(kind, { x, y: "value", color: "group" }), columns, manyRows)!;
    expect(new Set(spec.data.values.map((value) => value.group)).size).toBe(8);
  });

  it("returns null for table and KPI", () => {
    expect(buildSpec(enc("table", {}), columns, rows)).toBeNull();
    expect(buildSpec(enc("kpi", { y: "value" }), columns, rows)).toBeNull();
  });
});

describe("axis titles (T67)", () => {
  it("shows the Vietnamese label and the money unit, else the column name", () => {
    const labelled: Column[] = [
      { name: "category", kind: "str", duckdb_type: "VARCHAR", label_vi: "Danh mục" },
      { name: "amount", kind: "num", duckdb_type: "DOUBLE", label_vi: "Doanh thu", unit: "BRL" },
      { name: "value", kind: "num", duckdb_type: "BIGINT" },
    ];
    const spec = buildSpec(enc("barV", { x: "category", y: "amount" }), labelled, rows)! as { encoding: Record<string, { title?: string }> };
    expect(spec.encoding.x.title).toBe("Danh mục");
    expect(spec.encoding.y.title).toBe("Doanh thu (BRL)");
    const plain = buildSpec(enc("barV", { x: "category", y: "value" }), labelled, rows)! as { encoding: Record<string, { title?: string }> };
    expect(plain.encoding.y.title).toBe("value");
  });
});
