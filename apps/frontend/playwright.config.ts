import { defineConfig } from "@playwright/test";

/**
 * End-to-end tests against the running stack (`docker compose up`), Sprint 4 gate:
 * order -> KOT -> bill -> split pay -> print.
 *
 *   E2E_PASSWORD=dev-owner-pass-123 pnpm e2e
 *
 * Uses the installed Google Chrome (channel "chrome"), so no browser download is
 * needed. E2E_BASE defaults to the seeded Desi Rasoi tenant behind the proxy.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE ?? "http://desirasoi.localhost",
    channel: process.env.E2E_CHANNEL ?? "chrome",
    headless: true,
    viewport: { width: 1440, height: 960 },
    trace: "retain-on-failure",
  },
});
