import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  ArrowUp, AtSign, Check, ChevronRight, CircleAlert, Copy, Eye, ListChecks, Loader2,
  Pencil, RotateCcw, Square, SquarePlus, Table2, TableProperties as TablePlus, TriangleAlert, X,
} from "lucide-react";

import { api } from "../api/client";
import type { ResultRecord } from "../api/types";
import { defaultEncoding } from "../chart/defaultEncoding";
import { answerText, pastSteps, type PastStep } from "../chat/steps";
import { cardFor, hasResult, toInput } from "../page/pageOps";
import { useAppDispatch, useAppSelector } from "../store";
import { modelSelected, pageLoaded, viewResult, viewSource, type AskStep } from "../store/appSlice";

export const SAMPLES = [
  "10 danh mục sản phẩm có doanh thu cao nhất năm 2017",
  "Số đơn hàng theo từng tháng năm 2018",
  "Giá trị trung bình của một đơn hàng đã giao",
  "Số đơn theo trạng thái",
];

type Step = PastStep | AskStep;
type Props = {
  onAsk: (question: string, parentId?: string) => void;
  onStop: () => void;
  onRetry: () => void;
  onResult: (id: string) => ResultRecord | void | Promise<ResultRecord | void>;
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

function ResultMessage({ record, selected, running, added, onAsk, onEdit, onOpen, onAdd }: {
  record: ResultRecord;
  selected: boolean;
  running: boolean;
  onAsk: Props["onAsk"];
  onEdit: (question: string) => void;
  onOpen: (id: string) => void;
  added: boolean;
  onAdd: (record: ResultRecord) => Promise<void>;
}) {
  const dispatch = useAppDispatch();
  const [open, setOpen] = useState(false);
  const steps = pastSteps(record);
  const dangerous = record.status !== "ok" && record.status !== "empty";
  return <article className={`chat-message${selected ? " selected" : ""}`}>
    <div className="question-bubble" data-testid="question-bubble">{record.question}</div>
    <button type="button" className="steps-toggle" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
      <ListChecks size={14} strokeWidth={1.75} aria-hidden />Đã chạy {steps.length} bước<ChevronRight className={open ? "open" : ""} size={14} strokeWidth={1.75} aria-hidden />
    </button>
    {open && <StepList steps={steps} />}
    <button type="button" className={`answer-text${dangerous ? " error" : ""}`} onClick={() => onOpen(record.id)}>{answerText(record)}</button>
    {(record.knowledge_used?.length || record.tables_used.length > 0) && <div className="message-chips">
      {record.knowledge_used?.map((item) => <span className="knowledge-chip" key={item}><i aria-hidden />{item}</span>)}
      {record.tables_used.map((name) => <button type="button" className="table-chip" key={name} aria-label={`Xem bảng ${name}`} onClick={() => dispatch(viewSource(name))}><Table2 size={12} strokeWidth={1.75} aria-hidden />{name}</button>)}
    </div>}
    <div className="message-actions">
      <button type="button" aria-label="Xem kết quả" title="Xem kết quả" onClick={() => onOpen(record.id)}><Eye size={14} strokeWidth={1.75} /></button>
      <button type="button" aria-label="Sao chép câu hỏi" title="Sao chép câu hỏi" onClick={() => void navigator.clipboard?.writeText(record.question)}><Copy size={14} strokeWidth={1.75} /></button>
      <button type="button" aria-label="Sửa câu hỏi" title="Sửa câu hỏi" onClick={() => onEdit(record.question)}><Pencil size={14} strokeWidth={1.75} /></button>
      <button type="button" aria-label="Hỏi lại" title="Hỏi lại" disabled={running} onClick={() => onAsk(record.question, record.parent_id ?? undefined)}><RotateCcw size={14} strokeWidth={1.75} /></button>
      {record.status === "ok" && <button type="button" aria-label={added ? "Đã có trên Page View" : "Thêm vào Page View"} title={added ? "Đã có trên Page View" : "Thêm vào Page View"} disabled={added} onClick={() => void onAdd(record)}>{added ? <Check size={14} strokeWidth={1.75} /> : <SquarePlus size={14} strokeWidth={1.75} />}</button>}
    </div>
  </article>;
}

export function Assistant({ onAsk, onStop, onRetry, onResult }: Props) {
  const dispatch = useAppDispatch();
  const { ask, encodings, page, view, session, workspace, schema, models, selectedModel } = useAppSelector((state) => state.app);
  const viewed = view.kind === "result" ? session.records[view.id] : undefined;
  const [question, setQuestion] = useState("");
  const [dismissedParent, setDismissedParent] = useState("");
  const [mentionOpen, setMentionOpen] = useState(false);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const scrollArea = useRef<HTMLDivElement>(null);
  const parent = viewed?.status === "ok" && dismissedParent !== viewed.id ? viewed : undefined;
  const running = ask.status === "running";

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
  const openResult = (id: string) => {
    dispatch(viewResult(id));
    onResult(id);
  };
  const insertTable = (name: string) => {
    setQuestion((value) => `${value}@${name} `);
    setMentionOpen(false);
    textarea.current?.focus();
  };
  const addToPage = async (record: ResultRecord) => {
    const loaded = record.rows === undefined ? await onResult(record.id) : undefined;
    const source = loaded && "id" in loaded ? loaded : record;
    const encoding = encodings[record.id] ?? defaultEncoding(source.columns, source.rows ?? [], source.ordered);
    const prior = page ?? { title: "Page View", subtitle: "", items: [], updated_at: null };
    const input = cardFor(session.sid, source, encoding);
    const next = { ...prior, items: [...prior.items, { ...input, missing: false, result: source }] };
    dispatch(pageLoaded(next));
    if (!workspace) return;
    try { dispatch(pageLoaded(await api.savePage(workspace.id, toInput(next)))); } catch { dispatch(pageLoaded(prior)); }
  };

  const empty = session.results.length === 0 && !running;
  return <aside className="assistant">
    <div className="assistant-scroll" ref={scrollArea}>
      <h2>Trợ lý</h2>
      <div className="message-list">
        {session.results.map((record) => <ResultMessage key={record.id} record={record} selected={view.kind === "result" && view.id === record.id}
          running={running} added={hasResult(page, session.sid, record.id)} onAsk={onAsk} onEdit={edit} onOpen={openResult} onAdd={addToPage} />)}
        {running && <div className="live-message"><div className="question-bubble">{ask.question}</div><StepList steps={ask.steps} /></div>}
        {ask.stopped && <div className="notice">Đã dừng</div>}
        {ask.error && !ask.stopped && <div className="notice error"><CircleAlert size={16} strokeWidth={1.75} aria-hidden />{ask.error}{ask.retryable && <button type="button" onClick={onRetry}><RotateCcw size={14} strokeWidth={1.75} aria-hidden />Thử lại</button>}</div>}
        {empty && <div className="assistant-empty"><p>Hỏi bất cứ điều gì về dữ liệu của bạn.</p>{workspace?.id === "olist" && <div className="sample-chips">{SAMPLES.map((sample) => <button type="button" key={sample} onClick={() => onAsk(sample)}>{sample}</button>)}</div>}</div>}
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
