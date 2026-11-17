import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent as ReactPointerEvent, Ref } from "react";
import { KeyRound, Minus, Plus } from "lucide-react";

import type { Cardinality, ModelPosition, Relation, TableSchema } from "../api/types";
import { KindIcon } from "./KindIcon";

export const CARD_W = 220;
export const HEADER_H = 32;
export const ROW_H = 24;
export const BORDER = 2;
export const MAX_COLUMNS = 8;
export const GRID = 10;
const COORD_MAX = 20000;
const MARK_OFFSET = 12;

/** Symbols at the two ends of a relation (source side first), the short word and the long label of each cardinality. */
export const CARDINALITY: Record<Cardinality, { ends: [string, string]; symbol: string; word: string; label: string }> = {
  many_to_one: { ends: ["*", "1"], symbol: "*:1", word: "nhiều–một", label: "Nhiều–một (n:1)" },
  one_to_many: { ends: ["1", "*"], symbol: "1:*", word: "một–nhiều", label: "Một–nhiều (1:n)" },
  one_to_one: { ends: ["1", "1"], symbol: "1:1", word: "một–một", label: "Một–một (1:1)" },
  many_to_many: { ends: ["*", "*"], symbol: "*:*", word: "nhiều–nhiều", label: "Nhiều–nhiều (n:n)" },
};

export type Selection = { kind: "table"; name: string } | { kind: "relation"; key: string };
const STAGE_MARGIN = 400;

export interface DiagramHandle { fit: () => void }
export interface Connection { table: string; column: string; ref_table: string; ref_column: string }

export const relationKey = (relation: Relation) => `${relation.table}.${relation.column}>${relation.ref_table}.${relation.ref_column}${relation.columns ? `[${relation.columns.join(",")}>${(relation.ref_columns ?? []).join(",")}]` : ""}`;

/** Tables ordered by number of relations (most connected first), then by name. */
export function orderTables(tables: TableSchema[], relations: Relation[]) {
  const links = (name: string) => relations.filter((relation) => relation.table === name || relation.ref_table === name).length;
  return [...tables].sort((a, b) => links(b.name) - links(a.name) || a.name.localeCompare(b.name));
}

const hasMore = (count: number) => count > MAX_COLUMNS;
export const visibleColumns = (table: TableSchema, expanded: boolean) => expanded ? table.columns : table.columns.slice(0, MAX_COLUMNS);
export const cardHeight = (columns: number, expanded: boolean) => 2 * BORDER + HEADER_H + ((expanded ? columns : Math.min(columns, MAX_COLUMNS)) + (hasMore(columns) ? 1 : 0)) * ROW_H;

const snap = (value: number) => Math.round(value / GRID) * GRID;
const clampCoord = (value: number) => Math.min(COORD_MAX, Math.max(0, value));
const clampZoom = (value: number) => Math.min(1.5, Math.max(0.5, Math.round(value * 100) / 100));
const overlaps = (a: ModelPosition, ah: number, b: ModelPosition, bh: number) => a.x < b.x + CARD_W + 20 && b.x < a.x + CARD_W + 20 && a.y < b.y + bh + 20 && b.y < a.y + ah + 20;

/** Positions for every table: keeps `keep`, and slots the others into a 4-column grid (cell 280 x (card height + 60)), most connected first, skipping occupied cells. */
export function autoLayout(tables: TableSchema[], relations: Relation[], keep: Record<string, ModelPosition> = {}): Record<string, ModelPosition> {
  const result: Record<string, ModelPosition> = {};
  const heights = new Map(tables.map((table) => [table.name, cardHeight(table.columns.length, false)]));
  for (const table of tables) if (keep[table.name]) result[table.name] = keep[table.name];
  const cell = Math.max(0, ...heights.values()) + 60;
  let slot = 0;
  for (const table of orderTables(tables, relations)) {
    if (result[table.name]) continue;
    const height = heights.get(table.name) ?? 0;
    for (;;) {
      const candidate = { x: 40 + (slot % 4) * 280, y: 40 + Math.floor(slot / 4) * cell };
      slot += 1;
      if (!tables.some((other) => other.name !== table.name && result[other.name] && overlaps(candidate, height, result[other.name], heights.get(other.name) ?? 0))) { result[table.name] = candidate; break; }
    }
  }
  return result;
}

interface End { x: number; dir: 1 | -1 }
/** Cubic Bézier between two row anchors; ends on the facing card edges, or both on the right edges when the cards overlap horizontally. */
function route(from: ModelPosition, fromY: number, to: ModelPosition, toY: number) {
  let source: End; let target: End;
  if (from.x + CARD_W <= to.x) { source = { x: from.x + CARD_W, dir: 1 }; target = { x: to.x, dir: -1 }; }
  else if (to.x + CARD_W <= from.x) { source = { x: from.x, dir: -1 }; target = { x: to.x + CARD_W, dir: 1 }; }
  else { source = { x: from.x + CARD_W, dir: 1 }; target = { x: to.x + CARD_W, dir: 1 }; }
  const reach = Math.max(40, Math.abs(target.x - source.x) / 2);
  const d = `M ${source.x} ${fromY} C ${source.x + source.dir * reach} ${fromY}, ${target.x + target.dir * reach} ${toY}, ${target.x} ${toY}`;
  return { d, from: { x: source.x + source.dir * MARK_OFFSET, y: fromY }, to: { x: target.x + target.dir * MARK_OFFSET, y: toY } };
}

interface DiagramProps {
  tables: TableSchema[];
  relations: Relation[];
  positions: Record<string, ModelPosition>;
  selection: Selection | null;
  canEdit: boolean;
  onSelect: (selection: Selection | null) => void;
  onMove: (table: string, position: ModelPosition) => void;
  onEditRelation: (relation: Relation) => void;
  onConnect: (connection: Connection) => void;
  ref?: Ref<DiagramHandle>;
}

export function RelationDiagram({ tables, relations, positions, selection, canEdit, onSelect, onMove, onEditRelation, onConnect, ref }: DiagramProps) {
  const [zoom, setZoom] = useState(1);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [drag, setDrag] = useState<{ name: string; dx: number; dy: number } | null>(null);
  const dragRef = useRef<{ name: string; startX: number; startY: number; origin: ModelPosition } | null>(null);
  const [link, setLink] = useState<{ table: string; column: string; x: number; y: number } | null>(null);
  const linkRef = useRef(link);
  const [hover, setHover] = useState<string | null>(null);
  const [viewport, setViewport] = useState({ width: 0, height: 0 });
  const scroller = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const pendingScroll = useRef<{ left: number; top: number } | null>(null);

  const place = (name: string): ModelPosition => {
    const base = positions[name] ?? { x: 0, y: 0 };
    return drag?.name === name ? { x: base.x + drag.dx, y: base.y + drag.dy } : base;
  };
  const byName = new Map(tables.map((table) => [table.name, table]));
  const rowY = (name: string, column: string, at: ModelPosition) => {
    const table = byName.get(name);
    const index = table ? visibleColumns(table, !!expanded[name]).findIndex((item) => item.name === column) : -1;
    return index < 0 ? at.y + BORDER + HEADER_H / 2 : at.y + BORDER + HEADER_H + index * ROW_H + ROW_H / 2;
  };
  const extent = tables.reduce((box, table) => {
    const at = positions[table.name] ?? { x: 0, y: 0 };
    return { right: Math.max(box.right, at.x + CARD_W), bottom: Math.max(box.bottom, at.y + cardHeight(table.columns.length, !!expanded[table.name])) };
  }, { right: 0, bottom: 0 });
  // The dotted stage always covers the visible frame (even zoomed out) and reaches 400px past the outermost table.
  const stageW = Math.max(Math.ceil(viewport.width / zoom), extent.right + STAGE_MARGIN);
  const stageH = Math.max(Math.ceil(viewport.height / zoom), extent.bottom + STAGE_MARGIN);

  useLayoutEffect(() => {
    const element = scroller.current;
    if (!element) return undefined;
    const measure = () => setViewport((current) => current.width === element.clientWidth && current.height === element.clientHeight ? current : { width: element.clientWidth, height: element.clientHeight });
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    const element = scroller.current;
    if (!element) return undefined;
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey) return;
      event.preventDefault();
      setZoom((value) => clampZoom(value + (event.deltaY < 0 ? 0.1 : -0.1)));
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, []);
  useLayoutEffect(() => {
    const target = pendingScroll.current; const element = scroller.current;
    if (!target || !element) return;
    pendingScroll.current = null;
    element.scrollLeft = target.left; element.scrollTop = target.top;
  }, [zoom]);
  useImperativeHandle(ref, () => ({
    fit: () => {
      const element = scroller.current;
      if (!element || tables.length === 0 || element.clientWidth === 0 || element.clientHeight === 0) { setZoom(1); return; }
      let left = Infinity; let top = Infinity; let right = 0; let bottom = 0;
      for (const table of tables) {
        const at = positions[table.name] ?? { x: 0, y: 0 };
        left = Math.min(left, at.x); top = Math.min(top, at.y);
        right = Math.max(right, at.x + CARD_W); bottom = Math.max(bottom, at.y + cardHeight(table.columns.length, !!expanded[table.name]));
      }
      const next = clampZoom(Math.min((element.clientWidth - 40) / (right - left), (element.clientHeight - 40) / (bottom - top)));
      pendingScroll.current = { left: Math.max(0, (left - 20) * next), top: Math.max(0, (top - 20) * next) };
      setZoom(next);
    },
  }));

  // While a column is being dragged the cursor drives the dashed line; releasing anywhere but on a column cancels.
  const toCanvas = (clientX: number, clientY: number) => {
    const rect = stage.current?.getBoundingClientRect();
    return { x: (clientX - (rect?.left ?? 0)) / zoom, y: (clientY - (rect?.top ?? 0)) / zoom };
  };
  const dragging = link !== null;
  useEffect(() => {
    if (!dragging) return undefined;
    const move = (event: PointerEvent) => { const rect = stage.current?.getBoundingClientRect(); const point = { x: (event.clientX - (rect?.left ?? 0)) / zoom, y: (event.clientY - (rect?.top ?? 0)) / zoom }; setLink((current) => current && { ...current, ...point }); };
    const cancel = () => { linkRef.current = null; setLink(null); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", cancel);
    window.addEventListener("pointercancel", cancel);
    return () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", cancel); window.removeEventListener("pointercancel", cancel); };
  }, [dragging, zoom]);

  const startDrag = (event: ReactPointerEvent<HTMLElement>, name: string) => {
    if (event.button > 0) return;
    try { event.currentTarget.setPointerCapture?.(event.pointerId); } catch { /* synthetic pointers have no capture */ }
    dragRef.current = { name, startX: event.clientX, startY: event.clientY, origin: positions[name] ?? { x: 0, y: 0 } };
    onSelect({ kind: "table", name });
  };
  const moveDrag = (event: ReactPointerEvent<HTMLElement>, name: string) => {
    const state = dragRef.current;
    if (!state || state.name !== name) return;
    setDrag({ name, dx: (event.clientX - state.startX) / zoom, dy: (event.clientY - state.startY) / zoom });
  };
  const endDrag = (event: ReactPointerEvent<HTMLElement>, name: string) => {
    const state = dragRef.current;
    if (!state || state.name !== name) return;
    dragRef.current = null; setDrag(null);
    const dx = (event.clientX - state.startX) / zoom; const dy = (event.clientY - state.startY) / zoom;
    if (dx || dy) onMove(name, { x: clampCoord(snap(state.origin.x + dx)), y: clampCoord(snap(state.origin.y + dy)) });
  };
  const keyMove = (event: KeyboardEvent<HTMLElement>, name: string) => {
    const delta = ({ ArrowLeft: [-GRID, 0], ArrowRight: [GRID, 0], ArrowUp: [0, -GRID], ArrowDown: [0, GRID] } as Record<string, [number, number]>)[event.key];
    if (delta) { event.preventDefault(); const at = positions[name] ?? { x: 0, y: 0 }; onMove(name, { x: clampCoord(snap(at.x + delta[0])), y: clampCoord(snap(at.y + delta[1])) }); }
    else if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect({ kind: "table", name }); }
  };
  const startLink = (event: ReactPointerEvent<HTMLElement>, table: string, column: string) => {
    if (!canEdit || event.button > 0) return;
    try { event.currentTarget.releasePointerCapture?.(event.pointerId); } catch { /* not captured */ }
    const point = toCanvas(event.clientX, event.clientY);
    const next = { table, column, ...point };
    linkRef.current = next; setLink(next);
  };
  const dropLink = (table: string, column: string) => {
    const current = linkRef.current;
    if (!current) return;
    linkRef.current = null; setLink(null);
    if (current.table !== table) onConnect({ table: current.table, column: current.column, ref_table: table, ref_column: column });
  };

  const drawn = relations.flatMap((relation) => {
    const from = byName.get(relation.table); const to = byName.get(relation.ref_table);
    if (!from || !to) return [];
    const fromAt = place(relation.table); const toAt = place(relation.ref_table);
    const geometry = route(fromAt, rowY(relation.table, relation.column, fromAt), toAt, rowY(relation.ref_table, relation.ref_column, toAt));
    return [{ relation, key: relationKey(relation), geometry }];
  });
  const draft = (() => {
    if (!link) return "";
    const at = place(link.table); const y = rowY(link.table, link.column, at);
    const x = link.x >= at.x + CARD_W / 2 ? at.x + CARD_W : at.x;
    return `M ${x} ${y} L ${link.x} ${link.y}`;
  })();
  const activeKey = selection?.kind === "relation" ? selection.key : null;
  const percent = Math.round(zoom * 100);

  return <div className="model-canvas-wrap">
    <div className={dragging ? "model-canvas linking" : "model-canvas"} ref={scroller} aria-label="Sơ đồ quan hệ" role="region">
      <div className="model-stage-size" style={{ width: stageW * zoom, height: stageH * zoom }}>
        <div className="model-stage" ref={stage} data-zoom={zoom} style={{ width: stageW, height: stageH, transform: `scale(${zoom})` }} onClick={() => onSelect(null)}>
          <svg className="relation-lines" width={stageW} height={stageH} aria-label="Các quan hệ">
            {drawn.map(({ relation, key, geometry }) => {
              const ends = CARDINALITY[relation.cardinality]?.ends ?? ["*", "1"];
              const title = `${relation.table}.${relation.column} → ${relation.ref_table}.${relation.ref_column} · ${CARDINALITY[relation.cardinality]?.word ?? ""}`;
              const state = [relation.origin === "user" ? "user" : "auto", key === activeKey ? "active" : "", key === hover ? "hover" : ""].filter(Boolean).join(" ");
              return <g key={key} className={`relation-link ${state}`} data-relation={key} role="button" tabIndex={0} aria-label={title}
                onClick={(event) => { event.stopPropagation(); onSelect({ kind: "relation", key }); }}
                onDoubleClick={(event) => { event.stopPropagation(); if (canEdit && !relation.columns) onEditRelation(relation); }}
                onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect({ kind: "relation", key }); if (event.key === "Enter" && canEdit && !relation.columns) onEditRelation(relation); } }}
                onPointerEnter={() => setHover(key)} onPointerLeave={() => setHover(null)}>
                <title>{title}</title>
                <path className="relation-hit" d={geometry.d} fill="none" />
                <path className="relation-line" d={geometry.d} fill="none" />
                {([["from", geometry.from, ends[0]], ["to", geometry.to, ends[1]]] as const).map(([end, point, symbol]) => <g className="relation-mark" data-end={end} key={end} transform={`translate(${point.x} ${point.y})`}>
                  <circle r={8} /><text textAnchor="middle" dominantBaseline="central">{symbol}</text>
                </g>)}
              </g>;
            })}
            {draft && <path className="relation-draft" d={draft} fill="none" />}
          </svg>
          {tables.map((table) => {
            const at = place(table.name);
            const open = !!expanded[table.name];
            const shown = visibleColumns(table, open);
            const selected = selection?.kind === "table" && selection.name === table.name;
            return <article key={table.name} data-table-card={table.name} role="group" aria-label={`Bảng ${table.name}`}
              className={selected ? "model-card selected" : "model-card"} style={{ transform: `translate(${at.x}px, ${at.y}px)` }}
              onClick={(event) => { event.stopPropagation(); onSelect({ kind: "table", name: table.name }); }}>
              <div className="model-card-head" role="button" tabIndex={0} aria-label={`Kéo bảng ${table.name}`} aria-pressed={selected}
                onPointerDown={(event) => startDrag(event, table.name)} onPointerMove={(event) => moveDrag(event, table.name)}
                onPointerUp={(event) => endDrag(event, table.name)} onPointerCancel={() => { dragRef.current = null; setDrag(null); }}
                onKeyDown={(event) => keyMove(event, table.name)}><strong>{table.name}</strong></div>
              <ul>
                {shown.map((column) => <li key={column.name} className="model-col" data-table={table.name} data-column={column.name}
                  onPointerDown={(event) => startLink(event, table.name, column.name)} onPointerUp={() => dropLink(table.name, column.name)}>
                  {table.primary_key.includes(column.name) ? <KeyRound size={12} strokeWidth={1.75} aria-label="Khóa chính" /> : <span className="model-col-gap" aria-hidden />}
                  <KindIcon kind={column.kind} /><span className="model-col-name">{column.name}</span>
                </li>)}
                {hasMore(table.columns.length) && <li className="model-col-more"><button type="button" onClick={(event) => { event.stopPropagation(); setExpanded((value) => ({ ...value, [table.name]: !open })); }}>
                  {open ? "Thu gọn" : `Hiện thêm ${table.columns.length - MAX_COLUMNS} cột`}</button></li>}
              </ul>
            </article>;
          })}
        </div>
      </div>
    </div>
    <div className="model-zoom" role="group" aria-label="Thu phóng">
      <button type="button" aria-label="Thu nhỏ" disabled={zoom <= 0.5} onClick={() => setZoom((value) => clampZoom(value - 0.1))}><Minus size={14} strokeWidth={1.75} aria-hidden /></button>
      <span aria-live="polite">{percent}%</span>
      <button type="button" aria-label="Phóng to" disabled={zoom >= 1.5} onClick={() => setZoom((value) => clampZoom(value + 0.1))}><Plus size={14} strokeWidth={1.75} aria-hidden /></button>
    </div>
    <div className="model-key" aria-hidden><span><i className="key-user" />Người dùng tạo</span><span><i className="key-auto" />Tự động</span></div>
  </div>;
}
