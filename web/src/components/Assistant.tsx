import { useState, type FormEvent, type KeyboardEvent } from "react";
import { ArrowUp, Check, CircleAlert, Loader2, RotateCcw, Square, TriangleAlert, X } from "lucide-react";
import { useAppSelector } from "../store";

export const SAMPLES = [
  "10 danh mục sản phẩm có doanh thu cao nhất năm 2017",
  "Số đơn hàng theo từng tháng năm 2018",
  "Giá trị trung bình của một đơn hàng đã giao",
  "Số đơn theo trạng thái",
];

export function Assistant({ onAsk, onStop, onRetry }: { onAsk: (question: string, parentId?: string) => void; onStop: () => void; onRetry: () => void }) {
  const { ask, view, session, workspace } = useAppSelector((state) => state.app);
  const viewed = view.kind === "result" ? session.records[view.id] : undefined;
  const [question, setQuestion] = useState("");
  const [dismissedParent, setDismissedParent] = useState("");
  const parent = viewed?.status === "ok" && dismissedParent !== viewed.id ? viewed : undefined;
  const submit = (event?: FormEvent) => { event?.preventDefault(); const value = question.trim(); if (value && ask.status !== "running") { onAsk(value, parent?.id); setQuestion(""); } };
  const keyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); submit(); } };
  const stepIcon = (status: "running" | "done" | "error" | "warning") => status === "running"
    ? <Loader2 size={16} strokeWidth={1.75} /> : status === "error" ? <CircleAlert size={16} strokeWidth={1.75} />
      : status === "warning" ? <TriangleAlert size={16} strokeWidth={1.75} /> : <Check size={16} strokeWidth={1.75} />;
  return <aside className="assistant">
    <div className="assistant-scroll">
      <h2>Trợ lý</h2>
      <div className="current-question">{ask.question || viewed?.question || "Chưa có câu hỏi nào."}</div>
      <section className="steps" aria-live="polite"><h3>Các bước xử lý</h3>
        {ask.steps.length === 0 ? <p className="muted">Các bước sẽ hiện dần khi truy vấn chạy.</p> : <ol>{ask.steps.map((step) => <li key={step.id} className={step.status}>
          <span className="step-icon" aria-hidden>{stepIcon(step.status)}</span>
          <span><strong>{step.label}</strong><small>{step.detail}</small></span>
        </li>)}</ol>}
      </section>
      {ask.stopped && <div className="notice">Đã dừng</div>}
      {ask.error && !ask.stopped && <div className="notice error"><CircleAlert size={16} strokeWidth={1.75} aria-hidden />{ask.error}{ask.retryable && <button type="button" onClick={onRetry}><RotateCcw size={14} strokeWidth={1.75} aria-hidden />Thử lại</button>}</div>}
      <section className="suggestions"><h3>Gợi ý hỏi tiếp</h3>{workspace?.id === "olist" ? SAMPLES.map((sample) => <button type="button" key={sample} onClick={() => { onAsk(sample, parent?.id); setQuestion(""); }} disabled={ask.status === "running"}>{sample}</button>) : <p className="muted">Hãy hỏi về dữ liệu của bạn, ví dụ: tổng theo nhóm, xu hướng theo thời gian, top 10…</p>}</section>
    </div>
    <form className="ask-form" onSubmit={submit}>
      <label htmlFor="question">Câu hỏi tiếp theo</label>
      {parent && <div className="follow-up-chip">Hỏi tiếp từ {parent.id}<button type="button" className="icon-button" aria-label="Bỏ hỏi tiếp" title="Bỏ hỏi tiếp" onClick={() => setDismissedParent(parent.id)}><X size={14} strokeWidth={1.75} /></button></div>}
      <div className="ask-row"><textarea id="question" value={question} maxLength={1000} disabled={ask.status === "running"}
        placeholder={parent ? "Hỏi tiếp về kết quả này…" : workspace?.id === "olist" ? "Ví dụ: Bang nào có nhiều khách hàng nhất?" : "Đặt câu hỏi về dữ liệu của bạn"} onChange={(event) => setQuestion(event.target.value)} onKeyDown={keyDown} rows={2} />
        {ask.status === "running" ? <button type="button" className="stop icon-button" aria-label="Dừng" title="Dừng" onClick={onStop}><Square size={14} strokeWidth={1.75} /></button> : <button type="submit" className="primary icon-button" aria-label="Hỏi" title="Hỏi"><ArrowUp size={16} strokeWidth={1.75} /></button>}
      </div>
      {question.length > 900 && <span className="counter">{question.length}/1000</span>}
    </form>
  </aside>;
}
