import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { View } from "vega";
import { Check, ChevronLeft, ChevronRight, Download, ImageDown, Loader2, MessageSquare, NotebookText, PanelLeft, Plus, RotateCcw, SquarePlus, Table2, X } from "lucide-react";

import type { ResultRecord, WorkspaceSchema } from "../api/types";
import { api } from "../api/client";
import { buildSpec } from "../chart/buildSpec";
import { defaultEncoding } from "../chart/defaultEncoding";
import { initialEncoding } from "../chart/initialEncoding";
import { downloadCsv } from "../csv";
import { formatNumber } from "../format";
import { useAppDispatch, useAppSelector } from "../store";
import { encodingChanged, viewResult, viewSource } from "../store/appSlice";
import { useAddToPage } from "../page/useAddToPage";
import { Card } from "./Card";
import { DataFlow } from "./DataFlow";
import { ResultBody } from "./ResultParts";
import { ReportView } from "./ReportView";
import { TableView } from "./TableView";

type Tab = "data" | "analysis";
type TabState = { tab: Tab; viewKey: string; running: boolean };

export function DataScreen({ wid, workspaceSchema, flowOpen, onFlowOpenChange, onSchemaReload, onSource, onResult }: {
  wid: string;
  workspaceSchema: WorkspaceSchema;
  flowOpen: boolean;
  onFlowOpenChange: (open: boolean) => void;
  onSchemaReload: () => void;
  onSource: (name: string) => void;
  onResult: (id: string) => Promise<ResultRecord | undefined> | ResultRecord | void;
}) {
  const dispatch = useAppDispatch();
  const { ask, encodings, session, view, workspace } = useAppSelector((state) => state.app);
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
  const viewedIndex = view.kind === "result" ? session.results.findIndex((record) => record.id === view.id) : -1;
  const resultIndex = viewedIndex >= 0 ? viewedIndex : session.results.length - 1;
  const summary = session.results[resultIndex];
  const visibleRecord = summary ? session.records[summary.id] ?? summary : undefined;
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
      <main className="data-content">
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
          {ask.status === "running" ? <article className="analysis-block analysis-pending"><p className="block-question"><MessageSquare size={14} strokeWidth={1.75} aria-hidden />{ask.question}</p><Card title={ask.question}><div className="skeleton" aria-label="Đang xử lý"><div /><div /><div /></div></Card></article>
            : visibleRecord && <>
              <nav className="result-navigation" aria-label="Điều hướng kết quả">
                <span>Câu {resultIndex + 1} / {session.results.length}</span>
                <button className="icon-button" type="button" aria-label="Câu trước" title="Câu trước" disabled={resultIndex === 0} onClick={() => dispatch(viewResult(session.results[resultIndex - 1].id))}><ChevronLeft size={16} strokeWidth={1.75} /></button>
                <button className="icon-button" type="button" aria-label="Câu sau" title="Câu sau" disabled={resultIndex === session.results.length - 1} onClick={() => dispatch(viewResult(session.results[resultIndex + 1].id))}><ChevronRight size={16} strokeWidth={1.75} /></button>
              </nav>
              {visibleRecord.question_type === "report" ? <ReportView key={visibleRecord.id} record={visibleRecord} sid={session.sid} /> : <AnalysisBlock key={visibleRecord.id} record={visibleRecord}
                selected={view.kind === "result" && view.id === visibleRecord.id} encoding={encodings[visibleRecord.id] ?? initialEncoding(visibleRecord)}
                requested={requestedResults} onResult={onResult} onSelect={(id) => dispatch(viewResult(id))}
                pageReady={pageActions.ready} added={pageActions.added(session.sid, visibleRecord.id)} onAdd={pageActions.add}
                onEncoding={changeEncoding} />}
            </>}
          {!session.results.length && ask.status !== "running" && <div className="analysis-empty"><NotebookText size={32} strokeWidth={1.75} aria-hidden /><p>Chưa có câu hỏi nào. Đặt câu hỏi ở khung trợ lý bên phải.</p></div>}
        </div>}
      </main>
    </div>
  </div>;
}

function AnalysisBlock({ record, selected, encoding, requested, pageReady, added, onResult, onSelect, onEncoding, onAdd }: {
  record: ResultRecord;
  selected: boolean;
  encoding: ReturnType<typeof defaultEncoding>;
  requested: Set<string>;
  onResult: (id: string) => Promise<ResultRecord | undefined> | ResultRecord | void;
  onSelect: (id: string) => void;
  onEncoding: (id: string, encoding: ReturnType<typeof defaultEncoding>) => void;
  pageReady: boolean;
  added: boolean;
  onAdd: (record: ResultRecord, encoding: ReturnType<typeof defaultEncoding>) => Promise<void>;
}) {
  const [customizing, setCustomizing] = useState(false); const [vegaView, setVegaView] = useState<View | null>(null);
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
  const title = record.question.length > 80 ? `${record.question.slice(0, 79)}…` : record.question;
  const subtitle = <>{record.id} · {formatNumber(record.row_count)} dòng × {record.columns.length} cột{record.parent_id && <> · hỏi tiếp từ <button className="parent-result" type="button" onClick={(event) => { event.stopPropagation(); onSelect(record.parent_id!); }}>{record.parent_id}</button></>}</>;
  const actions = <>
    {spec && <button className="icon-button" type="button" aria-label="Tải PNG" title="Tải PNG" onClick={() => void png()}><ImageDown size={15} strokeWidth={1.75} /></button>}
    <button className="icon-button" type="button" aria-label="Tải CSV" title="Tải CSV" onClick={() => downloadCsv(record.id, record.columns.map((column) => column.name), rows)}><Download size={15} strokeWidth={1.75} /></button>
    {record.status === "ok" && !record.document && <button className="icon-button" type="button" aria-label={added ? "Đã có trên Page View" : "Thêm vào Page View"} title={added ? "Đã có trên Page View" : pageReady ? "Thêm vào Page View" : "Đang tải Page View…"} disabled={added || !pageReady} onClick={() => void onAdd(record, encoding)}>{added ? <Check size={15} strokeWidth={1.75} /> : <SquarePlus size={15} strokeWidth={1.75} />}</button>}
  </>;
  return <article className="analysis-block" id={`block-${record.id}`}>
    <p className="block-question"><MessageSquare size={14} strokeWidth={1.75} aria-hidden />{record.question}</p>
    <Card title={title} subtitle={subtitle} actions={actions} selected={selected} onSelect={() => onSelect(record.id)}>
      {record.status !== "ok" || record.rows !== undefined
        ? <ResultBody record={record} encoding={encoding} onEncoding={(value) => onEncoding(record.id, value)} showEncoding={customizing} onShowEncoding={() => setCustomizing(true)} onView={onView} />
        : loadFailed ? <p className="result-load-error">Không tải được kết quả.<button type="button" onClick={retry}><RotateCcw size={14} strokeWidth={1.75} aria-hidden />Thử lại</button></p>
          : <p className="result-loading"><Loader2 size={16} strokeWidth={1.75} aria-hidden />Đang tải kết quả…</p>}
    </Card>
  </article>;
}
