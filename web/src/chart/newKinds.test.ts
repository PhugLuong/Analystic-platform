import { compile } from "vega-lite";
import { describe, expect, it } from "vitest";

import type { Column } from "../api/types";
import { buildSpec, type VegaLiteSpec } from "./buildSpec";
import { canBuild, CHART_GROUPS, CHART_TYPES, defaultAggregate, switchKind, type Channel, type ChartEncoding, type ChartKind } from "./chartTypes";

const columns: Column[] = [
  { name: "category", kind: "str", duckdb_type: "VARCHAR" },
  { name: "group", kind: "str", duckdb_type: "VARCHAR" },
  { name: "value", kind: "num", duckdb_type: "BIGINT" },
  { name: "amount", kind: "num", duckdb_type: "DOUBLE" },
  { name: "date", kind: "time", duckdb_type: "DATE" },
];
const rows = [["A", "G1", 10, 2, "2025-01-01"], ["B", "G2", 6, 3, "2025-02-01"], ["A", "G1", 8, 5, "2025-03-01"]];
const enc = (chartKind: ChartKind, fields: Partial<Record<Channel, string>>): ChartEncoding => ({
  chartKind,
  channels: Object.fromEntries(Object.entries(fields).map(([channel, field]) => [channel, { field, aggregate: "none" }])) as ChartEncoding["channels"],
  ordered: false,
});
const compiles = (spec: VegaLiteSpec | null) => {
  expect(spec).not.toBeNull();
  expect(() => compile(spec! as unknown as Parameters<typeof compile>[0])).not.toThrow();
  return spec!;
};

describe("T50b chart kinds", () => {
  it("lollipop draws a rule from zero plus a point", () => {
    const spec = compiles(buildSpec(enc("lollipop", { x: "category", y: "value" }), columns, rows));
    expect(spec.layer?.map((layer) => layer.mark.type)).toEqual(["rule", "point"]);
    expect(spec.layer?.[0].encoding?.y2).toEqual({ datum: 0 });
  });

  it("strip jitters points per group, with or without x", () => {
    const grouped = compiles(buildSpec(enc("strip", { x: "category", y: "value", color: "group" }), columns, rows));
    expect(grouped.mark).toMatchObject({ type: "point" });
    expect(grouped.transform).toEqual([{ calculate: "random() - 0.5", as: "_jitter" }]);
    expect(grouped.encoding.xOffset).toMatchObject({ field: "_jitter" });
    const alone = compiles(buildSpec(enc("strip", { y: "value" }), columns, rows));
    expect(alone.transform).toHaveLength(2);
  });

  it("regression layers points and a linear regression line, grouped by colour", () => {
    const spec = compiles(buildSpec(enc("regression", { x: "value", y: "amount", color: "group" }), columns, rows));
    expect(spec.layer?.map((layer) => layer.mark.type)).toEqual(["point", "line"]);
    expect(spec.layer?.[1].transform).toEqual([{ regression: "amount", on: "value", groupby: ["group"] }]);
    const plain = compiles(buildSpec(enc("regression", { x: "value", y: "amount" }), columns, rows));
    expect(plain.layer?.[1].transform).toEqual([{ regression: "amount", on: "value" }]);
  });

  it("density uses the density transform and an area mark", () => {
    const spec = compiles(buildSpec(enc("density", { x: "value" }), columns, rows));
    expect(spec.mark).toMatchObject({ type: "area" });
    expect(spec.transform).toEqual([{ density: "value", as: ["value", "density"] }]);
    const grouped = compiles(buildSpec(enc("density", { x: "value", color: "group" }), columns, rows));
    expect(grouped.transform).toEqual([{ density: "value", groupby: ["group"], as: ["value", "density"] }]);
  });

  it.each<[ChartKind, Partial<Record<Channel, string>>]>([
    ["lollipop", { x: "category" }], ["lollipop", { y: "value" }], ["strip", { x: "category" }],
    ["regression", { x: "value" }], ["regression", { y: "amount" }], ["density", { y: "value" }],
  ])("returns null without the required channels: %s %j", (kind, fields) => {
    expect(buildSpec(enc(kind, fields), columns, rows)).toBeNull();
  });

  it.each<[ChartKind, string]>([
    ["lollipop", "Cần 1 cột phân loại và 1 cột số"], ["strip", "Cần ít nhất 1 cột số"],
    ["regression", "Cần ít nhất 2 cột số"], ["density", "Cần ít nhất 1 cột số"],
  ])("canBuild explains %s", (kind, reason) => {
    expect(canBuild(kind, [columns[0]])).toEqual({ ok: false, reason });
    expect(canBuild(kind, columns)).toEqual({ ok: true });
  });

  it("regression needs two numeric columns", () => {
    expect(canBuild("regression", [columns[0], columns[2]]).ok).toBe(false);
    expect(canBuild("regression", [columns[2], columns[3]]).ok).toBe(true);
  });

  it("raw kinds default to no aggregate even with duplicate groups", () => {
    const dup = [["A", "G1", 1, 1, "2025-01-01"], ["A", "G1", 2, 2, "2025-01-02"]];
    for (const kind of ["strip", "regression", "density"] as const) {
      const channels = { color: { field: "group", aggregate: "none" as const } };
      expect(defaultAggregate(kind, channels, "y", columns[2], columns, dup)).toBe("none");
    }
    expect(defaultAggregate("barV", { x: { field: "category", aggregate: "none" } }, "y", columns[2], columns, dup)).toBe("sum");
  });

  it("switchKind moves into and out of the new kinds", () => {
    const scatter: ChartEncoding = { chartKind: "scatter", channels: { x: { field: "value", aggregate: "none" }, y: { field: "amount", aggregate: "none" } }, ordered: false };
    const regression = switchKind(scatter, "regression", columns, rows);
    expect(regression.channels).toEqual(scatter.channels);
    const lollipop = switchKind(regression, "lollipop", columns, rows);
    expect(lollipop.chartKind).toBe("lollipop");
    expect(lollipop.channels.x?.field).toBe("category");
    expect(switchKind(lollipop, "density", columns, rows).channels.x?.field).toBe("value");
    expect(switchKind(lollipop, "strip", columns, rows).channels.y?.field).toBe("amount");
  });

  it("CHART_GROUPS lists every kind exactly once, in the specified order", () => {
    const all = CHART_GROUPS.flatMap((group) => group.kinds);
    expect([...all].sort()).toEqual(Object.keys(CHART_TYPES).sort());
    expect(new Set(all).size).toBe(all.length);
    expect(CHART_GROUPS.map((group) => group.label)).toEqual(["Điểm", "Cột", "Phân bố", "Đường và miền", "Hình tròn", "Bảng và chỉ số"]);
  });
});
