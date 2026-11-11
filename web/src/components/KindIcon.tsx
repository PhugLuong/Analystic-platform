import { Clock3, ToggleLeft } from "lucide-react";
import type { Column } from "../api/types";

/** Column type marker: "#" and "Aa" are text labels, time and boolean use lucide icons (UI_STYLE §6). */
export function KindIcon({ kind }: { kind: Column["kind"] }) {
  if (kind === "time") return <Clock3 className="kind-icon" size={12} strokeWidth={1.75} aria-label="thời gian" />;
  if (kind === "bool") return <ToggleLeft className="kind-icon" size={12} strokeWidth={1.75} aria-label="đúng/sai" />;
  return <span className="kind-icon">{kind === "num" ? "#" : "Aa"}</span>;
}
