import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { View } from "vega";
import { ChartColumnBig, FileText, Loader2, MessageSquare, NotebookText, PenLine, Plus, RotateCcw, Table2, X } from "lucide-react";

import { isMarkdownReport, type AskFn, type ResultRecord, type WorkspaceSchema } from "../api/types";
import { ApiError, api } from "../api/client";
import { buildSpec } from "../chart/buildSpec";
import { CHART_TYPES, type ChartKind } from "../chart/chartTypes";
import { defaultEncoding } from "../chart/defaultEncoding";
import { initialEncoding } from "../chart/initialEncoding";
import { chartTitle } from "../chart/title";
import { downloadCsv } from "../csv";
import { useAppDispatch, useAppSelector } from "../store";
import { encodingChanged, resultsMerged, tabClosed, tabOpened, viewResult, viewSource } from "../store/appSlice";
import { useAddToPage } from "../page/useAddToPage";
import { Card } from "./Card";
import { ChartBuilder, type ManualSave } from "./ChartBuilder";
import { ChartStart } from "./ChartStart";
import { ChartToolbar } from "./ChartToolbar";
import { DataLoader } from "./DataLoader";
import { DataPane } from "./DataPane";
import { ResultBody } from "./ResultParts";
import { ReportView } from "./ReportView";
import { ReportPreparing, ReportStory } from "./ReportStory";
import { TableView, type ColumnFocus } from "./TableView";

type Tab = "data" | "analysis";
type TabState = { tab: Tab; viewKey: string; running: boolean };
/** T50c: the manual chart flow replaces the result area: its start page, then the builder of one chart kind. */
type Create = { step: "start" } | { step: "build"; kind: ChartKind };

const TAB_LABEL_LENGTH = 28;
const tabLabel = (question: string) => {
  const title = chartTitle(question);
  return title.length > TAB_LABEL_LENGTH ? `${title.slice(0, TAB_LABEL_LENGTH)}…` : title;
};

export function DataScreen({ wid, workspaceSchema, onSchemaReload, onSource, onResult, onAsk }: {
  wid: string;
  workspaceSchema: WorkspaceSchema;
  onSchemaReload: () => void;
  onSource: (name: string) => void;
  onResult: (id: string) => Promise<ResultRecord | undefined> | ResultRecord | void;
  onAsk?: AskFn;
}) {
  const dispatch = useAppDispatch();
  const { ask, encodings, openTabs, session, view, workspace } = useAppSelector((state) => state.app);
  const pageActions = useAddToPage(wid, onResult);
  const [requestedResults] = useState(() => new Set<string>());
  const saveTimers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  useEffect(() => () => {
    for (const timer of saveTimers.current.values()) clearTimeout(timer);
    saveTimers.current.clear();
  }, []);
  const changeEncoding = useCallback((id: string, encoding: ReturnType<typeof defaultEncoding>) => {
    dispatch(encodingChanged({ id, encoding }));
    const previous = saveTimers.current.get(id);
    if (previous) clearTimeout(previous);
    saveTimers.current.set(id, setTimeout(() => {
      saveTimers.current.delete(id);
      if (session.sid) void api.saveEncoding(session.sid, id, encoding).catch(() => undefined);
    }, 800));
  }, [dispatch, session.sid]);
  const viewKey = view.kind === "result" ? `result:${view.id}` : `source:${view.table}`; const running = ask.status === "running";
  const [tabState, setTabState] = useState<TabState>(() => ({ tab: running || view.kind === "result" ? "analysis" : "data", viewKey, running }));
  const [create, setCreate] = useState<Create | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  if (tabState.viewKey !== viewKey) { setTabState({ tab: view.kind === "result" ? "analysis" : "data", viewKey, running }); if (create) setCreate(null); }
  else if (!tabState.running && running) { setTabState({ tab: "analysis", viewKey, running }); if (create) setCreate(null); }
  else if (tabState.running !== running) setTabState({ ...tabState, running });
  const tab = tabState.tab;
  // T60c: the report being written takes the analysis area as soon as its text starts; a result picked meanwhile hides it until its tab is clicked.
  const live = ask.live;
  const [liveState, setLiveState] = useState({ seen: live !== null, show: true });
  if (liveState.seen !== (live !== null)) setLiveState({ seen: live !== null, show: true });
  const liveShown = live !== null && liveState.show;
  const reportWritten = ask.steps.some((step) => step.id === "report");
  const preparing = running && live === null && !reportWritten && ask.reportTotal > 0;
  const selectedName = view.kind === "source" ? view.table : workspaceSchema.tables[0]?.name;
  const selectedTable = workspaceSchema.tables.find((table) => table.name === selectedName) ?? workspaceSchema.tables[0];
  const [columnFocus, setColumnFocus] = useState<ColumnFocus | undefined>();
  const [addOpen, setAddOpen] = useState(false);
  const uploadOrigin = workspace?.origin === "upload";
  useEffect(() => {
    if (!addOpen) return;
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setAddOpen(false); };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [addOpen]);
  const tablesAdded = (names: string[]) => {
    const existing = new Set(workspaceSchema.tables.map((table) => table.name));
    const fresh = names.find((name) => !existing.has(name));
    setAddOpen(false); onSchemaReload();
    if (fresh) selectTable(fresh);
  };
  const selectTable = (name: string) => { dispatch(viewSource(name)); onSource(name); };
  const selectColumn = (table: string, column: string) => {
    if (table !== selectedTable?.name) selectTable(table);
    setColumnFocus((value) => ({ column, nonce: (value?.nonce ?? 0) + 1 }));
  };
  // A clarifying answer never opens itself as a tab (T18c), so it is not the "newest" result either.
  const newestId = session.results.filter((record) => record.status !== "clarify").at(-1)?.id;
  // A result view shows its own tab (or nothing once that tab was closed); a source view falls back to the newest open tab.
  const activeId = view.kind === "result" ? (openTabs.includes(view.id) ? view.id : undefined) : openTabs.at(-1) ?? newestId;
  const startCreate = () => { setSaveError(""); setCreate({ step: "start" }); };
  const saveManual = async (body: ManualSave, addToPage: boolean) => {
    setSaving(true); setSaveError("");
    try {
      const record = await api.manualChart(session.sid, body);
      dispatch(resultsMerged([...session.results, record]));
      dispatch(encodingChanged({ id: record.id, encoding: body.encoding }));
      dispatch(viewResult(record.id));
      setCreate(null);
      if (addToPage) await pageActions.add(record, body.encoding);
    } catch (caught) {
      setSaveError(caught instanceof ApiError && caught.detail ? caught.detail : "Không thể lưu biểu đồ");
    } finally {
      setSaving(false);
    }
  };
  const summary = activeId ? session.results.find((record) => record.id === activeId) : undefined;
  const visibleRecord = summary ? session.records[summary.id] ?? summary : undefined;
  const creating: Create | null = running ? null : create ?? (!visibleRecord ? { step: "start" } : null);
  // Legacy entry: opening the Analysis tab without any open result tab opens the newest result.
  useEffect(() => {
    if (tab === "analysis" && view.kind !== "result" && openTabs.length === 0 && newestId && !running) dispatch(tabOpened(newestId));
  }, [dispatch, newestId, openTabs.length, running, tab, view.kind]);
  return <div className="data-screen">
    <div className="screen-toolbar">
      <div className="data-tabs" role="tablist" aria-label="Nguồn dữ liệu">
        <button type="button" role="tab" aria-selected={tab === "data"} className={tab === "data" ? "active" : ""} onClick={() => setTabState((value) => ({ ...value, tab: "data" }))}><Table2 size={16} strokeWidth={1.75} />Dữ liệu</button>
        <button type="button" role="tab" aria-selected={tab === "analysis"} className={tab === "analysis" ? "active" : ""} onClick={() => setTabState((value) => ({ ...value, tab: "analysis" }))}><NotebookText size={16} strokeWidth={1.75} />Phân tích</button>
      </div>
      {tab === "data" && <button type="button" className="toolbar-create" onClick={() => { startCreate(); setTabState((value) => ({ ...value, tab: "analysis" })); }}><ChartColumnBig size={16} strokeWidth={1.75} aria-hidden />Tạo biểu đồ</button>}
      {tab === "data" && <button type="button" className="primary toolbar-add" onClick={() => setAddOpen(true)}><Plus size={16} strokeWidth={1.75} aria-hidden />Thêm bảng</button>}
    </div>
    <div className={tab === "data" ? "data-layout with-pane" : "data-layout"}>
      <main className={tab === "analysis" ? "data-content analysis-content" : "data-content data-view-content"}>
        {tab === "data" ? <div className="data-tab">
          {selectedTable ? <TableView key={selectedTable.name} wid={wid} table={selectedTable} focus={columnFocus} /> : <p className="data-empty">Workspace chưa có bảng.</p>}
        </div> : <div className="analysis-tab">
          {pageActions.notice && <div className="notice ok" role="status">{pageActions.notice}<button className="icon-button" type="button" aria-label="Đóng thông báo" title="Đóng" onClick={pageActions.clearNotice}><X size={14} strokeWidth={1.75} /></button></div>}
        {pageActions.error && <div className="notice error">{pageActions.error}<button className="icon-button" type="button" aria-label="Đóng" title="Đóng" onClick={pageActions.clearError}><X size={14} strokeWidth={1.75} /></button></div>}
          <ResultTabs ids={openTabs} activeId={creating || liveShown ? undefined : activeId} records={session.records} results={session.results} encodings={encodings} creating={creating}
            live={live !== null ? liveShown : null} onLive={() => { setCreate(null); setLiveState((value) => ({ ...value, show: true })); }}
            onSelect={(id) => { setCreate(null); setLiveState((value) => ({ ...value, show: false })); dispatch(viewResult(id)); }} onClose={(id) => dispatch(tabClosed(id))} onNew={startCreate} />
          {creating ? (creating.step === "build"
            ? <ChartBuilder key={creating.kind} wid={wid} tables={workspaceSchema.tables} initialTable={selectedTable?.name} kind={creating.kind} saving={saving} saveError={saveError}
              onBack={() => setCreate({ step: "start" })} onSave={(body, addToPage) => void saveManual(body, addToPage)} />
            : <ChartStart tables={workspaceSchema.tables} onPick={(kind) => { setSaveError(""); setCreate({ step: "build", kind }); }} />)
          : liveShown ? <div className="report-pane"><ReportStory sid={session.sid} live={live} /></div>
          : preparing ? <div className="report-pane"><ReportPreparing done={ask.steps.filter((step) => step.id.startsWith("report-step-") && step.status !== "running").length} total={ask.reportTotal} /></div>
          : running && live === null && !reportWritten ? <article className="analysis-block analysis-pending"><p className="block-question"><MessageSquare size={14} strokeWidth={1.75} aria-hidden />{ask.question}</p><Card title={ask.question}><div className="skeleton" aria-label="Đang xử lý"><div /><div /><div /></div></Card></article>
            : visibleRecord && (visibleRecord.question_type === "report"
              ? <div className="report-pane">{isMarkdownReport(visibleRecord.report)
                ? <ReportStory key={visibleRecord.id} record={visibleRecord} sid={session.sid} />
                : <ReportView key={visibleRecord.id} record={visibleRecord} sid={session.sid} />}</div>
              : <AnalysisBlock key={visibleRecord.id} record={visibleRecord} encoding={encodings[visibleRecord.id] ?? initialEncoding(visibleRecord)}
                requested={requestedResults} onResult={onResult} onSelect={(id) => dispatch(viewResult(id))} onAsk={onAsk}
                pageReady={pageActions.ready} added={pageActions.added(session.sid, visibleRecord.id)} onAdd={pageActions.add}
                onEncoding={changeEncoding} />)}
        </div>}
      </main>
      {tab === "data" && <DataPane wid={wid} tables={workspaceSchema.tables} selected={selectedTable?.name} upload={uploadOrigin} onAddTable={() => setAddOpen(true)}
        onSelectTable={selectTable} onSelectColumn={selectColumn} onSchemaReload={onSchemaReload} />}
    </div>
    {addOpen && (uploadOrigin
      ? <div className="dialog-backdrop"><section className="create-dialog add-table-dialog" role="dialog" aria-modal="true" aria-labelledby="add-table-title">
        <header><h2 id="add-table-title">Thêm bảng</h2><button type="button" className="icon-button" aria-label="Đóng" title="Đóng" onClick={() => setAddOpen(false)}><X size={16} strokeWidth={1.75} /></button></header>
        <DataLoader wid={wid} embedded onCancel={() => setAddOpen(false)} onDone={tablesAdded} />
      </section></div>
      : <div className="dialog-backdrop"><section className="create-dialog readonly-dialog" role="dialog" aria-modal="true" aria-labelledby="add-table-title">
        <header><h2 id="add-table-title">Thêm bảng</h2></header>
        <p>Workspace mẫu chỉ đọc nên không thêm bảng được. Hãy tạo workspace mới từ dữ liệu của bạn.</p>
        <div className="loader-actions"><button type="button" onClick={() => setAddOpen(false)}>Đóng</button><a className="primary button-link" href="#/new">Tạo workspace mới</a></div>
      </section></div>)}
  </div>;
}

function ResultTabs({ ids, activeId, records, results, encodings, creating, live, onLive, onSelect, onClose, onNew }: {
  ids: string[];
  activeId: string | undefined;
  records: Record<string, ResultRecord>;
  results: ResultRecord[];
  encodings: Record<string, ReturnType<typeof defaultEncoding>>;
  onSelect: (id: string) => void;
  creating: Create | null;
  /** null: no report is being written; otherwise whether its tab is the one shown. */
  live: boolean | null;
  onLive: () => void;
  onClose: (id: string) => void;
  onNew: () => void;
}) {
  return <div className="result-tabs" role="tablist" aria-label="Kết quả đang mở">
    {ids.map((id) => {
      const record = records[id] ?? results.find((item) => item.id === id);
      if (!record) return null;
      const Icon = record.question_type === "report" ? FileText
        : record.status !== "ok" || record.document ? Table2 : CHART_TYPES[(encodings[id] ?? initialEncoding(record)).chartKind].icon;
      return <div className={id === activeId ? "result-tab active" : "result-tab"} key={id}>
        <button type="button" role="tab" aria-selected={id === activeId} title={record.question} onClick={() => onSelect(id)}>
          <Icon size={14} strokeWidth={1.75} aria-hidden />{tabLabel(record.question)}
        </button>
        <button type="button" className="tab-close" aria-label={`Đóng ${id}`} title={`Đóng ${id}`} onClick={() => onClose(id)}><X size={12} strokeWidth={1.75} /></button>
      </div>;
    })}
    {live !== null && <div className={live ? "result-tab active" : "result-tab"}>
      <button type="button" role="tab" aria-selected={live} onClick={onLive}><PenLine size={14} strokeWidth={1.75} aria-hidden />Đang viết báo cáo…</button>
    </div>}
    <div className={creating ? "result-tab new-chart-tab active" : "result-tab new-chart-tab"}>
      <button type="button" role="tab" aria-selected={creating !== null} onClick={onNew}>+ Biểu đồ mới</button>
    </div>
  </div>;
}

function AnalysisBlock({ record, encoding, requested, pageReady, added, onResult, onSelect, onEncoding, onAdd, onAsk }: {
  record: ResultRecord;
  encoding: ReturnType<typeof defaultEncoding>;
  requested: Set<string>;
  onResult: (id: string) => Promise<ResultRecord | undefined> | ResultRecord | void;
  onSelect: (id: string) => void;
  onEncoding: (id: string, encoding: ReturnType<typeof defaultEncoding>) => void;
  pageReady: boolean;
  added: boolean;
  onAdd: (record: ResultRecord, encoding: ReturnType<typeof defaultEncoding>) => Promise<void>;
  onAsk?: AskFn;
}) {
  const [customizing, setCustomizing] = useState(false); const [sqlOpen, setSqlOpen] = useState(false);
  const [vegaView, setVegaView] = useState<View | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const rows = useMemo(() => record.rows ?? [], [record.rows]);
  const spec = useMemo(() => buildSpec(encoding, record.columns, rows), [encoding, record.columns, rows]);
  const loadResult = useCallback(() => {
    if (requested.has(record.id)) return;
    requested.add(record.id);
    void Promise.resolve(onResult(record.id)).then(
      (loaded) => { if (loaded === undefined) setLoadFailed(true); },
      () => setLoadFailed(true),
    );
  }, [onResult, record.id, requested]);
  useEffect(() => {
    if (record.status !== "ok" || record.rows !== undefined || requested.has(record.id)) return;
    loadResult();
  }, [loadResult, record.status, record.id, record.rows, requested]);
  const retry = () => { requested.delete(record.id); setLoadFailed(false); loadResult(); };
  const onView = useCallback((value: View) => setVegaView(value), []);
  const png = async () => {
    if (!vegaView) return;
    const link = document.createElement("a"); link.href = await vegaView.toImageURL("png", 2); link.download = `${record.id}.png`; link.click();
  };
  const onEncodingChange = useCallback((value: ReturnType<typeof defaultEncoding>) => onEncoding(record.id, value), [onEncoding, record.id]);
  const loaded = record.status !== "ok" || record.rows !== undefined;
  const hasToolbar = record.status === "ok" && !record.document && record.rows !== undefined;
  return <article className="analysis-block" id={`block-${record.id}`}>
    {hasToolbar && <ChartToolbar columns={record.columns} rows={rows} encoding={encoding} onEncoding={onEncodingChange}
      customizing={customizing} onToggleCustomizing={() => setCustomizing((value) => !value)} sqlOpen={sqlOpen} onToggleSql={() => setSqlOpen((value) => !value)}
      pageReady={pageReady} added={added} onAdd={() => void onAdd(record, encoding)}
      onPng={spec ? () => void png() : undefined} onCsv={() => downloadCsv(record.id, record.columns.map((column) => column.name), rows)} />}
    {loaded
      ? <ResultBody record={record} encoding={encoding} onEncoding={onEncodingChange} showEncoding={customizing} onCloseEncoding={() => setCustomizing(false)}
        showSql={sqlOpen} onCloseSql={() => setSqlOpen(false)} onOpenParent={onSelect} onView={onView} onAsk={onAsk} />
      : loadFailed ? <p className="result-load-error">Không tải được kết quả.<button type="button" onClick={retry}><RotateCcw size={14} strokeWidth={1.75} aria-hidden />Thử lại</button></p>
        : <p className="result-loading"><Loader2 size={16} strokeWidth={1.75} aria-hidden />Đang tải kết quả…</p>}
  </article>;
}
