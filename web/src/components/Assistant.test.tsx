import { act, fireEvent, render, screen } from "@testing-library/react";
import { Provider } from "react-redux";
import { describe, expect, it, vi } from "vitest";

import { api } from "../api/client";
import type { ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { eventReceived, questionStarted, resultLoaded, sessionLoaded, viewResult, workspaceChanged } from "../store/appSlice";
import { Assistant } from "./Assistant";

const base = (id: string, question: string): ResultRecord => ({
  id, parent_id: null, question, model_id: "fake", created_at: "", status: "ok", tables_used: [], columns: [], rows: [],
  row_count: 0, truncated: false, ordered: false, sql: null, attempts: [], error: null, plan: null, warnings: [], timings_ms: {}, usage: {},
});

describe("Assistant report timeline", () => {
  it("hides attached report children, keeps orphans, and opens report items", () => {
    const child = { ...base("kq_2", "Phân tích đã gắn"), origin: "report" as const };
    const orphan = { ...base("kq_3", "Phân tích mồ côi"), origin: "report" as const };
    const report = {
      ...base("kq_4", "Viết báo cáo"), question_type: "report" as const,
      report_steps: [{ question: "Xu hướng?", status: "ok" as const, result_id: "kq_2" }],
      report: {
        title: "Đơn hàng", context: "", summary: ["Tăng", "Ổn định", "Cần theo dõi", "Ẩn mục bốn"], summary_source: "facts" as const,
        sections: [], checks: [], recommendations: [], limitations: [], source: "facts" as const, edited: false,
      },
    };
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "s1", results: [child, orphan, report] }));
    const onOpen = vi.fn();
    render(<Provider store={store}><Assistant onAsk={vi.fn()} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={onOpen} /></Provider>);

    expect(screen.queryByText("Phân tích đã gắn")).not.toBeInTheDocument();
    expect(screen.getByText("Phân tích mồ côi")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mở báo cáo" })).toBeInTheDocument();
    expect(screen.queryByText("Ẩn mục bốn")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Đã chạy 1 phân tích" }));
    fireEvent.click(screen.getByRole("button", { name: /Xu hướng\?/ }));
    expect(onOpen).toHaveBeenCalledWith("kq_2");
  });

  it("keeps results of origin manual out of the chat (T50c)", () => {
    const manual = { ...base("kq_5", "Cột đứng: tong_gia theo danh_muc"), origin: "manual" as const };
    const asked = base("kq_6", "Số đơn theo tháng");
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "s1", results: [manual, asked] }));
    render(<Provider store={store}><Assistant onAsk={vi.fn()} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={vi.fn()} /></Provider>);
    expect(screen.queryByText("Cột đứng: tong_gia theo danh_muc")).not.toBeInTheDocument();
    expect(screen.getByText("Số đơn theo tháng")).toBeInTheDocument();
  });

  it("still greets and offers starter questions when the only result is a manual chart (T50d)", async () => {
    vi.spyOn(api, "starters").mockResolvedValue({ questions: ["Có bao nhiêu đơn?"] } as Awaited<ReturnType<typeof api.starters>>);
    const manual = { ...base("kq_5", "Cột đứng: tong_gia theo danh_muc"), origin: "manual" as const };
    const store = makeStore();
    store.dispatch(workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
    store.dispatch(sessionLoaded({ sid: "s1", results: [manual] }));
    render(<Provider store={store}><Assistant onAsk={vi.fn()} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={vi.fn()} /></Provider>);
    expect(screen.getByText("Hỏi bất cứ điều gì về dữ liệu của bạn.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Có bao nhiêu đơn?" })).toBeInTheDocument();
  });
});

describe("Assistant answer prose (T25l, T49)", () => {
  const renderOne = (record: ResultRecord) => {
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "s1", results: [record] }));
    return render(<Provider store={store}><Assistant onAsk={vi.fn()} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={vi.fn()} /></Provider>);
  };
  const refs = (count: number) => Array.from({ length: count }, (_, index) => ({ id: `k/${index}`, title: `Mục ${index}` }));

  it("shows no context block, knowledge chips or table chips for an answer", () => {
    renderOne({ ...base("kq_1", "Hỏi"), knowledge_refs: refs(35), knowledge_top_refs: refs(3), knowledge_used: ["Quy ước"], tables_used: ["a", "b", "c", "d", "e"] });
    expect(screen.queryByText("Ngữ cảnh đã dùng")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Xem tri thức:/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Xem bảng/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^\+\d+$/ })).not.toBeInTheDocument();
  });

  it("drops the row-count line of an ok answer but keeps it for other statuses", () => {
    const { unmount } = renderOne({ ...base("kq_1", "Hỏi"), row_count: 7, columns: [{ name: "x", duckdb_type: "BIGINT", kind: "num" as const }] });
    expect(screen.queryByText(/dòng ×/)).not.toBeInTheDocument();
    unmount();
    renderOne({ ...base("kq_2", "Hỏi"), status: "error", error: "Hỏng" });
    expect(screen.getByText(/Hỏng/)).toBeInTheDocument();
  });

  it("answers with only the first two facts as one unframed paragraph when there is no insight", () => {
    const { container } = renderOne({ ...base("kq_1", "Hỏi"), facts: ["Doanh thu đạt 42 triệu", "Tăng 5% so với tháng trước.", "Dữ kiện thứ ba"], insight: "", insight_source: "" });
    const prose = container.querySelector(".insight-prose");
    expect(prose).not.toBeNull();
    expect(prose).toHaveTextContent("Doanh thu đạt 42 triệu. Tăng 5% so với tháng trước.");
    expect(prose).not.toHaveTextContent("Dữ kiện thứ ba");
    expect(container.querySelector(".insight-text")).not.toBeInTheDocument();
    expect(screen.queryByText("Số liệu chính")).not.toBeInTheDocument();
  });

  it("prefers the insight over facts and never shows a Số liệu chính box", () => {
    const { container } = renderOne({ ...base("kq_1", "Hỏi"), facts: ["Một", "Hai"], insight: "Nhận định tổng hợp.", insight_source: "facts" });
    expect(container.querySelector(".insight-prose")).toHaveTextContent("Nhận định tổng hợp.");
    expect(container.querySelector(".insight-prose")).not.toHaveTextContent("Một");
    expect(screen.queryByText("Số liệu chính")).not.toBeInTheDocument();
  });
});

describe("Assistant structured insight (T53c)", () => {
  const parts = { ket_luan: "Doanh thu tăng mạnh.", phat_hien: ["Quý 2 cao nhất", "Quý 1 thấp nhất"], luu_y: "Chỉ có 4 quý.", gia_thuyet: "Có thể do khuyến mãi." };
  const mount = (store: ReturnType<typeof makeStore>) => render(<Provider store={store}><Assistant onAsk={vi.fn()} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={vi.fn()} /></Provider>);
  const withRecord = (record: ResultRecord) => { const store = makeStore(); store.dispatch(sessionLoaded({ sid: "s1", results: [record] })); return mount(store); };

  it("shows the bold conclusion, two bullets, the note line and the hypothesis block", () => {
    const { container } = withRecord({ ...base("kq_1", "Hỏi"), insight: "chuỗi cũ", insight_parts: parts, insight_source: "llm" });
    expect(container.querySelector(".insight-conclusion")).toHaveTextContent("Doanh thu tăng mạnh.");
    expect(container.querySelectorAll(".insight-findings li")).toHaveLength(2);
    expect(container.querySelector(".insight-note")).toHaveTextContent("Lưu ý: Chỉ có 4 quý.");
    expect(container.querySelector(".insight-hypothesis")).toHaveTextContent("Giả thuyết (cần kiểm chứng): Có thể do khuyến mãi.");
    expect(container.querySelector(".insight-prose")).not.toBeInTheDocument();
  });

  it("omits the hypothesis block and the note line when they are empty", () => {
    const { container } = withRecord({ ...base("kq_1", "Hỏi"), insight_parts: { ...parts, luu_y: "", gia_thuyet: "" }, insight_source: "llm" });
    expect(container.querySelector(".insight-hypothesis")).not.toBeInTheDocument();
    expect(container.querySelector(".insight-note")).not.toBeInTheDocument();
    expect(screen.queryByText(/Giả thuyết/)).not.toBeInTheDocument();
  });

  it("falls back to the plain insight string for an old record", () => {
    const { container } = withRecord({ ...base("kq_1", "Hỏi"), insight: "Nhận định cũ.", insight_source: "llm" });
    expect(container.querySelector(".insight-prose")).toHaveTextContent("Nhận định cũ.");
    expect(container.querySelector(".insight-view")).not.toBeInTheDocument();
  });

  it("renders the structure in the running message from the SSE insight event", () => {
    const store = makeStore();
    store.dispatch(questionStarted("Hỏi"));
    store.dispatch(eventReceived({ event: "insight", data: { text: "x", source: "llm", next_questions: [], parts, dropped: 0 } }));
    expect(store.getState().app.ask.insightParts).toEqual(parts);
    const { container } = mount(store);
    const live = container.querySelector(".live-message");
    expect(live?.querySelector(".insight-conclusion")).toHaveTextContent("Doanh thu tăng mạnh.");
    expect(live?.querySelector(".insight-hypothesis")).toHaveTextContent("Giả thuyết (cần kiểm chứng):");
  });
});

describe("Assistant full records and follow-up chip (T25l)", () => {
  const kpi = { ...base("kq_1", "Tổng"), columns: [{ name: "n", duckdb_type: "BIGINT", kind: "num" as const, computed: true }], row_count: 1, sql: "SELECT 1" };
  const mount = (store: ReturnType<typeof makeStore>) => render(<Provider store={store}><Assistant onAsk={vi.fn()} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={vi.fn()} /></Provider>);

  it("renders the mini chart from the full record once it is loaded, even though the list holds a summary", () => {
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "s1", results: [{ ...kpi, rows: undefined }] }));
    store.dispatch(resultLoaded({ ...kpi, rows: [[42]] }));
    const { container } = mount(store);
    expect(container.querySelector(".mini-chart-kpi")).toHaveTextContent("42");
    expect(container.querySelector(".skeleton")).not.toBeInTheDocument();
  });

  it("offers a follow-up chip only for ok records with SQL that are neither reports nor documents", () => {
    const doc = { ...kpi, id: "kq_2", document: { summary: [], issues: [], relations: [], conventions: [], tables: [] } };
    const report = { ...kpi, id: "kq_3", question_type: "report" as const };
    const noSql = { ...kpi, id: "kq_4", sql: null };
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "s1", results: [kpi, doc, report, noSql] }));
    const { unmount } = mount(store);
    for (const [id, shown] of [["kq_1", true], ["kq_2", false], ["kq_3", false], ["kq_4", false]] as const) {
      act(() => { store.dispatch(viewResult(id)); });
      expect(screen.queryByText(`Hỏi tiếp từ ${id}`) !== null).toBe(shown);
    }
    unmount();
  });
});

describe("Assistant bubbles and session bar (T44)", () => {
  const mount = (record: ResultRecord, props: { wid?: string } = {}) => {
    const store = makeStore();
    store.dispatch(sessionLoaded({ sid: "s1", results: [record], sessions: [{ id: "s1", workspace_id: "ws", title: "Phân tích", created_at: "", updated_at: "", result_count: 1 }] }));
    return render(<Provider store={store}><Assistant {...props} onAsk={vi.fn()} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={vi.fn()} /></Provider>);
  };

  it("puts prose and clarify text in the answer bubble", () => {
    const { container, unmount } = mount({ ...base("kq_1", "Hỏi"), insight: "Nhận định." });
    expect(container.querySelector(".insight-prose")).toHaveClass("answer-bubble");
    unmount();
    const clarify = { ...base("kq_2", "Mơ hồ"), status: "clarify" as const, plan: { in_scope: true, scope_reason: "Bạn muốn nói tháng nào?", intent: "", answer_shape: "other" as const, tables: [], suggestions: [] } };
    mount(clarify);
    expect(screen.getByText("Bạn muốn nói tháng nào?")).toHaveClass("answer-bubble");
  });

  it("gives error answers the error bubble", () => {
    mount({ ...base("kq_3", "Lỗi"), status: "error" as const, error: "Hỏng rồi" });
    const bubble = screen.getByText("Hỏng rồi");
    expect(bubble).toHaveClass("answer-bubble");
    expect(bubble).toHaveClass("error");
  });

  it("renders the session bar above the chat only with a workspace id", () => {
    const { unmount } = mount(base("kq_4", "Hỏi"));
    expect(screen.queryByRole("button", { name: "Đoạn chat mới" })).not.toBeInTheDocument();
    unmount();
    mount(base("kq_4", "Hỏi"), { wid: "ws" });
    expect(screen.getByRole("button", { name: "Đoạn chat mới" })).toBeInTheDocument();
    expect(screen.getByText("Phân tích")).toBeInTheDocument();
  });
});
