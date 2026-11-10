import { describe, expect, it } from "vitest";
import favicon from "../../public/favicon.svg?raw";
import html from "../../index.html?raw";

describe("document identity", () => {
  it("declares the ViSight title and SVG favicon", () => {
    expect(html).toContain("<title>ViSight</title>");
    expect(html).toMatch(/<link[^>]+rel="icon"[^>]+href="\/favicon\.svg"/);
    expect(favicon).toContain("<svg");
  });
});
