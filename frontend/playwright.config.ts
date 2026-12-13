import { defineConfig, devices } from "@playwright/test";

// Uses the real backend and a production build. The ATLAS database must be running.
export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 90_000,
  use: { baseURL: "http://localhost:3000" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "uv run python -m atlas_api",
      cwd: "../backend",
      url: "http://127.0.0.1:8001/api/v1/health",
      reuseExistingServer: false,
    },
    {
      command: "pnpm build && pnpm start",
      url: "http://localhost:3000",
      reuseExistingServer: false,
      timeout: 180_000,
    },
  ],
});
