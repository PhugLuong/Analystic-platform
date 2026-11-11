import { describe, expect, it } from "vitest";

import type { Column } from "../api/types";
import { defaultEncoding } from "./defaultEncoding";

const col = (name: string, kind: Column["kind"], computed = false): Column => ({ name, kind, computed, duckdb_type: "" });

describe("defaultEncoding", () => {
  it("uses KPI for one numeric cell", () => expect(defaultEncoding([col("n", "num")], [[3]], false).chartKind).toBe("kpi"));
  it("uses table for empty rows or no numeric column", () => {
    expect(defaultEncoding([col("n", "num")], [], false).chartKind).toBe("table");
    expect(defaultEncoding([col("name", "str")], [["a"]], false).chartKind).toBe("table");
  });
  it("uses line for time series, except at two rows", () => {
    const columns = [col("month", "time"), col("total", "num")];
    expect(defaultEncoding(columns, [["1", 1], ["2", 2]], true).chartKind).toBe("barV");
    expect(defaultEncoding(columns, [["1", 1], ["2", 2], ["3", 3]], true).chartKind).toBe("line");
  });
  it("honors 6/7 row and 12/13 character boundaries", () => {
    const columns = [col("label", "str"), col("n", "num")];
    expect(defaultEncoding(columns, Array.from({ length: 6 }, (_, i) => [`label${i}`, i]), false).chartKind).toBe("barV");
    expect(defaultEncoding(columns, Array.from({ length: 7 }, (_, i) => [`label${i}`, i]), false).chartKind).toBe("barH");
    expect(defaultEncoding(columns, [["123456789012", 1]], false).chartKind).toBe("barV");
    expect(defaultEncoding(columns, [["1234567890123", 1]], false).chartKind).toBe("barH");
  });
  it("uses a second string as color at 8 values, but table at 9", () => {
    const columns = [col("name", "str"), col("group", "str"), col("n", "num")];
    expect(defaultEncoding(columns, Array.from({ length: 8 }, (_, i) => [`n${i}`, `g${i}`, i]), false).channels.color?.field).toBe("group");
    expect(defaultEncoding(columns, Array.from({ length: 9 }, (_, i) => [`n${i}`, `g${i}`, i]), false).chartKind).toBe("table");
  });
  it("prefers a computed number and preserves ordered state", () => {
    const result = defaultEncoding([col("name", "str"), col("raw", "num"), col("sum", "num", true)], [["a", 1, 9]], true);
    expect(result.channels.y?.field).toBe("sum");
    expect(result.ordered).toBe(true);
  });
});
