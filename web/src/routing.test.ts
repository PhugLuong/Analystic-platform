import { describe, expect, it } from "vitest";

import { parseRoute, routeHref } from "./routing";

describe("hash routing", () => {
  it.each([
    ["", { kind: "list" }],
    ["#/", { kind: "list" }],
    ["#/new", { kind: "new" }],
    ["#/users", { kind: "users" }],
    ["#/w/a", { kind: "workspace", wid: "a", screen: "data" }],
    ["#/w/a/data", { kind: "workspace", wid: "a", screen: "data" }],
    ["#/w/a/model", { kind: "workspace", wid: "a", screen: "model" }],
    ["#/w/a/page", { kind: "workspace", wid: "a", screen: "page" }],
    ["#/w/a/catalog", { kind: "workspace", wid: "a", screen: "catalog" }],
    ["#/w/a/s/b", { kind: "session", wid: "a", sid: "b", screen: "data" }],
    ["#/w/a/s/b/data", { kind: "session", wid: "a", sid: "b", screen: "data" }],
    ["#/w/a/s/b/model", { kind: "session", wid: "a", sid: "b", screen: "model" }],
    ["#/w/a/s/b/page", { kind: "session", wid: "a", sid: "b", screen: "page" }],
    ["#/w/a/s/b/catalog", { kind: "session", wid: "a", sid: "b", screen: "catalog" }],
    ["#/w/a/add", { kind: "add", wid: "a" }],
    ["#/w/a/abc", { kind: "list" }],
  ] as const)("parses %s", (hash, expected) => expect(parseRoute(hash)).toEqual(expected));

  it.each(["#/users", "#/w/a", "#/w/a/model", "#/w/a/s/b", "#/w/a/s/b/catalog"])("round-trips %s", (hash) => {
    expect(routeHref(parseRoute(hash))).toBe(hash);
  });

  it("keeps the legacy data href canonical", () => {
    expect(parseRoute("#/w/a/data")).toEqual({ kind: "workspace", wid: "a", screen: "data" });
    expect(routeHref({ kind: "workspace", wid: "a", screen: "data" })).toBe("#/w/a");
  });
});
