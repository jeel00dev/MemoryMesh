import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `npm run dev` serves the UI on :5173 and forwards the API to `mm serve` on :8700.
const api = "http://127.0.0.1:8700";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/v1": api, "/docs": api, "/openapi.json": api } },
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 700 },
});
