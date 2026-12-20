# Multi-Project Integration & Local-to-Server Runbook

Single shared AI Core (`ai-core-service`) connected to `AI_Portfolio`, `myTask`, `SentinelVision`, and `AI_VISION` over an external Docker network (`ai-core-net`), using production-like security, Redis job/control state, pgvector RAG, and scoped DB-issued keys.

## Topology & Port Map

| Stack | Compose Files | Host Ports | In-Docker Core Target |
|---|---|---|---|
| **ai-core** | `deploy/docker-compose*.yml` + `deploy/docker-compose.shared-net.yml` (+ `obs.yml` with `-Obs`) | Console `:8092` · BFF `:8093` · Postgres `127.0.0.1:5435` · Upstreams `127.0.0.1:8088–8091` · MinIO `:9000/:9001` · Prom `127.0.0.1:9095` · Jaeger `127.0.0.1:16687` | `http://ai-core-mgmt:8093` |
| **AI_Portfolio** | `docker-compose.yml` + `docker-compose.ai-core.yml` | Web `:18080` | Reads `.env.ai-core` |
| **myTask** | `docker-compose.yml` + `docker-compose.ai-core.yml` | Web `:8080` · API `:3000` · DB `:5433` · Adminer `:8085` | Reads `.env.ai-core` |
| **SentinelVision** | `docker-compose.yml` + `docker-compose.ai-core.yml` (+ `docker-compose.cpu.yml` with `-Gpu` / `-CpuProducts`) | Web `:8880` · DB `127.0.0.1:5434` · MediaMTX UDP `:8190` | Reads `.env.ai-core` |
| **AI_VISION** | `docker-compose.yml` + `docker-compose.ai-core.yml` (+ `docker-compose.worker-cpu.yml` with `-Gpu` / `-CpuProducts`) | Web `:4200` · API `:8000` · DB `:5432` · Grafana `:3002` | Reads `.env.ai-core` |

## Daily Commands (Windows PowerShell)

```powershell
# 1. Start shared AI Core (fast CPU/mock mode; Redis + job-worker + pgvector + PROXY_API_KEY)
.\scripts\dev-stack.ps1 -Action up -Targets core

# 2. Bootstrap / verify scoped DB keys -> writes untracked .env.ai-core per repo
.\scripts\bootstrap-projects.ps1

# 3. Start product suites (grouped to save RAM, or -Suite all)
.\scripts\dev-stack.ps1 -Action up -Suite text -NoBuild
.\scripts\dev-stack.ps1 -Action up -Suite vision -CpuProducts

# 4. Run full automated cross-repo E2E verification
.\scripts\e2e-integration.ps1 -Suite all
```

### Live Gemini + Live CUDA GPU Mode (RTX 5050 8 GB)

1. Set `GOOGLE_API_KEY=...` in `ai-core-service/.env` (required for live Gateway LLM/STT/TTS/Google Embeddings and Nano Banana 3 image generation).
2. Build and start `ai-core` on CUDA 12.8 GPU while offloading `SentinelVision` & `AI_VISION` to CPU:

```powershell
.\scripts\dev-stack.ps1 -Action up -Targets core -Gpu -Build -Obs
.\scripts\dev-stack.ps1 -Action up -Targets sentinel,vision -Gpu
.\scripts\e2e-integration.ps1 -Suite vision
```

## Onboarding a Future Project

Register a new project in Postgres with least-privilege scopes and generate its untracked `.env.ai-core` in one command:

```powershell
.\scripts\onboard-project.ps1 `
  -ProjectId billing-copilot `
  -Name "Billing Copilot" `
  -Scopes gateway,ocr,rag `
  -RateLimitPerMin 300 `
  -TokenQuota 1000000 `
  -EnvOutPath d:\Project\myProject\billing-copilot\.env.ai-core
```

Add `docker-compose.ai-core.yml` in the new repo attaching its API service to `ai-core-net` (`external: true`) and loading `.env.ai-core`.

## Staging / Production Promotion Checklist

1. Generate strong random `CORE_API_KEYS` (>= 24 chars) and a distinct `PROXY_API_KEY` (= `UPSTREAM_API_KEYS`).
2. Set `APP_ENV=production`, `CORS_ALLOW_ORIGINS=https://console.example.com`, and non-default `OPS_POSTGRES_PASSWORD` / `OPS_DATABASE_URL`.
3. Keep `UPSTREAM_BIND=127.0.0.1` (or omit host port publishing completely) so every client passes through `mgmt` BFF quota/audit/breaker controls.
4. Rotate keys per project anytime with `.\scripts\bootstrap-projects.ps1 -Rotate` or `onboard-project.ps1 -Rotate`.
