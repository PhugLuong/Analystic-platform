import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { FileText, LayoutDashboard, Loader2, NotebookText, Redo2, StickyNote, Undo2, X } from "lucide-react";

import { ApiError, api } from "../api/client";
import type { PageCard, PageView, ReportRequestBody } from "../api/types";
import { formatTime } from "../format";
import type { Placed } from "../page/grid";
import { rememberPage } from "../page/activePage";
import { applyLayouts, move, noteCard, remove, toggleHidden, toInput } from "../page/pageOps";
import { useAppDispatch, useAppSelector } from "../store";
import { pageLoaded, pagesLoaded, viewResult } from "../store/appSlice";
import { PageLayout } from "./PageLayout";
import { PageNotebook } from "./PageNotebook";
import { PageTabs } from "./PageTabs";

type Props = {
  wid: string;
  presenting: boolean;
  onExitPresenting: () => void;
  loadError: string;
  onRetry: () => void;
  onReport: (body: ReportRequestBody) => Promise<void> | void;
};

type Tab = "notebook" | "layout";
const TAB_KEY = "viqa.page-tab";
const SAVE_DELAY_MS = 500;
const HISTORY_LIMIT = 30;
const DIRECT_REPORT_CARDS = 5;
const REPORT_CARD_LIMIT = 12;
const REPORT_NOTES = 10;
const REPORT_NOTE_CHARS = 500;

const failure = (reason: unknown, fallback: string) => reason instanceof ApiError ? reason.detail : reason instanceof Error ? reason.message : fallback;

function savedTab(): Tab {
  try { return localStorage.getItem(TAB_KEY) === "layout" ? "layout" : "notebook"; } catch { return "notebook"; }
}

export function PageScreen({ wid, presenting, onExitPresenting, loadError, onRetry, onReport }: Props) {
  const dispatch = useAppDispatch();
  const { page, pages, activePageId } = useAppSelector((state) => state.app);
  const [error, setError] = useState("");
  const [menu, setMenu] = useState("");
  const [editing, setEditing] = useState<"title" | "subtitle" | string>("");
  const [draft, setDraft] = useState("");
  const [tab, setTab] = useState<Tab>(savedTab);
  const [arrange, setArrange] = useState(false);
  const [past, setPast] = useState<PageView[]>([]);
  const [future, setFuture] = useState<PageView[]>([]);
  const [reportOpen, setReportOpen] = useState(false);
  const [reportFocus, setReportFocus] = useState("");
  const [reportExtra, setReportExtra] = useState(0);
  const [reportCards, setReportCards] = useState<Set<string>>(new Set());
  const pending = useRef<{ base: PageView; next: PageView } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const chartReady = useCallback(() => undefined, []);
  const shownPage = page ?? (loadError ? { id: "", title: "Trang tổng quan", subtitle: "", items: [], updated_at: null } : null);
  const visible = useMemo(() => (page?.items ?? []).filter((card) => !card.hidden), [page?.items]);

  const save = useCallback(async (next: PageView, prior: PageView, record = true) => {
    setError("");
    dispatch(pageLoaded(next));
    try {
      const saved = await api.savePageById(wid, next.id, toInput(next));
      dispatch(pageLoaded(saved));
      if (record) { setPast((steps) => [...steps, prior].slice(-HISTORY_LIMIT)); setFuture([]); }
      return true;
    } catch (reason) {
      dispatch(pageLoaded(prior));
      setError(reason instanceof ApiError ? reason.detail : reason instanceof Error ? reason.message : "Không thể lưu trang tổng quan");
      return false;
    }
  }, [dispatch, wid]);

  /** Saves the waiting change at once; resolves false when that save failed. */
  const flush = useCallback(async () => {
    clearTimeout(timer.current);
    const waiting = pending.current;
    pending.current = null;
    return waiting ? await save(waiting.next, waiting.base) : true;
  }, [save]);
  const flushRef = useRef(flush);
  useEffect(() => { flushRef.current = flush; }, [flush]);
  useEffect(() => () => { void flushRef.current(); }, []);

  const persist = async (next: PageView) => {
    if (!page) return;
    const prior = pending.current?.base ?? page;
    clearTimeout(timer.current);
    pending.current = null;
    await save(next, prior);
  };
  const scheduleSave = (next: PageView) => {
    if (!page) return;
    pending.current = { base: pending.current?.base ?? page, next };
    dispatch(pageLoaded(next));
    clearTimeout(timer.current);
    timer.current = setTimeout(() => void flush(), SAVE_DELAY_MS);
  };
  const step = async (direction: "undo" | "redo") => {
    if (!page) return;
    await flush();
    const source = direction === "undo" ? past : future;
    const target = source.at(-1);
    if (!target) return;
    if (!await save(target, page, false)) return;
    if (direction === "undo") { setPast(past.slice(0, -1)); setFuture([...future, page].slice(-HISTORY_LIMIT)); }
    else { setFuture(future.slice(0, -1)); setPast([...past, page].slice(-HISTORY_LIMIT)); }
  };

  const showPage = useCallback((view: PageView) => {
    dispatch(pageLoaded(view));
    rememberPage(wid, view.id);
    setPast([]); setFuture([]); setEditing(""); setMenu("");
  }, [dispatch, wid]);
  const refreshList = useCallback(async () => { dispatch(pagesLoaded((await api.pages(wid)).pages)); }, [dispatch, wid]);
  // Pending edits are saved first so they land on the page they were made on; history is per page, so switching clears it.
  const openPage = async (pid: string) => {
    if (pid === activePageId) return;
    if (!await flush()) return;
    setError("");
    try { showPage(await api.pageById(wid, pid)); } catch (reason) { setError(failure(reason, "Không thể mở trang")); }
  };
  const createPage = async () => {
    if (!await flush()) return;
    setError("");
    try { const view = await api.createPage(wid); await refreshList(); showPage(view); } catch (reason) { setError(failure(reason, "Không thể thêm trang")); }
  };
  const duplicatePage = async (pid: string) => {
    if (!await flush()) return;
    setError("");
    try { const view = await api.duplicatePage(wid, pid); await refreshList(); showPage(view); } catch (reason) { setError(failure(reason, "Không thể nhân bản trang")); }
  };
  const renamePage = async (pid: string, title: string) => {
    if (!await flush()) return;
    setError("");
    try {
      dispatch(pagesLoaded((await api.patchPage(wid, pid, { title })).pages));
      if (page && page.id === pid) dispatch(pageLoaded({ ...page, title }));
    } catch (reason) { setError(failure(reason, "Không thể đổi tên trang")); }
  };
  const movePage = async (pid: string, direction: -1 | 1) => {
    const index = pages.findIndex((entry) => entry.id === pid);
    if (index < 0) return;
    setError("");
    try { dispatch(pagesLoaded((await api.patchPage(wid, pid, { position: index + direction })).pages)); } catch (reason) { setError(failure(reason, "Không thể chuyển trang")); }
  };
  const deletePage = async (pid: string) => {
    const index = pages.findIndex((entry) => entry.id === pid);
    const wasOpen = pid === activePageId;
    setError("");
    if (wasOpen) { clearTimeout(timer.current); pending.current = null; }
    try {
      const { pages: rest } = await api.deletePage(wid, pid);
      dispatch(pagesLoaded(rest));
      if (!wasOpen) return;
      const before = pages[index - 1]?.id ?? rest[0]?.id;
      if (before) showPage(await api.pageById(wid, before));
    } catch (reason) { setError(failure(reason, "Không thể xóa trang")); }
  };
  const openRef = useRef(openPage);
  useEffect(() => { openRef.current = openPage; });
  useEffect(() => {
    if (!presenting) return;
    const turn = (event: globalThis.KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey || (event.target as Element | null)?.closest?.("input, textarea, select")) return;
      const direction = event.key === "PageDown" || event.key === "ArrowRight" ? 1 : event.key === "PageUp" || event.key === "ArrowLeft" ? -1 : 0;
      const next = direction ? pages[pages.findIndex((entry) => entry.id === activePageId) + direction] : undefined;
      if (!next) return;
      event.preventDefault();
      void openRef.current(next.id);
    };
    document.addEventListener("keydown", turn);
    return () => document.removeEventListener("keydown", turn);
  }, [activePageId, pages, presenting]);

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

  if (!shownPage) return <main className="page-screen loading-page"><Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden />Đang tải Tổng quan…</main>;

  const chooseTab = (value: Tab) => {
    setTab(value);
    try { localStorage.setItem(TAB_KEY, value); } catch { /* private mode */ }
  };
  const eligibleCards = shownPage.items.filter((card) => card.kind !== "note" && !card.missing && card.result?.status === "ok" && card.result.question_type !== "report" && card.session_id && card.result_id);
  // What the page itself says (title, subtitle, note cards); the report reads it for wording only.
  const pageContext = (): NonNullable<ReportRequestBody["page"]> => ({
    title: shownPage.title, subtitle: shownPage.subtitle,
    notes: shownPage.items.filter((card) => card.kind === "note" && (card.text ?? "").trim()).slice(0, REPORT_NOTES).map((card) => (card.text ?? "").slice(0, REPORT_NOTE_CHARS)),
  });
  const cardRefs = (cards: PageCard[]) => cards.map((card) => ({ session_id: card.session_id!, result_id: card.result_id! }));
  // A full page is written about as it stands; a short one first asks how much the assistant may add.
  const openReport = () => {
    if (eligibleCards.length >= DIRECT_REPORT_CARDS) {
      void onReport({ cards: cardRefs(eligibleCards.slice(0, REPORT_CARD_LIMIT)), extra: 0, focus: "", page: pageContext() });
      return;
    }
    setReportCards(new Set(eligibleCards.map((card) => card.id)));
    setReportFocus(""); setReportExtra(Math.min(3, DIRECT_REPORT_CARDS - eligibleCards.length)); setReportOpen(true);
  };
  const submitReport = async () => {
    if (!reportCards.size || reportCards.size > REPORT_CARD_LIMIT) return;
    await onReport({ cards: cardRefs(eligibleCards.filter((card) => reportCards.has(card.id))), extra: reportExtra, focus: reportFocus.trim(), page: pageContext() });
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
    if (tab === "layout") chooseTab("notebook");
    void persist({ ...shownPage, items: [...shownPage.items, card] });
  };
  const open = (card: PageCard) => {
    if (card.session_id && card.result_id) {
      dispatch(viewResult(card.result_id));
      window.location.hash = `#/w/${encodeURIComponent(wid)}/s/${encodeURIComponent(card.session_id)}`;
    }
  };
  const commitLayout = (placed: Placed[]) => scheduleSave({ ...shownPage, items: applyLayouts(shownPage.items, placed) });
  const showLayout = presenting || tab === "layout";
  const title = editing === "title"
    ? <input autoFocus aria-label="Tiêu đề trang tổng quan" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => headingKey(event, "title")} onBlur={() => finishHeading("title")} />
    : <h1 onClick={() => begin("title", shownPage.title)}>{shownPage.title}</h1>;
  const subtitle = editing === "subtitle"
    ? <textarea autoFocus aria-label="Mô tả trang tổng quan" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") setEditing(""); }} onBlur={() => finishHeading("subtitle")} />
    : <p onClick={() => begin("subtitle", shownPage.subtitle)}>{shownPage.subtitle || "Thêm mô tả"}</p>;

  return <main className={presenting ? "page-screen presenting" : "page-screen"}>
    {presenting && <button className="exit-presentation" type="button" onClick={onExitPresenting}><X size={16} strokeWidth={1.75} aria-hidden />Thoát trình chiếu</button>}
    <div className="page-scroll">
    {(loadError || error) && <div className="notice error page-error">{error || loadError}{loadError && <button type="button" onClick={onRetry}>Thử lại</button>}</div>}
    <div className="page-frame">
      <header className="page-head">
        <div className="page-head-main">
          {title}
          {subtitle}
          {shownPage.updated_at && <span className="page-updated">Cập nhật {formatTime(shownPage.updated_at)}</span>}
        </div>
        {!presenting && <div className="page-head-actions">
          <button className="icon-button" type="button" aria-label="Hoàn tác" title="Hoàn tác" disabled={!past.length} onClick={() => void step("undo")}><Undo2 size={16} strokeWidth={1.75} /></button>
          <button className="icon-button" type="button" aria-label="Làm lại" title="Làm lại" disabled={!future.length} onClick={() => void step("redo")}><Redo2 size={16} strokeWidth={1.75} /></button>
          {eligibleCards.length > 0 && <button type="button" title="Viết báo cáo phân tích cho toàn bộ trang này" onClick={openReport}><FileText size={16} strokeWidth={1.75} aria-hidden />Viết báo cáo</button>}
          <button className="add-note" type="button" onClick={addNote}><StickyNote size={16} strokeWidth={1.75} aria-hidden />Thêm ghi chú</button>
        </div>}
      </header>
      {!presenting && <div className="page-tabs-row">
        <div className="page-tabs" role="tablist" aria-label="Chế độ xem trang tổng quan">
          <button type="button" role="tab" aria-selected={tab === "notebook"} className={tab === "notebook" ? "active" : ""} onClick={() => chooseTab("notebook")}><NotebookText size={16} strokeWidth={1.75} aria-hidden />Sổ tay</button>
          <button type="button" role="tab" aria-selected={tab === "layout"} className={tab === "layout" ? "active" : ""} onClick={() => chooseTab("layout")}><LayoutDashboard size={16} strokeWidth={1.75} aria-hidden />Bố cục</button>
        </div>
        {tab === "layout" && <div className="page-mode" role="group" aria-label="Chế độ bố cục">
          <button type="button" aria-pressed={arrange} className={arrange ? "active" : ""} onClick={() => setArrange(true)}>Chỉnh sửa</button>
          <button type="button" aria-pressed={!arrange} className={!arrange ? "active" : ""} onClick={() => setArrange(false)}>Xem</button>
        </div>}
      </div>}
      {!shownPage.items.length ? <div className="page-empty"><p>Chưa có biểu đồ nào. Thêm biểu đồ từ tab Phân tích bằng nút ⊕.</p></div>
        : showLayout
          ? visible.length ? <PageLayout items={visible} edit={arrange && !presenting} onCommit={commitLayout} onChartReady={chartReady} />
            : <div className="page-empty"><p>Chưa có thẻ nào hiện ở Bố cục. Bật ô «Hiện ở Bố cục» trong tab Sổ tay.</p></div>
          : <PageNotebook items={shownPage.items} menu={menu} editing={editing} draft={draft} onDraft={setDraft} onMenu={(id) => setMenu((value) => value === id ? "" : id)}
            onEdit={(card) => begin(card.id, card.text ?? "")} onFinishNote={finishNote} onCancelEdit={() => setEditing("")} onChartReady={chartReady}
            onToggleHidden={(id) => void persist({ ...shownPage, items: toggleHidden(shownPage.items, id) })}
            onMove={(id, direction) => { setMenu(""); void persist({ ...shownPage, items: move(shownPage.items, id, direction) }); }}
            onRemove={(id) => { setMenu(""); void persist({ ...shownPage, items: remove(shownPage.items, id) }); }} onOpen={(card) => { setMenu(""); open(card); }} />}
    </div>
    </div>
    {!presenting && pages.length > 0 && <PageTabs pages={pages} activeId={activePageId} onOpen={(pid) => void openPage(pid)} onCreate={() => void createPage()} onRename={(pid, value) => void renamePage(pid, value)}
      onDuplicate={(pid) => void duplicatePage(pid)} onMove={(pid, direction) => void movePage(pid, direction)} onDelete={(pid) => void deletePage(pid)} />}
    {presenting && pages.length > 0 && <div className="page-counter" aria-live="polite">Trang {Math.max(1, pages.findIndex((entry) => entry.id === activePageId) + 1)}/{pages.length}</div>}
    {reportOpen && <div className="dialog-backdrop"><section className="report-dialog" role="dialog" aria-modal="true" aria-label="Viết báo cáo">
      <div className="dialog-head"><h2>Viết báo cáo</h2><button type="button" className="icon-button" aria-label="Đóng" title="Đóng" onClick={() => setReportOpen(false)}><X size={16} strokeWidth={1.75} /></button></div>
      <p className="report-intro">Trang có {eligibleCards.length} biểu đồ. Trợ lý sẽ phân tích thêm các khía cạnh liên quan để báo cáo đủ ý.</p>
      <label>Trọng tâm báo cáo (tùy chọn)<textarea maxLength={500} value={reportFocus} onChange={(event) => setReportFocus(event.target.value)} /></label>
      <fieldset><legend>Chọn kết quả</legend>{eligibleCards.map((card) => <label key={card.id} className="report-card-choice"><input type="checkbox" checked={reportCards.has(card.id)} onChange={() => setReportCards((current) => { const next = new Set(current); if (next.has(card.id)) next.delete(card.id); else next.add(card.id); return next; })} />{card.result?.question ?? card.result_id}</label>)}</fieldset>
      {reportCards.size > 12 && <p className="field-error">Chọn tối đa 12 kết quả</p>}
      <label>Cho trợ lý phân tích thêm<select value={reportExtra} onChange={(event) => setReportExtra(Number(event.target.value))}>{[0, 1, 2, 3].map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
      <div className="dialog-actions"><button type="button" onClick={() => setReportOpen(false)}>Đóng</button><button type="button" className="primary-button" disabled={!reportCards.size || reportCards.size > 12} onClick={() => void submitReport()}><FileText size={15} strokeWidth={1.75} aria-hidden />Viết báo cáo</button></div>
    </section></div>}
  </main>;
}
