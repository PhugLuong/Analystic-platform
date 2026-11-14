import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { KeyRound, Network } from "lucide-react";

import type { WorkspaceSchema } from "../api/types";
import { formatNumber } from "../format";

/** Tables ordered by number of relations (most connected first), then by name. */
export function orderTables(schema: WorkspaceSchema) {
  const links = (name: string) => schema.foreign_keys.filter((key) => key.table === name || key.ref_table === name).length;
  return [...schema.tables].sort((a, b) => links(b.name) - links(a.name) || a.name.localeCompare(b.name));
}

type Box = { left: number; top: number; width: number; height: number };
type Point = { x: number; y: number };

const sameBoxes = (a: Record<string, Box>, b: Record<string, Box>) => {
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => b[key] && a[key].left === b[key].left && a[key].top === b[key].top && a[key].width === b[key].width && a[key].height === b[key].height);
};
const center = (box: Box): Point => ({ x: box.left + box.width / 2, y: box.top + box.height / 2 });
/** Whether the open segment crosses the interior of a box (zero-size boxes never block). */
function crosses(from: Point, to: Point, box: Box): boolean {
  const right = box.left + box.width; const bottom = box.top + box.height;
  if (box.width <= 0 || box.height <= 0) return false;
  for (let step = 1; step < 20; step += 1) {
    const x = from.x + ((to.x - from.x) * step) / 20; const y = from.y + ((to.y - from.y) * step) / 20;
    if (x > box.left && x < right && y > box.top && y < bottom) return true;
  }
  return false;
}

/** Edge-to-edge connector between two boxes; routes under the row when a straight line would cross another box. */
export function connector(from: Box, to: Box, others: Box[]): Point[] {
  const a = center(from); const b = center(to);
  const horizontal = Math.abs(b.x - a.x) * from.height >= Math.abs(b.y - a.y) * from.width;
  const start: Point = horizontal ? { x: b.x >= a.x ? from.left + from.width : from.left, y: a.y } : { x: a.x, y: b.y >= a.y ? from.top + from.height : from.top };
  const end: Point = horizontal ? { x: b.x >= a.x ? to.left : to.left + to.width, y: b.y } : { x: b.x, y: b.y >= a.y ? to.top : to.top + to.height };
  if (!others.some((box) => crosses(start, end, box))) return [start, end];
  const bottom = Math.max(from.top + from.height, to.top + to.height);
  const lane = bottom + 14;
  return [{ x: a.x, y: from.top + from.height }, { x: a.x, y: lane }, { x: b.x, y: lane }, { x: b.x, y: to.top + to.height }];
}

/** Two boxes are on different rows when their vertical extents do not overlap. */
export const differentRows = (a: Box, b: Box) => a.height > 0 && b.height > 0 && (a.top >= b.top + b.height || b.top >= a.top + a.height);

/** SVG path `d` for a relation: a cubic Bézier from the bottom-centre of the upper box to the top-centre of the lower box when the boxes sit on different rows; the edge-to-edge connector (straight or routed under the row) otherwise. */
export function relationPath(from: Box, to: Box, others: Box[] = []): string {
  if (differentRows(from, to)) {
    const [upper, lower] = from.top < to.top ? [from, to] : [to, from];
    const start: Point = { x: upper.left + upper.width / 2, y: upper.top + upper.height };
    const end: Point = { x: lower.left + lower.width / 2, y: lower.top };
    const middle = (start.y + end.y) / 2;
    return `M ${start.x} ${start.y} C ${start.x} ${middle}, ${end.x} ${middle}, ${end.x} ${end.y}`;
  }
  return connector(from, to, others).map((point, index) => `${index === 0 ? "M" : "L"} ${point.x} ${point.y}`).join(" ");
}

export function RelationDiagram({ schema, selected, onSelect }: { schema: WorkspaceSchema; selected?: string; onSelect: (table: string) => void }) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const ordered = useMemo(() => orderTables(schema), [schema]);
  const root = useRef<HTMLElement>(null);
  const boxRefs = useRef(new Map<string, HTMLElement>());
  const [boxes, setBoxes] = useState<Record<string, Box>>({});
  // Measure the rendered cards after layout and again whenever the diagram is resized, so connectors always end on card edges.
  useLayoutEffect(() => {
    const container = root.current;
    if (!container) return undefined;
    const measure = () => {
      const base = container.getBoundingClientRect();
      const next: Record<string, Box> = {};
      for (const [name, element] of boxRefs.current) {
        const rect = element.getBoundingClientRect();
        next[name] = { left: rect.left - base.left, top: rect.top - base.top, width: rect.width, height: rect.height };
      }
      setBoxes((current) => sameBoxes(current, next) ? current : next);
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(container);
    window.addEventListener("resize", measure);
    return () => { observer?.disconnect(); window.removeEventListener("resize", measure); };
  }, [ordered, expanded]);
  const links = schema.foreign_keys.flatMap((key) => {
    const from = boxes[key.table]; const to = boxes[key.ref_table];
    if (!from || !to || key.table === key.ref_table) return [];
    const others = Object.entries(boxes).filter(([name]) => name !== key.table && name !== key.ref_table).map(([, box]) => box);
    return [{ key, points: connector(from, to, others), curve: differentRows(from, to) ? relationPath(from, to) : "" }];
  });
  return <section className="relation-diagram" aria-label="Sơ đồ quan hệ" ref={root}>
    {schema.foreign_keys.length === 0 && <><p>Chưa nhận diện được quan hệ giữa các bảng</p><p className="relation-hint">Quan hệ được suy tự động khi nạp dữ liệu.</p></>}
    <svg className="relation-lines" aria-label="Các quan hệ">
      {links.map(({ key, points, curve }) => {
        const active = selected && (key.table === selected || key.ref_table === selected) ? "active" : undefined;
        if (curve) return <path className={active} fill="none" key={`${key.table}.${key.column}`} d={curve}><title>{key.column}</title></path>;
        return points.length === 2
          ? <line className={active} key={`${key.table}.${key.column}`} x1={points[0].x} y1={points[0].y} x2={points[1].x} y2={points[1].y}><title>{key.column}</title></line>
          : <polyline className={active} fill="none" key={`${key.table}.${key.column}`} points={points.map((point) => `${point.x},${point.y}`).join(" ")}><title>{key.column}</title></polyline>;
      })}
    </svg>
    <div className="relation-grid">{ordered.map((table) => { const linked = new Set(schema.foreign_keys.filter((key) => key.table === table.name).map((key) => key.column)); const visible = expanded[table.name] ? table.columns : table.columns.filter((column) => table.primary_key.includes(column.name) || linked.has(column.name)); return <article data-table-box ref={(element) => { if (element) boxRefs.current.set(table.name, element); else boxRefs.current.delete(table.name); }} className={table.name === selected ? "relation-box selected" : "relation-box"} key={table.name}>
      <button type="button" className="relation-title" aria-pressed={table.name === selected} onClick={() => onSelect(table.name)}><strong>{table.name}</strong><span>{formatNumber(table.row_count)} dòng</span></button>
      <ul>{visible.map((column) => <li key={column.name}>{table.primary_key.includes(column.name) ? <KeyRound size={12} strokeWidth={1.75} aria-label="Khóa chính" /> : linked.has(column.name) ? <Network size={12} strokeWidth={1.75} aria-label="Khóa ngoại" /> : null}{column.name}</li>)}</ul>
      {visible.length < table.columns.length && <button type="button" onClick={() => setExpanded((value) => ({ ...value, [table.name]: true }))}>Hiện mọi cột</button>}
    </article>; })}</div>
  </section>;
}
