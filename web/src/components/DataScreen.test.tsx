import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ResultRecord, WorkspaceSchema } from "../api/types";
import { makeStore } from "../store";
import { bootstrapped, eventReceived, pageLoaded, questionStarted, sessionLoaded, viewResult, workspaceChanged } from "../store/appSlice";
import { ApiError, api } from "../api/client";
import { DataScreen } from "./DataScreen";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn() } })) }));

const columns = [
  { name: "id", duckdb_type: "BIGINT", kind: "num" as const, description_vi: "Mã" },
  { name: "name", duckdb_type: "VARCHAR", kind: "str" as const, description_vi: "Tên" },
];
const schema: WorkspaceSchema = {
  workspace_id: "ws_x", dataset: "Shop", readonly: false, conventions_vi: [], edited: { tables: [], columns: [] }, foreign_keys: [],
  tables: [
    { name: "orders", row_count: 120, description_vi: "Đơn hàng", primary_key: ["id"], columns },
    { name: "items", row_count: 2, description_vi: "Dòng đơn hàng", primary_key: ["id"], columns },
  ],
};
const result = (overrides: Partial<ResultRecord> = {}): ResultRecord => ({
  id: "kq_1", parent_id: null, question: "Số đơn theo trạng thái", model_id: "fake", created_at: "", status: "ok",
  tables_used: ["orders"], columns: [{ name: "so_don", duckdb_type: "BIGINT", kind: "num", computed: true }], rows: [[42]],
  row_count: 1, truncated: false, ordered: true, sql: "SELECT COUNT(*) FROM orders", attempts: [], error: null,
  plan: null, warnings: [], timings_ms: {}, usage: {}, ...overrides,
});

function setup(origin: "upload" | "sample" = "upload", onSchemaReload = vi.fn()) {
  const store = makeStore();
  store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin }));
  store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 2, fake_llm: false }, schema, models: [] }));
  const onSource = vi.fn(); const onResult = vi.fn();
  const view = render(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={schema} onSchemaReload={onSchemaReload} onSource={onSource} onResult={onResult} /></Provider>);
  return { store, onSource, onResult, onSchemaReload, ...view };
}

describe("DataScreen", () => {
  afterEach(() => vi.useRealTimers());
  beforeEach(() => {
    vi.restoreAllMocks(); localStorage.clear();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ name: "orders", row_count: 120, columns, rows: [] }), { headers: { "Content-Type": "application/json" } }));
  });

  it("starts on data, follows result views and running questions, without changing view on a manual tab click", async () => {
    const { store } = setup();
    const dataTab = screen.getByRole("tab", { name: "Dữ liệu" });
    const analysisTab = screen.getByRole("tab", { name: "Phân tích" });
    expect(dataTab).toHaveAttribute("aria-selected", "true");

    store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
    store.dispatch(viewResult("kq_1"));
    await waitFor(() => expect(analysisTab).toHaveAttribute("aria-selected", "true"));

    fireEvent.click(dataTab);
    expect(store.getState().app.view).toEqual({ kind: "result", id: "kq_1" });
    expect(dataTab).toHaveAttribute("aria-selected", "true");

    store.dispatch(questionStarted("Câu hỏi mới"));
    await waitFor(() => expect(analysisTab).toHaveAttribute("aria-selected", "true"));
  });

  it("has no question results, row/column counts or table chips on the data tab", () => {
    const { container } = setup();
    expect(screen.queryByText("Kết quả từ câu hỏi")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/dòng\s*×|\bcột\b/);
    expect(document.body.textContent).not.toMatch(/120/);
    expect(container.querySelector(".table-chips")).toBeNull();
    expect(screen.queryByRole("button", { name: /luồng dữ liệu/ })).not.toBeInTheDocument();
  });

  it("lists tables in the data pane, selects one and expands its columns", () => {
    const { store, onSource } = setup();
    const pane = screen.getByRole("complementary", { name: "Dữ liệu" });
    expect(within(pane).getByRole("button", { name: "orders" })).toHaveAttribute("aria-current", "true");
    fireEvent.click(within(pane).getByRole("button", { name: "items" }));
    expect(store.getState().app.view).toEqual({ kind: "source", table: "items" });
    expect(onSource).toHaveBeenCalledWith("items");
    expect(within(pane).getByRole("button", { name: "items" })).toHaveAttribute("aria-current", "true");
    expect(within(pane).queryByRole("button", { name: "Aaname" })).not.toBeInTheDocument();
    fireEvent.click(within(pane).getByRole("button", { name: "Mở cột của items" }));
    expect(within(pane).getByRole("button", { name: "#id" })).toBeInTheDocument();
    expect(within(pane).getByRole("button", { name: "Aaname" })).toBeInTheDocument();
  });

  it("filters tables and columns ignoring Vietnamese diacritics", () => {
    const store = makeStore();
    store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
    const vn: WorkspaceSchema = { ...schema, tables: [
      { name: "khach_hang", row_count: 1, description_vi: "", primary_key: [], columns: [{ name: "mã", duckdb_type: "BIGINT", kind: "num" as const }] },
      { name: "don_hang", row_count: 1, description_vi: "", primary_key: [], columns: [{ name: "khách", duckdb_type: "VARCHAR", kind: "str" as const }, { name: "tien", duckdb_type: "BIGINT", kind: "num" as const }] },
    ] };
    store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 2, fake_llm: false }, schema: vn, models: [] }));
    render(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={vn} onSchemaReload={vi.fn()} onSource={vi.fn()} onResult={vi.fn()} /></Provider>);
    const pane = screen.getByRole("complementary", { name: "Dữ liệu" });
    fireEvent.change(within(pane).getByRole("searchbox", { name: "Tìm" }), { target: { value: "KHACH" } });
    expect(within(pane).getByRole("button", { name: "khach_hang" })).toBeInTheDocument();
    expect(within(pane).getByRole("button", { name: "don_hang" })).toBeInTheDocument();
    expect(within(pane).getByRole("button", { name: "Aakhách" })).toBeInTheDocument();
    expect(within(pane).queryByRole("button", { name: "#tien" })).not.toBeInTheDocument();
    fireEvent.change(within(pane).getByRole("searchbox", { name: "Tìm" }), { target: { value: "zzz" } });
    expect(within(pane).queryByRole("button", { name: "khach_hang" })).not.toBeInTheDocument();
  });

  it("clicking a column of another table views that table", () => {
    const { store, onSource } = setup();
    const pane = screen.getByRole("complementary", { name: "Dữ liệu" });
    fireEvent.click(within(pane).getByRole("button", { name: "Mở cột của items" }));
    fireEvent.click(within(pane).getByRole("button", { name: "Aaname" }));
    expect(store.getState().app.view).toEqual({ kind: "source", table: "items" });
    expect(onSource).toHaveBeenCalledWith("items");
  });

  it("remembers the collapsed data pane and shows it only on the data tab", () => {
    const { unmount } = setup();
    fireEvent.click(screen.getByRole("button", { name: "Thu gọn ngăn dữ liệu" }));
    expect(localStorage.getItem("viqa.data-pane-collapsed")).toBe("1");
    expect(screen.queryByRole("button", { name: "orders" })).not.toBeInTheDocument();
    unmount();
    setup();
    expect(screen.queryByRole("searchbox", { name: "Tìm" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mở ngăn dữ liệu" }));
    expect(localStorage.getItem("viqa.data-pane-collapsed")).toBe("");
    expect(screen.getByRole("searchbox", { name: "Tìm" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    expect(screen.queryByRole("complementary", { name: "Dữ liệu" })).not.toBeInTheDocument();
  });

  it("offers an add-table button on the Data tab and the pane head, without the old footer link (T49)", () => {
    const { unmount } = setup("upload");
    expect(screen.getAllByRole("button", { name: "Thêm bảng" })).toHaveLength(2);
    expect(screen.queryByRole("link", { name: "Thêm dữ liệu" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    expect(screen.queryByRole("button", { name: "Thêm bảng" })).not.toBeInTheDocument();
    unmount();
    setup("sample");
    expect(screen.getAllByRole("button", { name: "Thêm bảng" })).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /Tùy chọn bảng/ })).not.toBeInTheDocument();
  });

  it("opens the loader dialog for an upload workspace, closes it with Esc or Hủy", () => {
    setup("upload");
    fireEvent.click(screen.getAllByRole("button", { name: "Thêm bảng" })[0]);
    const dialog = screen.getByRole("dialog", { name: "Thêm bảng" });
    expect(within(dialog).getByLabelText("Chọn file")).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Thêm bảng" })[1]);
    fireEvent.click(within(screen.getByRole("dialog", { name: "Thêm bảng" })).getByRole("button", { name: "Hủy" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("reloads the schema and selects the new table after a successful add", async () => {
    const { store, onSchemaReload, onSource } = setup("upload");
    fireEvent.click(screen.getAllByRole("button", { name: "Thêm bảng" })[0]);
    const dialog = screen.getByRole("dialog", { name: "Thêm bảng" });
    vi.mocked(globalThis.fetch).mockResolvedValue(new Response(JSON.stringify({ tables: [{ name: "orders" }, { name: "items" }, { name: "payments" }] }), { status: 201, headers: { "Content-Type": "application/json" } }));
    fireEvent.change(within(dialog).getByLabelText("Chọn file"), { target: { files: [new File(["a,b\n1,2"], "payments.csv")] } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Thêm bảng" }));
    await waitFor(() => expect(onSchemaReload).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(store.getState().app.view).toEqual({ kind: "source", table: "payments" });
    expect(onSource).toHaveBeenCalledWith("payments");
    expect(window.location.hash).not.toMatch(/model|catalog/);
  });

  it("explains that a sample workspace is read-only and links to the new-workspace page", () => {
    setup("sample");
    fireEvent.click(screen.getAllByRole("button", { name: "Thêm bảng" })[0]);
    const dialog = screen.getByRole("dialog", { name: "Thêm bảng" });
    expect(within(dialog).getByText("Workspace mẫu chỉ đọc nên không thêm bảng được. Hãy tạo workspace mới từ dữ liệu của bạn.")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Tạo workspace mới" })).toHaveAttribute("href", "#/new");
    expect(within(dialog).queryByLabelText("Chọn file")).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Đóng" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens one tab per viewed result, switches between them and closes the active tab (T25l)", async () => {
    const first = result({ id: "kq_1" });
    const second = result({ id: "kq_2", question: "Doanh thu theo tháng" });
    const { store, container } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [first, second] }));
    store.dispatch(viewResult("kq_1"));
    store.dispatch(viewResult("kq_2"));

    const strip = await screen.findByRole("tablist", { name: "Kết quả đang mở" });
    // Two result tabs plus the permanent "+ Biểu đồ mới" tab (T50c).
    expect(within(strip).getAllByRole("tab")).toHaveLength(3);
    expect(screen.queryByText(/Câu \d+ \/ \d+/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Câu sau" })).not.toBeInTheDocument();
    await waitFor(() => expect(container.querySelector(".analysis-block")).toHaveAttribute("id", "block-kq_2"));

    fireEvent.click(within(strip).getByRole("tab", { name: /Số đơn theo trạng thái/ }));
    await waitFor(() => expect(container.querySelector(".analysis-block")).toHaveAttribute("id", "block-kq_1"));
    expect(store.getState().app.view).toEqual({ kind: "result", id: "kq_1" });

    fireEvent.click(screen.getByRole("button", { name: "Đóng kq_1" }));
    expect(within(strip).getAllByRole("tab")).toHaveLength(2);
    await waitFor(() => expect(container.querySelector(".analysis-block")).toHaveAttribute("id", "block-kq_2"));
    expect(store.getState().app.view).toEqual({ kind: "result", id: "kq_2" });

    fireEvent.click(screen.getByRole("button", { name: "Đóng kq_2" }));
    expect(screen.getByText("hoặc tự tạo biểu đồ")).toBeInTheDocument();
    expect(container.querySelector(".analysis-block")).not.toBeInTheDocument();
  });

  it("shortens long questions to 28 characters with an ellipsis on the tab", async () => {
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({ question: "A".repeat(40) })] }));
    store.dispatch(viewResult("kq_1"));
    const tab = await screen.findByRole("tab", { name: `${"A".repeat(28)}…` });
    expect(tab).toHaveAttribute("title", "A".repeat(40));
  });

  it("closes chart customization when switching to another tab", async () => {
    const { store, container } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({ id: "kq_1" }), result({ id: "kq_2", question: "Doanh thu theo tháng" })] }));
    store.dispatch(viewResult("kq_1"));
    store.dispatch(viewResult("kq_2"));
    const toggle = await screen.findByRole("button", { name: "Tùy chỉnh biểu đồ" });
    expect(container.querySelector(".encoding")).not.toBeInTheDocument();
    fireEvent.click(toggle);
    expect(container.querySelector(".encoding-drawer .encoding")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tùy chỉnh biểu đồ" })).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByRole("tab", { name: /Số đơn theo trạng thái/ }));
    await waitFor(() => expect(container.querySelector(".analysis-block")).toHaveAttribute("id", "block-kq_1"));
    expect(container.querySelector(".encoding")).not.toBeInTheDocument();
  });

  it("opens the SQL pane with SqlView and the key facts, and shows no facts box above the chart", async () => {
    const { store, container } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({ facts: ["Doanh thu đạt 42 triệu"], insight: "Nhận xét dài", insight_source: "facts", sql: "SELECT COUNT(*) FROM orders" })] }));
    store.dispatch(viewResult("kq_1"));
    await waitFor(() => expect(container.querySelector(".kpi")).toHaveTextContent("42"));
    expect(screen.queryByText("Số liệu chính")).not.toBeInTheDocument();
    expect(container.querySelector(".insight-text")).not.toBeInTheDocument();
    expect(container.querySelector(".sql-pane")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "SQL" }));
    const pane = container.querySelector<HTMLElement>(".sql-pane")!;
    expect(pane).toBeInTheDocument();
    expect(pane.querySelector(".sql-view")).toBeInTheDocument();
    expect(within(pane).getByText("SELECT COUNT(*) FROM orders")).toBeInTheDocument();
    expect(within(pane).getByText("Số liệu chính")).toBeInTheDocument();
    expect(within(pane).getByText("Doanh thu đạt 42 triệu")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "SQL" })).toHaveAttribute("aria-expanded", "true");

    fireEvent.click(within(pane).getByRole("button", { name: "Đóng ngăn SQL" }));
    expect(container.querySelector(".sql-pane")).not.toBeInTheDocument();
  });

  it("has the toolbar actions, the data table under the chart and a maximize toggle", async () => {
    const { store, container } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({
      columns: [{ name: "nhom", duckdb_type: "VARCHAR", kind: "str" }, { name: "gia_tri", duckdb_type: "DOUBLE", kind: "num" }], rows: [["A", 1], ["B", 2]], row_count: 2,
    })] }));
    store.dispatch(viewResult("kq_1"));
    for (const name of ["SQL", "Thêm vào Tổng quan", "Tải PNG", "Tải CSV"]) {
      const button = await screen.findByRole("button", { name });
      expect(button).toHaveAttribute("title");
    }
    expect(screen.getByRole("button", { name: "Loại biểu đồ" })).toBeInTheDocument();
    const header = container.querySelector(".result-table-head")!;
    expect(header).toHaveTextContent("2 dòng × 2 cột");
    expect(container.querySelectorAll(".result-table tbody tr")).toHaveLength(2);
    expect(container.querySelector(".result-body")).not.toHaveClass("table-max");
    fireEvent.click(screen.getByRole("button", { name: "Phóng to bảng" }));
    expect(container.querySelector(".result-body")).toHaveClass("table-max");
    fireEvent.click(screen.getByRole("button", { name: "Thu nhỏ bảng" }));
    expect(container.querySelector(".result-body")).not.toHaveClass("table-max");
  });

  it("changes the chart kind from the toolbar type menu", async () => {
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({
      columns: [{ name: "nhom", duckdb_type: "VARCHAR", kind: "str" }, { name: "gia_tri", duckdb_type: "DOUBLE", kind: "num" }], rows: [["A", 1], ["B", 2]], row_count: 2,
    })] }));
    store.dispatch(viewResult("kq_1"));
    fireEvent.click(await screen.findByRole("button", { name: "Loại biểu đồ" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Cột ngang" }));
    expect(store.getState().app.encodings.kq_1.chartKind).toBe("barH");
    expect(screen.queryByRole("menuitem", { name: "Cột ngang" })).not.toBeInTheDocument();
  });

  it("shows a report record with the report view only: no chart toolbar and no table", async () => {
    const report = result({ id: "kq_r", question: "Viết báo cáo", question_type: "report", sql: null, report: {
      title: "Báo cáo tháng", context: "Bối cảnh", summary: ["Tóm tắt"], summary_source: "facts", sections: [], checks: [], recommendations: [], limitations: [], source: "facts", edited: false,
    } });
    const { store, container } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [report] }));
    store.dispatch(viewResult("kq_r"));
    expect(await screen.findByRole("heading", { name: "Báo cáo tháng" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "SQL" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Tùy chỉnh biểu đồ" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Loại biểu đồ" })).not.toBeInTheDocument();
    expect(container.querySelector(".chart-toolbar")).not.toBeInTheDocument();
    expect(container.querySelector(".result-table")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Viết báo cáo" })).toBeInTheDocument();
  });

  it("shows the status card without a toolbar or table for failed results", async () => {
    const { store, container } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({ status: "error", rows: [], row_count: 0, error: "SQL không hợp lệ" })] }));
    store.dispatch(viewResult("kq_1"));
    expect(await screen.findByText("SQL không hợp lệ")).toBeInTheDocument();
    expect(container.querySelector(".chart-toolbar")).not.toBeInTheDocument();
    expect(container.querySelector(".result-table")).not.toBeInTheDocument();
  });

  it("shows the newest result when no result view is selected", async () => {
    const { store, container } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({ id: "kq_1" }), result({ id: "kq_2" }), result({ id: "kq_3" })] }));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    await waitFor(() => expect(container.querySelector(".analysis-block")).toHaveAttribute("id", "block-kq_3"));
  });

  it("debounces three user encoding changes and saves only the last one", async () => {
    vi.useFakeTimers();
    const saveEncoding = vi.spyOn(api, "saveEncoding").mockResolvedValue({ id: "kq_1", encoding: { chartKind: "table", channels: {}, ordered: true } });
    const { store } = setup();
    act(() => {
      store.dispatch(sessionLoaded({ sid: "s1", results: [result({
        columns: [{ name: "nhóm", duckdb_type: "VARCHAR", kind: "str" }, { name: "giá trị", duckdb_type: "DOUBLE", kind: "num" }],
        rows: [["A", 1], ["B", 2]],
      })] }));
      store.dispatch(viewResult("kq_1"));
    });
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    fireEvent.click(screen.getByRole("button", { name: "Tùy chỉnh biểu đồ" }));
    fireEvent.click(screen.getByRole("button", { name: "Cột ngang" }));
    fireEvent.click(screen.getByRole("button", { name: "Cột đứng" }));
    fireEvent.click(screen.getByRole("button", { name: "Chỉ bảng" }));
    expect(saveEncoding).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(saveEncoding).toHaveBeenCalledTimes(1);
    expect(saveEncoding).toHaveBeenCalledWith("s1", "kq_1", { chartKind: "table", channels: {}, ordered: true });
  });

  it("does not save an encoding that was only initialized", () => {
    vi.useFakeTimers();
    const saveEncoding = vi.spyOn(api, "saveEncoding");
    const { store } = setup();
    act(() => {
      store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
      store.dispatch(viewResult("kq_1"));
    });
    act(() => { vi.advanceTimersByTime(800); });
    expect(saveEncoding).not.toHaveBeenCalled();
  });

  it("renders failed results with the shared status card", async () => {
    const failed = result({ status: "error", rows: [], row_count: 0, error: "SQL không hợp lệ" });
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [failed] }));
    store.dispatch(viewResult("kq_1"));
    expect(await screen.findByText("SQL không hợp lệ")).toBeInTheDocument();
    expect(document.querySelector(".status-card.error")).toBeInTheDocument();
  });

  it("renders blocked results immediately without loading their rows", async () => {
    const blocked = result({ status: "blocked", rows: undefined, row_count: 0, error: "Chỉ đọc" });
    const { store, onResult } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [blocked] }));
    store.dispatch(viewResult("kq_1"));

    expect(await screen.findByText("Câu lệnh bị chặn: chỉ cho phép truy vấn đọc dữ liệu")).toBeInTheDocument();
    expect(onResult).not.toHaveBeenCalled();
  });

  it("keeps KPI, computed-column, and repeated SQL-attempt details in result cards", async () => {
    const record = result({ attempts: [
      { sql: "SELECT broken", stage: "initial", error: "Binder error", safety_rejected: false },
      { sql: "SELECT COUNT(*) AS so_don FROM orders", stage: "repair", error: null, safety_rejected: false },
    ] });
    const { store, container } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [record] }));
    store.dispatch(viewResult("kq_1"));

    await waitFor(() => expect(container.querySelector(".kpi")).toHaveTextContent("42"));
    expect(container.querySelector("th.computed")).toHaveTextContent("so_don");
    fireEvent.click(screen.getByRole("button", { name: "SQL" }));
    expect(screen.getByText("Lần thử 1 · lần đầu")).toBeInTheDocument();
    expect(screen.getByText("Lần thử 2 · tự sửa lỗi")).toBeInTheDocument();
    const tools = container.querySelector(".sql-tools")!;
    expect(within(tools as HTMLElement).getByRole("button", { name: "Giải thích" })).toBeInTheDocument();
    expect(within(tools as HTMLElement).getByRole("button", { name: "Sao chép" })).toBeInTheDocument();
  });

  it("loads only the visible missing result once", async () => {
    const loaded = result();
    const missing = result({ id: "kq_2", question: "Kết quả chưa nạp", rows: undefined });
    const { store, onResult, rerender } = setup();
    onResult.mockResolvedValue(result({ id: "kq_2", question: "Kết quả chưa nạp" }));
    store.dispatch(sessionLoaded({ sid: "s1", results: [loaded, missing] }));
    store.dispatch(viewResult("kq_2"));

    await waitFor(() => expect(onResult).toHaveBeenCalledTimes(1));
    expect(onResult).toHaveBeenCalledWith("kq_2");
    expect(screen.getByText("Đang tải kết quả…")).toBeInTheDocument();
    rerender(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={schema} onSchemaReload={vi.fn()} onSource={vi.fn()} onResult={onResult} /></Provider>);
    expect(onResult).toHaveBeenCalledTimes(1);
  });

  it("shows a pending question block while running and guidance for an empty session", async () => {
    const running = setup();
    running.store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
    running.store.dispatch(questionStarted("Doanh thu tháng này là bao nhiêu?"));
    expect(await screen.findAllByText("Doanh thu tháng này là bao nhiêu?")).toHaveLength(2);
    expect(running.container.querySelector(".analysis-pending .skeleton")).toBeInTheDocument();
    expect(running.container.querySelector("#block-kq_1")).not.toBeInTheDocument();
    running.unmount();

    setup();
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    expect(screen.getByText("hoặc tự tạo biểu đồ")).toBeInTheDocument();
  });

  it("adds successful results to the end of Page View and disables results already present", async () => {
    vi.spyOn(api, "savePageById").mockImplementation(async (_wid, pid, body) => ({ ...body, id: pid, updated_at: "now", items: body.items.map((item) => ({ ...item, missing: false, result: item.result_id === "kq_1" ? result() : null })) }));
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
    store.dispatch(pageLoaded({ id: "p1", title: "Trang", subtitle: "", updated_at: null, items: [{ id: "old", kind: "note", width: 6, text: "Cũ", missing: false, result: null }] }));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    fireEvent.click(await screen.findByRole("button", { name: "Thêm vào Tổng quan" }));
    await waitFor(() => expect(vi.mocked(api.savePageById).mock.calls.at(-1)?.[2].items.map((item) => item.id)[0]).toBe("old"));
    expect(vi.mocked(api.savePageById).mock.calls.at(-1)?.[2].items.at(-1)).toMatchObject({ result_id: "kq_1", session_id: "s1" });
    expect(await screen.findByRole("button", { name: "Đã có trên Tổng quan" })).toBeDisabled();
    expect(vi.mocked(api.savePageById).mock.calls.at(-1)?.[1]).toBe("p1");
    expect(screen.getByText("Đã thêm vào «Trang»")).toBeInTheDocument();
  });

  it("disables Page View actions until the page has loaded without saving", async () => {
    const savePage = vi.spyOn(api, "savePageById");
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));

    const add = await screen.findByRole("button", { name: "Thêm vào Tổng quan" });
    expect(add).toBeDisabled();
    expect(add).toHaveAttribute("title", "Đang tải Tổng quan…");
    fireEvent.click(add);
    expect(savePage).not.toHaveBeenCalled();
  });

  it("restores Page View and dismisses the server detail when saving fails", async () => {
    vi.spyOn(api, "savePageById").mockRejectedValue(new ApiError(400, "Thẻ không hợp lệ"));
    const prior = { id: "p1", title: "Trang", subtitle: "", updated_at: null, items: [{ id: "old", kind: "note" as const, width: 6 as const, text: "Cũ", missing: false, result: null }] };
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
    store.dispatch(pageLoaded(prior));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    fireEvent.click(await screen.findByRole("button", { name: "Thêm vào Tổng quan" }));

    expect(await screen.findByText("Thẻ không hợp lệ")).toBeInTheDocument();
    expect(store.getState().app.page).toEqual(prior);
    fireEvent.click(screen.getByRole("button", { name: "Đóng" }));
    expect(screen.queryByText("Thẻ không hợp lệ")).not.toBeInTheDocument();
  });

  it("offers retry when a successful result cannot be loaded", async () => {
    const missing = result({ rows: undefined });
    const { store, onResult } = setup();
    onResult.mockResolvedValue(undefined);
    store.dispatch(sessionLoaded({ sid: "s1", results: [missing] }));
    store.dispatch(viewResult("kq_1"));

    expect(await screen.findByText("Không tải được kết quả.")).toBeInTheDocument();
    expect(onResult).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
    await waitFor(() => expect(onResult).toHaveBeenCalledTimes(2));
  });

  it("does not offer Page View actions for failed results", async () => {
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({ status: "error", rows: [], error: "Hỏng" })] }));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    expect(screen.queryByRole("button", { name: "Thêm vào Tổng quan" })).not.toBeInTheDocument();
  });

  it("shows a data description document without chart or Page View actions (T21b)", async () => {
    const { store } = setup();
    const document = { summary: ["Dữ liệu gồm 1 bảng."], tables: [], relations: [], issues: [], conventions: [] };
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({ sql: null, question_type: "describe", document })] }));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    expect(await screen.findByText("Dữ liệu gồm 1 bảng.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Thêm vào Tổng quan" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Tùy chỉnh biểu đồ" })).not.toBeInTheDocument();
  });

  describe("Markdown report being written (T60c)", () => {
    const sections = { checked: { kept: 1, replaced: 0, dropped: 0, decisions: 1 } };
    const writing = (store: ReturnType<typeof setup>["store"]) => act(() => {
      store.dispatch(questionStarted("Viết báo cáo"));
      store.dispatch(eventReceived({ event: "report_plan", data: { title: "", questions: ["Q?"], chosen: 1 } }));
    });

    it("shows the preparation text with the steps done before the text starts", async () => {
      const { store } = setup();
      store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
      await writing(store);
      act(() => { store.dispatch(eventReceived({ event: "report_step", data: { index: 0, question: "Q?", status: "running" } })); });
      expect(screen.getByText("Đang chuẩn bị số liệu…")).toBeInTheDocument();
      expect(screen.getByText("0/1 bước phân tích đã xong")).toBeInTheDocument();
      act(() => { store.dispatch(eventReceived({ event: "report_step", data: { index: 0, question: "Q?", status: "ok", result_id: "kq_1" } })); });
      expect(screen.getByText("1/1 bước phân tích đã xong")).toBeInTheDocument();
    });

    it("replaces the selected result with the live text, lets a result tab take over and the live tab bring it back, then shows the saved report", async () => {
      const { store, container } = setup();
      store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
      store.dispatch(viewResult("kq_1"));
      await writing(store);
      act(() => {
        store.dispatch(eventReceived({ event: "report_writing", data: { title: "Doanh thu", charts: [] } }));
        store.dispatch(eventReceived({ event: "report_delta", data: { text: "# Doanh thu\n\nĐoạn mở đầu." } }));
      });
      const liveTab = screen.getByRole("tab", { name: "Đang viết báo cáo…" });
      expect(liveTab).toHaveAttribute("aria-selected", "true");
      expect(container.querySelector(".report-story.writing")).not.toBeNull();
      expect(screen.queryByRole("tab", { name: /Số đơn theo trạng thái/ })).toHaveAttribute("aria-selected", "false");

      fireEvent.click(screen.getByRole("tab", { name: /Số đơn theo trạng thái/ }));
      expect(container.querySelector(".report-story")).toBeNull();
      expect(container.querySelector(".stage-title")).toHaveTextContent("Số đơn theo trạng thái");
      expect(screen.getByRole("tab", { name: "Đang viết báo cáo…" })).toHaveAttribute("aria-selected", "false");
      fireEvent.click(screen.getByRole("tab", { name: "Đang viết báo cáo…" }));
      expect(container.querySelector(".report-story.writing")).not.toBeNull();

      const report = { format: "markdown" as const, title: "Doanh thu", markdown: "# Doanh thu\n\nĐoạn mở đầu.", charts: [], source: "llm" as const, edited: false, ...sections };
      act(() => {
        store.dispatch(eventReceived({ event: "report", data: { title: "Doanh thu", sections: 0, markdown: report.markdown, checked: report.checked } }));
        store.dispatch(eventReceived({ event: "answer", data: result({ id: "kq_2", question: "Viết báo cáo", question_type: "report", report }) }));
      });
      expect(store.getState().app.ask.live).toBeNull();
      expect(container.querySelector(".report-story")).not.toBeNull();
      expect(container.querySelector(".report-story.writing")).toBeNull();
      expect(screen.getByRole("button", { name: "Sao chép nội dung" })).toBeEnabled();
      expect(screen.queryByRole("tab", { name: "Đang viết báo cáo…" })).not.toBeInTheDocument();
    });

    it("still shows an older report record without a format with the old report view", async () => {
      const { store, container } = setup();
      const legacy = { title: "Báo cáo cũ", context: "", summary: [], summary_source: "facts" as const, sections: [], checks: [], recommendations: [], limitations: [], source: "facts" as const, edited: false };
      store.dispatch(sessionLoaded({ sid: "s1", results: [result({ id: "kq_5", question_type: "report", report: legacy })] }));
      store.dispatch(viewResult("kq_5"));
      expect(await screen.findByRole("heading", { name: "Báo cáo cũ" })).toBeInTheDocument();
      expect(container.querySelector(".report-view")).not.toBeNull();
      expect(container.querySelector(".report-story")).toBeNull();
    });
  });
});
