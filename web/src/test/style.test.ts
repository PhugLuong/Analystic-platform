import { describe, expect, it } from "vitest";

const cssFiles = import.meta.glob("../**/*.css", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const components = import.meta.glob("../**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const sources = import.meta.glob(["../**/*.ts", "../**/*.tsx", "!../**/*.test.ts", "!../**/*.test.tsx"], { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const tokens = cssFiles["../styles/tokens.css"];

describe("network access contract", () => {
  it("calls fetch only inside api/client.ts so that a 401 is always handled", () => {
    const callers = Object.entries(sources).filter(([, source]) => /\bfetch\(/.test(source)).map(([path]) => path);
    expect(Object.keys(sources).length).toBeGreaterThan(20);
    expect(callers).toEqual(["../api/client.ts"]);
  });
});

describe("paper and ink style contract", () => {
  it("keeps literal colors exclusively in tokens.css", () => {
    for (const [path, css] of Object.entries(cssFiles).filter(([path]) => !path.endsWith("tokens.css"))) {
      expect(css, path).not.toMatch(/#[0-9a-f]{3,8}\b|\brgb\(|\bhsl\(/i);
    }
  });

  it("does not put literal colors in TSX inline styles", () => {
    for (const [path, source] of Object.entries(components)) {
      expect(source, path).not.toMatch(/style=\{\{[^}]*?(?:#[0-9a-f]{3,8}\b|\brgb\(|\bhsl\()/is);
    }
  });

  it("defines every required color, type, radius, spacing and shadow token", () => {
    const required = [
      "paper", "canvas", "surface", "sand", "sand-strong", "ink", "ink-2", "muted", "line", "line-strong",
      "accent", "accent-hover", "accent-soft", "accent-line", "success", "success-bg", "warning", "warning-bg", "danger", "danger-bg",
      "text-xs", "text-sm", "text-md", "text-base", "text-lg", "text-xl", "text-2xl",
      "radius-sm", "radius-md", "radius-pill",
      "space-1", "space-2", "space-3", "space-4", "space-5", "space-6", "space-8", "space-12", "shadow-pop",
    ];
    for (const name of required) expect(tokens, `--${name}`).toMatch(new RegExp(`--${name}\\s*:`));
    expect(tokens.replace(/\/\*[\s\S]*?\*\//g, "").trim()).toMatch(/^:root\s*\{[\s\S]*\}$/);
  });
});
