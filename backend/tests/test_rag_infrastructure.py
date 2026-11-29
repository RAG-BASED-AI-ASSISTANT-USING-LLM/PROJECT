import io
import uuid
import pytest
from httpx import AsyncClient

from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.chunker import DocumentChunker, get_document_chunker
from app.services.embedding import EmbeddingService, get_embedding_service
from app.services.processor import DocumentProcessor, get_document_processor
from app.services.qdrant import QdrantService, get_qdrant_service
from app.services.storage import get_storage_service
from app.services.text_extractor import PDFTextExtractor, clean_text


def create_sample_pdf_bytes(content_text: str = "KTU CSE S7 Compiler Design Module 1 Lexical Analysis") -> bytes:
    """Generate minimal valid PDF bytes containing extractable text."""
    # Length of text stream
    stream_content = f"BT /F1 12 Tf 72 712 Td ({content_text}) Tj ET"
    stream_bytes = stream_content.encode("latin-1")
    stream_len = len(stream_bytes)

    pdf_template = (
        f"%PDF-1.4\n"
        f"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        f"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        f"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
        f"4 0 obj\n<< /Length {stream_len} >>\nstream\n{stream_content}\nendstream\nendobj\n"
        f"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
        f"xref\n0 6\n"
        f"0000000000 65535 f \n"
        f"0000000009 00000 n \n"
        f"0000000058 00000 n \n"
        f"0000000115 00000 n \n"
        f"0000000244 00000 n \n"
        f"0000000366 00000 n \n"
        f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n443\n%%EOF"
    )
    return pdf_template.encode("latin-1")


async def setup_test_users():
    """Helper to seed an admin and student user for test cases."""
    async with async_session_factory() as session:
        admin = User(
            username="rag_admin",
            email="admin_rag@ktu.edu",
            password_hash=hash_password("AdminPass123!"),
            role="admin",
            is_active=True,
            is_verified=True,
        )
        student = User(
            username="rag_student",
            email="student_rag@ktu.edu",
            password_hash=hash_password("StudentPass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add_all([admin, student])
        await session.flush()

        student_prof = StudentProfile(
            user_id=student.id,
            branch="CSE",
            active_semester="S7",
        )
        session.add(student_prof)

        subject = Subject(
            branch="CSE",
            semester="S7",
            code="CS401",
            name="Computer Networks and Systems",
            description="Core networking curriculum",
        )
        session.add(subject)
        await session.commit()
        await session.refresh(admin)
        await session.refresh(student)
        await session.refresh(subject)

        admin_token = create_access_token({"sub": str(admin.id), "username": admin.username, "role": admin.role})
        student_token = create_access_token({"sub": str(student.id), "username": student.username, "role": student.role})

        return admin, admin_token, student, student_token, subject


# ==============================================================================
# 1. SECURITY & ACCESS CONTROL TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_student_cannot_trigger_document_processing(async_client: AsyncClient):
    """Verify that student role is forbidden from triggering processing (HTTP 403)."""
    admin, admin_token, student, student_token, subject = await setup_test_users()
    dummy_doc_id = uuid.uuid4()

    # Student attempt
    res = await async_client.post(
        f"/api/v1/admin/documents/{dummy_doc_id}/process",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 403
    assert "Admin privileges required" in res.text


@pytest.mark.asyncio
async def test_unauthenticated_request_rejected(async_client: AsyncClient):
    """Verify unauthenticated requests receive HTTP 401."""
    dummy_doc_id = uuid.uuid4()
    res = await async_client.post(f"/api/v1/admin/documents/{dummy_doc_id}/process")
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_student_cannot_access_processing_status(async_client: AsyncClient):
    """Verify students cannot inspect administrative processing status."""
    admin, admin_token, student, student_token, subject = await setup_test_users()
    dummy_doc_id = uuid.uuid4()

    res = await async_client.get(
        f"/api/v1/admin/documents/{dummy_doc_id}/processing-status",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 403


# ==============================================================================
# 2. EMBEDDING SERVICE TESTS
# ==============================================================================


def test_embedding_service_dimensions_and_normalization():
    """Verify EmbeddingService generates 384-dimensional normalized vectors."""
    service = get_embedding_service()
    assert service.dimension == 384

    texts = [
        "KTU Computer Networks Module 1 OSI Model",
        "Compiler Design lexical analysis lexemes and tokens",
    ]
    vectors = service.generate_embeddings(texts)

    assert len(vectors) == 2
    assert len(vectors[0]) == 384
    assert len(vectors[1]) == 384

    # Verify unit length normalization
    norm = sum(x * x for x in vectors[0]) ** 0.5
    assert pytest.approx(norm, rel=1e-3) == 1.0

    # Query embedding test
    q_vec = service.generate_query_embedding("What is framing?")
    assert len(q_vec) == 384


# ==============================================================================
# 3. QDRANT SERVICE TESTS
# ==============================================================================


def test_qdrant_service_collection_creation_and_upsert():
    """Verify QdrantService creates collections and upserts vector points."""
    qdrant = get_qdrant_service(collection_name="test_ktu_knowledge")
    test_collection = "test_ktu_knowledge"

    # 1. Collection creation
    created = qdrant.ensure_collection(test_collection, vector_size=384)
    assert created is True
    # Idempotent second call returns False
    created_again = qdrant.ensure_collection(test_collection, vector_size=384)
    assert created_again is False

    # 2. Vector insertion
    doc_id = str(uuid.uuid4())
    chunker = get_document_chunker(chunk_size=500, chunk_overlap=100)
    chunks = chunker.chunk_document(
        full_text="KTU S7 Artificial Intelligence search algorithms. Breadth First Search and A* algorithm.",
        document_id=doc_id,
        subject="CS402 AI",
        branch="CSE",
        semester="S7",
        document_type="notes",
    )
    assert len(chunks) > 0

    embedding_service = get_embedding_service()
    vectors = embedding_service.generate_embeddings([c.content for c in chunks])

    upserted_count = qdrant.upsert_chunks(chunks, vectors, collection_name=test_collection)
    assert upserted_count == len(chunks)

    # 3. Vector deletion
    deleted = qdrant.delete_document_vectors(doc_id, collection_name=test_collection)
    assert deleted is True


# ==============================================================================
# 4. CHUNKER & TEXT EXTRACTION TESTS
# ==============================================================================


def test_pdf_text_extractor_and_cleaning():
    """Verify PDFTextExtractor parses valid PDF and clean_text normalizes whitespace."""
    raw = "  KTU   Engineering   \r\n\r\n\n\nNotes for   students.  \t "
    cleaned = clean_text(raw)
    assert "KTU Engineering" in cleaned
    assert "\n\n" in cleaned
    assert "\n\n\n" not in cleaned

    pdf_bytes = create_sample_pdf_bytes("KTU S7 Compiler Design Module 1")
    extractor = PDFTextExtractor()
    result = extractor.extract_from_bytes(pdf_bytes)

    assert result.total_pages == 1
    assert "KTU" in result.full_text
    assert result.is_empty is False


def test_chunker_metadata_preservation():
    """Verify DocumentChunker preserves subject, branch, semester, and module metadata."""
    chunker = DocumentChunker(chunk_size=100, chunk_overlap=20)
    sample_text = (
        "Module 1 introduces lexical analysis and regular expressions. "
        "A compiler translates high-level code to target machine instructions. "
        "The lexical analyzer converts source characters into tokens."
    )
    doc_id = uuid.uuid4()
    chunks = chunker.chunk_document(
        full_text=sample_text,
        document_id=doc_id,
        subject="CS304 Compiler Design",
        branch="CSE",
        semester="S7",
        document_type="notes",
        module=1,
    )

    assert len(chunks) >= 1
    for chunk in chunks:
        assert chunk.metadata["document_id"] == str(doc_id)
        assert chunk.metadata["subject"] == "CS304 Compiler Design"
        assert chunk.metadata["branch"] == "CSE"
        assert chunk.metadata["semester"] == "S7"
        assert chunk.metadata["document_type"] == "notes"
        assert chunk.metadata["module"] == 1
        assert "chunk_index" in chunk.metadata


# ==============================================================================
# 5. DOCUMENT PROCESSING PIPELINE & STATUS LIFECYCLE TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_full_document_processing_lifecycle():
    """Verify end-to-end processing pipeline from document record to COMPLETED status and chunk storage."""
    admin, admin_token, student, student_token, subject = await setup_test_users()

    # 1. Store sample PDF in mock storage
    storage = get_storage_service()
    pdf_bytes = create_sample_pdf_bytes("KTU Computer Networks Module 2 Data Link Layer framing and error control.")
    storage_path, file_url = await storage.upload_file(
        file_bytes=pdf_bytes,
        file_name="networks_mod2.pdf",
    )

    # 2. Insert AcademicDocument record in DB
    async with async_session_factory() as session:
        doc = AcademicDocument(
            subject_id=subject.id,
            title="Module 2: Data Link Layer Notes",
            document_type="notes",
            file_name="networks_mod2.pdf",
            storage_path=storage_path,
            file_url=file_url,
            uploaded_by=admin.id,
        )
        session.add(doc)
        await session.commit()
        await session.refresh(doc)
        doc_id = doc.id

    # 3. Execute DocumentProcessor
    processor = get_document_processor()
    job = await processor.process_document(document_id=doc_id)

    assert job.status == ProcessingStatus.COMPLETED.value
    assert job.processing_started_at is not None
    assert job.processing_completed_at is not None
    assert job.error_message is None

    # 4. Verify DocumentChunk rows in PostgreSQL
    async with async_session_factory() as session:
        from sqlalchemy import select
        chunks = (await session.execute(
            select(DocumentChunk).where(DocumentChunk.document_id == doc_id)
        )).scalars().all()

        try:
            assert len(chunks) > 0
            assert chunks[0].chunk_index == 0
            assert "Data Link Layer" in chunks[0].content
            assert chunks[0].metadata_json["branch"] == "CSE"
            assert chunks[0].metadata_json["semester"] == "S7"
        finally:
            qdrant = get_qdrant_service()
            qdrant.delete_document_vectors(doc_id)
            from app.services.bm25 import get_bm25_service
            get_bm25_service().remove_document(str(doc_id))


@pytest.mark.asyncio
async def test_failed_document_processing_handling():
    """Verify that corrupt or invalid documents correctly transition job status to FAILED with error message."""
    admin, admin_token, student, student_token, subject = await setup_test_users()

    # 1. Store corrupt/empty bytes in storage
    storage = get_storage_service()
    storage_path, file_url = await storage.upload_file(
        file_bytes=b"%PDF-corrupted-header-without-content",
        file_name="corrupt.pdf",
    )

    # 2. Create document record
    async with async_session_factory() as session:
        doc = AcademicDocument(
            subject_id=subject.id,
            title="Corrupted Document",
            document_type="notes",
            file_name="corrupt.pdf",
            storage_path=storage_path,
            file_url=file_url,
            uploaded_by=admin.id,
        )
        session.add(doc)
        await session.commit()
        await session.refresh(doc)
        doc_id = doc.id

    # 3. Run processor
    processor = get_document_processor()
    job = await processor.process_document(document_id=doc_id)

    assert job.status == ProcessingStatus.FAILED.value
    assert job.error_message is not None
    assert "Corrupted or invalid PDF" in job.error_message or "Failed to read" in job.error_message


@pytest.mark.asyncio
async def test_admin_api_trigger_and_status_endpoints(async_client: AsyncClient):
    """Verify POST /process triggers background job and GET /processing-status returns current progress."""
    admin, admin_token, student, student_token, subject = await setup_test_users()

    # 1. Create document
    storage = get_storage_service()
    pdf_bytes = create_sample_pdf_bytes("KTU S7 Academic Document for API Verification")
    storage_path, file_url = await storage.upload_file(pdf_bytes, "api_test.pdf")

    async with async_session_factory() as session:
        doc = AcademicDocument(
            subject_id=subject.id,
            title="API Verification Document",
            document_type="syllabus",
            file_name="api_test.pdf",
            storage_path=storage_path,
            file_url=file_url,
            uploaded_by=admin.id,
        )
        session.add(doc)
        await session.commit()
        await session.refresh(doc)
        doc_id = doc.id

    # 2. Trigger processing via POST /documents/{id}/process
    headers = {"Authorization": f"Bearer {admin_token}"}
    proc_res = await async_client.post(f"/api/v1/admin/documents/{doc_id}/process", headers=headers)
    assert proc_res.status_code == 202
    job_data = proc_res.json()
    assert job_data["document_id"] == str(doc_id)
    assert job_data["status"] in ("UPLOADED", "PROCESSING", "COMPLETED")

    # 3. Check status via GET /documents/{id}/processing-status
    status_res = await async_client.get(f"/api/v1/admin/documents/{doc_id}/processing-status", headers=headers)
    try:
        assert status_res.status_code == 200
        status_data = status_res.json()
        assert status_data["document_id"] == str(doc_id)
        assert "status" in status_data
        assert "chunk_count" in status_data
    finally:
        qdrant = get_qdrant_service()
        qdrant.delete_document_vectors(doc_id)
        from app.services.bm25 import get_bm25_service
        get_bm25_service().remove_document(str(doc_id))
