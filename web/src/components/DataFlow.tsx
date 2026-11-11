import { useAppDispatch, useAppSelector } from "../store";
import { viewResult, viewSource } from "../store/appSlice";
import { displayValue, formatNumber } from "../format";
import { useEffect, useState } from "react";

import { defaultEncoding } from "../chart/defaultEncoding";
import { thumbnailCache } from "../chart/thumbnailCache";
import { Plus, Table2, Trash2 } from "lucide-react";
import { SessionMenu } from "./SessionMenu";

const statusText = { blocked: "Bị chặn", error: "Lỗi", empty: "Rỗng", out_of_scope: "Ngoài phạm vi", ok: "" };

function treeRows(results: import("../api/types").ResultRecord[]) {
  const ids = new Set(results.map((result) => result.id));
  const children = new Map<string, import("../api/types").ResultRecord[]>();
  for (const result of results) {
    if (!result.parent_id || !ids.has(result.parent_id)) continue;
    children.set(result.parent_id, [...(children.get(result.parent_id) ?? []), result]);
  }
  const rows: Array<{ result: import("../api/types").ResultRecord; depth: number }> = [];
  const visit = (result: import("../api/types").ResultRecord, depth: number) => {
    rows.push({ result, depth });
    for (const child of children.get(result.id) ?? []) visit(child, depth + 1);
  };
  for (const result of results) if (!result.parent_id || !ids.has(result.parent_id)) visit(result, 0);
  return rows;
}

export function DataFlow({ wid, onSchemaReload, onSource, onResult }: { wid?: string; onSchemaReload?: () => void; onSource: (name: string) => void; onResult: (id: string) => void }) {
  const dispatch = useAppDispatch();
  const { schema, session, view, encodings, workspace } = useAppSelector((state) => state.app);
  const [dataError, setDataError] = useState("");
  const encodingFor = (result: import("../api/types").ResultRecord) => encodings[result.id]
    ?? defaultEncoding(result.columns, result.rows ?? [], result.ordered);
  const [, setRevision] = useState(0);
  useEffect(() => thumbnailCache.subscribe(() => setRevision((value) => value + 1)), []);
  return <aside className="data-flow">
    {wid && session.sid && <SessionMenu key={session.sid} wid={wid} sid={session.sid} sessions={session.sessions} />}
    <section>
      <h2>Bảng dữ liệu</h2>
      <div className="source-list">{schema?.tables.map((table) => <button type="button" key={table.name}
        className={view.kind === "source" && view.table === table.name ? "source active" : "source"}
        onClick={() => { dispatch(viewSource(table.name)); onSource(table.name); }}>
        <span><Table2 size={14} strokeWidth={1.75} aria-hidden />{table.name}</span><span>{formatNumber(table.row_count)} · {table.columns.length} cột</span>
      </button>)}</div>
      {wid && workspace?.origin === "upload" && <><a className="add-table" href={`#/w/${encodeURIComponent(wid)}/add`}><Plus size={14} strokeWidth={1.75} aria-hidden />Thêm bảng</a>{schema?.tables.map((table) => { const label = `Xóa bảng ${table.name}`; return <button className="delete-table icon-button" aria-label={label} title={label} key={`delete-${table.name}`} onClick={() => { if (window.confirm(`Xóa bảng “${table.name}”?`)) void fetch(`/api/workspaces/${encodeURIComponent(wid)}/tables/${encodeURIComponent(table.name)}`, { method: "DELETE" }).then(async (response) => { if (!response.ok) throw new Error((await response.json() as { detail?: string }).detail ?? "Không thể xóa bảng"); setDataError(""); onSchemaReload?.(); }).catch((error: unknown) => setDataError(error instanceof Error ? error.message : "Không thể xóa bảng")); }}><Trash2 size={14} strokeWidth={1.75} /></button>; })}</>}
      {dataError && <p className="field-error">{dataError}</p>}
    </section>
    <section className="result-flow">
      <h2>Kết quả từ câu hỏi</h2>
      {session.results.length === 0 && <p className="muted">Kết quả sẽ xuất hiện ở đây sau khi bạn đặt câu hỏi.</p>}
      {treeRows(session.results).map(({ result, depth }) => <article className={`branch branch-depth-${Math.min(depth, 3)}`} key={result.id}>
        {result.parent_id ? <p className="from">từ {result.parent_id}</p> : <p className="from">từ{" "}<code>{result.tables_used.join(" + ") || "—"}</code></p>}
        <p className="branch-question">{result.question}</p>
        <button type="button" onClick={() => { dispatch(viewResult(result.id)); onResult(result.id); }}
          className={view.kind === "result" && view.id === result.id ? "result-card active" : `result-card ${result.status}`}>
          <strong>{result.id}</strong>
          {!(["out_of_scope", "blocked", "error"] as const).includes(result.status as "out_of_scope" | "blocked" | "error") && <span>{result.row_count} dòng × {result.columns.length} cột</span>}
          {result.status !== "ok" && <em>{statusText[result.status]}</em>}
          {result.status === "ok" && encodingFor(result).chartKind === "kpi" && <span className="mini-kpi">{displayValue(result.rows?.[0]?.[result.columns.findIndex((column) => column.name === encodingFor(result).channels.y?.field)], "num").text}</span>}
          {result.status === "ok" && !["kpi", "table"].includes(encodingFor(result).chartKind) && (thumbnailCache.get(result.id) ? <img className="thumbnail" src={thumbnailCache.get(result.id)} alt="" /> : <span className="mini-chart" aria-hidden><i /><i /><i /><i /></span>)}
        </button>
      </article>)}
    </section>
  </aside>;
}
