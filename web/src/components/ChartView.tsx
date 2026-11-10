import { useEffect, useRef } from "react";
import embed, { type VisualizationSpec } from "vega-embed";
import type { View } from "vega";

import type { VegaLiteSpec } from "../chart/buildSpec";
import { vegaOptions } from "../chart/vegaTheme";
import { thumbnailCache } from "../chart/thumbnailCache";

export function ChartView({ id, spec, onView }: { id: string; spec: VegaLiteSpec; onView: (view: View) => void }) {
  const target = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!target.current) return;
    let live = true;
    let view: View | undefined;
    void embed(target.current, spec as VisualizationSpec, vegaOptions).then((result) => {
      if (!live) { result.view.finalize(); return; }
      view = result.view; onView(view);
      void view.toImageURL("png", 1).then((url) => { if (live) thumbnailCache.set(id, url); });
    });
    return () => { live = false; view?.finalize(); };
  }, [id, onView, spec]);
  return <div ref={target} className="chart" aria-label={`Biểu đồ ${id}`} />;
}
