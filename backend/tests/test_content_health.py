import io
import uuid
from datetime import datetime, timezone
from typing import Optional
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
from app.db.models.document_version import DocumentVersion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.content_health import DocumentReadinessStatus, QualitySeverity
from app.services.content_health import ContentHealthService, get_content_health_service
from app.services.processor import get_document_processor
from app.services.qdrant import get_qdrant_service
from app.services.storage import get_storage_service


async def setup_content_health_users():
    """Helper creating admin, student, and baseline KTU subjects."""
    uid = uuid.uuid4().hex[:6]
    async with async_session_factory() as session:
        # Admin
        admin = User(
            username=f"health_admin_{uid}",
            email=f"admin_{uid}@ktu.edu",
            password_hash=hash_password("AdminPass123!"),
            role="admin",
            is_active=True,
            is_verified=True,
        )
        session.add(admin)

        # Student
        student = User(
            username=f"health_student_{uid}",
            email=f"student_{uid}@ktu.edu",
            password_hash=hash_password("StudentPass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(student)
        await session.flush()

        profile = StudentProfile(
            user_id=student.id,
            branch="CSE",
            active_semester="S7",
        )
        session.add(profile)

        # Subject
        sub = Subject(
            code=f"MCN401_{uid}".upper(),
            name="Industrial Safety Engineering",
            branch="CSE",
            semester="S7",
        )
        session.add(sub)
        await session.commit()
        await session.refresh(admin)
        await session.refresh(student)
        await session.refresh(sub)

        admin_token = create_access_token(
            {"sub": str(admin.id), "username": admin.username, "role": admin.role}
        )
        student_token = create_access_token(
            {"sub": str(student.id), "username": student.username, "role": student.role}
        )
        return admin, admin_token, student, student_token, sub


def make_test_document(
    subject_id: uuid.UUID,
    admin_id: uuid.UUID,
    title: str,
    file_name: str,
    document_type: str = "notes",
    storage_path: Optional[str] = None,
) -> AcademicDocument:
    """Helper creating AcademicDocument with required file_url."""
    path = storage_path or f"academic/test/{file_name}"
    return AcademicDocument(
        subject_id=subject_id,
        title=title,
        document_type=document_type,
        file_name=file_name,
        storage_path=path,
        file_url=f"https://storage.local/{path}",
        uploaded_by=admin_id,
    )


# ==============================================================================
# 1. ADMIN AUTHORIZATION & ACCESS CONTROL TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_admin_can_access_content_health(async_client: AsyncClient):
    """Admin receives 200 with structured health metrics."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    headers = {"Authorization": f"Bearer {admin_token}"}
    res = await async_client.get("/api/v1/admin/content-health", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "documents" in data
    assert "chunks" in data
    assert "subjects" in data
    assert "issues" in data
    assert isinstance(data["documents"]["total"], int)


@pytest.mark.asyncio
async def test_student_receives_403(async_client: AsyncClient):
    """Student receives HTTP 403 Forbidden for admin-only content health endpoints."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    headers = {"Authorization": f"Bearer {student_token}"}
    res = await async_client.get("/api/v1/admin/content-health", headers=headers)
    assert res.status_code == 403

    dummy_doc_id = uuid.uuid4()
    res2 = await async_client.get(f"/api/v1/admin/documents/{dummy_doc_id}/quality", headers=headers)
    assert res2.status_code == 403

    res3 = await async_client.post(f"/api/v1/admin/documents/{dummy_doc_id}/reprocess", headers=headers)
    assert res3.status_code == 403


@pytest.mark.asyncio
async def test_unauthenticated_request_receives_401(async_client: AsyncClient):
    """Unauthenticated request receives HTTP 401 Unauthorized."""
    res = await async_client.get("/api/v1/admin/content-health")
    assert res.status_code == 401

    dummy_doc_id = uuid.uuid4()
    res2 = await async_client.get(f"/api/v1/admin/documents/{dummy_doc_id}/quality")
    assert res2.status_code == 401


# ==============================================================================
# 2. DETERMINISTIC DOCUMENT QUALITY & READINESS TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_completed_document_is_detected_as_ready():
    """Completed document with valid chunks and STAIR metadata is evaluated as READY."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    async with async_session_factory() as session:
        doc = make_test_document(sub.id, admin.id, "Safety Fundamentals", "safety.pdf")
        session.add(doc)
        await session.flush()

        ver = DocumentVersion(document_id=doc.id, version_number=1, storage_path=doc.storage_path)
        session.add(ver)

        job = DocumentProcessingJob(
            document_id=doc.id,
            status=ProcessingStatus.COMPLETED.value,
            processing_started_at=datetime.now(timezone.utc),
            processing_completed_at=datetime.now(timezone.utc),
        )
        session.add(job)

        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content="Safety engineering principles and 4Es of safety.",
            metadata_json={
                "subject_code": sub.code,
                "subject_name": sub.name,
                "branch": sub.branch,
                "semester": sub.semester,
                "document_type": "notes",
                "module": 1,
            },
        )
        session.add(chunk)
        await session.commit()
        doc_id = doc.id

    async with async_session_factory() as session:
        quality = await service.get_document_quality_by_id(doc_id, session)
        assert quality.status == DocumentReadinessStatus.READY
        assert quality.readiness is True
        assert quality.chunks == 1
        assert quality.stair.is_valid is True
        assert len(quality.issues) == 0


@pytest.mark.asyncio
async def test_processing_document_is_not_ready():
    """Document in PROCESSING state is not READY."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    async with async_session_factory() as session:
        doc = make_test_document(sub.id, admin.id, "In Flight Document", "inflight.pdf")
        session.add(doc)
        await session.flush()
        ver = DocumentVersion(document_id=doc.id, version_number=1, storage_path=doc.storage_path)
        session.add(ver)

        job = DocumentProcessingJob(
            document_id=doc.id,
            status=ProcessingStatus.PROCESSING.value,
            processing_started_at=datetime.now(timezone.utc),
        )
        session.add(job)
        await session.commit()
        doc_id = doc.id

    async with async_session_factory() as session:
        quality = await service.get_document_quality_by_id(doc_id, session)
        assert quality.status == DocumentReadinessStatus.PROCESSING
        assert quality.readiness is False


@pytest.mark.asyncio
async def test_failed_document_is_not_ready():
    """Document in FAILED state is not READY and surfaces error message."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    async with async_session_factory() as session:
        doc = make_test_document(sub.id, admin.id, "Failed Document", "failed.pdf")
        session.add(doc)
        await session.flush()
        ver = DocumentVersion(document_id=doc.id, version_number=1, storage_path=doc.storage_path)
        session.add(ver)

        job = DocumentProcessingJob(
            document_id=doc.id,
            status=ProcessingStatus.FAILED.value,
            processing_started_at=datetime.now(timezone.utc),
            error_message="Corrupted PDF bytes stream",
        )
        session.add(job)
        await session.commit()
        doc_id = doc.id

    async with async_session_factory() as session:
        quality = await service.get_document_quality_by_id(doc_id, session)
        assert quality.status == DocumentReadinessStatus.FAILED
        assert quality.readiness is False
        assert quality.processing_error == "Corrupted PDF bytes stream"
        assert any(i.code == "PROCESSING_FAILED" for i in quality.issues)


@pytest.mark.asyncio
async def test_document_with_zero_chunks_is_not_ready():
    """Document with completed job but 0 extracted chunks is classified as EMPTY."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    async with async_session_factory() as session:
        doc = make_test_document(sub.id, admin.id, "Scanned Empty Doc", "empty.pdf")
        session.add(doc)
        await session.flush()
        ver = DocumentVersion(document_id=doc.id, version_number=1, storage_path=doc.storage_path)
        session.add(ver)

        job = DocumentProcessingJob(
            document_id=doc.id,
            status=ProcessingStatus.COMPLETED.value,
            processing_started_at=datetime.now(timezone.utc),
            processing_completed_at=datetime.now(timezone.utc),
        )
        session.add(job)
        await session.commit()
        doc_id = doc.id

    async with async_session_factory() as session:
        quality = await service.get_document_quality_by_id(doc_id, session)
        assert quality.status == DocumentReadinessStatus.EMPTY
        assert quality.readiness is False
        assert quality.chunks == 0
        assert any(i.code == "NO_CHUNKS" for i in quality.issues)


@pytest.mark.asyncio
async def test_document_with_incomplete_embeddings_is_not_ready():
    """Document with chunks missing vector embeddings in Qdrant is flagged and not READY."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    async with async_session_factory() as session:
        doc = make_test_document(sub.id, admin.id, "Partial Vector Doc", "partial.pdf")
        session.add(doc)
        await session.flush()
        ver = DocumentVersion(document_id=doc.id, version_number=1, storage_path=doc.storage_path)
        session.add(ver)

        job = DocumentProcessingJob(
            document_id=doc.id,
            status=ProcessingStatus.COMPLETED.value,
            processing_started_at=datetime.now(timezone.utc),
            processing_completed_at=datetime.now(timezone.utc),
        )
        session.add(job)

        for i in range(5):
            chunk = DocumentChunk(
                document_id=doc.id,
                chunk_index=i,
                content=f"Chunk content {i}",
                metadata_json={
                    "subject_code": sub.code,
                    "branch": sub.branch,
                    "semester": sub.semester,
                },
            )
            session.add(chunk)
        await session.commit()
        doc_id = doc.id

    # Simulate Qdrant has only 3 indexed vectors out of 5 chunks
    async with async_session_factory() as session:
        q_doc = await session.get(AcademicDocument, doc_id)
        await session.refresh(q_doc, ["chunks", "processing_jobs", "versions", "subject"])
        quality = service.evaluate_document_quality(q_doc, qdrant_point_count=3)
        assert quality.chunks == 5
        assert quality.embedded_chunks == 3
        assert quality.readiness is False
        assert any(i.code == "MISSING_EMBEDDINGS" for i in quality.issues)


# ==============================================================================
# 3. STAIR METADATA VALIDATION TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_valid_stair_metadata_passes():
    """Matching STAIR metadata passes validation with zero errors."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    chunk = DocumentChunk(
        chunk_index=0,
        content="Valid content",
        metadata_json={
            "subject_code": sub.code,
            "branch": sub.branch,
            "semester": sub.semester,
            "document_type": "notes",
            "module": 2,
        },
    )
    summary = service.validate_stair_metadata([chunk], sub, "notes")
    assert summary.is_valid is True
    assert len(summary.errors) == 0
    assert summary.module == 2


@pytest.mark.asyncio
async def test_missing_stair_metadata_is_detected():
    """Missing required STAIR metadata keys (subject_code, branch, semester) is flagged."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    # Missing branch and semester
    chunk = DocumentChunk(
        chunk_index=0,
        content="Incomplete STAIR",
        metadata_json={
            "subject_code": sub.code,
        },
    )
    summary = service.validate_stair_metadata([chunk], sub, "notes")
    assert summary.is_valid is False
    assert any("missing required STAIR metadata" in err for err in summary.errors)


@pytest.mark.asyncio
async def test_subject_mismatch_is_detected():
    """Subject code mismatch between DB record and extracted chunk metadata is detected."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    chunk = DocumentChunk(
        chunk_index=0,
        content="Mismatched subject",
        metadata_json={
            "subject_code": "CST401",  # Different from sub.code
            "branch": sub.branch,
            "semester": sub.semester,
        },
    )
    summary = service.validate_stair_metadata([chunk], sub, "notes")
    assert summary.is_valid is False
    assert any("Subject metadata mismatch" in err for err in summary.errors)


@pytest.mark.asyncio
async def test_branch_mismatch_is_detected():
    """Branch mismatch between DB subject branch and chunk metadata is detected."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    chunk = DocumentChunk(
        chunk_index=0,
        content="Mismatched branch",
        metadata_json={
            "subject_code": sub.code,
            "branch": "MECH",  # Subject is CSE
            "semester": sub.semester,
        },
    )
    summary = service.validate_stair_metadata([chunk], sub, "notes")
    assert summary.is_valid is False
    assert any("Branch metadata mismatch" in err for err in summary.errors)


@pytest.mark.asyncio
async def test_semester_mismatch_is_detected():
    """Semester mismatch between DB subject semester and chunk metadata is detected."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    chunk = DocumentChunk(
        chunk_index=0,
        content="Mismatched semester",
        metadata_json={
            "subject_code": sub.code,
            "branch": sub.branch,
            "semester": "S3",  # Subject is S7
        },
    )
    summary = service.validate_stair_metadata([chunk], sub, "notes")
    assert summary.is_valid is False
    assert any("Semester metadata mismatch" in err for err in summary.errors)


# ==============================================================================
# 4. DUPLICATE CANDIDATE & VERSION HANDLING TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_duplicate_candidate_detection_works():
    """Two documents sharing identical extracted text content are flagged as DUPLICATE_CANDIDATE."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    async with async_session_factory() as session:
        doc1 = make_test_document(sub.id, admin.id, "Notes Original", "notes_orig.pdf")
        doc2 = make_test_document(sub.id, admin.id, "Notes Copy", "notes_copy.pdf")
        session.add_all([doc1, doc2])
        await session.flush()

        identical_text = "Module 1 Safety Management Systems according to KTU 2019 scheme."
        c1 = DocumentChunk(document_id=doc1.id, chunk_index=0, content=identical_text)
        c2 = DocumentChunk(document_id=doc2.id, chunk_index=0, content=identical_text)
        session.add_all([c1, c2])
        await session.commit()

        # Load docs with chunks
        res = await session.execute(
            select(AcademicDocument)
            .where(AcademicDocument.id.in_([doc1.id, doc2.id]))
        )
        docs = list(res.scalars().all())
        await session.refresh(docs[0], ["chunks", "processing_jobs", "versions", "subject"])
        await session.refresh(docs[1], ["chunks", "processing_jobs", "versions", "subject"])

        dup_map = service.detect_duplicate_candidates(docs)
        assert doc1.id in dup_map
        assert doc2.id in dup_map
        assert len(dup_map[doc1.id]) > 0


@pytest.mark.asyncio
async def test_version_readiness_is_handled_correctly():
    """A newer version uploaded after previous processing was completed is marked OUTDATED."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    service = get_content_health_service()

    async with async_session_factory() as session:
        doc = make_test_document(sub.id, admin.id, "Multi-Version Document", "multiver.pdf")
        session.add(doc)
        await session.flush()

        # Version 1 processed earlier
        past_time = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
        v1 = DocumentVersion(
            document_id=doc.id,
            version_number=1,
            storage_path="path/v1.pdf",
            created_at=past_time,
        )
        # Version 2 uploaded later
        future_time = datetime(2026, 1, 2, 10, 0, 0, tzinfo=timezone.utc)
        v2 = DocumentVersion(
            document_id=doc.id,
            version_number=2,
            storage_path="path/v2.pdf",
            created_at=future_time,
        )
        session.add_all([v1, v2])

        # Job completed at past_time
        job = DocumentProcessingJob(
            document_id=doc.id,
            status=ProcessingStatus.COMPLETED.value,
            processing_started_at=past_time,
            processing_completed_at=past_time,
        )
        session.add(job)

        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content="Version 1 chunk content",
            metadata_json={"subject_code": sub.code, "branch": sub.branch, "semester": sub.semester},
        )
        session.add(chunk)
        await session.commit()
        doc_id = doc.id

    async with async_session_factory() as session:
        quality = await service.get_document_quality_by_id(doc_id, session)
        assert quality.status == DocumentReadinessStatus.OUTDATED
        assert quality.version == 2
        assert any(i.code == "OUTDATED_VERSION" for i in quality.issues)


# ==============================================================================
# 5. SAFE REPROCESSING & CONCURRENCY TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_reprocess_requires_admin(async_client: AsyncClient):
    """POST /documents/{id}/reprocess requires admin authentication."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    dummy_doc_id = uuid.uuid4()

    # Unauthenticated
    res = await async_client.post(f"/api/v1/admin/documents/{dummy_doc_id}/reprocess")
    assert res.status_code == 401

    # Student
    res2 = await async_client.post(
        f"/api/v1/admin/documents/{dummy_doc_id}/reprocess",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res2.status_code == 403


@pytest.mark.asyncio
async def test_reprocess_prevents_invalid_concurrent_state(async_client: AsyncClient):
    """Reprocessing rejects requests with HTTP 409 if a job is already in PROCESSING state."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()

    async with async_session_factory() as session:
        doc = make_test_document(sub.id, admin.id, "Concurrent Processing Doc", "concurrent.pdf")
        session.add(doc)
        await session.flush()

        job = DocumentProcessingJob(
            document_id=doc.id,
            status=ProcessingStatus.PROCESSING.value,
            processing_started_at=datetime.now(timezone.utc),
        )
        session.add(job)
        await session.commit()
        doc_id = doc.id

    headers = {"Authorization": f"Bearer {admin_token}"}
    res = await async_client.post(f"/api/v1/admin/documents/{doc_id}/reprocess", headers=headers)
    assert res.status_code == 409
    err_body = res.json()
    err_msg = err_body.get("detail") or err_body.get("error", {}).get("message", "")
    assert "already undergoing active processing" in err_msg


@pytest.mark.asyncio
async def test_failed_reprocess_preserves_previous_usable_state():
    """If reprocessing fails during text extraction, previous valid chunks remain intact."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()
    processor = get_document_processor()

    # 1. Setup doc with existing valid chunks in database
    async with async_session_factory() as session:
        doc = make_test_document(
            sub.id,
            admin.id,
            "Safe Reprocess Doc",
            "safe.pdf",
            storage_path="invalid_or_missing_path_for_failure.pdf",
        )
        session.add(doc)
        await session.flush()

        # Add 2 existing valid chunks
        c1 = DocumentChunk(document_id=doc.id, chunk_index=0, content="Initial valid chunk 1")
        c2 = DocumentChunk(document_id=doc.id, chunk_index=1, content="Initial valid chunk 2")
        session.add_all([c1, c2])
        await session.commit()
        doc_id = doc.id

    # 2. Trigger processor directly which will fail
    job = await processor.process_document(document_id=doc_id)
    assert job.status == ProcessingStatus.FAILED.value

    # 3. Verify previous chunks were NOT wiped out by the failed reprocessing
    async with async_session_factory() as session:
        chunks_stmt = select(DocumentChunk).where(DocumentChunk.document_id == doc_id)
        chunks = (await session.execute(chunks_stmt)).scalars().all()
        assert len(chunks) == 2
        assert chunks[0].content == "Initial valid chunk 1"
        assert chunks[1].content == "Initial valid chunk 2"


@pytest.mark.asyncio
async def test_qdrant_db_inconsistency_is_detected_safely(async_client: AsyncClient):
    """GET /documents/{id}/consistency identifies mismatches between PostgreSQL chunks and Qdrant points."""
    admin, admin_token, student, student_token, sub = await setup_content_health_users()

    async with async_session_factory() as session:
        doc = make_test_document(sub.id, admin.id, "Consistency Check Doc", "cons.pdf")
        session.add(doc)
        await session.flush()

        c1 = DocumentChunk(document_id=doc.id, chunk_index=0, content="Test content")
        session.add(c1)
        await session.commit()
        doc_id = doc.id

    headers = {"Authorization": f"Bearer {admin_token}"}
    res = await async_client.get(f"/api/v1/admin/documents/{doc_id}/consistency", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["document_id"] == str(doc_id)
    assert data["db_chunks"] == 1
    assert "is_consistent" in data
