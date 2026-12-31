import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  root: "web",
  plugins: [react()],
  server: {
    port: 5177,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8791",
        timeout: 120_000,
        proxyTimeout: 120_000,
      },
    },
  },
  build: {
    outDir: "../dist",
    emptyOutDir: true,
  },
});
