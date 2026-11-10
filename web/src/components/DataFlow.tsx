import { useAppDispatch, useAppSelector } from "../store";
import { viewResult, viewSource } from "../store/appSlice";
import { displayValue, formatNumber } from "../format";
import { useEffect, useState } from "react";

import { defaultEncoding } from "../chart/defaultEncoding";
import { thumbnailCache } from "../chart/thumbnailCache";

const statusText = { blocked: "Bị chặn", error: "Lỗi", empty: "Rỗng", out_of_scope: "Ngoài phạm vi", ok: "" };

export function DataFlow({ onSource, onResult }: { onSource: (name: string) => void; onResult: (id: string) => void }) {
  const dispatch = useAppDispatch();
  const { schema, session, view, encodings } = useAppSelector((state) => state.app);
  const encodingFor = (result: import("../api/types").ResultRecord) => encodings[result.id]
    ?? defaultEncoding(result.columns, result.rows ?? [], result.ordered);
  const [, setRevision] = useState(0);
  useEffect(() => thumbnailCache.subscribe(() => setRevision((value) => value + 1)), []);
  return <aside className="data-flow">
    <section>
      <h2>Bảng nguồn</h2>
      <div className="source-list">{schema?.tables.map((table) => <button type="button" key={table.name}
        className={view.kind === "source" && view.table === table.name ? "source active" : "source"}
        onClick={() => { dispatch(viewSource(table.name)); onSource(table.name); }}>
        <span><span aria-hidden>▦</span> {table.name}</span><span>{formatNumber(table.row_count)}</span>
      </button>)}</div>
    </section>
    <section className="result-flow">
      <h2>Kết quả từ câu hỏi</h2>
      {session.results.length === 0 && <p className="muted">Kết quả sẽ xuất hiện ở đây sau khi bạn đặt câu hỏi.</p>}
      {session.results.map((result) => <article className="branch" key={result.id}>
        <p className="from">từ{" "}<code>{result.tables_used.join(" + ") || "—"}</code></p>
        <p className="branch-question">{result.question}</p>
        <button type="button" onClick={() => { dispatch(viewResult(result.id)); onResult(result.id); }}
          className={view.kind === "result" && view.id === result.id ? "result-card active" : `result-card ${result.status}`}>
          <strong>{result.id}</strong>
          <span>{result.row_count} dòng × {result.columns.length} cột</span>
          {result.status !== "ok" && <em>{statusText[result.status]}</em>}
          {result.status === "ok" && encodingFor(result).chartKind === "kpi" && <span className="mini-kpi">{displayValue(result.rows?.[0]?.[result.columns.findIndex((column) => column.name === encodingFor(result).y)], "num").text}</span>}
          {result.status === "ok" && !["kpi", "table"].includes(encodingFor(result).chartKind) && (thumbnailCache.get(result.id) ? <img className="thumbnail" src={thumbnailCache.get(result.id)} alt="" /> : <span className="mini-chart" aria-hidden><i /><i /><i /><i /></span>)}
        </button>
      </article>)}
    </section>
  </aside>;
}
