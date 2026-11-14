import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { View } from "vega";
import { FileText, Loader2, MessageSquare, NotebookText, PanelLeft, Plus, RotateCcw, Table2, X } from "lucide-react";

import type { AskFn, ResultRecord, WorkspaceSchema } from "../api/types";
import { api } from "../api/client";
import { buildSpec } from "../chart/buildSpec";
import { CHART_TYPES } from "../chart/chartTypes";
import { defaultEncoding } from "../chart/defaultEncoding";
import { initialEncoding } from "../chart/initialEncoding";
import { downloadCsv } from "../csv";
import { formatNumber } from "../format";
import { useAppDispatch, useAppSelector } from "../store";
import { encodingChanged, tabClosed, tabOpened, viewResult, viewSource } from "../store/appSlice";
import { useAddToPage } from "../page/useAddToPage";
import { Card } from "./Card";
import { ChartToolbar } from "./ChartToolbar";
import { DataFlow } from "./DataFlow";
import { ResultBody } from "./ResultParts";
import { ReportView } from "./ReportView";
import { TableView } from "./TableView";

type Tab = "data" | "analysis";
type TabState = { tab: Tab; viewKey: string; running: boolean };

const TAB_LABEL_LENGTH = 28;
const tabLabel = (question: string) => question.length > TAB_LABEL_LENGTH ? `${question.slice(0, TAB_LABEL_LENGTH)}…` : question;

export function DataScreen({ wid, workspaceSchema, flowOpen, onFlowOpenChange, onSchemaReload, onSource, onResult, onAsk }: {
  wid: string;
  workspaceSchema: WorkspaceSchema;
  flowOpen: boolean;
  onFlowOpenChange: (open: boolean) => void;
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
  if (tabState.viewKey !== viewKey) setTabState({ tab: view.kind === "result" ? "analysis" : "data", viewKey, running });
  else if (!tabState.running && running) setTabState({ tab: "analysis", viewKey, running });
  else if (tabState.running !== running) setTabState({ ...tabState, running });
  const tab = tabState.tab;
  const selectedName = view.kind === "source" ? view.table : workspaceSchema.tables[0]?.name;
  const selectedTable = workspaceSchema.tables.find((table) => table.name === selectedName) ?? workspaceSchema.tables[0];
  const selectTable = (name: string) => { dispatch(viewSource(name)); onSource(name); };
  // A clarifying answer never opens itself as a tab (T18c), so it is not the "newest" result either.
  const newestId = session.results.filter((record) => record.status !== "clarify").at(-1)?.id;
  // A result view shows its own tab (or nothing once that tab was closed); a source view falls back to the newest open tab.
  const activeId = view.kind === "result" ? (openTabs.includes(view.id) ? view.id : undefined) : openTabs.at(-1) ?? newestId;
  const summary = activeId ? session.results.find((record) => record.id === activeId) : undefined;
  const visibleRecord = summary ? session.records[summary.id] ?? summary : undefined;
  // Legacy entry: opening the Analysis tab without any open result tab opens the newest result.
  useEffect(() => {
    if (tab === "analysis" && view.kind !== "result" && openTabs.length === 0 && newestId && !running) dispatch(tabOpened(newestId));
  }, [dispatch, newestId, openTabs.length, running, tab, view.kind]);
  return <div className="data-screen">
    <div className="screen-toolbar">
      <button className="icon-button" type="button" aria-label={flowOpen ? "Đóng luồng dữ liệu" : "Mở luồng dữ liệu"} title={flowOpen ? "Đóng luồng dữ liệu" : "Mở luồng dữ liệu"} onClick={() => onFlowOpenChange(!flowOpen)}><PanelLeft size={18} strokeWidth={1.75} /></button>
      <div className="data-tabs" role="tablist" aria-label="Nguồn dữ liệu">
        <button type="button" role="tab" aria-selected={tab === "data"} className={tab === "data" ? "active" : ""} onClick={() => setTabState((value) => ({ ...value, tab: "data" }))}><Table2 size={16} strokeWidth={1.75} />Dữ liệu</button>
        <button type="button" role="tab" aria-selected={tab === "analysis"} className={tab === "analysis" ? "active" : ""} onClick={() => setTabState((value) => ({ ...value, tab: "analysis" }))}><NotebookText size={16} strokeWidth={1.75} />Phân tích</button>
      </div>
    </div>
    <div className={flowOpen ? "data-layout flow-open" : "data-layout"}>
      {flowOpen && <DataFlow wid={wid} onSchemaReload={onSchemaReload} onSource={onSource} onResult={onResult} />}
      <main className={tab === "analysis" ? "data-content analysis-content" : "data-content"}>
        {tab === "data" ? <div className="data-tab">
          <div className="table-chips" role="group" aria-label="Bảng dữ liệu">
            {workspaceSchema.tables.map((table) => <button type="button" className={table.name === selectedTable?.name ? "active" : ""} aria-pressed={table.name === selectedTable?.name} key={table.name} onClick={() => selectTable(table.name)}>{table.name} · {formatNumber(table.row_count)}</button>)}
            {workspace?.origin === "upload" && <a className="add-data-link" href={`#/w/${encodeURIComponent(wid)}/add`}><Plus size={15} strokeWidth={1.75} />Thêm dữ liệu</a>}
          </div>
          {selectedTable ? <Card title={<code>{selectedTable.name}</code>} subtitle={`${formatNumber(selectedTable.row_count)} dòng × ${selectedTable.columns.length} cột`}>
            {selectedTable.description_vi && <p className="table-description">{selectedTable.description_vi}</p>}
            <TableView wid={wid} table={selectedTable} />
          </Card> : <p className="data-empty">Workspace chưa có bảng.</p>}
        </div> : <div className="analysis-tab">
          {pageActions.error && <div className="notice error">{pageActions.error}<button className="icon-button" type="button" aria-label="Đóng" title="Đóng" onClick={pageActions.clearError}><X size={14} strokeWidth={1.75} /></button></div>}
          {openTabs.length > 0 && <ResultTabs ids={openTabs} activeId={activeId} records={session.records} results={session.results} encodings={encodings}
            onSelect={(id) => dispatch(viewResult(id))} onClose={(id) => dispatch(tabClosed(id))} />}
          {ask.status === "running" ? <article className="analysis-block analysis-pending"><p className="block-question"><MessageSquare size={14} strokeWidth={1.75} aria-hidden />{ask.question}</p><Card title={ask.question}><div className="skeleton" aria-label="Đang xử lý"><div /><div /><div /></div></Card></article>
            : visibleRecord && (visibleRecord.question_type === "report"
              ? <div className="report-pane"><ReportView key={visibleRecord.id} record={visibleRecord} sid={session.sid} /></div>
              : <AnalysisBlock key={visibleRecord.id} record={visibleRecord} encoding={encodings[visibleRecord.id] ?? initialEncoding(visibleRecord)}
                requested={requestedResults} onResult={onResult} onSelect={(id) => dispatch(viewResult(id))} onAsk={onAsk}
                pageReady={pageActions.ready} added={pageActions.added(session.sid, visibleRecord.id)} onAdd={pageActions.add}
                onEncoding={changeEncoding} />)}
          {!visibleRecord && ask.status !== "running" && <div className="analysis-empty"><NotebookText size={32} strokeWidth={1.75} aria-hidden /><p>Chưa có câu hỏi nào. Đặt câu hỏi ở khung trợ lý bên phải.</p></div>}
        </div>}
      </main>
    </div>
  </div>;
}

function ResultTabs({ ids, activeId, records, results, encodings, onSelect, onClose }: {
  ids: string[];
  activeId: string | undefined;
  records: Record<string, ResultRecord>;
  results: ResultRecord[];
  encodings: Record<string, ReturnType<typeof defaultEncoding>>;
  onSelect: (id: string) => void;
  onClose: (id: string) => void;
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
