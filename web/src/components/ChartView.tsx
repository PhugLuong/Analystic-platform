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
    void embed(target.current, spec as VisualizationSpec, vegaOptions).then((result) => {
      if (!live) { result.view.finalize(); return; }
      view = result.view; onView(view);
      void view.toImageURL("png", 1).then((url) => { if (live && thumbnailKey) thumbnailCache.set(thumbnailKey, url); });
    });
    return () => { live = false; view?.finalize(); };
  }, [id, onView, spec, thumbnailKey]);
  return <div ref={target} className="chart" aria-label={`Biểu đồ ${id}`} />;
}
