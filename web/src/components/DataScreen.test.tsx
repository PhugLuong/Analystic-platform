import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ResultRecord, WorkspaceSchema } from "../api/types";
import { makeStore } from "../store";
import { bootstrapped, pageLoaded, questionStarted, sessionLoaded, viewResult, workspaceChanged } from "../store/appSlice";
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

function setup(origin: "upload" | "sample" = "upload") {
  const store = makeStore();
  store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin }));
  store.dispatch(bootstrapped({ health: { status: "ok", dataset: "Shop", tables: 2, fake_llm: false }, schema, models: [] }));
  const onSource = vi.fn(); const onResult = vi.fn();
  const view = render(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={schema} flowOpen={false} onFlowOpenChange={vi.fn()} onSchemaReload={vi.fn()} onSource={onSource} onResult={onResult} /></Provider>);
  return { store, onSource, onResult, ...view };
}

describe("DataScreen", () => {
  afterEach(() => vi.useRealTimers());
  beforeEach(() => {
    vi.restoreAllMocks();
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

  it("selects table chips and loads the chosen source", () => {
    const { store, onSource } = setup();
    const chips = screen.getByRole("group", { name: "Bảng dữ liệu" });
    expect(within(chips).getAllByRole("button")).toHaveLength(2);
    expect(within(chips).getByRole("button", { name: "orders · 120" })).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(within(chips).getByRole("button", { name: "items · 2" }));
    expect(store.getState().app.view).toEqual({ kind: "source", table: "items" });
    expect(onSource).toHaveBeenCalledWith("items");
    expect(within(chips).getByRole("button", { name: "items · 2" })).toHaveAttribute("aria-pressed", "true");
  });

  it("offers adding data only for uploaded workspaces", () => {
    const upload = setup("upload");
    expect(screen.getByRole("link", { name: "Thêm dữ liệu" })).toHaveAttribute("href", "#/w/ws_x/add");
    upload.unmount();
    setup("sample");
    expect(screen.queryByRole("link", { name: "Thêm dữ liệu" })).not.toBeInTheDocument();
  });

  it("shows one selected result with question navigation and closes customization on change", async () => {
    const first = result({ id: "kq_1" });
    const second = result({ id: "kq_2", question: "Doanh thu theo tháng" });
    const third = result({ id: "kq_3", question: "Doanh thu theo quý" });
    const { store, container } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [first, second, third] }));
    store.dispatch(viewResult("kq_2"));

    const articles = await waitFor(() => {
      const values = Array.from(container.querySelectorAll<HTMLElement>(".analysis-block"));
      expect(values).toHaveLength(1);
      return values;
    });
    expect(articles[0]).toHaveAttribute("id", "block-kq_2");
    expect(screen.getByText("Câu 2 / 3")).toBeInTheDocument();
    expect(articles[0].querySelector(".encoding")).not.toBeInTheDocument();

    fireEvent.click(within(articles[0]).getByRole("button", { name: "Tùy chỉnh biểu đồ" }));
    expect(articles[0].querySelector(".encoding")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Câu sau" }));
    await waitFor(() => expect(container.querySelector(".analysis-block")).toHaveAttribute("id", "block-kq_3"));
    expect(store.getState().app.view).toEqual({ kind: "result", id: "kq_3" });
    expect(screen.getByText("Câu 3 / 3")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Câu sau" })).toBeDisabled();
    expect(container.querySelector(".encoding")).not.toBeInTheDocument();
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
    expect(screen.getByText("Lần thử 1 · initial")).toBeInTheDocument();
    expect(screen.getByText("Lần thử 2 · repair")).toBeInTheDocument();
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
    rerender(<Provider store={store}><DataScreen wid="ws_x" workspaceSchema={schema} flowOpen={false} onFlowOpenChange={vi.fn()} onSchemaReload={vi.fn()} onSource={vi.fn()} onResult={onResult} /></Provider>);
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
    expect(screen.getByText("Chưa có câu hỏi nào. Đặt câu hỏi ở khung trợ lý bên phải.")).toBeInTheDocument();
  });

  it("adds successful results to the end of Page View and disables results already present", async () => {
    vi.spyOn(api, "savePage").mockImplementation(async (_wid, body) => ({ ...body, updated_at: "now", items: body.items.map((item) => ({ ...item, missing: false, result: item.result_id === "kq_1" ? result() : null })) }));
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
    store.dispatch(pageLoaded({ title: "Trang", subtitle: "", updated_at: null, items: [{ id: "old", kind: "note", width: 6, text: "Cũ", missing: false, result: null }] }));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    fireEvent.click(await screen.findByRole("button", { name: "Thêm vào Page View" }));
    await waitFor(() => expect(vi.mocked(api.savePage).mock.calls.at(-1)?.[1].items.map((item) => item.id)[0]).toBe("old"));
    expect(vi.mocked(api.savePage).mock.calls.at(-1)?.[1].items.at(-1)).toMatchObject({ result_id: "kq_1", session_id: "s1" });
    expect(await screen.findByRole("button", { name: "Đã có trên Page View" })).toBeDisabled();
  });

  it("disables Page View actions until the page has loaded without saving", async () => {
    const savePage = vi.spyOn(api, "savePage");
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));

    const add = await screen.findByRole("button", { name: "Thêm vào Page View" });
    expect(add).toBeDisabled();
    expect(add).toHaveAttribute("title", "Đang tải Page View…");
    fireEvent.click(add);
    expect(savePage).not.toHaveBeenCalled();
  });

  it("restores Page View and dismisses the server detail when saving fails", async () => {
    vi.spyOn(api, "savePage").mockRejectedValue(new ApiError(400, "Thẻ không hợp lệ"));
    const prior = { title: "Trang", subtitle: "", updated_at: null, items: [{ id: "old", kind: "note" as const, width: 6 as const, text: "Cũ", missing: false, result: null }] };
    const { store } = setup();
    store.dispatch(sessionLoaded({ sid: "s1", results: [result()] }));
    store.dispatch(pageLoaded(prior));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    fireEvent.click(await screen.findByRole("button", { name: "Thêm vào Page View" }));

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
    expect(screen.queryByRole("button", { name: "Thêm vào Page View" })).not.toBeInTheDocument();
  });

  it("shows a data description document without chart or Page View actions (T21b)", async () => {
    const { store } = setup();
    const document = { summary: ["Dữ liệu gồm 1 bảng."], tables: [], relations: [], issues: [], conventions: [] };
    store.dispatch(sessionLoaded({ sid: "s1", results: [result({ sql: null, question_type: "describe", document })] }));
    fireEvent.click(screen.getByRole("tab", { name: "Phân tích" }));
    expect(await screen.findByText("Dữ liệu gồm 1 bảng.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Thêm vào Page View" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Tùy chỉnh biểu đồ" })).not.toBeInTheDocument();
  });
});
