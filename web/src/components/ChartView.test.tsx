import { render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { vegaOptions } from "../chart/vegaTheme";
import css from "../theme.css?raw";
import { ChartView } from "./ChartView";

const mocks = vi.hoisted(() => ({ width: vi.fn(), runAsync: vi.fn(), current: 300 }));
vi.mock("vega-embed", () => ({
  default: vi.fn(async () => {
    const view = {
      width: (value?: number) => { if (value === undefined) return mocks.current; mocks.width(value); mocks.current = value; return view; },
      runAsync: () => { mocks.runAsync(); return Promise.resolve(view); }, finalize: vi.fn(), toImageURL: () => Promise.resolve("data:"),
    };
    return { view };
  }),
}));

describe("chart axis text size (T28)", () => {
  afterEach(() => { vi.unstubAllGlobals(); mocks.width.mockClear(); mocks.runAsync.mockClear(); mocks.current = 300; });

  it("keeps the axis font sizes fixed in the Vega config", () => {
    expect(vegaOptions.config.axis.labelFontSize).toBe(11);
    expect(vegaOptions.config.axis.titleFontSize).toBe(12);
  });

  it("does not shrink the rendered SVG with CSS", () => {
    expect(css).not.toMatch(/\.chart\s+svg\s*\{[^}]*max-width/);
  });

  it("re-measures the chart when its pane is resized", async () => {
    let callback: (entries: Array<{ contentRect: { width: number } }>) => void = () => undefined;
    const disconnect = vi.fn();
    const observed = vi.fn();
    vi.stubGlobal("ResizeObserver", class { constructor(cb: typeof callback) { callback = cb; } observe = observed; disconnect = disconnect; });
    const { unmount } = render(<ChartView id="kq_1" spec={{ mark: "bar" } as never} onView={() => undefined} />);
    await waitFor(() => expect(observed).toHaveBeenCalled());
    callback([{ contentRect: { width: 0 } }]);
    callback([{ contentRect: { width: 300 } }]);
    expect(mocks.width).not.toHaveBeenCalled();
    callback([{ contentRect: { width: 400 } }]);
    expect(mocks.width).toHaveBeenCalledWith(400);
    expect(mocks.runAsync).toHaveBeenCalledTimes(1);
    callback([{ contentRect: { width: 400 } }]);
    expect(mocks.width).toHaveBeenCalledTimes(1);
    unmount();
    expect(disconnect).toHaveBeenCalled();
  });

  it("keeps a fixed numeric width instead of following the pane", async () => {
    const observed = vi.fn();
    vi.stubGlobal("ResizeObserver", class { observe = observed; disconnect = vi.fn(); });
    render(<ChartView id="kq_1" spec={{ mark: "bar", width: 480 } as never} onView={() => undefined} />);
    await waitFor(() => expect(mocks.current).toBe(300));
    await Promise.resolve();
    expect(observed).not.toHaveBeenCalled();
  });
});
