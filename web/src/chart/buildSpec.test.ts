import { describe, expect, it } from "vitest";

import type { Column } from "../api/types";
import { buildSpec } from "./buildSpec";

const columns: Column[] = [
  { name: "name", kind: "str", duckdb_type: "VARCHAR" },
  { name: "total", kind: "num", duckdb_type: "BIGINT", computed: true },
];

describe("buildSpec", () => {
  it("builds a horizontal bar with the right channels, sort and tooltips", () => {
    const spec = buildSpec({ chartKind: "barH", x: "total", y: "name", ordered: false }, columns, [["a", 2]])!;
    expect(spec.encoding.x?.field).toBe("total");
    expect(spec.encoding.y).toMatchObject({ field: "name", sort: "-x" });
    expect(spec.encoding.tooltip).toHaveLength(2);
    expect(spec.width).toBe("container");
    expect(spec.autosize).toEqual({ type: "fit", contains: "padding" });
  });
  it("uses a monthly temporal axis only when every value is the first day of a month", () => {
    const timeColumns: Column[] = [{ name: "month", kind: "time", duckdb_type: "DATE" }, columns[1]];
    const monthly = buildSpec({ chartKind: "line", x: "month", y: "total", ordered: true }, timeColumns, [["2025-01-01", 2], ["2025-02-01T00:00:00", 3]])!;
    const daily = buildSpec({ chartKind: "line", x: "month", y: "total", ordered: true }, timeColumns, [["2025-01-02", 2]])!;
    expect(monthly.encoding.x).toMatchObject({ type: "temporal", timeUnit: "yearmonth", format: "%m/%Y" });
    expect(daily.encoding.x).not.toHaveProperty("timeUnit");
    expect(daily.encoding.x).not.toHaveProperty("format");
  });
  it("formats integer columns without decimals and other numbers with two decimals", () => {
    const integerSpec = buildSpec({ chartKind: "barH", x: "total", y: "name", ordered: false }, columns, [["a", 2]])!;
    const unsignedColumns: Column[] = [columns[0], { ...columns[1], duckdb_type: "INTEGER UNSIGNED" }];
    const unsignedSpec = buildSpec({ chartKind: "barH", x: "total", y: "name", ordered: false }, unsignedColumns, [["a", 2]])!;
    const doubleColumns: Column[] = [columns[0], { ...columns[1], duckdb_type: "DOUBLE" }];
    const doubleSpec = buildSpec({ chartKind: "barH", x: "total", y: "name", ordered: false }, doubleColumns, [["a", 2.5]])!;
    expect(integerSpec.encoding.x?.format).toBe(",d");
    expect(unsignedSpec.encoding.x?.format).toBe(",d");
    expect(doubleSpec.encoding.x?.format).toBe(",.2f");
  });
  it("returns null for table and KPI", () => {
    expect(buildSpec({ chartKind: "table", ordered: false }, columns, [])).toBeNull();
    expect(buildSpec({ chartKind: "kpi", y: "total", ordered: false }, columns, [["a", 2]])).toBeNull();
  });
});
