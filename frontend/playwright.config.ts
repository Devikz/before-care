import { defineConfig } from "@playwright/test";

const executablePath = process.env.BEFORE_CARE_BROWSER;

export default defineConfig({
  testDir: "e2e",
  workers: 1,
  use: {
    baseURL: process.env.BEFORE_CARE_PREVIEW_URL || "http://127.0.0.1:4173",
    browserName: "chromium",
    launchOptions: executablePath ? { executablePath } : {},
    trace: "retain-on-failure",
  },
});
