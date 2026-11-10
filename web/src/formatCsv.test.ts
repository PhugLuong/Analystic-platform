import { describe, expect, it } from "vitest";

import { toCsv } from "./csv";
import { formatNumber, formatTime } from "./format";

describe("Vietnamese formatting and CSV", () => {
  it("formats integer, decimal and midnight", () => {
    expect(formatNumber(99441)).toBe("99.441");
    expect(formatNumber(58.9)).toBe("58,90");
    expect(formatTime("2026-11-10T00:00:00")).toBe("2026-11-10");
    expect(formatTime("2026-11-10T08:05:00")).toBe("2026-11-10 08:05");
  });
  it("writes BOM, escapes special fields and leaves null empty", () => {
    const csv = toCsv(["a", "b", "c"], [["x,y", 'a"b\nline', null]]);
    expect(csv.startsWith("\uFEFF")).toBe(true);
    expect(csv).toContain('"x,y","a""b\nline",');
  });
});
