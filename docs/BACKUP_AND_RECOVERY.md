# Backup & Disaster Recovery Guide — PADAM

This document outlines the backup and disaster recovery procedures for the PADAM KTU AI Academic Assistant.
It covers PostgreSQL data preservation, cloud document storage protection, vector database rebuilding, and disaster recovery workflows.

---

## 1. Core Recovery Philosophy

> **Key Architectural Principle**:  
> **Source academic PDF documents stored in Supabase Object Storage and relational metadata in PostgreSQL are the sole authoritative source of truth.**  
> The Qdrant vector database is a derivative search index. If Qdrant is completely lost or corrupted, the entire vector collection can be deterministically rebuilt from the source academic documents. Never treat the vector database as the primary data store.

---

## 2. Backup Strategy by Subsystem

### A. PostgreSQL Relational Database (Supabase)
The database stores user profiles, subjects, document records, chunk text, quizzes, daily tasks, student progress, and RAG evaluation runs.

1. **Automated Daily Backups**:
   - Supabase automatically provides point-in-time recovery (PITR) and daily database snapshots.
   - Verify backup retention in Supabase dashboard under **Database -> Backups**.
2. **Manual Pre-Migration Dumps**:
   Before executing major database migrations, generate a complete logical dump:
   ```bash
   pg_dump "postgresql://postgres:[password]@db.[project-id].supabase.co:5432/postgres" \
     --format=custom \
     --file=padam_db_backup_$(date +%Y%m%d_%H%M%S).dump
   ```
3. **Restoration Command**:
   ```bash
   pg_restore --clean --if-exists --no-owner --no-privileges \
     -d "postgresql://postgres:[password]@db.[project-id].supabase.co:5432/postgres" \
     padam_db_backup.dump
   ```

---

### B. Document Object Storage (Supabase Storage / S3)
Stores original KTU syllabus documents, lecture notes, and previous year question papers.

1. **Bucket Versioning & Lifecycle**:
   - Enable object versioning on the `ktu-documents` bucket in Supabase/S3 to prevent accidental deletions.
2. **Cold Storage Sync**:
   - Schedule periodic synchronization (e.g., via AWS CLI, rclone, or a monthly backup script) to secondary cloud storage:
     ```bash
     rclone sync supabase:ktu-documents s3:padam-cold-backups/documents/
     ```

---

### C. Qdrant Vector Cloud (Search Index)
Qdrant stores dense embeddings (384-dim BAAI/bge-small-en-v1.5) with STAIR payload metadata.

1. **Snapshot Creation**:
   - Snapshots can be taken via Qdrant Cloud API or dashboard under **Snapshots -> Create Snapshot**.
2. **Collection Recovery**:
   - If Qdrant experiences data loss, restore via snapshot or execute the deterministic document re-indexing pipeline detailed in Section 3.

---

### D. Environment Secret Recovery
1. Securely store production environment variables (API keys, JWT secrets, database connection URIs) in an enterprise secret manager (e.g. AWS Secrets Manager, HashiCorp Vault, Google Cloud Secret Manager).
2. Maintain an encrypted, offline backup of production secrets for disaster recovery.

---

## 3. Disaster Recovery: Rebuilding Embeddings from Source Documents

In the event of total vector store failure, corruption, or model migration, follow this procedure to restore full RAG functionality:

### Step 1: Verify Storage & Database State
Ensure the PostgreSQL database and Supabase object storage bucket are operational and reachable:
```bash
curl http://localhost:8000/ready
```

### Step 2: Trigger Batch Document Reprocessing
PADAM includes built-in idempotent reprocessing logic in `DocumentProcessor` and `ContentHealthService`:
- Chunks are re-extracted from original PDFs.
- 384-dimensional embeddings are regenerated using `BAAI/bge-small-en-v1.5`.
- Deterministic point IDs (`uuid5(NAMESPACE_DNS, f"{doc_id}_{chunk_idx}")`) guarantee that re-indexing is idempotent and eliminates duplicate points.
- BM25 inverted indexes and PostgreSQL chunk records are synchronized.

To reprocess all active documents via the Admin API:
```bash
# Obtain Admin JWT token
ADMIN_TOKEN="your_admin_jwt"

# Fetch list of documents
DOCS=$(curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "http://localhost:8000/api/v1/admin/documents")

# Trigger synchronous or background reprocessing for each document
for doc_id in $(echo "$DOCS" | jq -r '.[].id'); do
  echo "Reprocessing document $doc_id..."
  curl -s -X POST \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    "http://localhost:8000/api/v1/admin/documents/$doc_id/reprocess?sync=true"
done
```

### Step 3: Verify Vector Store Consistency
Call the Qdrant consistency probe to verify that all database chunks match points in Qdrant:
```bash
curl -H "Authorization: Bearer $ADMIN_TOKEN" \
  "http://localhost:8000/api/v1/admin/content-health/qdrant-consistency"
```
Ensure `is_consistent` returns `true`.

---

## 4. Alembic Migration Rollback Strategy

If a migration fails or introduces an unwanted schema alteration:

1. Check current database revision:
   ```bash
   alembic current
   ```
2. Rollback the last migration:
   ```bash
   alembic downgrade -1
   ```
3. If rolling back to a specific target revision:
   ```bash
   alembic downgrade <revision_id>
   ```
4. Verify database health probe:
   ```bash
   curl http://localhost:8000/api/v1/health
   ```

---

## 5. Recovery Verification Checklist

After performing any recovery action, verify system integrity using the production smoke test:

- [ ] Backend process starts with valid production configuration
- [ ] `GET /health` returns `healthy`
- [ ] `GET /ready` returns `status: "ready"` with database, Qdrant, and config checks all `ok`
- [ ] Student authentication succeeds (`POST /api/v1/auth/login`)
- [ ] RAG chat queries correctly retrieve grounded academic content
- [ ] Quiz generation produces grounded knowledge checks
- [ ] Admin content health endpoint confirms Qdrant consistency
