import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkspaceSchema } from "../api/types";
import { CatalogScreen } from "./CatalogScreen";

const schema: WorkspaceSchema = {
  workspace_id: "ws_x", dataset: "Shop", readonly: false, conventions_vi: ["Doanh thu chỉ tính đơn đã giao"], edited: { tables: [], columns: [] },
  tables: [{
    name: "orders", row_count: 5, description_vi: "Đơn hàng", source: "workspace", primary_key: ["id"],
    columns: [
      { name: "id", duckdb_type: "BIGINT", kind: "num", source: "workspace", description_vi: "Mã đơn (khái niệm: Đơn)" },
      { name: "status", duckdb_type: "VARCHAR", kind: "str", source: "ai", description_vi: "Trạng thái đơn" },
      { name: "price", duckdb_type: "DOUBLE", kind: "num", source: "general", description_vi: 'Cột "price"', general_vi: "Giá bán của sản phẩm" },
      { name: "note", duckdb_type: "VARCHAR", kind: "str", source: "none", description_vi: 'Cột "note"' },
    ],
  }],
  foreign_keys: [],
};
const bare: WorkspaceSchema = {
  ...schema, conventions_vi: [],
  tables: [{ ...schema.tables[0], columns: schema.tables[0].columns.map((column) => ({ ...column, source: column.name === "note" ? "none" as const : "general" as const, general_vi: "Chung" })) }],
};
function json(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }
type Handler = (url: string, init?: RequestInit) => Response | undefined;
function mockFetch(handler: Handler = () => undefined) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input); const custom = handler(url, init);
    if (custom) return custom;
    if (url.endsWith("/proposals")) return json({ detail: "none" }, 404);
    return json({});
  });
}
function show(value: WorkspaceSchema = schema, onSchemaReload = vi.fn()) {
  render(<CatalogScreen wid="ws_x" schema={value} onSchemaReload={onSchemaReload} />);
  return onSchemaReload;
}
const row = (name: string) => screen.getByText(name, { selector: "code" }).closest("tr") as HTMLElement;
const putBodies = (fetchMock: ReturnType<typeof mockFetch>) => fetchMock.mock.calls.filter(([, init]) => init?.method === "PUT").map(([, init]) => JSON.parse(String(init?.body)));

describe("CatalogScreen", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows the status line with and without own knowledge", () => {
    mockFetch();
    const view = render(<CatalogScreen wid="ws_x" schema={schema} onSchemaReload={vi.fn()} />);
    expect(screen.getByText("Catalog của bạn: 2/4 trường · AI đề xuất: 1 · tri thức chung: 1 · chưa có: 1 · 1 quy tắc của bạn")).toBeInTheDocument();
    view.rerender(<CatalogScreen wid="ws_x" schema={bare} onSchemaReload={vi.fn()} />);
    expect(screen.getByText("Chưa có tri thức riêng, đang dùng tri thức chung cho 3/4 trường.")).toBeInTheDocument();
  });

  it("opens with a one-line intro and common tab-strip tabs, without a screen head", () => {
    mockFetch(); show();
    expect(screen.getByText("Ý nghĩa của bảng, cột và quy tắc nghiệp vụ giúp trợ lý trả lời đúng.").closest(".screen-intro")).not.toBeNull();
    expect(document.querySelector(".screen-head")).toBeNull();
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((tab) => tab.textContent)).toEqual(["Catalog", "Quy tắc nghiệp vụ"]);
    for (const tab of tabs) expect(tab.closest(".data-tabs")).not.toBeNull();
    expect(screen.getByRole("tab", { name: "Catalog" })).toHaveClass("active");
  });

  it("labels the four sources and shows general_vi instead of the placeholder", () => {
    mockFetch(); show();
    expect(within(row("id")).getByText("Của bạn")).toBeInTheDocument();
    expect(within(row("id")).getByText("Mã đơn")).toBeInTheDocument();
    expect(within(row("id")).getByText("Đơn")).toBeInTheDocument();
    expect(within(row("status")).getByText("AI đề xuất")).toBeInTheDocument();
    expect(within(row("price")).getByText("Chung")).toBeInTheDocument();
    expect(within(row("price")).getByText("Giá bán của sản phẩm")).toBeInTheDocument();
    expect(within(row("note")).getByText("—")).toBeInTheDocument();
    expect(within(row("note")).getByText("Chưa có ý nghĩa")).toBeInTheDocument();
    expect(screen.queryByText('Cột "price"')).not.toBeInTheDocument();
    expect(screen.queryByText('Cột "note"')).not.toBeInTheDocument();
  });

  it("edits a general column prefilled with general_vi and saves the concept", async () => {
    const fetchMock = mockFetch(); const reload = show();
    fireEvent.click(screen.getByRole("button", { name: "Sửa price" }));
    expect(screen.getByLabelText("Ý nghĩa orders.price")).toHaveValue("Giá bán của sản phẩm");
    fireEvent.change(screen.getByLabelText("Khái niệm orders.price"), { target: { value: "Doanh thu" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(putBodies(fetchMock)).toEqual([{ tables: { orders: { columns: { price: "Giá bán của sản phẩm (khái niệm: Doanh thu)" } } } }]);
  });

  it("saves a table description, blocks empty meaning and cancels on Esc", async () => {
    const fetchMock = mockFetch(); const reload = show();
    fireEvent.click(screen.getByRole("button", { name: "Sửa note" }));
    expect(screen.getByLabelText("Ý nghĩa orders.note")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Lưu" })).toBeDisabled();
    fireEvent.keyDown(screen.getByLabelText("Ý nghĩa orders.note"), { key: "Escape" });
    expect(screen.queryByLabelText("Ý nghĩa orders.note")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Sửa bảng orders" }));
    fireEvent.change(screen.getByLabelText("Ý nghĩa orders"), { target: { value: "Đơn mua" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(putBodies(fetchMock)).toEqual([{ tables: { orders: { description_vi: "Đơn mua" } } }]);
  });

  it("shows the server detail when saving fails and marks edited columns", async () => {
    mockFetch((url, init) => init?.method === "PUT" ? json({ detail: "Mô tả quá dài" }, 400) : undefined);
    show({ ...schema, edited: { tables: [], columns: ["orders.id"] } });
    expect(within(row("id")).getByText("đã sửa")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Sửa id" }));
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    expect(await screen.findByText("Mô tả quá dài")).toBeInTheDocument();
  });

  it("uploads a catalog as multipart, reports skipped rows and shows 400 details", async () => {
    let fail = false;
    const fetchMock = mockFetch((url) => url.endsWith("/catalog") ? (fail ? json({ detail: "Thiếu cột bang" }, 400) : json({ applied_tables: 1, applied_columns: 3, skipped: [{ row: 4, reason: "Không có bảng" }, { row: 7, reason: "Không có cột" }] })) : undefined);
    const reload = show();
    const file = new File(["bang,y_nghia"], "catalog.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("Chọn file catalog"), { target: { files: [file] } });
    expect(await screen.findByText("Đã cập nhật 1 bảng, 3 trường.")).toBeInTheDocument();
    expect(screen.getByText("Bỏ qua 2 dòng")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Xem chi tiết" }));
    expect(screen.getByText("Dòng 4: Không có bảng")).toBeInTheDocument();
    const post = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/catalog"))!;
    expect(post[1]?.method).toBe("POST");
    expect(post[1]?.body).toBeInstanceOf(FormData);
    expect((post[1]?.body as FormData).get("file")).toBe(file);
    expect(reload).toHaveBeenCalled();
    fail = true;
    fireEvent.change(screen.getByLabelText("Chọn file catalog"), { target: { files: [file] } });
    expect(await screen.findByText("Thiếu cột bang")).toBeInTheDocument();
  });

  it("offers the template download link", () => {
    mockFetch(); show();
    const link = screen.getByRole("link", { name: /Tải file mẫu/ });
    expect(link).toHaveAttribute("href", "/api/workspaces/ws_x/catalog.csv");
    expect(link).toHaveAttribute("download");
  });

  it("keeps the sample workspace read-only", () => {
    mockFetch(); show({ ...schema, readonly: true });
    expect(screen.queryByText("Workspace mẫu chỉ đọc.")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Tải catalog lên" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sửa price" })).not.toBeInTheDocument();
    expect(screen.queryByText("Thao tác")).not.toBeInTheDocument();
    expect(document.querySelectorAll(".catalog-table thead th")).toHaveLength(5);
    expect(document.querySelectorAll(".cat-actions")).toHaveLength(0);
    fireEvent.click(screen.getByText("Giá bán của sản phẩm"));
    expect(screen.queryByLabelText("Ý nghĩa orders.price")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Quy tắc nghiệp vụ/ }));
    expect(screen.getByText("Doanh thu chỉ tính đơn đã giao")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Thêm quy tắc" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Xóa quy tắc 1" })).not.toBeInTheDocument();
  });

  it("adds, edits and deletes rules by sending the full list", async () => {
    const fetchMock = mockFetch();
    function Harness() {
      const [current, setCurrent] = React.useState(schema);
      return <CatalogScreen wid="ws_x" schema={current} onSchemaReload={() => {
        const last = putBodies(fetchMock).at(-1) as { conventions_vi: string[] };
        setCurrent((value) => ({ ...value, conventions_vi: last.conventions_vi }));
      }} />;
    }
    render(<Harness />);
    fireEvent.click(screen.getByRole("tab", { name: /Quy tắc nghiệp vụ/ }));
    expect(screen.getByText("Mỗi dòng một quy tắc, ví dụ: Doanh thu chỉ tính đơn đã giao.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Thêm quy tắc" }));
    fireEvent.change(screen.getByLabelText("Nội dung quy tắc"), { target: { value: "Bỏ đơn hủy" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    expect(await screen.findByText("Bỏ đơn hủy")).toBeInTheDocument();
    expect(putBodies(fetchMock).at(-1)).toEqual({ conventions_vi: ["Doanh thu chỉ tính đơn đã giao", "Bỏ đơn hủy"] });
    fireEvent.click(screen.getByRole("button", { name: "Sửa quy tắc 1" }));
    fireEvent.change(screen.getByLabelText("Nội dung quy tắc"), { target: { value: "Chỉ đơn đã giao" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
    expect(await screen.findByText("Chỉ đơn đã giao")).toBeInTheDocument();
    expect(putBodies(fetchMock).at(-1)).toEqual({ conventions_vi: ["Chỉ đơn đã giao", "Bỏ đơn hủy"] });
    fireEvent.click(screen.getByRole("button", { name: "Xóa quy tắc 2" }));
    await waitFor(() => expect(screen.queryByText("Bỏ đơn hủy")).not.toBeInTheDocument());
    expect(putBodies(fetchMock).at(-1)).toEqual({ conventions_vi: ["Chỉ đơn đã giao"] });
  });

  it("uploads rules and reports the counts", async () => {
    mockFetch((url) => url.endsWith("/rules") ? json({ added: 2, total: 3 }) : undefined);
    show();
    fireEvent.click(screen.getByRole("tab", { name: /Quy tắc nghiệp vụ/ }));
    fireEvent.change(screen.getByLabelText("Chọn file quy tắc"), { target: { files: [new File(["a\nb"], "r.txt")] } });
    expect(await screen.findByText("Đã thêm 2 quy tắc (tổng 3)")).toBeInTheDocument();
  });

  it("keeps general knowledge collapsed, loads the domain tier when opened and lists references", async () => {
    const fetchMock = mockFetch((url) => url.startsWith("/api/knowledge?tier=domain")
      ? json([{ id: "retail/revenue", title: "Doanh thu", body: "Dòng 1\nDòng 2", tags: [], pack: "retail", references: [{ title: "Nguồn A", url: "https://example.org/a", accessed: "2026-01-01" }] }]) : undefined);
    show();
    fireEvent.click(screen.getByRole("tab", { name: /Quy tắc nghiệp vụ/ }));
    const toggle = screen.getByRole("button", { name: /Tri thức chung \(tham khảo\)/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/api/knowledge"))).toBe(false);
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByText("Doanh thu")).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([url]) => String(url) === "/api/knowledge?tier=domain")).toBe(true);
    const link = screen.getByRole("link", { name: "Nguồn A" });
    expect(link).toHaveAttribute("href", "https://example.org/a");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noreferrer");
  });
});

describe("CatalogScreen field names (T25l)", () => {
  it("breaks long field names after underscores, never inside a word", () => {
    mockFetch();
    const long = { ...schema, tables: [{ ...schema.tables[0], columns: [{ name: "customer_zip_code_prefix", duckdb_type: "VARCHAR", kind: "str" as const, source: "none" as const, description_vi: "x" }] }] };
    show(long);
    const code = screen.getByText("customer_zip_code_prefix", { selector: "code" });
    expect(code.querySelectorAll("wbr")).toHaveLength(3);
    expect(code.textContent).toBe("customer_zip_code_prefix");
  });
});
