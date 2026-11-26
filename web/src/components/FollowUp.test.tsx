import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Provider } from "react-redux";
import type { ComponentProps } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { bootstrapped, eventReceived, pageLoaded, questionStarted, sessionLoaded, viewResult, workspaceChanged } from "../store/appSlice";
import { api } from "../api/client";
import { Assistant, SAMPLES } from "./Assistant";
import appSource from "../App.tsx?raw";

const result: ResultRecord = {
  id: "kq_1", parent_id: null, question: "Liệt kê sản phẩm", model_id: "fake", created_at: "",
  status: "ok", tables_used: ["products"], columns: [], rows: [], row_count: 3, truncated: false,
  ordered: false, sql: "SELECT * FROM products", attempts: [], error: null, plan: null, warnings: [],
  timings_ms: {}, usage: {}, knowledge_used: ["Quy ước sản phẩm"],
};

afterEach(() => vi.restoreAllMocks());

function assistantStore(results: ResultRecord[] = [result]) {
  const store = makeStore();
  store.dispatch(workspaceChanged({ id: "olist", name: "Olist", origin: "sample" }));
  store.dispatch(bootstrapped({
    health: { status: "ok", dataset: "olist", tables: 1, fake_llm: true },
    schema: { dataset: "olist", conventions_vi: [], foreign_keys: [], tables: [{ name: "products", row_count: 3, description_vi: "", primary_key: [], columns: [] }] },
    models: [
      { id: "fake", label: "Fake", available: true, default: true },
      { id: "local", label: "Local", available: true, default: false },
      { id: "offline", label: "Offline", available: false, default: false },
    ],
  }));
  store.dispatch(sessionLoaded({ sid: "sid", results }));
  return store;
}

function renderAssistant(store = assistantStore(), props: Partial<ComponentProps<typeof Assistant>> = {}) {
  const values = { onAsk: vi.fn(), onStop: vi.fn(), onRetry: vi.fn(), onResult: vi.fn(), onOpen: vi.fn(), ...props };
  const rendered = render(<Provider store={store}><Assistant {...values} /></Provider>);
  return { store, ...values, ...rendered };
}

describe("Assistant starter questions", () => {
  it("loads workspace questions and asks the selected question", async () => {
    const starters = vi.spyOn(api, "starters").mockResolvedValue({ questions: ["Doanh thu theo quý?", "Sản phẩm nào tăng trưởng?"] , cached: false });
    const onAsk = vi.fn();
    renderAssistant(assistantStore([]), { onAsk });

    const question = await screen.findByRole("button", { name: "Doanh thu theo quý?" });
    expect(starters).toHaveBeenCalledWith("olist", "fake");
    fireEvent.click(question);
    expect(onAsk).toHaveBeenCalledWith("Doanh thu theo quý?");
  });

  it("falls back to Olist samples when starter loading fails", async () => {
    vi.spyOn(api, "starters").mockRejectedValue(new Error("offline"));
    renderAssistant(assistantStore([]));

    expect(await screen.findByRole("button", { name: SAMPLES[0] })).toBeInTheDocument();
    expect(screen.queryByText("offline")).not.toBeInTheDocument();
  });

  it("loads starters only once for a workspace", async () => {
    const starters = vi.spyOn(api, "starters").mockResolvedValue({ questions: ["Câu hỏi động?"] , cached: false });
    const view = renderAssistant(assistantStore([]));
    expect(await screen.findByRole("button", { name: "Câu hỏi động?" })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Mô hình"), { target: { value: "local" } });
    view.rerender(<Provider store={view.store}><Assistant onAsk={view.onAsk} onStop={view.onStop} onRetry={view.onRetry} onResult={view.onResult} onOpen={view.onOpen} /></Provider>);
    await waitFor(() => expect(starters).toHaveBeenCalledTimes(1));
  });
});

it("sends the selected successful result as parent until the follow-up chip is removed", () => {
  const store = assistantStore();
  store.dispatch(viewResult("kq_1"));
  const onAsk = vi.fn();
  renderAssistant(store, { onAsk });

  expect(screen.getByText("Hỏi tiếp: Liệt kê sản phẩm")).toHaveAttribute("title", "Liệt kê sản phẩm");
  expect(screen.queryByText(/kq_1/)).not.toBeInTheDocument();
  expect(screen.getByPlaceholderText("Hỏi về dữ liệu…")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Câu hỏi tiếp theo"), { target: { value: "Chỉ lấy 3 dòng" } });
  fireEvent.click(screen.getByRole("button", { name: "Hỏi" }));
  expect(onAsk).toHaveBeenLastCalledWith("Chỉ lấy 3 dòng", "kq_1");

  fireEvent.click(screen.getByRole("button", { name: "Bỏ hỏi tiếp" }));
  fireEvent.change(screen.getByLabelText("Câu hỏi tiếp theo"), { target: { value: "Câu hỏi mới" } });
  fireEvent.click(screen.getByRole("button", { name: "Hỏi" }));
  expect(onAsk).toHaveBeenLastCalledWith("Câu hỏi mới", undefined);
});

describe("Assistant conversation", () => {
  const child = { ...result, id: "kq_2", parent_id: "kq_1", question: "Chỉ lấy ba dòng", knowledge_used: ["Giới hạn kết quả"] };

  it("renders result messages in order with collapsed steps and no context chips", () => {
    const store = assistantStore([result, child]);
    const view = renderAssistant(store);
    const messages = [...document.querySelectorAll(".chat-message")];

    expect(messages.map((node) => within(node as HTMLElement).getByTestId("question-bubble").textContent)).toEqual([result.question, child.question]);
    const toggles = screen.getAllByRole("button", { name: /Đã chạy \d+ bước/ });
    expect(toggles[0]).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggles[0]);
    expect(toggles[0]).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Ngữ cảnh lược đồ")).toBeInTheDocument();
    expect(screen.queryByText("Ngữ cảnh đã dùng")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Xem bảng products" })).not.toBeInTheDocument();
    expect(view.store.getState().app.session.results).toHaveLength(2);
  });

  it("edits, asks again with parent_id, and opens a result", () => {
    const store = assistantStore([result, child]);
    const onAsk = vi.fn(); const onOpen = vi.fn();
    renderAssistant(store, { onAsk, onOpen });

    fireEvent.click(screen.getAllByRole("button", { name: "Sửa câu hỏi" })[0]);
    expect(screen.getByPlaceholderText("Hỏi về dữ liệu…")).toHaveValue(result.question);
    fireEvent.click(screen.getAllByRole("button", { name: "Hỏi lại" })[1]);
    expect(onAsk).toHaveBeenCalledWith(child.question, "kq_1");
    fireEvent.click(screen.getAllByRole("button", { name: "Xem kết quả" })[0]);
    expect(onOpen).toHaveBeenCalledWith("kq_1");

    fireEvent.click(screen.getAllByTestId("question-bubble")[1]);
    expect(onOpen).toHaveBeenCalledWith("kq_2");
  });

  it("shows live steps expanded, inserts a table mention, and selects a model", () => {
    const store = assistantStore([]);
    store.dispatch(questionStarted("Đang hỏi"));
    store.dispatch(eventReceived({ event: "schema", data: { tables: ["products"] } }));
    renderAssistant(store);

    expect(screen.getByText("Đang hỏi")).toBeInTheDocument();
    expect(screen.getByText("Ngữ cảnh lược đồ")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Chèn tên bảng" }));
    fireEvent.click(screen.getByRole("button", { name: "products" }));
    expect(screen.getByPlaceholderText("Hỏi về dữ liệu…")).toHaveValue("@products ");
    fireEvent.change(screen.getByLabelText("Mô hình"), { target: { value: "local" } });
    expect(store.getState().app.selectedModel).toBe("local");
    expect(screen.getByRole("option", { name: /Offline.*Chưa cấu hình/ })).toBeDisabled();
  });

  it("asks the suggestion text without a parent id and disables chips while running", () => {
    const outOfScope = { ...result, id: "kq_9", question: "Thời tiết?", status: "out_of_scope" as const, plan: { in_scope: false, scope_reason: "Ngoài", intent: "", answer_shape: "other" as const, tables: [], suggestions: ["Số đơn theo tháng?"] } };
    const onAsk = vi.fn();
    renderAssistant(assistantStore([outOfScope]), { onAsk });
    fireEvent.click(screen.getByRole("button", { name: "Số đơn theo tháng?" }));
    expect(onAsk).toHaveBeenCalledTimes(1);
    expect(onAsk).toHaveBeenCalledWith("Số đơn theo tháng?");
    expect(onAsk.mock.calls[0]).toHaveLength(1);
    cleanup();
    const store = assistantStore([outOfScope]);
    store.dispatch(questionStarted("Đang hỏi"));
    renderAssistant(store);
    expect(screen.getByRole("button", { name: "Số đơn theo tháng?" })).toBeDisabled();
  });

  it("shows the insight as unframed prose and asks a next question without a parent id", () => {
    const enriched = { ...result, insight: "Nhóm A có 42 đơn.", insight_source: "llm" as const, next_questions: ["So sánh với nhóm B?"] };
    const onAsk = vi.fn();
    renderAssistant(assistantStore([enriched]), { onAsk });
    expect(document.querySelector(".insight-prose")).toHaveTextContent("Nhóm A có 42 đơn.");
    expect(document.querySelector(".insight-prose")).not.toHaveTextContent("Nhận xét");
    expect(document.querySelector(".insight-text")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "So sánh với nhóm B?" }));
    expect(onAsk).toHaveBeenCalledWith("So sánh với nhóm B?");
    expect(onAsk.mock.calls[0]).toHaveLength(1);
  });

  it("hides Add to Page View for describe records", () => {
    const described = { ...result, id: "kq_d", question_type: "describe" as const, document: { summary: [], issues: [], relations: [], conventions: [], tables: [] } };
    renderAssistant(assistantStore([described]));
    expect(screen.queryByRole("button", { name: "Thêm vào Tổng quan" })).not.toBeInTheDocument();
  });

  it("keeps the App free of the old model row", () => {
    expect(appSource).not.toContain("model-row");
  });

  it("adds a successful result last, disables an existing result, and omits failed results", async () => {
    vi.spyOn(api, "savePageById").mockImplementation(async (_wid, pid, body) => ({ ...body, id: pid, updated_at: "now", items: body.items.map((item) => ({ ...item, missing: false, result: null })) }));
    const failed = { ...result, id: "kq_bad", status: "error" as const, error: "Hỏng" };
    const store = assistantStore([result, failed]);
    store.dispatch(pageLoaded({ id: "p1", title: "Trang", subtitle: "", updated_at: null, items: [{ id: "old", kind: "note", width: 6, text: "Cũ", missing: false, result: null }] }));
    renderAssistant(store);
    expect(screen.getAllByRole("button", { name: "Thêm vào Tổng quan" })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Thêm vào Tổng quan" }));
    await waitFor(() => expect(vi.mocked(api.savePageById).mock.calls.at(-1)?.[2].items.at(-1)).toMatchObject({ result_id: "kq_1", session_id: "sid" }));
    expect(await screen.findByRole("button", { name: "Đã có trên Tổng quan" })).toBeDisabled();
  });
});

it("cuts a long question of the follow-up chip at 40 characters and keeps the full text as the title", () => {
  const long = "Câu hỏi rất dài về doanh thu của từng vùng trong suốt cả năm vừa qua";
  const store = assistantStore([{ ...result, question: long }]);
  store.dispatch(viewResult("kq_1"));
  renderAssistant(store);
  const chip = screen.getByText(`Hỏi tiếp: ${long.slice(0, 40)}…`);
  expect(chip).toHaveAttribute("title", long);
});
