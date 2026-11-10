export const vegaOptions = {
  renderer: "svg" as const,
  actions: false as const,
  config: {
    font: "Be Vietnam Pro",
    range: { category: ["#4C78A8", "#F58518", "#54A24B", "#E45756"] },
    axis: { gridColor: "#E6E6E6", labelFont: "Be Vietnam Pro", titleFont: "Be Vietnam Pro" },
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
};
