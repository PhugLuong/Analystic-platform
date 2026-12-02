import { describe, expect, it } from "vitest";
import type { Column } from "../api/types";
import { chartTitle, columnTitle } from "./title";

describe("chartTitle", () => {
  it("drops the question mark", () => {
    expect(chartTitle("Doanh thu theo từng tháng của năm 2017?")).toBe("Doanh thu theo từng tháng của năm 2017");
    expect(chartTitle("Doanh thu？ ")).toBe("Doanh thu");
  });
  it("drops asking tails, any case", () => {
    expect(chartTitle("Tổng doanh thu năm 2018 là bao nhiêu?")).toBe("Tổng doanh thu năm 2018");
    expect(chartTitle("Tỷ lệ giao trễ LÀ BAO NHIÊU")).toBe("Tỷ lệ giao trễ");
    expect(chartTitle("Doanh thu biến động như thế nào?")).toBe("Doanh thu biến động");
    expect(chartTitle("Doanh thu thế nào ?")).toBe("Doanh thu");
    expect(chartTitle("Chất lượng giao hàng ra sao?")).toBe("Chất lượng giao hàng");
  });
  it("keeps the question when nothing is left", () => {
    expect(chartTitle(" là bao nhiêu? ")).toBe("là bao nhiêu?");
    expect(chartTitle("?")).toBe("?");
  });
  it("leaves a middle phrase alone", () => {
    expect(chartTitle("Thế nào là đơn hợp lệ trong tháng 3")).toBe("Thế nào là đơn hợp lệ trong tháng 3");
  });
});

describe("columnTitle", () => {
  const base: Column = { name: "revenue", duckdb_type: "DOUBLE", kind: "num" };
  it("uses the column name when there is no label", () => {
    expect(columnTitle(base, "revenue")).toBe("revenue");
    expect(columnTitle(undefined, "x")).toBe("x");
  });
  it("uses label and unit", () => {
    expect(columnTitle({ ...base, label_vi: "Doanh thu", unit: "BRL" }, "revenue")).toBe("Doanh thu (BRL)");
    expect(columnTitle({ ...base, label_vi: "Doanh thu", unit: "" }, "revenue")).toBe("Doanh thu");
    expect(columnTitle({ ...base, unit: "BRL" }, "revenue")).toBe("revenue (BRL)");
  });
});
