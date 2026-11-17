import type { CSSProperties, ReactNode } from "react";

import type { ChartKind } from "../chart/chartTypes";

const AXIS: CSSProperties = { stroke: "var(--muted)", fill: "none", strokeWidth: 1, strokeLinecap: "round", strokeLinejoin: "round" };
const SOFT_COLOR = "color-mix(in srgb, var(--accent) 35%, var(--surface))";
const FILL: CSSProperties = { fill: "var(--accent)", stroke: "none" };
const SOFT: CSSProperties = { fill: SOFT_COLOR, stroke: "none" };
const LINE: CSSProperties = { stroke: "var(--accent)", fill: "none", strokeWidth: 1.6, strokeLinecap: "round", strokeLinejoin: "round" };
const SOFT_LINE: CSSProperties = { ...LINE, stroke: SOFT_COLOR };

const axes = <path d="M4 4V24H24" style={AXIS} />;

function Dots({ points, style = FILL }: { points: Array<[number, number]>; style?: CSSProperties }) {
  return <>{points.map(([cx, cy]) => <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r={1.7} style={style} />)}</>;
}

const GLYPHS: Record<ChartKind, ReactNode> = {
  barV: <>{axes}<rect x="7" y="14" width="3.5" height="10" style={SOFT} /><rect x="12.5" y="8" width="3.5" height="16" style={FILL} /><rect x="18" y="12" width="3.5" height="12" style={SOFT} /></>,
  barH: <>{axes}<rect x="4" y="6" width="16" height="3.5" style={FILL} /><rect x="4" y="12" width="11" height="3.5" style={SOFT} /><rect x="4" y="18" width="14" height="3.5" style={SOFT} /></>,
  stackedBar: <>{axes}<rect x="7" y="15" width="5" height="9" style={FILL} /><rect x="7" y="9" width="5" height="6" style={SOFT} /><rect x="15" y="12" width="5" height="12" style={FILL} /><rect x="15" y="6" width="5" height="6" style={SOFT} /></>,
  groupedBar: <>{axes}<rect x="6" y="13" width="3" height="11" style={FILL} /><rect x="9.5" y="9" width="3" height="15" style={SOFT} /><rect x="16" y="10" width="3" height="14" style={FILL} /><rect x="19.5" y="15" width="3" height="9" style={SOFT} /></>,
  line: <>{axes}<polyline points="6,19 11,13 16,16 22,7" style={LINE} /></>,
  area: <>{axes}<polygon points="6,24 6,17 11,12 16,15 22,8 22,24" style={SOFT} /><polyline points="6,17 11,12 16,15 22,8" style={LINE} /></>,
  scatter: <>{axes}<Dots points={[[8, 19], [11, 14], [14, 17], [16, 10], [19, 13], [22, 7]]} /></>,
  pie: <><circle cx="14" cy="14" r="9" style={SOFT} /><path d="M14 14V5A9 9 0 0 1 22.5 17Z" style={FILL} /><circle cx="14" cy="14" r="9" style={AXIS} /></>,
  heatmap: <>{[0, 1, 2].flatMap((row) => [0, 1, 2].map((col) => (
    <rect key={`${row}-${col}`} x={5 + col * 6} y={5 + row * 6} width="5" height="5" rx="1"
      style={{ fill: "var(--accent)", stroke: "none", opacity: [0.2, 0.55, 0.9, 0.6, 0.9, 0.3, 0.85, 0.35, 0.55][row * 3 + col] }} />
  )))}</>,
  histogram: <>{axes}<rect x="6" y="17" width="3.2" height="7" style={SOFT} /><rect x="9.4" y="11" width="3.2" height="13" style={FILL} /><rect x="12.8" y="6" width="3.2" height="18" style={FILL} /><rect x="16.2" y="12" width="3.2" height="12" style={SOFT} /><rect x="19.6" y="19" width="3.2" height="5" style={SOFT} /></>,
  boxplot: <>{axes}<path d="M14 5V9M14 19V23M10 5H18M10 23H18" style={AXIS} /><rect x="9" y="9" width="10" height="10" style={SOFT} /><path d="M9 14H19" style={LINE} /></>,
  kpi: <><text x="14" y="18" textAnchor="middle" style={{ fill: "var(--accent)", fontSize: 13, fontWeight: 700 }}>12</text><path d="M7 22H21" style={LINE} /></>,
  table: <><rect x="4" y="6" width="20" height="16" rx="1.5" style={AXIS} /><path d="M4 11H24M4 16.5H24M12 6V22" style={AXIS} /><rect x="4.5" y="6.5" width="19" height="4" style={SOFT} /></>,
  lollipop: <>{axes}<path d="M8 24V13M14 24V8M20 24V15" style={LINE} /><circle cx="8" cy="13" r="2.2" style={FILL} /><circle cx="14" cy="8" r="2.2" style={FILL} /><circle cx="20" cy="15" r="2.2" style={FILL} /></>,
  strip: <>{axes}<Dots points={[[8, 11], [10, 15], [8, 19], [11, 21]]} /><Dots style={SOFT} points={[[17, 7], [19, 10], [16, 13], [20, 16], [17, 18]]} /></>,
  regression: <>{axes}<Dots points={[[8, 20], [11, 17], [13, 18], [16, 12], [19, 13], [22, 8]]} /><path d="M6 21L24 7" style={LINE} /></>,
  density: <>{axes}<path d="M5 24C9 24 10 7 14 7S19 24 23 24Z" style={SOFT} /><path d="M5 24C9 24 10 7 14 7S19 24 23 24" style={LINE} /><path d="M9 24C13 24 15 14 18 14S22 24 24 24" style={SOFT_LINE} /></>,
};

/** Hand-drawn 28x28 chart pictogram; colours come from theme tokens, the label sits next to it (T50b). */
export function ChartGlyph({ kind, size = 28 }: { kind: ChartKind; size?: number }) {
  return <svg className="chart-glyph" data-kind={kind} viewBox="0 0 28 28" width={size} height={size} aria-hidden="true" focusable="false">{GLYPHS[kind]}</svg>;
}
