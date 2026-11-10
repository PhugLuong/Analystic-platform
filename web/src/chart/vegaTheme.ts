import type { EmbedOptions } from "vega-embed";

export const vegaOptions = {
  renderer: "svg" as const,
  actions: false as const,
  config: {
    // Vega cannot resolve CSS custom properties. Keep these values aligned with UI_STYLE.md §7.
    background: "transparent",
    font: "Inter",
    mark: { color: "#2753d8" },
    range: {
      category: ["#2753d8", "#e07b39", "#2e9a6e", "#c2477c", "#7b5fd3", "#c39a1f", "#3897bf", "#8b867e"],
      heatmap: ["#ebf0fd", "#1e43b5"],
    },
    axis: {
      domain: false,
      ticks: false,
      gridColor: "#e5e3de",
      labelColor: "#76716a",
      labelFont: "Inter",
      labelFontSize: 11,
      titleColor: "#3f3d3a",
      titleFont: "Inter",
      titleFontSize: 12,
      titleFontWeight: 500,
    },
    axisBand: { grid: false },
    bar: { cornerRadiusEnd: 2 },
    line: { strokeWidth: 2, point: false },
    legend: { orient: "top", direction: "horizontal", symbolType: "circle", symbolSize: 64, labelFont: "Inter", labelFontSize: 12 },
  },
  formatLocale: {
    decimal: ",", thousands: ".", grouping: [3], currency: ["", ""], minus: "−", percent: "%", nan: "—",
  },
  timeFormatLocale: {
    dateTime: "%A, ngày %e %B năm %Y, %X",
    date: "%d/%m/%Y",
    time: "%H:%M:%S",
    periods: ["SA", "CH"],
    days: ["Chủ Nhật", "Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy"],
    shortDays: ["CN", "T2", "T3", "T4", "T5", "T6", "T7"],
    months: ["Tháng 1", "Tháng 2", "Tháng 3", "Tháng 4", "Tháng 5", "Tháng 6", "Tháng 7", "Tháng 8", "Tháng 9", "Tháng 10", "Tháng 11", "Tháng 12"],
    shortMonths: ["Thg 1", "Thg 2", "Thg 3", "Thg 4", "Thg 5", "Thg 6", "Thg 7", "Thg 8", "Thg 9", "Thg 10", "Thg 11", "Thg 12"],
  },
} satisfies EmbedOptions;
