import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi, type Mock } from "vitest";

import { ApiError, api } from "../api/client";
import type { PageCard, PageSummary, PageView, ReportRequestBody, ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { pageLoaded, pagesLoaded, sessionLoaded } from "../store/appSlice";
import { PageScreen } from "./PageScreen";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), finalize: vi.fn() } })) }));

const record = (index: number): ResultRecord => ({
  id: `kq_${index}`, parent_id: null, question: `Câu hỏi ${index}`, model_id: "fake", created_at: "", status: "ok", tables_used: [],
  columns: [{ name: "Nhóm", duckdb_type: "VARCHAR", kind: "str" }, { name: "Giá trị", duckdb_type: "BIGINT", kind: "num" }], rows: [["A", index]],
  row_count: 1, truncated: false, ordered: false, sql: "SELECT 1", attempts: [], error: null, plan: null, warnings: [], timings_ms: {}, usage: {},
});
const chartCard = (index: number): PageCard => ({
  id: `c${index}`, kind: "table", width: 3, session_id: "s1", result_id: `kq_${index}`, missing: false, result: record(index),
  encoding: { chartKind: "table", channels: {}, ordered: false }, layout: { x: (index % 4) * 3, y: Math.floor(index / 4) * 3, w: 3, h: 3 },
});
const note = (id: string, text: string): PageCard => ({ id, kind: "note", width: 6, text, missing: false, result: null });
const cardsOf = (count: number) => Array.from({ length: count }, (_, index) => chartCard(index + 1));

const summaries: PageSummary[] = [
  { id: "p1", title: "Doanh thu", position: 0, cards: 0, updated_at: null },
  { id: "p2", title: "Khách hàng", position: 1, cards: 0, updated_at: null },
  { id: "p3", title: "Vận chuyển", position: 2, cards: 0, updated_at: null },
];
const view = (id: string, items: PageCard[] = []): PageView => ({ id, title: summaries.find((entry) => entry.id === id)?.title ?? "Trang 4", subtitle: "Mô tả", updated_at: null, items });
const tablist = () => screen.getByRole("tablist", { name: "Trang tổng quan" });
const tabs = () => within(tablist()).getAllByRole("tab");
const names = () => tabs().map((tab) => tab.textContent);

function setup(options: { pages?: PageSummary[]; open?: string; items?: PageCard[]; presenting?: boolean; onReport?: Mock<(body: ReportRequestBody) => Promise<void>> } = {}) {
  const { pages = summaries, open = "p1", items = [], presenting = false, onReport = vi.fn<(body: ReportRequestBody) => Promise<void>>(async () => undefined) } = options;
  const store = makeStore();
  store.dispatch(sessionLoaded({ sid: "s1", results: [], sessions: [] }));
  store.dispatch(pagesLoaded(pages));
  store.dispatch(pageLoaded(view(open, items)));
  const rendered = render(<Provider store={store}><PageScreen wid="ws" presenting={presenting} onExitPresenting={vi.fn()} loadError="" onRetry={vi.fn()} onReport={onReport} /></Provider>);
  return { store, onReport, ...rendered };
}

beforeEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
  vi.spyOn(api, "savePageById").mockImplementation(async (_wid, pid, body) => ({ ...body, id: pid, updated_at: "now", items: body.items.map((item) => ({ ...item, missing: false, result: null })) }));
  vi.spyOn(api, "pageById").mockImplementation(async (_wid, pid) => view(pid));
});

describe("page strip (T60e)", () => {
  it("lists the pages in order and marks the open one", () => {
    setup({ open: "p2" });
    expect(names()).toEqual(["Doanh thu", "Khách hàng", "Vận chuyển"]);
    expect(tabs().map((tab) => tab.getAttribute("aria-selected"))).toEqual(["false", "true", "false"]);
    expect(screen.getByRole("button", { name: "Thêm trang" })).toBeInTheDocument();
  });

  it("creates a page with + and opens it", async () => {
    vi.spyOn(api, "createPage").mockResolvedValue(view("p4"));
    vi.spyOn(api, "pages").mockResolvedValue({ pages: [...summaries, { id: "p4", title: "Trang 4", position: 3, cards: 0, updated_at: null }] });
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Thêm trang" }));
    await waitFor(() => expect(names()).toEqual(["Doanh thu", "Khách hàng", "Vận chuyển", "Trang 4"]));
    expect(api.createPage).toHaveBeenCalledWith("ws");
    expect(tabs()[3]).toHaveAttribute("aria-selected", "true");
    expect(localStorage.getItem("viqa.active-page.ws")).toBe("p4");
  });

  it("shows the server message when the page limit is reached", async () => {
    vi.spyOn(api, "createPage").mockRejectedValue(new ApiError(409, "Tối đa 10 trang"));
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Thêm trang" }));
    expect(await screen.findByText("Tối đa 10 trang")).toBeInTheDocument();
    expect(names()).toHaveLength(3);
  });

  it("saves a waiting change before it opens another page, and remembers that page", async () => {
    const { container } = setup({ items: [chartCard(1)] });
    fireEvent.click(screen.getByRole("tab", { name: "Bố cục" }));
    fireEvent.click(screen.getByRole("button", { name: "Chỉnh sửa" }));
    const grip = within(container.querySelector('.page-tile[data-card-id="c1"]') as HTMLElement).getByRole("button", { name: "Kéo để di chuyển" });
    fireEvent.pointerDown(grip, { clientX: 500, clientY: 500, button: 0, pointerId: 1 });
    fireEvent.pointerMove(window, { clientX: 500 + 3 * 101, clientY: 500, pointerId: 1 });
    fireEvent.pointerUp(window, { clientX: 500 + 3 * 101, clientY: 500, pointerId: 1 });
    expect(api.savePageById).not.toHaveBeenCalled();

    fireEvent.click(tabs()[1]);
    await waitFor(() => expect(api.pageById).toHaveBeenCalledWith("ws", "p2"));
    expect(api.savePageById).toHaveBeenCalledWith("ws", "p1", expect.anything());
    expect(vi.mocked(api.savePageById).mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(api.pageById).mock.invocationCallOrder[0]);
    await waitFor(() => expect(tabs()[1]).toHaveAttribute("aria-selected", "true"));
    expect(localStorage.getItem("viqa.active-page.ws")).toBe("p2");
  });

  it("clears undo history when another page opens", async () => {
    setup({ items: [note("n1", "Ghi chú")] });
    fireEvent.click(screen.getByRole("button", { name: "Thêm ghi chú" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Hoàn tác" })).toBeEnabled());
    fireEvent.click(tabs()[1]);
    await waitFor(() => expect(tabs()[1]).toHaveAttribute("aria-selected", "true"));
    expect(screen.getByRole("button", { name: "Hoàn tác" })).toBeDisabled();
  });
});

describe("renaming pages (T60e)", () => {
  beforeEach(() => {
    vi.spyOn(api, "patchPage").mockImplementation(async (_wid, pid, body) => ({ pages: summaries.map((entry) => entry.id === pid && body.title ? { ...entry, title: body.title } : entry) }));
  });

  it("renames in place on double click and Enter", async () => {
    setup();
    fireEvent.doubleClick(tabs()[0]);
    const input = screen.getByRole("textbox", { name: "Tên trang" });
    fireEvent.change(input, { target: { value: "Báo cáo quý" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(api.patchPage).toHaveBeenCalledWith("ws", "p1", { title: "Báo cáo quý" }));
    await waitFor(() => expect(names()[0]).toBe("Báo cáo quý"));
    expect(screen.getByRole("heading", { name: "Báo cáo quý" })).toBeInTheDocument();
  });

  it("cancels on Escape and ignores an empty name", () => {
    setup();
    fireEvent.doubleClick(tabs()[0]);
    const input = screen.getByRole("textbox", { name: "Tên trang" });
    fireEvent.change(input, { target: { value: "Khác" } });
    fireEvent.keyDown(input, { key: "Escape" });
    expect(screen.queryByRole("textbox", { name: "Tên trang" })).not.toBeInTheDocument();
    fireEvent.doubleClick(tabs()[0]);
    const again = screen.getByRole("textbox", { name: "Tên trang" });
    fireEvent.change(again, { target: { value: "   " } });
    fireEvent.keyDown(again, { key: "Enter" });
    expect(api.patchPage).not.toHaveBeenCalled();
    expect(names()[0]).toBe("Doanh thu");
  });

  it("renames from the menu and from F2", () => {
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn trang" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Đổi tên" }));
    expect(screen.getByRole("textbox", { name: "Tên trang" })).toHaveValue("Doanh thu");
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Tên trang" }), { key: "Escape" });
    fireEvent.keyDown(tabs()[2], { key: "F2" });
    expect(screen.getByRole("textbox", { name: "Tên trang" })).toHaveValue("Vận chuyển");
  });

  it("keeps the big title and the tab as one name", async () => {
    setup();
    fireEvent.click(screen.getByRole("heading", { name: "Doanh thu" }));
    const input = screen.getByRole("textbox", { name: "Tiêu đề trang tổng quan" });
    fireEvent.change(input, { target: { value: "Doanh thu 2026" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(names()[0]).toBe("Doanh thu 2026"));
  });
});

describe("deleting, moving and keyboard (T60e)", () => {
  it("locks Xóa when there is a single page", () => {
    setup({ pages: [summaries[0]] });
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn trang" }));
    expect(screen.getByRole("menuitem", { name: "Xóa" })).toBeDisabled();
  });

  it("asks first, then deletes the open page and opens the one before it", async () => {
    vi.spyOn(api, "deletePage").mockResolvedValue({ pages: [summaries[0], summaries[2]] });
    setup({ open: "p2" });
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn trang" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
    const dialog = screen.getByRole("dialog", { name: "Xóa trang" });
    expect(dialog).toHaveTextContent("Xóa trang «Khách hàng»? Các biểu đồ trên trang này sẽ bị gỡ khỏi Tổng quan, kết quả phân tích gốc vẫn còn.");
    expect(api.deletePage).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Xóa trang" }));
    await waitFor(() => expect(api.deletePage).toHaveBeenCalledWith("ws", "p2"));
    await waitFor(() => expect(api.pageById).toHaveBeenCalledWith("ws", "p1"));
    await waitFor(() => expect(names()).toEqual(["Doanh thu", "Vận chuyển"]));
    expect(tabs()[0]).toHaveAttribute("aria-selected", "true");
  });

  it("does not delete when the confirmation is cancelled", () => {
    vi.spyOn(api, "deletePage").mockResolvedValue({ pages: [] });
    setup({ open: "p2" });
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn trang" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Xóa" }));
    fireEvent.click(within(screen.getByRole("dialog", { name: "Xóa trang" })).getByRole("button", { name: "Hủy" }));
    expect(screen.queryByRole("dialog", { name: "Xóa trang" })).not.toBeInTheDocument();
    expect(api.deletePage).not.toHaveBeenCalled();
  });

  it("moves a page by position and locks the ends", async () => {
    vi.spyOn(api, "patchPage").mockResolvedValue({ pages: [summaries[1], summaries[0], summaries[2]] });
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn trang" }));
    expect(screen.getByRole("menuitem", { name: "Chuyển sang trái" })).toBeDisabled();
    fireEvent.click(screen.getByRole("menuitem", { name: "Chuyển sang phải" }));
    await waitFor(() => expect(api.patchPage).toHaveBeenCalledWith("ws", "p1", { position: 1 }));
    await waitFor(() => expect(names()).toEqual(["Khách hàng", "Doanh thu", "Vận chuyển"]));
  });

  it("duplicates a page and opens the copy", async () => {
    vi.spyOn(api, "duplicatePage").mockResolvedValue(view("p4"));
    vi.spyOn(api, "pages").mockResolvedValue({ pages: [...summaries, { id: "p4", title: "Doanh thu (bản sao)", position: 3, cards: 0, updated_at: null }] });
    setup();
    fireEvent.click(screen.getByRole("button", { name: "Tùy chọn trang" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Nhân bản" }));
    await waitFor(() => expect(api.duplicatePage).toHaveBeenCalledWith("ws", "p1"));
    await waitFor(() => expect(tabs()[3]).toHaveAttribute("aria-selected", "true"));
  });

  it("moves focus with the arrow keys and opens with Enter", async () => {
    setup();
    tabs()[0].focus();
    fireEvent.keyDown(tabs()[0], { key: "ArrowRight" });
    expect(document.activeElement).toBe(tabs()[1]);
    fireEvent.keyDown(tabs()[1], { key: "ArrowLeft" });
    expect(document.activeElement).toBe(tabs()[0]);
    expect(tablist()).toHaveAttribute("role", "tablist");
    fireEvent.click(tabs()[1]);
    await waitFor(() => expect(api.pageById).toHaveBeenCalledWith("ws", "p2"));
  });
});

describe("writing a report from the open page (T60e)", () => {
  const withNotes = (count: number) => [...cardsOf(count), note("n1", "Ghi chú một"), note("n2", ""), note("n3", "x".repeat(600))];

  it("writes at once from five cards, with the page text", async () => {
    const { onReport } = setup({ items: withNotes(5) });
    fireEvent.click(screen.getByRole("button", { name: "Viết báo cáo" }));
    expect(screen.queryByRole("dialog", { name: "Viết báo cáo" })).not.toBeInTheDocument();
    await waitFor(() => expect(onReport).toHaveBeenCalledTimes(1));
    const body = onReport.mock.calls[0][0] as Required<ReportRequestBody>;
    expect(body.cards).toHaveLength(5);
    expect(body.extra).toBe(0);
    expect(body.focus).toBe("");
    expect(body.page.title).toBe("Doanh thu");
    expect(body.page.subtitle).toBe("Mô tả");
    expect(body.page.notes).toHaveLength(2);
    expect(body.page.notes[0]).toBe("Ghi chú một");
    expect(body.page.notes[1]).toHaveLength(500);
    expect(screen.getByRole("button", { name: "Viết báo cáo" })).toHaveAttribute("title", "Viết báo cáo phân tích cho toàn bộ trang này");
  });

  it("opens the dialog under five cards with extra analyses filling up to five", async () => {
    const { onReport } = setup({ items: cardsOf(3) });
    fireEvent.click(screen.getByRole("button", { name: "Viết báo cáo" }));
    const dialog = screen.getByRole("dialog", { name: "Viết báo cáo" });
    expect(onReport).not.toHaveBeenCalled();
    expect(within(dialog).getByText("Trang có 3 biểu đồ. Trợ lý sẽ phân tích thêm các khía cạnh liên quan để báo cáo đủ ý.")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Cho trợ lý phân tích thêm")).toHaveValue("2");
    fireEvent.click(within(dialog).getByRole("button", { name: "Viết báo cáo" }));
    await waitFor(() => expect(onReport).toHaveBeenCalledWith(expect.objectContaining({ extra: 2, page: { title: "Doanh thu", subtitle: "Mô tả", notes: [] } })));
  });

  it.each([[1, "3"], [2, "3"], [4, "1"]])("defaults the extra analyses for %i cards to %s", (count, expected) => {
    setup({ items: cardsOf(count) });
    fireEvent.click(screen.getByRole("button", { name: "Viết báo cáo" }));
    expect(screen.getByLabelText("Cho trợ lý phân tích thêm")).toHaveValue(expected);
  });

  it("sends only the first twelve of thirteen cards", async () => {
    const { onReport } = setup({ items: cardsOf(13) });
    fireEvent.click(screen.getByRole("button", { name: "Viết báo cáo" }));
    await waitFor(() => expect(onReport).toHaveBeenCalledTimes(1));
    const body = onReport.mock.calls[0][0];
    expect(body.cards.map((card) => card.result_id)).toEqual(Array.from({ length: 12 }, (_, index) => `kq_${index + 1}`));
  });

  it("offers no report on a page without result cards", () => {
    setup({ items: [note("n1", "Chỉ ghi chú")] });
    expect(screen.queryByRole("button", { name: "Viết báo cáo" })).not.toBeInTheDocument();
  });
});

describe("presenting pages (T60e)", () => {
  it("hides the strip, shows the counter, and turns the page with PageDown and PageUp", async () => {
    setup({ presenting: true });
    expect(screen.queryByRole("tablist", { name: "Trang tổng quan" })).not.toBeInTheDocument();
    expect(screen.getByText("Trang 1/3")).toBeInTheDocument();
    await act(async () => { fireEvent.keyDown(document, { key: "PageDown" }); });
    await waitFor(() => expect(api.pageById).toHaveBeenCalledWith("ws", "p2"));
    await waitFor(() => expect(screen.getByText("Trang 2/3")).toBeInTheDocument());
    await act(async () => { fireEvent.keyDown(document, { key: "PageUp" }); });
    await waitFor(() => expect(screen.getByText("Trang 1/3")).toBeInTheDocument());
  });
});
