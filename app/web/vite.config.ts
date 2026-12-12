import { execFileSync } from "node:child_process";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/** Build commit: VITE_GIT_SHA if CI sets it, else the checkout's HEAD, else "unknown". */
function buildSha(): string {
  if (process.env.VITE_GIT_SHA) return process.env.VITE_GIT_SHA;
  try {
    return execFileSync("git", ["rev-parse", "--short", "HEAD"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim() || "unknown";
  } catch {
    return "unknown";
  }
}

// The dev server proxies /api to the terminal API on loopback.
export default defineConfig({
  plugins: [react()],
  define: { __BUILD_SHA__: JSON.stringify(buildSha()), __BUILD_TIME__: JSON.stringify(new Date().toISOString()) },
  server: {
    host: "localhost",
    port: 5173,
    strictPort: true,
    proxy: { "/api": { target: "http://localhost:8080", changeOrigin: false } },
  },
  build: { sourcemap: false, manifest: true },
  test: { environment: "node", include: ["src/**/*.test.{ts,tsx}", "tests/**/*.test.{ts,mjs}"] },
});
