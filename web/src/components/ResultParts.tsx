import { useMemo, useState, type FormEvent } from "react";
import type { View } from "vega";
import { ChevronLeft, ChevronRight, Copy, MessageCircleQuestion, Send, SlidersHorizontal } from "lucide-react";

import { ApiError, api } from "../api/client";
import { buildSpec } from "../chart/buildSpec";
import type { ChartEncoding } from "../chart/defaultEncoding";
import { displayValue } from "../format";
import { useAppDispatch, useAppSelector } from "../store";
import { resultLoaded } from "../store/appSlice";
import { ChartView } from "./ChartView";
import { DataDocumentView } from "./DataDocumentView";
import { EncodingShelf } from "./EncodingShelf";
import { KindIcon } from "./KindIcon";

export function ResultBody({ record, encoding, onEncoding, showEncoding, onShowEncoding, onView }: {
  record: import("../api/types").ResultRecord;
  encoding: ChartEncoding;
  onEncoding: (value: ChartEncoding) => void;
  showEncoding: boolean;
  onShowEncoding?: () => void;
  onView: (value: View) => void;
}) {
  const dispatch = useAppDispatch();
  const { sid } = useAppSelector((state) => state.app.session);
  const selectedModel = useAppSelector((state) => state.app.selectedModel);
  const [tab, setTab] = useState<"table" | "sql">("table"); const [page, setPage] = useState(0);
  const [chartInstruction, setChartInstruction] = useState("");
  const [chartEditing, setChartEditing] = useState(false);
  const [chartEditNote, setChartEditNote] = useState("");
  const [chartEditError, setChartEditError] = useState("");
  const rows = useMemo(() => record.rows ?? [], [record.rows]); const spec = useMemo(() => buildSpec(encoding, record.columns, rows), [encoding, record.columns, rows]);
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
  if (record.status !== "ok") return <StatusCard status={record.status} error={record.error} sql={record.sql} scopeReason={record.plan?.scope_reason} suggestions={record.plan?.suggestions} />;
  if (record.document) return <DataDocumentView document={record.document} />;
  return <>
    {record.warnings.map((warning) => <p className="notice warning" key={warning}>{warning}</p>)}
    {record.insight && <InsightText text={record.insight} source={record.insight_source} />}
    {showEncoding ? <><EncodingShelf columns={record.columns} rows={rows} encoding={encoding} onChange={onEncoding} />
      <form className="chart-edit-form" onSubmit={(event) => void editChart(event)}>
        <input value={chartInstruction} disabled={chartEditing} maxLength={500} placeholder="Sửa biểu đồ bằng lời, ví dụ: đổi sang cột ngang, tô màu theo vùng" onChange={(event) => setChartInstruction(event.target.value)} />
        <button className="icon-button" type="submit" aria-label="Áp dụng" title="Áp dụng" disabled={chartEditing || !chartInstruction.trim()}><Send size={14} strokeWidth={1.75} /></button>
      </form>
      {chartEditing && <p className="chart-edit-status">Đang sửa biểu đồ…</p>}
      {chartEditNote && <p className="chart-edit-note">{chartEditNote}</p>}
      {chartEditError && <p className="notice error">{chartEditError}</p>}
    </>
      : <button className="customize-chart" type="button" onClick={onShowEncoding}><SlidersHorizontal size={14} strokeWidth={1.75} aria-hidden />Tùy chỉnh biểu đồ</button>}
    {encoding.chartKind === "kpi" ? <div className="kpi"><span>{encoding.channels.y?.field}</span>{displayValue(rows[0]?.[record.columns.findIndex((column) => column.name === encoding.channels.y?.field)]).text}</div> : spec ? <ChartView id={record.id} spec={spec} onView={onView} /> : null}
    <section className="data-box"><header><strong>{record.id}</strong><span> · {record.row_count} dòng × {record.columns.length} cột</span><nav><button className={tab === "table" ? "active" : ""} onClick={() => setTab("table")}>Bảng</button><button className={tab === "sql" ? "active" : ""} onClick={() => setTab("sql")}>SQL</button></nav></header>
      {tab === "table" ? <><DataTable columns={record.columns} rows={rows.slice(page * 100, page * 100 + 100)} computed startIndex={page * 100} />{rows.length > 100 && <div className="pagination"><button disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft size={14} strokeWidth={1.75} aria-hidden />Trước</button><span>Trang {page + 1}</span><button disabled={(page + 1) * 100 >= rows.length} onClick={() => setPage(page + 1)}>Sau<ChevronRight size={14} strokeWidth={1.75} aria-hidden /></button></div>}{record.truncated && <p className="muted">Chỉ hiện 1.000 dòng đầu</p>}<p className="legend">cột tính toán · # số · Aa chữ · ◷ thời gian · chỉ xem</p></> : <SqlView record={record} />}
    </section>
  </>;
}

export function InsightText({ text, source }: { text: string; source?: import("../api/types").ResultRecord["insight_source"] }) {
  return <div className="insight-text"><span className="section-label">{source === "facts" ? "Số liệu chính" : "Nhận xét"}</span><p>{text}</p></div>;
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
    <button className="icon-button" type="button" aria-label="Sao chép" title="Sao chép" onClick={() => void navigator.clipboard?.writeText(record.sql ?? "")}><Copy size={14} strokeWidth={1.75} /></button>
    {record.sql && !explanation && <button className="sql-explain-button" type="button" disabled={loading} onClick={() => void explain()}><MessageCircleQuestion size={14} strokeWidth={1.75} aria-hidden />{loading ? "Đang giải thích…" : "Giải thích"}</button>}
    {attempts.map((attempt, index) => <div key={index}><h4>Lần thử {index + 1} · {attempt.stage}</h4><pre>{attempt.sql}</pre>{attempt.error && <p className="sql-error">{attempt.error}</p>}</div>)}
    {explanation && <section className="sql-explanation"><span className="section-label">Giải thích SQL</span><p>{explanation.summary}</p><ol>{explanation.steps.map((step) => <li key={step}>{step}</li>)}</ol></section>}
    {error && <p className="notice error">{error}</p>}
  </div>;
}

export function StatusCard({ status, error, sql, scopeReason, suggestions }: { status: import("../api/types").ResultStatus; error: string | null; sql: string | null; scopeReason?: string; suggestions?: string[] }) {
  const message = status === "blocked" ? "Câu lệnh bị chặn: chỉ cho phép truy vấn đọc dữ liệu" : status === "empty" ? "Truy vấn chạy được nhưng không có dòng nào" : status === "out_of_scope" ? "Câu hỏi nằm ngoài phạm vi dữ liệu" : error || "Không thể hoàn tất câu hỏi";
  return <section className={`status-card ${status}`}><h2>{message}</h2>{status === "out_of_scope" && <><p>{scopeReason}</p><p>Hệ thống chỉ trả lời từ các bảng trong workspace này.</p>{suggestions && suggestions.length > 0 && <><h3 className="section-label">Bạn có thể hỏi:</h3><ul>{suggestions.map((item) => <li key={item}>{item}</li>)}</ul></>}</>}{sql && <pre>{sql}</pre>}{status === "error" && <p>Thử diễn đạt lại câu hỏi cụ thể hơn</p>}</section>;
}
