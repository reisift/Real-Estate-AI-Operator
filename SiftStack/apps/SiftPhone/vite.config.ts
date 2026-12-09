import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8787",
        timeout: 120_000,
        proxyTimeout: 120_000,
      },
      "/twiml": {
        target: "http://localhost:8787",
        timeout: 120_000,
        proxyTimeout: 120_000,
      },
    },
  },
});
