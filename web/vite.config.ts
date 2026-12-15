import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vite";

/**
 * The app ships as static files: no backend, no CDN, no dev proxy.  Everything the runtime
 * needs lives under `public/vendor/` (hash-verified by `scripts/vendor.mjs`), so `dist/` runs
 * offline from any static host.
 */
export default defineConfig({
  plugins: [svelte()],
  build: {
    target: "es2022",
  },
  server: { port: 5173 },
});
