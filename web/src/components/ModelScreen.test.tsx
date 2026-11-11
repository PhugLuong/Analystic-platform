import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkspaceSchema } from "../api/types";
import { ModelScreen } from "./ModelScreen";

const schema: WorkspaceSchema = {
  workspace_id: "ws_x", dataset: "Shop", readonly: false, conventions_vi: [], edited: { tables: [], columns: [] },
  tables: [
    { name: "customers", row_count: 2, description_vi: "Khách", source: "workspace", primary_key: ["id"], columns: [
      { name: "id", duckdb_type: "BIGINT", kind: "num", description_vi: "Mã khách", source: "workspace" },
    ] },
    { name: "orders", row_count: 120, description_vi: "Đơn hàng", source: "workspace", primary_key: ["id"], columns: [
      { name: "id", duckdb_type: "BIGINT", kind: "num", description_vi: "Mã đơn (khái niệm: đơn)", source: "workspace" },
      { name: "status", duckdb_type: "VARCHAR", kind: "str", description_vi: "", source: "general", general_vi: "Trạng thái chung" },
      { name: "note", duckdb_type: "VARCHAR", kind: "str", description_vi: "", source: "none" },
    ] },
    { name: "items", row_count: 5, description_vi: "", source: "none", primary_key: ["id"], columns: [
      { name: "id", duckdb_type: "BIGINT", kind: "num", source: "none" },
    ] },
  ],
  foreign_keys: [
    { table: "orders", column: "id", ref_table: "customers", ref_column: "id" },
    { table: "items", column: "id", ref_table: "orders", ref_column: "id" },
  ],
};

const box = (name: RegExp) => within(screen.getByRole("region", { name: "Sơ đồ quan hệ" })).getByRole("button", { name });

describe("ModelScreen", () => {
  beforeEach(() => { window.location.hash = "#/w/ws_x/model"; });

  it("selects the most connected table by default", () => {
    render(<ModelScreen wid="ws_x" sid="s1" schema={schema} onViewData={() => undefined} />);
    expect(box(/orders/)).toHaveAttribute("aria-pressed", "true");
    const detail = screen.getByRole("complementary", { name: "Chi tiết bảng" });
    expect(within(detail).getByText("orders")).toBeInTheDocument();
    expect(within(detail).getByText("120 dòng × 3 cột")).toBeInTheDocument();
  });

  it("selects another table on click without navigating", () => {
    const onViewData = vi.fn();
    render(<ModelScreen wid="ws_x" sid="s1" schema={schema} onViewData={onViewData} />);
    const before = window.location.hash;
    fireEvent.click(box(/items/));
    expect(box(/items/)).toHaveAttribute("aria-pressed", "true");
    expect(within(screen.getByRole("complementary", { name: "Chi tiết bảng" })).getByText("5 dòng × 1 cột")).toBeInTheDocument();
    expect(window.location.hash).toBe(before);
    expect(onViewData).not.toHaveBeenCalled();
  });

  it("shows the meaning of each column by its source", () => {
    render(<ModelScreen wid="ws_x" sid="s1" schema={schema} onViewData={() => undefined} />);
    const detail = screen.getByRole("complementary", { name: "Chi tiết bảng" });
    expect(within(detail).getByText("Trạng thái chung")).toBeInTheDocument();
    expect(within(detail).getByText("Chung")).toBeInTheDocument();
    expect(within(detail).getByText("Mã đơn")).toBeInTheDocument();
    expect(within(detail).queryByText(/khái niệm/)).not.toBeInTheDocument();
    expect(within(detail).getByText("Chưa có ý nghĩa")).toBeInTheDocument();
  });

  it("selects the other table from the relation list", () => {
    render(<ModelScreen wid="ws_x" sid="s1" schema={schema} onViewData={() => undefined} />);
    const detail = screen.getByRole("complementary", { name: "Chi tiết bảng" });
    fireEvent.click(within(detail).getByRole("button", { name: "customers" }));
    expect(box(/customers/)).toHaveAttribute("aria-pressed", "true");
  });

  it("views data of the selected table and links to the catalog", () => {
    const onViewData = vi.fn();
    render(<ModelScreen wid="ws_x" sid="s1" schema={schema} onViewData={onViewData} />);
    fireEvent.click(box(/items/));
    fireEvent.click(screen.getByRole("button", { name: "Xem dữ liệu" }));
    expect(onViewData).toHaveBeenCalledWith("items");
    expect(screen.getByRole("link", { name: "Sửa ý nghĩa" })).toHaveAttribute("href", "#/w/ws_x/s/s1/catalog");
  });
});
