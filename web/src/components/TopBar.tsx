import { modelSelected } from "../store/appSlice";
import { useAppDispatch, useAppSelector } from "../store";

export function TopBar() {
  const dispatch = useAppDispatch();
  const { health, models, selectedModel } = useAppSelector((state) => state.app);
  return <header className="topbar">
    <div className="brand">ViQA</div>
    <span className="dataset">Olist · {health?.tables ?? "…"} bảng</span>
    <span className="badge badge-readonly">Chỉ đọc</span>
    {health?.fake_llm && <span className="badge badge-fake">Giả lập</span>}
    <div className="topbar-spacer" />
    <label className="model-picker">Mô hình
      <select value={selectedModel} onChange={(event) => dispatch(modelSelected(event.target.value))}>
        {models.map((model) => <option key={model.id} value={model.id} disabled={!model.available}>
          {model.label}{model.available ? "" : " — Chưa cấu hình"}
        </option>)}
      </select>
    </label>
    <span className="future-link" title="Có ở bản sau">Đánh giá</span>
  </header>;
}
