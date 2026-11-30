/// <reference types="vite/client" />

/* The theme test reads styles.css from disk. These cover only the calls it makes. */
declare module "node:fs" {
  export function readFileSync(path: string, encoding: "utf8"): string;
}

declare module "node:path" {
  export function dirname(path: string): string;
  export function resolve(...paths: string[]): string;
}

declare module "node:url" {
  export function fileURLToPath(url: string): string;
}

interface ImportMetaEnv {
  readonly VITE_API_KEY?: string;
  readonly VITE_USE_PROXY?: string;
  readonly VITE_USE_MGMT?: string;
  readonly VITE_MGMT_URL?: string;
  readonly VITE_MGMT_SAME_ORIGIN?: string;
  readonly VITE_GATEWAY_URL?: string;
  readonly VITE_FACE_URL?: string;
  readonly VITE_VISION_URL?: string;
  readonly VITE_REGISTRY_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
