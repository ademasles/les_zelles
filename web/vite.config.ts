/// <reference types="vitest/config" />
import preact from "@preact/preset-vite";
import { defineConfig } from "vite";

// Built into the Python package: the server serves it at /next/ while the stage UI
// steps land, then at / (see docs/ui.md). No file is fetched from another host.
export default defineConfig({
  plugins: [preact()],
  base: "/next/",
  build: {
    outDir: "../src/zelles/web/static/next",
    emptyOutDir: true,
    assetsInlineLimit: 0,
    reportCompressedSize: true,
  },
  // unit tests read the token sheet as text to check its contrasts
  test: { css: true, include: ["src/**/*.test.ts"] },
  server: {
    proxy: { "/api": "http://127.0.0.1:8000", "/health": "http://127.0.0.1:8000" },
  },
});
