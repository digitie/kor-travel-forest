import { defineConfig } from "@playwright/test";
import { LOOPBACK_HOSTS, shared } from "./playwright.shared";

if (!LOOPBACK_HOSTS.includes(new URL(shared.use.baseURL).hostname)) throw new Error("Ops cutover integration requires loopback.");
export default defineConfig({
  ...shared,
  testMatch: "ops-cutover.integration.ts",
  reporter: "list",
  projects: shared.projects.slice(0, 1),
});
