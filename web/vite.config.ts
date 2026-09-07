// vitest re-exports vite's defineConfig with the `test` block typed
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// The API runs on 8530 in development; production serves web/dist from the
// same FastAPI process, so /api is same-origin in both cases.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": { target: "http://127.0.0.1:8530", changeOrigin: false } } },
  build: {
    outDir: "dist",
    sourcemap: false,
    // Charts and the data layer change far less often than app code; give them their own cached chunks
    rollupOptions: { output: { manualChunks: { charts: ["recharts"], vendor: ["react", "react-dom", "@tanstack/react-query", "zustand"] } } },
  },
  test: { environment: "jsdom", globals: true, setupFiles: ["./tests/setup.ts"], include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"] },
});
