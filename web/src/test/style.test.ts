import { readFileSync, readdirSync } from "node:fs";
import { extname, join, resolve } from "node:path";

import { describe, expect, it } from "vitest";

const sourceRoot = resolve(process.cwd(), "src");
const filesUnder = (directory: string): string[] => readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
  const path = join(directory, entry.name);
  return entry.isDirectory() ? filesUnder(path) : [path];
});

describe("paper and ink style contract", () => {
  it("keeps literal colors exclusively in tokens.css", () => {
    const cssFiles = filesUnder(sourceRoot).filter((path) => extname(path) === ".css" && !path.endsWith("tokens.css"));
    for (const path of cssFiles) {
      const css = readFileSync(path, "utf8");
      expect(css, path).not.toMatch(/#[0-9a-f]{3,8}\b|\brgb\(|\bhsl\(/i);
    }
  });

  it("does not put literal colors in TSX inline styles", () => {
    const components = filesUnder(sourceRoot).filter((path) => extname(path) === ".tsx");
    for (const path of components) {
      const source = readFileSync(path, "utf8");
      expect(source, path).not.toMatch(/style=\{\{[^}]*?(?:#[0-9a-f]{3,8}\b|\brgb\(|\bhsl\()/is);
    }
  });

  it("defines every required color, type, radius, spacing and shadow token", () => {
    const tokens = readFileSync(join(sourceRoot, "styles", "tokens.css"), "utf8");
    const required = [
      "paper", "surface", "sand", "sand-strong", "ink", "ink-2", "muted", "line", "line-strong",
      "accent", "accent-hover", "accent-soft", "accent-line", "success", "success-bg", "warning", "warning-bg", "danger", "danger-bg",
      "text-xs", "text-sm", "text-md", "text-base", "text-lg", "text-xl", "text-2xl",
      "radius-sm", "radius-md", "radius-pill",
      "space-1", "space-2", "space-3", "space-4", "space-5", "space-6", "space-8", "space-12", "shadow-pop",
    ];
    for (const name of required) expect(tokens, `--${name}`).toMatch(new RegExp(`--${name}\\s*:`));
    expect(tokens.replace(/\/\*[\s\S]*?\*\//g, "").trim()).toMatch(/^:root\s*\{[\s\S]*\}$/);
  });
});
