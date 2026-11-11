import type { ResultRecord } from "../api/types";

export interface PastStep {
  label: string;
  detail: string;
  status: "done" | "error" | "warning";
}

export function pastSteps(record: ResultRecord): PastStep[] {
  const steps: PastStep[] = [{
    label: "Ngữ cảnh lược đồ",
    detail: `${record.tables_used.length} bảng`,
    status: "done",
  }];
  if (record.knowledge_used?.length) {
    steps.push({ label: "Tìm tri thức", detail: `${record.knowledge_used.length} mục`, status: "done" });
  }
  if (record.plan) steps.push({ label: "Lập kế hoạch", detail: record.plan.intent, status: "done" });
  record.attempts.forEach((attempt, index) => {
    const repaired = index > 0;
    steps.push({
      label: repaired ? `Tự sửa lỗi lần ${index}` : "Sinh SQL và kiểm an toàn",
      detail: attempt.error ?? "Đã kiểm an toàn",
      status: attempt.error ? "error" : repaired ? "warning" : "done",
    });
  });
  if (record.status === "ok" || record.status === "empty") {
    steps.push({ label: "Thực thi", detail: `${record.row_count} dòng`, status: "done" });
  }
  return steps;
}

export function answerText(record: ResultRecord): string {
  switch (record.status) {
    case "ok": return `Kết quả ${record.id}: ${record.row_count} dòng × ${record.columns.length} cột.`;
    case "empty": return "Truy vấn chạy được nhưng không có dòng nào.";
    case "blocked": return "Câu lệnh bị chặn: chỉ cho phép truy vấn đọc dữ liệu.";
    case "out_of_scope": return record.plan?.scope_reason || "Câu hỏi nằm ngoài phạm vi dữ liệu.";
    case "error": return record.error || "Không thể hoàn tất câu hỏi.";
  }
}
