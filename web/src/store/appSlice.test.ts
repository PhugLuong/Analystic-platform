import { describe, expect, it } from "vitest";

import type { ResultRecord } from "../api/types";
import { appReducer, eventReceived, questionStarted, workspaceChanged } from "./appSlice";

const record = (status: ResultRecord["status"]): ResultRecord => ({
  id: "kq_1", parent_id: null, question: "Số đơn?", model_id: "fake", created_at: "", status,
  tables_used: ["orders"], columns: [], rows: [], row_count: 0, truncated: false,
  ordered: false, sql: "SELECT 1", attempts: [], error: status === "blocked" ? "blocked" : null,
  plan: null, warnings: [], timings_ms: {}, usage: {},
});

describe("ask reducer", () => {
  it("clears prior results when the workspace changes", () => {
    let state = appReducer(undefined, eventReceived({ event: "answer", data: record("ok") }));
    state = appReducer(state, workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
    expect(state.session.results).toEqual([]);
    expect(state.session.records).toEqual({});
  });
  it("adds a planner step, ignores unknown events and preserves internal retry", () => {
    let state = appReducer(undefined, questionStarted("Chính sách?"));
    state = appReducer(state, eventReceived({ event: "schema", data: { tables: ["orders"] } }));
    state = appReducer(state, eventReceived({ event: "plan", data: { intent: "", answer_shape: "other" } }));
    const beforeUnknown = state.ask.steps.length;
    state = appReducer(state, eventReceived({ event: "foo", data: {} }));
    state = appReducer(state, eventReceived({ event: "error", data: { message: "boom", internal: true } }));
    state = appReducer(state, eventReceived({ event: "answer", data: record("error") }));

    expect(state.ask.steps[1]).toMatchObject({ label: "Lập kế hoạch", detail: "khác" });
    expect(beforeUnknown).toBe(2);
    expect(state.ask.steps).toHaveLength(2);
    expect(state.ask.retryable).toBe(true);
  });

  it("shows the question type in the plan step and adds a document step", () => {
    let state = appReducer(undefined, questionStarted("Mô tả dữ liệu"));
    state = appReducer(state, eventReceived({ event: "plan", data: { intent: "", answer_shape: "other", question_type: "describe" } }));
    state = appReducer(state, eventReceived({ event: "document", data: { tables: ["a", "b"], issues: 3 } }));
    expect(state.ask.steps[0]).toMatchObject({ label: "Lập kế hoạch", detail: "mô tả dữ liệu" });
    expect(state.ask.steps[1]).toEqual({ id: "document", label: "Lập tài liệu mô tả", detail: "2 bảng · 3 vấn đề", status: "done" });
    for (const [type, detail] of [["report", "báo cáo"], ["out_of_scope", "ngoài phạm vi"], ["analyze", "danh sách"]] as const) {
      const next = appReducer(appReducer(undefined, questionStarted("q")), eventReceived({ event: "plan", data: { answer_shape: "list", question_type: type } }));
      expect(next.ask.steps[0].detail).toBe(detail);
    }
  });

  it("builds ordered steps and a repair step from SSE", () => {
    let state = appReducer(undefined, questionStarted("Số đơn?"));
    for (const [event, data] of [
      ["schema", { tables: ["orders"] }],
      ["sql", { sql: "bad", attempt: 0 }],
      ["repair", { sql: "good", attempt: 1, error: "Binder lỗi cột" }],
      ["result", { row_count: 2, elapsed_ms: 4 }],
      ["answer", record("ok")],
      ["end", {}],
    ] as const) state = appReducer(state, eventReceived({ event, data }));

    expect(state.ask.steps.map((step) => step.label)).toEqual([
      "Ngữ cảnh lược đồ", "Sinh SQL và kiểm an toàn", "Tự sửa lỗi lần 1", "Thực thi",
    ]);
    expect(state.ask.steps[1].status).toBe("error");
    expect(state.ask.steps[1].detail).toBe("Đã kiểm an toàn");
    expect(state.ask.steps[2].detail).toContain("Binder lỗi cột");
    expect(state.ask.status).toBe("done");
    expect(state.session.results[0].id).toBe("kq_1");
  });

  it("uses chart_spec for the answer encoding", () => {
    const answer = record("ok");
    answer.columns = [
      { name: "nhóm", duckdb_type: "VARCHAR", kind: "str" },
      { name: "giá trị", duckdb_type: "DOUBLE", kind: "num" },
    ];
    answer.rows = [["A", 2]];
    answer.chart_spec = { chartKind: "barV", channels: { x: { field: "nhóm", aggregate: "none" }, y: { field: "giá trị", aggregate: "none" } }, ordered: true, reason: "comparison" };
    const state = appReducer(undefined, eventReceived({ event: "answer", data: answer }));

    expect(state.encodings.kq_1).toEqual({ chartKind: "barV", channels: answer.chart_spec.channels, ordered: true });
  });

  it("records stats and insight steps from SSE", () => {
    let state = appReducer(undefined, questionStarted("So sánh?"));
    state = appReducer(state, eventReceived({ event: "stats", data: { facts: ["A = 2", "B = 3"] } }));
    state = appReducer(state, eventReceived({ event: "insight", data: { text: "B lớn hơn A", source: "llm", next_questions: [] } }));
    expect(state.ask.steps).toEqual([
      { id: "stats", label: "Tính số liệu chính", detail: "2 dữ kiện", status: "done" },
      { id: "insight", label: "Viết nhận xét", detail: "đã kiểm số liệu", status: "done" },
    ]);
  });

  it("adds a knowledge step with the number of matched items", () => {
    let state = appReducer(undefined, questionStarted("Doanh thu?"));
    state = appReducer(state, eventReceived({ event: "schema", data: { tables: ["orders"] } }));
    state = appReducer(state, eventReceived({ event: "knowledge", data: { items: [
      { id: "k1", title: "Doanh thu", always_apply: true },
      { id: "k2", title: "Đơn hợp lệ", always_apply: false },
    ] } }));

    expect(state.ask.steps[1]).toMatchObject({ id: "knowledge", label: "Tìm tri thức", detail: "2 mục", status: "done" });
  });

  it("marks SQL failed and keeps a blocked result card", () => {
    let state = appReducer(undefined, questionStarted("Xóa đơn"));
    state = appReducer(state, eventReceived({ event: "sql", data: { sql: "DELETE", attempt: 0 } }));
    state = appReducer(state, eventReceived({ event: "error", data: { message: "chỉ đọc", safety: true } }));
    state = appReducer(state, eventReceived({ event: "answer", data: record("blocked") }));
    expect(state.ask.steps.at(-1)?.status).toBe("error");
    expect(state.ask.steps.at(-1)?.detail).toBe("Bị chặn");
    expect(state.session.results[0].status).toBe("blocked");
  });
});
