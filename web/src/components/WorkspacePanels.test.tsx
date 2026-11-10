import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkspaceSchema } from "../api/types";
import { NotesEditor } from "./NotesEditor";
import { RelationDiagram } from "./RelationDiagram";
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
    fireEvent.click(screen.getByRole("button", { name: "Sau" }));
    expect(await screen.findByRole("cell", { name: "51" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /id/ }));
    fireEvent.click(screen.getByRole("button", { name: /id/ }));
    await waitFor(() => expect(String(fetchMock.mock.calls.at(-1)?.[0])).toContain("order_by=id&desc=true"));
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

  it("sends only changed column notes and blocks rule 31", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(schema));
    render(<NotesEditor wid="ws_x" schema={{ ...schema, conventions_vi: Array.from({ length: 30 }, (_, i) => `Quy tắc ${i}`) }} />);
    fireEvent.change(screen.getByLabelText("Mô tả cột name"), { target: { value: "Tên mới" } });
    fireEvent.click(screen.getByRole("button", { name: "Thêm quy tắc" }));
    expect(screen.getByText("Tối đa 30 quy tắc")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body).toEqual({ tables: { orders: { columns: { name: "Tên mới" } } } });
  });

  it("keeps sample notes read-only", () => {
    render(<NotesEditor wid="olist" schema={{ ...schema, readonly: true }} />);
    expect(screen.getByText("Workspace mẫu — không sửa được")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});
