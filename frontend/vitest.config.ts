import { defineConfig } from "vitest/config";
import path from "node:path";

// Tests for the page's plain helper functions (src/lib). Run with "npm test".
export default defineConfig({
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  test: {
    include: ["src/**/*.test.ts"],
    environment: "node",
  },
});
