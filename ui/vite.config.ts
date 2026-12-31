import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";
import { defineConfig } from "vitest/config";

export default defineConfig({
  // The app serves one page without any other files.
  plugins: [react(), viteSingleFile()],
  build: {
    outDir: "../src/openfpvassistant/web",
    // The icons are there too.
    emptyOutDir: false,
    // WebKit of macOS 13, and Qt's Chromium on Linux.
    target: ["safari16.4", "chrome118"],
  },
  // The backend for "npm run dev": openfpvassistant app --demo --port 8765 --no-browser
  server: {
    // The app prints a link with this address.
    host: "127.0.0.1",
    proxy: { "/api": { target: "http://127.0.0.1:8765", changeOrigin: true } } },
  test: { environment: "jsdom", setupFiles: "src/test/setup.ts" },
});
