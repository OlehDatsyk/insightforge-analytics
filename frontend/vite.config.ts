import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.API_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "~": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { port: 5173, proxy: { "/api": { target: api } } },
  // Fonts and images stay files: the content security policy does not allow data: fonts.
  build: { assetsInlineLimit: 0, chunkSizeWarningLimit: 600 },
  test: { include: ["src/**/*.test.ts", "src/**/*.test.tsx"] },
});
