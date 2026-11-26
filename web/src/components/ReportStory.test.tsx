import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../api/client";
import type { MarkdownReport, ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { sessionLoaded, type LiveReport } from "../store/appSlice";
import { ReportPreparing, ReportStory } from "./ReportStory";

vi.mock("vega-embed", () => ({ default: vi.fn(async () => ({ view: { toImageURL: vi.fn(async () => "data:image/png;base64,x"), toSVG: vi.fn(async () => "<svg data-drawn=\"1\" />"), finalize: vi.fn() } })) }));

const chartRecord = (id: string): ResultRecord => ({
  id, parent_id: null, question: `Nguồn ${id}`, model_id: "fake", created_at: "", status: "ok", tables_used: [],
  columns: [{ name: "vung", duckdb_type: "VARCHAR", kind: "str" }, { name: "so", duckdb_type: "BIGINT", kind: "num" }],
  rows: [["SP", 41746], ["RJ", 9000]], row_count: 2, truncated: false, ordered: false, sql: null, attempts: [], error: null,
  plan: null, warnings: [], timings_ms: {}, usage: {},
});
const charts = [{ ref: "F1", session_id: "s9", result_id: "kq_1", question: "Doanh thu theo vùng?" }, { ref: "F2", session_id: "s9", result_id: "kq_2", question: "Xu hướng?" }];
const markdown = [
  "# Doanh thu theo vùng", "", "Phạm vi dữ liệu và thông điệp chính.", "", "## Tóm tắt điều hành", "", "- São Paulo dẫn đầu với 41.746.", "",
  "## São Paulo dẫn đầu", "", "Câu dẫn sang biểu đồ.", "", "![Doanh thu theo vùng](chart://F1)", "", "Diễn giải số liệu.", "",
  "## Đề xuất quyết định", "", "1. **Giữ giá** — Căn cứ: São Paulo chiếm 41.746. Hành động: rà soát tồn kho. Chỉ số theo dõi: doanh thu. Ưu tiên: Cao.", "",
  "## Lưu ý và giới hạn", "", "- Cần kiểm chứng nguyên nhân.",
].join("\n");
const report: MarkdownReport = { format: "markdown", title: "Doanh thu theo vùng", markdown, charts, checked: { kept: 5, replaced: 1, dropped: 2, decisions: 1 }, source: "llm", edited: false, page: null };
const saved: ResultRecord = { ...chartRecord("kq_9"), question: "Viết báo cáo", question_type: "report", report };

const live = (overrides: Partial<LiveReport> = {}): LiveReport => ({ title: "Doanh thu theo vùng", charts, draft: "", final: null, ...overrides });
function renderStory(node: (store: ReturnType<typeof makeStore>) => React.ReactElement) {
  const store = makeStore();
  store.dispatch(sessionLoaded({ sid: "s1", results: [] }));
  const view = render(<Provider store={store}>{node(store)}</Provider>);
  return { store, ...view, again: (next: React.ReactElement) => view.rerender(<Provider store={store}>{next}</Provider>) };
}

describe("ReportStory", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "result").mockImplementation(async (_sid, rid) => chartRecord(rid));
  });

  describe("while it is being written", () => {
    it("shows the status line, fades the last two blocks, locks Sửa and loads each chart once however often the draft grows", async () => {
      const first = ["# Doanh thu", "Mở đầu.", "![Doanh thu theo vùng](chart://F1)", "Diễn giải"].join("\n\n");
      const { container, again } = renderStory(() => <ReportStory sid="s1" live={live({ draft: first })} />);
      expect(screen.getByRole("button", { name: "Sửa" })).toBeDisabled();
      expect(screen.getByText("Đang viết…")).toBeInTheDocument();
      expect(screen.getByText("Đang viết báo cáo…")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Đậm" })).toBeDisabled();
      expect(screen.queryByRole("button", { name: "Sao chép nội dung" })).not.toBeInTheDocument();
      await waitFor(() => expect(container.querySelector("figure")).not.toBeNull());
      await waitFor(() => expect(screen.getByText("Diễn giải")).toBeInTheDocument());
      expect(container.querySelectorAll(".story-fade-1")).toHaveLength(1);
      expect(container.querySelectorAll(".story-fade-2")).toHaveLength(1);
      expect(container.querySelector(".story-fade-1")).toHaveTextContent("Diễn giải");
      expect(container.querySelector(".story-fade-2")).toBe(container.querySelector("figure"));
      const chartCalls = () => vi.mocked(api.result).mock.calls.filter(([, rid]) => rid === "kq_1").length;
      again(<ReportStory sid="s1" live={live({ draft: `${first} thêm một ít.` })} />);
      again(<ReportStory sid="s1" live={live({ draft: [`${first} thêm một ít.`, "## Mục hai", "Chữ."].join("\n\n") })} />);
      await waitFor(() => expect(screen.getByText("Chữ.")).toBeInTheDocument());
      await waitFor(() => expect(chartCalls()).toBe(1));
      await new Promise((resolve) => setTimeout(resolve, 50));
      expect(chartCalls()).toBe(1);
      expect(vi.mocked(api.result)).toHaveBeenCalledWith("s9", "kq_1");
      expect(vi.mocked(api.result).mock.calls.filter(([, rid]) => rid === "kq_2")).toHaveLength(0);
    });

    it("centres the status line before any text and puts it after the last block once text has come", async () => {
      const { container, again } = renderStory(() => <ReportStory sid="s1" live={live({ draft: "" })} />);
      expect(container.querySelector(".story-status.centered")).not.toBeNull();
      again(<ReportStory sid="s1" live={live({ draft: "# Tiêu đề\n\nĐoạn." })} />);
      await waitFor(() => expect(container.querySelector(".story-status:not(.centered)")).not.toBeNull());
      expect(container.querySelector(".story-body")!.lastElementChild).toBe(container.querySelector(".story-status"));
    });

    it("keeps typing on the final text instead of jumping, stays in the writing state until it is done and shows all of it on Hiện hết", async () => {
      const first = "Mở đầu bài viết. ".repeat(3).slice(0, 50);
      const long = ["# Doanh thu theo vùng", ...Array.from({ length: 60 }, (_, index) => `Đoạn số ${index} nói về doanh thu và đơn hàng.`)].join("\n\n");
      const { container, again } = renderStory(() => <ReportStory sid="s1" live={live({ draft: first })} />);
      const length = () => container.querySelector(".story-body")!.textContent!.length;
      await waitFor(() => expect(screen.getByText(first.trim(), { exact: false })).toBeInTheDocument());
      again(<ReportStory sid="s1" live={live({ draft: first, final: long, checked: report.checked })} />);
      const early = length();
      expect(early).toBeLessThan(long.length / 2);
      await waitFor(() => expect(length()).toBeGreaterThan(early + 30));
      const later = length();
      expect(later).toBeLessThan(long.length);
      expect(screen.getByText("Đang viết…")).toBeInTheDocument();
      expect(screen.getByText("Đang viết báo cáo…")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Sao chép nội dung" })).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Hiện hết" }));
      await waitFor(() => expect(screen.getByText("Đoạn số 59 nói về doanh thu và đơn hàng.")).toBeInTheDocument());
      await waitFor(() => expect(screen.queryByText("Đang viết…")).not.toBeInTheDocument());
      expect(screen.getByRole("button", { name: "Sao chép nội dung" })).toBeInTheDocument();
    });

    it("shows a hint with the number of charts before any text has come", () => {
      renderStory(() => <ReportStory sid="s1" live={live({ draft: "" })} />);
      expect(screen.getByText("Trợ lý đang đọc 2 biểu đồ và sắp xếp ý")).toBeInTheDocument();
    });

    it("goes on typing from where the live text stopped when the saved record arrives, and then offers the toolbar", async () => {
      const { container, again } = renderStory(() => <ReportStory sid="s1" live={live({ final: markdown, checked: report.checked })} />);
      await waitFor(() => expect(container.querySelector(".story-body")!.textContent!.length).toBeGreaterThan(20));
      again(<ReportStory key="kq_9" sid="s1" record={saved} />);
      expect(screen.getByText("Đang viết…")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Sửa" })).toBeDisabled();
      fireEvent.click(screen.getByRole("button", { name: "Hiện hết" }));
      await waitFor(() => expect(screen.getByRole("heading", { name: "Lưu ý và giới hạn" })).toBeInTheDocument());
      await waitFor(() => expect(screen.getByRole("button", { name: "Sao chép nội dung" })).toBeEnabled());
    });

    it("shows the whole text at once with prefers-reduced-motion, with a note only when blocks were replaced or dropped", () => {
      vi.stubGlobal("matchMedia", (query: string) => ({ matches: true, media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn() }));
      try {
        const { container, again } = renderStory(() => <ReportStory sid="s1" live={live({ final: markdown, checked: report.checked })} />);
        expect(screen.getByRole("heading", { name: "Lưu ý và giới hạn" })).toBeInTheDocument();
        expect(screen.queryByText("Đang viết báo cáo…")).not.toBeInTheDocument();
        expect(screen.getByText("Đã kiểm số liệu: một số câu được thay bằng dữ kiện")).toBeInTheDocument();
        expect(container.querySelector(".story-fade-1")).toBeNull();
        again(<ReportStory sid="s1" live={live({ final: markdown, checked: { kept: 5, replaced: 0, dropped: 0, decisions: 1 } })} />);
        expect(screen.queryByText(/Đã kiểm số liệu:/)).not.toBeInTheDocument();
      } finally { vi.unstubAllGlobals(); }
    });

    it("renders raw HTML in the draft as text", async () => {
      const { container } = renderStory(() => <ReportStory sid="s1" live={live({ final: "# <img src=x onerror=alert(1)>\n\n<script>alert(1)</script>", checked: report.checked })} />);
      fireEvent.click(screen.getByRole("button", { name: "Hiện hết" }));
      await waitFor(() => expect(screen.getByText("<script>alert(1)</script>")).toBeInTheDocument());
      expect(container.querySelector("script, img")).toBeNull();
    });
  });

  describe("when finished", () => {
    it("offers copy, export and print, marks the decisions section and shows the check footer", async () => {
      const { container } = renderStory(() => <ReportStory sid="s1" record={saved} />);
      for (const name of ["Sửa", "Sao chép nội dung", "Xuất HTML", "In / PDF"]) expect(screen.getByRole("button", { name })).toBeEnabled();
      expect(screen.queryByText("Đang viết báo cáo…")).not.toBeInTheDocument();
      const decisions = container.querySelector(".story-decisions")!;
      expect(within(decisions as HTMLElement).getByRole("heading", { name: "Đề xuất quyết định" })).toBeInTheDocument();
      expect(decisions.querySelector(".decision-card")).not.toBeNull();
      expect(decisions.querySelector(".priority-pill")).toHaveTextContent("Ưu tiên: Cao");
      expect(decisions.querySelector(".decision-title strong")).toHaveTextContent("Giữ giá");
      expect(container.querySelector(".story-decisions")!.textContent).not.toContain("Lưu ý và giới hạn");
      expect(screen.getByText(/Viết bởi trợ lý ViSight · Số liệu đã được kiểm: 5 khối giữ nguyên, 1 khối thay bằng dữ kiện, 2 khối bị bỏ/)).toBeInTheDocument();
      expect(screen.queryByText(/Đã chỉnh sửa/)).not.toBeInTheDocument();
      await waitFor(() => expect(container.querySelector(".story-chart canvas, .story-chart .chart, .story-chart table")).not.toBeNull());
      expect(container.querySelector(".story-figure figcaption")).toHaveTextContent("Doanh thu theo vùng");
    });

    it("saves an edit as { title, markdown } with the title taken from the first # line", async () => {
      const updated = { ...saved, report: { ...report, title: "Tên mới", markdown: "# Tên mới\n\nNội dung.", source: "user" as const, edited: true } };
      vi.spyOn(api, "saveMarkdownReport").mockResolvedValue(updated);
      renderStory(() => <ReportStory sid="s1" record={saved} />);
      fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
      const area = screen.getByRole("textbox", { name: "Nội dung Markdown" });
      expect(area).toHaveValue(markdown);
      fireEvent.change(area, { target: { value: "# Tên mới\n\nNội dung." } });
      fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
      await waitFor(() => expect(api.saveMarkdownReport).toHaveBeenCalledWith("s1", "kq_9", { title: "Tên mới", markdown: "# Tên mới\n\nNội dung." }));
      await waitFor(() => expect(screen.queryByRole("textbox", { name: "Nội dung Markdown" })).not.toBeInTheDocument());
    });

    it("refuses to save a text without a # title line, and Hủy leaves the report unchanged", async () => {
      vi.spyOn(api, "saveMarkdownReport").mockResolvedValue(saved);
      renderStory(() => <ReportStory sid="s1" record={saved} />);
      fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
      fireEvent.change(screen.getByRole("textbox", { name: "Nội dung Markdown" }), { target: { value: "## Chỉ có mục\n\nChữ." } });
      fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
      expect(await screen.findByText("Báo cáo cần một dòng tiêu đề bắt đầu bằng #")).toBeInTheDocument();
      expect(api.saveMarkdownReport).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole("button", { name: "Hủy" }));
      expect(screen.queryByRole("textbox", { name: "Nội dung Markdown" })).not.toBeInTheDocument();
      expect(screen.getByRole("heading", { name: "Doanh thu theo vùng" })).toBeInTheDocument();
    });

    it("shows a save failure as an error", async () => {
      const { ApiError } = await import("../api/client");
      vi.spyOn(api, "saveMarkdownReport").mockRejectedValue(new ApiError(400, "Không lưu được"));
      renderStory(() => <ReportStory sid="s1" record={saved} />);
      fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
      fireEvent.click(screen.getByRole("button", { name: "Lưu" }));
      expect(await screen.findByRole("alert")).toHaveTextContent("Không lưu được");
    });

    it("inserts Markdown syntax with the editor buttons", () => {
      renderStory(() => <ReportStory sid="s1" record={saved} />);
      fireEvent.click(screen.getByRole("button", { name: "Sửa" }));
      const area = screen.getByRole("textbox", { name: "Nội dung Markdown" }) as HTMLTextAreaElement;
      fireEvent.change(area, { target: { value: "# T\n\nchữ" } });
      area.setSelectionRange(5, 8);
      fireEvent.click(screen.getByRole("button", { name: "Đậm" }));
      expect(area.value).toBe("# T\n\n**chữ**");
    });

    it("copies the Markdown with chart lines turned into [Biểu đồ: ...] and says so for two seconds", async () => {
      const writeText = vi.fn(async () => undefined);
      Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
      vi.useFakeTimers({ shouldAdvanceTime: true });
      try {
        renderStory(() => <ReportStory sid="s1" record={{ ...saved, report: { ...report, edited: true, source: "user" } }} />);
        fireEvent.click(screen.getByRole("button", { name: "Sao chép nội dung" }));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith(markdown.replace("![Doanh thu theo vùng](chart://F1)", "[Biểu đồ: Doanh thu theo vùng]")));
        expect(await screen.findByRole("button", { name: "Đã sao chép" })).toBeInTheDocument();
        expect(screen.getByText(/· Đã chỉnh sửa/)).toBeInTheDocument();
        await act(async () => { await vi.advanceTimersByTimeAsync(2100); });
        expect(screen.getByRole("button", { name: "Sao chép nội dung" })).toBeInTheDocument();
      } finally { vi.useRealTimers(); }
    });

    it("exports an HTML file that carries the drawn charts", async () => {
      const blobs: Blob[] = [];
      const create = vi.fn((blob: Blob) => { blobs.push(blob); return "blob:x"; });
      Object.defineProperty(URL, "createObjectURL", { value: create, configurable: true });
      Object.defineProperty(URL, "revokeObjectURL", { value: vi.fn(), configurable: true });
      vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
      const { container } = renderStory(() => <ReportStory sid="s1" record={saved} />);
      await waitFor(() => expect(container.querySelector(".story-chart .chart")).not.toBeNull());
      await waitFor(() => expect(vi.mocked(api.result)).toHaveBeenCalled());
      await new Promise((resolve) => setTimeout(resolve, 20));
      fireEvent.click(screen.getByRole("button", { name: "Xuất HTML" }));
      await waitFor(() => expect(create).toHaveBeenCalled());
      const html = await new Promise<string>((resolve) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.readAsText(blobs[0]); });
      expect(html).toContain("<h1>Doanh thu theo vùng</h1>");
      expect(html).toContain("data-drawn=\"1\"");
    });

    it("calls window.print for In / PDF", () => {
      const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
      renderStory(() => <ReportStory sid="s1" record={saved} />);
      fireEvent.click(screen.getByRole("button", { name: "In / PDF" }));
      expect(print).toHaveBeenCalled();
    });
  });

  describe("charts inside the text", () => {
    it("shows a retry when a chart cannot be loaded", async () => {
      vi.mocked(api.result).mockRejectedValueOnce(new Error("lỗi"));
      const { container } = renderStory(() => <ReportStory sid="s1" record={saved} />);
      expect(await screen.findByText("Không tải được biểu đồ")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: /Thử lại/ }));
      await waitFor(() => expect(container.querySelector(".story-chart")).not.toBeNull());
      expect(vi.mocked(api.result).mock.calls.filter(([, rid]) => rid === "kq_1")).toHaveLength(2);
    });

    it("takes a result of the open session from the store instead of asking again", async () => {
      const { container } = renderStory((store) => {
        store.dispatch(sessionLoaded({ sid: "s9", results: [chartRecord("kq_1")] }));
        return <ReportStory sid="s9" record={saved} />;
      });
      await waitFor(() => expect(container.querySelector(".story-chart")).not.toBeNull());
      expect(api.result).not.toHaveBeenCalled();
    });
  });
});

describe("ReportPreparing", () => {
  it("shows how many analysis steps are done", () => {
    render(<ReportPreparing done={2} total={5} />);
    expect(screen.getByText("Đang chuẩn bị số liệu…")).toBeInTheDocument();
    expect(screen.getByText("2/5 bước phân tích đã xong")).toBeInTheDocument();
  });
});
