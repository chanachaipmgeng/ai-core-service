import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

/*
 * Vite inlines VITE_* values into the static bundle that anyone on :8092 can read.
 * Refuse to build with one that looks like a credential (ADR-017): the operator pastes
 * a key at runtime instead.
 */
const SECRET_NAME = /(KEY|SECRET|TOKEN|PASSWORD|CREDENTIAL)/i;

function refuseSecretEnv(mode: string): void {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const bad = Object.keys(env).filter((name) => SECRET_NAME.test(name) && env[name] !== "");
  if (bad.length) {
    throw new Error(
      `Refusing to build the console with ${bad.join(", ")} set: VITE_* values are public in the ` +
        "bundle. Unset it and paste the key in Settings at runtime (docs/adr/017-console-runtime-key.md).",
    );
  }
}

export default defineConfig(({ mode }) => {
  refuseSecretEnv(mode);
  return {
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
  };
});
