import { defineConfig, devices } from "@playwright/test";

/** Runs against the real stack from `make up`, in test mode. */
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  workers: 3,
  timeout: 45_000,
  use: { baseURL: process.env.BASE_URL ?? "http://localhost:8080", ...devices["Desktop Chrome"] },
});
