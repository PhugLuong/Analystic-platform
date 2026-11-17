import { useState } from "react";
import { Cloud, PanelRight, Presentation, X } from "lucide-react";

import type { Screen } from "../routing";
import { useAppSelector } from "../store";
import { SessionMenu } from "./SessionMenu";

const screenNames: Record<Screen, string> = { data: "Nguồn dữ liệu", model: "Model View", page: "Page View", catalog: "Tri thức" };
const screenHints: Partial<Record<Screen, string>> = { model: "Quan hệ giữa các bảng trong workspace" };

export function TopBar({ wid, screen, assistantHidden = false, onAssistantHiddenChange, onPresent }: { wid?: string; screen?: Screen; assistantHidden?: boolean; onAssistantHiddenChange?: (hidden: boolean) => void; onPresent?: () => void }) {
  const { health, models, selectedModel, workspace, session } = useAppSelector((state) => state.app);
  const dismissKey = workspace ? `viqa.cloud-dismissed.${workspace.id}` : "";
  const [dismissedWorkspace, setDismissedWorkspace] = useState("");
  const dismissed = dismissedWorkspace === workspace?.id || Boolean(dismissKey && sessionStorage.getItem(dismissKey));
  const selected = models.find((model) => model.id === selectedModel);
  const cloudWarning = workspace?.origin === "upload" && selected?.hosting === "cloud" && !dismissed;
  return <><header className="topbar">
    <nav className="crumbs" aria-label="Đường dẫn"><a className="crumb-root" href="#/">Workspace</a><span className="crumb-sep" aria-hidden>›</span><span className="crumb-ws">{workspace?.name ?? health?.dataset ?? "…"}</span>{screen && <><span className="crumb-sep" aria-hidden>›</span><span className="crumb-screen" title={screenHints[screen]}>{screenNames[screen]}</span></>}</nav>
    <span className="badge">{workspace?.origin === "sample" ? "Mẫu" : "Của tôi"}</span><span className="badge badge-readonly">Chỉ đọc</span>
    {health?.fake_llm && <span className="badge badge-fake">Giả lập</span>}<div className="topbar-spacer" />
    {wid && session.sid && <SessionMenu wid={wid} sid={session.sid} screen={screen} sessions={session.sessions} />}
    {screen === "page" && <button type="button" className="presentation-button" onClick={onPresent}><Presentation size={16} strokeWidth={1.75} aria-hidden />Trình chiếu</button>}
    {(screen === "data" || screen === "page") && <button className="icon-button assistant-toggle" type="button" aria-label={assistantHidden ? "Hiện trợ lý" : "Ẩn trợ lý"} title={assistantHidden ? "Hiện trợ lý" : "Ẩn trợ lý"} onClick={() => {
      const hidden = !assistantHidden;
      try { if (hidden) localStorage.setItem("viqa.assistant-hidden", "1"); else localStorage.removeItem("viqa.assistant-hidden"); } catch { /* private mode */ }
      onAssistantHiddenChange?.(hidden);
    }}><PanelRight size={18} strokeWidth={1.75} /></button>}
  </header>{cloudWarning && <div className="cloud-warning"><Cloud size={16} strokeWidth={1.75} aria-hidden />Mô hình {selected.label} chạy trên đám mây: lược đồ và vài giá trị mẫu của dữ liệu sẽ được gửi ra ngoài. Chọn mô hình chạy nội bộ nếu dữ liệu nhạy cảm.<button className="icon-button" type="button" aria-label="Đóng cảnh báo" title="Đóng cảnh báo" onClick={() => { sessionStorage.setItem(dismissKey, "1"); setDismissedWorkspace(workspace.id); }}><X size={16} strokeWidth={1.75} /></button></div>}</>;
}
