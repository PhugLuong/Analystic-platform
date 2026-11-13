import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, api } from "../api/client";
import type { PageView, ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { pageLoaded, sessionLoaded } from "../store/appSlice";
import { PageScreen } from "./PageScreen";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn() } })) }));

const result = (id: string, question: string, columns: ResultRecord["columns"], rows: unknown[][]): ResultRecord => ({
  id, parent_id: null, question, model_id: "fake", created_at: "", status: "ok", tables_used: [], columns, rows,
  row_count: rows.length, truncated: false, ordered: false, sql: "SELECT 1", attempts: [], error: null,
  plan: null, warnings: [], timings_ms: {}, usage: {},
});
const kpi = result("kq_kpi", "Tổng doanh thu", [{ name: "Tổng", duckdb_type: "BIGINT", kind: "num" }], [[42]]);
const chart = result("kq_chart", "Doanh thu theo nhóm", [
  { name: "Nhóm", duckdb_type: "VARCHAR", kind: "str" }, { name: "Giá trị", duckdb_type: "BIGINT", kind: "num" },
], [["A", 10], ["B", 20]]);
const page: PageView = { title: "Báo cáo", subtitle: "Tổng quan", updated_at: null, items: [
  { id: "kpi", kind: "kpi", width: 2, session_id: "s1", result_id: kpi.id, encoding: { chartKind: "kpi", channels: { y: { field: "Tổng", aggregate: "none" } }, ordered: false }, missing: false, result: kpi },
  { id: "chart", kind: "chart", width: 3, session_id: "s1", result_id: chart.id, encoding: { chartKind: "barV", channels: { x: { field: "Nhóm", aggregate: "none" }, y: { field: "Giá trị", aggregate: "none" } }, ordered: false }, missing: false, result: chart },
  { id: "note", kind: "note", width: 6, text: "Dòng một\nDòng hai", missing: false, result: null },
  { id: "gone", kind: "table", width: 3, session_id: "s1", result_id: "kq_gone", missing: true, result: null },
] };

function setup(value = page, presenting = false, onExitPresenting = vi.fn(), onReport = vi.fn(async () => undefined)) {
  const store = makeStore();
  store.dispatch(sessionLoaded({ sid: "s1", results: [kpi, chart], sessions: [{ id: "s1", workspace_id: "ws", title: "Phiên sáng", created_at: "", updated_at: "", result_count: 2 }] }));
  store.dispatch(pageLoaded(value));
  const view = render(<Provider store={store}><PageScreen wid="ws" presenting={presenting} onExitPresenting={onExitPresenting} loadError="" onRetry={vi.fn()} onReport={onReport} /></Provider>);
  return { store, onExitPresenting, onReport, ...view };
}

describe("PageScreen", () => {
  beforeEach(() => { vi.restoreAllMocks(); vi.spyOn(api, "savePage").mockImplementation(async (_wid, body) => ({ ...body, updated_at: "now", items: body.items.map((item) => ({ ...item, missing: false, result: page.items.find((old) => old.id === item.id)?.result ?? null })) })); });

  it("renders the title, KPI, chart, note, and missing card in page order", () => {
    const { container } = setup();
    expect(screen.getByRole("heading", { name: "Báo cáo" })).toBeInTheDocument();
    expect(screen.getByText("42")).toBeInTheDocument();
    expect(screen.getByLabelText("Biểu đồ kq_chart")).toBeInTheDocument();
    expect(screen.getByText(/Dòng một/)).toHaveStyle({ whiteSpace: "pre-wrap" });
    expect(screen.getByText("Kết quả đã bị xóa")).toBeInTheDocument();
    expect([...container.querySelectorAll(".page-card")].map((node) => node.getAttribute("data-card-id"))).toEqual(["kpi", "chart", "note", "gone"]);
  });

  it("saves an edited non-empty title on Enter", async () => {
    setup();
    fireEvent.click(screen.getByRole("heading", { name: "Báo cáo" }));
    const input = screen.getByRole("textbox", { name: "Tiêu đề Page View" });
    fireEvent.change(input, { target: { value: "Báo cáo mới" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(api.savePage).toHaveBeenCalledWith("ws", expect.objectContaining({ title: "Báo cáo mới" })));
  });

  it("moves the first card down and removes a card", async () => {
    const { container } = setup();
    fireEvent.click(within(container.querySelector('[data-card-id="kpi"]') as HTMLElement).getByRole("button", { name: "Tùy chọn thẻ" }));
    fireEvent.click(screen.getByRole("button", { name: "Xuống" }));
    await waitFor(() => expect(api.savePage).toHaveBeenLastCalledWith("ws", expect.objectContaining({ items: expect.arrayContaining([]) })));
    expect(vi.mocked(api.savePage).mock.calls.at(-1)?.[1].items.map((item) => item.id)).toEqual(["chart", "kpi", "note", "gone"]);

    fireEvent.click(within(container.querySelector('[data-card-id="note"]') as HTMLElement).getByRole("button", { name: "Tùy chọn thẻ" }));
    fireEvent.click(screen.getByRole("button", { name: "Gỡ khỏi trang" }));
    await waitFor(() => expect(container.querySelector('[data-card-id="note"]')).not.toBeInTheDocument());
  });

  it("restores the prior order and shows server detail when saving fails", async () => {
    vi.mocked(api.savePage).mockRejectedValueOnce(new ApiError(400, "Kết quả không thuộc workspace"));
    const { container } = setup();
    fireEvent.click(within(container.querySelector('[data-card-id="kpi"]') as HTMLElement).getByRole("button", { name: "Tùy chọn thẻ" }));
    fireEvent.click(screen.getByRole("button", { name: "Xuống" }));
    expect([...container.querySelectorAll(".page-card")].map((node) => node.getAttribute("data-card-id")).slice(0, 2)).toEqual(["chart", "kpi"]);
    expect(await screen.findByText("Kết quả không thuộc workspace")).toBeInTheDocument();
    expect([...container.querySelectorAll(".page-card")].map((node) => node.getAttribute("data-card-id")).slice(0, 2)).toEqual(["kpi", "chart"]);
  });

  it("adds a note and immediately opens its editor", async () => {
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Thêm ghi chú" }));
    const editor = await screen.findByRole("textbox", { name: "Nội dung ghi chú" });
    expect(editor).toHaveValue("Ghi chú mới");
    expect(vi.mocked(api.savePage).mock.calls.at(-1)?.[1].items.at(-1)).toMatchObject({ kind: "note", width: 6, text: "Ghi chú mới" });
  });

  it("hides card menus while presenting and exits on Escape", () => {
    const onExit = vi.fn();
    setup(page, true, onExit);
    expect(screen.queryByRole("button", { name: "Tùy chọn thẻ" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Thêm ghi chú" })).not.toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onExit).toHaveBeenCalledTimes(1);
  });

  it("shows report action only for result cards and submits selected cards", async () => {
    const onReport = vi.fn(async () => undefined);
    setup(page, false, vi.fn(), onReport);
    fireEvent.click(screen.getByRole("button", { name: "Viết báo cáo" }));
    const dialog = screen.getByRole("dialog", { name: "Viết báo cáo" });
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /Tổng doanh thu/ }));
    fireEvent.change(within(dialog).getByLabelText("Cho trợ lý phân tích thêm"), { target: { value: "2" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Viết báo cáo" }));
    await waitFor(() => expect(onReport).toHaveBeenCalledWith({
      cards: [{ session_id: "s1", result_id: "kq_chart" }], extra: 2, focus: "",
    }));
  });

  it("hides report action when the page has no usable result card", () => {
    setup({ ...page, items: page.items.filter((item) => item.kind === "note") });
    expect(screen.queryByRole("button", { name: "Viết báo cáo" })).not.toBeInTheDocument();
  });
});
