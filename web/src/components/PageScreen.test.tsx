import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, api } from "../api/client";
import type { PageView, ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { pageLoaded, pagesLoaded, sessionLoaded } from "../store/appSlice";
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
const page: PageView = { id: "p1", title: "Báo cáo", subtitle: "Tổng quan", updated_at: null, items: [
  { id: "kpi", kind: "kpi", width: 2, session_id: "s1", result_id: kpi.id, encoding: { chartKind: "kpi", channels: { y: { field: "Tổng", aggregate: "none" } }, ordered: false }, missing: false, result: kpi },
  { id: "chart", kind: "chart", width: 3, session_id: "s1", result_id: chart.id, encoding: { chartKind: "barV", channels: { x: { field: "Nhóm", aggregate: "none" }, y: { field: "Giá trị", aggregate: "none" } }, ordered: false }, missing: false, result: chart },
  { id: "note", kind: "note", width: 6, text: "Dòng một\nDòng hai", missing: false, result: null },
  { id: "gone", kind: "table", width: 3, session_id: "s1", result_id: "kq_gone", missing: true, result: null },
] };

function setup(value = page, presenting = false, onExitPresenting = vi.fn(), onReport = vi.fn(async () => undefined)) {
  const store = makeStore();
  store.dispatch(sessionLoaded({ sid: "s1", results: [kpi, chart], sessions: [{ id: "s1", workspace_id: "ws", title: "Phiên sáng", created_at: "", updated_at: "", result_count: 2 }] }));
  store.dispatch(pagesLoaded([{ id: "p1", title: value.title, position: 0, cards: 2, updated_at: null }]));
  store.dispatch(pageLoaded(value));
  const view = render(<Provider store={store}><PageScreen wid="ws" presenting={presenting} onExitPresenting={onExitPresenting} loadError="" onRetry={vi.fn()} onReport={onReport} /></Provider>);
  return { store, onExitPresenting, onReport, ...view };
}

describe("PageScreen", () => {
  afterEach(() => { vi.useRealTimers(); });
  beforeEach(() => { localStorage.clear(); vi.restoreAllMocks(); vi.spyOn(api, "savePageById").mockImplementation(async (_wid, pid, body) => ({ ...body, id: pid, updated_at: "now", items: body.items.map((item) => ({ ...item, missing: false, result: page.items.find((old) => old.id === item.id)?.result ?? null })) })); });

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
    const input = screen.getByRole("textbox", { name: "Tiêu đề trang tổng quan" });
    fireEvent.change(input, { target: { value: "Báo cáo mới" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(api.savePageById).toHaveBeenCalledWith("ws", "p1", expect.objectContaining({ title: "Báo cáo mới" })));
  });

  it("moves the first card down and removes a card", async () => {
    const { container } = setup();
    fireEvent.click(within(container.querySelector('[data-card-id="kpi"]') as HTMLElement).getByRole("button", { name: "Tùy chọn thẻ" }));
    fireEvent.click(screen.getByRole("button", { name: "Xuống" }));
    await waitFor(() => expect(api.savePageById).toHaveBeenLastCalledWith("ws", "p1", expect.objectContaining({ items: expect.arrayContaining([]) })));
    expect(vi.mocked(api.savePageById).mock.calls.at(-1)?.[2].items.map((item) => item.id)).toEqual(["chart", "kpi", "note", "gone"]);

    fireEvent.click(within(container.querySelector('[data-card-id="note"]') as HTMLElement).getByRole("button", { name: "Tùy chọn thẻ" }));
    fireEvent.click(screen.getByRole("button", { name: "Xóa khỏi trang" }));
    await waitFor(() => expect(container.querySelector('[data-card-id="note"]')).not.toBeInTheDocument());
  });

  it("restores the prior order and shows server detail when saving fails", async () => {
    vi.mocked(api.savePageById).mockRejectedValueOnce(new ApiError(400, "Kết quả không thuộc workspace"));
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
    expect(vi.mocked(api.savePageById).mock.calls.at(-1)?.[2].items.at(-1)).toMatchObject({ kind: "note", width: 6, text: "Ghi chú mới" });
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
      page: { title: "Báo cáo", subtitle: "Tổng quan", notes: ["Dòng một\nDòng hai"] },
    }));
  });

  it("hides report action when the page has no usable result card", () => {
    setup({ ...page, items: page.items.filter((item) => item.kind === "note") });
    expect(screen.queryByRole("button", { name: "Viết báo cáo" })).not.toBeInTheDocument();
  });
});

const laidOut = (layouts: Record<string, { x: number; y: number; w: number; h: number }>): PageView => ({ ...page, items: page.items.filter((item) => !item.missing).map((item) => ({ ...item, layout: layouts[item.id] })) });
const board = laidOut({ kpi: { x: 0, y: 0, w: 3, h: 3 }, chart: { x: 3, y: 0, w: 6, h: 8 }, note: { x: 0, y: 8, w: 12, h: 3 } });
const UNIT = (1200 - 12 * 11) / 12 + 12; // column pitch used while nothing is measured (jsdom)
const ROW = 52;
const savedItems = () => vi.mocked(api.savePageById).mock.calls.at(-1)![2].items;
const layoutOf = (id: string) => savedItems().find((item) => item.id === id)?.layout;
const openLayout = (edit: boolean) => {
  fireEvent.click(screen.getByRole("tab", { name: "Bố cục" }));
  if (edit) fireEvent.click(screen.getByRole("button", { name: "Chỉnh sửa" }));
};
const tile = (container: HTMLElement, id: string) => container.querySelector(`.page-tile[data-card-id="${id}"]`) as HTMLElement;
function dragBy(grip: Element, dx: number, dy: number) {
  fireEvent.pointerDown(grip, { clientX: 500, clientY: 500, button: 0, pointerId: 1 });
  fireEvent.pointerMove(window, { clientX: 500 + dx, clientY: 500 + dy, pointerId: 1 });
  fireEvent.pointerUp(window, { clientX: 500 + dx, clientY: 500 + dy, pointerId: 1 });
}

describe("PageScreen notebook and layout (T46)", () => {
  afterEach(() => { vi.useRealTimers(); });
  beforeEach(() => { localStorage.clear(); vi.restoreAllMocks(); vi.spyOn(api, "savePageById").mockImplementation(async (_wid, pid, body) => ({ ...body, id: pid, updated_at: "now", items: body.items.map((item) => ({ ...item, missing: false, result: page.items.find((old) => old.id === item.id)?.result ?? null })) })); });

  it("labels notebook cells, toggles SQL, and remembers the selected tab", () => {
    setup();
    expect(screen.getByText("Chỉ số", { selector: ".notebook-label" })).toBeInTheDocument();
    expect(screen.getAllByText("Ghi chú", { selector: ".notebook-label" }).length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/kq_\w+ ·|ghi_chu_\d/);
    const main = document.querySelector(".page-screen")!;
    const strip = main.querySelector(".page-strip");
    expect(strip).not.toBeNull();
    expect(main.querySelector(".page-scroll")).not.toBeNull();
    expect(main.querySelector(".page-scroll")!.contains(strip)).toBe(false);
    expect(main.querySelector(".page-scroll .page-frame")).not.toBeNull();
    expect(screen.getByText("Tổng doanh thu", { selector: ".notebook-title" })).toBeInTheDocument();
    expect(screen.queryByText("Câu hỏi: Tổng doanh thu")).not.toBeInTheDocument();
    expect(screen.queryByText("SELECT 1")).not.toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Xem SQL" })[0]);
    expect(screen.getByText("SELECT 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Bố cục" }));
    expect(localStorage.getItem("viqa.page-tab")).toBe("layout");
    expect(screen.getByRole("tab", { name: "Bố cục" })).toHaveAttribute("aria-selected", "true");
  });

  it("saves hidden=true when Hiện ở Bố cục is unchecked and drops the card from the layout tab", async () => {
    const { container } = setup(board);
    fireEvent.click(within(container.querySelector('[data-card-id="kpi"]') as HTMLElement).getByRole("checkbox", { name: "Hiện ở Bố cục" }));
    await waitFor(() => expect(savedItems().find((item) => item.id === "kpi")?.hidden).toBe(true));
    openLayout(false);
    expect(tile(container, "kpi")).toBeNull();
    expect(tile(container, "chart")).not.toBeNull();
  });

  it("auto-places legacy cards without a layout and sends a layout for every card on the first save", async () => {
    const { container } = setup();
    openLayout(false);
    expect(tile(container, "kpi").style.left).toBe("0px");
    expect(tile(container, "chart").style.left).toBe(`${UNIT * 3}px`);
    fireEvent.click(screen.getByRole("tab", { name: "Sổ tay" }));
    fireEvent.click(within(container.querySelector('[data-card-id="note"]') as HTMLElement).getByRole("checkbox", { name: "Hiện ở Bố cục" }));
    await waitFor(() => expect(api.savePageById).toHaveBeenCalled());
    expect(savedItems().every((item) => item.layout && item.layout.w >= 2)).toBe(true);
    expect(savedItems().map((item) => item.width)).toEqual([2, 3, 6, 3]);
  });

  it("shows the question as the notebook title and the kind in the small label", () => {
    const { container } = setup();
    const cell = container.querySelector('.page-card[data-card-id="chart"]') as HTMLElement;
    expect(within(cell).getByText("Biểu đồ", { selector: ".notebook-label" })).toBeInTheDocument();
    expect(cell.querySelector(".card-title")?.textContent).toBe("Doanh thu theo nhóm");
    expect((container.querySelector('.page-card[data-card-id="note"] .card-title') as HTMLElement).textContent).toBe("Ghi chú");
  });

  it("shows the background grid and a visible resize handle only while editing", () => {
    const { container } = setup(board);
    openLayout(false);
    expect(screen.queryByTestId("board-grid")).not.toBeInTheDocument();
    expect(screen.queryAllByTestId("resize-handle")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Chỉnh sửa" }));
    expect(screen.getByTestId("board-grid").children).toHaveLength(12);
    expect(screen.getAllByTestId("resize-handle").length).toBeGreaterThan(0);
    expect(tile(container, "kpi").querySelector(".tile-grip")).not.toBeNull();
  });

  it("has no drag handles in view mode", () => {
    const { container } = setup(board);
    openLayout(false);
    expect(screen.queryByRole("button", { name: "Kéo để di chuyển" })).not.toBeInTheDocument();
    expect(container.querySelector("[data-handle]")).toBeNull();
    expect(tile(container, "kpi")).not.toBeNull();
  });

  it("moves a card by dragging its grip and saves once, 500 ms after the drop", async () => {
    vi.useFakeTimers();
    const { container } = setup(board);
    openLayout(true);
    dragBy(within(tile(container, "kpi")).getByRole("button", { name: "Kéo để di chuyển" }), 3 * UNIT, 0);
    expect(api.savePageById).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(499); });
    expect(api.savePageById).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(api.savePageById).toHaveBeenCalledTimes(1);
    expect(savedItems()).toHaveLength(3);
    expect(savedItems().every((item) => item.layout)).toBe(true);
    expect(layoutOf("kpi")).toMatchObject({ x: 3, y: 0, w: 3, h: 3 });
    expect(layoutOf("chart")?.y).toBeGreaterThanOrEqual(3);
  });

  it("compacts upward: dropping a card into free space below leaves the board unchanged and unsaved", async () => {
    vi.useFakeTimers();
    const { container } = setup(board);
    openLayout(true);
    dragBy(within(tile(container, "kpi")).getByRole("button", { name: "Kéo để di chuyển" }), 0, 10 * ROW);
    await act(async () => { await vi.advanceTimersByTimeAsync(600); });
    expect(api.savePageById).not.toHaveBeenCalled();
    expect(tile(container, "kpi").style.top).toBe("0px");
  });

  it("shows a ghost while dragging and does not save on pointer move", () => {
    vi.useFakeTimers();
    const { container } = setup(board);
    openLayout(true);
    const grip = within(tile(container, "chart")).getByRole("button", { name: "Kéo để di chuyển" });
    fireEvent.pointerDown(grip, { clientX: 10, clientY: 10, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 10 + 2 * UNIT, clientY: 10 + ROW, pointerId: 1 });
    expect(screen.getByTestId("tile-ghost")).toBeInTheDocument();
    expect(api.savePageById).not.toHaveBeenCalled();
    fireEvent.pointerUp(window);
    expect(screen.queryByTestId("tile-ghost")).not.toBeInTheDocument();
  });

  it("resizes from the corner handle within 2x2 and 12 columns", async () => {
    vi.useFakeTimers();
    const wide = laidOut({ kpi: { x: 6, y: 0, w: 3, h: 3 }, chart: { x: 0, y: 0, w: 6, h: 8 }, note: { x: 0, y: 8, w: 12, h: 3 } });
    const { container } = setup(wide);
    openLayout(true);
    const handle = () => tile(container, "chart").querySelector('[data-handle="se"]') as Element;
    dragBy(handle(), 3 * UNIT, 2 * ROW);
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(layoutOf("chart")).toMatchObject({ x: 0, w: 9, h: 10 });
    dragBy(handle(), 40 * UNIT, 0);
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(layoutOf("chart")?.w).toBe(12);
    dragBy(handle(), -60 * UNIT, -60 * ROW);
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(layoutOf("chart")).toMatchObject({ w: 2, h: 2 });
  });

  it("moves and resizes with the keyboard", async () => {
    vi.useFakeTimers();
    const { container } = setup(board);
    openLayout(true);
    const grip = within(tile(container, "kpi")).getByRole("button", { name: "Kéo để di chuyển" });
    fireEvent.keyDown(grip, { key: "ArrowDown" });
    fireEvent.keyDown(grip, { key: "ArrowDown", shiftKey: true });
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(api.savePageById).toHaveBeenCalledTimes(1);
    expect(layoutOf("kpi")).toMatchObject({ x: 0, w: 3, h: 4 });
  });

  it("undoes a move by saving the prior state again", async () => {
    vi.useFakeTimers();
    const { container } = setup(board);
    openLayout(true);
    expect(screen.getByRole("button", { name: "Hoàn tác" })).toBeDisabled();
    dragBy(within(tile(container, "kpi")).getByRole("button", { name: "Kéo để di chuyển" }), 3 * UNIT, 0);
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(layoutOf("kpi")?.x).toBe(3);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Hoàn tác" })); await vi.advanceTimersByTimeAsync(0); });
    expect(api.savePageById).toHaveBeenCalledTimes(2);
    expect(layoutOf("kpi")).toMatchObject({ x: 0, y: 0, w: 3, h: 3 });
    expect(layoutOf("chart")).toMatchObject({ x: 3, y: 0, w: 6, h: 8 });
    expect(screen.getByRole("button", { name: "Làm lại" })).toBeEnabled();
  });

  it("restores the prior layout and shows the error when the layout save fails", async () => {
    vi.useFakeTimers();
    vi.mocked(api.savePageById).mockRejectedValueOnce(new ApiError(400, "Bố cục không hợp lệ"));
    const { container } = setup(board);
    openLayout(true);
    dragBy(within(tile(container, "kpi")).getByRole("button", { name: "Kéo để di chuyển" }), 3 * UNIT, 0);
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(screen.getByText("Bố cục không hợp lệ")).toBeInTheDocument();
    expect(tile(container, "kpi").style.left).toBe("0px");
  });

  it("shows the board read-only while presenting", () => {
    const { container } = setup(board, true);
    expect(tile(container, "kpi")).not.toBeNull();
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Kéo để di chuyển" })).not.toBeInTheDocument();
  });
});
