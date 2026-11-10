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
  });
  it("uses temporal fields for a line", () => {
    const timeColumns: Column[] = [{ name: "month", kind: "time", duckdb_type: "DATE" }, columns[1]];
    const spec = buildSpec({ chartKind: "line", x: "month", y: "total", ordered: true }, timeColumns, [["2025-01-01", 2]])!;
    expect(spec.encoding.x?.type).toBe("temporal");
  });
  it("returns null for table and KPI", () => {
    expect(buildSpec({ chartKind: "table", ordered: false }, columns, [])).toBeNull();
    expect(buildSpec({ chartKind: "kpi", y: "total", ordered: false }, columns, [["a", 2]])).toBeNull();
  });
});
