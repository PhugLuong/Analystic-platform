import { useCallback, useMemo, useState } from "react";
import { KindIcon } from "./KindIcon";
import type { View } from "vega";
import { ChartBarBig, ChartColumnBig, ChartLine, ChartPie, ChevronLeft, ChevronRight, Copy, Download, Loader2, Network, NotebookPen, Table as TableIcon, Table2, type LucideIcon } from "lucide-react";

import { buildSpec } from "../chart/buildSpec";
import type { ChartEncoding, ChartKind } from "../chart/defaultEncoding";
import { defaultEncoding } from "../chart/defaultEncoding";
import { downloadCsv } from "../csv";
import { displayValue, formatNumber } from "../format";
import { useAppDispatch, useAppSelector } from "../store";
import { encodingChanged, viewResult } from "../store/appSlice";
import { ChartView } from "./ChartView";
import type { WorkspaceSchema } from "../api/types";
import { NotesEditor } from "./NotesEditor";
import { RelationDiagram } from "./RelationDiagram";
import { TableView } from "./TableView";
import { viewSource } from "../store/appSlice";

const chartLabels: Array<[ChartKind, string, LucideIcon]> = [["barH", "Cột ngang", ChartBarBig], ["barV", "Cột đứng", ChartColumnBig], ["line", "Đường", ChartLine], ["pie", "Tròn", ChartPie], ["table", "Chỉ bảng", TableIcon]];

export function MainPanel({ wid, workspaceSchema, onSchemaReload, onResult }: { wid?: string; workspaceSchema?: WorkspaceSchema; onSchemaReload?: () => Promise<void> | void; onResult?: (id: string) => void }) {
  const dispatch = useAppDispatch();
  const { view, preview, session, encodings, ask, schema } = useAppSelector((state) => state.app);
  if (ask.status === "running") return <main className="main-panel skeleton" aria-label="Đang xử lý"><div /><div /><div /></main>;
  if (view.kind === "source" && wid && workspaceSchema) return <WorkspaceSourceView wid={wid} schema={workspaceSchema} selected={view.table} onSchemaReload={onSchemaReload} />;
  if (view.kind === "source") return <SourceView preview={preview?.name === view.table ? preview : null} description={schema?.tables.find((table) => table.name === view.table)?.description_vi ?? ""} />;
  const record = session.records[view.id];
  const parent = record?.parent_id ? session.records[record.parent_id] : undefined;
  return record ? <ResultView key={record.id} record={record} encoding={encodings[record.id] ?? defaultEncoding(record.columns, record.rows ?? [], record.ordered)}
    parent={parent} onParent={(id) => { dispatch(viewResult(id)); onResult?.(id); }}
    onEncoding={(encoding) => dispatch(encodingChanged({ id: record.id, encoding }))} /> : <main className="main-panel"><p className="loading-page"><Loader2 size={16} strokeWidth={1.75} aria-hidden />Đang tải kết quả…</p></main>;
}

function WorkspaceSourceView({ wid, schema, selected, onSchemaReload }: { wid: string; schema: WorkspaceSchema; selected: string; onSchemaReload?: () => Promise<void> | void }) {
  const dispatch = useAppDispatch();
  const key = `viqa.workspace-tab.${wid}`;
  const [tab, setTabState] = useState<"data" | "relations" | "notes">(() => {
    const saved = sessionStorage.getItem(key); return saved === "relations" || saved === "notes" ? saved : "data";
  });
  const setTab = (value: "data" | "relations" | "notes") => { setTabState(value); sessionStorage.setItem(key, value); };
  const table = schema.tables.find((item) => item.name === selected) ?? schema.tables[0];
  if (!table) return <main className="main-panel"><p>Workspace chưa có bảng.</p></main>;
  const selectedSchema = { ...schema, tables: [table, ...schema.tables.filter((item) => item.name !== table.name)] };
  return <main className="main-panel workspace-main"><header className="panel-title"><div><h1>{table.name}</h1><p>{table.description_vi}</p></div></header>
    <nav className="workspace-tabs"><button className={tab === "data" ? "active" : ""} onClick={() => setTab("data")}><Table2 size={16} strokeWidth={1.75} aria-hidden />Dữ liệu</button><button className={tab === "relations" ? "active" : ""} onClick={() => setTab("relations")}><Network size={16} strokeWidth={1.75} aria-hidden />Quan hệ</button><button className={tab === "notes" ? "active" : ""} onClick={() => setTab("notes")}><NotebookPen size={16} strokeWidth={1.75} aria-hidden />Mô tả & quy tắc</button></nav>
    {tab === "data" && <TableView wid={wid} table={table} />}
    {tab === "relations" && <RelationDiagram schema={schema} onSelect={(name) => { dispatch(viewSource(name)); setTab("data"); }} />}
    {tab === "notes" && <NotesEditor wid={wid} schema={selectedSchema} onSchemaReload={onSchemaReload} />}
  </main>;
}

function SourceView({ preview, description }: { preview: import("../api/types").PreviewResponse | null; description: string }) {
  if (!preview) return <main className="main-panel"><p>Đang tải xem trước…</p></main>;
  return <main className="main-panel"><header className="panel-title"><div><h1>{preview.name}</h1><p>{description}</p><p>{formatNumber(preview.row_count)} dòng · chỉ xem</p></div></header>
    <DataTable columns={preview.columns} rows={preview.rows} computed={false} /></main>;
}

function ResultView({ record, parent, encoding, onEncoding, onParent }: { record: import("../api/types").ResultRecord; parent?: import("../api/types").ResultRecord; encoding: ChartEncoding; onEncoding: (value: ChartEncoding) => void; onParent: (id: string) => void }) {
  const [tab, setTab] = useState<"table" | "sql">("table"); const [page, setPage] = useState(0); const [vegaView, setVegaView] = useState<View | null>(null);
  const rows = useMemo(() => record.rows ?? [], [record.rows]); const spec = useMemo(() => buildSpec(encoding, record.columns, rows), [encoding, record.columns, rows]);
  const title = record.question.length > 80 ? `${record.question.slice(0, 79)}…` : record.question;
  const selectKind = (chartKind: ChartKind) => {
    const base = defaultEncoding(record.columns, rows, record.ordered); const nums = record.columns.find((column) => column.kind === "num")?.name; const labels = record.columns.find((column) => column.kind !== "num")?.name;
    if (chartKind === "barH") onEncoding({ ...encoding, chartKind, x: nums, y: labels, ordered: record.ordered });
    else if (chartKind === "barV" || chartKind === "line") onEncoding({ ...encoding, chartKind, x: labels, y: nums, ordered: record.ordered });
    else if (chartKind === "pie") onEncoding({ chartKind, x: labels, y: nums, color: labels, ordered: record.ordered });
    else onEncoding({ ...base, ...encoding, chartKind });
  };
  const onView = useCallback((value: View) => setVegaView(value), []);
  const png = async () => { if (!vegaView) return; const url = await vegaView.toImageURL("png", 2); const link = document.createElement("a"); link.href = url; link.download = `${record.id}.png`; link.click(); };
  if (record.status !== "ok") return <main className="main-panel"><header className="panel-title"><div><h1>{title}</h1>{record.parent_id && <p className="parent-context">Hỏi tiếp từ <button type="button" onClick={() => onParent(record.parent_id!)}>{record.parent_id}</button>: {parent?.question ?? "kết quả trước"}</p>}</div></header><StatusCard status={record.status} error={record.error} sql={record.sql} scopeReason={record.plan?.scope_reason} /></main>;
  return <main className="main-panel">
    <header className="panel-title"><div><h1>{title}</h1><p>{record.id} · {record.row_count} dòng × {record.columns.length} cột</p>{record.parent_id && <p className="parent-context">Hỏi tiếp từ <button type="button" onClick={() => onParent(record.parent_id!)}>{record.parent_id}</button>: {parent?.question ?? "kết quả trước"}</p>}</div><div className="exports">{spec && <button type="button" onClick={() => void png()}><Download size={14} strokeWidth={1.75} aria-hidden />Tải PNG</button>}<button type="button" onClick={() => downloadCsv(record.id, record.columns.map((column) => column.name), rows)}><Download size={14} strokeWidth={1.75} aria-hidden />Tải CSV</button></div></header>
    {record.warnings.map((warning) => <p className="notice warning" key={warning}>{warning}</p>)}
    <section className="encoding"><div className="chart-types">{chartLabels.map(([kind, label, Icon]) => <button type="button" className={encoding.chartKind === kind ? "active icon-button" : "icon-button"} aria-label={label} title={label} onClick={() => selectKind(kind)} key={kind}><Icon size={16} strokeWidth={1.75} /></button>)}</div>
      <div className="channels">{(["x", "y", "color"] as const).map((channel) => <label key={channel}>{channel === "color" ? "màu" : channel}<select value={encoding[channel] ?? ""} onChange={(event) => onEncoding({ ...encoding, [channel]: event.target.value || undefined })}><option value="">{channel === "color" ? "Không" : "Chọn trường"}</option>{record.columns.map((column) => <option value={column.name} key={column.name}><KindIcon kind={column.kind} /> {column.name}</option>)}</select></label>)}</div>
      {encoding.chartKind === "pie" && rows.length > 8 && <p className="chart-warning">Biểu đồ tròn khó đọc với hơn 8 phần</p>}
    </section>
    {encoding.chartKind === "kpi" ? <div className="kpi">{displayValue(rows[0]?.[record.columns.findIndex((column) => column.name === encoding.y)]).text}</div> : spec ? <ChartView id={record.id} spec={spec} onView={onView} /> : null}
    <section className="data-box"><header><strong>{record.id}</strong><span> · {record.row_count} dòng × {record.columns.length} cột</span><nav><button className={tab === "table" ? "active" : ""} onClick={() => setTab("table")}>Bảng</button><button className={tab === "sql" ? "active" : ""} onClick={() => setTab("sql")}>SQL</button></nav></header>
      {tab === "table" ? <><DataTable columns={record.columns} rows={rows.slice(page * 100, page * 100 + 100)} computed startIndex={page * 100} />{rows.length > 100 && <div className="pagination"><button disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft size={14} strokeWidth={1.75} aria-hidden />Trước</button><span>Trang {page + 1}</span><button disabled={(page + 1) * 100 >= rows.length} onClick={() => setPage(page + 1)}>Sau<ChevronRight size={14} strokeWidth={1.75} aria-hidden /></button></div>}{record.truncated && <p className="muted">Chỉ hiện 1.000 dòng đầu</p>}<p className="legend">cột tính toán · # số · Aa chữ · ◷ thời gian · chỉ xem</p></> : <SqlView record={record} />}
    </section>
  </main>;
}

function DataTable({ columns, rows, computed, startIndex = 0 }: { columns: import("../api/types").Column[]; rows: unknown[][]; computed: boolean; startIndex?: number }) {
  return <div className="table-wrap"><table><thead><tr><th>#</th>{columns.map((column) => <th key={column.name} className={computed && column.computed ? "computed" : column.kind === "num" ? "numeric" : ""}><span><KindIcon kind={column.kind} /></span> {column.name}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}><td>{startIndex + index + 1}</td>{columns.map((column, columnIndex) => { const value = displayValue(row[columnIndex], column.kind); return <td key={column.name} title={value.title} className={computed && column.computed ? "computed numeric" : column.kind === "num" ? "numeric" : ""}>{value.text}</td>; })}</tr>)}</tbody></table></div>;
}

function SqlView({ record }: { record: import("../api/types").ResultRecord }) {
  const attempts = record.attempts.length ? record.attempts : [{ sql: record.sql ?? "", stage: "initial" as const, error: record.error, safety_rejected: false }];
  return <div className="sql-view"><button className="icon-button" type="button" aria-label="Sao chép" title="Sao chép" onClick={() => void navigator.clipboard?.writeText(record.sql ?? "")}><Copy size={14} strokeWidth={1.75} /></button>{attempts.map((attempt, index) => <div key={index}><h4>Lần thử {index + 1} · {attempt.stage}</h4><pre>{attempt.sql}</pre>{attempt.error && <p className="sql-error">{attempt.error}</p>}</div>)}</div>;
}

function StatusCard({ status, error, sql, scopeReason }: { status: import("../api/types").ResultStatus; error: string | null; sql: string | null; scopeReason?: string }) {
  const message = status === "blocked" ? "Câu lệnh bị chặn: chỉ cho phép truy vấn đọc dữ liệu" : status === "empty" ? "Truy vấn chạy được nhưng không có dòng nào" : status === "out_of_scope" ? "Câu hỏi nằm ngoài phạm vi dữ liệu" : error || "Không thể hoàn tất câu hỏi";
  return <section className={`status-card ${status}`}><h2>{message}</h2>{status === "out_of_scope" && <><p>{scopeReason}</p><p>Hệ thống chỉ trả lời từ dữ liệu bán hàng Olist (đơn, khách, sản phẩm, người bán, thanh toán, đánh giá)</p></>}{sql && <pre>{sql}</pre>}{status === "error" && <p>Thử diễn đạt lại câu hỏi cụ thể hơn</p>}</section>;
}
