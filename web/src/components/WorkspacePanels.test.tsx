import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkspaceSchema } from "../api/types";
import { Provider } from "react-redux";
import { makeStore } from "../store";
import { bootstrapped, workspaceChanged } from "../store/appSlice";
import { DataFlow } from "./DataFlow";
import { DataScreen } from "./DataScreen";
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

  it("reloads schema after saving and sends only the next change on a second save", async () => {
    const firstSaved = {
      ...schema,
      edited: { tables: [], columns: ["orders.name"] },
      tables: schema.tables.map((table) => table.name === "orders"
        ? { ...table, columns: table.columns.map((column) => column.name === "name" ? { ...column, description_vi: "Tên mới" } : column) }
        : table),
    };
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({}));
    function Harness() {
      const [current, setCurrent] = React.useState(schema);
      return <NotesEditor wid="ws_x" schema={current} onSchemaReload={async () => setCurrent(firstSaved)} />;
    }
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("Mô tả cột name"), { target: { value: "Tên mới" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    expect(await screen.findByText("đã sửa")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Mô tả cột id"), { target: { value: "Mã mới" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toEqual({ tables: { orders: { columns: { id: "Mã mới" } } } });
  });

  it("keeps sample notes read-only", () => {
    render(<NotesEditor wid="olist" schema={{ ...schema, readonly: true }} />);
    expect(screen.getByText("Workspace mẫu — không sửa được")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});
