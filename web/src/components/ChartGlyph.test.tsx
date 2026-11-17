import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CHART_TYPES, type ChartKind } from "../chart/chartTypes";
import { ChartGlyph } from "./ChartGlyph";

describe("ChartGlyph", () => {
  it.each(Object.keys(CHART_TYPES) as ChartKind[])("renders a decorative 28x28 svg for %s", (kind) => {
    const { container } = render(<ChartGlyph kind={kind} />);
    const svg = container.querySelector("svg")!;
    expect(svg).toHaveAttribute("viewBox", "0 0 28 28");
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(svg.getAttribute("width")).toBe("28");
    expect(svg.children.length).toBeGreaterThan(0);
    expect(svg.outerHTML).not.toMatch(/#[0-9a-f]{3,8}\b|rgb\(|hsl\(/i);
  });

  it("covers all 17 kinds and honours size", () => {
    expect(Object.keys(CHART_TYPES)).toHaveLength(17);
    const { container } = render(<ChartGlyph kind="kpi" size={40} />);
    expect(container.querySelector("svg")).toHaveAttribute("width", "40");
  });
});
