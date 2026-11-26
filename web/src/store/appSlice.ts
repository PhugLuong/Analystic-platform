import { createSlice, type PayloadAction } from "@reduxjs/toolkit";

import type { ChartEncoding } from "../chart/defaultEncoding";
import { insightStepDetail } from "../chat/steps";
import { initialEncoding } from "../chart/initialEncoding";
import type { InsightParts, MarkdownReport, ReportChartRef, AuthMe, HealthResponse, ModelInfo, PageSummary, PageView, PreviewResponse, ResultRecord, SchemaResponse, SessionSummary, SSEEventName, UserRole, WorkspaceIdentity } from "../api/types";

/** The Markdown report while it is written (T60c): `draft` is the unchecked text so far, `final` the checked text once it is done. */
export interface LiveReport { title: string; charts: ReportChartRef[]; draft: string; final: string | null; checked?: MarkdownReport["checked"] }
export interface AskStep { id: string; label: string; detail: string; status: "running" | "done" | "error" | "warning" }
export interface AppState {
  health: HealthResponse | null;
  schema: SchemaResponse | null;
  models: ModelInfo[];
  selectedModel: string;
  workspace: WorkspaceIdentity | null;
  session: { sid: string; sessions: SessionSummary[]; results: ResultRecord[]; records: Record<string, ResultRecord> };
  ask: { status: "idle" | "running" | "done" | "failed"; question: string; steps: AskStep[]; error: string; stopped: boolean; retryable: boolean; reportTotal: number; insightParts: InsightParts | null; live: LiveReport | null };
  view: { kind: "source"; table: string } | { kind: "result"; id: string };
  openTabs: string[];
  preview: PreviewResponse | null;
  encodings: Record<string, ChartEncoding>;
  page: PageView | null;
  pages: PageSummary[];
  activePageId: string | null;
  auth: { status: "checking" | "anonymous" | "signed_in" | "disabled"; username: string | null; role: UserRole; notice: string };
  pendingUsers: number;
}

const initialState: AppState = {
  health: null, schema: null, models: [], selectedModel: "", workspace: null,
  session: { sid: "", sessions: [], results: [], records: {} },
  ask: { status: "idle", question: "", steps: [], error: "", stopped: false, retryable: false, reportTotal: 0, insightParts: null, live: null },
  view: { kind: "source", table: "orders" }, openTabs: [], preview: null, encodings: {}, page: null, pages: [], activePageId: null,
  auth: { status: "checking", username: null, role: "user", notice: "" }, pendingUsers: 0,
};

const doneRunning = (steps: AskStep[]) => {
  const current = [...steps].reverse().find((step) => step.status === "running");
  if (current) {
    current.status = current.id.startsWith("repair-") ? "warning" : "done";
    if (current.id.startsWith("sql-")) current.detail = "Đã kiểm an toàn";
  }
};
export const MAX_TABS = 6;
const openTab = (state: AppState, id: string) => {
  if (!state.openTabs.includes(id)) state.openTabs.push(id);
  while (state.openTabs.length > MAX_TABS) state.openTabs.shift();
};
const clip = (value: unknown) => String(value ?? "").slice(0, 160);

const slice = createSlice({
  name: "app",
  initialState,
  reducers: {
    bootstrapped(state, action: PayloadAction<{ health: HealthResponse; schema: SchemaResponse; models: ModelInfo[] }>) {
      state.health = action.payload.health; state.schema = action.payload.schema; state.models = action.payload.models;
      if (!state.selectedModel) state.selectedModel = action.payload.models.find((model) => model.default)?.id ?? action.payload.models[0]?.id ?? "";
      const viewedTable = state.view.kind === "source" ? state.view.table : null;
      if (viewedTable !== null && !action.payload.schema.tables.some((table) => table.name === viewedTable)) {
        state.view = { kind: "source", table: action.payload.schema.tables[0]?.name ?? "orders" };
      }
    },
    authResolved(state, action: PayloadAction<AuthMe>) {
      state.auth = { status: action.payload.auth ? "signed_in" : "disabled", username: action.payload.username, role: action.payload.role, notice: "" };
    },
    authLost(state, action: PayloadAction<string>) {
      if (state.auth.status === "anonymous") return;
      state.auth.status = "anonymous"; state.auth.notice = action.payload;
    },
    // The next person on this browser must not see anything of the previous one.
    signedOut() { return { ...initialState, auth: { ...initialState.auth, status: "anonymous" } }; },
    pendingUsersSet(state, action: PayloadAction<number>) { state.pendingUsers = action.payload; },
    modelSelected(state, action: PayloadAction<string>) { state.selectedModel = action.payload; },
    workspaceChanged(state, action: PayloadAction<WorkspaceIdentity>) {
      state.workspace = action.payload;
      state.session = { sid: "", sessions: [], results: [], records: {} };
      state.ask = { status: "idle", question: "", steps: [], error: "", stopped: false, retryable: false, reportTotal: 0, insightParts: null, live: null };
      state.preview = null;
      state.encodings = {};
      state.openTabs = [];
      state.page = null;
      state.pages = [];
      state.activePageId = null;
    },
    sessionLoaded(state, action: PayloadAction<{ sid: string; results: ResultRecord[]; sessions?: SessionSummary[] }>) {
      state.session = { sid: action.payload.sid, sessions: action.payload.sessions ?? state.session.sessions, results: action.payload.results, records: {} };
      for (const record of action.payload.results) state.session.records[record.id] = record;
      state.openTabs = state.view.kind === "result" && state.session.records[state.view.id] ? [state.view.id] : [];
    },
    previewLoaded(state, action: PayloadAction<PreviewResponse>) { state.preview = action.payload; },
    resultLoaded(state, action: PayloadAction<ResultRecord>) { state.session.records[action.payload.id] = action.payload; },
    resultsMerged(state, action: PayloadAction<ResultRecord[]>) {
      state.session.results = action.payload;
      for (const record of action.payload) {
        const existing = state.session.records[record.id];
        if (!existing || existing.rows === undefined) state.session.records[record.id] = record;
      }
      const summary = state.session.sessions.find((session) => session.id === state.session.sid);
      if (summary) summary.result_count = action.payload.length;
    },
    viewSource(state, action: PayloadAction<string>) { state.view = { kind: "source", table: action.payload }; },
    viewResult(state, action: PayloadAction<string>) { state.view = { kind: "result", id: action.payload }; openTab(state, action.payload); },
    tabOpened(state, action: PayloadAction<string>) { openTab(state, action.payload); },
    tabClosed(state, action: PayloadAction<string>) {
      const index = state.openTabs.indexOf(action.payload);
      if (index < 0) return;
      state.openTabs.splice(index, 1);
      // Closing the last tab leaves an empty analysis screen rather than falling back to a newest result.
      if (!state.openTabs.length && state.view.kind !== "result") state.view = { kind: "result", id: action.payload };
      if (state.view.kind === "result" && state.view.id === action.payload && state.openTabs.length) {
        state.view = { kind: "result", id: state.openTabs[Math.min(index, state.openTabs.length - 1)] };
      }
    },
    encodingChanged(state, action: PayloadAction<{ id: string; encoding: ChartEncoding }>) { state.encodings[action.payload.id] = action.payload.encoding; },
    pagesLoaded(state, action: PayloadAction<PageSummary[]>) { state.pages = action.payload; },
    // The open page and its row in the page strip stay in step: a rename or a card added shows on the tab at once.
    pageLoaded(state, action: PayloadAction<PageView>) {
      state.page = action.payload;
      state.activePageId = action.payload.id || null;
      const row = state.pages.find((entry) => entry.id === action.payload.id);
      if (row) { row.title = action.payload.title; row.cards = action.payload.items.filter((card) => card.kind !== "note").length; }
    },
    questionStarted(state, action: PayloadAction<string>) {
      state.ask = { status: "running", question: action.payload, steps: [], error: "", stopped: false, retryable: false, reportTotal: 0, insightParts: null, live: null };
    },
    questionStopped(state) { state.ask.status = "idle"; state.ask.stopped = true; state.ask.error = "Đã dừng"; state.ask.retryable = false; state.ask.live = null; doneRunning(state.ask.steps); },
    questionFailed(state, action: PayloadAction<string>) { state.ask.status = "failed"; state.ask.error = action.payload; state.ask.retryable = true; state.ask.live = null; doneRunning(state.ask.steps); },
    eventReceived(state, action: PayloadAction<{ event: SSEEventName; data: unknown }>) {
      const data = action.payload.data as Record<string, unknown>;
      switch (action.payload.event) {
        case "schema":
          doneRunning(state.ask.steps);
          state.ask.steps.push({ id: "schema", label: "Ngữ cảnh lược đồ", detail: `${(data.tables as unknown[] | undefined)?.length ?? 0} bảng`, status: "done" });
          break;
        case "knowledge":
          doneRunning(state.ask.steps);
          state.ask.steps.push({ id: "knowledge", label: "Tìm tri thức", detail: `${(data.items as unknown[] | undefined)?.length ?? 0} mục`, status: "done" });
          break;
        case "plan":
          doneRunning(state.ask.steps);
          state.ask.steps.push({
            id: "plan",
            label: data.intent ? `Lập kế hoạch — ${clip(data.intent)}` : "Lập kế hoạch",
            detail: ({ describe: "mô tả dữ liệu", report: "báo cáo", out_of_scope: "ngoài phạm vi", clarify: "cần làm rõ" } as Record<string, string>)[String(data.question_type)]
              ?? ({ single_value: "một giá trị", list: "danh sách", ranking: "xếp hạng", trend: "xu hướng", comparison: "so sánh", other: "khác" } as Record<string, string>)[String(data.answer_shape)] ?? "khác",
            status: "done",
          });
          break;
        case "document":
          doneRunning(state.ask.steps);
          state.ask.steps.push({ id: "document", label: "Lập tài liệu mô tả", detail: `${(data.tables as unknown[] | undefined)?.length ?? 0} bảng · ${String(data.issues ?? 0)} vấn đề`, status: "done" });
          break;
        case "report_plan": {
          doneRunning(state.ask.steps);
          const questions = data.questions as unknown[] | undefined;
          state.ask.reportTotal = questions?.length ?? 0;
          const chosen = Number(data.chosen ?? 0);
          state.ask.steps.push({
            id: "report-plan", label: "Lập kế hoạch báo cáo",
            detail: `${state.ask.reportTotal} phân tích${chosen > 0 ? ` · ${chosen} kết quả có sẵn` : ""}`,
            status: "done",
          });
          break;
        }
        case "report_step": {
          const index = Number(data.index ?? 0);
          const id = `report-step-${index}`;
          if (data.status === "running") {
            doneRunning(state.ask.steps);
            state.ask.steps.push({ id, label: `Phân tích ${index + 1}/${state.ask.reportTotal}: ${String(data.question ?? "").slice(0, 120)}`, detail: "", status: "running" });
          } else {
            const step = state.ask.steps.find((item) => item.id === id);
            if (step) {
              step.status = data.status === "ok" ? "done" : data.status === "empty" ? "warning" : "error";
              step.detail = String(data.result_id ?? "");
            }
          }
          break;
        }
        case "report_writing":
          state.ask.live = { title: String(data.title ?? ""), charts: (data.charts as ReportChartRef[] | undefined) ?? [], draft: "", final: null };
          break;
        case "report_delta":
          if (state.ask.live) state.ask.live.draft += String(data.text ?? "");
          break;
        case "report_reset":
          if (state.ask.live) state.ask.live.draft = "";
          break;
        case "report":
          doneRunning(state.ask.steps);
          state.ask.steps.push({ id: "report", label: "Viết báo cáo", detail: `${String(data.sections ?? 0)} mục`, status: "done" });
          if (typeof data.markdown === "string" && state.ask.live) { state.ask.live.final = data.markdown; if (data.checked && typeof data.checked === "object") state.ask.live.checked = data.checked as MarkdownReport["checked"]; if (typeof data.title === "string" && data.title) state.ask.live.title = data.title; }
          break;
        case "sql":
          doneRunning(state.ask.steps);
          state.ask.steps.push({ id: `sql-${String(data.attempt)}`, label: "Sinh SQL và kiểm an toàn", detail: "Đang kiểm tra truy vấn chỉ đọc", status: "running" });
          break;
        case "repair": {
          const current = [...state.ask.steps].reverse().find((step) => step.status === "running");
          if (current) { current.status = "error"; if (current.id.startsWith("sql-")) current.detail = "Đã kiểm an toàn"; }
          state.ask.steps.push({ id: `repair-${String(data.attempt)}`, label: `Tự sửa lỗi lần ${String(data.attempt)}`, detail: clip(data.error), status: "running" });
          break;
        }
        case "result":
          doneRunning(state.ask.steps);
          state.ask.steps.push({ id: "result", label: "Thực thi", detail: `${String(data.row_count ?? 0)} dòng · ${Math.round(Number(data.elapsed_ms ?? 0))} ms`, status: "done" });
          break;
        case "stats":
          doneRunning(state.ask.steps);
          state.ask.steps.push({ id: "stats", label: "Tính số liệu chính", detail: `${(data.facts as unknown[] | undefined)?.length ?? 0} dữ kiện`, status: "done" });
          break;
        case "insight":
          doneRunning(state.ask.steps);
          state.ask.steps.push({ id: "insight", label: "Viết nhận xét", detail: insightStepDetail(data.source), status: "done" });
          state.ask.insightParts = (data.parts as InsightParts | null | undefined) ?? null;
          break;
        case "error": {
          const current = [...state.ask.steps].reverse().find((step) => step.status === "running"); if (current) current.status = "error";
          if (current?.id.startsWith("sql-")) current.detail = data.safety ? "Bị chặn" : "Đã kiểm an toàn";
          state.ask.error = clip(data.message); state.ask.retryable = Boolean(data.internal); break;
        }
        case "answer": {
          const record = action.payload.data as ResultRecord;
          doneRunning(state.ask.steps);
          // The saved report has the same text as `live.final` and takes over the screen in this very step, so nothing flashes.
          state.ask.live = null;
          state.session.results.push(record); state.session.records[record.id] = record;
          const summary = state.session.sessions.find((session) => session.id === state.session.sid);
          if (summary) summary.result_count += 1;
          // A clarifying answer lives in the chat only; the result tab opens when the user asks for it.
          if (record.status !== "clarify") { state.view = { kind: "result", id: record.id }; openTab(state, record.id); }
          if (record.status === "ok" && record.question_type !== "report") state.encodings[record.id] = initialEncoding(record);
          break;
        }
        case "end": state.ask.status = state.ask.error ? "failed" : "done"; state.ask.live = null; break;
      }
    },
  },
});

export const { bootstrapped, authResolved, authLost, pendingUsersSet, signedOut, modelSelected, workspaceChanged, sessionLoaded, previewLoaded, resultLoaded, resultsMerged, viewSource, viewResult, tabOpened, tabClosed, encodingChanged, pagesLoaded, pageLoaded, questionStarted, questionStopped, questionFailed, eventReceived } = slice.actions;
export const appReducer = slice.reducer;
