import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Provider } from "react-redux";
import { describe, expect, it, vi } from "vitest";

import { ApiError, api } from "../api/client";
import type { DataDocument, ResultRecord } from "../api/types";
import type { ChartEncoding } from "../chart/chartTypes";
import { makeStore } from "../store";
import { bootstrapped, sessionLoaded } from "../store/appSlice";
import { ResultBody, StatusCard } from "./ResultParts";

const document_: DataDocument = {
  summary: ["Tóm tắt"], issues: [], relations: [], conventions: [],
  tables: [{ name: "orders", description: "", row_count: 2, primary_key: [], duplicate_rows: 0, duplicate_keys: 0, columns: [] }],
};
const base: ResultRecord = {
  id: "kq_1", parent_id: null, question: "Hỏi", model_id: "fake", created_at: "", status: "ok", tables_used: ["orders"],
  columns: [{ name: "n", duckdb_type: "BIGINT", kind: "num" }], rows: [[1]], row_count: 1, truncated: false, ordered: false,
  sql: null, attempts: [], error: null, plan: null, warnings: [], timings_ms: {}, usage: {},
};
const props = { encoding: { chartKind: "table", channels: {}, ordered: false } as ChartEncoding, onEncoding: vi.fn(), showEncoding: false, onShowEncoding: vi.fn(), onView: vi.fn() };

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
  it("shows only the data document, without chart customization or SQL tab, for describe records", () => {
    renderResult({ ...base, question_type: "describe", document: document_ });
    expect(screen.getByText("Tổng quan")).toBeInTheDocument();
    expect(screen.queryByText("Tùy chỉnh biểu đồ")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "SQL" })).not.toBeInTheDocument();
  });

  it("keeps chart customization for ordinary analysis records", () => {
    renderResult(base);
    expect(screen.getByText("Tùy chỉnh biểu đồ")).toBeInTheDocument();
  });

  it("shows a facts insight above the chart for an ordinary successful record", () => {
    const { container } = renderResult({ ...base, insight: "Doanh thu đạt 42 triệu.", insight_source: "facts" });
    const insight = container.querySelector(".insight-text");
    expect(insight).not.toBeNull();
    expect(insight).toHaveTextContent("Số liệu chính");
    expect(insight).toHaveTextContent("Doanh thu đạt 42 triệu.");
    expect(insight!.compareDocumentPosition(screen.getByText("Tùy chỉnh biểu đồ")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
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
    const { store } = renderResult(record);
    fireEvent.click(screen.getByRole("button", { name: "SQL" }));
    fireEvent.click(screen.getByRole("button", { name: "Giải thích" }));

    expect(await screen.findByText("Truy vấn tổng hợp doanh thu.")).toBeInTheDocument();
    expect(screen.getByText("Đọc bảng đơn hàng").closest("ol")).not.toBeNull();
    expect(screen.getByText("Nhóm theo tháng")).toBeInTheDocument();
    expect(store.getState().app.session.records[base.id].explanation?.steps).toEqual(["Đọc bảng đơn hàng", "Nhóm theo tháng"]);
  });

  it("shows a stored SQL explanation without calling the API", () => {
    const explainSql = vi.spyOn(api, "explainSql").mockClear();
    renderResult({ ...base, sql: "SELECT n FROM orders", explanation: { summary: "Lấy số đơn.", steps: ["Đọc cột số đơn"] } });
    fireEvent.click(screen.getByRole("button", { name: "SQL" }));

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
