import { describe, expect, it } from "vitest";

import type { ResultRecord } from "../api/types";
import { appReducer, authLost, questionFailed, questionStopped, authResolved, eventReceived, questionStarted, resultsMerged, sessionLoaded, signedOut, tabClosed, tabOpened, viewResult, workspaceChanged } from "./appSlice";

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

  it("tracks report planning, analyses, and writing steps", () => {
    let state = appReducer(undefined, questionStarted("Viết báo cáo"));
    for (const [event, data] of [
      ["report_plan", { title: "Đơn hàng", questions: ["Xu hướng?", "Bất thường?"], chosen: 1 }],
      ["report_step", { index: 0, question: "Xu hướng đơn hàng theo tháng?", status: "running" }],
      ["report_step", { index: 0, question: "Xu hướng đơn hàng theo tháng?", status: "ok", result_id: "kq_2" }],
      ["report_step", { index: 1, question: "Bất thường?", status: "running" }],
      ["report_step", { index: 1, question: "Bất thường?", status: "error", result_id: "kq_3" }],
      ["report", { title: "Đơn hàng", sections: 1 }],
    ] as const) state = appReducer(state, eventReceived({ event, data }));

    expect(state.ask.reportTotal).toBe(2);
    expect(state.ask.steps).toEqual([
      { id: "report-plan", label: "Lập kế hoạch báo cáo", detail: "2 phân tích · 1 kết quả có sẵn", status: "done" },
      { id: "report-step-0", label: "Phân tích 1/2: Xu hướng đơn hàng theo tháng?", detail: "kq_2", status: "done" },
      { id: "report-step-1", label: "Phân tích 2/2: Bất thường?", detail: "kq_3", status: "error" },
      { id: "report", label: "Viết báo cáo", detail: "1 mục", status: "done" },
    ]);
  });

  it("merges server result order without replacing already loaded rows", () => {
    const loaded = { ...record("ok"), rows: [[42]], row_count: 1 };
    const summary = { ...loaded, rows: undefined };
    const added = { ...record("ok"), id: "kq_2", rows: undefined };
    let state = appReducer(undefined, sessionLoaded({
      sid: "s1", results: [loaded], sessions: [{ id: "s1", workspace_id: "ws", title: "Phiên", created_at: "", updated_at: "", result_count: 1 }],
    }));
    state = appReducer(state, resultsMerged([added, summary]));

    expect(state.session.results.map((item) => item.id)).toEqual(["kq_2", "kq_1"]);
    expect(state.session.records.kq_1.rows).toEqual([[42]]);
    expect(state.session.records.kq_2.id).toBe("kq_2");
    expect(state.session.sessions[0].result_count).toBe(2);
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

describe("result tabs", () => {
  const open = (ids: string[]) => ids.reduce((state, id) => appReducer(state, tabOpened(id)), appReducer(undefined, { type: "init" }));

  it("tabOpened never duplicates a tab", () => {
    const state = open(["kq_1", "kq_2", "kq_1"]);
    expect(state.openTabs).toEqual(["kq_1", "kq_2"]);
  });

  it("tabOpened keeps at most 6 tabs and closes the oldest", () => {
    const state = open(["kq_1", "kq_2", "kq_3", "kq_4", "kq_5", "kq_6", "kq_7"]);
    expect(state.openTabs).toEqual(["kq_2", "kq_3", "kq_4", "kq_5", "kq_6", "kq_7"]);
  });

  it("tabClosed selects the neighbouring tab when the active one closes", () => {
    let state = appReducer(open(["kq_1", "kq_2", "kq_3"]), viewResult("kq_2"));
    state = appReducer(state, tabClosed("kq_2"));
    expect(state.openTabs).toEqual(["kq_1", "kq_3"]);
    expect(state.view).toEqual({ kind: "result", id: "kq_3" });
    state = appReducer(state, tabClosed("kq_3"));
    expect(state.view).toEqual({ kind: "result", id: "kq_1" });
  });

  it("tabClosed keeps the active view when another tab closes and allows zero tabs", () => {
    let state = appReducer(open(["kq_1", "kq_2"]), viewResult("kq_2"));
    state = appReducer(state, tabClosed("kq_1"));
    expect(state.view).toEqual({ kind: "result", id: "kq_2" });
    state = appReducer(state, tabClosed("kq_2"));
    expect(state.openTabs).toEqual([]);
  });

  it("viewResult opens a tab and the answer event does too", () => {
    let state = appReducer(undefined, viewResult("kq_5"));
    expect(state.openTabs).toEqual(["kq_5"]);
    state = appReducer(state, viewResult("kq_5"));
    expect(state.openTabs).toEqual(["kq_5"]);
    state = appReducer(state, eventReceived({ event: "answer", data: record("ok") }));
    expect(state.openTabs).toEqual(["kq_5", "kq_1"]);
  });

  it("clears tabs when the session or workspace changes", () => {
    let state = open(["kq_1", "kq_2"]);
    state = appReducer(state, sessionLoaded({ sid: "s2", results: [] }));
    expect(state.openTabs).toEqual([]);
    state = appReducer(open(["kq_1"]), workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
    expect(state.openTabs).toEqual([]);
  });
});

describe("auth reducer", () => {
  it("authResolved reads the auth flag and authLost keeps the name for the next sign-in", () => {
    expect(appReducer(undefined, authResolved({ username: null, role: "admin", auth: false })).auth.status).toBe("disabled");
    let state = appReducer(undefined, authResolved({ username: "an.user", role: "user", auth: true }));
    expect(state.auth).toEqual({ status: "signed_in", username: "an.user", role: "user", notice: "" });
    state = appReducer(state, authLost("Hết hạn"));
    expect(state.auth).toEqual({ status: "anonymous", username: "an.user", role: "user", notice: "Hết hạn" });
    state = appReducer(state, authLost("Lần hai"));
    expect(state.auth.notice).toBe("Hết hạn");
    expect(appReducer(state, authResolved({ username: "an.user", role: "user", auth: true })).auth.notice).toBe("");
  });

  it("signedOut clears the session, records, tabs, page and workspace of the previous person", () => {
    let state = appReducer(undefined, authResolved({ username: "an.user", role: "user", auth: true }));
    state = appReducer(state, workspaceChanged({ id: "ws_x", name: "Shop", origin: "upload" }));
    state = appReducer(state, sessionLoaded({ sid: "s1", results: [record("ok")] }));
    state = appReducer(state, viewResult("kq_1"));
    expect(state.openTabs).toEqual(["kq_1"]);
    state = appReducer(state, signedOut());
    expect(state.session).toEqual({ sid: "", sessions: [], results: [], records: {} });
    expect(state.openTabs).toEqual([]);
    expect(state.workspace).toBeNull(); expect(state.page).toBeNull();
    expect(state.auth).toEqual({ status: "anonymous", username: null, role: "user", notice: "" });
  });

  describe("live report (T60c)", () => {
    const charts = [{ ref: "F1", session_id: "s1", result_id: "kq_2", question: "Doanh thu theo vùng?" }];
    const writing = () => {
      let state = appReducer(undefined, questionStarted("Viết báo cáo"));
      state = appReducer(state, eventReceived({ event: "report_writing", data: { title: "Doanh thu", charts } }));
      return state;
    };

    it("builds the draft from the deltas and sets the checked text when the report arrives", () => {
      let state = writing();
      expect(state.ask.live).toMatchObject({ title: "Doanh thu", charts, draft: "", final: null });
      const pieces = ["# Doanh thu\n\n", "Mở đầu **đậm**", " và hết."];
      for (const text of pieces) state = appReducer(state, eventReceived({ event: "report_delta", data: { text } }));
      expect(state.ask.live?.draft).toBe(pieces.join(""));
      expect(state.ask.live?.final).toBeNull();
      const checked = { kept: 3, replaced: 1, dropped: 0, decisions: 2 };
      state = appReducer(state, eventReceived({ event: "report", data: { title: "Doanh thu", sections: 1, markdown: "# Doanh thu\n\nBản đã kiểm.", checked } }));
      expect(state.ask.live).toMatchObject({ draft: pieces.join(""), final: "# Doanh thu\n\nBản đã kiểm.", checked });
      expect(state.ask.steps.at(-1)).toMatchObject({ id: "report", label: "Viết báo cáo", detail: "1 mục" });
    });

    it("clears the draft on report_reset and keeps the rest", () => {
      let state = appReducer(writing(), eventReceived({ event: "report_delta", data: { text: "# Dở dang" } }));
      state = appReducer(state, eventReceived({ event: "report_reset", data: {} }));
      expect(state.ask.live).toMatchObject({ title: "Doanh thu", charts, draft: "", final: null });
      expect(state.view).toEqual(appReducer(writing(), eventReceived({ event: "end", data: {} })).view);
      expect(appReducer(undefined, eventReceived({ event: "report_reset", data: {} })).ask.live).toBeNull();
    });

    it("ignores deltas with no report being written and clears the live report on a new question, stop, failure, answer and end", () => {
      expect(appReducer(undefined, eventReceived({ event: "report_delta", data: { text: "x" } })).ask.live).toBeNull();
      expect(appReducer(writing(), questionStarted("Câu khác")).ask.live).toBeNull();
      expect(appReducer(writing(), questionStopped()).ask.live).toBeNull();
      expect(appReducer(writing(), questionFailed("lỗi")).ask.live).toBeNull();
      expect(appReducer(writing(), eventReceived({ event: "end", data: {} })).ask.live).toBeNull();
      const answered = appReducer(writing(), eventReceived({ event: "answer", data: { ...record("ok"), id: "kq_9", question_type: "report" } }));
      expect(answered.ask.live).toBeNull();
      expect(answered.view).toEqual({ kind: "result", id: "kq_9" });
    });
  });
});
