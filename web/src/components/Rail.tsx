import { BookOpen, Database, LayoutDashboard, Network, Plus } from "lucide-react";

import { routeHref, type Screen } from "../routing";

const destinations: Array<{ screen: Screen; label: string; icon: typeof Database }> = [
  { screen: "data", label: "Nguồn dữ liệu", icon: Database },
  { screen: "model", label: "Model View", icon: Network },
  { screen: "page", label: "Page View", icon: LayoutDashboard },
  { screen: "catalog", label: "Tri thức", icon: BookOpen },
];

export function Rail({ wid, sid, screen }: { wid?: string; sid?: string; screen?: Screen }) {
  const isNew = !wid && window.location.hash === "#/new";
  return <nav className="rail" aria-label="Màn hình">
    <a className="rail-logo" href="#/" aria-label="ViSight" title="ViSight"><span>V</span></a>
    <a className={isNew ? "rail-item active" : "rail-item"} href="#/new" aria-label="Workspace mới" title="Workspace mới" aria-current={isNew ? "page" : undefined}>
      <Plus size={18} strokeWidth={1.75} aria-hidden />
    </a>
    <span className="rail-divider" aria-hidden />
    {destinations.map(({ screen: destination, label, icon: Icon }) => wid
      ? <a key={destination} className={screen === destination ? "rail-item active" : "rail-item"}
        href={routeHref(sid ? { kind: "session", wid, sid, screen: destination } : { kind: "workspace", wid, screen: destination })}
        aria-label={label} title={label} aria-current={screen === destination ? "page" : undefined}>
        <Icon size={18} strokeWidth={1.75} aria-hidden />
      </a>
      : <button key={destination} className="rail-item" type="button" aria-label={label} title={label} disabled>
        <Icon size={18} strokeWidth={1.75} aria-hidden />
      </button>)}
  </nav>;
}
