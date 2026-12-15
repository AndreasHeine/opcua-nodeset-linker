import { defineConfig } from "@playwright/test";

/**
 * Integration tests run the *built* app against the vendored Pyodide worker — no mocked engine.
 * `vite preview` serves `dist/` (which includes `public/vendor/`), so the same offline bundle a
 * static host would ship is what gets exercised.
 */
export default defineConfig({
  testDir: "tests/browser",
  timeout: 60_000,
  expect: { timeout: 30_000 },
  webServer: {
    command: "npx vite preview --port 4173 --strictPort",
    url: "http://localhost:4173",
    reuseExistingServer: !process.env.CI,
  },
  projects: [{ name: "chromium", use: { browserName: "chromium", baseURL: "http://localhost:4173" } }],
});
