import { defineConfig, devices } from "@playwright/test";

// Starts the real server on a scratch data folder, adds one sample tender, then drives
// the new interface in Chromium. Run with `npm run e2e` (needs uv and Chromium).
const PORT = 8771;
export const KEY = "e2e-key";

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: `http://127.0.0.1:${PORT}/next/`, trace: "off" },
  globalSetup: "./e2e/seed.ts",
  webServer: {
    command: `node e2e/serve.mjs ${PORT} ${KEY}`,
    url: `http://127.0.0.1:${PORT}/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
});
