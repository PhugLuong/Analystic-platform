import { useCallback, useEffect, useMemo, useState, type KeyboardEvent } from "react";
import {
  ArrowDown, ArrowUp, Columns2, FileText, Loader2, MoreHorizontal, RectangleHorizontal,
  StickyNote, Trash2, X,
} from "lucide-react";

import { ApiError, api } from "../api/client";
import type { PageCard, PageView, ReportRequestBody } from "../api/types";
import { buildSpec } from "../chart/buildSpec";
import { initialEncoding } from "../chart/initialEncoding";
import { displayValue } from "../format";
import { move, noteCard, remove, resize, toInput } from "../page/pageOps";
import { useAppDispatch, useAppSelector } from "../store";
import { pageLoaded, viewResult } from "../store/appSlice";
import { Card } from "./Card";
import { ChartView } from "./ChartView";
import { DataTable } from "./ResultParts";

type Props = {
  wid: string;
  presenting: boolean;
  onExitPresenting: () => void;
  loadError: string;
  onRetry: () => void;
  onReport: (body: ReportRequestBody) => Promise<void> | void;
};

const clipped = (value: string, limit: number) => value.length > limit ? `${value.slice(0, limit - 1)}…` : value;

export function PageScreen({ wid, presenting, onExitPresenting, loadError, onRetry, onReport }: Props) {
  const dispatch = useAppDispatch();
  const { page, session } = useAppSelector((state) => state.app);
  const [error, setError] = useState("");
  const [menu, setMenu] = useState("");
  const [editing, setEditing] = useState<"title" | "subtitle" | string>("");
  const [draft, setDraft] = useState("");
  const [reportOpen, setReportOpen] = useState(false);
  const [reportFocus, setReportFocus] = useState("");
  const [reportExtra, setReportExtra] = useState(0);
  const [reportCards, setReportCards] = useState<Set<string>>(new Set());
  const chartReady = useCallback(() => undefined, []);
  const shownPage = page ?? (loadError ? { title: "Page View", subtitle: "", items: [], updated_at: null } : null);

  useEffect(() => {
    const close = (event: MouseEvent) => {
      if (menu && !(event.target as Element).closest?.(".page-menu-wrap")) setMenu("");
    };
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (reportOpen) setReportOpen(false);
      else if (editing) setEditing("");
      else if (menu) setMenu("");
      else if (presenting) onExitPresenting();
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", escape); };
  }, [editing, menu, onExitPresenting, presenting, reportOpen]);

  const persist = async (next: PageView) => {
    if (!page) return;
    const prior = page;
    setError("");
    dispatch(pageLoaded(next));
    try { dispatch(pageLoaded(await api.savePage(wid, toInput(next)))); }
    catch (reason) {
      dispatch(pageLoaded(prior));
      setError(reason instanceof ApiError ? reason.detail : reason instanceof Error ? reason.message : "Không thể lưu Page View");
    }
  };

  if (!shownPage) return <main className="page-screen loading-page"><Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden />Đang tải Page View…</main>;

  const eligibleCards = shownPage.items.filter((card) => card.kind !== "note" && !card.missing && card.result?.status === "ok" && card.result.question_type !== "report" && card.session_id && card.result_id);
  const openReport = () => {
    setReportCards(new Set(eligibleCards.map((card) => card.id)));
    setReportFocus(""); setReportExtra(0); setReportOpen(true);
  };
  const submitReport = async () => {
    if (!reportCards.size || reportCards.size > 12) return;
    await onReport({
      cards: eligibleCards.filter((card) => reportCards.has(card.id)).map((card) => ({ session_id: card.session_id!, result_id: card.result_id! })),
      extra: reportExtra, focus: reportFocus.trim(),
    });
    setReportOpen(false);
  };

  const begin = (target: "title" | "subtitle" | string, value: string) => { setEditing(target); setDraft(value); setMenu(""); };
  const finishHeading = (target: "title" | "subtitle") => {
    if (target === "title" && !draft.trim()) { setEditing(""); return; }
    const value = target === "title" ? draft.trim() : draft;
    setEditing("");
    if (value !== shownPage[target]) void persist({ ...shownPage, [target]: value });
  };
  const finishNote = (card: PageCard) => {
    setEditing("");
    if (draft !== card.text) void persist({ ...shownPage, items: shownPage.items.map((item) => item.id === card.id ? { ...item, text: draft } : item) });
  };
  const headingKey = (event: KeyboardEvent<HTMLInputElement>, target: "title") => {
    if (event.key === "Enter") { event.preventDefault(); finishHeading(target); }
    if (event.key === "Escape") setEditing("");
  };
  const addNote = () => {
    const input = noteCard("Ghi chú mới");
    const card = { ...input, missing: false, result: null };
    begin(card.id, card.text ?? "");
    void persist({ ...shownPage, items: [...shownPage.items, card] });
  };

  return <main className={presenting ? "page-screen presenting" : "page-screen"}>
    {presenting && <button className="exit-presentation" type="button" onClick={onExitPresenting}><X size={16} strokeWidth={1.75} aria-hidden />Thoát trình chiếu</button>}
    {(loadError || error) && <div className="notice error page-error">{error || loadError}{loadError && <button type="button" onClick={onRetry}>Thử lại</button>}</div>}
    <div className="page-grid">
      <section className="page-title-card">
        <div className="page-title-row">{editing === "title" ? <input autoFocus aria-label="Tiêu đề Page View" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => headingKey(event, "title")} onBlur={() => finishHeading("title")} />
          : <h1 onClick={() => begin("title", shownPage.title)}>{shownPage.title}</h1>}
          {!presenting && eligibleCards.length > 0 && <button type="button" onClick={openReport}><FileText size={16} strokeWidth={1.75} aria-hidden />Viết báo cáo</button>}</div>
        {editing === "subtitle" ? <textarea autoFocus aria-label="Mô tả Page View" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") setEditing(""); }} onBlur={() => finishHeading("subtitle")} />
          : <p onClick={() => begin("subtitle", shownPage.subtitle)}>{shownPage.subtitle || "Thêm mô tả"}</p>}
      </section>
      {shownPage.items.map((card, index) => <PageCardView key={card.id} card={card} index={index} count={shownPage.items.length}
        sessionName={session.sessions.find((item) => item.id === card.session_id)?.title} presenting={presenting}
        menuOpen={menu === card.id} onMenu={() => setMenu((value) => value === card.id ? "" : card.id)}
        editing={editing === card.id} draft={draft} onDraft={setDraft} onEdit={() => begin(card.id, card.text ?? "")}
        onFinishNote={() => finishNote(card)} onCancelEdit={() => setEditing("")} onChartReady={chartReady}
        onMove={(direction) => { setMenu(""); void persist({ ...shownPage, items: move(shownPage.items, card.id, direction) }); }}
        onResize={() => { setMenu(""); void persist({ ...shownPage, items: resize(shownPage.items, card.id, card.width === 3 ? 6 : 3) }); }}
        onRemove={() => { setMenu(""); void persist({ ...shownPage, items: remove(shownPage.items, card.id) }); }}
        onOpen={() => { if (card.session_id && card.result_id) { dispatch(viewResult(card.result_id)); window.location.hash = `#/w/${encodeURIComponent(wid)}/s/${encodeURIComponent(card.session_id)}`; } }} />)}
      {!shownPage.items.length && <div className="page-empty"><p>Chưa có biểu đồ nào. Thêm biểu đồ từ tab Phân tích bằng nút ⊕.</p></div>}
      {!presenting && <button className="add-note" type="button" onClick={addNote}><StickyNote size={16} strokeWidth={1.75} aria-hidden />Thêm ghi chú</button>}
    </div>
    {reportOpen && <div className="dialog-backdrop"><section className="report-dialog" role="dialog" aria-modal="true" aria-label="Viết báo cáo">
      <div className="dialog-head"><h2>Viết báo cáo</h2><button type="button" className="icon-button" aria-label="Đóng" title="Đóng" onClick={() => setReportOpen(false)}><X size={16} strokeWidth={1.75} /></button></div>
      <label>Trọng tâm báo cáo (tùy chọn)<textarea maxLength={500} value={reportFocus} onChange={(event) => setReportFocus(event.target.value)} /></label>
      <fieldset><legend>Chọn kết quả</legend>{eligibleCards.map((card) => <label key={card.id} className="report-card-choice"><input type="checkbox" checked={reportCards.has(card.id)} onChange={() => setReportCards((current) => { const next = new Set(current); if (next.has(card.id)) next.delete(card.id); else next.add(card.id); return next; })} />{card.result?.question ?? card.result_id}</label>)}</fieldset>
      {reportCards.size > 12 && <p className="field-error">Chọn tối đa 12 kết quả</p>}
      <label>Cho trợ lý phân tích thêm<select value={reportExtra} onChange={(event) => setReportExtra(Number(event.target.value))}>{[0, 1, 2, 3].map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
      <div className="dialog-actions"><button type="button" onClick={() => setReportOpen(false)}>Đóng</button><button type="button" className="primary-button" disabled={!reportCards.size || reportCards.size > 12} onClick={() => void submitReport()}><FileText size={15} strokeWidth={1.75} aria-hidden />Viết báo cáo</button></div>
    </section></div>}
  </main>;
}

function PageCardView({ card, index, count, sessionName, presenting, menuOpen, editing, draft, onDraft, onEdit, onFinishNote, onCancelEdit, onChartReady, onMenu, onMove, onResize, onRemove, onOpen }: {
  card: PageCard; index: number; count: number; sessionName?: string; presenting: boolean; menuOpen: boolean;
  editing: boolean; draft: string; onDraft: (value: string) => void; onEdit: () => void; onFinishNote: () => void; onCancelEdit: () => void;
  onChartReady: () => void; onMenu: () => void; onMove: (direction: -1 | 1) => void; onResize: () => void; onRemove: () => void; onOpen: () => void;
}) {
  const record = card.result;
  const rows = useMemo(() => record?.rows ?? [], [record?.rows]);
  const encoding = record ? card.encoding ?? initialEncoding({ ...record, rows }) : undefined;
  const spec = record && encoding ? buildSpec(encoding, record.columns, rows) : null;
  const title = card.missing ? "Kết quả đã bị xóa" : card.kind === "note" ? "Ghi chú" : card.kind === "kpi"
    ? encoding?.channels.y?.field ?? record?.columns.find((column) => column.kind === "num")?.name ?? "Chỉ số"
    : clipped(record?.question ?? card.result_id ?? "Kết quả", 80);
  const subtitle = record && card.result_id ? <button className="page-card-link" type="button" onClick={onOpen}>{card.result_id} · {sessionName ?? card.session_id}</button> : undefined;
  const actions = !presenting && <div className="page-menu-wrap">
    <button className="icon-button" type="button" aria-label="Tùy chọn thẻ" title="Tùy chọn thẻ" aria-expanded={menuOpen} onClick={onMenu}><MoreHorizontal size={16} strokeWidth={1.75} /></button>
    {menuOpen && <div className="page-card-menu">
      <button type="button" disabled={index === 0} onClick={() => onMove(-1)}><ArrowUp size={15} strokeWidth={1.75} />Lên</button>
      <button type="button" disabled={index === count - 1} onClick={() => onMove(1)}><ArrowDown size={15} strokeWidth={1.75} />Xuống</button>
      {(card.kind === "chart" || card.kind === "table") && <button type="button" onClick={onResize}>{card.width === 3 ? <RectangleHorizontal size={15} strokeWidth={1.75} /> : <Columns2 size={15} strokeWidth={1.75} />}{card.width === 3 ? "Rộng hết" : "Rộng một nửa"}</button>}
      <button className="danger" type="button" onClick={onRemove}><Trash2 size={15} strokeWidth={1.75} />Gỡ khỏi trang</button>
    </div>}
  </div>;
  return <div className="page-card" data-card-id={card.id} style={{ gridColumn: `span ${card.width}` }}>
    <Card title={title} subtitle={subtitle} actions={actions}>
      {card.missing ? <div className="missing-card"><p>Kết quả gốc ({card.result_id}) không còn.</p><button type="button" onClick={onRemove}>Gỡ khỏi trang</button></div>
        : card.kind === "note" ? editing ? <textarea autoFocus aria-label="Nội dung ghi chú" value={draft} onChange={(event) => onDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") onCancelEdit(); }} onBlur={onFinishNote} /> : <p className="page-note" style={{ whiteSpace: "pre-wrap" }} onClick={onEdit}>{card.text}</p>
          : card.kind === "kpi" && record ? <Kpi card={card} />
            : card.kind === "chart" && record && spec ? <ChartView id={record.id} spec={spec} onView={onChartReady} />
              : card.kind === "table" && record ? <><DataTable columns={record.columns} rows={rows.slice(0, 10)} computed /><p className="page-row-count">{Math.min(10, record.row_count)} / {record.row_count} dòng</p></> : null}
    </Card>
  </div>;
}

function Kpi({ card }: { card: PageCard }) {
  const record = card.result!;
  const field = card.encoding?.channels.y?.field ?? record.columns.find((column) => column.kind === "num")?.name;
  const index = record.columns.findIndex((column) => column.name === field);
  return <div className="page-kpi"><strong>{displayValue(record.rows?.[0]?.[index], record.columns[index]?.kind).text}</strong><span>{clipped(record.question, 60)}</span></div>;
}
