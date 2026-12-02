import { useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { GripVertical } from "lucide-react";

import type { PageCard } from "../api/types";
import type { VegaLiteSpec } from "../chart/buildSpec";
import { chartTitle } from "../chart/title";
import { COLS, GAP, ROW_HEIGHT, MIN_H, MIN_W, autoPlace, boardRows, layoutAfter, type Placed, type Rect } from "../page/grid";
import { ChartView } from "./ChartView";
import { Kpi, useCardModel } from "./PageNotebook";
import { DataTable } from "./ResultParts";

/** Width used before the board is measured (and in tests, where nothing has a size). */
export const FALLBACK_WIDTH = 1200;
const TILE_CHROME = 64;

type Mode = "move" | "e" | "s" | "se";
type Drag = { id: string; mode: Mode; dx: number; dy: number; origin: Placed; preview: Placed[] };

type Props = {
  items: PageCard[];
  edit: boolean;
  onCommit: (placed: Placed[]) => void;
  onChartReady: () => void;
};

const same = (a: Rect, b: Rect) => a.x === b.x && a.y === b.y && a.w === b.w && a.h === b.h;

export function PageLayout({ items, edit, onCommit, onChartReady }: Props) {
  const board = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(FALLBACK_WIDTH);
  const [drag, setDrag] = useState<Drag | null>(null);
  const cleanup = useRef<() => void>(() => undefined);
  const placed = useMemo(() => autoPlace(items), [items]);
  const cell = Math.max(8, (width - GAP * (COLS - 1)) / COLS);
  const unitX = cell + GAP;
  const unitY = ROW_HEIGHT + GAP;
  const box = (rect: Rect) => ({ left: rect.x * unitX, top: rect.y * unitY, width: rect.w * unitX - GAP, height: rect.h * unitY - GAP });

  useEffect(() => {
    const node = board.current;
    if (!node || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver((entries) => {
      const next = Math.round(entries[entries.length - 1]?.contentRect.width ?? 0);
      if (next > 0) setWidth(next);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  useEffect(() => () => cleanup.current(), []);

  const start = (event: ReactPointerEvent<HTMLElement>, id: string, mode: Mode) => {
    const origin = placed.find((item) => item.id === id);
    if (!edit || !origin || event.button > 0) return;
    event.preventDefault();
    cleanup.current();
    const startX = event.clientX;
    const startY = event.clientY;
    let latest: Drag = { id, mode, dx: 0, dy: 0, origin, preview: placed };
    const target = (dx: number, dy: number): Rect => {
      const cols = Math.round(dx / unitX);
      const rows = Math.round(dy / unitY);
      if (mode === "move") return { ...origin, x: origin.x + cols, y: origin.y + rows };
      return { ...origin, w: mode === "s" ? origin.w : origin.w + cols, h: mode === "e" ? origin.h : origin.h + rows };
    };
    const onMove = (moved: PointerEvent) => {
      const dx = moved.clientX - startX;
      const dy = moved.clientY - startY;
      latest = { id, mode, dx, dy, origin, preview: layoutAfter(placed, id, target(dx, dy)) };
      setDrag(latest);
    };
    const stop = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      cleanup.current = () => undefined;
    };
    const onUp = () => {
      stop();
      setDrag(null);
      if (latest.preview.some((item, index) => !same(item, placed[index]))) onCommit(latest.preview);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    cleanup.current = stop;
  };

  const keyboard = (event: ReactKeyboardEvent<HTMLElement>, id: string) => {
    const origin = placed.find((item) => item.id === id);
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
    if (!edit || !origin || !step) return;
    event.preventDefault();
    const next = event.shiftKey ? { ...origin, w: origin.w + step[0], h: origin.h + step[1] } : { ...origin, x: origin.x + step[0], y: origin.y + step[1] };
    const result = layoutAfter(placed, id, next);
    if (result.some((item, index) => !same(item, placed[index]))) onCommit(result);
  };

  const shown = drag ? drag.preview : placed;
  const ghost = drag ? drag.preview.find((item) => item.id === drag.id) : undefined;
  const rows = Math.max(boardRows(shown), 1) + (edit ? 4 : 0);

  return <div ref={board} className={edit ? "page-board editing" : "page-board"} style={{ height: rows * unitY - GAP }} data-columns={COLS}>
    {edit && <div className="board-grid" data-testid="board-grid" aria-hidden="true">{Array.from({ length: COLS }, (_, index) => <span key={index} />)}</div>}
    {ghost && <div className="tile-ghost" data-testid="tile-ghost" style={box(ghost)} />}
    {items.map((card) => {
      const rect = shown.find((item) => item.id === card.id)!;
      const stable = placed.find((item) => item.id === card.id)!;
      const active = drag?.id === card.id ? drag : null;
      let style: CSSProperties = box(rect);
      if (active?.mode === "move") style = { ...style, left: Math.max(0, active.origin.x * unitX + active.dx), top: Math.max(0, active.origin.y * unitY + active.dy) };
      else if (active) {
        const grow = box(active.origin);
        style = { ...style, left: grow.left, top: grow.top,
          width: active.mode === "s" ? grow.width : Math.max(MIN_W * unitX - GAP, grow.width + active.dx),
          height: active.mode === "e" ? grow.height : Math.max(MIN_H * unitY - GAP, grow.height + active.dy) };
      }
      return <PageTile key={card.id} card={card} style={style} dragging={Boolean(active)} edit={edit} chartHeight={Math.max(80, box(stable).height - TILE_CHROME)}
        onGrip={(event) => start(event, card.id, "move")} onHandle={(event, mode) => start(event, card.id, mode)}
        onKey={(event) => keyboard(event, card.id)} onChartReady={onChartReady} />;
    })}
  </div>;
}

function PageTile({ card, style, dragging, edit, chartHeight, onGrip, onHandle, onKey, onChartReady }: {
  card: PageCard; style: CSSProperties; dragging: boolean; edit: boolean; chartHeight: number;
  onGrip: (event: ReactPointerEvent<HTMLElement>) => void; onHandle: (event: ReactPointerEvent<HTMLElement>, mode: Mode) => void;
  onKey: (event: ReactKeyboardEvent<HTMLElement>) => void; onChartReady: () => void;
}) {
  const { record, rows, spec } = useCardModel(card);
  const sized = useMemo<VegaLiteSpec | null>(() => spec ? { ...spec, height: chartHeight } : null, [spec, chartHeight]);
  const title = card.missing ? "Kết quả đã bị xóa" : card.kind === "note" ? "Ghi chú" : (record ? chartTitle(record.question) : card.result_id) ?? "Kết quả";
  return <div className={dragging ? "page-tile dragging" : "page-tile"} data-card-id={card.id} style={style}>
    <header className="tile-head">
      {edit && <button className="tile-grip" type="button" aria-label="Kéo để di chuyển" title="Kéo để di chuyển" onPointerDown={onGrip} onKeyDown={onKey}><GripVertical size={16} strokeWidth={1.75} /></button>}
      <span className="tile-title" title={title}>{title}</span>
    </header>
    <div className="tile-body">
      {card.missing ? <p className="muted">Kết quả gốc ({card.result_id}) không còn.</p>
        : card.kind === "note" ? <p className="page-note" style={{ whiteSpace: "pre-wrap" }}>{card.text}</p>
          : card.kind === "kpi" && record ? <Kpi card={card} big />
            : card.kind === "chart" && record && sized ? <ChartView id={record.id} spec={sized} onView={onChartReady} />
              : card.kind === "table" && record ? <div className="tile-table"><DataTable columns={record.columns} rows={rows.slice(0, 100)} computed /></div> : null}
    </div>
    {edit && <>
      <div className="tile-handle e" data-handle="e" onPointerDown={(event) => onHandle(event, "e")} />
      <div className="tile-handle s" data-handle="s" onPointerDown={(event) => onHandle(event, "s")} />
      <div className="tile-handle se" data-handle="se" data-testid="resize-handle" onPointerDown={(event) => onHandle(event, "se")} />
    </>}
  </div>;
}
