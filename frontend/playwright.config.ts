import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  fullyParallel: false,
  workers: 1,
  webServer: {
    command:
      "DEVFORGE_AUTH_PASSWORD='DEVFORGE-LOCAL-TEST-ONLY-20261206-32CHAR' DEVFORGE_DATA_DIR=/tmp/devforge-e2e-playwright DEVFORGE_CORS_ORIGINS=http://127.0.0.1:15181 DEVFORGE_API_PORT=18000 bash ../scripts/playwright-e2e.sh",
    url: "http://127.0.0.1:15181",
    reuseExistingServer: false,
    timeout: 60_000,
  },
  expect: { timeout: 10_000 },
  use: {
    baseURL: "http://127.0.0.1:15181",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "wide", use: { ...devices["Desktop Chrome"], viewport: { width: 1920, height: 1080 } } },
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
    { name: "laptop", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } } },
    { name: "tablet-landscape", use: { ...devices["Desktop Chrome"], viewport: { width: 1024, height: 768 } } },
    { name: "tablet", use: { ...devices["iPad Mini"], browserName: "chromium" } },
    { name: "mobile", use: { ...devices["iPhone 13"], browserName: "chromium" } },
    { name: "small-mobile", use: { ...devices["iPhone SE"], browserName: "chromium", viewport: { width: 360, height: 800 } } },
  ],
});
