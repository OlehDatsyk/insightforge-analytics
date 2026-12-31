import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { defineConfig } from "@playwright/test";

const port = Number(process.env.E2E_PORT ?? 8099);
// A new, empty data folder for every run. The workers read the config again and must see the same one.
process.env.E2E_DATA ??= mkdtempSync(path.join(tmpdir(), "insightforge-e2e-"));
const python = process.env.E2E_PYTHON ?? (process.platform === "win32" ? ".venv\\Scripts\\python" : ".venv/bin/python");

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  workers: process.env.CI ? 2 : 3,
  retries: 0,
  timeout: 120_000,
  // Imports of all tests wait in one queue, which takes a while on a busy or small computer.
  expect: { timeout: 40_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "line",
  use: { baseURL: `http://127.0.0.1:${port}`, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", testIgnore: /phone/, use: { viewport: { width: 1360, height: 900 } } },
    { name: "phone", testMatch: /phone/, use: { viewport: { width: 375, height: 780 }, hasTouch: true, isMobile: true } },
  ],
  webServer: {
    command: `${python} -m app.cli serve --host 127.0.0.1`,
    cwd: "../backend",
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    stderr: "ignore",
    timeout: 60_000,
    env: { PORT: String(port), DATA_DIR: process.env.E2E_DATA, RATE_LIMITS_ENABLED: "false", DATABASE_URL: process.env.E2E_DATABASE_URL ?? "" },
  },
});
