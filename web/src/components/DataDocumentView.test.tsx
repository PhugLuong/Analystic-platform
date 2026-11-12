import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ColumnProfile, DataDocument, TableProfile } from "../api/types";
import { DataDocumentView } from "./DataDocumentView";

const column = (overrides: Partial<ColumnProfile> = {}): ColumnProfile => ({
  name: "price", duckdb_type: "DOUBLE", kind: "num", meaning: "Giá bán", meaning_source: "workspace", is_key: false,
  null_count: 0, null_pct: 0, distinct_count: 1234567, min: "1", max: "99", mean: 5, outlier_count: 3, outlier_bounds: [0, 50],
  outliers_below: 0, outliers_above: 3, top_values: ["a", "b"], ...overrides,
});
const table = (name: string, columns: ColumnProfile[]): TableProfile => ({
  name, description: `Mô tả ${name}`, row_count: 1500, primary_key: [], duplicate_rows: 0, duplicate_keys: 0, columns,
});
const doc = (overrides: Partial<DataDocument> = {}): DataDocument => ({
  summary: ["Có 2 bảng"], issues: ["Cột x thiếu nhiều"], relations: ["orders.id → items.order_id"], conventions: ["Tiền tính bằng đồng"],
  tables: [table("orders", [column({ name: "id", is_key: true })]), table("items", [column({ name: "qty" })])], ...overrides,
});

describe("DataDocumentView", () => {
  it("renders every section and the table header with Vietnamese number format", () => {
    render(<DataDocumentView document={doc()} />);
    for (const title of ["Tổng quan", "Vấn đề chất lượng", "Quan hệ", "Quy ước của dữ liệu"]) expect(screen.getByText(title)).toBeInTheDocument();
    expect(screen.getByText("Có 2 bảng")).toBeInTheDocument();
    expect(screen.getByText("Cột x thiếu nhiều")).toBeInTheDocument();
    expect(screen.getByText("orders.id → items.order_id")).toBeInTheDocument();
    expect(screen.getByText("Tiền tính bằng đồng")).toBeInTheDocument();
    expect(screen.getAllByText("1.500 dòng × 1 cột")).toHaveLength(2);
    expect(screen.getByText("1.234.567")).toBeInTheDocument();
    expect(screen.getByLabelText("Khóa")).toBeInTheDocument();
  });

  it("hides empty optional sections and states there are no issues", () => {
    render(<DataDocumentView document={doc({ summary: [], issues: [], relations: [], conventions: [] })} />);
    expect(screen.queryByText("Tổng quan")).not.toBeInTheDocument();
    expect(screen.queryByText("Quan hệ")).not.toBeInTheDocument();
    expect(screen.queryByText("Quy ước của dữ liệu")).not.toBeInTheDocument();
    expect(screen.getByText("Không phát hiện vấn đề chất lượng")).toBeInTheDocument();
  });

  it("renders meanings by source, missing percent, null outliers and top values", () => {
    render(<DataDocumentView document={doc({ tables: [table("t", [
      column({ name: "a", meaning: "Nghĩa riêng", meaning_source: "workspace", null_pct: 12.5 }),
      column({ name: "b", meaning: "Nghĩa chung", meaning_source: "general", outlier_count: null }),
      column({ name: "c", meaning: "", meaning_source: "none" }),
    ])] })} />);
    expect(screen.getByText("Nghĩa riêng").tagName).toBe("SPAN");
    const general = screen.getByText("Nghĩa chung");
    expect(general.tagName).toBe("EM");
    expect(screen.getByText("Chung")).toBeInTheDocument();
    expect(screen.getByText("Chưa có ý nghĩa")).toHaveClass("model-empty");
    expect(screen.getByText("12,5%")).toBeInTheDocument();
    expect(screen.getAllByText("0%")).toHaveLength(2);
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getAllByText("a, b")).toHaveLength(3);
  });

  it("formats numeric and temporal bounds", () => {
    render(<DataDocumentView document={doc({ tables: [table("measurements", [
      column({ name: "amount", kind: "num", min: "10.0", max: "1234.5" }),
      column({ name: "recorded_at", kind: "time", min: "2017-01-05 10:00:00", max: null }),
    ])] })} />);

    expect(screen.getByText("10")).toBeInTheDocument();
    expect(screen.getByText("1.234,50")).toBeInTheDocument();
    expect(screen.getByText("2017-01-05 10:00")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("opens only the first table and toggles on click", () => {
    render(<DataDocumentView document={doc()} />);
    const [first, second] = screen.getAllByRole("button");
    expect(first).toHaveAttribute("aria-expanded", "true");
    expect(second).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("id")).toBeInTheDocument();
    expect(screen.queryByText("qty")).not.toBeInTheDocument();
    fireEvent.click(second);
    expect(second).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("qty")).toBeInTheDocument();
    fireEvent.click(first);
    expect(screen.queryByText("id")).not.toBeInTheDocument();
  });
});
