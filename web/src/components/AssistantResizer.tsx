import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

export const ASSISTANT_WIDTH_KEY = "viqa.assistant-width";
const MIN_WIDTH = 300;
const RAIL_WIDTH = 56;
const MIN_MAIN_WIDTH = 480;
const KEY_STEP = 16;
const WIDE_VIEWPORT = 1024;
const TABLET_VIEWPORT = 1280;

/** Smallest is 300px; largest is the lesser of 60% of the window and what leaves the main area at least 480px. */
export function assistantBounds(viewport: number): { min: number; max: number } {
  return { min: MIN_WIDTH, max: Math.max(MIN_WIDTH, Math.floor(Math.min(viewport * 0.6, viewport - RAIL_WIDTH - MIN_MAIN_WIDTH))) };
}

/** Same widths as `--right-tablet` / `--right-width` in the stylesheet. */
const defaultWidth = (viewport: number) => (viewport < TABLET_VIEWPORT ? 320 : 380);

function readStored(): number | null {
  try {
    const raw = window.localStorage.getItem(ASSISTANT_WIDTH_KEY);
    if (raw === null || raw.trim() === "") return null;
    const value = Number(raw);
    return Number.isFinite(value) && value > 0 ? value : null;
  } catch { return null; }
}
function writeStored(value: number | null) {
  try {
    if (value === null) window.localStorage.removeItem(ASSISTANT_WIDTH_KEY);
    else window.localStorage.setItem(ASSISTANT_WIDTH_KEY, String(value));
  } catch { /* storage unavailable */ }
}

export interface AssistantWidthControl {
  /** Chosen width in px, or null while the stylesheet default applies. */
  width: number | null;
  current: number;
  min: number;
  max: number;
  wide: boolean;
  resizing: boolean;
  setResizing: (value: boolean) => void;
  set: (value: number) => void;
  reset: () => void;
}

export function useAssistantWidth(): AssistantWidthControl {
  const [viewport, setViewport] = useState(() => window.innerWidth);
  const [stored, setStored] = useState<number | null>(readStored);
  const [resizing, setResizing] = useState(false);
  useEffect(() => {
    const onResize = () => setViewport(window.innerWidth);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const { min, max } = assistantBounds(viewport);
  const clamp = (value: number) => Math.min(max, Math.max(min, Math.round(value)));
  const width = stored === null ? null : clamp(stored);
  return {
    width, min, max, resizing, setResizing,
    current: width ?? clamp(defaultWidth(viewport)),
    wide: viewport >= WIDE_VIEWPORT,
    set: (value) => { const next = clamp(value); setStored(next); writeStored(next); },
    reset: () => { setStored(null); writeStored(null); },
  };
}

/** Vertical drag bar on the left edge of the assistant column: drag left to widen the chat. */
export function AssistantResizer({ control }: { control: AssistantWidthControl }) {
  const drag = useRef<{ x: number; width: number } | null>(null);
  if (!control.wide) return null;
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    drag.current = { x: event.clientX, width: control.current };
    try { event.currentTarget.setPointerCapture?.(event.pointerId); } catch { /* synthetic pointers have no capture */ }
    control.setResizing(true);
    event.preventDefault();
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (drag.current) control.set(drag.current.width + drag.current.x - event.clientX);
  };
  const stop = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    drag.current = null;
    control.setResizing(false);
    try { event.currentTarget.releasePointerCapture?.(event.pointerId); } catch { /* not captured */ }
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const next = event.key === "ArrowLeft" ? control.current + KEY_STEP : event.key === "ArrowRight" ? control.current - KEY_STEP
      : event.key === "Home" ? control.min : event.key === "End" ? control.max : null;
    if (next === null) return;
    event.preventDefault();
    control.set(next);
  };
  return <div className="assistant-resizer" role="separator" aria-orientation="vertical" aria-label="Đổi độ rộng khung trợ lý" aria-valuenow={control.current} aria-valuemin={control.min} aria-valuemax={control.max} tabIndex={0}
    onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={stop} onPointerCancel={stop} onKeyDown={onKeyDown} onDoubleClick={control.reset} />;
}
