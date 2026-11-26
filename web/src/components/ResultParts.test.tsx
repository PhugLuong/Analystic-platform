import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Provider } from "react-redux";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, api } from "../api/client";
import type { DataDocument, ResultRecord } from "../api/types";
import type { ChartEncoding } from "../chart/chartTypes";
import { makeStore } from "../store";
import { bootstrapped, sessionLoaded } from "../store/appSlice";
import { ResultBody, StatusCard } from "./ResultParts";

const chartSpecs: { width: number | string; height: number }[] = [];
vi.mock("./ChartView", () => ({ ChartView: ({ spec }: { spec: { width: number | string; height: number } }) => { chartSpecs.push(spec); return <div data-testid="chart" />; } }));

const document_: DataDocument = {
  summary: ["Tóm tắt"], issues: [], relations: [], conventions: [],
  tables: [{ name: "orders", description: "", row_count: 2, primary_key: [], duplicate_rows: 0, duplicate_keys: 0, columns: [] }],
};
const base: ResultRecord = {
  id: "kq_1", parent_id: null, question: "Hỏi", model_id: "fake", created_at: "", status: "ok", tables_used: ["orders"],
  columns: [{ name: "n", duckdb_type: "BIGINT", kind: "num" }], rows: [[1]], row_count: 1, truncated: false, ordered: false,
  sql: null, attempts: [], error: null, plan: null, warnings: [], timings_ms: {}, usage: {},
};
const props = { encoding: { chartKind: "table", channels: {}, ordered: false } as ChartEncoding, onEncoding: vi.fn(), showEncoding: false, showSql: false, onView: vi.fn() };

function renderResult(record: ResultRecord, overrides: Partial<typeof props> = {}) {
  const store = makeStore();
  store.dispatch(bootstrapped({
    health: { status: "ok", dataset: "shop", tables: 1, fake_llm: true },
    schema: { dataset: "shop", conventions_vi: [], foreign_keys: [], tables: [] },
    models: [{ id: "model-a", label: "Model A", available: true, default: true }],
  }));
  store.dispatch(sessionLoaded({ sid: "session-a", results: [record] }));
  const values = { ...props, ...overrides };
  return { store, ...render(<Provider store={store}><ResultBody {...values} record={record} /></Provider>) };
}

describe("ResultBody", () => {
  it("names the parent result by its question cut at 80 characters, never by its id, and falls back to \"kết quả trước\"", () => {
    const long = "Câu hỏi của kết quả cha ".repeat(6);
    const parent: ResultRecord = { ...base, id: "kq_1", question: long };
    const child: ResultRecord = { ...base, id: "kq_2", parent_id: "kq_1" };
    const onOpenParent = vi.fn();
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "session-a", results: [parent, child] }));
    const view = render(<Provider store={store}><ResultBody {...props} record={child} onOpenParent={onOpenParent} /></Provider>);
    const link = view.container.querySelector(".parent-result")!;
    expect(link).toHaveTextContent(`${long.slice(0, 80)}…`);
    expect(link.textContent).not.toContain("kq_1");
    fireEvent.click(link);
    expect(onOpenParent).toHaveBeenCalledWith("kq_1");
    view.unmount();
    const missing = renderResult({ ...child, parent_id: "kq_7" });
    expect(missing.container.querySelector(".parent-result")).toHaveTextContent("kết quả trước");
    expect(missing.container.textContent).not.toContain("kq_7");
  });

  it("keeps a short parent question whole", () => {
    const parent: ResultRecord = { ...base, id: "kq_1", question: "Doanh thu theo vùng?" };
    const child: ResultRecord = { ...base, id: "kq_2", parent_id: "kq_1" };
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "session-a", results: [parent, child] }));
    const { container } = render(<Provider store={store}><ResultBody {...props} record={child} /></Provider>);
    expect(container.querySelector(".parent-result")).toHaveTextContent("Doanh thu theo vùng?");
  });

  it("draws a compact fixed-size chart and stretches horizontal bars with the row count", () => {
    const record: ResultRecord = { ...base, columns: [{ name: "c", duckdb_type: "VARCHAR", kind: "str" }, { name: "n", duckdb_type: "BIGINT", kind: "num" }], rows: [["a", 1], ["b", 2]] };
    const channels = { x: { field: "c", aggregate: "none" as const }, y: { field: "n", aggregate: "none" as const } };
    chartSpecs.length = 0;
    renderResult(record, { encoding: { chartKind: "barV", channels, ordered: false } });
    expect(chartSpecs.at(-1)).toMatchObject({ width: 480, height: 300 });
    const many: ResultRecord = { ...record, rows: Array.from({ length: 30 }, (_, index) => [`c${index}`, index]) };
    renderResult(many, { encoding: { chartKind: "barH", channels: { x: channels.y, y: channels.x }, ordered: false } });
    expect(chartSpecs.at(-1)).toMatchObject({ width: 480, height: 660 });
  });

  it("shows only the data document, without drawers or a data table, for describe records", () => {
    const { container } = renderResult({ ...base, question_type: "describe", document: document_ }, { showSql: true, showEncoding: true });
    expect(screen.getByText("Tổng quan")).toBeInTheDocument();
    expect(container.querySelector(".sql-pane, .encoding-drawer, .result-table")).toBeNull();
  });

  it("puts the question as the stage title, the table under the chart, and no facts box above the chart", () => {
    const { container } = renderResult({ ...base, facts: ["Doanh thu đạt 42 triệu"], insight: "Doanh thu đạt 42 triệu.", insight_source: "facts" });
    expect(container.querySelector(".stage-title")).toHaveTextContent("Hỏi");
    expect(container.querySelector(".insight-text")).toBeNull();
    expect(screen.queryByText("Số liệu chính")).not.toBeInTheDocument();
    expect(container.querySelector(".chart-row")!.compareDocumentPosition(container.querySelector(".result-table")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.querySelector(".result-table-head")).toHaveTextContent("1 dòng × 1 cột");
  });

  it("shows the key facts only inside the SQL pane", () => {
    const { container } = renderResult({ ...base, sql: "SELECT 1", facts: ["Doanh thu đạt 42 triệu"] }, { showSql: true });
    const pane = container.querySelector<HTMLElement>(".sql-pane")!;
    expect(pane.querySelector(".sql-view")).not.toBeNull();
    expect(pane).toHaveTextContent("Số liệu chính");
    expect(pane).toHaveTextContent("Doanh thu đạt 42 triệu");
  });

  it("applies a chart edit using the current encoding and shows its explanation", async () => {
    const current: ChartEncoding = { chartKind: "barV", channels: { x: { field: "n", aggregate: "none" } }, ordered: false };
    const updated: ChartEncoding = { chartKind: "barH", channels: { x: { field: "n", aggregate: "none" } }, ordered: false };
    const editChart = vi.spyOn(api, "editChart").mockResolvedValue({ id: base.id, encoding: updated, explanation: "Đã đổi sang cột ngang." });
    const onEncoding = vi.fn();
    const { store } = renderResult(base, { encoding: current, onEncoding, showEncoding: true });

    fireEvent.change(screen.getByPlaceholderText("Sửa biểu đồ bằng lời, ví dụ: đổi sang cột ngang, tô màu theo vùng"), { target: { value: "Đổi sang cột ngang" } });
    fireEvent.click(screen.getByRole("button", { name: "Áp dụng" }));

    await waitFor(() => expect(editChart).toHaveBeenCalledWith("session-a", base.id, "Đổi sang cột ngang", current, "model-a"));
    expect(onEncoding).toHaveBeenCalledWith(updated);
    expect(screen.getByText("Đã đổi sang cột ngang.")).toBeInTheDocument();
    expect(store.getState().app.session.records[base.id].encoding).toEqual(updated);
  });

  it("keeps the old encoding and instruction when a chart edit returns 422", async () => {
    const current: ChartEncoding = { chartKind: "line", channels: { x: { field: "n", aggregate: "none" } }, ordered: false };
    vi.spyOn(api, "editChart").mockRejectedValue(new ApiError(422, "Không tìm thấy trường màu phù hợp"));
    const onEncoding = vi.fn();
    renderResult(base, { encoding: current, onEncoding, showEncoding: true });

    const input = screen.getByPlaceholderText("Sửa biểu đồ bằng lời, ví dụ: đổi sang cột ngang, tô màu theo vùng");
    fireEvent.change(input, { target: { value: "Tô màu theo vùng" } });
    fireEvent.click(screen.getByRole("button", { name: "Áp dụng" }));

    expect(await screen.findByText("Không tìm thấy trường màu phù hợp")).toBeInTheDocument();
    expect(onEncoding).not.toHaveBeenCalled();
    expect(input).toHaveValue("Tô màu theo vùng");
  });

  it("does not show chart editing for a document record", () => {
    renderResult({ ...base, document: document_ }, { showEncoding: true });
    expect(screen.queryByPlaceholderText("Sửa biểu đồ bằng lời, ví dụ: đổi sang cột ngang, tô màu theo vùng")).not.toBeInTheDocument();
  });

  it("explains SQL on demand and renders the ordered steps", async () => {
    vi.spyOn(api, "explainSql").mockResolvedValue({ id: base.id, explanation: { summary: "Truy vấn tổng hợp doanh thu.", steps: ["Đọc bảng đơn hàng", "Nhóm theo tháng"] }, cached: false });
    const record = { ...base, sql: "SELECT sum(n) FROM orders" };
    const { store } = renderResult(record, { showSql: true });
    fireEvent.click(screen.getByRole("button", { name: "Giải thích" }));

    expect(await screen.findByText("Truy vấn tổng hợp doanh thu.")).toBeInTheDocument();
    expect(screen.getByText("Đọc bảng đơn hàng").closest("ol")).not.toBeNull();
    expect(screen.getByText("Nhóm theo tháng")).toBeInTheDocument();
    expect(store.getState().app.session.records[base.id].explanation?.steps).toEqual(["Đọc bảng đơn hàng", "Nhóm theo tháng"]);
  });

  it("shows a stored SQL explanation without calling the API", () => {
    const explainSql = vi.spyOn(api, "explainSql").mockClear();
    renderResult({ ...base, sql: "SELECT n FROM orders", explanation: { summary: "Lấy số đơn.", steps: ["Đọc cột số đơn"] } }, { showSql: true });

    expect(screen.getByText("Lấy số đơn.")).toBeInTheDocument();
    expect(screen.getByText("Đọc cột số đơn")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Giải thích" })).not.toBeInTheDocument();
    expect(explainSql).not.toHaveBeenCalled();
  });
});

describe("StatusCard out of scope", () => {
  it("no longer hardcodes Olist and lists suggestions when present", () => {
    const { container } = render(<StatusCard status="out_of_scope" error={null} sql={null} scopeReason="Không liên quan" suggestions={["Doanh thu theo tháng?"]} />);
    expect(container.textContent).not.toContain("Olist");
    expect(screen.getByText("Hệ thống chỉ trả lời từ các bảng trong workspace này.")).toBeInTheDocument();
    expect(screen.getByText("Bạn có thể hỏi:")).toBeInTheDocument();
    expect(screen.getByText("Doanh thu theo tháng?")).toBeInTheDocument();
  });

  it("omits the suggestion heading when there are none", () => {
    render(<StatusCard status="out_of_scope" error={null} sql={null} scopeReason="x" suggestions={[]} />);
    expect(screen.queryByText("Bạn có thể hỏi:")).not.toBeInTheDocument();
  });
});

describe("ResultBody split", () => {
  const chartEncoding: ChartEncoding = { chartKind: "barV", channels: { x: { field: "g", aggregate: "none" }, y: { field: "n", aggregate: "sum" } }, ordered: false };
  const chartRecord: ResultRecord = { ...base, columns: [{ name: "g", duckdb_type: "VARCHAR", kind: "str" }, { name: "n", duckdb_type: "BIGINT", kind: "num" }], rows: [["a", 1], ["b", 2]], row_count: 2 };
  const chartProps = { encoding: chartEncoding };
  const separator = () => screen.getByRole("separator", { name: "Kéo để đổi kích thước biểu đồ và bảng" });
  const stored = () => window.localStorage.getItem("viqa.result-split");
  afterEach(() => { vi.restoreAllMocks(); window.localStorage.clear(); });

  it("shows a separator at 50 percent by default", () => {
    renderResult(chartRecord, chartProps);
    expect(separator()).toHaveAttribute("aria-valuenow", "50");
    expect(separator()).toHaveAttribute("aria-orientation", "horizontal");
    expect(separator()).toHaveAttribute("tabindex", "0");
  });

  it("changes with keys and double-click and persists the value", () => {
    const { container } = renderResult(chartRecord, chartProps);
    fireEvent.keyDown(separator(), { key: "ArrowDown" });
    expect(separator()).toHaveAttribute("aria-valuenow", "55");
    fireEvent.keyDown(separator(), { key: "ArrowUp" });
    fireEvent.keyDown(separator(), { key: "ArrowUp" });
    expect(separator()).toHaveAttribute("aria-valuenow", "45");
    fireEvent.keyDown(separator(), { key: "Home" });
    expect(separator()).toHaveAttribute("aria-valuenow", "20");
    expect(stored()).toBe("0.2");
    fireEvent.keyDown(separator(), { key: "End" });
    expect(separator()).toHaveAttribute("aria-valuenow", "80");
    fireEvent.doubleClick(separator());
    expect(separator()).toHaveAttribute("aria-valuenow", "50");
    expect(stored()).toBe("0.5");
    expect(container.querySelector<HTMLElement>(".chart-row")!.style.flexGrow).toBe("0.5");
  });

  it("follows a pointer drag and clamps to 0.2 and 0.8", () => {
    const { container } = renderResult(chartRecord, chartProps);
    vi.spyOn(container.querySelector(".result-body")!, "getBoundingClientRect").mockReturnValue({ top: 100, height: 500, bottom: 600, left: 0, right: 0, width: 0, x: 0, y: 100, toJSON: () => ({}) });
    fireEvent.pointerDown(separator(), { clientY: 350, pointerId: 1, button: 0 });
    fireEvent.pointerMove(separator(), { clientY: 250, pointerId: 1 });
    expect(separator()).toHaveAttribute("aria-valuenow", "30");
    fireEvent.pointerMove(separator(), { clientY: 110, pointerId: 1 });
    expect(separator()).toHaveAttribute("aria-valuenow", "20");
    fireEvent.pointerMove(separator(), { clientY: 900, pointerId: 1 });
    expect(separator()).toHaveAttribute("aria-valuenow", "80");
    fireEvent.pointerUp(separator(), { pointerId: 1 });
    fireEvent.pointerMove(separator(), { clientY: 250, pointerId: 1 });
    expect(separator()).toHaveAttribute("aria-valuenow", "80");
    expect(stored()).toBe("0.8");
  });

  it("grows and shrinks the chart share with the area buttons without passing the limits", () => {
    renderResult(chartRecord, chartProps);
    fireEvent.click(screen.getByRole("button", { name: "Mở rộng vùng biểu đồ" }));
    expect(separator()).toHaveAttribute("aria-valuenow", "60");
    fireEvent.click(screen.getByRole("button", { name: "Thu hẹp vùng biểu đồ" }));
    fireEvent.click(screen.getByRole("button", { name: "Thu hẹp vùng biểu đồ" }));
    expect(separator()).toHaveAttribute("aria-valuenow", "40");
    for (let i = 0; i < 6; i += 1) fireEvent.click(screen.getByRole("button", { name: "Mở rộng vùng biểu đồ" }));
    expect(separator()).toHaveAttribute("aria-valuenow", "80");
  });

  it("restores a stored ratio and ignores an invalid one", () => {
    window.localStorage.setItem("viqa.result-split", "0.7");
    const first = renderResult(chartRecord, chartProps);
    expect(separator()).toHaveAttribute("aria-valuenow", "70");
    first.unmount();
    window.localStorage.setItem("viqa.result-split", "abc");
    renderResult(chartRecord, chartProps);
    expect(separator()).toHaveAttribute("aria-valuenow", "50");
  });

  it("has no separator for KPI results, table-only results or a maximized table", () => {
    const kpi = renderResult(base, { encoding: { chartKind: "kpi", channels: { y: { field: "n", aggregate: "none" } }, ordered: false } });
    expect(screen.queryByRole("separator")).toBeNull();
    expect(screen.queryByRole("button", { name: "Mở rộng vùng biểu đồ" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Phóng to biểu đồ" })).toBeNull();
    expect(screen.queryByRole("slider", { name: "Mức thu phóng biểu đồ" })).toBeNull();
    kpi.unmount();
    const plain = renderResult(base);
    expect(screen.queryByRole("separator")).toBeNull();
    plain.unmount();
    renderResult(chartRecord, chartProps);
    expect(separator()).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Phóng to bảng" }));
    expect(screen.queryByRole("separator")).toBeNull();
  });

  it("still renders at 0.5 when localStorage throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("denied"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("denied"); });
    renderResult(chartRecord, chartProps);
    expect(separator()).toHaveAttribute("aria-valuenow", "50");
    fireEvent.keyDown(separator(), { key: "ArrowDown" });
    expect(separator()).toHaveAttribute("aria-valuenow", "55");
  });
});

describe("ResultBody chart zoom (T60a)", () => {
  const chartRecord: ResultRecord = { ...base, columns: [{ name: "g", duckdb_type: "VARCHAR", kind: "str" }, { name: "n", duckdb_type: "BIGINT", kind: "num" }], rows: [["a", 1], ["b", 2]], row_count: 2 };
  const chartEncoding: ChartEncoding = { chartKind: "barV", channels: { x: { field: "g", aggregate: "none" }, y: { field: "n", aggregate: "sum" } }, ordered: false };
  afterEach(() => { vi.restoreAllMocks(); window.localStorage.clear(); });

  it("zooms the chart spec with the buttons, the slider and a double-click, and stores the level", () => {
    chartSpecs.length = 0;
    renderResult(chartRecord, { encoding: chartEncoding });
    expect(chartSpecs.at(-1)).toMatchObject({ width: 480, height: 300 });
    fireEvent.click(screen.getByRole("button", { name: "Phóng to biểu đồ" }));
    expect(chartSpecs.at(-1)).toMatchObject({ width: 528, height: 330 });
    expect(window.localStorage.getItem("viqa.chart-zoom")).toBe("110");
    fireEvent.click(screen.getByRole("button", { name: "Thu nhỏ biểu đồ" }));
    fireEvent.click(screen.getByRole("button", { name: "Thu nhỏ biểu đồ" }));
    expect(chartSpecs.at(-1)).toMatchObject({ width: 432, height: 270 });
    const slider = screen.getByRole("slider", { name: "Mức thu phóng biểu đồ" });
    expect(slider).toHaveAttribute("min", "50");
    expect(slider).toHaveAttribute("max", "200");
    expect(slider).toHaveAttribute("step", "10");
    fireEvent.change(slider, { target: { value: "200" } });
    expect(chartSpecs.at(-1)).toMatchObject({ width: 960, height: 600 });
    expect(screen.getByRole("button", { name: "Phóng to biểu đồ" })).toBeDisabled();
    fireEvent.doubleClick(slider);
    expect(chartSpecs.at(-1)).toMatchObject({ width: 480, height: 300 });
    expect(window.localStorage.getItem("viqa.chart-zoom")).toBe("100");
  });

  it("restores the stored level for any result and falls back to 100 for garbage", () => {
    window.localStorage.setItem("viqa.chart-zoom", "150");
    chartSpecs.length = 0;
    const first = renderResult(chartRecord, { encoding: chartEncoding });
    expect(chartSpecs.at(-1)).toMatchObject({ width: 720, height: 450 });
    first.unmount();
    window.localStorage.setItem("viqa.chart-zoom", "abc");
    renderResult(chartRecord, { encoding: chartEncoding });
    expect(chartSpecs.at(-1)).toMatchObject({ width: 480, height: 300 });
  });

  it("has no zoom bar for a KPI or a plain table", () => {
    const kpi = renderResult(base, { encoding: { chartKind: "kpi", channels: { y: { field: "n", aggregate: "none" } }, ordered: false } });
    expect(screen.queryByRole("slider")).toBeNull();
    kpi.unmount();
    renderResult(base);
    expect(screen.queryByRole("slider")).toBeNull();
  });
});
