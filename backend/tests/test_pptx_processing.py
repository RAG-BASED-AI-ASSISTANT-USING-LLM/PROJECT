import io
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
from app.db.session import async_session_factory
from app.services.chunker import get_document_chunker
from app.services.embedding import get_embedding_service
from app.services.processor import get_document_processor
from app.services.prompt_builder import format_retrieved_context, format_structured_citations
from app.services.qdrant import get_qdrant_service
from app.services.retrieval import HybridRetrievalService
from app.services.storage import get_storage_service, validate_academic_file
from app.services.text_extractor import PPTXTextExtractor, TextExtractionError, get_text_extractor
from tests.test_admin_api import create_test_user
from tests.test_rag_infrastructure import create_sample_pdf_bytes, setup_test_users


def create_sample_pptx_bytes(slides_data: list) -> bytes:
    """Helper to generate in-memory PPTX byte content for testing."""
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    for s_info in slides_data:
        layout_idx = 0 if s_info.get("title") else 6
        slide = prs.slides.add_slide(prs.slide_layouts[layout_idx])
        if s_info.get("title") and slide.shapes.title:
            slide.shapes.title.text = s_info["title"]

        content = s_info.get("content")
        if content and len(slide.placeholders) > 1:
            slide.placeholders[1].text = content
        elif content:
            tx_box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(3))
            tx_box.text_frame.text = content

        if s_info.get("table"):
            table_data = s_info["table"]
            rows = len(table_data)
            cols = len(table_data[0]) if rows > 0 else 0
            if rows and cols:
                t_shape = slide.shapes.add_table(rows, cols, Inches(1), Inches(2), Inches(4), Inches(2))
                t = t_shape.table
                for r_idx, row in enumerate(table_data):
                    for c_idx, val in enumerate(row):
                        t.cell(r_idx, c_idx).text = str(val)

        if s_info.get("notes"):
            slide.notes_slide.notes_text_frame.text = s_info["notes"]

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ==============================================================================
# 1. UPLOAD VALIDATION TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_pdf_upload_still_succeeds(async_client: AsyncClient):
    """1. Verify PDF upload still succeeds under existing endpoint."""
    _, admin_token, _, _, subject = await setup_test_users()
    headers = {"Authorization": f"Bearer {admin_token}"}

    pdf_bytes = create_sample_pdf_bytes("KTU S7 Artificial Intelligence Introduction")
    files = {"file": ("ai_notes.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    data = {"subject_id": str(subject.id), "title": "AI Unit 1 Notes", "document_type": "notes"}

    res = await async_client.post("/api/v1/admin/documents/upload", headers=headers, files=files, data=data)
    assert res.status_code == 201
    res_data = res.json()
    assert res_data["title"] == "AI Unit 1 Notes"
    assert res_data["file_name"] == "ai_notes.pdf"


@pytest.mark.asyncio
async def test_pptx_upload_succeeds(async_client: AsyncClient):
    """2. Verify PPTX upload succeeds under existing upload endpoint."""
    _, admin_token, _, _, subject = await setup_test_users()
    headers = {"Authorization": f"Bearer {admin_token}"}

    pptx_bytes = create_sample_pptx_bytes([
        {"title": "Module 1: Introduction to AI", "content": "Search spaces and intelligent agents."}
    ])
    files = {
        "file": (
            "ai_lecture.pptx",
            io.BytesIO(pptx_bytes),
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )
    }
    data = {"subject_id": str(subject.id), "title": "AI Lecture Slides", "document_type": "notes"}

    res = await async_client.post("/api/v1/admin/documents/upload", headers=headers, files=files, data=data)
    assert res.status_code == 201
    res_data = res.json()
    assert res_data["title"] == "AI Lecture Slides"
    assert res_data["file_name"] == "ai_lecture.pptx"


@pytest.mark.asyncio
async def test_unsupported_file_types_rejected(async_client: AsyncClient):
    """3. Verify unsupported formats (.exe, .docx) are rejected."""
    _, admin_token, _, _, subject = await setup_test_users()
    headers = {"Authorization": f"Bearer {admin_token}"}

    # .exe rejection
    files_exe = {"file": ("malware.exe", io.BytesIO(b"MZ\x90\x00"), "application/octet-stream")}
    data = {"subject_id": str(subject.id), "title": "Exe File", "document_type": "notes"}
    res = await async_client.post("/api/v1/admin/documents/upload", headers=headers, files=files_exe, data=data)
    assert res.status_code == 400

    # .docx rejection
    files_docx = {"file": ("notes.docx", io.BytesIO(b"PK\x03\x04dummy"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
    res = await async_client.post("/api/v1/admin/documents/upload", headers=headers, files=files_docx, data=data)
    assert res.status_code == 400


def test_50mb_size_limit_applies_to_pptx():
    """4. Verify 50 MB limit strictly applies to PPTX files."""
    from fastapi import HTTPException
    pptx_bytes = create_sample_pptx_bytes([{"title": "Small Slide", "content": "Content"}])
    # Should pass under 50MB
    canonical = validate_academic_file("test.pptx", None, pptx_bytes, 50 * 1024 * 1024)
    assert "presentation" in canonical

    # Should raise when exceeding max size
    with pytest.raises(HTTPException) as exc_info:
        validate_academic_file("test.pptx", None, pptx_bytes, max_size_bytes=10)
    assert exc_info.value.status_code == 400
    assert "exceeds maximum allowed size limit" in exc_info.value.detail


# ==============================================================================
# 2. PPTX EXTRACTION TESTS
# ==============================================================================


def test_pptx_text_extraction_comprehensive():
    """5. Verify PPTX text extraction extracts titles, text boxes, tables, and notes."""
    extractor = PPTXTextExtractor()
    slides_data = [
        {
            "title": "Module 1: Intelligent Agents",
            "content": "Agents interact with environment via sensors and actuators.",
            "notes": "Important KTU university exam question.",
        },
        {
            "title": "Search Strategies Comparison",
            "table": [
                ["Algorithm", "Time Complexity", "Space Complexity"],
                ["BFS", "O(b^d)", "O(b^d)"],
                ["DFS", "O(b^m)", "O(bm)"],
            ],
        },
    ]
    pptx_bytes = create_sample_pptx_bytes(slides_data)
    result = extractor.extract_from_bytes(pptx_bytes)

    assert result.total_pages == 2
    assert not result.is_empty
    assert "Intelligent Agents" in result.full_text
    assert "sensors and actuators" in result.full_text
    assert "BFS | O(b^d) | O(b^d)" in result.full_text
    assert "Important KTU university exam question" in result.full_text


def test_slide_numbers_preserved():
    """6. Verify slide numbers are 1-indexed and preserved."""
    extractor = PPTXTextExtractor()
    slides_data = [
        {"title": "Slide One", "content": "Content 1"},
        {"title": "Slide Two", "content": "Content 2"},
        {"title": "Slide Three", "content": "Content 3"},
    ]
    pptx_bytes = create_sample_pptx_bytes(slides_data)
    result = extractor.extract_from_bytes(pptx_bytes)

    assert len(result.pages) == 3
    for idx, page in enumerate(result.pages, 1):
        assert page.page_number == idx
        assert page.slide_number == idx
        assert f"Slide {idx}:" in page.text


# ==============================================================================
# 3. END-TO-END PROCESSING, CHUNKING, EMBEDDING, & QDRANT TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_pptx_enters_stair_processing_pipeline():
    """7, 8, 9, 10, 11: Verify end-to-end PPTX document processing.

    Tests:
    - PPTX enters STAIR pipeline
    - Chunks created
    - Embeddings generated
    - Qdrant points indexed with deterministic IDs
    - Metadata (source_type, slide_number, module) stored
    """
    admin, _, _, _, subject = await setup_test_users()
    storage = get_storage_service()

    slides_data = [
        {
            "title": "Module 1: Heuristic Search",
            "content": "A* search evaluates nodes combining g(n) path cost and h(n) heuristic estimate.",
            "notes": "Admissibility ensures optimality.",
        },
        {
            "title": "A* Properties",
            "content": "A* search is complete and optimal when heuristic h(n) is admissible and consistent.",
        },
    ]
    pptx_bytes = create_sample_pptx_bytes(slides_data)
    storage_path, file_url = await storage.upload_file(
        file_bytes=pptx_bytes,
        file_name="ai_heuristics.pptx",
        content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )

    async with async_session_factory() as session:
        doc = AcademicDocument(
            subject_id=subject.id,
            title="Module 1 - AI Heuristics",
            document_type="notes",
            file_name="ai_heuristics.pptx",
            storage_path=storage_path,
            file_url=file_url,
            uploaded_by=admin.id,
        )
        session.add(doc)
        await session.commit()
        await session.refresh(doc)
        doc_id = doc.id

    processor = get_document_processor()
    job = await processor.process_document(document_id=doc_id)

    assert job.status == ProcessingStatus.COMPLETED.value
    assert job.error_message is None

    # Check PostgreSQL chunks
    async with async_session_factory() as session:
        chunks_res = await session.execute(
            select(DocumentChunk).where(DocumentChunk.document_id == doc_id)
        )
        chunks = chunks_res.scalars().all()

        assert len(chunks) >= 1
        for chunk in chunks:
            meta = chunk.metadata_json
            assert meta["source_type"] == "pptx"
            assert "slide_number" in meta
            assert meta["slide_number"] >= 1
            assert meta["module"] in ("Module 1", 1)
            assert meta["branch"] == subject.branch
            assert meta["semester"] == subject.semester

    # Check Qdrant vector storage
    try:
        qdrant = get_qdrant_service()
        qdrant.ensure_collection(vector_size=384)
        points = qdrant.client.scroll(
            collection_name=qdrant.collection_name,
            scroll_filter=None,
            limit=1000,
        )[0]
        pptx_points = [p for p in points if p.payload.get("document_id") == str(doc_id)]
        assert len(pptx_points) > 0
        first_pt = pptx_points[0]
        assert first_pt.payload["source_type"] == "pptx"
        assert "slide_number" in first_pt.payload
    finally:
        # Cleanup vectors & BM25 to prevent test state pollution
        qdrant = get_qdrant_service()
        qdrant.delete_document_vectors(doc_id)
        from app.services.bm25 import get_bm25_service
        get_bm25_service().remove_document(str(doc_id))


# ==============================================================================
# 4. RETRIEVAL & CITATIONS TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_pptx_hybrid_retrieval_and_slide_citations():
    """12, 13: Verify PPTX chunks are retrieved by hybrid search and citations contain slide number."""
    retriever = HybridRetrievalService()

    # Create synthetic chunk representing PPTX slide
    doc_id = str(uuid.uuid4())
    chunker = get_document_chunker()
    slides_data = [
        {"title": "Module 2: Alpha-Beta Pruning", "content": "Alpha-beta pruning reduces the number of evaluated game tree nodes."}
    ]
    pptx_bytes = create_sample_pptx_bytes(slides_data)
    extractor = PPTXTextExtractor()
    extracted = extractor.extract_from_bytes(pptx_bytes)

    chunks = chunker.chunk_document(
        full_text=extracted.full_text,
        document_id=doc_id,
        subject="CST401 Artificial Intelligence",
        branch="CSE",
        semester="S7",
        document_type="notes",
        module=2,
        extra_metadata={"source_type": "pptx"},
        pages=extracted.pages,
        source_type="pptx",
    )
    assert len(chunks) >= 1

    # Embed and upsert into Qdrant & BM25
    embedding_svc = get_embedding_service()
    embeddings = embedding_svc.generate_embeddings([c.content for c in chunks])
    qdrant = get_qdrant_service()
    qdrant.ensure_collection(vector_size=384)
    qdrant.upsert_chunks(chunks, embeddings)

    from app.services.bm25 import get_bm25_service
    bm25 = get_bm25_service()
    bm25.add_chunks(chunks)

    try:
        # 12. Retrieval works
        results = await retriever.search("Alpha-Beta pruning game tree", top_k=5)
        matching = [r for r in results if r["metadata"].get("document_id") == doc_id]
        assert len(matching) > 0
        top_match = matching[0]
        assert top_match["metadata"]["source_type"] == "pptx"
        assert top_match["metadata"]["slide_number"] == 1

        # 13. Citation contains slide information
        citation_str = format_structured_citations([top_match])
        assert "Slide:" in citation_str
        assert "Slide:\n1" in citation_str or "Slide: 1" in citation_str
        assert "Page:" not in citation_str

        xml_context = format_retrieved_context([top_match])
        assert 'slide="1"' in xml_context
    finally:
        # Cleanup vectors & BM25
        qdrant.delete_document_vectors(doc_id)
        bm25.remove_document(str(doc_id))


# ==============================================================================
# 5. ERROR HANDLING TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_corrupted_pptx_fails_gracefully():
    """14. Verify malformed PPTX fails gracefully with safe error message."""
    admin, _, _, _, subject = await setup_test_users()
    storage = get_storage_service()

    storage_path, file_url = await storage.upload_file(
        file_bytes=b"PK\x03\x04corrupted_invalid_pptx_data_here",
        file_name="corrupt.pptx",
        content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )

    async with async_session_factory() as session:
        doc = AcademicDocument(
            subject_id=subject.id,
            title="Corrupted PPTX Presentation",
            document_type="notes",
            file_name="corrupt.pptx",
            storage_path=storage_path,
            file_url=file_url,
            uploaded_by=admin.id,
        )
        session.add(doc)
        await session.commit()
        await session.refresh(doc)
        doc_id = doc.id

    processor = get_document_processor()
    job = await processor.process_document(document_id=doc_id)

    assert job.status == ProcessingStatus.FAILED.value
    assert job.error_message is not None
    assert "Corrupted or invalid PPTX" in job.error_message or "Failed to read" in job.error_message
    # Ensure no secrets or tracebacks are exposed
    assert "password" not in job.error_message.lower()
    assert "traceback" not in job.error_message.lower()


@pytest.mark.asyncio
async def test_empty_pptx_fails_gracefully():
    """15. Verify PPTX with no extractable text fails gracefully."""
    admin, _, _, _, subject = await setup_test_users()
    storage = get_storage_service()

    # PPTX with blank slide (no text shapes)
    empty_pptx = create_sample_pptx_bytes([{}])
    storage_path, file_url = await storage.upload_file(
        file_bytes=empty_pptx,
        file_name="empty.pptx",
        content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )

    async with async_session_factory() as session:
        doc = AcademicDocument(
            subject_id=subject.id,
            title="Empty Presentation",
            document_type="notes",
            file_name="empty.pptx",
            storage_path=storage_path,
            file_url=file_url,
            uploaded_by=admin.id,
        )
        session.add(doc)
        await session.commit()
        await session.refresh(doc)
        doc_id = doc.id

    processor = get_document_processor()
    job = await processor.process_document(document_id=doc_id)

    assert job.status == ProcessingStatus.FAILED.value
    assert "no readable text" in job.error_message.lower() or "contains 0" in job.error_message.lower()


def test_pptx_module_inheritance_across_slides():
    """Verify slide 2 inherits Module 1 from slide 1 if slide 2 has no explicit module header."""
    slides_data = [
        {"title": "Module 1: Machine Learning Basics", "content": "Supervised learning and training data."},
        {"title": "Evaluation Metrics", "content": "Precision, recall, and F1 score."},
    ]
    pptx_bytes = create_sample_pptx_bytes(slides_data)
    extractor = PPTXTextExtractor()
    extracted = extractor.extract_from_bytes(pptx_bytes)

    chunker = get_document_chunker(chunk_size=100, chunk_overlap=20)
    chunks = chunker.chunk_document(
        full_text=extracted.full_text,
        document_id=str(uuid.uuid4()),
        subject="CS402 Machine Learning",
        branch="CSE",
        semester="S7",
        document_type="notes",
        pages=extracted.pages,
        source_type="pptx",
    )

    assert len(chunks) >= 2
    # Slide 1 has Module 1
    assert "Module 1" in str(chunks[0].metadata["module"])
    # Slide 2 inherited Module 1
    assert "Module 1" in str(chunks[1].metadata["module"])


@pytest.mark.asyncio
async def test_pdf_processing_remains_intact():
    """16. Verify existing PDF processing behavior is completely preserved."""
    admin, _, _, _, subject = await setup_test_users()
    storage = get_storage_service()

    pdf_bytes = create_sample_pdf_bytes("KTU S7 Compiler Design Module 3 Code Generation and Register Allocation")
    storage_path, file_url = await storage.upload_file(
        file_bytes=pdf_bytes,
        file_name="compiler_module3.pdf",
        content_type="application/pdf",
    )

    async with async_session_factory() as session:
        doc = AcademicDocument(
            subject_id=subject.id,
            title="Compiler Design Module 3",
            document_type="notes",
            file_name="compiler_module3.pdf",
            storage_path=storage_path,
            file_url=file_url,
            uploaded_by=admin.id,
        )
        session.add(doc)
        await session.commit()
        await session.refresh(doc)
        doc_id = doc.id

    processor = get_document_processor()
    job = await processor.process_document(document_id=doc_id)

    assert job.status == ProcessingStatus.COMPLETED.value
    assert job.error_message is None

    try:
        async with async_session_factory() as session:
            chunks_res = await session.execute(
                select(DocumentChunk).where(DocumentChunk.document_id == doc_id)
            )
            chunks = chunks_res.scalars().all()
            assert len(chunks) >= 1
            assert chunks[0].metadata_json["source_type"] == "pdf"
    finally:
        # Cleanup vectors & BM25
        qdrant = get_qdrant_service()
        qdrant.delete_document_vectors(doc_id)
        from app.services.bm25 import get_bm25_service
        get_bm25_service().remove_document(str(doc_id))


def test_pptx_citation_fallback_when_slide_is_unknown():
    """Verify that when slide number is absent, citation does NOT invent slide information."""
    chunk = {
        "metadata": {
            "title": "Artificial Intelligence Notes",
            "subject_code": "CST401",
            "module": "Module 1",
            "source_type": "pptx",
        }
    }
    citation_str = format_structured_citations([chunk])
    assert "CST401" in citation_str
    assert "Module 1" in citation_str
    assert "Slide:" not in citation_str
    assert "Page:" not in citation_str

