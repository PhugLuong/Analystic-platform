import embed from "vega-embed";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ChartDataResponse, ResultRecord, WorkspaceSchema } from "../api/types";
import { ApiError, api } from "../api/client";
import { makeStore } from "../store";
import { bootstrapped, pageLoaded, sessionLoaded, viewResult, workspaceChanged } from "../store/appSlice";
import { DataScreen } from "./DataScreen";
import { displayEncoding, fieldsOf, titleOf } from "./ChartBuilder";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn(), width: vi.fn(() => 300) } })) }));

const columns = [
  { name: "danh_muc", duckdb_type: "VARCHAR", kind: "str" as const },
  { name: "gia", duckdb_type: "DOUBLE", kind: "num" as const },
];
const schema: WorkspaceSchema = {
  workspace_id: "ws_x", dataset: "Shop", readonly: false, conventions_vi: [], edited: { tables: [], columns: [] }, foreign_keys: [],
  tables: [{ name: "orders", row_count: 120, description_vi: "Đơn hàng", primary_key: [], columns }],
};
const grouped: ChartDataResponse = {
  columns: [{ name: "danh_muc", duckdb_type: "VARCHAR", kind: "str" }, { name: "tong_gia", duckdb_type: "DOUBLE", kind: "num" }],
  rows: [["a", 3], ["b", 5]], sql: "SELECT 1", sampled: false, truncated: false, row_count: 2,
};
const saved: ResultRecord = {
  id: "kq_9", parent_id: null, question: "Cột đứng: tong_gia theo danh_muc", model_id: "manual", created_at: "", status: "ok",
  tables_used: ["orders"], columns: grouped.columns, rows: grouped.rows, row_count: 2, truncated: false, ordered: true, sql: "SELECT 1",
  attempts: [], error: null, plan: null, warnings: [], timings_ms: {}, usage: {}, origin: "manual", sampled: false,
};
const existing: ResultRecord = { ...saved, id: "kq_1", question: "Số đơn", origin: undefined, model_id: "fake" };

function setup(results: ResultRecord[] = []) {
  const store = makeStore();
  store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
  store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 1, fake_llm: false }, schema, models: [] }));
  store.dispatch(sessionLoaded({ sid: "s1", results }));
  render(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={schema} onSchemaReload={vi.fn()} onSource={vi.fn()} onResult={vi.fn()} /></Provider>);
  return { store };
}
const toAnalysis = () => fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
async function openBar() {
  fireEvent.click(await screen.findByRole("button", { name: "Cột đứng" }));
  await waitFor(() => expect(within(screen.getByRole("group", { name: "Kênh y" })).getByText("gia")).toBeInTheDocument());
}

describe("fieldsOf and titleOf (T50d)", () => {
  const cols = [
    { name: "ngay", duckdb_type: "TIMESTAMP", kind: "time" as const },
    { name: "gia", duckdb_type: "DOUBLE", kind: "num" as const },
  ];
  const bar = { chartKind: "barV" as const, ordered: false, channels: { x: { field: "ngay", aggregate: "none" as const }, y: { field: "gia", aggregate: "sum" as const } } };

  it("sends time_unit (month by default, the chosen unit otherwise) only for a time dimension", () => {
    expect(fieldsOf(bar, cols)).toEqual([{ name: "ngay", aggregate: "none", time_unit: "month" }, { name: "gia", aggregate: "sum" }]);
    expect(fieldsOf(bar, cols, { x: "quarter" })[0]).toEqual({ name: "ngay", aggregate: "none", time_unit: "quarter" });
    expect(fieldsOf({ ...bar, chartKind: "table" }, cols)).toEqual([{ name: "ngay", aggregate: "none" }, { name: "gia", aggregate: "none" }]);
  });

  it("sends the row count as * with count, whatever aggregate the channel holds", () => {
    const count = { chartKind: "barV" as const, ordered: false, channels: { x: bar.channels.x, y: { field: "so_dong", aggregate: "none" as const } } };
    expect(fieldsOf(count, cols)[1]).toEqual({ name: "*", aggregate: "count" });
    const shown = displayEncoding(count, fieldsOf(count, cols), { ...grouped, columns: [grouped.columns[0], { name: "so_dong", duckdb_type: "BIGINT", kind: "num" }] }, cols);
    expect(shown.channels.y).toEqual({ field: "so_dong", aggregate: "none" });
  });

  it("names the unit in the title", () => {
    const shown = { ...bar, channels: { x: { field: "ngay", aggregate: "none" as const }, y: { field: "tong_gia", aggregate: "none" as const } } };
    const response = { ...grouped, columns: [{ name: "ngay", duckdb_type: "DATE", kind: "time" as const }, grouped.columns[1]] };
    expect(titleOf(shown, response, "orders", { x: "month" })).toBe("Cột đứng: tong_gia theo ngay (tháng)");
    expect(titleOf(shown, response, "orders", { x: "year" })).toBe("Cột đứng: tong_gia theo ngay (năm)");
    expect(titleOf(shown, response, "orders")).toBe("Cột đứng: tong_gia theo ngay");
  });
});

describe("manual chart flow (T50c)", () => {
  beforeEach(() => {
    vi.restoreAllMocks(); vi.mocked(embed).mockClear();
    vi.spyOn(api, "workspacePreview").mockResolvedValue({ name: "orders", row_count: 120, columns, rows: [["a", 1], ["a", 2], ["b", 3]] });
    vi.spyOn(api, "chartData").mockResolvedValue(grouped);
    vi.spyOn(api, "manualChart").mockResolvedValue(saved);
    vi.spyOn(api, "savePage").mockImplementation(async (_wid, body) => ({ ...body, updated_at: "now", items: body.items.map((item) => ({ ...item, missing: false, result: saved })) }));
  });

  it("shows the start page on an empty analysis tab: hint, divider, 6 groups and 17 kinds", () => {
    setup(); toAnalysis();
    expect(screen.getByText(/Đặt câu hỏi cho trợ lý ở khung bên phải/)).toBeInTheDocument();
    expect(screen.getByText("hoặc tự tạo biểu đồ")).toBeInTheDocument();
    const start = screen.getByRole("region", { name: "Tạo biểu đồ" });
    expect(within(start).getAllByRole("group")).toHaveLength(6);
    expect(within(start).getAllByRole("button")).toHaveLength(17);
    expect(screen.getByRole("tab", { name: "+ Biểu đồ mới" })).toBeInTheDocument();
  });

  it("opens the start page from the new-chart tab and from the toolbar button, keeping result tabs", async () => {
    const { store } = setup([existing]);
    store.dispatch(viewResult("kq_1"));
    expect(await screen.findByRole("tab", { name: /Số đơn/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "+ Biểu đồ mới" }));
    expect(screen.getByText("hoặc tự tạo biểu đồ")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Số đơn/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Số đơn/ }));
    expect(screen.queryByText("hoặc tự tạo biểu đồ")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Dữ liệu" }));
    fireEvent.click(screen.getByRole("button", { name: "Tạo biểu đồ" }));
    expect(screen.getByText("hoặc tự tạo biểu đồ")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Phân tích" })).toHaveAttribute("aria-selected", "true");
  });

  it("disables kinds no table can draw", () => {
    setup(); toAnalysis();
    const kind = screen.getByRole("button", { name: "Phân tán" });
    expect(kind).toHaveAttribute("aria-disabled", "true");
    expect(kind).toHaveAttribute("title", "Cần ít nhất 2 cột số");
    expect(screen.getByRole("button", { name: "Cột đứng" })).not.toHaveAttribute("aria-disabled");
  });

  const wait = (ms: number) => act(async () => { await new Promise((resolve) => setTimeout(resolve, ms)); });

  it("fills the channels, then calls chartData once, only after the 400 ms pause, with the right fields", async () => {
    setup(); toAnalysis();
    await openBar();
    expect(screen.getByRole("combobox", { name: "Bảng" })).toHaveValue("orders");
    expect(within(screen.getByRole("group", { name: "Kênh x" })).getByText("danh_muc")).toBeInTheDocument();
    expect(api.chartData).not.toHaveBeenCalled();
    await wait(250);
    expect(api.chartData).not.toHaveBeenCalled();
    await waitFor(() => expect(api.chartData).toHaveBeenCalledTimes(1));
    await wait(600);
    expect(api.chartData).toHaveBeenCalledTimes(1);
    expect(api.chartData).toHaveBeenCalledWith("ws_x", { table: "orders", fields: [{ name: "danh_muc", aggregate: "none" }, { name: "gia", aggregate: "sum" }] });
  });

  it("debounces two channel changes inside 400 ms into one call", async () => {
    setup(); toAnalysis();
    await openBar();
    const select = screen.getByRole("combobox", { name: "Gộp kênh y" });
    fireEvent.change(select, { target: { value: "mean" } });
    await wait(150);
    fireEvent.change(select, { target: { value: "max" } });
    expect(api.chartData).not.toHaveBeenCalled();
    await waitFor(() => expect(api.chartData).toHaveBeenCalledTimes(1));
    await wait(600);
    expect(api.chartData).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.chartData).mock.calls[0][1].fields[1]).toEqual({ name: "gia", aggregate: "max" });
  });

  it("draws with the returned alias and explains the grouping; a sampled raw chart says so", async () => {
    setup(); toAnalysis();
    await openBar();
    expect(await screen.findByText("Gộp trên toàn bảng · 2 nhóm", {}, { timeout: 3000 })).toBeInTheDocument();
    await waitFor(() => expect(embed).toHaveBeenCalled());
    const spec = JSON.stringify(vi.mocked(embed).mock.calls.at(-1)?.[1]);
    expect(spec).toContain("tong_gia");
    expect(spec).not.toContain('"field":"gia"');

    vi.mocked(api.chartData).mockResolvedValue({ columns: [{ name: "gia", duckdb_type: "DOUBLE", kind: "num" }], rows: [[1], [2]], sql: "SELECT 1", sampled: true, truncated: false, row_count: 5000 });
    fireEvent.click(screen.getByRole("button", { name: "Quay lại" }));
    fireEvent.click(screen.getByRole("button", { name: "Mật độ" }));
    expect(await screen.findByText("Mẫu ngẫu nhiên 5.000 / 120 dòng", {}, { timeout: 3000 })).toBeInTheDocument();
  });

  it("saves into the session with a generated title and the display encoding, then opens its tab", async () => {
    const { store } = setup(); toAnalysis();
    await openBar();
    const save = screen.getByRole("button", { name: "Lưu vào phiên" });
    await waitFor(() => expect(save).toBeEnabled(), { timeout: 3000 });
    fireEvent.click(save);
    await waitFor(() => expect(api.manualChart).toHaveBeenCalledTimes(1));
    const [sid, body] = vi.mocked(api.manualChart).mock.calls[0];
    expect(sid).toBe("s1");
    expect(body.title).toBe("Cột đứng: tong_gia theo danh_muc");
    expect(body.table).toBe("orders");
    expect(body.encoding.channels.y).toEqual({ field: "tong_gia", aggregate: "none" });
    expect(await screen.findByRole("tab", { name: /Cột đứng: tong_gia/ })).toBeInTheDocument();
    expect(store.getState().app.openTabs).toContain("kq_9");
    expect(store.getState().app.session.results.map((record) => record.id)).toContain("kq_9");
    expect(screen.queryByRole("region", { name: "Biểu đồ mới" })).not.toBeInTheDocument();
    expect(api.savePage).not.toHaveBeenCalled();
  });

  it("saves and adds to the overview page", async () => {
    const { store } = setup();
    store.dispatch(pageLoaded({ title: "Trang", subtitle: "", updated_at: null, items: [] }));
    toAnalysis();
    await openBar();
    const save = screen.getByRole("button", { name: "Lưu và thêm vào Tổng quan" });
    await waitFor(() => expect(save).toBeEnabled(), { timeout: 3000 });
    fireEvent.click(save);
    await waitFor(() => expect(api.savePage).toHaveBeenCalled());
    expect(vi.mocked(api.savePage).mock.calls.at(-1)?.[1].items.at(-1)).toMatchObject({ result_id: "kq_9", session_id: "s1" });
  });

  it("shows the API message when the preview fails", async () => {
    vi.mocked(api.chartData).mockRejectedValue(new ApiError(400, "Cột gia không có trong bảng"));
    setup(); toAnalysis();
    await openBar();
    expect(await screen.findByText("Cột gia không có trong bảng", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lưu vào phiên" })).toBeDisabled();
  });
});
