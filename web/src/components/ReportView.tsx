import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { View } from "vega";
import { ArrowDown, ArrowUp, FileDown, Pencil, Printer, RotateCcw, Trash2, X } from "lucide-react";

import { ApiError, api } from "../api/client";
import { isMarkdownReport, type LegacyReport as Report, type ReportSaveBody, type ReportSection, type ResultRecord } from "../api/types";
import { buildSpec } from "../chart/buildSpec";
import { initialEncoding } from "../chart/initialEncoding";
import { reportHtml } from "../report/reportHtml";
import { useAppDispatch } from "../store";
import { resultLoaded, viewResult } from "../store/appSlice";
import { ChartView } from "./ChartView";
import { DataTable } from "./ResultParts";

type LoadedResult = { status: "loading" | "done" | "error"; record?: ResultRecord };
type DraftSection = Pick<ReportSection, "heading" | "text" | "session_id" | "result_id">;
type Draft = Omit<ReportSaveBody, "summary" | "checks" | "recommendations" | "limitations"> & {
  summary: string; checks: string; recommendations: string; limitations: string; sections: DraftSection[];
};

const sourceLabels = { llm: "Đã kiểm số liệu", facts: "Dữ kiện tự động", user: "Người dùng sửa" } as const;
const lines = (value: string) => value.split("\n").map((item) => item.trim()).filter(Boolean);
const draftOf = (report: Report): Draft => ({
  title: report.title, context: report.context, summary: report.summary.join("\n"),
  sections: report.sections.map(({ heading, text, session_id, result_id }) => ({ heading, text, session_id, result_id })),
  checks: report.checks.join("\n"), recommendations: report.recommendations.join("\n"), limitations: report.limitations.join("\n"),
});

export function ReportView({ record, sid }: { record: ResultRecord; sid: string }) {
  const dispatch = useAppDispatch();
  const report = isMarkdownReport(record.report) ? null : record.report;
  const [loaded, setLoaded] = useState<Record<string, LoadedResult>>(() => Object.fromEntries((report?.sections ?? []).map((section) => [`${section.session_id}/${section.result_id}`, { status: "loading" as const }])));
  // Keys whose result already arrived. Never mark a key before its response is applied: React.StrictMode
  // runs the effect, cleans it up and runs it again, so an in-flight marker would swallow the second run.
  const settled = useRef(new Set<string>());
  const chartViews = useRef(new Map<string, View>());
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(() => report ? draftOf(report) : null);
  const [saveError, setSaveError] = useState("");
  const [titleError, setTitleError] = useState("");
  const [sectionErrors, setSectionErrors] = useState<string[]>([]);

  const retryResult = useCallback((sessionId: string, resultId: string) => {
    const key = `${sessionId}/${resultId}`;
    settled.current.delete(key); setLoaded((current) => ({ ...current, [key]: { status: "loading" } }));
    void api.result(sessionId, resultId).then(
      (value) => { settled.current.add(key); setLoaded((current) => ({ ...current, [key]: { status: "done", record: value } })); },
      () => setLoaded((current) => ({ ...current, [key]: { status: "error" } })),
    );
  }, []);
  useEffect(() => {
    let active = true;
    for (const section of report?.sections ?? []) {
      const key = `${section.session_id}/${section.result_id}`;
      if (settled.current.has(key)) continue;
      void api.result(section.session_id, section.result_id).then(
        (value) => { if (active) { settled.current.add(key); setLoaded((current) => ({ ...current, [key]: { status: "done", record: value } })); } },
        () => { if (active) setLoaded((current) => ({ ...current, [key]: { status: "error" } })); },
      );
    }
    return () => { active = false; };
  }, [report?.sections]);

  if (!report || !draft) return <div className="notice error">Không có nội dung báo cáo.</div>;

  const beginEdit = () => { setDraft(draftOf(report)); setSaveError(""); setTitleError(""); setSectionErrors([]); setEditing(true); };
  const cancelEdit = () => { setDraft(draftOf(report)); setEditing(false); setSaveError(""); setTitleError(""); setSectionErrors([]); };
  const updateSection = (index: number, field: "heading" | "text", value: string) => setDraft((current) => current ? ({ ...current, sections: current.sections.map((section, item) => item === index ? { ...section, [field]: value } : section) }) : current);
  const moveSection = (index: number, offset: -1 | 1) => setDraft((current) => {
    if (!current) return current; const sections = [...current.sections]; const target = index + offset;
    if (target < 0 || target >= sections.length) return current;
    [sections[index], sections[target]] = [sections[target], sections[index]]; return { ...current, sections };
  });
  const removeSection = (index: number) => setDraft((current) => current ? ({ ...current, sections: current.sections.filter((_, item) => item !== index) }) : current);
  const save = async () => {
    const nextTitleError = draft.title.trim() ? "" : "Tiêu đề báo cáo không được để trống";
    const nextSectionErrors = draft.sections.map((section) => section.heading.trim() ? "" : "Tiêu đề mục không được để trống");
    setTitleError(nextTitleError); setSectionErrors(nextSectionErrors);
    const listValues = [draft.summary, draft.checks, draft.recommendations, draft.limitations].flatMap(lines);
    if (nextTitleError || nextSectionErrors.some(Boolean)) return;
    if (listValues.some((value) => value.length > 500)) { setSaveError("Mỗi dòng danh sách tối đa 500 ký tự"); return; }
    const body: ReportSaveBody = {
      title: draft.title.trim(), context: draft.context, summary: lines(draft.summary), sections: draft.sections.map((section) => ({ ...section, heading: section.heading.trim() })),
      checks: lines(draft.checks), recommendations: lines(draft.recommendations), limitations: lines(draft.limitations),
    };
    setSaveError("");
    try { const updated = await api.saveReport(sid, record.id, body); dispatch(resultLoaded(updated)); setEditing(false); }
    catch (reason) { setSaveError(reason instanceof ApiError ? reason.detail : reason instanceof Error ? reason.message : "Không thể lưu báo cáo"); }
  };
  const download = async () => {
    const charts: Record<string, string> = {};
    await Promise.all([...chartViews.current.entries()].map(async ([key, view]) => { charts[key] = await view.toSVG(); }));
    const tables: Record<string, { columns: string[]; rows: string[][] }> = {};
    for (const [key, value] of Object.entries(loaded)) if (value.record) tables[key] = { columns: value.record.columns.map((column) => column.name), rows: (value.record.rows ?? []).slice(0, 10).map((row) => row.map((cell) => String(cell ?? ""))) };
    const url = URL.createObjectURL(new Blob([reportHtml(report, charts, tables)], { type: "text/html;charset=utf-8" }));
    const link = document.createElement("a"); link.href = url; link.download = `bao-cao-${record.id}.html`; link.click(); URL.revokeObjectURL(url);
  };
  const shownSections = editing ? draft.sections : report.sections;
  return <article className="report-view" id={`report-${record.id}`}>
    <div className="report-toolbar">
      {editing ? <><button type="button" className="primary-button" aria-label="Lưu" title="Lưu" onClick={() => void save()}>Lưu</button><button type="button" aria-label="Hủy" title="Hủy" onClick={cancelEdit}><X size={15} strokeWidth={1.75} aria-hidden />Hủy</button></>
        : <><button type="button" className="icon-button" aria-label="Sửa" title="Sửa" onClick={beginEdit}><Pencil size={16} strokeWidth={1.75} /></button><button type="button" className="icon-button" aria-label="Tải HTML" title="Tải HTML" onClick={() => void download()}><FileDown size={16} strokeWidth={1.75} /></button><button type="button" className="icon-button" aria-label="In / PDF" title="In / PDF" onClick={() => window.print()}><Printer size={16} strokeWidth={1.75} /></button></>}
    </div>
    {saveError && <div className="notice error" role="alert">{saveError}</div>}
    <header className="report-header">
      {editing ? <><input aria-label="Tiêu đề báo cáo" maxLength={200} value={draft.title} onChange={(event) => { setDraft({ ...draft, title: event.target.value }); if (event.target.value.trim()) setTitleError(""); }} />{titleError && <span className="field-error">{titleError}</span>}</> : <h1>{report.title}</h1>}
      <p className="report-meta">{shownSections.length} mục{report.edited && <span>Đã sửa</span>}</p>
    </header>
    {editing ? <textarea aria-label="Bối cảnh" value={draft.context} onChange={(event) => setDraft({ ...draft, context: event.target.value })} /> : (report.context ?? "").trim() ? <p className="report-context">{report.context}</p> : null}
    <ReportList title="Tóm tắt" value={editing ? draft.summary : report.summary} editing={editing} onChange={(value) => setDraft({ ...draft, summary: value })} />
    <div className="report-sections">{shownSections.map((section, index) => {
      const original = report.sections.find((item) => item.session_id === section.session_id && item.result_id === section.result_id);
      const key = `${section.session_id}/${section.result_id}`;
      return <section className="report-section" key={key}>
        {editing ? <div className="report-section-editor"><input aria-label={`Tiêu đề mục ${index + 1}`} maxLength={300} value={section.heading} onChange={(event) => { updateSection(index, "heading", event.target.value); if (event.target.value.trim()) setSectionErrors((current) => current.map((value, item) => item === index ? "" : value)); }} />{sectionErrors[index] && <span className="field-error">{sectionErrors[index]}</span>}<textarea aria-label={`Nội dung mục ${index + 1}`} maxLength={3000} value={section.text} onChange={(event) => updateSection(index, "text", event.target.value)} /><div className="report-section-actions"><button type="button" className="icon-button" aria-label="Lên" title="Lên" disabled={index === 0} onClick={() => moveSection(index, -1)}><ArrowUp size={15} strokeWidth={1.75} /></button><button type="button" className="icon-button" aria-label="Xuống" title="Xuống" disabled={index === shownSections.length - 1} onClick={() => moveSection(index, 1)}><ArrowDown size={15} strokeWidth={1.75} /></button><button type="button" className="icon-button danger" aria-label="Xóa mục" title="Xóa" onClick={() => removeSection(index)}><Trash2 size={15} strokeWidth={1.75} /></button></div></div>
          : <><h2>{section.heading}</h2><p>{section.text}</p></>}
        {original && <span className={`report-source source-${original.source}`}>{sourceLabels[original.source]}</span>}
        <SectionVisual state={loaded[key]} id={section.result_id} resultKey={key} onView={(view) => chartViews.current.set(key, view)} onRetry={() => retryResult(section.session_id, section.result_id)} />
        {section.session_id === sid && <button type="button" className="report-result-link" onClick={() => dispatch(viewResult(section.result_id))}>Xem phân tích {section.result_id}</button>}
      </section>;
    })}</div>
    <ReportList title="Điều cần kiểm chứng" value={editing ? draft.checks : report.checks} editing={editing} onChange={(value) => setDraft({ ...draft, checks: value })} />
    <ReportList title="Khuyến nghị" value={editing ? draft.recommendations : report.recommendations} editing={editing} onChange={(value) => setDraft({ ...draft, recommendations: value })} />
    <ReportList title="Giới hạn" value={editing ? draft.limitations : report.limitations} editing={editing} onChange={(value) => setDraft({ ...draft, limitations: value })} />
  </article>;
}

function ReportList({ title, value, editing, onChange }: { title: string; value: string | string[]; editing: boolean; onChange: (value: string) => void }) {
  const values = Array.isArray(value) ? value : lines(value);
  if (!editing && values.length === 0) return null;
  return <section className="report-list"><h2>{title}</h2>{editing ? <textarea aria-label={title} value={String(value)} onChange={(event) => onChange(event.target.value)} /> : <ul>{values.map((item, index) => <li key={`${index}:${item}`}>{item}</li>)}</ul>}</section>;
}

function SectionVisual({ state, id, resultKey, onView, onRetry }: { state?: LoadedResult; id: string; resultKey: string; onView: (view: View) => void; onRetry: () => void }) {
  const record = state?.record;
  const rows = useMemo(() => record?.rows ?? [], [record?.rows]);
  const spec = useMemo(() => record ? buildSpec(initialEncoding(record), record.columns, rows) : null, [record, rows]);
  const handleView = useCallback((view: View) => onView(view), [onView]);
  if (!state || state.status === "loading") return <p className="result-loading">Đang tải kết quả…</p>;
  if (state.status === "error" || !record) return <p className="result-load-error">Không tải được kết quả<button type="button" onClick={onRetry}><RotateCcw size={14} strokeWidth={1.75} aria-hidden />Thử lại</button></p>;
  return <div className="report-visual">{spec ? <ChartView id={`${id}-${resultKey}`} spec={spec} onView={handleView} /> : <DataTable columns={record.columns} rows={rows.slice(0, 10)} computed />}</div>;
}
