export type Route =
  | { kind: "list" }
  | { kind: "new" }
  | { kind: "workspace"; wid: string }
  | { kind: "add"; wid: string };

export function parseRoute(hash: string): Route {
  const value = hash || "#/";
  if (value === "#/" || value === "#") return { kind: "list" };
  if (value === "#/new") return { kind: "new" };
  const match = /^#\/w\/([^/]+)(\/add)?$/.exec(value);
  if (!match) return { kind: "list" };
  try {
    const wid = decodeURIComponent(match[1]);
    return match[2] ? { kind: "add", wid } : { kind: "workspace", wid };
  } catch {
    return { kind: "list" };
  }
}

export function routeHref(route: Route): string {
  if (route.kind === "list") return "#/";
  if (route.kind === "new") return "#/new";
  const base = `#/w/${encodeURIComponent(route.wid)}`;
  return route.kind === "add" ? `${base}/add` : base;
}
