import { reportSectionCount, type ResultRecord } from "../api/types";

/** Detail of the "Viết nhận xét" step by where the insight text came from. */
export function insightStepDetail(source: unknown): string {
  if (source === "llm") return "đã kiểm số liệu";
  if (source === "llm_retry") return "đã sửa một lần để khớp số liệu";
  if (source === "llm_list") return "LLM viết, bổ sung danh sách đủ mục";
  return "dùng số liệu chính";
}

export interface PastStep {
  label: string;
  detail: string;
  status: "done" | "error" | "warning";
}

export function pastSteps(record: ResultRecord): PastStep[] {
  if (record.question_type === "report") {
    const steps: PastStep[] = [];
    if (record.plan) steps.push({ label: "Lập kế hoạch", detail: record.plan.intent, status: "done" });
    const reportSteps = record.report_steps ?? [];
    reportSteps.forEach((step, index) => {
      steps.push({
        label: `Phân tích ${index + 1}/${reportSteps.length}: ${step.question}`, detail: step.result_id,
        status: step.status === "ok" ? "done" : step.status === "empty" ? "warning" : "error",
      });
    });
    if (record.report) steps.push({ label: "Viết báo cáo", detail: `${reportSectionCount(record.report)} mục`, status: "done" });
    return steps;
  }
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
  if (record.document) {
    steps.push({ label: "Lập tài liệu mô tả", detail: `${record.document.tables.length} bảng · ${record.document.issues.length} vấn đề`, status: "done" });
  } else if (record.status === "ok" || record.status === "empty") {
    steps.push({ label: "Thực thi", detail: `${record.row_count} dòng`, status: "done" });
    if (record.facts?.length) {
      steps.push({ label: "Tính số liệu chính", detail: `${record.facts.length} dữ kiện`, status: "done" });
      steps.push({ label: "Viết nhận xét", detail: insightStepDetail(record.insight_source), status: "done" });
    }
  }
  return steps;
}

export function answerText(record: ResultRecord): string {
  switch (record.status) {
    case "ok":
      if (record.question_type === "report" && record.report) return `Báo cáo "${record.report.title}": ${reportSectionCount(record.report)} mục.`;
      if (record.question_type === "describe" && record.document) {
        const issues = record.document.issues.length;
        return `Tài liệu mô tả ${record.document.tables.length} bảng: ${issues ? `${issues} vấn đề chất lượng` : "không phát hiện vấn đề chất lượng"}.`;
      }
      return `Kết quả ${record.id}: ${record.row_count} dòng × ${record.columns.length} cột.`;
    case "empty": return "Truy vấn chạy được nhưng không có dòng nào.";
    case "blocked": return "Câu lệnh bị chặn: chỉ cho phép truy vấn đọc dữ liệu.";
    case "out_of_scope": return record.plan?.scope_reason || "Câu hỏi nằm ngoài phạm vi dữ liệu.";
    case "clarify": return record.plan?.scope_reason || "Cần làm rõ câu hỏi.";
    case "error": return record.error || "Không thể hoàn tất câu hỏi.";
  }
}
