import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Relation, WorkspaceSchema } from "../api/types";
import { ModelScreen } from "./ModelScreen";

const col = (name: string, kind: "num" | "str" = "num") => ({ name, duckdb_type: kind === "num" ? "BIGINT" : "VARCHAR", kind, source: "none" as const });
const schema: WorkspaceSchema = {
  workspace_id: "ws_x", dataset: "Shop", readonly: false, conventions_vi: [], edited: { tables: [], columns: [] },
  tables: [
    { name: "customers", row_count: 2, description_vi: "Khách", source: "workspace", primary_key: ["id"], columns: [col("id"), col("name", "str")] },
    { name: "orders", row_count: 120, description_vi: "Đơn hàng", source: "workspace", primary_key: ["id"], columns: [
      { ...col("id"), description_vi: "Mã đơn (khái niệm: đơn)", source: "workspace" as const },
      { ...col("status", "str"), source: "general" as const, general_vi: "Trạng thái chung" }, col("customer_id"), col("note", "str"),
    ] },
    { name: "items", row_count: 5, description_vi: "", source: "none", primary_key: ["id"], columns: [col("id"), col("order_id"), col("sku", "str"), col("qty"), col("a"), col("b"), col("c"), col("d"), col("e"), col("f")] },
  ],
  foreign_keys: [],
};
const sample: WorkspaceSchema = { ...schema, readonly: true };
const manyToOne: Relation = { table: "orders", column: "customer_id", ref_table: "customers", ref_column: "id", origin: "auto", cardinality: "many_to_one" };
const oneToOne: Relation = { table: "items", column: "order_id", ref_table: "orders", ref_column: "id", origin: "user", cardinality: "one_to_one" };
const composite: Relation = { table: "items", column: "sku", ref_table: "orders", ref_column: "status", origin: "auto", cardinality: "many_to_one", columns: ["sku", "qty"], ref_columns: ["status", "id"] };

function json(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }
type Calls = { method: string; url: string; body: unknown }[];
function mockApi(options: { relations?: Relation[]; positions?: Record<string, { x: number; y: number }>; proposals?: Relation[]; putStatus?: number } = {}) {
  const calls: Calls = [];
  let current = options.relations ?? [manyToOne, oneToOne];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input); const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) as unknown : undefined;
    calls.push({ method, url, body });
    if (url.endsWith("/model-layout")) return json(method === "PUT" ? body : { positions: options.positions ?? {} });
    if (url.endsWith("/relations/detect")) return json({ proposals: options.proposals ?? [] });
    if (url.endsWith("/relations") && method === "PUT") {
      if (options.putStatus) return json({ detail: "Hai cột khác kiểu dữ liệu" }, options.putStatus);
      current = (body as { relations: Relation[] }).relations.map((item) => ({ ...item, cardinality: "many_to_one" as const }));
      return json({ relations: current });
    }
    if (url.endsWith("/relations")) return json({ relations: current });
    return json({});
  });
  return calls;
}
const puts = (calls: Calls, suffix: string) => calls.filter((call) => call.method === "PUT" && call.url.endsWith(suffix));
const show = (value = schema, onSchemaReload = vi.fn()) => { render(<ModelScreen wid="ws_x" sid="s1" schema={value} onViewData={() => undefined} onSchemaReload={onSchemaReload} />); return onSchemaReload; };
const card = (name: string) => document.querySelector(`[data-table-card="${name}"]`) as HTMLElement;
const head = (name: string) => within(card(name)).getByRole("button", { name: `Kéo bảng ${name}` });
const row = (table: string, column: string) => document.querySelector(`li[data-table="${table}"][data-column="${column}"]`) as HTMLElement;
const origin = (name: string) => { const match = /translate\((-?[\d.]+)px, (-?[\d.]+)px\)/.exec(card(name).style.transform)!; return { x: Number(match[1]), y: Number(match[2]) }; };
const ready = () => screen.findByRole("group", { name: "Bảng orders" });
const mark = (key: string, end: string) => document.querySelector(`[data-relation="${key}"] [data-end="${end}"]`)?.textContent;

describe("ModelScreen", () => {
  beforeEach(() => { window.location.hash = "#/w/ws_x/model"; });
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

  it("loads relations and layout, places cards at the saved positions and never overlaps the others", async () => {
    const calls = mockApi({ positions: { orders: { x: 300, y: 200 }, customers: { x: 40, y: 40 } } });
    show();
    await ready();
    expect(calls.filter((call) => call.method === "GET").map((call) => call.url).sort()).toEqual(["/api/workspaces/ws_x/model-layout", "/api/workspaces/ws_x/relations"]);
    expect(origin("orders")).toEqual({ x: 300, y: 200 });
    expect(origin("customers")).toEqual({ x: 40, y: 40 });
    const names = ["customers", "orders", "items"];
    for (const a of names) for (const b of names.filter((name) => name > a)) {
      const [p, q] = [origin(a), origin(b)];
      expect(Math.abs(p.x - q.x) >= 220 || Math.abs(p.y - q.y) >= 150, `${a} overlaps ${b}`).toBe(true);
    }
  });

  it("drags a card by its header, snaps to the 10px grid and saves the layout once after 600ms", async () => {
    const calls = mockApi({ positions: { orders: { x: 300, y: 200 } } });
    show();
    await ready();
    vi.useFakeTimers();
    const handle = head("orders");
    fireEvent.pointerDown(handle, { clientX: 100, clientY: 100, pointerId: 1, button: 0 });
    fireEvent.pointerMove(handle, { clientX: 143, clientY: 127, pointerId: 1 });
    expect(origin("orders")).toEqual({ x: 343, y: 227 });
    fireEvent.pointerUp(handle, { clientX: 143, clientY: 127, pointerId: 1 });
    fireEvent.pointerDown(handle, { clientX: 0, clientY: 0, pointerId: 1, button: 0 });
    fireEvent.pointerMove(handle, { clientX: 12, clientY: 0, pointerId: 1 });
    fireEvent.pointerUp(handle, { clientX: 12, clientY: 0, pointerId: 1 });
    expect(origin("orders")).toEqual({ x: 350, y: 230 });
    expect(puts(calls, "/model-layout")).toHaveLength(0);
    await act(async () => { vi.advanceTimersByTime(599); });
    expect(puts(calls, "/model-layout")).toHaveLength(0);
    await act(async () => { vi.advanceTimersByTime(1); });
    expect(puts(calls, "/model-layout")).toHaveLength(1);
    const body = puts(calls, "/model-layout")[0].body as { positions: Record<string, { x: number; y: number }> };
    expect(body.positions.orders).toEqual({ x: 350, y: 230 });
    expect(Object.keys(body.positions).sort()).toEqual(["customers", "items", "orders"]);
  });

  it("moves a focused header by 10px with the arrow keys and reports a failed save", async () => {
    const calls = mockApi({ positions: { orders: { x: 300, y: 200 } } });
    show();
    await ready();
    fireEvent.keyDown(head("orders"), { key: "ArrowRight" });
    fireEvent.keyDown(head("orders"), { key: "ArrowDown" });
    expect(origin("orders")).toEqual({ x: 310, y: 210 });
    vi.mocked(globalThis.fetch).mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getByRole("button", { name: "Sắp xếp lại" }));
    expect(await screen.findByText("Không lưu được vị trí")).toBeInTheDocument();
    expect(origin("orders")).not.toEqual({ x: 310, y: 210 });
    expect(calls.length).toBeGreaterThan(0);
  });

  it("draws the multiplicity symbols at both ends of each line", async () => {
    mockApi();
    show();
    await ready();
    const first = "orders.customer_id>customers.id"; const second = "items.order_id>orders.id";
    expect([mark(first, "from"), mark(first, "to")]).toEqual(["*", "1"]);
    expect([mark(second, "from"), mark(second, "to")]).toEqual(["1", "1"]);
    expect(document.querySelector(`[data-relation="${first}"] title`)?.textContent).toBe("orders.customer_id → customers.id · nhiều–một");
  });

  it("shows only 8 columns until asked and selects tables and relations", async () => {
    mockApi();
    show();
    await ready();
    expect(within(card("items")).getAllByRole("listitem")).toHaveLength(9);
    fireEvent.click(within(card("items")).getByRole("button", { name: "Hiện thêm 2 cột" }));
    expect(row("items", "f")).not.toBeNull();
    fireEvent.click(head("customers"));
    expect(card("customers")).toHaveClass("selected");
    const pane = screen.getByRole("complementary", { name: "Thuộc tính" });
    expect(within(pane).getByText("2 dòng × 2 cột")).toBeInTheDocument();
    fireEvent.click(document.querySelector('[data-relation="orders.customer_id>customers.id"]')!);
    expect(within(screen.getByRole("complementary", { name: "Thuộc tính" })).getByText("Nhiều–một (n:1)")).toBeInTheDocument();
    expect(within(screen.getByRole("complementary", { name: "Thuộc tính" })).getByText("Tự động")).toBeInTheDocument();
  });

  it("keeps the table details in the properties pane", async () => {
    mockApi();
    const onViewData = vi.fn();
    render(<ModelScreen wid="ws_x" sid="s1" schema={schema} onViewData={onViewData} />);
    await ready();
    const pane = screen.getByRole("complementary", { name: "Thuộc tính" });
    expect(within(pane).getByText("120 dòng × 4 cột")).toBeInTheDocument();
    expect(within(pane).getByText("Trạng thái chung")).toBeInTheDocument();
    expect(within(pane).getByText("Mã đơn")).toBeInTheDocument();
    expect(within(pane).getAllByText("Chưa có ý nghĩa").length).toBeGreaterThan(0);
    fireEvent.click(within(pane).getByRole("button", { name: "Xem dữ liệu" }));
    expect(onViewData).toHaveBeenCalledWith("orders");
    expect(within(pane).getByRole("link", { name: "Sửa ý nghĩa" })).toHaveAttribute("href", "#/w/ws_x/s/s1/catalog");
    const link = within(pane).getByRole("button", { name: /items\.order_id → orders\.id/ });
    expect(link).toHaveAttribute("title", "items.order_id → orders.id");
    expect(link.nextElementSibling?.textContent).toMatch(/^(\*:1|1:\*|1:1|\*:\*)$/);
    fireEvent.click(link);
    expect(within(screen.getByRole("complementary", { name: "Thuộc tính" })).getByText("Một–một (1:1)")).toBeInTheDocument();
  });

  it("opens a prefilled dialog when a column is dragged onto another table and saves old plus new relations", async () => {
    const calls = mockApi();
    const reload = show();
    await ready();
    fireEvent.pointerDown(row("orders", "status"), { clientX: 10, clientY: 10, pointerId: 1, button: 0 });
    fireEvent.pointerUp(row("customers", "name"), { clientX: 20, clientY: 20, pointerId: 1 });
    const dialog = await screen.findByRole("dialog", { name: "Tạo quan hệ" });
    expect(within(dialog).getByLabelText("Từ bảng")).toHaveValue("orders");
    expect(within(dialog).getByLabelText("Cột nguồn")).toHaveValue("status");
    expect(within(dialog).getByLabelText("Đến bảng")).toHaveValue("customers");
    expect(within(dialog).getByLabelText("Cột đích")).toHaveValue("name");
    expect(within(dialog).getByText("Bội số sẽ được tính từ dữ liệu sau khi lưu")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(puts(calls, "/relations")).toHaveLength(1));
    const body = puts(calls, "/relations")[0].body as { relations: Array<Record<string, unknown>> };
    expect(body.relations).toEqual([
      { table: "orders", column: "customer_id", ref_table: "customers", ref_column: "id", origin: "auto" },
      { table: "items", column: "order_id", ref_table: "orders", ref_column: "id", origin: "user" },
      { table: "orders", column: "status", ref_table: "customers", ref_column: "name", origin: "user" },
    ]);
    await waitFor(() => expect(reload).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(calls.filter((call) => call.method === "GET" && call.url.endsWith("/relations"))).toHaveLength(2);
  });

  it("cancels a column drag released outside a column and shows the 422 detail in the dialog", async () => {
    const calls = mockApi({ putStatus: 422 });
    show();
    await ready();
    fireEvent.pointerDown(row("orders", "status"), { clientX: 10, clientY: 10, pointerId: 1, button: 0 });
    fireEvent.pointerUp(window, { clientX: 500, clientY: 500, pointerId: 1 });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Thêm quan hệ" }));
    const dialog = await screen.findByRole("dialog", { name: "Tạo quan hệ" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Lưu" }));
    expect(await within(dialog).findByText("Hai cột khác kiểu dữ liệu")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Hủy" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(puts(calls, "/relations")).toHaveLength(1);
  });

  it("edits a relation from the properties pane and shows its current cardinality", async () => {
    const calls = mockApi();
    show();
    await ready();
    fireEvent.click(document.querySelector('[data-relation="items.order_id>orders.id"]')!);
    fireEvent.click(within(screen.getByRole("complementary", { name: "Thuộc tính" })).getByRole("button", { name: "Sửa" }));
    const dialog = await screen.findByRole("dialog", { name: "Sửa quan hệ" });
    expect(within(dialog).getByText("Bội số: Một–một (1:1)")).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText("Cột nguồn"), { target: { value: "sku" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(puts(calls, "/relations")).toHaveLength(1));
    expect((puts(calls, "/relations")[0].body as { relations: unknown[] }).relations[1]).toEqual({ table: "items", column: "sku", ref_table: "orders", ref_column: "id", origin: "user" });
  });

  it("adds only the selected automatic proposals", async () => {
    const proposals: Relation[] = [
      { table: "items", column: "qty", ref_table: "customers", ref_column: "id", origin: "auto", cardinality: "many_to_one" },
      { table: "items", column: "sku", ref_table: "customers", ref_column: "name", origin: "auto", cardinality: "one_to_many" },
    ];
    const calls = mockApi({ proposals });
    show();
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Phát hiện quan hệ tự động" }));
    const dialog = await screen.findByRole("dialog", { name: "Phát hiện quan hệ tự động" });
    expect(within(dialog).getAllByRole("checkbox")).toHaveLength(2);
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /items\.sku/ }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Thêm các quan hệ đã chọn" }));
    await waitFor(() => expect(puts(calls, "/relations")).toHaveLength(1));
    const sent = (puts(calls, "/relations")[0].body as { relations: Array<Record<string, unknown>> }).relations;
    expect(sent).toHaveLength(3);
    expect(sent[2]).toEqual({ table: "items", column: "qty", ref_table: "customers", ref_column: "id", origin: "auto" });
  });

  it("says when detection finds nothing new", async () => {
    mockApi({ proposals: [] });
    show();
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Phát hiện quan hệ tự động" }));
    expect(await screen.findByText("Không tìm thấy quan hệ mới")).toBeInTheDocument();
  });

  it("deletes a relation from the list tab after confirming and keeps composite keys intact", async () => {
    const calls = mockApi({ relations: [manyToOne, composite] });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    show();
    await ready();
    fireEvent.click(screen.getByRole("tab", { name: "Danh sách quan hệ" }));
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn quan hệ orders.customer_id" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
    expect(confirm).toHaveBeenCalled();
    await waitFor(() => expect(puts(calls, "/relations")).toHaveLength(1));
    expect((puts(calls, "/relations")[0].body as { relations: unknown[] }).relations).toEqual([
      { table: "items", column: "sku", ref_table: "orders", ref_column: "status", origin: "auto", columns: ["sku", "qty"], ref_columns: ["status", "id"] },
    ]);
  });

  it("does not delete when the confirmation is refused, and offers no edit for composite keys", async () => {
    const calls = mockApi({ relations: [composite] });
    vi.spyOn(window, "confirm").mockReturnValue(false);
    show();
    await ready();
    fireEvent.click(screen.getByRole("tab", { name: "Danh sách quan hệ" }));
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn quan hệ items.sku" }));
    expect(screen.queryByRole("menuitem", { name: "Sửa" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
    expect(puts(calls, "/relations")).toHaveLength(0);
  });

  it("deletes the selected relation with the Delete key after confirming", async () => {
    const calls = mockApi();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    show();
    await ready();
    const line = document.querySelector('[data-relation="items.order_id>orders.id"]')!;
    fireEvent.click(line);
    fireEvent.keyDown(line, { key: "Delete" });
    await waitFor(() => expect(puts(calls, "/relations")).toHaveLength(1));
    expect((puts(calls, "/relations")[0].body as { relations: unknown[] }).relations).toHaveLength(1);
  });

  it("hides every relation edit on a read-only workspace but still saves dragged positions", async () => {
    const calls = mockApi();
    show(sample);
    await ready();
    expect(screen.queryByRole("button", { name: "Thêm quan hệ" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Phát hiện quan hệ tự động" })).not.toBeInTheDocument();
    fireEvent.click(document.querySelector('[data-relation="items.order_id>orders.id"]')!);
    const pane = screen.getByRole("complementary", { name: "Thuộc tính" });
    expect(within(pane).queryByRole("button", { name: "Xóa" })).not.toBeInTheDocument();
    fireEvent.pointerDown(row("orders", "status"), { clientX: 1, clientY: 1, pointerId: 1, button: 0 });
    fireEvent.pointerUp(row("customers", "name"), { clientX: 2, clientY: 2, pointerId: 1 });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    vi.useFakeTimers();
    fireEvent.pointerDown(head("orders"), { clientX: 0, clientY: 0, pointerId: 1, button: 0 });
    fireEvent.pointerUp(head("orders"), { clientX: 40, clientY: 0, pointerId: 1 });
    await act(async () => { vi.advanceTimersByTime(600); });
    expect(puts(calls, "/model-layout")).toHaveLength(1);
    fireEvent.click(screen.getByRole("tab", { name: "Danh sách quan hệ" }));
    expect(screen.queryByRole("button", { name: /Tùy chọn quan hệ/ })).not.toBeInTheDocument();
  });

  it("lists the relations in the list tab with their multiplicity words and sorts by source table", async () => {
    mockApi({ relations: [manyToOne, oneToOne, composite] });
    show();
    await ready();
    fireEvent.click(screen.getByRole("tab", { name: "Danh sách quan hệ" }));
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(rows.map((item) => within(item).getAllByRole("cell")[0].textContent)).toEqual(["items", "items", "orders"]);
    expect(within(rows[0]).getByText("1:1")).toBeInTheDocument();
    expect(within(rows[0]).getByText("một–một", { exact: false })).toBeInTheDocument();
    expect(within(rows[1]).getByText("nhiều–một", { exact: false })).toBeInTheDocument();
    expect(within(rows[2]).getByText("*:1")).toBeInTheDocument();
    fireEvent.click(rows[2]);
    expect(within(screen.getByRole("complementary", { name: "Thuộc tính" })).getByText("Nhiều–một (n:1)")).toBeInTheDocument();
  });

  it("shows the empty state of the list tab", async () => {
    mockApi({ relations: [] });
    show();
    await ready();
    fireEvent.click(screen.getByRole("tab", { name: "Danh sách quan hệ" }));
    expect(screen.getByText("Chưa có quan hệ nào. Bấm “Phát hiện quan hệ tự động” hoặc “Thêm quan hệ”.")).toBeInTheDocument();
  });

  it("zooms with the buttons between 50% and 150%", async () => {
    mockApi();
    show();
    await ready();
    for (let step = 0; step < 8; step += 1) fireEvent.click(screen.getByRole("button", { name: "Thu nhỏ" }));
    expect(screen.getByText("50%")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Thu nhỏ" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Vừa khung" }));
    expect(screen.getByText("100%")).toBeInTheDocument();
  });
});
