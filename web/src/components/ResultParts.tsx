import { useMemo, useRef, useState, type CSSProperties, type FormEvent, type KeyboardEvent, type PointerEvent } from "react";
import type { View } from "vega";
import { ChevronLeft, ChevronRight, ChevronsDown, ChevronsUp, Copy, Maximize2, MessageCircleQuestion, Minimize2, Send, X, ZoomIn, ZoomOut } from "lucide-react";

import { ApiError, api } from "../api/client";
import { buildSpec } from "../chart/buildSpec";
import type { ChartEncoding } from "../chart/defaultEncoding";
import { kpiLabel } from "../chart/kpiLabel";
import { chartTitle, columnTitle } from "../chart/title";
import { displayValue, formatNumber } from "../format";
import { useAppDispatch, useAppSelector } from "../store";
import { resultLoaded } from "../store/appSlice";
import { ChartView } from "./ChartView";
import { DataDocumentView } from "./DataDocumentView";
import { EncodingShelf } from "./EncodingShelf";
import { KindIcon } from "./KindIcon";

type ResultRecord = import("../api/types").ResultRecord;
type AskFn = import("../api/types").AskFn;
const CHART_WIDTH = 480;
const CHART_HEIGHT = 300;
const PARENT_LABEL_LENGTH = 80;
const ZOOM_KEY = "viqa.chart-zoom";
const MIN_ZOOM = 50;
const MAX_ZOOM = 200;
const ZOOM_STEP = 10;
const clampZoom = (value: number) => Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.round(value)));
function readZoom(): number {
  try {
    const raw = window.localStorage.getItem(ZOOM_KEY);
    if (raw === null || raw.trim() === "") return 100;
    const stored = Number(raw);
    return Number.isFinite(stored) ? clampZoom(stored) : 100;
  } catch { return 100; }
}
function writeZoom(value: number) {
  try { window.localStorage.setItem(ZOOM_KEY, String(value)); } catch { /* storage unavailable */ }
}
const MIN_RATIO = 0.2;
const MAX_RATIO = 0.8;
const DEFAULT_RATIO = 0.5;
const SPLIT_KEY = "viqa.result-split";
const clampRatio = (value: number) => Math.min(MAX_RATIO, Math.max(MIN_RATIO, Math.round(value * 1000) / 1000));
function readRatio(): number {
  try {
    const raw = window.localStorage.getItem(SPLIT_KEY);
    const stored = Number(raw);
    return raw !== null && Number.isFinite(stored) ? clampRatio(stored) : DEFAULT_RATIO;
  } catch { return DEFAULT_RATIO; }
}
function writeRatio(value: number) {
  try { window.localStorage.setItem(SPLIT_KEY, String(value)); } catch { /* storage unavailable */ }
}
const stageLabels: Record<string, string> = { initial: "lần đầu", repair: "tự sửa lỗi" };

/** Body of an analysis result: chart stage, optional right-hand drawers (encoding, SQL) and the data table at the bottom. */
export function ResultBody({ record, encoding, onEncoding, showEncoding, onCloseEncoding, showSql = false, onCloseSql, onOpenParent, onView, onAsk }: {
  record: ResultRecord;
  encoding: ChartEncoding;
  onEncoding: (value: ChartEncoding) => void;
  showEncoding: boolean;
  onCloseEncoding?: () => void;
  showSql?: boolean;
  onCloseSql?: () => void;
  onOpenParent?: (id: string) => void;
  onView: (value: View) => void;
  onAsk?: AskFn;
}) {
  const sid = useAppSelector((state) => state.app.session.sid);
  const running = useAppSelector((state) => state.app.ask.status === "running");
  const parentQuestion = useAppSelector((state) => record.parent_id ? state.app.session.records[record.parent_id]?.question : undefined);
  const parentLabel = parentQuestion ? (parentQuestion.length > PARENT_LABEL_LENGTH ? `${parentQuestion.slice(0, PARENT_LABEL_LENGTH)}…` : parentQuestion) : "kết quả trước";
  const [maximized, setMaximized] = useState(false);
  const [ratio, setRatioState] = useState(readRatio);
  const setRatio = (value: number) => { const next = clampRatio(value); setRatioState(next); writeRatio(next); };
  const bodyRef = useRef<HTMLDivElement>(null);
  const [zoom, setZoomState] = useState(readZoom);
  const setZoom = (value: number) => { const next = clampZoom(value); setZoomState(next); writeZoom(next); };
  const rows = useMemo(() => record.rows ?? [], [record.rows]);
  // A compact fixed-size chart (480 x 300 at 100%) centred in the stage; the stage scrolls when the chart is larger.
  const spec = useMemo(() => buildSpec(encoding, record.columns, rows, { width: Math.round(CHART_WIDTH * zoom / 100), height: Math.round(CHART_HEIGHT * zoom / 100) }), [encoding, record.columns, rows, zoom]);
  const hasChart = spec !== null;
  if (record.status !== "ok") return <StatusCard status={record.status} error={record.error} sql={record.sql} scopeReason={record.plan?.scope_reason} suggestions={record.plan?.suggestions} onAsk={onAsk} disabled={running} />;
  if (record.document) return <DataDocumentView document={record.document} />;
  const kpiField = encoding.channels.y?.field;
  const kpiValue = displayValue(rows[0]?.[record.columns.findIndex((column) => column.name === kpiField)]).text;
  const kpiTitle = columnTitle(record.columns.find((column) => column.name === kpiField), kpiField ?? "");
  const kpiName = kpiLabel(encoding, record.columns, rows[0]);
  const isKpi = encoding.chartKind === "kpi";
  const split = !maximized && !isKpi && hasChart;
  const bodyClass = ["result-body", maximized ? "table-max" : "", isKpi ? "kpi-result" : "", !isKpi && !hasChart ? "table-only" : ""].filter(Boolean).join(" ");
  return <div className={bodyClass} ref={bodyRef}>
    {record.warnings.map((warning) => <p className="notice warning" key={warning}>{warning}</p>)}
    <div className="chart-row" style={split ? { flexGrow: ratio } : undefined}>
      <section className="chart-stage">
        {spec && !isKpi && <div className="chart-zoom">
          <button className="icon-button" type="button" aria-label="Thu nhỏ biểu đồ" title="Thu nhỏ biểu đồ" disabled={zoom <= MIN_ZOOM} onClick={() => setZoom(zoom - ZOOM_STEP)}><ZoomOut size={14} strokeWidth={1.75} /></button>
          <input type="range" aria-label="Mức thu phóng biểu đồ" min={MIN_ZOOM} max={MAX_ZOOM} step={ZOOM_STEP} value={zoom} onChange={(event) => setZoom(Number(event.target.value))} onDoubleClick={() => setZoom(100)} />
          <button className="icon-button" type="button" aria-label="Phóng to biểu đồ" title="Phóng to biểu đồ" disabled={zoom >= MAX_ZOOM} onClick={() => setZoom(zoom + ZOOM_STEP)}><ZoomIn size={14} strokeWidth={1.75} /></button>
        </div>}
        <h2 className="stage-title">{chartTitle(record.question)}</h2>
        {record.parent_id && <p className="stage-parent">Hỏi tiếp từ <button className="parent-result" type="button" onClick={() => onOpenParent?.(record.parent_id!)}>{parentLabel}</button></p>}
        {encoding.chartKind === "kpi"
          ? <div className="kpi">{kpiName && <b className="kpi-label">{kpiName}</b>}<strong>{kpiValue}</strong><span>{kpiTitle}</span></div>
          : spec ? <div className="chart-fill"><ChartView id={record.id} spec={spec} onView={onView} thumbnailKey={`${sid}/${record.id}`} /></div> : null}
      </section>
      {showEncoding && <aside className="encoding-drawer" aria-label="Tùy chỉnh biểu đồ">
        <header><strong>Tùy chỉnh biểu đồ</strong><button className="icon-button" type="button" aria-label="Đóng tùy chỉnh" title="Đóng tùy chỉnh" onClick={onCloseEncoding}><X size={14} strokeWidth={1.75} /></button></header>
        <EncodingShelf columns={record.columns} rows={rows} encoding={encoding} onChange={onEncoding} />
        <ChartEditForm record={record} encoding={encoding} onEncoding={onEncoding} />
      </aside>}
      {showSql && <aside className="sql-pane" aria-label="Ngăn SQL">
        <header><strong>SQL</strong><button className="icon-button" type="button" aria-label="Đóng ngăn SQL" title="Đóng ngăn SQL" onClick={onCloseSql}><X size={14} strokeWidth={1.75} /></button></header>
        <SqlView record={record} />
        {record.facts?.length ? <section className="key-facts"><span className="section-label">Số liệu chính</span><ul>{record.facts.map((fact) => <li key={fact}>{fact}</li>)}</ul></section> : null}
      </aside>}
    </div>
    {split && <SplitHandle ratio={ratio} bodyRef={bodyRef} onChange={setRatio} />}
    <ResultTable record={record} rows={rows} maximized={maximized} onToggle={() => setMaximized((value) => !value)} style={split ? { flexGrow: 1 - ratio } : undefined}
      zoom={split ? { ratio, onChange: setRatio } : undefined} />
  </div>;
}

function ChartEditForm({ record, encoding, onEncoding }: { record: ResultRecord; encoding: ChartEncoding; onEncoding: (value: ChartEncoding) => void }) {
  const dispatch = useAppDispatch();
  const { sid } = useAppSelector((state) => state.app.session);
  const selectedModel = useAppSelector((state) => state.app.selectedModel);
  const [chartInstruction, setChartInstruction] = useState("");
  const [chartEditing, setChartEditing] = useState(false);
  const [chartEditNote, setChartEditNote] = useState("");
  const [chartEditError, setChartEditError] = useState("");
  const editChart = async (event: FormEvent) => {
    event.preventDefault();
    const instruction = chartInstruction.trim();
    if (!instruction || chartEditing) return;
    setChartEditing(true); setChartEditError(""); setChartEditNote("");
    try {
      const response = await api.editChart(sid, record.id, instruction, encoding, selectedModel || undefined);
      onEncoding(response.encoding);
      dispatch(resultLoaded({ ...record, encoding: response.encoding }));
      setChartEditNote(response.explanation);
      setChartInstruction("");
    } catch (error) {
      setChartEditError(error instanceof ApiError && error.detail ? error.detail : "Không sửa được biểu đồ");
    } finally {
      setChartEditing(false);
    }
  };
  return <>
    <form className="chart-edit-form" onSubmit={(event) => void editChart(event)}>
      <input value={chartInstruction} disabled={chartEditing} maxLength={500} placeholder="Sửa biểu đồ bằng lời, ví dụ: đổi sang cột ngang, tô màu theo vùng" onChange={(event) => setChartInstruction(event.target.value)} />
      <button className="icon-button" type="submit" aria-label="Áp dụng" title="Áp dụng" disabled={chartEditing || !chartInstruction.trim()}><Send size={14} strokeWidth={1.75} /></button>
    </form>
    {chartEditing && <p className="chart-edit-status">Đang sửa biểu đồ…</p>}
    {chartEditNote && <p className="chart-edit-note">{chartEditNote}</p>}
    {chartEditError && <p className="notice error">{chartEditError}</p>}
  </>;
}

/** Horizontal drag bar between the chart and the table; keyboard, double-click and pointer drag all adjust the chart share. */
function SplitHandle({ ratio, bodyRef, onChange }: { ratio: number; bodyRef: { current: HTMLDivElement | null }; onChange: (value: number) => void }) {
  const dragging = useRef(false);
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    dragging.current = true;
    try { event.currentTarget.setPointerCapture?.(event.pointerId); } catch { /* synthetic pointers have no capture */ }
    event.preventDefault();
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!dragging.current || !bodyRef.current) return;
    const rect = bodyRef.current.getBoundingClientRect();
    if (rect.height > 0) onChange((event.clientY - rect.top) / rect.height);
  };
  const stop = (event: PointerEvent<HTMLDivElement>) => {
    dragging.current = false;
    try { event.currentTarget.releasePointerCapture?.(event.pointerId); } catch { /* not captured */ }
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const next = event.key === "ArrowUp" ? ratio - 0.05 : event.key === "ArrowDown" ? ratio + 0.05 : event.key === "Home" ? MIN_RATIO : event.key === "End" ? MAX_RATIO : null;
    if (next === null) return;
    event.preventDefault();
    onChange(next);
  };
  return <div className="split-handle" role="separator" aria-orientation="horizontal" aria-label="Kéo để đổi kích thước biểu đồ và bảng" aria-valuenow={Math.round(ratio * 100)} aria-valuemin={20} aria-valuemax={80} tabIndex={0}
    onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={stop} onPointerCancel={stop} onKeyDown={onKeyDown} onDoubleClick={() => onChange(DEFAULT_RATIO)}><span className="split-grip" /></div>;
}

function ResultTable({ record, rows, maximized, onToggle, style, zoom }: { record: ResultRecord; rows: unknown[][]; maximized: boolean; onToggle: () => void; style?: CSSProperties; zoom?: { ratio: number; onChange: (value: number) => void } }) {
  const [page, setPage] = useState(0);
  const label = maximized ? "Thu nhỏ bảng" : "Phóng to bảng";
  return <section className="result-table" style={style}>
    <header className="result-table-head">
      <span>{formatNumber(record.row_count)} dòng × {record.columns.length} cột</span>
      <span className="result-table-actions">
        {zoom && <>
          <button className="icon-button" type="button" aria-label="Thu hẹp vùng biểu đồ" title="Thu hẹp vùng biểu đồ" onClick={() => zoom.onChange(zoom.ratio - 0.1)}><ChevronsUp size={14} strokeWidth={1.75} /></button>
          <button className="icon-button" type="button" aria-label="Mở rộng vùng biểu đồ" title="Mở rộng vùng biểu đồ" onClick={() => zoom.onChange(zoom.ratio + 0.1)}><ChevronsDown size={14} strokeWidth={1.75} /></button>
        </>}
        <button className="icon-button" type="button" aria-label={label} title={label} aria-pressed={maximized} onClick={onToggle}>{maximized ? <Minimize2 size={14} strokeWidth={1.75} /> : <Maximize2 size={14} strokeWidth={1.75} />}</button>
      </span>
    </header>
    <DataTable columns={record.columns} rows={rows.slice(page * 100, page * 100 + 100)} computed startIndex={page * 100} />
    {rows.length > 100 && <div className="pagination"><button disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft size={14} strokeWidth={1.75} aria-hidden />Trước</button><span>Trang {page + 1}</span><button disabled={(page + 1) * 100 >= rows.length} onClick={() => setPage(page + 1)}>Sau<ChevronRight size={14} strokeWidth={1.75} aria-hidden /></button></div>}
    {record.truncated && <p className="muted">Chỉ hiện 1.000 dòng đầu</p>}
  </section>;
}

export function DataTable({ columns, rows, computed, startIndex = 0 }: { columns: import("../api/types").Column[]; rows: unknown[][]; computed: boolean; startIndex?: number }) {
  return <div className="table-wrap"><table><thead><tr><th>#</th>{columns.map((column) => <th key={column.name} className={computed && column.computed ? "computed" : column.kind === "num" ? "numeric" : ""}><span><KindIcon kind={column.kind} /></span> {column.name}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}><td>{startIndex + index + 1}</td>{columns.map((column, columnIndex) => { const value = displayValue(row[columnIndex], column.kind); return <td key={column.name} title={value.title} className={computed && column.computed ? "computed numeric" : column.kind === "num" ? "numeric" : ""}>{value.text}</td>; })}</tr>)}</tbody></table></div>;
}

export function SqlView({ record }: { record: import("../api/types").ResultRecord }) {
  const dispatch = useAppDispatch();
  const { sid } = useAppSelector((state) => state.app.session);
  const selectedModel = useAppSelector((state) => state.app.selectedModel);
  const [explanation, setExplanation] = useState(record.explanation);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const attempts = record.attempts.length ? record.attempts : [{ sql: record.sql ?? "", stage: "initial" as const, error: record.error, safety_rejected: false }];
  const explain = async () => {
    if (!record.sql || explanation || loading) return;
    setLoading(true); setError("");
    try {
      const response = await api.explainSql(sid, record.id, selectedModel || undefined);
      setExplanation(response.explanation);
      dispatch(resultLoaded({ ...record, explanation: response.explanation }));
    } catch (reason) {
      setError(reason instanceof ApiError && reason.detail ? reason.detail : "Không giải thích được SQL");
    } finally {
      setLoading(false);
    }
  };
  return <div className="sql-view">
    <div className="sql-tools">
      {record.sql && !explanation ? <button className="sql-explain-button" type="button" disabled={loading} onClick={() => void explain()}><MessageCircleQuestion size={14} strokeWidth={1.75} aria-hidden />{loading ? "Đang giải thích…" : "Giải thích"}</button> : <span />}
      <button className="icon-button" type="button" aria-label="Sao chép" title="Sao chép" onClick={() => void navigator.clipboard?.writeText(record.sql ?? "")}><Copy size={14} strokeWidth={1.75} /></button>
    </div>
    {attempts.map((attempt, index) => <div key={index}><h4>Lần thử {index + 1} · {stageLabels[attempt.stage] ?? attempt.stage}</h4><pre>{attempt.sql}</pre>{attempt.error && <p className="sql-error">{attempt.error}</p>}</div>)}
    {explanation && <section className="sql-explanation"><span className="section-label">Giải thích SQL</span><p>{explanation.summary}</p><ol>{explanation.steps.map((step) => <li key={step}>{step}</li>)}</ol></section>}
    {error && <p className="notice error">{error}</p>}
  </div>;
}

export function StatusCard({ status, error, sql, scopeReason, suggestions, onAsk, disabled }: { status: import("../api/types").ResultStatus; error: string | null; sql: string | null; scopeReason?: string; suggestions?: string[]; onAsk?: AskFn; disabled?: boolean }) {
  if (status === "clarify") return <section className="status-card clarify"><h2>Cần làm rõ câu hỏi</h2><p>{scopeReason}</p>{suggestions && suggestions.length > 0 && <div className="suggestion-chips">{suggestions.map((item) => <button type="button" key={item} disabled={disabled || !onAsk} onClick={() => onAsk?.(item, undefined, true)}>{item}</button>)}</div>}</section>;
  const message = status === "blocked" ? "Câu lệnh bị chặn: chỉ cho phép truy vấn đọc dữ liệu" : status === "empty" ? "Truy vấn chạy được nhưng không có dòng nào" : status === "out_of_scope" ? "Câu hỏi nằm ngoài phạm vi dữ liệu" : error || "Không thể hoàn tất câu hỏi";
  return <section className={`status-card ${status}`}><h2>{message}</h2>{status === "out_of_scope" && <><p>{scopeReason}</p><p>Hệ thống chỉ trả lời từ các bảng trong workspace này.</p>{suggestions && suggestions.length > 0 && <><h3 className="section-label">Bạn có thể hỏi:</h3><ul>{suggestions.map((item) => <li key={item}>{item}</li>)}</ul></>}</>}{sql && <pre>{sql}</pre>}{status === "error" && <p>Thử diễn đạt lại câu hỏi cụ thể hơn</p>}</section>;
}
