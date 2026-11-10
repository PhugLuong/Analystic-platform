import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

describe("document identity", () => {
  it("declares the ViSight title and SVG favicon", () => {
    const html = readFileSync(resolve(process.cwd(), "index.html"), "utf8");
    expect(html).toContain("<title>ViSight</title>");
    expect(html).toMatch(/<link[^>]+rel="icon"[^>]+href="\/favicon\.svg"/);
    expect(readFileSync(resolve(process.cwd(), "public/favicon.svg"), "utf8")).toContain("<svg");
  });
});
