import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { View } from "vega";
import { Bold, Check, Copy, FileDown, Heading2, Italic, List, ListOrdered, Loader2, Pencil, PenLine, Printer, Quote, RotateCcw, X } from "lucide-react";

import { ApiError, api } from "../api/client";
import { isMarkdownReport, type MarkdownReport, type ReportChartRef, type ResultRecord } from "../api/types";
import { buildSpec } from "../chart/buildSpec";
import { initialEncoding } from "../chart/initialEncoding";
import { applyFormat, copyText, markdownTitle, parseMarkdown, type Format } from "../report/markdown";
import { reportHtml } from "../report/reportHtml";
import { useAppDispatch, useAppSelector } from "../store";
import { resultLoaded, type LiveReport } from "../store/appSlice";
import { ChartView } from "./ChartView";
import { MarkdownBlocks } from "./MarkdownBlocks";
import { DataTable } from "./ResultParts";

const CHART_BOX = { width: 440, height: 260 };
const STICK_DISTANCE = 120;
const STEP_CHARS = 3;
const CATCH_UP_CHARS = 600;
const CATCH_UP_FRAMES = 120; // about two seconds of animation frames
const COPIED_MS = 2000;
const NO_TITLE = "Báo cáo cần một dòng tiêu đề bắt đầu bằng #";

const reducedMotion = () => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const FINAL_FRAMES = 480; // about eight seconds of animation frames: the time the finished text may take to appear

/** What a live report had typed when it was replaced by the saved record, so the record goes on from there (T60f). */
const handoff: { text: string; count: number } = { text: "", count: 0 };

/**
 * Reveals `target` evenly, a few characters per animation frame, speeding up when far behind. Once the text is `final`
 * the rest is paced to take about eight seconds (at least 3 characters a frame); `instant` shows it all at once.
 */
function useTypewriter(target: string, instant: boolean, final: boolean, start: number) {
  const [count, setCount] = useState(start);
  const latest = useRef({ target, final });
  const pace = useRef(0);
  useEffect(() => {
    latest.current = { target, final };
    if (!final) pace.current = 0;
  }, [target, final]);
  useEffect(() => {
    if (instant) return;
    let frame = 0;
    const tick = () => {
      setCount((current) => {
        const { target: text, final: finished } = latest.current;
        if (current > text.length) return text.length;
        const pending = text.length - current;
        if (pending <= 0) return current;
        if (finished) {
          if (pace.current === 0) pace.current = Math.max(STEP_CHARS, Math.ceil(pending / FINAL_FRAMES));
          return current + Math.min(pending, pace.current);
        }
        return current + Math.min(pending, pending > CATCH_UP_CHARS ? Math.ceil(pending / CATCH_UP_FRAMES) : STEP_CHARS);
      });
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [instant]);
  const skip = useCallback(() => setCount(latest.current.target.length), []);
  const shownCount = instant ? target.length : Math.min(count, target.length);
  return { shown: target.slice(0, shownCount), done: shownCount >= target.length, skip };
}

type Loaded = { status: "loading" | "done" | "error"; record?: ResultRecord };

/** One `api.result` per chart reference, however often the draft changes; results of the open session are taken from the store. */
function useChartRecords(charts: ReportChartRef[], refs: string[], sid: string) {
  const dispatch = useAppDispatch();
  const stored = useAppSelector((state) => state.app.session.records);
  const storedRef = useRef(stored);
  useEffect(() => { storedRef.current = stored; }, [stored]);
  const [loaded, setLoaded] = useState<Record<string, Loaded>>({});
  const requested = useRef(new Set<string>());
  const fetchChart = useCallback((chart: ReportChartRef) => {
    // No "still mounted" flag: React.StrictMode re-runs effects on the same instance and an in-flight marker must not lose the response.
    void api.result(chart.session_id, chart.result_id).then(
      (value) => { setLoaded((current) => ({ ...current, [chart.ref]: { status: "done", record: value } })); if (chart.session_id === sid) dispatch(resultLoaded(value)); },
      () => setLoaded((current) => ({ ...current, [chart.ref]: { status: "error" } })),
    );
  }, [dispatch, sid]);
  const key = refs.join(",");
  useEffect(() => {
    for (const ref of key ? key.split(",") : []) {
      const chart = charts.find((item) => item.ref === ref);
      if (!chart || requested.current.has(ref)) continue;
      requested.current.add(ref);
      if (!(chart.session_id === sid && storedRef.current[chart.result_id]?.rows !== undefined)) fetchChart(chart);
    }
  }, [charts, fetchChart, key, sid]);
  const retry = useCallback((ref: string) => {
    const chart = charts.find((item) => item.ref === ref);
    if (!chart) return;
    setLoaded((current) => ({ ...current, [ref]: { status: "loading" } }));
    fetchChart(chart);
  }, [charts, fetchChart]);
  // A result of the open session that is already in the store needs no request.
  const states = useMemo(() => {
    const out: Record<string, Loaded> = { ...loaded };
    for (const chart of charts) {
      const cached = chart.session_id === sid ? stored[chart.result_id] : undefined;
      if (!out[chart.ref] && cached?.rows !== undefined) out[chart.ref] = { status: "done", record: cached };
    }
    return out;
  }, [charts, loaded, sid, stored]);
  return { loaded: states, retry };
}

function StoryChart({ chart, state, onRetry, onView }: { chart: ReportChartRef; state?: Loaded; onRetry: () => void; onView: (view: View) => void }) {
  const record = state?.record;
  const rows = useMemo(() => record?.rows ?? [], [record?.rows]);
  const spec = useMemo(() => record ? buildSpec(initialEncoding(record), record.columns, rows, CHART_BOX) : null, [record, rows]);
  if (!state || state.status === "loading") return <p className="story-chart-state result-loading"><Loader2 size={16} strokeWidth={1.75} aria-hidden />Đang tải biểu đồ…</p>;
  if (state.status === "error" || !record) return <p className="story-chart-state result-load-error">Không tải được biểu đồ<button type="button" onClick={onRetry}><RotateCcw size={14} strokeWidth={1.75} aria-hidden />Thử lại</button></p>;
  return <div className="story-chart">{spec ? <ChartView id={`${chart.ref}-${chart.result_id}`} spec={spec} onView={onView} /> : <DataTable columns={record.columns} rows={rows.slice(0, 10)} computed />}</div>;
}

/** Shown while the analysis steps run, before the text starts. */
export function ReportPreparing({ done, total }: { done: number; total: number }) {
  return <div className="story-wait" role="status"><PenLine size={18} strokeWidth={1.75} aria-hidden /><span>Đang chuẩn bị số liệu…</span>{total > 0 && <small>{done}/{total} bước phân tích đã xong</small>}</div>;
}

const FORMATS: Array<{ format: Format; label: string; icon: ReactNode }> = [
  { format: "bold", label: "Đậm", icon: <Bold size={15} strokeWidth={1.75} aria-hidden /> },
  { format: "italic", label: "Nghiêng", icon: <Italic size={15} strokeWidth={1.75} aria-hidden /> },
  { format: "heading", label: "Tiêu đề mục", icon: <Heading2 size={15} strokeWidth={1.75} aria-hidden /> },
  { format: "list", label: "Danh sách", icon: <List size={15} strokeWidth={1.75} aria-hidden /> },
  { format: "ordered", label: "Danh sách số", icon: <ListOrdered size={15} strokeWidth={1.75} aria-hidden /> },
  { format: "quote", label: "Trích dẫn", icon: <Quote size={15} strokeWidth={1.75} aria-hidden /> },
];

/** A Markdown report, still being written (`live`) or finished (`record`). */
export function ReportStory({ sid, live, record }: { sid: string; live?: LiveReport | null; record?: ResultRecord }) {
  const dispatch = useAppDispatch();
  const saved = record && isMarkdownReport(record.report) ? record.report : null;
  const text = saved ? saved.markdown : live ? (live.final ?? live.draft) : "";
  const charts = useMemo(() => saved ? saved.charts : live?.charts ?? [], [saved, live?.charts]);
  const reduced = useMemo(reducedMotion, []);
  // A saved record that replaces the live text in the same render goes on typing where the live one stopped.
  const [carried] = useState(() => saved && handoff.text === saved.markdown ? handoff.count : null);
  const finalKnown = saved !== null || (live !== null && live !== undefined && live.final !== null);
  const typing = reduced ? false : saved ? carried !== null && carried < saved.markdown.length : live !== null && live !== undefined;
  const { shown, done, skip } = useTypewriter(text, !typing, finalKnown, carried ?? 0);
  const writing = typing && !(finalKnown && done);
  useEffect(() => {
    if (live && !saved && live.final !== null) { handoff.text = live.final; handoff.count = shown.length; }
  }, [live, saved, shown]);
  useEffect(() => () => { handoff.text = ""; handoff.count = 0; }, []);
  const blocks = useMemo(() => parseMarkdown(shown), [shown]);
  const refs = useMemo(() => blocks.flatMap((block) => block.type === "chart" ? [block.ref] : []), [blocks]);
  const { loaded, retry } = useChartRecords(charts, refs, sid);
  const views = useRef(new Map<string, View>());

  const report: MarkdownReport | null = useMemo(() => saved ?? (live && live.final !== null
    ? { format: "markdown", title: live.title, markdown: live.final, charts: live.charts, checked: live.checked ?? { kept: 0, replaced: 0, dropped: 0, decisions: 0 }, source: "llm", edited: false } : null), [saved, live]);

  // Follow the end of the text while the reader is near it; scrolling up stops following.
  const root = useRef<HTMLElement>(null);
  const stick = useRef(true);
  useEffect(() => {
    const scroller = root.current?.closest<HTMLElement>(".report-pane") ?? root.current?.parentElement;
    if (!scroller || !writing) return;
    const onScroll = () => { stick.current = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight <= STICK_DISTANCE; };
    scroller.addEventListener("scroll", onScroll);
    return () => scroller.removeEventListener("scroll", onScroll);
  }, [writing]);
  useLayoutEffect(() => {
    if (!writing || !stick.current) return;
    const scroller = root.current?.closest<HTMLElement>(".report-pane") ?? root.current?.parentElement;
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
  }, [shown, writing]);

  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(copyTimer.current), []);
  useLayoutEffect(() => {
    const element = area.current;
    if (editing && element) { element.style.height = "auto"; element.style.height = `${element.scrollHeight}px`; }
  }, [draft, editing]);

  const beginEdit = () => { if (!saved) return; setDraft(saved.markdown); setError(""); setEditing(true); };
  const cancelEdit = () => { setEditing(false); setError(""); };
  const format = (kind: Format) => {
    const element = area.current;
    if (!element) return;
    const next = applyFormat(draft, element.selectionStart, element.selectionEnd, kind);
    setDraft(next.value);
    requestAnimationFrame(() => { element.focus(); element.setSelectionRange(next.start, next.end); });
  };
  const save = async () => {
    if (!record || !saved) return;
    const title = markdownTitle(draft);
    if (!title) { setError(NO_TITLE); return; }
    setSaving(true); setError("");
    try {
      const updated = await api.saveMarkdownReport(sid, record.id, { title, markdown: draft });
      dispatch(resultLoaded(updated));
      setEditing(false);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.detail : reason instanceof Error ? reason.message : "Không thể lưu báo cáo");
    } finally {
      setSaving(false);
    }
  };
  const copy = async () => {
    try { await navigator.clipboard?.writeText(copyText(text)); } catch { return; }
    setCopied(true); clearTimeout(copyTimer.current);
    copyTimer.current = setTimeout(() => setCopied(false), COPIED_MS);
  };
  const download = async () => {
    if (!report) return;
    const svgs: Record<string, string> = {};
    await Promise.all([...views.current.entries()].map(async ([ref, view]) => { svgs[ref] = await view.toSVG(); }));
    const tables: Record<string, { columns: string[]; rows: string[][] }> = {};
    for (const [ref, value] of Object.entries(loaded)) if (value.record && !svgs[ref]) tables[ref] = { columns: value.record.columns.map((column) => column.name), rows: (value.record.rows ?? []).slice(0, 10).map((row) => row.map((cell) => String(cell ?? ""))) };
    const url = URL.createObjectURL(new Blob([reportHtml(report, svgs, tables)], { type: "text/html;charset=utf-8" }));
    const link = document.createElement("a"); link.href = url; link.download = `bao-cao-${record?.id ?? "moi"}.html`; link.click(); URL.revokeObjectURL(url);
  };

  const renderChart = useCallback((ref: string) => {
    const chart = charts.find((item) => item.ref === ref);
    if (!chart) return null;
    return <StoryChart chart={chart} state={loaded[ref]} onRetry={() => retry(ref)} onView={(view) => views.current.set(ref, view)} />;
  }, [charts, loaded, retry]);

  const checked = report?.checked;
  const note = live && live.final !== null && !saved && checked && checked.replaced + checked.dropped > 0 ? "Đã kiểm số liệu: một số câu được thay bằng dữ kiện" : "";
  return <article className={writing ? "report-story writing" : "report-story"} ref={root} id={record ? `report-${record.id}` : undefined}>
    <div className="story-toolbar">
      {(writing || editing) && <span className="story-formats">{FORMATS.map((item) => <button type="button" className="icon-button" key={item.format} aria-label={item.label} title={item.label} disabled={!editing} onClick={() => format(item.format)}>{item.icon}</button>)}</span>}
      {writing ? <span className="story-actions"><button type="button" disabled><Pencil size={15} strokeWidth={1.75} aria-hidden />Sửa</button><span className="story-writing-flag" role="status"><span className="story-dot" aria-hidden />Đang viết…</span>{finalKnown && <button type="button" className="story-skip" onClick={skip}>Hiện hết</button>}</span>
        : <span className="story-actions">
          {editing ? <>
            <button type="button" className="primary-button" disabled={saving} onClick={() => void save()}>Lưu</button>
            <button type="button" disabled={saving} onClick={cancelEdit}><X size={15} strokeWidth={1.75} aria-hidden />Hủy</button>
          </> : <>
            <button type="button" disabled={!saved} onClick={beginEdit}><Pencil size={15} strokeWidth={1.75} aria-hidden />Sửa</button>
            <button type="button" disabled={!text} onClick={() => void copy()}>{copied ? <Check size={15} strokeWidth={1.75} aria-hidden /> : <Copy size={15} strokeWidth={1.75} aria-hidden />}{copied ? "Đã sao chép" : "Sao chép nội dung"}</button>
            <button type="button" disabled={!report} onClick={() => void download()}><FileDown size={15} strokeWidth={1.75} aria-hidden />Xuất HTML</button>
            <button type="button" onClick={() => window.print()}><Printer size={15} strokeWidth={1.75} aria-hidden />In / PDF</button>
          </>}
        </span>}
    </div>
    {error && <div className="notice error" role="alert">{error}</div>}
    {editing
      ? <textarea ref={area} className="story-editor" aria-label="Nội dung Markdown" value={draft} onChange={(event) => setDraft(event.target.value)} />
      : <div className="story-body">
        {note && <p className="story-note" role="status">{note}</p>}
        <MarkdownBlocks blocks={blocks} chart={renderChart} fade={writing && !reduced} />
        {writing && <p className={blocks.length ? "story-status" : "story-status centered"} role="status"><PenLine size={16} strokeWidth={1.75} aria-hidden /><span>Đang viết báo cáo…</span>{!blocks.length && <small className="story-hint">Trợ lý đang đọc {charts.length} biểu đồ và sắp xếp ý</small>}</p>}
        {!writing && report && <footer className="story-footer">
          Viết bởi trợ lý ViSight · Số liệu đã được kiểm: {report.checked.kept} khối giữ nguyên, {report.checked.replaced} khối thay bằng dữ kiện, {report.checked.dropped} khối bị bỏ{report.edited ? " · Đã chỉnh sửa" : ""}
        </footer>}
      </div>}
  </article>;
}
