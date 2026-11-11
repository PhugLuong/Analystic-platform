import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Proposals, WorkspaceSchema } from "../api/types";
import { ProposalsPanel } from "./ProposalsPanel";

const proposals: Proposals = {
  created_at: new Date().toISOString(), model_id: "gpt-x",
  tables: [{ table: "orders", description_vi: "Đơn hàng của khách" }],
  columns: [
    { table: "orders", column: "id", description_vi: "Mã đơn hàng", concept: "" },
    { table: "orders", column: "status", description_vi: "Trạng thái đơn", concept: "trang_thai" },
  ],
  conventions: [
    { text: "Doanh thu chỉ tính đơn đã giao", reason: "đơn hủy không có doanh thu" },
    { text: "Bỏ qua đơn thử", reason: "dữ liệu kiểm thử" },
  ],
};
const schema = (readonly = false): WorkspaceSchema => ({
  workspace_id: "ws_x", dataset: "Shop", readonly, conventions_vi: [], edited: { tables: [], columns: [] },
  tables: [{ name: "orders", row_count: 2, description_vi: "", primary_key: [], columns: [
    { name: "id", duckdb_type: "BIGINT", kind: "num", description_vi: "Mã cũ" },
    { name: "status", duckdb_type: "VARCHAR", kind: "str", description_vi: "" },
  ] }],
  foreign_keys: [],
});
function json(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }
type Call = { url: string; method: string; body?: string };
function mockApi(opts: { existing?: Proposals | null; infer?: Response } = {}) {
  const calls: Call[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input); const method = init?.method ?? "GET"; calls.push({ url, method, body: init?.body as string | undefined });
    if (url.endsWith("/proposals") && method === "GET") return opts.existing ? json(opts.existing) : json({ detail: "Chưa có đề xuất" }, 404);
    if (url.endsWith("/infer")) return opts.infer ?? json(proposals);
    if (url.endsWith("/proposals/apply")) return json({ id: "ws_x" });
    if (url.endsWith("/proposals") && method === "DELETE") return new Response(null, { status: 204 });
    return json({}, 500);
  });
  return calls;
}

describe("ProposalsPanel", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("offers AI proposals on 404 and shows the list after inferring", async () => {
    const calls = mockApi();
    render(<ProposalsPanel wid="ws_x" schema={schema()} onSchemaReload={vi.fn()} />);
    expect(await screen.findByText("AI có thể đọc dữ liệu và đề xuất mô tả cho các cột")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Đề xuất bằng AI" }));
    expect(await screen.findByText("ĐỀ XUẤT CỦA AI")).toBeInTheDocument();
    expect(calls.some((call) => call.url.endsWith("/infer") && call.method === "POST")).toBe(true);
    expect(screen.getByText("Mã đơn hàng")).toBeInTheDocument();
    expect(screen.getByText("Mã cũ")).toBeInTheDocument();
  });

  it("selects descriptions by default but not rules, and counts the selection", async () => {
    mockApi({ existing: proposals });
    render(<ProposalsPanel wid="ws_x" schema={schema()} onSchemaReload={vi.fn()} />);
    expect(await screen.findByRole("button", { name: "Áp dụng mục đã chọn (3)" })).toBeEnabled();
    expect(screen.getByRole("checkbox", { name: "Chọn bảng orders" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Chọn cột orders.id" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Chọn quy tắc 1" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Chọn quy tắc 2" })).not.toBeChecked();
    expect(screen.getByText("Vì: đơn hủy không có doanh thu")).toBeInTheDocument();
  });

  it("applies only the selected items and then hides the block", async () => {
    const calls = mockApi({ existing: proposals });
    const reload = vi.fn();
    render(<ProposalsPanel wid="ws_x" schema={schema()} onSchemaReload={reload} />);
    await screen.findByText("ĐỀ XUẤT CỦA AI");
    fireEvent.click(screen.getByRole("checkbox", { name: "Chọn cột orders.id" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Chọn quy tắc 2" }));
    fireEvent.click(screen.getByRole("button", { name: "Áp dụng mục đã chọn (3)" }));
    await waitFor(() => expect(reload).toHaveBeenCalled());
    const apply = calls.find((call) => call.url.endsWith("/proposals/apply"));
    expect(JSON.parse(apply?.body ?? "{}")).toEqual({ tables: ["orders"], columns: ["orders.status"], conventions: [1] });
    await waitFor(() => expect(screen.queryByText("ĐỀ XUẤT CỦA AI")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Đề xuất bằng AI" })).toBeInTheDocument();
  });

  it("disables apply when nothing is selected", async () => {
    mockApi({ existing: proposals });
    render(<ProposalsPanel wid="ws_x" schema={schema()} onSchemaReload={vi.fn()} />);
    await screen.findByText("ĐỀ XUẤT CỦA AI");
    fireEvent.click(screen.getByRole("checkbox", { name: "Chọn bảng orders" }));
    fireEvent.click(screen.getAllByRole("button", { name: "Bỏ chọn tất cả" })[1]);
    expect(screen.getByRole("button", { name: "Áp dụng mục đã chọn (0)" })).toBeDisabled();
  });

  it("discards the proposals with DELETE", async () => {
    const calls = mockApi({ existing: proposals });
    const reload = vi.fn();
    render(<ProposalsPanel wid="ws_x" schema={schema()} onSchemaReload={reload} />);
    await screen.findByText("ĐỀ XUẤT CỦA AI");
    fireEvent.click(screen.getByRole("button", { name: "Bỏ đề xuất" }));
    await waitFor(() => expect(calls.some((call) => call.method === "DELETE")).toBe(true));
    await waitFor(() => expect(screen.queryByText("ĐỀ XUẤT CỦA AI")).not.toBeInTheDocument());
  });

  it("shows the server detail on a 502", async () => {
    mockApi({ infer: json({ detail: "Mô hình không phản hồi" }, 502) });
    render(<ProposalsPanel wid="ws_x" schema={schema()} onSchemaReload={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Đề xuất bằng AI" }));
    expect(await screen.findByText("Mô hình không phản hồi")).toBeInTheDocument();
  });

  it("explains an empty proposal", async () => {
    mockApi({ existing: { ...proposals, tables: [], columns: [], conventions: [] } });
    render(<ProposalsPanel wid="ws_x" schema={schema()} onSchemaReload={vi.fn()} />);
    expect(await screen.findByText("AI không có đề xuất mới: các trường đã được duyệt hoặc tự sửa")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bỏ đề xuất" })).toBeInTheDocument();
  });

  it("renders nothing for a sample workspace", () => {
    const calls = mockApi({ existing: proposals });
    const { container } = render(<ProposalsPanel wid="ws_x" schema={schema(true)} onSchemaReload={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
    expect(calls).toHaveLength(0);
  });
});
