import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Code2, Download, ImageDown, SlidersHorizontal, SquarePlus } from "lucide-react";

import type { Column } from "../api/types";
import { canBuild, CHART_TYPES, switchKind, type ChartEncoding, type ChartKind } from "../chart/chartTypes";

export function ChartToolbar({ columns, rows, encoding, onEncoding, customizing, onToggleCustomizing, sqlOpen, onToggleSql, pageReady, added, onAdd, onPng, onCsv }: {
  columns: Column[];
  rows: unknown[][];
  encoding: ChartEncoding;
  onEncoding: (value: ChartEncoding) => void;
  customizing: boolean;
  onToggleCustomizing: () => void;
  sqlOpen: boolean;
  onToggleSql: () => void;
  pageReady: boolean;
  added: boolean;
  onAdd: () => void;
  onPng?: () => void;
  onCsv: () => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menuOpen) return;
    const key = (event: KeyboardEvent) => { if (event.key === "Escape") setMenuOpen(false); };
    const outside = (event: MouseEvent) => { if (root.current && !root.current.contains(event.target as Node)) setMenuOpen(false); };
    document.addEventListener("keydown", key); document.addEventListener("mousedown", outside);
    return () => { document.removeEventListener("keydown", key); document.removeEventListener("mousedown", outside); };
  }, [menuOpen]);
  const CurrentIcon = CHART_TYPES[encoding.chartKind].icon;
  const addLabel = added ? "Đã có trên Tổng quan" : "Thêm vào Tổng quan";
  return <div className="chart-toolbar" role="toolbar" aria-label="Công cụ biểu đồ">
    <div className="toolbar-left">
      <div className="chart-type-control" ref={root}>
        <button type="button" className="chart-type-button" aria-label="Loại biểu đồ" title={`Loại biểu đồ: ${CHART_TYPES[encoding.chartKind].label}`} aria-haspopup="menu" aria-expanded={menuOpen} onClick={() => setMenuOpen((value) => !value)}>
          <CurrentIcon size={16} strokeWidth={1.75} aria-hidden /><ChevronDown size={14} strokeWidth={1.75} aria-hidden />
        </button>
        {menuOpen && <div className="chart-type-menu" role="menu" aria-label="Loại biểu đồ">
          {(Object.entries(CHART_TYPES) as Array<[ChartKind, (typeof CHART_TYPES)[ChartKind]]>).map(([kind, item]) => {
            const result = canBuild(kind, columns); const Icon = item.icon;
            return <button type="button" role="menuitem" key={kind} className={encoding.chartKind === kind ? "active" : ""} disabled={!result.ok} title={result.ok ? item.label : result.reason}
              onClick={() => { onEncoding(switchKind(encoding, kind, columns, rows)); setMenuOpen(false); }}>
              <Icon size={16} strokeWidth={1.75} aria-hidden />{item.label}
            </button>;
          })}
        </div>}
      </div>
      <button type="button" className="customize-chart" aria-label="Tùy chỉnh biểu đồ" title="Tùy chỉnh biểu đồ" aria-expanded={customizing} onClick={onToggleCustomizing}>
        <SlidersHorizontal size={14} strokeWidth={1.75} aria-hidden />Tùy chỉnh
      </button>
    </div>
    <div className="toolbar-right">
      <button className={sqlOpen ? "icon-button active" : "icon-button"} type="button" aria-label="SQL" title="SQL" aria-expanded={sqlOpen} onClick={onToggleSql}><Code2 size={16} strokeWidth={1.75} /></button>
      <button className="icon-button" type="button" aria-label={addLabel} title={added ? addLabel : pageReady ? addLabel : "Đang tải Tổng quan…"} disabled={added || !pageReady} onClick={onAdd}>{added ? <Check size={16} strokeWidth={1.75} /> : <SquarePlus size={16} strokeWidth={1.75} />}</button>
      {onPng && <button className="icon-button" type="button" aria-label="Tải PNG" title="Tải PNG" onClick={onPng}><ImageDown size={16} strokeWidth={1.75} /></button>}
      <button className="icon-button" type="button" aria-label="Tải CSV" title="Tải CSV" onClick={onCsv}><Download size={16} strokeWidth={1.75} /></button>
    </div>
  </div>;
}
