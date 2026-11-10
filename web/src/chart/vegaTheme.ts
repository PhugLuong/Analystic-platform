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
};
