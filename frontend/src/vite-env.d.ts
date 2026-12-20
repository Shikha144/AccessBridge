/// <reference types="vite/client" />

interface ImportMetaEnv {
  // Optional, env-gated observability (see lib/observability.ts). Unset = no telemetry.
  readonly VITE_SENTRY_DSN?: string;
  readonly VITE_ANALYTICS_URL?: string;
  // Optional absolute FastAPI origin for split frontend/backend deployments.
  readonly VITE_API_BASE?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
