import { describe, expect, it } from "vitest";

import type { Column } from "../api/types";
import type { ChartKind } from "./chartTypes";
import { ROW_COUNT, isIdColumn, pickDefaults } from "./manualDefaults";

const col = (name: string, kind: Column["kind"]): Column => ({ name, kind, duckdb_type: kind === "num" ? "DOUBLE" : kind === "time" ? "TIMESTAMP" : "VARCHAR" });
const orders = [col("order_id", "str"), col("customer_id", "str"), col("order_status", "str"), col("order_purchase_timestamp", "time"), col("order_delivered_customer_date", "time")];
const ordersRows = [
  ["o1", "c1", "delivered", "2024-01-01", "2024-01-05"],
  ["o2", "c2", "delivered", "2024-02-01", "2024-02-05"],
  ["o3", "c3", "shipped", "2024-03-01", null],
  ["o4", "c4", "canceled", "2024-03-02", null],
];
const items = [col("order_id", "str"), col("order_item_id", "num"), col("product_id", "str"), col("seller_id", "str"), col("shipping_limit_date", "time"), col("price", "num"), col("freight_value", "num")];
const itemRows = [["o1", 1, "p1", "s1", "2024-01-01", 10, 1], ["o1", 2, "p2", "s1", "2024-01-02", 20, 2], ["o2", 1, "p1", "s2", "2024-02-01", 30, 3]];

describe("isIdColumn (T50d)", () => {
  it("recognises id, *_id and ma_*", () => {
    expect(["id", "ID", "order_id", "ma_don", "Ma_KH"].every(isIdColumn)).toBe(true);
    expect(["identity", "paid", "order_status", "mau_sac", "price"].some(isIdColumn)).toBe(false);
  });
});

describe("pickDefaults (T50d)", () => {
  it("bar on orders: x is the status, y counts rows, never an id", () => {
    const { encoding } = pickDefaults("barV", orders, ordersRows);
    expect(encoding.channels.x).toEqual({ field: "order_status", aggregate: "none" });
    expect(encoding.channels.y).toEqual({ field: ROW_COUNT, aggregate: "count" });
  });

  it("line on orders: x is the first time column cut by month", () => {
    const { encoding, timeUnits } = pickDefaults("line", orders, ordersRows);
    expect(encoding.channels.x).toEqual({ field: "order_purchase_timestamp", aggregate: "none" });
    expect(timeUnits.x).toBe("month");
    expect(encoding.channels.y).toEqual({ field: ROW_COUNT, aggregate: "count" });
  });

  it("bar on order_items: y is price summed, not order_item_id", () => {
    const { encoding, timeUnits } = pickDefaults("barV", items, itemRows);
    expect(encoding.channels.y).toEqual({ field: "price", aggregate: "sum" });
    expect(encoding.channels.x?.field).toBe("shipping_limit_date");
    expect(timeUnits.x).toBe("month");
  });

  it("a category picks the fewest distinct values (at least two), ties go to the earlier column", () => {
    const columns = [col("a", "str"), col("b", "str"), col("c", "str"), col("n", "num")];
    const rows = [["x", "p", "k", 1], ["y", "p", "k", 2], ["z", "q", "k", 3], ["w", "q", "k", 4]];
    expect(pickDefaults("barV", columns, rows).encoding.channels.x?.field).toBe("b");
    const tied = [col("a", "str"), col("b", "str"), col("n", "num")];
    expect(pickDefaults("barV", tied, [["x", "p", 1], ["y", "q", 2]]).encoding.channels.x?.field).toBe("a");
  });

  it("uses an id column only when nothing else fits", () => {
    const only = [col("order_id", "str"), col("price", "num")];
    expect(pickDefaults("barV", only, [["o1", 1], ["o2", 2]]).encoding.channels.x?.field).toBe("order_id");
    const numeric = [col("order_item_id", "num")];
    expect(pickDefaults("histogram", numeric, [[1], [2]]).encoding.channels.x).toEqual({ field: "order_item_id", aggregate: "none" });
    expect(pickDefaults("histogram", items, itemRows).encoding.channels.x).toEqual({ field: "price", aggregate: "none" });
  });

  it("raw kinds take the first plain number columns", () => {
    const { encoding } = pickDefaults("scatter", items, itemRows);
    expect(encoding.channels.x).toEqual({ field: "price", aggregate: "none" });
    expect(encoding.channels.y).toEqual({ field: "freight_value", aggregate: "none" });
    for (const kind of ["regression", "density", "boxplot", "strip"] as ChartKind[]) {
      expect(Object.values(pickDefaults(kind, items, itemRows).encoding.channels).every((value) => value.aggregate === "none" && value.field !== ROW_COUNT)).toBe(true);
    }
  });

  it("the table kind is left empty, and no field is reused", () => {
    expect(pickDefaults("table", orders, ordersRows).encoding.channels).toEqual({});
    const { encoding } = pickDefaults("heatmap", [col("a", "str"), col("b", "str"), col("n", "num")], [["x", "p", 1], ["y", "q", 2]]);
    expect(new Set(Object.values(encoding.channels).map((value) => value.field)).size).toBe(3);
  });
});
