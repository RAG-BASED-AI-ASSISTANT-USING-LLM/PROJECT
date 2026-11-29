# KTU AI Academic Assistant — Production Backend

A high-performance, asynchronous REST backend built with **FastAPI**, **SQLAlchemy 2.x**, **Pydantic v2**, and **Alembic**, designed for enterprise cloud container deployment.

---

## 🏗️ Architecture & Modules

```
backend/
├── app/
│   ├── api/             # API routing layer
│   │   ├── router.py    # Route aggregator
│   │   ├── deps.py      # Auth, require_admin, role & session dependencies
│   │   └── v1/
│   │       ├── health.py   # Health probe & DB latency check
│   │       ├── auth.py     # Register, login, me endpoints
│   │       ├── profile.py  # Student profile & semester updates
│   │       ├── admin.py    # Admin subjects, documents & cloud upload endpoints
│   │       └── academic.py # Student subjects & sanitized document browsing
│   ├── cli/             # Operational administrative CLI scripts
│   │   └── create_admin.py # Seed or promote administrator accounts
│   ├── core/            # Foundation utilities
│   │   ├── config.py    # Pydantic v2 environment settings
│   │   ├── logging.py   # Request ID tracking, structured logging & secret masking
│   │   └── security.py  # Bcrypt hashing & PyJWT token utilities
│   ├── db/              # Persistence layer
│   │   ├── base.py      # SQLAlchemy 2.0 DeclarativeBase & TimestampMixin
│   │   ├── session.py   # Async engine, connection pooling, and get_db session
│   │   └── models/      # User, StudentProfile, Subject, AcademicDocument, DocumentVersion
│   ├── schemas/         # Pydantic request/response schemas
│   └── services/        # StorageService abstraction & business logic
├── alembic/             # Database migration revisions
├── tests/               # Pytest async test suite (43+ passing tests)
├── Dockerfile           # Multi-stage production container
└── requirements.txt     # Python production dependencies
```

---

## ⚙️ Environment Configuration

Copy `.env.example` to create your local `.env`:

```bash
cp .env.example .env
```

### Core Environment Variables

| Variable | Description | Example / Default |
|---|---|---|
| `APP_ENV` | Application environment (`development`, `production`, `test`) | `development` |
| `PORT` | HTTP port (cloud platforms pass `$PORT`) | `8000` |
| `DATABASE_URL` | Async PostgreSQL connection string (`postgresql+asyncpg://...`) | `postgresql+asyncpg://user:pass@host:5432/db` |
| `JWT_SECRET_KEY` | Secret for HMAC-SHA256 JWT tokens (min 32 characters) | *Random secure secret* |
| `JWT_ALGORITHM` | JWT signing algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifespan | `60` |
| `CORS_ORIGINS` | JSON list of allowed frontend origins | `["http://localhost:5173", ...]` |

### Cloud Object Storage Configuration

| Variable | Description |
|---|---|
| `STORAGE_BUCKET` | Target cloud object storage bucket name (`ktu-documents`) |
| `STORAGE_ENDPOINT` | Custom S3 endpoint URL for AWS S3, Cloudflare R2, MinIO |
| `STORAGE_ACCESS_KEY` | S3-compatible Access Key ID |
| `STORAGE_SECRET_KEY` | S3-compatible Secret Access Key |
| `STORAGE_REGION` | Cloud storage region (default: `us-east-1`) |
| `SUPABASE_URL` | *(Optional)* Supabase Project URL (`https://<project-id>.supabase.co`) |
| `SUPABASE_SERVICE_KEY` | *(Optional)* Supabase service role key for direct storage REST integration |
| `MAX_FILE_SIZE_BYTES` | Maximum allowed document size (default: `52428800` / 50MB) |

---

## 👤 Creating an Administrator Account

Use the built-in administrative CLI utility to create or promote an admin user:

```bash
# In the backend directory with virtual environment activated:
python -m app.cli.create_admin <username> <email> <password> [--branch CSE] [--semester S7]

# Example:
python -m app.cli.create_admin admin admin@ktu.edu.in SuperSecureAdmin123! --branch CSE --semester S7
```

If the user already exists, the script automatically promotes their account to the `admin` role.

---

## 📄 Document Upload & Cloud Storage Flow

1. **Upload Request**: The administrator sends a `multipart/form-data` POST request to `/api/v1/admin/documents/upload` with the PDF file, `subject_id`, `title`, and `document_type` (`notes`, `syllabus`, or `pyq`).
2. **Strict Security Validation**:
   - Requires verified `admin` JWT Bearer token (`require_admin()` dependency).
   - Validates file extension is strictly `.pdf`.
   - Validates MIME type is `application/pdf`.
   - Validates PDF magic byte header signature (`%PDF-`).
   - Enforces the 50 MB file size limit.
3. **Cloud Storage Dispatch**:
   - `StorageService.upload_file()` streams bytes to the cloud bucket (AWS S3, MinIO, Cloudflare R2, or Supabase Storage).
   - No local files are stored inside backend directories.
   - Generates a persistent storage path: `academic/{branch}/{semester}/{code}/{uuid}_{filename}`.
4. **Database Record & Versioning**:
   - Persists `AcademicDocument` metadata in PostgreSQL with `storage_path`, `file_url`, and `uploaded_by`.
   - Creates an initial `DocumentVersion` (version 1) to support document replacement and auditing.

---

## 🗄️ Database Migrations (Alembic)

To apply migrations to your database:

```bash
alembic upgrade head
```

To roll back the last migration:

```bash
alembic downgrade -1
```

To generate a new auto-detected migration:

```bash
alembic revision --autogenerate -m "migration description"
```

---

## 📡 API Endpoints Overview

### Public & Student Endpoints
- `GET /api/v1/health`: Liveness probe and PostgreSQL latency test.
- `POST /api/v1/auth/register`: Create student account.
- `POST /api/v1/auth/login`: Authenticate and receive JWT access token.
- `GET /api/v1/auth/me`: Retrieve current user profile.
- `GET /api/v1/profile`: Retrieve student academic profile.
- `PATCH /api/v1/profile`: Update username or active semester (`S1`-`S8`).
- `GET /api/v1/subjects`: List academic subjects matching branch and semester.
- `GET /api/v1/subjects/{id}`: View subject details.
- `GET /api/v1/documents`: Browse sanitized notes, syllabus, and PYQ documents (admin-only fields hidden).

### Admin Endpoints (`require_admin()` enforced)
- `GET /api/v1/admin/stats`: Total subjects, documents, and category breakdown.
- `GET /api/v1/admin/subjects`: List subjects with document counts.
- `POST /api/v1/admin/subjects`: Create a new KTU course subject.
- `GET /api/v1/admin/subjects/{id}`: Subject detail with documents.
- `PATCH /api/v1/admin/subjects/{id}`: Modify subject name, code, description.
- `DELETE /api/v1/admin/subjects/{id}`: Delete subject and all associated cloud storage objects.
- `POST /api/v1/admin/documents/upload`: Upload PDF notes/syllabus/PYQ to cloud storage.
- `GET /api/v1/admin/documents`: List uploaded documents with version history.
- `GET /api/v1/admin/documents/{id}`: Detailed document information.
- `DELETE /api/v1/admin/documents/{id}`: Remove document metadata and delete cloud storage object.

---

## 🧪 Automated Testing

Run the full asynchronous test suite covering authentication, admin authorization, security validation, document upload, and database cascade operations:

```bash
pytest -v
```
All 43 tests pass cleanly.
