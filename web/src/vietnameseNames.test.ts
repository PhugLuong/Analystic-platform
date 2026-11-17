import { describe, expect, it } from "vitest";

// T49: no visible string may still use the English screen names.
const sources = import.meta.glob("./**/*.tsx", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

describe("Vietnamese screen names (T49)", () => {
  it("leaves no \"Page View\" or \"Model View\" in user-visible strings of the components", () => {
    const offenders: string[] = [];
    for (const [file, text] of Object.entries(sources)) {
      if (/\.test\.tsx$/.test(file)) continue;
      text.split("\n").forEach((line, index) => {
        const code = line.replace(/\/\/.*$/, "").replace(/\/\*.*?\*\//g, "");
        if (/Page View|Model View/.test(code)) offenders.push(`${file}:${index + 1}`);
      });
    }
    expect(offenders).toEqual([]);
  });
});
