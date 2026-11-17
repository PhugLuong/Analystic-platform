import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  ArrowUp, AtSign, Check, ChevronRight, CircleAlert, Copy, Eye, FileText, ListChecks, Loader2,
  Pencil, RotateCcw, Square, SquarePlus, Table2, TableProperties as TablePlus, TriangleAlert, X,
} from "lucide-react";

import { api } from "../api/client";
import type { AskFn, KnowledgeItem, KnowledgeRef, ResultRecord } from "../api/types";
import { answerText, pastSteps, type PastStep } from "../chat/steps";
import { initialEncoding } from "../chart/initialEncoding";
import { useAddToPage } from "../page/useAddToPage";
import { useAppDispatch, useAppSelector } from "../store";
import { modelSelected, viewSource, type AskStep } from "../store/appSlice";
import type { Screen } from "../routing";
import { ChatSessions } from "./ChatSessions";
import { MiniChart } from "./MiniChart";

export const SAMPLES = [
  "10 danh mục sản phẩm có doanh thu cao nhất năm 2017",
  "Số đơn hàng theo từng tháng năm 2018",
  "Giá trị trung bình của một đơn hàng đã giao",
  "Số đơn theo trạng thái",
];

export const MAX_CONTEXT_CHIPS = 3;

/** Prose answer: the insight when present, otherwise the first two facts joined into one paragraph. */
function proseOf(record: ResultRecord): string {
  if (record.insight) return record.insight;
  return (record.facts ?? []).slice(0, 2).map((fact) => fact.trim()).filter(Boolean)
    .map((fact) => (/[.!?…]$/.test(fact) ? fact : `${fact}.`)).join(" ");
}

type Step = PastStep | AskStep;
type StarterState = { status: "done" | "failed"; questions: string[] };
type Props = {
  wid?: string;
  screen?: Screen;
  onAsk: AskFn;
  onStop: () => void;
  onRetry: () => void;
  onResult: (id: string) => Promise<ResultRecord | undefined> | ResultRecord | void;
  onOpen: (id: string) => void;
};

function StepIcon({ status }: { status: Step["status"] }) {
  if (status === "running") return <Loader2 size={16} strokeWidth={1.75} />;
  if (status === "error") return <CircleAlert size={16} strokeWidth={1.75} />;
  if (status === "warning") return <TriangleAlert size={16} strokeWidth={1.75} />;
  return <Check size={16} strokeWidth={1.75} />;
}

function StepList({ steps }: { steps: Step[] }) {
  return <ol className="step-list">{steps.map((step, index) => <li key={("id" in step && step.id) || `${step.label}-${index}`} className={step.status}>
    <span className="step-icon" aria-hidden><StepIcon status={step.status} /></span>
    <span><strong>{step.label}</strong>{step.detail && <small>{step.detail}</small>}</span>
  </li>)}</ol>;
}

function KnowledgeChip({ item }: { item: KnowledgeRef }) {
  const [open, setOpen] = useState(false); const [data, setData] = useState<KnowledgeItem | null>(null); const [failed, setFailed] = useState(false);
  const root = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const key = (event: globalThis.KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    const outside = (event: MouseEvent) => { if (root.current && !root.current.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("keydown", key); document.addEventListener("mousedown", outside);
    return () => { document.removeEventListener("keydown", key); document.removeEventListener("mousedown", outside); };
  }, [open]);
  const toggle = () => {
    if (open) { setOpen(false); return; }
    setOpen(true);
    if (data) return;
    setFailed(false);
    void api.knowledgeItem(item.id).then(setData).catch(() => setFailed(true));
  };
  return <span className="knowledge-chip-wrap" ref={root}>
    <button type="button" className="knowledge-chip" aria-label={`Xem tri thức: ${item.title}`} aria-expanded={open} onClick={toggle}><i aria-hidden />{item.title}</button>
    {open && <div className="knowledge-popover" role="dialog" aria-label={item.title}>
      <button type="button" className="icon-button popover-close" aria-label="Đóng" title="Đóng" onClick={() => setOpen(false)}><X size={14} strokeWidth={1.75} /></button>
      {failed ? <p className="field-error">Không tải được mục tri thức.</p> : !data ? <p className="muted">Đang tải…</p> : <>
        <strong>{data.title}</strong>
        <p className="popover-body">{data.body}</p>
        {data.references && data.references.length > 0 && <ul className="knowledge-refs">{data.references.map((ref) => <li key={ref.url}><a href={ref.url} target="_blank" rel="noreferrer">{ref.title}</a></li>)}</ul>}
        <small className="popover-tag">Tri thức chung</small>
      </>}
    </div>}
  </span>;
}

function MoreChip({ hidden, expanded, onToggle }: { hidden: number; expanded: boolean; onToggle: () => void }) {
  if (hidden <= 0) return null;
  return <button type="button" className="more-chip" aria-expanded={expanded} title={expanded ? "Thu gọn" : `Hiện thêm ${hidden} mục`} onClick={onToggle}>{expanded ? "Thu gọn" : `+${hidden}`}</button>;
}

function ResultMessage({ record, selected, running, pageReady, added, onAsk, onEdit, onOpen, onResult, onAdd }: {
  record: ResultRecord;
  selected: boolean;
  running: boolean;
  onAsk: Props["onAsk"];
  onEdit: (question: string) => void;
  onOpen: (id: string) => void;
  added: boolean;
  pageReady: boolean;
  onAdd: (record: ResultRecord) => Promise<void>;
  onResult: Props["onResult"];
}) {
  const dispatch = useAppDispatch();
  const encoding = useAppSelector((state) => state.app.encodings[record.id]) ?? initialEncoding(record);
  const [open, setOpen] = useState(false);
  const [refsExpanded, setRefsExpanded] = useState(false);
  const [tablesExpanded, setTablesExpanded] = useState(false);
  const steps = pastSteps(record);
  const allRefs = record.knowledge_refs?.length ? record.knowledge_refs : (record.knowledge_top_refs ?? []);
  const topRefs = (record.knowledge_top_refs?.length ? record.knowledge_top_refs : allRefs).slice(0, MAX_CONTEXT_CHIPS);
  const shownRefs = refsExpanded ? allRefs : topRefs;
  const shownTables = tablesExpanded ? record.tables_used : record.tables_used.slice(0, MAX_CONTEXT_CHIPS);
  const prose = proseOf(record);
  const dangerous = record.status !== "ok" && record.status !== "empty" && record.status !== "clarify";
  const asking = record.status === "clarify";
  const outOfScope = record.status === "out_of_scope";
  if (record.question_type === "report") {
    const reportSteps = record.report_steps ?? [];
    return <article className={`chat-message report-message${selected ? " selected" : ""}`}>
      <button type="button" className="question-bubble" data-testid="question-bubble" onClick={() => onOpen(record.id)}>{record.question}</button>
      <button type="button" className="steps-toggle" aria-label={`Đã chạy ${reportSteps.length} phân tích`} aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        <ListChecks size={14} strokeWidth={1.75} aria-hidden />Đã chạy {reportSteps.length} phân tích<ChevronRight className={open ? "open" : ""} size={14} strokeWidth={1.75} aria-hidden />
      </button>
      {open && <ol className="step-list report-step-list">{reportSteps.map((step) => <li key={step.result_id} className={step.status === "ok" ? "done" : step.status === "empty" ? "warning" : "error"}>
        <button type="button" onClick={() => onOpen(step.result_id)}><span className="step-icon" aria-hidden><StepIcon status={step.status === "ok" ? "done" : step.status === "empty" ? "warning" : "error"} /></span><span><strong>{step.question}</strong><small>{step.result_id}</small></span></button>
      </li>)}</ol>}
      <button type="button" className={`answer-text${dangerous ? " error" : ""}`} onClick={() => onOpen(record.id)}>{answerText(record)}</button>
      {record.report?.summary.length ? <ul className="report-summary">{record.report.summary.slice(0, 3).map((item, index) => <li key={`${index}:${item}`}>{item}</li>)}</ul> : null}
      <div className="message-actions report-actions"><button type="button" className="open-report" onClick={() => onOpen(record.id)}><FileText size={14} strokeWidth={1.75} aria-hidden />Mở báo cáo</button></div>
    </article>;
  }
  return <article className={`chat-message${selected ? " selected" : ""}`}>
    <button type="button" className="question-bubble" data-testid="question-bubble" onClick={() => onOpen(record.id)}>{record.question}</button>
    <button type="button" className="steps-toggle" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
      <ListChecks size={14} strokeWidth={1.75} aria-hidden />Đã chạy {steps.length} bước<ChevronRight className={open ? "open" : ""} size={14} strokeWidth={1.75} aria-hidden />
    </button>
    {open && <StepList steps={steps} />}
    {asking ? <p className="insight-prose answer-bubble">{answerText(record)}</p>
      : <button type="button" className={`answer-text${outOfScope ? " answer-bubble" : dangerous ? " answer-bubble error" : ""}`} onClick={() => onOpen(record.id)}>{answerText(record)}</button>}
    {prose && <p className="insight-prose answer-bubble">{prose}</p>}
    <MiniChart record={record} encoding={encoding} selected={selected} onOpen={onOpen} onResult={onResult} />
    {record.next_questions?.length ? <div className="suggestion-chips">
      {record.next_questions.map((text) => <button type="button" key={text} disabled={running} onClick={() => onAsk(text)}>{text}</button>)}
    </div> : null}
    {asking && record.plan?.suggestions?.length ? <div className="suggestion-chips">
      {record.plan.suggestions.map((text) => <button type="button" key={text} disabled={running} onClick={() => onAsk(text, undefined, true)}>{text}</button>)}
    </div> : null}
    {record.status === "out_of_scope" && record.plan?.suggestions?.length ? <div className="suggestion-chips">
      {record.plan.suggestions.map((text) => <button type="button" key={text} disabled={running} onClick={() => onAsk(text)}>{text}</button>)}
    </div> : null}
    {(allRefs.length || record.knowledge_used?.length || record.tables_used.length > 0) && <div className="message-chips">
      <span className="section-label">Ngữ cảnh đã dùng</span>
      {allRefs.length ? shownRefs.map((item) => <KnowledgeChip key={item.id} item={item} />)
        : record.knowledge_used?.map((item) => <span className="knowledge-chip" key={item}><i aria-hidden />{item}</span>)}
      <MoreChip hidden={allRefs.length - topRefs.length} expanded={refsExpanded} onToggle={() => setRefsExpanded((value) => !value)} />
      {shownTables.map((name) => <button type="button" className="table-chip" key={name} aria-label={`Xem bảng ${name}`} onClick={() => dispatch(viewSource(name))}><Table2 size={12} strokeWidth={1.75} aria-hidden />{name}</button>)}
      <MoreChip hidden={record.tables_used.length - MAX_CONTEXT_CHIPS} expanded={tablesExpanded} onToggle={() => setTablesExpanded((value) => !value)} />
    </div>}
    <div className="message-actions">
      <button type="button" aria-label="Xem kết quả" title="Xem kết quả" onClick={() => onOpen(record.id)}><Eye size={14} strokeWidth={1.75} /></button>
      <button type="button" aria-label="Sao chép câu hỏi" title="Sao chép câu hỏi" onClick={() => void navigator.clipboard?.writeText(record.question)}><Copy size={14} strokeWidth={1.75} /></button>
      <button type="button" aria-label="Sửa câu hỏi" title="Sửa câu hỏi" onClick={() => onEdit(record.question)}><Pencil size={14} strokeWidth={1.75} /></button>
      <button type="button" aria-label="Hỏi lại" title="Hỏi lại" disabled={running} onClick={() => onAsk(record.question, record.parent_id ?? undefined)}><RotateCcw size={14} strokeWidth={1.75} /></button>
      {record.status === "ok" && !record.document && <button type="button" aria-label={added ? "Đã có trên Page View" : "Thêm vào Page View"} title={added ? "Đã có trên Page View" : pageReady ? "Thêm vào Page View" : "Đang tải Page View…"} disabled={added || !pageReady} onClick={() => void onAdd(record)}>{added ? <Check size={14} strokeWidth={1.75} /> : <SquarePlus size={14} strokeWidth={1.75} />}</button>}
    </div>
  </article>;
}

export function Assistant({ wid, screen, onAsk, onStop, onRetry, onResult, onOpen }: Props) {
  const dispatch = useAppDispatch();
  const { ask, view, session, workspace, schema, models, selectedModel } = useAppSelector((state) => state.app);
  const pageActions = useAddToPage(workspace?.id ?? "", onResult);
  const viewed = view.kind === "result" ? session.records[view.id] : undefined;
  const [question, setQuestion] = useState("");
  const [dismissedParent, setDismissedParent] = useState("");
  const [mentionOpen, setMentionOpen] = useState(false);
  const [startersByWorkspace, setStartersByWorkspace] = useState<Record<string, StarterState>>({});
  const requestedStarterWorkspaces = useRef(new Set<string>());
  const textarea = useRef<HTMLTextAreaElement>(null);
  const scrollArea = useRef<HTMLDivElement>(null);
  const parent = viewed?.status === "ok" && viewed.sql && viewed.question_type !== "report" && !viewed.document && dismissedParent !== viewed.id ? viewed : undefined;
  const running = ask.status === "running";
  const empty = session.results.length === 0 && !running;
  const attachedReportResults = new Set(session.results.flatMap((record) => record.question_type === "report" ? (record.report_steps ?? []).map((step) => step.result_id) : []));
  const visibleResults = session.results.filter((record) => record.origin !== "report" || !attachedReportResults.has(record.id));

  useEffect(() => {
    if (!empty || !workspace || requestedStarterWorkspaces.current.has(workspace.id)) return;
    const workspaceId = workspace.id;
    requestedStarterWorkspaces.current.add(workspaceId);
    void api.starters(workspaceId, selectedModel || undefined).then((response) => {
      setStartersByWorkspace((current) => ({ ...current, [workspaceId]: { status: "done", questions: response.questions } }));
    }).catch(() => {
      setStartersByWorkspace((current) => ({ ...current, [workspaceId]: { status: "failed", questions: [] } }));
    });
  }, [empty, selectedModel, workspace]);

  useEffect(() => {
    const node = scrollArea.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [session.results.length, ask.steps.length, ask.status]);

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const value = question.trim();
    if (value && !running) { onAsk(value, parent?.id); setQuestion(""); }
  };
  const keyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); submit(); }
    if (event.key === "Escape") setMentionOpen(false);
  };
  const edit = (value: string) => {
    setQuestion(value);
    textarea.current?.focus();
  };
  const insertTable = (name: string) => {
    setQuestion((value) => `${value}@${name} `);
    setMentionOpen(false);
    textarea.current?.focus();
  };
  const starterState = workspace ? startersByWorkspace[workspace.id] : undefined;
  const starterQuestions = starterState?.status === "done" && starterState.questions.length > 0
    ? starterState.questions
    : starterState && workspace?.id === "olist" ? SAMPLES : [];
  return <aside className="assistant">
    {wid && session.sid && <ChatSessions wid={wid} sid={session.sid} screen={screen} sessions={session.sessions} />}
    <div className="assistant-scroll" ref={scrollArea}>
      <h2>Trợ lý</h2>
      <div className="message-list">
        {visibleResults.map((summary) => { const record = session.records[summary.id] ?? summary; return <ResultMessage key={record.id} record={record} selected={view.kind === "result" && view.id === record.id}
          running={running} pageReady={pageActions.ready} added={pageActions.added(session.sid, record.id)} onAsk={onAsk} onEdit={edit} onOpen={onOpen} onResult={onResult} onAdd={pageActions.add} />; })}
        {running && <div className="live-message"><div className="question-bubble">{ask.question}</div><StepList steps={ask.steps} /></div>}
        {ask.stopped && <div className="notice">Đã dừng</div>}
        {ask.error && !ask.stopped && <div className="notice error"><CircleAlert size={16} strokeWidth={1.75} aria-hidden />{ask.error}{ask.retryable && <button type="button" onClick={onRetry}><RotateCcw size={14} strokeWidth={1.75} aria-hidden />Thử lại</button>}</div>}
        {empty && <div className="assistant-empty"><p>Hỏi bất cứ điều gì về dữ liệu của bạn.</p>
          {!starterState && workspace && <p>Đang gợi ý câu hỏi…</p>}
          {starterQuestions.length > 0 && <><span className="section-label">Gợi ý câu hỏi</span><div className="sample-chips suggestion-chips">{starterQuestions.map((sample) => <button type="button" key={sample} disabled={running} onClick={() => onAsk(sample)}>{sample}</button>)}</div></>}
        </div>}
        {pageActions.error && <div className="notice error">{pageActions.error}<button className="icon-button" type="button" aria-label="Đóng" title="Đóng" onClick={pageActions.clearError}><X size={14} strokeWidth={1.75} /></button></div>}
      </div>
    </div>
    <form className="ask-form" onSubmit={submit} onKeyDown={(event) => { if (event.key === "Escape") setMentionOpen(false); }}>
      <label htmlFor="question">Câu hỏi tiếp theo</label>
      <div className="composer">
        {parent && <div className="follow-up-chip">Hỏi tiếp từ {parent.id}<button type="button" className="icon-button" aria-label="Bỏ hỏi tiếp" title="Bỏ hỏi tiếp" onClick={() => setDismissedParent(parent.id)}><X size={14} strokeWidth={1.75} /></button></div>}
        <textarea ref={textarea} id="question" value={question} maxLength={1000} placeholder="Hỏi về dữ liệu…" onChange={(event) => setQuestion(event.target.value)} onKeyDown={keyDown} rows={2} />
        <div className="composer-tools">
          <div className="mention-control">
            <button type="button" className="composer-icon" aria-label="Chèn tên bảng" title="Chèn tên bảng" onClick={() => setMentionOpen((value) => !value)}><AtSign size={14} strokeWidth={1.75} /></button>
            {mentionOpen && <div className="mention-menu">{schema?.tables.map((table) => <button type="button" key={table.name} onClick={() => insertTable(table.name)}>{table.name}</button>)}</div>}
          </div>
          {workspace?.origin === "upload" && <a className="composer-icon" aria-label="Thêm dữ liệu" title="Thêm dữ liệu" href={`#/w/${encodeURIComponent(workspace.id)}/add`}><TablePlus size={14} strokeWidth={1.75} /></a>}
          <span className="composer-spacer" />
          <select className="composer-model" aria-label="Mô hình" value={selectedModel} onChange={(event) => dispatch(modelSelected(event.target.value))}>{models.map((model) => <option key={model.id} value={model.id} disabled={!model.available}>{model.label}{model.available ? "" : " — Chưa cấu hình"}</option>)}</select>
          {running ? <button type="button" className="send-button stop" aria-label="Dừng" title="Dừng" onClick={onStop}><Square size={14} strokeWidth={1.75} /></button>
            : <button type="submit" className="send-button" aria-label="Hỏi" title="Hỏi"><ArrowUp size={16} strokeWidth={1.75} /></button>}
        </div>
        {question.length > 900 && <span className="counter">{question.length}/1000</span>}
      </div>
    </form>
  </aside>;
}
