import { useState } from "react";
import { Cloud, Cpu, X } from "lucide-react";

import { modelSelected } from "../store/appSlice";
import { useAppDispatch, useAppSelector } from "../store";

export function TopBar() {
  const dispatch = useAppDispatch(); const { health, schema, models, selectedModel, workspace } = useAppSelector((state) => state.app);
  const dismissKey = workspace ? `viqa.cloud-dismissed.${workspace.id}` : "";
  const [dismissedWorkspace, setDismissedWorkspace] = useState("");
  const dismissed = dismissedWorkspace === workspace?.id || Boolean(dismissKey && sessionStorage.getItem(dismissKey));
  const selected = models.find((model) => model.id === selectedModel);
  const cloudWarning = workspace?.origin === "upload" && selected?.hosting === "cloud" && !dismissed;
  return <><header className="topbar">
    <a className="brand" href="#/">ViSight</a><span className="dataset">{workspace?.name ?? health?.dataset ?? "…"} · {schema?.tables.length ?? "…"} bảng</span>
    <span className="badge">{workspace?.origin === "sample" ? "Mẫu" : "Của tôi"}</span><span className="badge badge-readonly">Chỉ đọc</span>
    {health?.fake_llm && <span className="badge badge-fake">Giả lập</span>}<div className="topbar-spacer" />
    <label className="model-picker"><Cpu size={16} strokeWidth={1.75} aria-hidden />Mô hình<select value={selectedModel} onChange={(event) => dispatch(modelSelected(event.target.value))}>{models.map((model) => <option key={model.id} value={model.id} disabled={!model.available}>{model.label}{model.available ? "" : " — Chưa cấu hình"}</option>)}</select></label>
    <span className="future-link" title="Có ở bản sau">Đánh giá</span>
  </header>{cloudWarning && <div className="cloud-warning"><Cloud size={16} strokeWidth={1.75} aria-hidden />Mô hình {selected.label} chạy trên đám mây: lược đồ và vài giá trị mẫu của dữ liệu sẽ được gửi ra ngoài. Chọn mô hình chạy nội bộ nếu dữ liệu nhạy cảm.<button className="icon-button" type="button" aria-label="Đóng cảnh báo" title="Đóng cảnh báo" onClick={() => { sessionStorage.setItem(dismissKey, "1"); setDismissedWorkspace(workspace.id); }}><X size={16} strokeWidth={1.75} /></button></div>}</>;
}
