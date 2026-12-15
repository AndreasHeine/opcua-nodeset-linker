import { defineConfig } from "vitest/config";

/**
 * State, i18n and protocol logic are tested without a browser.  The engine itself is never
 * mocked: it is exercised in the Playwright suite against the real Pyodide worker.
 */
export default defineConfig({
  test: {
    include: ["tests/**/*.test.ts"],
    environment: "node",
  },
});
