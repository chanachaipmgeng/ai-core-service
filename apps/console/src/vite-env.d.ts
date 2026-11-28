/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_GATEWAY_URL?: string;
  readonly VITE_FACE_URL?: string;
  readonly VITE_VISION_URL?: string;
  readonly VITE_REGISTRY_URL?: string;
  readonly VITE_API_KEY?: string;
  readonly VITE_USE_PROXY?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
