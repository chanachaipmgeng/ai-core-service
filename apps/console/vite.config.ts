import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), ...(process.env.VITEST ? [] : [tailwindcss()])],
  server: {
    host: "0.0.0.0",
    port: 8092,
    proxy: {
      "/v1": {
        target: "http://127.0.0.1:8093",
        changeOrigin: true,
      },
      "/health": {
        target: "http://127.0.0.1:8093",
        changeOrigin: true,
      },
      "/proxy/gateway": {
        target: "http://127.0.0.1:8088",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/proxy\/gateway/, ""),
      },
      "/proxy/face": {
        target: "http://127.0.0.1:8089",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/proxy\/face/, ""),
      },
      "/proxy/vision": {
        target: "http://127.0.0.1:8090",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/proxy\/vision/, ""),
      },
      "/proxy/registry": {
        target: "http://127.0.0.1:8091",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/proxy\/registry/, ""),
      },
    },
  },
  preview: { host: "0.0.0.0", port: 8092 },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
