import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The build goes straight into the Python package, so `pip install gpuflare` ships the UI and users never need Node.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../src/gpuflare/web", emptyOutDir: true, assetsDir: "assets", sourcemap: false },
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },   // dev: run `GPUFLARE_TOKEN=... gpuflare serve --port 8765`
});
