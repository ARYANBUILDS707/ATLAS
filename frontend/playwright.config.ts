import { defineConfig, devices } from "@playwright/test";

// Real backend, real worker processes, production build. The ATLAS database container must be
// running. Uses its own ports, database (atlas_e2e) and build directory, so it never disturbs a
// running development stack.
const WEB = Number(process.env.ATLAS_E2E_WEB_PORT ?? 3100);
const API = Number(process.env.ATLAS_E2E_API_PORT ?? 8101);

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 120_000,
  use: { baseURL: `http://localhost:${WEB}` },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
  webServer: [
    {
      command: "uv run python ../scripts/e2e_database.py && uv run python -m atlas_api",
      cwd: "../backend",
      url: `http://127.0.0.1:${API}/api/v1/health`,
      reuseExistingServer: false,
      env: {
        POSTGRES_DB: "atlas_e2e",
        ATLAS_API_PORT: String(API),
        ATLAS_CORS_ORIGINS: `http://localhost:${WEB}`,
        ATLAS_ARTIFACT_ROOT: "artifacts/e2e",
      },
    },
    {
      command: `pnpm build && pnpm exec next start --hostname 127.0.0.1 --port ${WEB}`,
      url: `http://localhost:${WEB}`,
      reuseExistingServer: false,
      timeout: 240_000,
      env: {
        NEXT_PUBLIC_API_BASE_URL: `http://localhost:${API}/api/v1`,
        ATLAS_NEXT_DIST: ".next-e2e",
        // Offline by default: the neutral grid. Showcase tests switch to a tiled basemap.
        NEXT_PUBLIC_ATLAS_BASEMAP: "neutral",
        NEXT_TELEMETRY_DISABLED: "1",
      },
    },
  ],
});
