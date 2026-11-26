import embed from "vega-embed";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ChartDataResponse, ResultRecord, WorkspaceSchema } from "../api/types";
import { ApiError, api } from "../api/client";
import { CHART_GROUPS } from "../chart/chartTypes";
import { makeStore } from "../store";
import { bootstrapped, pageLoaded, sessionLoaded, viewResult, workspaceChanged } from "../store/appSlice";
import { DataScreen } from "./DataScreen";
import { displayEncoding, fieldsOf, titleOf } from "./ChartBuilder";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn(), width: vi.fn(() => 300) } })) }));

const customerColumns = [
  { name: "customer_id", duckdb_type: "VARCHAR", kind: "str" as const },
  { name: "customer_state", duckdb_type: "VARCHAR", kind: "str" as const },
];
const itemColumns = [
  { name: "order_id", duckdb_type: "VARCHAR", kind: "str" as const },
  { name: "price", duckdb_type: "DOUBLE", kind: "num" as const },
  { name: "shipped", duckdb_type: "TIMESTAMP", kind: "time" as const },
];
const schema: WorkspaceSchema = {
  workspace_id: "ws_x", dataset: "Shop", readonly: false, conventions_vi: [], edited: { tables: [], columns: [] }, foreign_keys: [],
  tables: [
    { name: "customers", row_count: 40, description_vi: "Khách hàng", primary_key: [], columns: customerColumns },
    { name: "order_items", row_count: 120, description_vi: "Dòng đơn hàng", primary_key: [], columns: itemColumns },
  ],
};
const grouped: ChartDataResponse = {
  columns: [{ name: "customer_state", duckdb_type: "VARCHAR", kind: "str" }, { name: "tong_price", duckdb_type: "DOUBLE", kind: "num" }],
  rows: [["SP", 3], ["RJ", 5]], sql: "SELECT 1", sampled: false, truncated: false, row_count: 2, fanout: false,
  fields: [
    { table: "customers", name: "customer_state", aggregate: "none", time_unit: "none", alias: "customer_state" },
    { table: "order_items", name: "price", aggregate: "sum", time_unit: "none", alias: "tong_price" },
  ],
};
const saved: ResultRecord = {
  id: "kq_9", parent_id: null, question: "Cột đứng: tong_price theo customer_state", model_id: "manual", created_at: "", status: "ok",
  tables_used: ["order_items", "customers"], columns: grouped.columns, rows: grouped.rows, row_count: 2, truncated: false, ordered: true, sql: "SELECT 1",
  attempts: [], error: null, plan: null, warnings: [], timings_ms: {}, usage: {}, origin: "manual", sampled: false,
};
const existing: ResultRecord = { ...saved, id: "kq_1", question: "Số đơn", origin: undefined, model_id: "fake" };

function setup(results: ResultRecord[] = []) {
  const store = makeStore();
  store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
  store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 2, fake_llm: false }, schema, models: [] }));
  store.dispatch(sessionLoaded({ sid: "s1", results }));
  render(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={schema} onSchemaReload={vi.fn()} onSource={vi.fn()} onResult={vi.fn()} /></Provider>);
  return { store };
}
const toAnalysis = () => fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
const channel = (name: string) => screen.getByRole("group", { name: `Kênh ${name}` });
const drop = (name: string, field: string) => fireEvent.drop(channel(name), { dataTransfer: { getData: () => field } });
async function openBar() {
  fireEvent.click(await screen.findByRole("button", { name: "Cột đứng" }));
  const builder = await screen.findByRole("region", { name: "Biểu đồ mới" });
  // The table of the Data tab (here the first) is open; open the second one too.
  fireEvent.click(within(builder).getByRole("button", { name: "order_items" }));
}
async function drawBar() {
  await openBar();
  drop("x", "customers.customer_state");
  drop("y", "order_items.price");
}

describe("fieldsOf and titleOf (T50d, T51b)", () => {
  const cols = [
    { name: "orders.ngay", duckdb_type: "TIMESTAMP", kind: "time" as const },
    { name: "order_items.gia", duckdb_type: "DOUBLE", kind: "num" as const },
  ];
  const bar = { chartKind: "barV" as const, ordered: false, channels: { x: { field: "orders.ngay", aggregate: "none" as const }, y: { field: "order_items.gia", aggregate: "sum" as const } } };

  it("sends the table of every field and time_unit (month by default, the chosen unit otherwise) only for a time dimension", () => {
    expect(fieldsOf(bar, cols)).toEqual([
      { table: "orders", name: "ngay", aggregate: "none", time_unit: "month" },
      { table: "order_items", name: "gia", aggregate: "sum", time_unit: "none" },
    ]);
    expect(fieldsOf(bar, cols, { x: "quarter" })[0]).toEqual({ table: "orders", name: "ngay", aggregate: "none", time_unit: "quarter" });
    expect(fieldsOf({ ...bar, chartKind: "table" }, cols)).toEqual([
      { table: "orders", name: "ngay", aggregate: "none", time_unit: "none" },
      { table: "order_items", name: "gia", aggregate: "none", time_unit: "none" },
    ]);
  });

  it("splits at the first dot only", () => {
    const dotted = { chartKind: "histogram" as const, ordered: false, channels: { x: { field: "orders.a.b", aggregate: "none" as const } } };
    expect(fieldsOf(dotted, [{ name: "orders.a.b", duckdb_type: "DOUBLE", kind: "num" }])).toEqual([{ table: "orders", name: "a.b", aggregate: "none", time_unit: "none" }]);
  });

  it("sends the row count as * with count and no table, whatever aggregate the channel holds", () => {
    const count = { chartKind: "barV" as const, ordered: false, channels: { x: bar.channels.x, y: { field: "so_dong", aggregate: "none" as const } } };
    expect(fieldsOf(count, cols)[1]).toEqual({ name: "*", aggregate: "count" });
    const response = { ...grouped, columns: [grouped.columns[0], { name: "so_dong", duckdb_type: "BIGINT", kind: "num" as const }],
      fields: [{ table: "orders", name: "ngay", aggregate: "none" as const, time_unit: "month" as const, alias: "ngay" }, { table: "orders", name: "*", aggregate: "count" as const, time_unit: "none" as const, alias: "so_dong" }] };
    expect(displayEncoding(count, fieldsOf(count, cols), response, cols).channels.y).toEqual({ field: "so_dong", aggregate: "none" });
  });

  it("takes the aliases from the response fields, not from a name worked out here", () => {
    const response = { ...grouped, fields: [
      { table: "orders", name: "ngay", aggregate: "none" as const, time_unit: "month" as const, alias: "orders_ngay" },
      { table: "order_items", name: "gia", aggregate: "sum" as const, time_unit: "none" as const, alias: "dem_gia_" },
    ] };
    const shown = displayEncoding(bar, fieldsOf(bar, cols), response, cols);
    expect(shown.channels).toEqual({ x: { field: "orders_ngay", aggregate: "none" }, y: { field: "dem_gia_", aggregate: "none" } });
  });

  it("names the unit in the title", () => {
    const shown = { ...bar, channels: { x: { field: "ngay", aggregate: "none" as const }, y: { field: "tong_gia", aggregate: "none" as const } } };
    const response = { ...grouped, columns: [{ name: "ngay", duckdb_type: "DATE", kind: "time" as const }, { name: "tong_gia", duckdb_type: "DOUBLE", kind: "num" as const }] };
    expect(titleOf(shown, response, "orders", { x: "month" })).toBe("Cột đứng: tong_gia theo ngay (tháng)");
    expect(titleOf(shown, response, "orders", { x: "year" })).toBe("Cột đứng: tong_gia theo ngay (năm)");
    expect(titleOf(shown, response, "orders")).toBe("Cột đứng: tong_gia theo ngay");
  });
});

describe("manual chart flow (T50c, T51b)", () => {
  beforeEach(() => {
    vi.restoreAllMocks(); vi.mocked(embed).mockClear();
    vi.spyOn(api, "chartData").mockResolvedValue(grouped);
    vi.spyOn(api, "manualChart").mockResolvedValue(saved);
    vi.spyOn(api, "savePageById").mockImplementation(async (_wid, pid, body) => ({ ...body, id: pid, updated_at: "now", items: body.items.map((item) => ({ ...item, missing: false, result: saved })) }));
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

  it("lays the builder out in three areas: the kinds, the preview and the data pane with every table; no table select", async () => {
    setup(); toAnalysis();
    await openBar();
    const builder = screen.getByRole("region", { name: "Biểu đồ mới" });
    expect(screen.getByRole("heading", { name: "Biểu đồ mới · Cột đứng" })).toBeInTheDocument();
    expect(within(builder).queryByRole("combobox", { name: "Bảng" })).not.toBeInTheDocument();
    const groups = CHART_GROUPS.map((group) => within(builder).getByRole("group", { name: group.label }));
    expect(groups.map((group) => within(group).getAllByRole("button").length)).toEqual(CHART_GROUPS.map((group) => group.kinds.length));
    expect(groups.flatMap((group) => within(group).getAllByRole("button"))).toHaveLength(17);
    expect(within(builder).getByRole("button", { name: "Cột đứng" })).toHaveAttribute("aria-pressed", "true");
    const pane = within(builder).getByRole("complementary", { name: "Dữ liệu" });
    expect(within(pane).getByRole("button", { name: "customers" })).toBeInTheDocument();
    expect(within(pane).getByRole("button", { name: "order_items" })).toBeInTheDocument();
    expect(within(pane).queryByRole("button", { name: "Thêm bảng" })).not.toBeInTheDocument();
    expect(within(pane).queryByRole("button", { name: "Thu gọn ngăn dữ liệu" })).not.toBeInTheDocument();
    expect(within(pane).getByRole("button", { name: "Trường Số dòng" })).toBeInTheDocument();
    expect(within(builder).queryByRole("heading", { name: "LOẠI BIỂU ĐỒ" })).not.toBeInTheDocument();
    expect(within(builder).queryByRole("heading", { name: "TRƯỜNG" })).not.toBeInTheDocument();
    expect(within(builder).getByRole("button", { name: "Lưu vào phiên" })).toBeDisabled();
  });

  it("opens with no channel filled: no chartData call and the hint", async () => {
    setup(); toAnalysis();
    await openBar();
    for (const name of ["x", "y", "màu"]) expect(within(channel(name)).getByText("thả trường vào đây")).toBeInTheDocument();
    expect(screen.getByText("Kéo cột từ ngăn Dữ liệu bên phải vào các kênh có dấu * để vẽ biểu đồ")).toBeInTheDocument();
    await wait(600);
    expect(api.chartData).not.toHaveBeenCalled();
  });

  it("drops columns of two tables, sums the number, and calls chartData once, only after the 400 ms pause, with the table of each field", async () => {
    setup(); toAnalysis();
    await drawBar();
    expect(within(screen.getByRole("group", { name: "Kênh y" })).getByRole("combobox", { name: "Gộp kênh y" })).toHaveValue("sum");
    expect(api.chartData).not.toHaveBeenCalled();
    await wait(250);
    expect(api.chartData).not.toHaveBeenCalled();
    await waitFor(() => expect(api.chartData).toHaveBeenCalledTimes(1));
    await wait(600);
    expect(api.chartData).toHaveBeenCalledTimes(1);
    expect(api.chartData).toHaveBeenCalledWith("ws_x", { fields: [
      { table: "customers", name: "customer_state", aggregate: "none", time_unit: "none" },
      { table: "order_items", name: "price", aggregate: "sum", time_unit: "none" },
    ] });
  });

  it("shows the column in bold with its table after it", async () => {
    setup(); toAnalysis();
    await drawBar();
    const name = within(channel("y")).getByTitle("order_items.price");
    expect(name).toHaveTextContent("price · order_items");
    expect(name.querySelector("strong")).toHaveTextContent("price");
  });

  it("assigns a column from its menu in the data pane", async () => {
    setup(); toAnalysis();
    await openBar();
    fireEvent.click(screen.getByRole("button", { name: "Trường price của bảng order_items" }));
    const menu = screen.getByRole("menu", { name: "Gán trường price của bảng order_items" });
    expect(within(menu).getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["y"]);
    fireEvent.click(within(menu).getByRole("menuitem", { name: "y" }));
    expect(within(channel("y")).getByTitle("order_items.price")).toBeInTheDocument();
    expect(within(channel("y")).getByRole("combobox", { name: "Gộp kênh y" })).toHaveValue("sum");
    fireEvent.click(screen.getByRole("button", { name: "Trường Số dòng" }));
    fireEvent.click(within(screen.getByRole("menu", { name: "Gán trường Số dòng" })).getByRole("menuitem", { name: "y" }));
    expect(within(channel("y")).getByText("Số dòng")).toBeInTheDocument();
  });

  it("drags a column out of the data pane as table.column and the row count as *", async () => {
    setup(); toAnalysis();
    await openBar();
    const setData = vi.fn();
    fireEvent.dragStart(screen.getByRole("button", { name: "Trường customer_state của bảng customers" }), { dataTransfer: { setData, effectAllowed: "" } });
    expect(setData).toHaveBeenCalledWith("text/plain", "customers.customer_state");
    fireEvent.dragStart(screen.getByRole("button", { name: "Trường Số dòng" }), { dataTransfer: { setData, effectAllowed: "" } });
    expect(setData).toHaveBeenLastCalledWith("text/plain", "*");
    drop("y", "*");
    expect(within(channel("y")).getByText("Số dòng")).toBeInTheDocument();
  });

  it("keeps y and drops x when the kind changes to pie, and fills nothing", async () => {
    setup(); toAnalysis();
    await drawBar();
    fireEvent.click(screen.getByRole("button", { name: "Tròn" }));
    expect(screen.getByRole("heading", { name: "Biểu đồ mới · Tròn" })).toBeInTheDocument();
    expect(within(channel("y")).getByTitle("order_items.price")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Kênh x" })).not.toBeInTheDocument();
    expect(within(channel("màu")).getByText("thả trường vào đây")).toBeInTheDocument();
  });

  it("draws with the returned alias and explains the grouping; a sampled raw chart says so", async () => {
    setup(); toAnalysis();
    await drawBar();
    expect(await screen.findByText("Gộp trên toàn bảng · 2 nhóm", {}, { timeout: 3000 })).toBeInTheDocument();
    await waitFor(() => expect(embed).toHaveBeenCalled());
    const spec = JSON.stringify(vi.mocked(embed).mock.calls.at(-1)?.[1]);
    expect(spec).toContain("tong_price");
    expect(spec).not.toContain('"field":"price"');
    expect(screen.queryByText(/số liệu có thể bị nhân lên/)).not.toBeInTheDocument();

    vi.mocked(api.chartData).mockResolvedValue({ columns: [{ name: "price", duckdb_type: "DOUBLE", kind: "num" }], rows: [[1], [2]], sql: "SELECT 1", sampled: true, truncated: false, row_count: 5000, fanout: false,
      fields: [{ table: "order_items", name: "price", aggregate: "none", time_unit: "none", alias: "price" }] });
    fireEvent.click(screen.getByRole("button", { name: "Mật độ" }));
    drop("x", "order_items.price");
    expect(await screen.findByText("Mẫu ngẫu nhiên 5.000 / 120 dòng", {}, { timeout: 3000 })).toBeInTheDocument();
  });

  it("uses the alias of the response when a column name clashes", async () => {
    vi.mocked(api.chartData).mockResolvedValue({ ...grouped, columns: [{ name: "customers_customer_state", duckdb_type: "VARCHAR", kind: "str" }, grouped.columns[1]],
      fields: [{ ...grouped.fields[0], alias: "customers_customer_state" }, grouped.fields[1]] });
    setup(); toAnalysis();
    await drawBar();
    await waitFor(() => expect(embed).toHaveBeenCalled(), { timeout: 3000 });
    expect(JSON.stringify(vi.mocked(embed).mock.calls.at(-1)?.[1])).toContain("customers_customer_state");
  });

  it("warns when the join may multiply the figures", async () => {
    vi.mocked(api.chartData).mockResolvedValue({ ...grouped, fanout: true });
    setup(); toAnalysis();
    await drawBar();
    expect(await screen.findByText("Có nối từ bảng một sang bảng nhiều nên số liệu có thể bị nhân lên. Hãy kiểm tra lại cách chọn trường.", {}, { timeout: 3000 })).toHaveClass("notice", "warning");
  });

  it("debounces two channel changes inside 400 ms into one call", async () => {
    setup(); toAnalysis();
    await drawBar();
    const select = screen.getByRole("combobox", { name: "Gộp kênh y" });
    fireEvent.change(select, { target: { value: "mean" } });
    await wait(150);
    fireEvent.change(select, { target: { value: "max" } });
    expect(api.chartData).not.toHaveBeenCalled();
    await waitFor(() => expect(api.chartData).toHaveBeenCalledTimes(1));
    await wait(600);
    expect(api.chartData).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.chartData).mock.calls[0][1].fields[1]).toEqual({ table: "order_items", name: "price", aggregate: "max", time_unit: "none" });
  });

  it("saves into the session with a generated title, the fields with their tables and the display encoding, then opens its tab", async () => {
    const { store } = setup(); toAnalysis();
    await drawBar();
    const save = screen.getByRole("button", { name: "Lưu vào phiên" });
    await waitFor(() => expect(save).toBeEnabled(), { timeout: 3000 });
    fireEvent.click(save);
    await waitFor(() => expect(api.manualChart).toHaveBeenCalledTimes(1));
    const [sid, body] = vi.mocked(api.manualChart).mock.calls[0];
    expect(sid).toBe("s1");
    expect(body.title).toBe("Cột đứng: tong_price theo customer_state");
    expect(body.table).toBeUndefined();
    expect(body.fields).toEqual([
      { table: "customers", name: "customer_state", aggregate: "none", time_unit: "none" },
      { table: "order_items", name: "price", aggregate: "sum", time_unit: "none" },
    ]);
    expect(body.encoding.channels.y).toEqual({ field: "tong_price", aggregate: "none" });
    expect(await screen.findByRole("tab", { name: /Cột đứng: tong_price/ })).toBeInTheDocument();
    expect(store.getState().app.openTabs).toContain("kq_9");
    expect(store.getState().app.session.results.map((record) => record.id)).toContain("kq_9");
    expect(screen.queryByRole("region", { name: "Biểu đồ mới" })).not.toBeInTheDocument();
    expect(api.savePageById).not.toHaveBeenCalled();
  });

  it("saves and adds to the overview page", async () => {
    const { store } = setup();
    store.dispatch(pageLoaded({ id: "p1", title: "Trang", subtitle: "", updated_at: null, items: [] }));
    toAnalysis();
    await drawBar();
    const save = screen.getByRole("button", { name: "Lưu và thêm vào Tổng quan" });
    await waitFor(() => expect(save).toBeEnabled(), { timeout: 3000 });
    fireEvent.click(save);
    await waitFor(() => expect(api.savePageById).toHaveBeenCalled());
    expect(vi.mocked(api.savePageById).mock.calls.at(-1)?.[2].items.at(-1)).toMatchObject({ result_id: "kq_9", session_id: "s1" });
  });

  it("shows the API message when the preview fails", async () => {
    vi.mocked(api.chartData).mockRejectedValue(new ApiError(400, "Cột price không có trong bảng"));
    setup(); toAnalysis();
    await drawBar();
    expect(await screen.findByText("Cột price không có trong bảng", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lưu vào phiên" })).toBeDisabled();
  });
});
