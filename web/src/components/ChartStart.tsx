import { Sparkles } from "lucide-react";

import type { TableSchema } from "../api/types";
import { canBuild, CHART_GROUPS, CHART_TYPES, type ChartKind } from "../chart/chartTypes";
import { ChartGlyph } from "./ChartGlyph";

/** T50c: start page of the manual chart flow (a hint for the assistant, then the chart types by group). */
export function ChartStart({ tables, onPick }: { tables: TableSchema[]; onPick: (kind: ChartKind) => void }) {
  // A kind is open when at least one table of the workspace can draw it.
  const reason = (kind: ChartKind): string | null => {
    if (tables.some((table) => canBuild(kind, table.columns).ok)) return null;
    const result = tables[0] ? canBuild(kind, tables[0].columns) : { ok: false as const, reason: "Workspace chưa có bảng" };
    return result.ok ? "Workspace chưa có bảng" : result.reason;
  };
  return <section className="chart-start" aria-label="Tạo biểu đồ">
    <p className="chart-start-hint"><Sparkles size={16} strokeWidth={1.75} aria-hidden />Đặt câu hỏi cho trợ lý ở khung bên phải: trợ lý có thể gợi ý ý tưởng, giải thích và biến đổi dữ liệu, vẽ biểu đồ cho bạn.</p>
    <div className="chart-start-divider"><span>hoặc tự tạo biểu đồ</span></div>
    <div className="chart-start-groups">
      {CHART_GROUPS.map((group) => <div className="chart-start-group" role="group" aria-label={group.label} key={group.label}>
        <h3>{group.label}</h3>
        <ul>{group.kinds.map((kind) => {
          const why = reason(kind);
          return <li key={kind}>
            <button type="button" className="chart-kind-button" aria-disabled={why !== null ? true : undefined} title={why ?? CHART_TYPES[kind].label}
              onClick={() => { if (why === null) onPick(kind); }}>
              <ChartGlyph kind={kind} size={28} /><span>{CHART_TYPES[kind].label}</span>
            </button>
          </li>;
        })}</ul>
      </div>)}
    </div>
  </section>;
}
