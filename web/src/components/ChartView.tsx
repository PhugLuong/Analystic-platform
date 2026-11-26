import { useEffect, useRef } from "react";
import embed, { type VisualizationSpec } from "vega-embed";
import type { View } from "vega";

import type { VegaLiteSpec } from "../chart/buildSpec";
import { vegaOptions } from "../chart/vegaTheme";
import { thumbnailCache } from "../chart/thumbnailCache";

/** `thumbnailKey` is given only by the current session's main result chart; other charts never feed the thumbnail cache. */
export function ChartView({ id, spec, onView, thumbnailKey }: { id: string; spec: VegaLiteSpec; onView: (view: View) => void; thumbnailKey?: string }) {
  const target = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!target.current) return;
    let live = true;
    let view: View | undefined;
    let observer: ResizeObserver | undefined;
    void embed(target.current, spec as VisualizationSpec, vegaOptions).then((result) => {
      if (!live) { result.view.finalize(); return; }
      view = result.view; onView(view);
      // Vega's container width is only re-read on window resize; follow the pane by setting the width signal ourselves, so only the plot area changes and fonts stay fixed.
      // A fixed numeric width (analysis result) keeps its size; the stage scrolls instead.
      if (typeof ResizeObserver !== "undefined" && target.current && typeof spec.width !== "number") {
        observer = new ResizeObserver((entries) => {
          const width = Math.round(entries[entries.length - 1]?.contentRect.width ?? 0);
          if (view && width > 0 && width !== Math.round(view.width())) void view.width(width).runAsync();
        });
        observer.observe(target.current);
      }
      void view.toImageURL("png", 1).then((url) => { if (live && thumbnailKey) thumbnailCache.set(thumbnailKey, url); });
    });
    return () => { live = false; observer?.disconnect(); view?.finalize(); };
  }, [id, onView, spec, thumbnailKey]);
  return <div ref={target} className="chart" aria-label={`Biểu đồ ${id}`} />;
}
