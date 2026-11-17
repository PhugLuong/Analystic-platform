import { Info } from "lucide-react";

import type { InsightParts } from "../api/types";

/** Structured analyst insight (T53c): conclusion, findings, note and a clearly labelled hypothesis. */
export function InsightView({ parts }: { parts: InsightParts }) {
  return <div className="insight-view answer-bubble" data-testid="insight-view">
    <p className="insight-conclusion">{parts.ket_luan}</p>
    {parts.phat_hien.length > 0 && <ul className="insight-findings">{parts.phat_hien.map((item, index) => <li key={`${index}:${item}`}>{item}</li>)}</ul>}
    {parts.luu_y && <p className="insight-note"><Info size={14} strokeWidth={1.75} aria-hidden /><span>Lưu ý: {parts.luu_y}</span></p>}
    {parts.gia_thuyet && <div className="insight-hypothesis"><strong>Giả thuyết (cần kiểm chứng):</strong> {parts.gia_thuyet}</div>}
  </div>;
}
