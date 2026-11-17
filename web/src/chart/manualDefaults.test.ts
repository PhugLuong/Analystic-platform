import { describe, expect, it } from "vitest";

import type { Column } from "../api/types";
import { ROW_COUNT_COLUMN, dropAggregate, keepCompatible } from "./manualDefaults";

const col = (name: string, kind: Column["kind"]): Column => ({ name, kind, duckdb_type: kind === "num" ? "DOUBLE" : kind === "time" ? "TIMESTAMP" : "VARCHAR" });
const columns = [col("customers.customer_state", "str"), col("order_items.price", "num"), col("orders.purchased", "time"), ROW_COUNT_COLUMN];

describe("dropAggregate (T51b)", () => {
  it("sums a number column, counts the row count, and keeps raw kinds, the table and non-numbers plain", () => {
    expect(dropAggregate("barV", columns[1], columns)).toBe("sum");
    expect(dropAggregate("barV", ROW_COUNT_COLUMN, columns.slice(0, 3))).toBe("count");
    expect(dropAggregate("scatter", columns[1], columns)).toBe("none");
    expect(dropAggregate("histogram", columns[1], columns)).toBe("none");
    expect(dropAggregate("table", columns[1], columns)).toBe("none");
    expect(dropAggregate("barV", columns[0], columns)).toBe("none");
  });
});

describe("keepCompatible (T51b)", () => {
  const bar = { chartKind: "barV" as const, ordered: false, channels: { x: { field: "customers.customer_state", aggregate: "none" as const }, y: { field: "order_items.price", aggregate: "sum" as const } } };

  it("keeps the fitting channels and fills nothing new", () => {
    expect(keepCompatible(bar, "pie", columns).channels).toEqual({ y: bar.channels.y });
    expect(keepCompatible({ ...bar, channels: {} }, "heatmap", columns).channels).toEqual({});
  });

  it("drops a kept number's aggregate on a raw kind", () => {
    const scatter = keepCompatible({ ...bar, channels: { y: bar.channels.y } }, "scatter", columns);
    expect(scatter.channels.y).toEqual({ field: "order_items.price", aggregate: "none" });
  });
});
