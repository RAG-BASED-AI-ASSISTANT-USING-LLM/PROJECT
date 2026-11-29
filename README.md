# KTU AI — RAG-Based Intelligent Academic Assistant for KTU Students Using Large Language Models

> **Official Project Title:** *RAG-Based Intelligent Academic Assistant for KTU Students Using Large Language Models* (codebase/UI branding: **PADAM — KTU AI Academic Assistant**)

An end-to-end, syllabus-grounded academic learning platform built for APJ Abdul Kalam Technological University (KTU) engineering students. It combines a **FastAPI** asynchronous backend, **Hybrid Retrieval-Augmented Generation (RAG)** over **Qdrant Cloud** dense vectors and **BM25** lexical search, **Google Gemini** (with **Groq** fallback), **Supabase** PostgreSQL & object storage, and a **React 19 + TypeScript + Vite** frontend featuring student learning workflows and an admin management console.

---

## Table of Contents

1. [Project Introduction](#1-project-introduction)
2. [Project Objectives](#2-project-objectives)
3. [Complete Technology Stack](#3-complete-technology-stack)
4. [Features & Modules (Implemented vs. Planned)](#4-features--modules-implemented-vs-planned)
5. [System Architecture](#5-system-architecture)
6. [Frontend Architecture](#6-frontend-architecture)
7. [Backend Architecture](#7-backend-architecture)
8. [Database Architecture & Migrations](#8-database-architecture--migrations)
9. [Supabase Configuration](#9-supabase-configuration)
10. [Qdrant Configuration](#10-qdrant-configuration)
11. [RAG Workflow & Relevance Validation](#11-rag-workflow--relevance-validation)
12. [Dense & BM25 Hybrid Retrieval](#12-dense--bm25-hybrid-retrieval)
13. [LLM Integration & Failover](#13-llm-integration--failover)
14. [Document Processing Pipeline](#14-document-processing-pipeline)
15. [Teammate Onboarding & Setup Guide](#15-teammate-onboarding--setup-guide)
16. [Backend Setup](#16-backend-setup)
17. [Frontend Setup](#17-frontend-setup)
18. [Environment Variables & External Services](#18-environment-variables--external-services)
19. [Database Migration Instructions](#19-database-migration-instructions)
20. [Running the Application](#20-running-the-application)
21. [Testing Instructions](#21-testing-instructions)
22. [Evaluation & Benchmarking Instructions](#22-evaluation--benchmarking-instructions)
23. [Common Troubleshooting](#23-common-troubleshooting)
24. [Known Limitations & Unresolved Issues](#24-known-limitations--unresolved-issues)
25. [Future Development Work](#25-future-development-work)
26. [Additional Documentation](#26-additional-documentation)

---

## 1. Project Introduction

Engineering students under KTU often juggle scattered lecture PDFs, slide decks, previous-year question papers (PYQs), and syllabus modules without a unified way to ask syllabus-accurate questions or track exam readiness. General-purpose LLM chatbots frequently hallucinate non-KTU content or lack module/page citations.

**KTU AI (PADAM)** solves this by grounding AI explanations, daily study tasks, knowledge-check quizzes, and PYQ-aligned exam practice strictly in administrator-curated KTU notes, syllabi, and PYQ documents stored in cloud object storage, indexed in PostgreSQL and Qdrant Cloud, and validated against relevance thresholds before invoking an LLM.

---

## 2. Project Objectives

- **Syllabus-Grounded Academic Q&A:** Answer student queries strictly from uploaded KTU materials with module and page citations (`PromptBuilder` + `RetrievalValidationService`), refusing out-of-domain or ungrounded queries.
- **Hybrid Retrieval Precision:** Combine dense semantic search (`BAAI/bge-small-en-v1.5` via Qdrant) with domain-tokenized BM25 keyword matching (`rank-bm25`) to handle exact KTU terminology, subject codes, and algorithms (e.g., `CST401`, `A*`, `TCP/IP`).
- **Active Practice & Exam Readiness:** Provide AI-generated Knowledge Checks, KTU PYQ-driven Exam Practice (Part A short answers & Part B essays), and Adaptive Study Recommendations.
- **Progress, Mastery & Gamification:** Track subject/topic mastery, daily study streaks, point transactions, badges, notifications, and semester leaderboards.
- **Administrative Governance & Observability:** Equip admins with subject/document CRUD, async ingestion job monitoring, Qdrant-vs-DB consistency checks, and live RAG evaluation analytics.

---

## 3. Complete Technology Stack

### Backend (`backend/`)
| Layer | Technology / Library | Purpose |
|---|---|---|
| Framework | FastAPI (`>=0.115.0`), Uvicorn (`>=0.32.0`) | Async REST API, OpenAPI docs, lifespan hooks |
| Validation & Config | Pydantic v2 (`>=2.10.0`), `pydantic-settings` | Request/response schemas and typed `.env` config |
| ORM & Migrations | SQLAlchemy 2.x Async (`>=2.0.36`), Alembic (`>=1.14.0`) | Async DB models & reversible schema migrations |
| Database Drivers | `asyncpg` (PostgreSQL), `aiosqlite` (isolated tests/local) | Supabase PostgreSQL in prod, in-memory SQLite in pytest |
| Auth & Security | `bcrypt`, `pyjwt[crypto]`, custom rate limiter & security headers | JWT Bearer auth, RBAC (`student` / `admin`), abuse limits |
| Cloud Storage | `boto3` (S3-compatible), `httpx` (Supabase Storage REST) | PDF/PPTX storage without local disk persistence |
| Document Parsing | `pypdf` (`>=5.0.0`), `python-pptx` (`>=1.0.0`) | PDF & PPTX page/slide text extraction |
| Embeddings & Vector DB | `sentence-transformers` (`BAAI/bge-small-en-v1.5`), `qdrant-client` | 384-dim Cosine embeddings & filtered Qdrant search |
| Lexical Search | `rank-bm25` (`BM25Okapi` via `RobustBM25Okapi`) | Domain-tokenized keyword scoring |
| LLM Providers | Google Gemini REST API (`httpx`), Groq API (`httpx`), Ollama, Mock | Primary + automatic fallback generation |
| Testing | `pytest` (`>=8.3.0`), `pytest-asyncio` | Automated async API and service test suite |

### Frontend (`frontend/`)
| Layer | Technology / Library | Purpose |
|---|---|---|
| Core | React 19 (`^19.0.0`), TypeScript (`^5.7.2`), Vite (`^6.0.5`) | SPA client with lazy-loaded route code splitting |
| Routing | `react-router-dom` (`^7.0.2`) | Student & Admin route hierarchy |
| Rendering & Icons | `react-markdown`, `remark-gfm`, `lucide-react` | Markdown/table responses and UI iconography |
| Styling | Custom CSS design tokens (`frontend/src/styles.css`) | Light/dark theme, responsive `AppShell` |
| Production Serving | Nginx (`frontend/Dockerfile`, `frontend/nginx.conf`) | Static SPA bundle + gzip + security headers |

### Infrastructure & External Services
- **Supabase PostgreSQL** — primary relational store
- **Supabase Storage** (or AWS S3 / Cloudflare R2 / MinIO) — private bucket (`ktu-documents`) for PDFs/PPTX
- **Qdrant Cloud** — managed 384-dim Cosine vector store (`ktu_s7_knowledge`)
- **Google Gemini API** & **Groq API** — cloud LLM inference & failover
- **Docker** — multi-stage `backend/Dockerfile` and `frontend/Dockerfile`

---

## 4. Features & Modules (Implemented vs. Planned)

### Implemented Modules
| Module | Backend Router / Service | Frontend Page(s) | Status |
|---|---|---|---|
| **Authentication & Profiles** | `auth.py`, `profile.py`, `core/security.py` | `AuthModal.tsx`, `Settings.tsx` | Implemented |
| **Academic Content Browsing** | `academic.py` (`/subjects`, `/documents`) | `Subjects.tsx`, `SubjectDetails.tsx`, `Unit.tsx`, `PYQs.tsx`, `SubjectPYQs.tsx` | Implemented |
| **RAG Chat Assistant** | `chat.py`, `chat.py` service, `prompt_builder.py` | `Assistant.tsx`, `ChatWidget.tsx` | Implemented |
| **Hybrid Retrieval & Validation** | `retrieval.py`, `bm25.py`, `qdrant.py`, `embedding.py`, `retrieval_validator.py` | Used by Chat, Practice, Admin | Implemented (linear fusion `0.7*vec + 0.3*bm25`) |
| **Document Ingestion Pipeline** | `admin.py`, `processor.py`, `text_extractor.py`, `structure_detector.py`, `chunker.py`, `storage.py` | `AdminDocuments.tsx` | Implemented (PDF & PPTX) |
| **Knowledge Checks / Quizzes** | `quiz.py`, `question_quality.py` | `Practice.tsx` | Implemented |
| **KTU PYQ Exam Practice** | `exam_practice.py` | `Practice.tsx`, `PYQs.tsx`, `SubjectPYQs.tsx` | Implemented |
| **Daily Tasks & Verification** | `daily_task.py` | `Dashboard.tsx`, `TaskCard.tsx` | Implemented |
| **Learning Activity & Progress** | `learning.py`, `progress.py`, `dashboard.py` | `Dashboard.tsx`, `Progress.tsx` | Implemented |
| **Adaptive Study Recommendations** | `adaptive.py`, `adaptive_learning.py` | `Dashboard.tsx`, `Progress.tsx` | Implemented |
| **Gamification & Leaderboard** | `gamification.py`, `leaderboard.py` | `Achievements.tsx`, `Leaderboard.tsx`, `PointHistoryModal.tsx` | Partially tested (see [Known Issues](#24-known-limitations--unresolved-issues)) |
| **Notifications** | `notification.py` | `NotificationPopover.tsx` | Implemented |
| **Admin Console & Content Health** | `admin.py`, `content_health.py` | `AdminDashboard.tsx`, `AdminSubjects.tsx`, `AdminDocuments.tsx` | Implemented |
| **RAG Analytics & Benchmarks** | `admin.py`, `rag_evaluation.py` | `AdminRagAnalytics.tsx` | Implemented |
| **Offline Retrieval Evaluation** | `evaluation/`, `scratch/*_validated_*` | N/A (CLI scripts & PNG/CSV artifacts) | Implemented |

### Planned / Experimental (Not Yet Live in Production Request Path)
- **Cross-Encoder Neural Reranking in Live `retrieval.py`:** `HybridRetrievalService.rerank_preparation()` currently passes through normalized linear fusion scores (`0.7 * vector + 0.3 * bm25`). The RRF ($k=60$) + `cross-encoder/ms-marco-TinyBERT-L-2-v2` pipeline is implemented and benchmarked in `evaluation/run_evaluation.py` and `scratch/calculate_validated_metrics.py`, not yet wired into live chat/retrieval.
- **Full Corpus Coverage Beyond Current Indexed Subjects:** Offline benchmark audit noted CST463 Module 5 notes were not yet uploaded in the evaluated corpus snapshot (see `evaluation/audit_report.md`).
- **Production `docker-compose.yml`:** Individual `backend/Dockerfile` and `frontend/Dockerfile` exist; a unified root `docker-compose.yml` has not been added yet.

---

## 5. System Architecture

```
+-------------------------------------------------------------------+
|                     Student & Admin Browsers                      |
+---------------------------------+---------------------------------+
                                  | HTTPS (CORS + JWT Bearer)
                                  v
+---------------------------------+---------------------------------+
|         Frontend SPA (React 19 + TypeScript + Vite / Nginx)       |
|   Student Views: Dashboard, Assistant, Subjects, PYQs, Practice   |
|   Admin Views:   AdminDashboard, AdminSubjects, AdminDocuments,   |
|                  AdminRagAnalytics                                |
+---------------------------------+---------------------------------+
                                  | /api/v1/*
                                  v
+---------------------------------+---------------------------------+
|                Backend API (FastAPI + Uvicorn Async)              |
|  Middleware: RequestLogging -> SecurityHeaders -> CORS            |
|  Routers:    16 v1 routers under backend/app/api/v1/              |
|  Services:   HybridRetrieval, RetrievalValidator, PromptBuilder,  |
|              LLMService, DocumentProcessor, Quiz, ExamPractice,   |
|              AdaptiveLearning, Progress, DailyTask, Gamification  |
+-------+------------------+------------------+---------------------+
        |                  |                  |
        v                  v                  v
+---------------+  +---------------+  +-----------------------------+
|   Supabase    |  | Qdrant Cloud  |  |        LLM Providers        |
| PostgreSQL    |  | (384-dim      |  | Gemini (Primary)            |
| & Storage S3/ |  |  Cosine Index)|  |   -> Groq Llama 3.3         |
| REST Bucket   |  |               |  |      (Automatic Fallback)   |
+---------------+  +---------------+  +-----------------------------+
```

---

## 6. Frontend Architecture

Located in `frontend/`:
- **Entry & Routing (`frontend/src/main.tsx`):** Wraps routes in `AppProvider` (`src/store/AppContext.tsx`) and `AppShell` (`src/layouts/AppShell.tsx`) with `React.lazy` code splitting (eagerly loads `Dashboard`).
  - **Student Routes:** `/`, `/assistant`, `/subjects`, `/subjects/:id`, `/subjects/:id/unit/:unit`, `/pyqs`, `/pyqs/:subjectId`, `/practice`, `/progress`, `/achievements`, `/leaderboard`, `/settings`
  - **Admin Routes:** `/admin`, `/admin/subjects`, `/admin/documents`, `/admin/rag`
- **API & Auth Boundary:**
  - `frontend/src/services/api.ts` reads `import.meta.env.VITE_API_BASE_URL` (defaults to `/api/v1`) and attaches JWT Bearer tokens from `authStorage`.
  - `frontend/src/services/auth.ts` manages JWT token and safe user metadata in `localStorage` (`ktu_ai_auth_token`, `ktu_ai_user_data`).
- **Components & Types:** Modular UI components in `frontend/src/components/`, TypeScript API contracts in `frontend/src/types/index.ts`, and theme tokens in `frontend/src/styles.css`.

---

## 7. Backend Architecture

Located in `backend/`:
- **`app/main.py`:** `create_application()` configures `RequestLoggingMiddleware`, `SecurityHeadersMiddleware`, `CORSMiddleware`, global exception handlers (`StarletteHTTPException`, `RequestValidationError`, `SQLAlchemyError`, `LLMProviderError`, fallback `Exception`), `/health` & `/ready` probes, and `lifespan()` (logging init, `validate_production_config()`, `Base.metadata.create_all` schema check, and SentenceTransformer embedding warm-up).
- **`app/api/router.py` & `app/api/v1/`:** Mounts 16 routers under `/api/v1`:
  - `health.py`, `auth.py`, `profile.py`, `academic.py`, `admin.py`, `retrieval.py`, `chat.py`, `learning.py`, `daily_task.py`, `quiz.py`, `progress.py`, `adaptive.py`, `exam_practice.py`, `gamification.py`, `dashboard.py`, `notification.py`.
- **`app/core/`:** `config.py` (Pydantic `Settings` + `validate_production_config`), `security.py` (bcrypt + PyJWT), `rate_limit.py` (sliding-window limiter), `logging.py` (request ID correlation & secret masking), `security_headers.py`.
- **`app/cli/create_admin.py`:** CLI utility to create or promote an administrator user.

---

## 8. Database Architecture & Migrations

### SQLAlchemy Models (`backend/app/db/models/`)
- **Identity & Academic Structure:** `User`, `StudentProfile`, `Subject`
- **Documents & Indexing:** `AcademicDocument`, `DocumentVersion`, `DocumentProcessingJob` (`ProcessingStatus`), `DocumentChunk`
- **RAG Chat & Evaluation:** `ChatSession`, `ChatMessage`, `RAGEvaluation`, `RAGBenchmarkItem`
- **Learning, Practice & Assessment:** `LearningActivity`, `DailyTask`, `Quiz`, `QuizQuestion`, `QuizAttempt`, `QuizAnswer`
- **Gamification & Alerts:** `PointTransaction`, `Badge`, `StudentBadge`, `Notification`

### Alembic Migration Chain (`backend/alembic/versions/`)
1. `b424977aee96` — Create `users` and `student_profiles` tables
2. `4af77c169fb6` — Create `subjects`, `academic_documents`, and `document_versions` tables
3. `6d40c4fe00f6` — Create `document_processing_jobs` and `document_chunks` tables
4. `40f1e27540d9` — Create `chat_sessions` and `chat_messages` tables
5. `584cf895d8f8` — Create `learning_activities` table
6. `7abd3d083ba4` — Create `daily_tasks` table
7. `d113e0f3c90c` — Create `quizzes`, `quiz_questions`, `quiz_attempts`, and `quiz_answers` tables
8. `e2311b439f01` — Add `quiz_type` column to `quizzes`
9. `f341b529a102` — Create `rag_evaluations` and `rag_benchmark_items` tables
10. `a1e5c2b9f301` — Create `point_transactions`, `badges`, and `student_badges` tables

> **Note on `notifications`:** The `Notification` table (`app/db/models/notification.py`) does not have a dedicated Alembic migration file; it is created automatically on application startup via `Base.metadata.create_all` in `app/main.py` lifespan.

---

## 9. Supabase Configuration

Supabase powers both **PostgreSQL** and **Object Storage**:
1. **PostgreSQL:**
   - Obtain the connection URI from Supabase **Project Settings -> Database -> Connection string**.
   - Use the `postgresql+asyncpg://` scheme in `DATABASE_URL` (Alembic and `app/db/session.py` use asyncpg; `alembic/env.py` also normalizes `postgresql://` to `postgresql+asyncpg://`).
   - Tune `DATABASE_POOL_SIZE` (default `10`), `DATABASE_MAX_OVERFLOW` (`20`), `DATABASE_POOL_TIMEOUT` (`30`), and `DATABASE_POOL_RECYCLE` (`1800`) to avoid stale SSL disconnects.
2. **Object Storage (`backend/app/services/storage.py`):**
   - Create a private bucket (default `ktu-documents`) in Supabase **Storage**.
   - Configure `SUPABASE_URL`, `SUPABASE_BUCKET`, and `SUPABASE_SERVICE_KEY` (backend only — **never** expose `SUPABASE_SERVICE_KEY` to `frontend/.env`).
   - Alternatively, S3-compatible providers (AWS S3, Cloudflare R2, MinIO) are supported via `STORAGE_BUCKET`, `STORAGE_ENDPOINT`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, and `STORAGE_REGION`.

---

## 10. Qdrant Configuration

`QdrantService` (`backend/app/services/qdrant.py`) connects to **Qdrant Cloud** (or falls back to `:memory:` when `APP_ENV=test` or `QDRANT_URL` is unset):
- **Default Collection:** `ktu_s7_knowledge` (`QDRANT_COLLECTION_NAME`)
- **Vector Params:** `size=384`, `distance=Distance.COSINE` (matching `BAAI/bge-small-en-v1.5`)
- **Automatic Provisioning:** `ensure_collection()` automatically creates the collection if absent and registers payload indexes for filtered search (`document_id`, `subject`, `subject_code`, `semester`, `branch`, `document_type`, `module`, `page_number`).

---

## 11. RAG Workflow & Relevance Validation

1. **Query Context Resolution (`chat.py`):** Resolves follow-up questions against recent `ChatMessage` history and applies optional branch/semester/subject filters.
2. **Hybrid Retrieval (`retrieval.py`):** Queries Qdrant dense vectors and PostgreSQL-backed `BM25Service` in parallel and merges scores.
3. **Relevance & Grounding Gate (`retrieval_validator.py`):**
   - Filters chunks against `RETRIEVAL_MIN_SCORE` (default `0.50`) and requires at least `RETRIEVAL_MIN_RESULTS` (`1`) up to `RETRIEVAL_MAX_CONTEXT_CHUNKS` (`4`).
   - Checks substantive domain keyword overlap (ignoring generic stop words) so out-of-domain distractors and conversational filler are safely rejected instead of hallucinated.
   - If validation fails, returns `GROUNDED_UNAVAILABLE_RESPONSE` without calling an LLM.
4. **Prompt Construction (`prompt_builder.py`):** Builds KTU exam-oriented prompts enforcing strict grounding, anti-prompt-leakage rules, and structured `Sources:` citations (Subject, Module, Page).
5. **Evaluation Logging (`rag_evaluation.py`):** Logs latency, retrieval scores, and validation outcomes into `rag_evaluations`.

---

## 12. Dense & BM25 Hybrid Retrieval

Implemented in `backend/app/services/retrieval.py`, `embedding.py`, and `bm25.py`:
- **Dense Retrieval:** `EmbeddingService` encodes queries using `BAAI/bge-small-en-v1.5` (with an in-memory query cache and startup pre-warming in `main.py`), querying Qdrant with optional STAIR metadata filters. Vector cosine scores are clamped to `[0.0, 1.0]`.
- **Sparse BM25 Retrieval:** `BM25Service` uses `RobustBM25Okapi` (with positive IDF floor `0.25` for small corpora) and `academic_tokenize()`, which normalizes tokens such as `A*` / `A-star` (`a_star`) and slash protocols like `TCP/IP` (`tcp_ip`, `tcp`, `ip`). Candidate BM25 scores are normalized relative to the candidate set maximum (`min(1.0, raw / max_score)`).
- **Score Fusion:** Linear weighted combination controlled by `RETRIEVAL_VECTOR_WEIGHT` (default `0.7`) and `RETRIEVAL_BM25_WEIGHT` (default `0.3`).

---

## 13. LLM Integration & Failover

Implemented in `backend/app/services/llm/`:
- **Unified Facade (`service.py`):** `LLMService` selects the configured `LLM_PROVIDER` (`gemini`, `groq`, `ollama`, or `mock`).
- **Automatic Failover Chain:**
  - When primary is `gemini` and fails (e.g., HTTP 429/500/503 or timeout), automatically fails over to `groq` if `GROQ_API_KEY` is set (and vice versa if primary is `groq`).
  - `GeminiProvider` (`gemini.py`) also tries fallback Gemini model variants (`gemini-3-flash-preview`, `gemini-3.1-flash-lite`, `gemini-3.6-flash`) and enables `responseMimeType: application/json` when structured JSON is requested.
  - `MockLLMProvider` (`mock.py`) is restricted to `APP_ENV=test` or when explicitly configured as `LLM_PROVIDER=mock`.

---

## 14. Document Processing Pipeline

Implemented in `backend/app/services/processor.py`, `text_extractor.py`, `structure_detector.py`, `chunker.py`, and `storage.py`:
1. **Upload Validation:** `validate_academic_file()` enforces `.pdf` or `.pptx` extensions, MIME checks, magic-byte verification (`%PDF-` for PDFs, `PK` ZIP header for PPTX), and `MAX_FILE_SIZE_BYTES` (50 MB).
2. **Cloud Persistence:** Uploads bytes to Supabase Storage / S3-compatible bucket under `academic/{branch}/{semester}/{code}/{uuid}_{filename}` and creates `AcademicDocument`, `DocumentVersion`, and `DocumentProcessingJob` records.
3. **Async Extraction & Chunking:**
   - Per-document asyncio lock (`acquire_document_lock`) prevents concurrent duplicate runs.
   - `PDFTextExtractor` (`pypdf`) and `PPTXTextExtractor` (`python-pptx`) extract normalized page/slide text.
   - `DocumentStructureDetector` detects Module numbers and topic headings.
   - `DocumentChunker` performs recursive character chunking (`CHUNK_SIZE=800`, `CHUNK_OVERLAP=150`) with STAIR metadata.
4. **Dual Indexing:** Stores chunks in PostgreSQL `document_chunks` and upserts 384-dim embeddings into Qdrant Cloud, updating `DocumentProcessingJob` status (`PENDING -> PROCESSING -> COMPLETED/FAILED`).

---

## 15. Teammate Onboarding & Setup Guide

### Prerequisites
- **Python 3.11+** (3.11 recommended, matches `backend/Dockerfile`)
- **Node.js 20+** and **npm** (matches `frontend/Dockerfile`)
- **Git**
- Accounts/credentials for:
  1. **Supabase** (PostgreSQL connection string + Storage bucket & `service_role` key)
  2. **Qdrant Cloud** (Cluster URL + API key)
  3. **Google AI Studio** (`GEMINI_API_KEY`) and **Groq** (`GROQ_API_KEY`, optional but recommended for fallback)

### Clone & First-Time Setup
```bash
git clone https://github.com/RAG-BASED-AI-ASSISTANT-USING-LLM/PROJECT.git
cd PROJECT
```
Then follow [Backend Setup](#16-backend-setup), [Frontend Setup](#17-frontend-setup), and [Database Migration Instructions](#19-database-migration-instructions).

---

## 16. Backend Setup

```bash
cd backend
python -m venv .venv

# Activate virtual environment:
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```
Edit `backend/.env` with your real `DATABASE_URL`, `JWT_SECRET_KEY`, `SUPABASE_*`, `QDRANT_*`, `GEMINI_API_KEY`, and `GROQ_API_KEY` values.

> **Production Note:** `validate_production_config()` in `backend/app/core/config.py` blocks startup when `APP_ENV=production` if default `JWT_SECRET_KEY`, wildcard `CORS_ORIGINS` (`*`), SQLite `DATABASE_URL`, missing `QDRANT_URL`, or missing primary LLM API keys are detected.

---

## 17. Frontend Setup

```bash
cd frontend
npm install
cp .env.example .env
```
Edit `frontend/.env` if your backend runs on a custom host/port:
```env
VITE_API_BASE_URL=http://localhost:8000/api/v1
VITE_APP_ENV=development
```

---

## 18. Environment Variables & External Services

Templates are provided at [`.env.example`](.env.example), [`backend/.env.example`](backend/.env.example), and [`frontend/.env.example`](frontend/.env.example).

### Required External Services (Separate Credentials Needed)
| Service | Used For | Required Backend Variables |
|---|---|---|
| **Supabase PostgreSQL** | Relational DB (`asyncpg`) | `DATABASE_URL` |
| **Supabase Storage** *(or S3/R2/MinIO)* | Private PDF/PPTX storage | `SUPABASE_URL`, `SUPABASE_BUCKET`, `SUPABASE_SERVICE_KEY` *(or `STORAGE_*`)* |
| **Qdrant Cloud** | 384-dim vector index | `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION_NAME` |
| **Google Gemini API** | Primary LLM | `GEMINI_API_KEY`, `GEMINI_MODEL` |
| **Groq API** | Fallback LLM (Llama 3.3) | `GROQ_API_KEY`, `GROQ_MODEL` |

### Key Backend Variables (`backend/.env`)
- **App & Server:** `APP_ENV` (`development` | `production` | `test`), `APP_NAME`, `APP_VERSION`, `HOST`, `PORT`, `DEBUG`, `LOG_LEVEL`
- **Database:** `DATABASE_URL`, `DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW`, `DATABASE_POOL_TIMEOUT`, `DATABASE_POOL_RECYCLE`
- **Auth & Security:** `JWT_SECRET_KEY` (32+ random chars), `JWT_ALGORITHM` (`HS256`), `ACCESS_TOKEN_EXPIRE_MINUTES` (`60`), `CORS_ORIGINS`, `ALLOW_WILDCARD_CORS_PROD`, `RATE_LIMIT_ENABLED`, `RATE_LIMIT_REQUESTS_PER_MINUTE`, `RATE_LIMIT_EXPENSIVE_PER_MINUTE`
- **RAG & Chunking:** `EMBEDDING_MODEL_NAME` (`BAAI/bge-small-en-v1.5`), `CHUNK_SIZE` (`800`), `CHUNK_OVERLAP` (`150`), `RETRIEVAL_DEFAULT_TOP_K` (`5`), `RETRIEVAL_VECTOR_WEIGHT` (`0.7`), `RETRIEVAL_BM25_WEIGHT` (`0.3`), `RETRIEVAL_MIN_SCORE` (`0.50`), `RETRIEVAL_MIN_RESULTS` (`1`), `RETRIEVAL_MAX_CONTEXT_CHUNKS` (`4`)
- **LLM:** `LLM_PROVIDER` (`gemini`), `GEMINI_API_KEY`, `GEMINI_MODEL` (`gemini-3.1-flash-lite`), `GROQ_API_KEY`, `GROQ_MODEL` (`llama-3.3-70b-versatile`), `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `LLM_TEMPERATURE` (`0.3`), `LLM_MAX_TOKENS` (`4096`)

### Frontend Variables (`frontend/.env`)
- `VITE_API_BASE_URL` — Backend API base URL (e.g., `http://localhost:8000/api/v1`)
- `VITE_APP_ENV` — `development` or `production`

---

## 19. Database Migration Instructions

Run from `backend/` with your virtual environment activated and `DATABASE_URL` configured in `backend/.env`:

```bash
# Apply all 10 migrations up to head:
alembic upgrade head

# Create an initial administrator account (or promote an existing user):
python -m app.cli.create_admin admin admin@ktu.edu.in Admin12345! --branch CSE --semester S7

# Roll back one migration if needed (back up database first in production):
alembic downgrade -1
```

---

## 20. Running the Application

### Local Development
1. **Backend** (from `backend/`):
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
   - Health: `http://localhost:8000/health` and `http://localhost:8000/api/v1/health`
   - Readiness: `http://localhost:8000/ready`
   - OpenAPI Docs (non-prod or `DEBUG=true`): `http://localhost:8000/docs`
2. **Frontend** (from `frontend/`):
   ```bash
   npm run dev
   ```
   - App URL: `http://localhost:5173`

### Docker Builds
```bash
# Backend image
docker build -t ktu-ai-backend ./backend
docker run -p 8000:8000 --env-file ./backend/.env ktu-ai-backend

# Frontend image (Nginx static SPA on port 80)
docker build -t ktu-ai-frontend ./frontend
docker run -p 8080:80 ktu-ai-frontend
```

---

## 21. Testing Instructions

### Backend Automated Tests (`pytest`)
`backend/tests/conftest.py` enforces `APP_ENV=test` and `sqlite+aiosqlite:///:memory:`, and aborts if a PostgreSQL/Supabase URL is detected.

```bash
cd backend
pytest -v
```
- **Observed status on handover:** `342 passed, 3 failed` across 29 test files (`backend/tests/test_*.py`). See [Known Limitations & Unresolved Issues](#24-known-limitations--unresolved-issues) for the 3 failing tests in `tests/test_gamification.py`.

### Frontend Typecheck & Production Build
```bash
cd frontend
npm run build   # runs `tsc -b && vite build`
```
- **Observed status on handover:** Passes cleanly (`dist/` bundle generated with zero TypeScript errors).

---

## 22. Evaluation & Benchmarking Instructions

All retrieval evaluation datasets, scripts, audit logs, and figures reside in `evaluation/` and `scratch/` (validation/plotting scripts):

- **Benchmark Dataset:** `evaluation/benchmark_dataset.json` (80 queries: 60 KTU S7 syllabus queries across `CST401`, `CET415`, `CST463`, `MCN401`, plus 15 academic distractors and 5 conversational distractors).
- **Evaluation & Plotting Scripts:**
  - `evaluation/run_evaluation.py` — benchmarks Standard RAG vs. Hybrid RAG (RRF + Cross-Encoder) against configured Qdrant & DB.
  - `evaluation/plot_confusion_matrix.py` — renders `evaluation/confusion_matrix_comparison.png`.
  - `scratch/calculate_validated_metrics.py` & `scratch/plot_validated_figures.py` — three-way audit comparing Standard RAG, Production Linear Hybrid (`0.7v + 0.3b`), and Advanced Hybrid (RRF + Cross-Encoder), producing `evaluation/validated_results.json`, `evaluation/validated_confusion_matrix.png`, and `evaluation/validated_ranking_metrics.png`.
  - Note: plotting scripts require `matplotlib` (`pip install matplotlib`) in addition to `backend/requirements.txt`.

### Audited Retrieval Summary (`evaluation/validated_results.json`, $N = 80, \tau = 0.50$)
| Pipeline | Accuracy | Precision | Recall | Specificity | F1 | MRR ($N=60$) |
|---|---:|---:|---:|---:|---:|---:|
| **Standard RAG (Dense Only)** | 73.75% | 74.68% | 98.33% | 0.00% | 0.8489 | 0.9917 |
| **Production Hybrid (`0.7v + 0.3b`)** | 88.75% | 89.23% | 96.67% | 65.00% | 0.9280 | 0.9917 |
| **Advanced Hybrid (RRF + Cross-Encoder)** | 86.25% | 96.23% | 85.00% | 90.00% | 0.9027 | 0.9833 |

Full methodological analysis is documented in [`evaluation/audit_report.md`](evaluation/audit_report.md) and [`docs/RETRIEVAL_EVALUATION_METHODOLOGY.md`](docs/RETRIEVAL_EVALUATION_METHODOLOGY.md).

---

## 23. Common Troubleshooting

- **Backend fails on startup with `Production Configuration Validation Failed`:**
  Check `backend/.env`. In `APP_ENV=production`, `JWT_SECRET_KEY` must be >= 32 non-default chars, `CORS_ORIGINS` cannot include `*` (unless `ALLOW_WILDCARD_CORS_PROD=true`), `DATABASE_URL` cannot be SQLite, `QDRANT_URL` must be set, and the selected `LLM_PROVIDER` key must be present.
- **`alembic upgrade head` fails with connection/SSL errors on Supabase:**
  Ensure `DATABASE_URL` starts with `postgresql+asyncpg://` and check Supabase IP/network settings or pooler port.
- **Slow first request or model download delay:**
  `BAAI/bge-small-en-v1.5` downloads from Hugging Face on first run and is pre-warmed during FastAPI lifespan startup.
- **Frontend cannot reach backend API / CORS errors:**
  Verify `VITE_API_BASE_URL` in `frontend/.env` and ensure the frontend origin (`http://localhost:5173`) is included in backend `CORS_ORIGINS`.
- **LLM 429 / Quota errors:**
  Configure both `GEMINI_API_KEY` and `GROQ_API_KEY` so `LLMService` automatically fails over to Groq when Gemini is rate-limited.

---

## 24. Known Limitations & Unresolved Issues

1. **Three Failing Gamification Tests (`backend/tests/test_gamification.py`):**
   Running `pytest -v` currently reports `342 passed, 3 failed`:
   - `test_point_recording_and_idempotency` (`assert 25 == 0` — duplicate point transaction idempotency check)
   - `test_badge_catalogue_and_unlock` (`assert 'first_knowledge_check' in []`)
   - `test_badges_api_endpoint` (`assert 0 >= 10` — `total_badges` returned 0)
   Investigate `GamificationService` (`backend/app/services/gamification.py`) and badge seeding / idempotency behavior as an immediate follow-up task.
2. **`notifications` Table Lacks a Dedicated Alembic Migration:**
   Currently created via `Base.metadata.create_all` in `backend/app/main.py` lifespan rather than an explicit Alembic revision.
3. **Production Retrieval Does Not Yet Invoke Neural Cross-Encoder:**
   Live `HybridRetrievalService` runs linear fusion (`0.7 * dense + 0.3 * bm25`), achieving 65% distractor rejection (`Specificity`) at $\tau = 0.50$, whereas the evaluated Cross-Encoder prototype reaches 90% Specificity.
4. **In-Memory `BM25Service` & Rate Limiter:**
   Both `BM25Service` and `rate_limit.py` maintain per-process in-memory state; horizontal scaling across multiple workers/containers requires externalizing or warming per worker.
5. **Corpus Coverage Dependency:**
   RAG quality depends on admin-ingested materials per subject/module (e.g., CST463 Module 5 notes were missing in the audited corpus snapshot).

---

## 25. Future Development Work

- Fix the 3 failing tests in `backend/tests/test_gamification.py` (point idempotency & badge catalogue seeding/unlocking).
- Add an explicit Alembic migration for `notifications` and keep `Base.metadata.create_all` as non-destructive fallback only.
- Integrate optional/configurable Cross-Encoder reranking (or calibrated per-pipeline thresholds) into `HybridRetrievalService.rerank_preparation()`.
- Add a root `docker-compose.yml` for one-command local orchestration (backend, frontend, optional local Postgres/Qdrant).
- Expand KTU subject/semester coverage beyond S7 CSE and automate CI/CD (`pytest` + `npm run build` on GitHub Actions).

---

## 26. Additional Documentation

- [`backend/README.md`](backend/README.md) — Backend architecture & API details
- [`frontend/README.md`](frontend/README.md) — Frontend architecture & routes
- [`docs/PRODUCTION_DEPLOYMENT.md`](docs/PRODUCTION_DEPLOYMENT.md) — Production deployment checklist
- [`docs/BACKUP_AND_RECOVERY.md`](docs/BACKUP_AND_RECOVERY.md) — Supabase & Qdrant backup/recovery procedures
- [`docs/RETRIEVAL_EVALUATION_METHODOLOGY.md`](docs/RETRIEVAL_EVALUATION_METHODOLOGY.md) — Initial evaluation methodology
- [`evaluation/audit_report.md`](evaluation/audit_report.md) — Independent ML/IR audit report
- Implementation & fix reports in [`docs/`](docs/): `ASSISTANT_AUTH_PERFORMANCE_FIX_REPORT.md`, `FRONTEND_REDESIGN_REPORT.md`, `PYQ_AND_UI_FIX_REPORT.md`, `PYQ_UI_REDESIGN_REPORT.md`, `SUBJECTS_DAILY_TASK_PROGRESS_FIX_REPORT.md`
