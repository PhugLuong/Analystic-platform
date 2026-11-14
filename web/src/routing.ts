export type Screen = "data" | "model" | "page" | "catalog";

export type Route =
  | { kind: "list" }
  | { kind: "new" }
  | { kind: "users" }
  | { kind: "add"; wid: string }
  | { kind: "workspace"; wid: string; screen: Screen }
  | { kind: "session"; wid: string; sid: string; screen: Screen };

const screens = new Set<Screen>(["data", "model", "page", "catalog"]);

function screenOf(value: string | undefined): Screen | null {
  if (!value) return "data";
  return screens.has(value as Screen) ? value as Screen : null;
}

export function parseRoute(hash: string): Route {
  const value = hash || "#/";
  if (value === "#/" || value === "#") return { kind: "list" };
  if (value === "#/new") return { kind: "new" };
  if (value === "#/users") return { kind: "users" };
  const add = /^#\/w\/([^/]+)\/add$/.exec(value);
  if (add) {
    try { return { kind: "add", wid: decodeURIComponent(add[1]) }; }
    catch { return { kind: "list" }; }
  }
  const session = /^#\/w\/([^/]+)\/s\/([^/]+)(?:\/([^/]+))?$/.exec(value);
  if (session) {
    const screen = screenOf(session[3]);
    if (!screen) return { kind: "list" };
    try { return { kind: "session", wid: decodeURIComponent(session[1]), sid: decodeURIComponent(session[2]), screen }; }
    catch { return { kind: "list" }; }
  }
  const workspace = /^#\/w\/([^/]+)(?:\/([^/]+))?$/.exec(value);
  if (!workspace) return { kind: "list" };
  const screen = screenOf(workspace[2]);
  if (!screen) return { kind: "list" };
  try { return { kind: "workspace", wid: decodeURIComponent(workspace[1]), screen }; }
  catch { return { kind: "list" }; }
}

export function routeHref(route: Route): string {
  if (route.kind === "list") return "#/";
  if (route.kind === "new") return "#/new";
  if (route.kind === "users") return "#/users";
  const base = `#/w/${encodeURIComponent(route.wid)}`;
  if (route.kind === "add") return `${base}/add`;
  const screen = route.screen === "data" ? "" : `/${route.screen}`;
  return route.kind === "session" ? `${base}/s/${encodeURIComponent(route.sid)}${screen}` : `${base}${screen}`;
}
