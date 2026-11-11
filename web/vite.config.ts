import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: true,
    fileParallelism: false,
    maxWorkers: 1,
    // Full-suite runs on a loaded machine pushed one App flow past the 5 s default (review T25e).
    testTimeout: 15000,
  },
});
