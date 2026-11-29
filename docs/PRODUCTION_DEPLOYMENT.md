# Production Deployment Guide — PADAM (KTU AI Academic Assistant)

This guide documents the production deployment procedure for the PADAM KTU AI Academic Assistant.
It covers architecture requirements, environment configuration, database migration, external service integrations, containerization, and operational diagnostics.

---

## 1. Architecture Overview & Required Services

PADAM is composed of two primary tiers and four managed cloud dependencies:

```
[Student / Admin Browsers]
           │
     HTTPS │ (CORS Protected)
           ▼
 ┌───────────────────┐        ┌────────────────────────────────────┐
 │  React Frontend   │        │     FastAPI Production Backend     │
 │ (Nginx / Static)  │───────▶│ (Uvicorn, Rate Limiter, Security)  │
 └───────────────────┘        └─────────────────┬──────────────────┘
                                                │
             ┌─────────────────┬────────────────┼─────────────────┐
             ▼                 ▼                ▼                 ▼
   ┌─────────────────┐ ┌──────────────┐ ┌──────────────┐ ┌───────────────┐
   │    Supabase     │ │ Qdrant Cloud │ │ Google Gemini│ │ Groq Fallback │
   │ PostgreSQL & S3 │ │ Vector Store │ │  (Primary)   │ │  (Llama 3.3)  │
   └─────────────────┘ └──────────────┘ └──────────────┘ └───────────────┘
```

### Required Managed Cloud Services
1. **Supabase PostgreSQL**: Relational store for users, profiles, documents, chunks, quizzes, tasks, and RAG evaluation.
2. **Supabase Storage** (or S3-compatible object storage): Authoritative repository storing uploaded PDF academic documents.
3. **Qdrant Cloud**: 384-dimensional dense vector database with academic metadata payload indexing.
4. **Google Gemini Flash API**: Primary LLM for academic retrieval synthesis, quiz generation, and study recommendations.
5. **Groq API**: High-speed secondary fallback LLM when Gemini experiences rate limits or transient outages.

---

## 2. Required Production Environment Variables

All secrets must be injected securely via cloud secret managers or environment variables. **Never commit secrets into source control.**

| Variable | Description | Example / Note |
|---|---|---|
| `APP_ENV` | Application environment | `production` |
| `DATABASE_URL` | Async PostgreSQL connection string | `postgresql+asyncpg://postgres:[pwd]@db.[id].supabase.co:5432/postgres` |
| `DATABASE_POOL_SIZE` | SQLAlchemy connection pool size | `10` |
| `DATABASE_MAX_OVERFLOW` | Allowed burst connections | `20` |
| `DATABASE_POOL_TIMEOUT` | Connection acquisition timeout | `30` |
| `DATABASE_POOL_RECYCLE` | Stale connection recycle interval | `1800` (prevents closed SSL disconnects) |
| `JWT_SECRET_KEY` | 32+ char secret for JWT signing | Generate via `openssl rand -hex 32` |
| `JWT_ALGORITHM` | Cryptographic algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifespan | `60` |
| `CORS_ORIGINS` | Explicit allowed domains (JSON or CSV) | `["https://padam.ktu.edu","https://app.padam.ai"]` |
| `ALLOW_WILDCARD_CORS_PROD` | Disallow `*` in production | `false` |
| `RATE_LIMIT_ENABLED` | Enable sliding-window rate limiting | `true` |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | General endpoint limit | `60` |
| `RATE_LIMIT_EXPENSIVE_PER_MINUTE` | Limit for LLM/upload/quiz endpoints | `20` |
| `SUPABASE_URL` | Supabase project URL | `https://[project-id].supabase.co` |
| `SUPABASE_BUCKET` | Storage bucket for PDFs | `ktu-documents` |
| `SUPABASE_SERVICE_KEY` | Admin service role key (Backend only) | Keep private, never expose to frontend |
| `QDRANT_URL` | Qdrant cluster endpoint | `https://[cluster-id].aws.cloud.qdrant.io` |
| `QDRANT_API_KEY` | Qdrant cluster API key | Secure token |
| `QDRANT_COLLECTION_NAME` | Vector collection name | `ktu_s7_knowledge` |
| `LLM_PROVIDER` | Primary LLM provider | `gemini` |
| `GEMINI_API_KEY` | Google AI Studio API key | Secure token |
| `GROQ_API_KEY` | Groq Console API key | Fallback token |
| `LOG_LEVEL` | Production log verbosity | `INFO` |

---

## 3. Supabase Setup & Storage Configuration

1. Create a project in [Supabase](https://supabase.com).
2. Note the database connection string from **Project Settings -> Database -> Connection string** (choose `URI` and prepend driver: `postgresql+asyncpg://`).
3. Under **Storage**, create a new bucket named `ktu-documents`.
   - Set bucket to **Private** (authenticated admin access only).
   - Under **Policies**, ensure that only the service role key has direct upload/read permissions.
4. Retrieve the `service_role` key from **Project Settings -> API**.
   - **CRITICAL**: The service role key is strictly for the backend service. Never supply this key to the frontend application.

---

## 4. Qdrant Cloud Setup

1. Create a cluster on [Qdrant Cloud](https://cloud.qdrant.io).
2. Obtain the **Cluster URL** and **API Key**.
3. The application automatically creates the collection `ktu_s7_knowledge` with dimension `384` (Cosine distance) and configures keyword payload indexes (`subject_code`, `semester`, `branch`, `document_type`, `module`, `document_id`) upon initial document upload or readiness check.

---

## 5. LLM Provider Configuration & Failover

PADAM utilizes an automated fallback hierarchy:
```
Gemini Flash (Primary) ──[on 429/500/timeout]──▶ Groq LLaMA 3.3 (Fallback) ──[on failure]──▶ Safe API Error
```
1. Set `LLM_PROVIDER=gemini`.
2. Configure both `GEMINI_API_KEY` and `GROQ_API_KEY`.
3. If retrieval relevance is insufficient (below score `0.50`), PADAM strictly refrains from calling any LLM to ensure no hallucinations or ungrounded responses occur.

---

## 6. Database Migration Workflow

PADAM migrations are managed with Alembic.

### Production Migration Command
Run this command from the `backend/` directory once per deployment:
```bash
alembic upgrade head
```
- **Rule**: Never run migrations inside the application container worker processes. Run migrations as a pre-deploy release step or dedicated job.
- **Rule**: Never run `alembic stamp` or `alembic downgrade` in production without prior full database backups.

---

## 7. Backend Container Deployment

The backend `Dockerfile` is a multi-stage, non-root image optimized for production container platforms (AWS ECS, Google Cloud Run, Azure Container Apps, Kubernetes, Nomad, or standalone Docker engine).

### Build and Run
```bash
cd backend
docker build -t padam-backend:latest .

docker run -d \
  --name padam-backend \
  -p 8000:8000 \
  --env-file .env.production \
  padam-backend:latest
```

The container automatically listens on port `8000` (or the `$PORT` assigned by cloud providers) using `uvicorn` with multiple workers.

---

## 8. Frontend Deployment

### Option A: Static Hosting (Cloudflare Pages, Vercel, S3 + CloudFront)
1. Configure frontend environment in `frontend/.env.production`:
   ```bash
   VITE_API_BASE_URL=https://api.yourdomain.com/api/v1
   VITE_APP_ENV=production
   ```
2. Build static production distribution:
   ```bash
   cd frontend
   npm ci
   npm run build
   ```
3. Deploy the resulting `dist/` directory to your static hosting CDN.

### Option B: Docker Container (Nginx)
```bash
cd frontend
docker build -t padam-frontend:latest .
docker run -d -p 80:80 padam-frontend:latest
```

---

## 9. CORS & Security Hardening

- In production, PADAM strictly prohibits `allow_origins=["*"]` when authentication is active.
- Startup validation immediately aborts execution if wildcard CORS is detected in production.
- Configure explicit origins:
  ```env
  CORS_ORIGINS=["https://padam.yourdomain.com"]
  ```
- PADAM automatically injects HTTP security headers on all responses:
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `X-XSS-Protection: 1; mode=block`
  - `Referrer-Policy: strict-origin-when-cross-origin`
  - `Strict-Transport-Security: max-age=31536000; includeSubDomains` (when `APP_ENV=production`)

---

## 10. Health & Readiness Endpoints

Load balancers, orchestrators (Kubernetes, AWS ECS), and monitoring probes must use the dedicated health endpoints:

### Liveness Probe
- **Endpoint**: `GET /health` (or `GET /api/v1/health`)
- **Purpose**: Verifies that the FastAPI process is responsive.
- **Status Code**: `200 OK`

### Readiness Probe
- **Endpoint**: `GET /ready` (or `GET /api/v1/ready`)
- **Purpose**: Verifies that critical external dependencies (PostgreSQL database, Qdrant Cloud cluster, configuration) are functional.
- **Status Code**: `200 OK` if all checks pass; `503 Service Unavailable` if any dependency fails.
- **Payload**:
  ```json
  {
    "status": "ready",
    "environment": "production",
    "version": "1.0.0",
    "timestamp": "2026-10-03T16:00:00Z",
    "checks": {
      "database": "ok",
      "qdrant": "ok",
      "configuration": "ok"
    }
  }
  ```

---

## 11. Initial Admin Account Creation

To bootstrap the system and access administrative features (content health, document upload, RAG evaluation):

1. Register an initial user through the API or frontend (`POST /api/v1/auth/register`).
2. Connect to the PostgreSQL database using an admin tool or psql:
   ```sql
   UPDATE users SET role = 'admin' WHERE email = 'your-admin@domain.com';
   ```
3. Subsequent logins for this account will possess full administrative privileges.

---

## 12. Rate Limiting & Horizontal Scaling Notes

- PADAM features built-in in-memory sliding-window rate limiting (default: 60 req/min for standard endpoints, 20 req/min for expensive operations like chat, quiz generation, and document processing).
- When a limit is reached, HTTP `429 Too Many Requests` is returned with a `Retry-After` header.
- **Architectural Note for Horizontal Clustering**: The in-memory limiter operates on a per-process basis. If deploying multiple backend replicas behind a load balancer, configure rate limiting at the ingress/API gateway layer (e.g. Cloudflare, AWS WAF, or NGINX) to enforce cluster-wide limits across all replicas.

---

## 13. Rollback Procedure

If a deployment encounters issues:
1. Revert container image tag to previous stable build:
   ```bash
   docker run ... padam-backend:previous-tag
   ```
2. If database schema was upgraded, review migration downgrade script:
   ```bash
   alembic downgrade -1
   ```
3. Verify cluster readiness via `GET /ready`.

---

## 14. Troubleshooting

| Symptom | Cause | Solution |
|---|---|---|
| Startup fails with `RuntimeError: Production Configuration Validation Failed` | Default dev secret key, wildcard CORS, or missing API keys | Update environment variables with secure, non-default values |
| `GET /ready` returns 503 | Database or Qdrant connection unreachable | Check network connectivity, security groups, and credentials |
| Upload fails with `HTTP 400: File exceeds maximum allowed size` | PDF exceeds 50 MB | Compress PDF or split into chapters before uploading |
| Students receive HTTP 429 | Rate limit exceeded | Wait 60s or adjust `RATE_LIMIT_REQUESTS_PER_MINUTE` if needed |
