import { describe, expect, it } from "vitest";

import { parseRoute, routeHref } from "./routing";

describe("hash routing", () => {
  it.each([
    ["", { kind: "list" }], ["#/", { kind: "list" }], ["#/new", { kind: "new" }],
    ["#/w/ws_123", { kind: "workspace", wid: "ws_123" }],
    ["#/w/ws_123/s/session%201", { kind: "session", wid: "ws_123", sid: "session 1" }],
    ["#/w/ws_123/add", { kind: "add", wid: "ws_123" }],
    ["#/unknown", { kind: "list" }],
  ] as const)("parses %s", (hash, expected) => expect(parseRoute(hash)).toEqual(expected));

  it("builds hrefs for every route", () => {
    expect(routeHref({ kind: "list" })).toBe("#/");
    expect(routeHref({ kind: "new" })).toBe("#/new");
    expect(routeHref({ kind: "workspace", wid: "a b" })).toBe("#/w/a%20b");
    expect(routeHref({ kind: "session", wid: "a b", sid: "s/1" })).toBe("#/w/a%20b/s/s%2F1");
    expect(routeHref({ kind: "add", wid: "x" })).toBe("#/w/x/add");
  });
});
