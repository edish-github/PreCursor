import { defineConfig } from "@playwright/test";

// Runs against the real results in data/release, so it needs `precursor release` first.
export default defineConfig({
  testDir: "tests",
  fullyParallel: true,
  workers: 4,
  timeout: 30_000,
  reporter: "line",
  use: {
    actionTimeout: 8000,
    baseURL: "http://127.0.0.1:8031",
    channel: "chrome",
    launchOptions: { args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"] },
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 900 } } },
    { name: "phone", use: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } },
  ],
  webServer: {
    command: "uv run uvicorn precursor.api.main:app --port 8031 --log-level warning",
    cwd: "..",
    url: "http://127.0.0.1:8031/api/v1/health",
    reuseExistingServer: false,
  },
});
