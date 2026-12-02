import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ExternalLink, MoreHorizontal, Trash2 } from "lucide-react";

import type { PageCard } from "../api/types";
import { buildSpec } from "../chart/buildSpec";
import { initialEncoding } from "../chart/initialEncoding";
import { kpiLabel } from "../chart/kpiLabel";
import { chartTitle, columnTitle } from "../chart/title";
import { displayValue, formatTime } from "../format";
import { Card } from "./Card";
import { ChartView } from "./ChartView";
import { DataTable } from "./ResultParts";

export const clipped = (value: string, limit: number) => value.length > limit ? `${value.slice(0, limit - 1)}…` : value;

/** The resolved result, encoding and chart spec of a card, memoised so the chart is not re-embedded on every render. */
export function useCardModel(card: PageCard) {
  const record = card.result;
  const rows = useMemo(() => record?.rows ?? [], [record?.rows]);
  const encoding = useMemo(() => record ? card.encoding ?? initialEncoding({ ...record, rows }) : undefined, [card.encoding, record, rows]);
  const spec = useMemo(() => record && encoding ? buildSpec(encoding, record.columns, rows) : null, [encoding, record, rows]);
  return { record, rows, encoding, spec };
}

export function Kpi({ card, big = false }: { card: PageCard; big?: boolean }) {
  const record = card.result!;
  const field = card.encoding?.channels.y?.field ?? record.columns.find((column) => column.kind === "num")?.name;
  const index = record.columns.findIndex((column) => column.name === field);
  const encoding = card.encoding ?? initialEncoding({ ...record, rows: record.rows ?? [] });
  const name = kpiLabel(encoding, record.columns, record.rows?.[0]);
  return <div className={big ? "page-kpi big" : "page-kpi"}>{name && <b className="kpi-label">{name}</b>}<strong>{displayValue(record.rows?.[0]?.[index], record.columns[index]?.kind).text}</strong><span>{big ? columnTitle(record.columns[index], field ?? "") : clipped(chartTitle(record.question), 60)}</span></div>;
}

const kindNames = { kpi: "Chỉ số", chart: "Biểu đồ", table: "Bảng", note: "Ghi chú" } as const;

export type NotebookProps = {
  items: PageCard[];
  menu: string;
  editing: string;
  draft: string;
  onDraft: (value: string) => void;
  onMenu: (id: string) => void;
  onEdit: (card: PageCard) => void;
  onFinishNote: (card: PageCard) => void;
  onCancelEdit: () => void;
  onChartReady: () => void;
  onToggleHidden: (id: string) => void;
  onMove: (id: string, direction: -1 | 1) => void;
  onRemove: (id: string) => void;
  onOpen: (card: PageCard) => void;
};

export function PageNotebook(props: NotebookProps) {
  return <div className="page-notebook">
    {props.items.map((card, index) => <NotebookCell key={card.id} {...props} card={card} index={index} />)}
  </div>;
}

function NotebookCell({ card, index, items, menu, editing, draft, onDraft, onMenu, onEdit, onFinishNote, onCancelEdit, onChartReady, onToggleHidden, onMove, onRemove, onOpen }: NotebookProps & { card: PageCard; index: number }) {
  const { record, rows, spec } = useCardModel(card);
  const [sqlOpen, setSqlOpen] = useState(false);
  const menuOpen = menu === card.id;
  const isEditing = editing === card.id;
  const title = card.missing ? "Kết quả đã bị xóa" : card.kind === "note" ? "Ghi chú" : (record ? chartTitle(record.question) : card.result_id) ?? "Kết quả";
  const created = record?.created_at ? formatTime(record.created_at) : "";
  return <article className="page-card" data-card-id={card.id}>
    <div className="notebook-meta">
      <code className="notebook-label">{kindNames[card.kind]}</code>
      <label className="notebook-show"><input type="checkbox" checked={!card.hidden} onChange={() => onToggleHidden(card.id)} />Hiện ở Bố cục</label>
      <div className="page-menu-wrap">
        <button className="icon-button" type="button" aria-label="Tùy chọn thẻ" title="Tùy chọn thẻ" aria-expanded={menuOpen} onClick={() => onMenu(card.id)}><MoreHorizontal size={16} strokeWidth={1.75} /></button>
        {menuOpen && <div className="page-card-menu">
          <button type="button" disabled={index === 0} onClick={() => onMove(card.id, -1)}><ArrowUp size={15} strokeWidth={1.75} />Lên</button>
          <button type="button" disabled={index === items.length - 1} onClick={() => onMove(card.id, 1)}><ArrowDown size={15} strokeWidth={1.75} />Xuống</button>
          {record && card.result_id && <button type="button" onClick={() => onOpen(card)}><ExternalLink size={15} strokeWidth={1.75} />Mở kết quả gốc</button>}
          <button className="danger" type="button" onClick={() => onRemove(card.id)}><Trash2 size={15} strokeWidth={1.75} />Xóa khỏi trang</button>
        </div>}
      </div>
    </div>
    <Card title={<span className="notebook-title" title={title}>{title}</span>}>
      {card.missing ? <div className="missing-card"><p>Kết quả gốc ({card.result_id}) không còn.</p><button type="button" onClick={() => onRemove(card.id)}>Xóa khỏi trang</button></div>
        : card.kind === "note" ? isEditing
          ? <textarea autoFocus aria-label="Nội dung ghi chú" value={draft} onChange={(event) => onDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") onCancelEdit(); }} onBlur={() => onFinishNote(card)} />
          : <p className="page-note" style={{ whiteSpace: "pre-wrap" }} onClick={() => onEdit(card)}>{card.text}</p>
          : card.kind === "kpi" && record ? <Kpi card={card} />
            : card.kind === "chart" && record && spec ? <ChartView id={record.id} spec={spec} onView={onChartReady} />
              : card.kind === "table" && record ? <><DataTable columns={record.columns} rows={rows.slice(0, 10)} computed /><p className="page-row-count">{Math.min(10, record.row_count)} / {record.row_count} dòng</p></> : null}
    </Card>
    {record && <div className="notebook-question">
      <button type="button" className="link-button" aria-expanded={sqlOpen} onClick={() => setSqlOpen((open) => !open)}>{sqlOpen ? "Ẩn SQL" : "Xem SQL"}</button>
      {sqlOpen && <pre className="notebook-sql">{record.sql}</pre>}
    </div>}
    {created && <time className="notebook-time">{created}</time>}
  </article>;
}
