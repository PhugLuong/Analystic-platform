import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkspaceSchema } from "../api/types";
import { Provider } from "react-redux";
import { makeStore } from "../store";
import { bootstrapped } from "../store/appSlice";
import { DataPane } from "./DataPane";
import { DataScreen } from "./DataScreen";
import { connector, relationPath, RelationDiagram } from "./RelationDiagram";
import { TableView } from "./TableView";

const columns = [
  { name: "id", duckdb_type: "BIGINT", kind: "num" as const, description_vi: "Mã" },
  { name: "name", duckdb_type: "VARCHAR", kind: "str" as const, description_vi: "Tên" },
];
const schema: WorkspaceSchema = {
  workspace_id: "ws_x", dataset: "Shop", readonly: false, conventions_vi: [], edited: { tables: [], columns: [] },
  tables: [
    { name: "orders", row_count: 120, description_vi: "Đơn", primary_key: ["id"], columns },
    { name: "items", row_count: 2, description_vi: "Dòng", primary_key: ["id"], columns },
    { name: "customers", row_count: 2, description_vi: "Khách", primary_key: ["id"], columns },
  ],
  foreign_keys: [
    { table: "orders", column: "id", ref_table: "customers", ref_column: "id" },
    { table: "items", column: "id", ref_table: "orders", ref_column: "id" },
  ],
};
function json(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }

describe("workspace panels", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("paginates without totals, with no # column, and sorts descending from the header menu", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input); const offset = url.includes("offset=50") ? 50 : 0;
      return json({ name: "orders", row_count: 120, columns, rows: Array.from({ length: 50 }, (_, index) => [offset + index + 1, "A"]) });
    });
    const { container } = render(<TableView wid="ws_x" table={schema.tables[0]} />);
    await screen.findByText("Dòng 1–50");
    expect(String(fetchMock.mock.calls[0][0])).toContain("offset=0");
    expect(screen.queryByRole("columnheader", { name: "#" })).not.toBeInTheDocument();
    expect(container.querySelector("tbody tr")?.children).toHaveLength(2);
    expect(screen.queryByText(/120/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Trang sau" }));
    expect(await screen.findByText("Dòng 51–100")).toBeInTheDocument();
    expect(String(fetchMock.mock.calls[1][0])).toContain("offset=50");
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn sắp xếp id" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Sắp xếp giảm dần" }));
    await waitFor(() => expect(String(fetchMock.mock.calls.at(-1)?.[0])).toContain("order_by=id&desc=true"));
    expect(await screen.findByLabelText("giảm dần")).toBeInTheDocument();
  });

  it("disables next when the page is short or the rows run out", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ name: "orders", row_count: 120, columns, rows: [[1, "A"], [2, "B"]] }));
    render(<TableView wid="ws_x" table={schema.tables[0]} />);
    await screen.findByText("Dòng 1–2");
    expect(screen.getByRole("button", { name: "Trang sau" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Trang trước" })).toBeDisabled();
  });

  it("cycles sorting by the header name and selects a cell", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ name: "orders", row_count: 2, columns, rows: [[1, "A"], [2, "B"]] }));
    render(<TableView wid="ws_x" table={schema.tables[0]} />);
    const cell = await screen.findByRole("cell", { name: "A" });
    fireEvent.click(cell);
    expect(cell).toHaveClass("cell-selected");
    fireEvent.click(screen.getByRole("button", { name: /^#\s*id/ }));
    fireEvent.click(screen.getByRole("button", { name: /^#\s*id/ }));
    await waitFor(() => expect(String(fetchMock.mock.calls.at(-1)?.[0])).toContain("order_by=id&desc=true"));
  });

  it("shows table deletion in the data pane for uploads but not samples, and deletes after confirmation", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({}));
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const reload = vi.fn();
    const renderPane = (upload: boolean) => render(<DataPane wid="ws_x" tables={schema.tables} selected="orders" upload={upload}
      onSelectTable={() => undefined} onSelectColumn={() => undefined} onSchemaReload={reload} />);
    const upload = renderPane(true);
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn bảng orders" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Xóa bảng" }));
    expect(confirm).toHaveBeenCalled();
    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(String(fetchMock.mock.calls[0][0])).toBe("/api/workspaces/ws_x/tables/orders");
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: "DELETE" });
    upload.unmount();
    renderPane(false);
    expect(screen.queryByRole("button", { name: "Tùy chọn bảng orders" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Thêm dữ liệu" })).not.toBeInTheDocument();
  });

  it("draws deterministic boxes and relationship lines and selects a table", () => {
    const selected = vi.fn();
    const { container, rerender } = render(<RelationDiagram schema={schema} onSelect={selected} />);
    expect(container.querySelectorAll("[data-table-box]")).toHaveLength(3);
    expect(container.querySelectorAll("line")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /orders/ }));
    expect(selected).toHaveBeenCalledWith("orders");
    rerender(<RelationDiagram schema={{ ...schema, foreign_keys: [] }} onSelect={selected} />);
    expect(screen.getByText("Chưa nhận diện được quan hệ giữa các bảng")).toBeInTheDocument();
  });

  it("keeps the workspace source panel focused on table data", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ name: "orders", row_count: 120, columns, rows: [] }));
    const store = makeStore();
    store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 3, fake_llm: false }, schema, models: [] }));

    render(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={schema}
      onSchemaReload={() => undefined} onSource={() => undefined} onResult={() => undefined} /></Provider>);

    expect(screen.queryByRole("button", { name: "Quan hệ" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mô tả & quy tắc" })).not.toBeInTheDocument();
  });
});

describe("relationPath (T28)", () => {
  const top = { left: 0, top: 0, width: 100, height: 80 };
  const lower = { left: 200, top: 200, width: 100, height: 80 };

  it("curves from the bottom edge of the upper box to the top edge of the lower box", () => {
    for (const d of [relationPath(top, lower), relationPath(lower, top)]) {
      const numbers = d.match(/-?\d+(\.\d+)?/g)!.map(Number);
      expect(d).toMatch(/^M .* C /);
      expect(numbers.slice(0, 2)).toEqual([50, 80]);
      expect(numbers.slice(-2)).toEqual([250, 200]);
    }
  });

  it("keeps same-row relations as a straight edge-to-edge line", () => {
    expect(relationPath(top, { left: 200, top: 0, width: 100, height: 80 })).toBe("M 100 40 L 200 40");
  });
});

describe("RelationDiagram connectors (T25l)", () => {
  it("draws no line when one end of a relation is missing", () => {
    const dangling = { ...schema, foreign_keys: [{ table: "orders", column: "id", ref_table: "ghost", ref_column: "id" }, schema.foreign_keys[1]] };
    const { container } = render(<RelationDiagram schema={dangling} onSelect={() => undefined} />);
    expect(container.querySelectorAll(".relation-lines > :not(title)")).toHaveLength(1);
  });

  it("connects the facing edges of two boxes instead of their centres", () => {
    const from = { left: 0, top: 0, width: 100, height: 80 };
    const to = { left: 200, top: 0, width: 100, height: 80 };
    expect(connector(from, to, [])).toEqual([{ x: 100, y: 40 }, { x: 200, y: 40 }]);
    expect(connector(to, from, [])).toEqual([{ x: 200, y: 40 }, { x: 100, y: 40 }]);
    const below = { left: 0, top: 200, width: 100, height: 80 };
    expect(connector(from, below, [])).toEqual([{ x: 50, y: 80 }, { x: 50, y: 200 }]);
  });

  it("routes under the row when a straight line would cross a box in between", () => {
    const from = { left: 0, top: 0, width: 100, height: 80 };
    const middle = { left: 130, top: 0, width: 100, height: 80 };
    const to = { left: 260, top: 0, width: 100, height: 80 };
    const points = connector(from, to, [middle]);
    expect(points).toHaveLength(4);
    expect(points[0].y).toBe(80);
    expect(points[1].y).toBeGreaterThan(80);
    expect(points[3]).toEqual({ x: 310, y: 80 });
  });
});
