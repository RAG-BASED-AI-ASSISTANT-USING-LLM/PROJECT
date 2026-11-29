import uuid
from datetime import datetime, timezone
from typing import Optional
from unittest.mock import AsyncMock, patch
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
from app.db.models.rag_evaluation import RAGBenchmarkItem, RAGEvaluation
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.bm25 import get_bm25_service
from app.services.chat import get_chat_service
from app.services.llm import LLMService
from app.services.rag_evaluation import get_rag_evaluation_service


async def setup_rag_eval_environment():
    """Seed test admin, student, KTU subject, and grounded academic document chunks."""
    uid = uuid.uuid4().hex[:6]
    async with async_session_factory() as session:
        admin = User(
            username=f"rag_admin_{uid}",
            email=f"admin_{uid}@ktu.edu",
            password_hash=hash_password("AdminPass123!"),
            role="admin",
            is_active=True,
            is_verified=True,
        )
        student = User(
            username=f"rag_student_{uid}",
            email=f"student_{uid}@ktu.edu",
            password_hash=hash_password("StudentPass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add_all([admin, student])
        await session.flush()

        profile = StudentProfile(
            user_id=student.id,
            branch="CSE",
            active_semester="S7",
        )
        session.add(profile)

        sub = Subject(
            code=f"MCN401_{uid}".upper(),
            name="Industrial Safety Engineering",
            branch="CSE",
            semester="S7",
            description="KTU S7 Industrial Safety Engineering",
        )
        session.add(sub)
        await session.flush()

        doc = AcademicDocument(
            subject_id=sub.id,
            title="Industrial Safety Notes",
            document_type="notes",
            file_name="safety_notes.pdf",
            storage_path=f"academic/safety_{uid}.pdf",
            file_url=f"https://storage.local/safety_{uid}.pdf",
            uploaded_by=admin.id,
        )
        session.add(doc)
        await session.flush()

        job = DocumentProcessingJob(
            document_id=doc.id,
            status=ProcessingStatus.COMPLETED.value,
            processing_started_at=datetime.now(timezone.utc),
            processing_completed_at=datetime.now(timezone.utc),
        )
        session.add(job)

        chunk_content = (
            "The Four's of Safety in industrial safety engineering are: "
            "Engineering (designing safe facilities and equipment), "
            "Education (instructing and training workers in safe workplace practices), "
            "Enforcement (strict implementation of occupational safety rules and regulations), "
            "and Enthusiasm (promoting an active positive safety culture among employees)."
        )
        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content=chunk_content,
            metadata_json={
                "subject_code": sub.code,
                "subject_name": sub.name,
                "branch": sub.branch,
                "semester": sub.semester,
                "document_type": "notes",
                "module": "Module 1",
                "topic": "Four's of Safety",
            },
        )
        session.add(chunk)
        await session.commit()
        await session.refresh(admin)
        await session.refresh(student)
        await session.refresh(sub)
        await session.refresh(doc)

    # Register in BM25 in-memory index for hybrid retrieval
    bm25 = get_bm25_service()
    bm25.clear()
    bm25.add_chunks([
        {
            "id": f"{doc.id}_0",
            "content": chunk_content,
            "metadata": {
                "document_id": str(doc.id),
                "chunk_index": 0,
                "subject_code": sub.code,
                "subject_name": sub.name,
                "subject": sub.name,
                "branch": sub.branch,
                "semester": sub.semester,
                "document_type": "notes",
                "module": "Module 1",
                "topic": "Four's of Safety",
            },
        }
    ])

    admin_token = create_access_token({"sub": str(admin.id), "username": admin.username, "role": admin.role})
    student_token = create_access_token({"sub": str(student.id), "username": student.username, "role": student.role})

    return admin, admin_token, student, student_token, sub, doc


# ==============================================================================
# 1. EVALUATION RECORDING & RETRIEVAL METRICS TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_grounded_query_creates_evaluation_record(async_client: AsyncClient):
    """Grounded question creates an evaluation record with GROUNDED status and latencies."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    mock_answer = (
        "The Four's of Safety are:\n"
        "1. Engineering: Safe physical environment.\n"
        "2. Education: Worker safety training.\n"
        "3. Enforcement: Adherence to safety codes.\n"
        "4. Enthusiasm: Promoting safety culture."
    )
    with patch.object(LLMService, "generate", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = (mock_answer, "mock-gemini")
        res = await async_client.post(
            "/api/v1/chat",
            json={"message": "Explain Four's of Safety"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert res.status_code == 200

    # Verify RAGEvaluation row in DB
    async with async_session_factory() as session:
        eval_stmt = (
            select(RAGEvaluation)
            .where(RAGEvaluation.user_id == student.id)
            .order_by(RAGEvaluation.created_at.desc())
        )
        eval_rec = (await session.execute(eval_stmt)).scalars().first()
        assert eval_rec is not None
        assert eval_rec.query == "Explain Four's of Safety"
        assert eval_rec.grounding_status == "GROUNDED"
        assert eval_rec.retrieval_sufficient is True
        assert eval_rec.answer_generated is True
        assert eval_rec.retrieved_chunk_count > 0
        assert eval_rec.top_score is not None and eval_rec.top_score > 0
        assert eval_rec.retrieval_latency_ms is not None and eval_rec.retrieval_latency_ms >= 0
        assert eval_rec.llm_latency_ms is not None and eval_rec.llm_latency_ms >= 0
        assert eval_rec.total_latency_ms is not None and eval_rec.total_latency_ms >= 0
        assert str(doc.id) in eval_rec.retrieved_document_ids
        assert len(eval_rec.retrieved_chunk_ids) > 0
        assert eval_rec.citation_count > 0


@pytest.mark.asyncio
async def test_insufficient_query_creates_evaluation_record(async_client: AsyncClient):
    """Unsupported question with no relevant context is logged as INSUFFICIENT_CONTEXT."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    res = await async_client.post(
        "/api/v1/chat",
        json={"message": "What is the capital of Antarctica?"},
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 200

    async with async_session_factory() as session:
        eval_stmt = (
            select(RAGEvaluation)
            .where(RAGEvaluation.user_id == student.id)
            .order_by(RAGEvaluation.created_at.desc())
        )
        eval_rec = (await session.execute(eval_stmt)).scalars().first()
        assert eval_rec is not None
        assert eval_rec.grounding_status in ("INSUFFICIENT_CONTEXT", "REJECTED")
        assert eval_rec.retrieval_sufficient is False
        assert eval_rec.answer_generated is False
        assert eval_rec.citation_count == 0


@pytest.mark.asyncio
async def test_rejected_query_creates_evaluation_record(async_client: AsyncClient):
    """Unsupported non-academic question (blockchain) is safely rejected and logged."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    res = await async_client.post(
        "/api/v1/chat",
        json={"message": "Explain blockchain architecture and consensus"},
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 200
    answer = res.json().get("answer", "")
    assert "could not find sufficient information" in answer or "academic materials" in answer

    async with async_session_factory() as session:
        eval_stmt = (
            select(RAGEvaluation)
            .where(RAGEvaluation.user_id == student.id)
            .order_by(RAGEvaluation.created_at.desc())
        )
        eval_rec = (await session.execute(eval_stmt)).scalars().first()
        assert eval_rec is not None
        assert eval_rec.retrieval_sufficient is False
        assert eval_rec.answer_generated is False


@pytest.mark.asyncio
async def test_failed_evaluation_persistence_does_not_break_chat(async_client: AsyncClient):
    """If evaluation persistence fails, chat response still returns HTTP 200 to student."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()
    rag_service = get_rag_evaluation_service()

    with patch.object(rag_service, "record_evaluation", side_effect=RuntimeError("DB disk full")), \
         patch.object(LLMService, "generate", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = ("Four's of safety answer.", "mock")
        res = await async_client.post(
            "/api/v1/chat",
            json={"message": "Explain Four's of Safety"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        # MUST succeed despite evaluation failure
        assert res.status_code == 200
        assert "Four's of safety" in res.json().get("answer", "")


# ==============================================================================
# 2. ADMIN AUTHORIZATION & SECURITY TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_admin_rag_endpoints_require_admin(async_client: AsyncClient):
    """All /api/v1/admin/rag/* endpoints enforce 401 unauth and 403 student access."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    endpoints = [
        ("GET", "/api/v1/admin/rag/overview"),
        ("GET", "/api/v1/admin/rag/queries"),
        ("GET", "/api/v1/admin/rag/failures"),
        ("GET", "/api/v1/admin/rag/subjects"),
        ("GET", "/api/v1/admin/rag/documents"),
        ("GET", "/api/v1/admin/rag/latency"),
        ("GET", "/api/v1/admin/rag/coverage"),
        ("GET", "/api/v1/admin/rag/benchmarks"),
    ]

    for method, path in endpoints:
        # Unauthenticated -> 401
        res_unauth = await async_client.request(method, path)
        assert res_unauth.status_code == 401, f"{path} unauth expected 401 got {res_unauth.status_code}"

        # Student -> 403
        res_stu = await async_client.request(method, path, headers={"Authorization": f"Bearer {student_token}"})
        assert res_stu.status_code == 403, f"{path} student expected 403 got {res_stu.status_code}"

        # Admin -> 200
        res_adm = await async_client.request(method, path, headers={"Authorization": f"Bearer {admin_token}"})
        assert res_adm.status_code == 200, f"{path} admin expected 200 got {res_adm.status_code}"


# ==============================================================================
# 3. ADMIN RAG ANALYTICS & COVERAGE ENDPOINT TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_rag_overview_analytics(async_client: AsyncClient):
    """GET /api/v1/admin/rag/overview returns deterministic non-fabricated statistics."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()
    service = get_rag_evaluation_service()

    # Seed 2 evaluations directly
    async with async_session_factory() as session:
        await service.record_evaluation(
            query="Safety Engineering query 1",
            user_id=student.id,
            subject_id=sub.id,
            retrieval_sufficient=True,
            retrieved_chunk_count=2,
            top_score=0.88,
            average_retrieval_score=0.82,
            retrieved_document_ids=[str(doc.id)],
            retrieval_latency_ms=45.2,
            llm_latency_ms=210.5,
            total_latency_ms=255.7,
            answer_generated=True,
            grounding_status="GROUNDED",
            citation_count=2,
            db=session,
        )
        await service.record_evaluation(
            query="Random rejected query",
            user_id=student.id,
            subject_id=None,
            retrieval_sufficient=False,
            retrieved_chunk_count=0,
            retrieval_latency_ms=30.0,
            total_latency_ms=30.0,
            answer_generated=False,
            grounding_status="INSUFFICIENT_CONTEXT",
            db=session,
        )

    res = await async_client.get(
        "/api/v1/admin/rag/overview",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_evaluated_queries"] >= 2
    assert data["grounded_queries"] >= 1
    assert data["insufficient_context_queries"] >= 1
    assert data["average_retrieval_latency_ms"] > 0
    assert data["average_top_retrieval_score"] > 0
    assert data["unique_documents_used"] >= 1


@pytest.mark.asyncio
async def test_rag_failures_endpoint(async_client: AsyncClient):
    """GET /api/v1/admin/rag/failures aggregates insufficient and low scoring queries."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()
    service = get_rag_evaluation_service()

    async with async_session_factory() as session:
        await service.record_evaluation(
            query="Quantum gravity in KTU",
            user_id=student.id,
            retrieval_sufficient=False,
            top_score=0.35,
            grounding_status="INSUFFICIENT_CONTEXT",
            db=session,
        )

    res = await async_client.get(
        "/api/v1/admin/rag/failures",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "frequently_rejected_queries" in data
    assert "insufficient_context_queries" in data
    assert "low_scoring_queries" in data
    assert any(q["query"] == "Quantum gravity in KTU" for q in data["insufficient_context_queries"])


@pytest.mark.asyncio
async def test_rag_subjects_coverage(async_client: AsyncClient):
    """GET /api/v1/admin/rag/subjects reports subject grounding rate and document counts."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    res = await async_client.get(
        "/api/v1/admin/rag/subjects",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)
    target = next((s for s in data if s["subject_code"] == sub.code), None)
    assert target is not None
    assert target["total_documents"] >= 1
    assert target["ready_documents"] >= 1
    assert target["total_chunks"] >= 1


@pytest.mark.asyncio
async def test_rag_documents_coverage(async_client: AsyncClient):
    """GET /api/v1/admin/rag/documents identifies top retrieved and never retrieved documents."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()
    service = get_rag_evaluation_service()

    async with async_session_factory() as session:
        # Create an unretrieved document
        doc_unused = AcademicDocument(
            subject_id=sub.id,
            title="Unused Document",
            document_type="notes",
            file_name="unused.pdf",
            storage_path="academic/unused.pdf",
            file_url="https://storage.local/unused.pdf",
            uploaded_by=admin.id,
        )
        session.add(doc_unused)
        await session.commit()

        # Record retrieval using doc.id
        await service.record_evaluation(
            query="Safety question",
            user_id=student.id,
            subject_id=sub.id,
            retrieval_sufficient=True,
            retrieved_document_ids=[str(doc.id)],
            db=session,
        )

    res = await async_client.get(
        "/api/v1/admin/rag/documents",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_documents"] >= 2
    assert any(d["document_id"] == str(doc.id) for d in data["top_retrieved_documents"])
    assert any(d["document_id"] == str(doc_unused.id) for d in data["never_retrieved_documents"])


@pytest.mark.asyncio
async def test_rag_latency_percentiles(async_client: AsyncClient):
    """GET /api/v1/admin/rag/latency calculates min, max, avg, p50, and p95 latencies."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()
    service = get_rag_evaluation_service()

    async with async_session_factory() as session:
        for lat in (50.0, 75.0, 100.0, 150.0, 200.0):
            await service.record_evaluation(
                query=f"Latency query {lat}",
                retrieval_latency_ms=lat,
                llm_latency_ms=lat * 2,
                total_latency_ms=lat * 3,
                db=session,
            )

    res = await async_client.get(
        "/api/v1/admin/rag/latency",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["sample_count"] >= 5
    assert data["retrieval_latency"]["p50"] > 0
    assert data["retrieval_latency"]["p95"] >= data["retrieval_latency"]["p50"]
    assert data["total_latency"]["average"] > 0


# ==============================================================================
# 4. BENCHMARK SUITE TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_benchmark_item_creation_and_run(async_client: AsyncClient):
    """Admin can create a controlled benchmark item and execute a live evaluation run."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    # 1. Create a benchmark item
    item_payload = {
        "question": "What are the Four's of Safety in industrial safety engineering?",
        "expected_subject_code": sub.code,
        "expected_module": "Module 1",
        "expected_topic": "Four's of Safety",
        "category": "SAFETY",
        "difficulty": "EASY",
    }
    create_res = await async_client.post(
        "/api/v1/admin/rag/benchmarks",
        json=item_payload,
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert create_res.status_code == 201
    bench_data = create_res.json()
    assert bench_data["expected_subject_code"] == sub.code
    bench_id = bench_data["id"]

    # 2. List benchmarks
    list_res = await async_client.get(
        "/api/v1/admin/rag/benchmarks",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert list_res.status_code == 200
    assert any(b["id"] == bench_id for b in list_res.json())

    # 3. Execute benchmark run
    run_res = await async_client.post(
        "/api/v1/admin/rag/benchmarks/run",
        json={"benchmark_ids": [bench_id], "limit": 5},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert run_res.status_code == 200
    run_data = run_res.json()
    assert run_data["total_evaluated"] == 1
    assert run_data["sufficient_retrieval_count"] == 1
    assert run_data["subject_match_count"] == 1
    assert run_data["average_retrieval_latency_ms"] >= 0
    assert run_data["average_score"] > 0
    assert len(run_data["results"]) == 1
    res_item = run_data["results"][0]
    assert res_item["is_subject_matched"] is True
    assert res_item["grounding_status"] == "GROUNDED"
    assert "accuracy" not in run_data["note"].lower()  # No fabricated accuracy claim


# ==============================================================================
# 5. REGRESSION & INTEGRITY VERIFICATIONS (STEP 10)
# ==============================================================================


@pytest.mark.asyncio
async def test_student_isolation_no_internal_rag_metrics_leaked(async_client: AsyncClient):
    """Students must NEVER receive internal retrieval scores, latency, or evaluation records."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    mock_answer = "Four's of safety answer grounded in KTU academic notes."
    with patch.object(LLMService, "generate", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = (mock_answer, "mock")
        res = await async_client.post(
            "/api/v1/chat",
            json={"message": "Explain Four's of Safety in detail"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert res.status_code == 200
        data = res.json()
        assert "answer" in data
        assert "sources" in data
        assert "retrieval_sufficient" not in data
        assert "top_score" not in data
        assert "average_retrieval_score" not in data
        assert "retrieval_latency_ms" not in data
        assert "llm_latency_ms" not in data
        assert "total_latency_ms" not in data
        assert "grounding_status" not in data
        assert "system_prompt" not in data


@pytest.mark.asyncio
async def test_rag_coverage_endpoint_topics(async_client: AsyncClient):
    """GET /api/v1/admin/rag/coverage returns both subject and STAIR topic coverage."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    res = await async_client.get(
        "/api/v1/admin/rag/coverage",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "subjects" in data
    assert "topics" in data
    assert isinstance(data["subjects"], list)
    assert isinstance(data["topics"], list)
    assert any(s["subject_code"] == sub.code for s in data["subjects"])


@pytest.mark.asyncio
async def test_no_fabricated_official_benchmark_data(async_client: AsyncClient):
    """Verify that no benchmark item claims official KTU endorsement without verification."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    res = await async_client.get(
        "/api/v1/admin/rag/benchmarks",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    items = res.json()
    for item in items:
        assert "official ktu" not in (item.get("question") or "").lower()


@pytest.mark.asyncio
async def test_existing_fours_of_safety_and_blockchain_rejection(async_client: AsyncClient):
    """Verify Four's of Safety is grounded and blockchain is rejected without breaking existing flows."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    # 1. Four's of safety (grounded)
    with patch.object(LLMService, "generate", new_callable=AsyncMock) as mock_llm:
        mock_llm.return_value = ("Four's of safety: Engineering, Education, Enforcement, Enthusiasm.", "mock")
        res_safety = await async_client.post(
            "/api/v1/chat",
            json={"message": "What are the Four's of Safety?"},
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert res_safety.status_code == 200
        assert "Four's of safety" in res_safety.json().get("answer", "")

    # 2. Blockchain (rejected)
    res_block = await async_client.post(
        "/api/v1/chat",
        json={"message": "Explain blockchain proof of work consensus"},
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res_block.status_code == 200
    ans_block = res_block.json().get("answer", "")
    assert "could not find sufficient information" in ans_block or "academic materials" in ans_block


@pytest.mark.asyncio
async def test_existing_daily_tasks_unaffected(async_client: AsyncClient):
    """Verify student daily tasks continue to work normally with Phase 7B active."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    res = await async_client.get(
        "/api/v1/daily-tasks",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 200
    assert "items" in res.json()


@pytest.mark.asyncio
async def test_existing_quiz_unaffected(async_client: AsyncClient):
    """Verify student quiz functionality remains unaffected by RAG evaluation additions."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    res = await async_client.get(
        "/api/v1/quizzes/history",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "items" in data


@pytest.mark.asyncio
async def test_existing_adaptive_recommendations_unaffected(async_client: AsyncClient):
    """Verify adaptive learning recommendations continue working cleanly."""
    admin, admin_token, student, student_token, sub, doc = await setup_rag_eval_environment()

    res = await async_client.get(
        "/api/v1/adaptive/recommendations",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "items" in data
    assert "total" in data


