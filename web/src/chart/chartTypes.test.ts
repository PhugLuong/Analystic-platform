import { describe, expect, it } from "vitest";

import type { Column, ColumnKind } from "../api/types";
import { accepts, canBuild, CHART_TYPES, switchKind, type ChartEncoding, type ChartKind } from "./chartTypes";

const column = (name: string, kind: ColumnKind): Column => ({ name, kind, duckdb_type: "" });
const columns = [column("category", "str"), column("group", "str"), column("value", "num"), column("amount", "num"), column("date", "time"), column("flag", "bool")];

describe("chart type catalog", () => {
  it.each(Object.keys(CHART_TYPES) as ChartKind[])("canBuild reports both valid and invalid inputs for %s", (kind) => {
    expect(canBuild(kind, columns)).toEqual({ ok: true });
    if (kind === "table") return;
    const result = canBuild(kind, []);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.reason).toMatch(/^Cần /);
  });

  it("accepts only column kinds configured for a channel", () => {
    expect(accepts("scatter", "x", column("value", "num"))).toBe(true);
    expect(accepts("scatter", "x", column("category", "str"))).toBe(false);
    expect(accepts("barV", "color", column("flag", "bool"))).toBe(true);
    expect(accepts("histogram", "y", column("value", "num"))).toBe(false);
  });

  it("switchKind retains valid channels, fills missing required channels, and removes unsupported ones", () => {
    const encoding: ChartEncoding = {
      chartKind: "scatter",
      channels: {
        x: { field: "value", aggregate: "none" },
        y: { field: "amount", aggregate: "mean" },
        size: { field: "amount", aggregate: "none" },
      },
      ordered: true,
    };
    expect(switchKind(encoding, "barV", columns)).toEqual({
      chartKind: "barV",
      channels: {
        y: { field: "amount", aggregate: "mean" },
        x: { field: "category", aggregate: "none" },
      },
      ordered: true,
    });
  });
});
