import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Provider } from "react-redux";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ResultRecord } from "../api/types";
import { makeStore } from "../store";
import { bootstrapped, eventReceived, questionStarted, sessionLoaded, workspaceChanged } from "../store/appSlice";
import { Assistant } from "./Assistant";
import { DataFlow } from "./DataFlow";
import { StatusCard } from "./ResultParts";

const choices = ["Khách hàng nào có số đơn nhiều nhất?", "Khách hàng nào có doanh thu cao nhất?", "Khách hàng nào mua lại nhiều nhất?"];
const clarify: ResultRecord = {
  id: "kq_1", parent_id: null, question: "Khách hàng tốt nhất là ai?", model_id: "fake", created_at: "",
  status: "clarify", tables_used: [], columns: [], rows: [], row_count: 0, truncated: false, ordered: false, sql: null,
  attempts: [], error: null, warnings: [], timings_ms: {}, usage: {},
  plan: { in_scope: true, question_type: "clarify", scope_reason: "Bạn muốn xếp theo tiêu chí nào?", intent: "", answer_shape: "other", tables: [], suggestions: choices },
};

afterEach(cleanup);

function storeWith(results: ResultRecord[]) {
  const store = makeStore();
  store.dispatch(workspaceChanged({ id: "olist", name: "Olist", origin: "sample" }));
  store.dispatch(bootstrapped({
    health: { status: "ok", dataset: "olist", tables: 1, fake_llm: true },
    schema: { dataset: "olist", conventions_vi: [], foreign_keys: [], tables: [{ name: "orders", row_count: 3, description_vi: "", primary_key: [], columns: [] }] },
    models: [{ id: "fake", label: "Fake", available: true, default: true }],
  }));
  store.dispatch(sessionLoaded({ sid: "sid", results }));
  return store;
}

describe("clarifying answer", () => {
  it("shows the question as prose with one chip per choice that asks it with noClarify and no parent", () => {
    const onAsk = vi.fn();
    render(<Provider store={storeWith([clarify])}><Assistant onAsk={onAsk} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={vi.fn()} /></Provider>);
    expect(screen.getByText("Bạn muốn xếp theo tiêu chí nào?")).toBeInTheDocument();
    for (const choice of choices) expect(screen.getByRole("button", { name: choice })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: choices[0] }));
    expect(onAsk).toHaveBeenCalledWith(choices[0], undefined, true);
  });

  it("disables the chips while a question runs", () => {
    const store = storeWith([clarify]);
    store.dispatch(questionStarted("Đang hỏi"));
    render(<Provider store={store}><Assistant onAsk={vi.fn()} onStop={vi.fn()} onRetry={vi.fn()} onResult={vi.fn()} onOpen={vi.fn()} /></Provider>);
    expect(screen.getByRole("button", { name: choices[0] })).toBeDisabled();
  });

  it("does not open a result tab when the clarifying answer arrives", () => {
    const store = storeWith([]);
    store.dispatch(eventReceived({ event: "answer", data: clarify as unknown as Record<string, unknown> }));
    expect(store.getState().app.openTabs).toEqual([]);
    expect(store.getState().app.view.kind).toBe("source");
    expect(store.getState().app.session.results).toHaveLength(1);
  });

  it("StatusCard titles the card and asks a choice with noClarify", () => {
    const onAsk = vi.fn();
    render(<StatusCard status="clarify" error={null} sql={null} scopeReason="Bạn muốn xếp theo tiêu chí nào?" suggestions={choices} onAsk={onAsk} />);
    expect(screen.getByRole("heading", { name: "Cần làm rõ câu hỏi" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: choices[2] }));
    expect(onAsk).toHaveBeenCalledWith(choices[2], undefined, true);
  });

  it("DataFlow labels it and shows no row count or thumbnail", () => {
    render(<Provider store={storeWith([clarify])}><DataFlow onSource={vi.fn()} onResult={vi.fn()} /></Provider>);
    expect(screen.getByText("Cần làm rõ")).toBeInTheDocument();
    expect(screen.queryByText(/dòng ×/)).not.toBeInTheDocument();
    expect(document.querySelector(".mini-chart, .thumbnail")).toBeNull();
  });
});
