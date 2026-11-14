import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkspaceSchema } from "../api/types";
import { Provider } from "react-redux";
import { makeStore } from "../store";
import { bootstrapped, workspaceChanged } from "../store/appSlice";
import { DataFlow } from "./DataFlow";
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

  it("paginates, sorts descending on the second click and numbers from 51", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input); const offset = url.includes("offset=50") ? 50 : 0;
      return json({ name: "orders", row_count: 120, columns, rows: [[offset + 1, "A"]] });
    });
    render(<TableView wid="ws_x" table={schema.tables[0]} />);
    await screen.findByText("A");
    expect(String(fetchMock.mock.calls[0][0])).toContain("offset=0");
    fireEvent.click(screen.getByRole("button", { name: "Sau" }));
    expect(await screen.findByRole("cell", { name: "51" })).toBeInTheDocument();
    expect(String(fetchMock.mock.calls[1][0])).toContain("offset=50");
    fireEvent.click(screen.getByRole("button", { name: /id/ }));
    fireEvent.click(screen.getByRole("button", { name: /id/ }));
    await waitFor(() => expect(String(fetchMock.mock.calls.at(-1)?.[0])).toContain("order_by=id&desc=true"));
  });

  it("shows icon-only table deletion for uploads but not samples", () => {
    const renderFlow = (origin: "upload" | "sample") => {
      const store = makeStore();
      store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin }));
      store.dispatch(bootstrapped({
        health: { status: "ok", dataset: "Shop", tables: 3, fake_llm: false },
        schema,
        models: [],
      }));
      return render(<Provider store={store}><DataFlow wid="ws_x" onSource={() => undefined} onResult={() => undefined} /></Provider>);
    };

    const upload = renderFlow("upload");
    expect(screen.getByRole("button", { name: "Xóa bảng orders" })).toHaveAttribute("title", "Xóa bảng orders");
    expect(screen.getByRole("button", { name: "Xóa bảng orders" })).toHaveTextContent("");
    upload.unmount();
    renderFlow("sample");
    expect(screen.queryByRole("button", { name: "Xóa bảng orders" })).not.toBeInTheDocument();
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

    render(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={schema} flowOpen={false} onFlowOpenChange={() => undefined}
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
