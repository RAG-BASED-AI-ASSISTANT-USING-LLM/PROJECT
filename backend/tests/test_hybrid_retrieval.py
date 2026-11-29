import uuid
import pytest
from httpx import AsyncClient

from app.core.security import create_access_token, hash_password
from app.db.models.document_chunk import DocumentChunk
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.retrieval import SearchResponse, STAIRMetadata
from app.services.bm25 import BM25Service, academic_tokenize, get_bm25_service
from app.services.chunker import DocumentChunker, get_document_chunker
from app.services.embedding import get_embedding_service
from app.services.qdrant import QdrantService, get_qdrant_service
from app.services.retrieval import HybridRetrievalService, get_retrieval_service
from app.services.structure_detector import (
    AcademicModule,
    DocumentStructureDetector,
    get_structure_detector,
)


async def seed_retrieval_test_user():
    """Helper to create an authenticated student with profile for retrieval testing."""
    async with async_session_factory() as session:
        user = User(
            username=f"retrieval_user_{uuid.uuid4().hex[:8]}",
            email=f"retrieval_{uuid.uuid4().hex[:8]}@ktu.edu",
            password_hash=hash_password("StudentPass123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        profile = StudentProfile(
            user_id=user.id,
            branch="CSE",
            active_semester="S7",
        )
        session.add(profile)
        await session.commit()
        await session.refresh(user)

        token = create_access_token({"sub": str(user.id), "username": user.username, "role": user.role})
        return user, token


# ==============================================================================
# 1. STAIR METADATA CREATION & STRUCTURE DETECTION TESTS
# ==============================================================================


def test_stair_metadata_creation_and_structure_detection():
    """Verify STAIR metadata structure and document structure detection.

    Validates prompt example:
    Input:
    "Module 1
    Introduction to AI
    Intelligent Agents"
    Metadata:
    { module: "Module 1", topic: "Introduction to AI" }
    """
    detector = get_structure_detector()

    # 1. Exact prompt example
    example_input = (
        "Module 1\n"
        "Introduction to AI\n"
        "Intelligent Agents\n"
        "An intelligent agent is an autonomous entity that perceives its environment."
    )
    detected = detector.detect(example_input)
    assert detected.module == "Module 1"
    assert detected.topic == "Introduction to AI"

    # 2. Document chunker equipped with STAIR metadata
    chunker = DocumentChunker(chunk_size=500, chunk_overlap=50)
    doc_id = uuid.uuid4()
    chunks = chunker.chunk_document(
        full_text=example_input,
        document_id=doc_id,
        subject="CST401 - Artificial Intelligence",
        branch="CSE",
        semester="S7",
        document_type="notes",
        subject_code="CST401",
        subject_name="Artificial Intelligence",
    )

    assert len(chunks) >= 1
    chunk_meta = chunks[0].metadata

    # Validate exact STAIR structure
    assert chunk_meta["branch"] == "CSE"
    assert chunk_meta["semester"] == "S7"
    assert chunk_meta["subject_code"] == "CST401"
    assert chunk_meta["subject_name"] == "Artificial Intelligence"
    assert chunk_meta["module"] == "Module 1"
    assert chunk_meta["topic"] == "Introduction to AI"
    assert chunk_meta["document_type"] == "notes"
    assert chunk_meta["document_id"] == str(doc_id)
    assert chunk_meta["chunk_index"] == 0
    # Preserved existing metadata
    assert chunk_meta["subject"] == "CST401 - Artificial Intelligence"
    assert "char_count" in chunk_meta

    # Validate Pydantic schema serialization
    stair_obj = STAIRMetadata(**chunk_meta)
    assert stair_obj.module == "Module 1"
    assert stair_obj.subject_code == "CST401"


def test_structure_detection_fallback_preserves_metadata():
    """Verify that if detection fails, existing metadata is preserved without breaking."""
    detector = get_structure_detector()
    plain_text = "This is a body paragraph discussing asymptotic complexity and recurrence relations."

    detected = detector.detect(
        plain_text,
        fallback_module="Module 4",
        fallback_topic="Algorithm Analysis",
    )
    assert detected.module == "Module 4"
    assert detected.topic == "Algorithm Analysis"

    # Also test empty text defaults
    empty_detected = detector.detect("")
    assert empty_detected.module == ""
    assert empty_detected.topic == ""


# ==============================================================================
# 2. VECTOR FILTERING IN QDRANT TESTS
# ==============================================================================


def test_vector_filtering_in_qdrant():
    """Verify Qdrant vector search strictly respects academic filters (branch, semester, subject, doc_type)."""
    qdrant = get_qdrant_service(collection_name="test_qdrant_filter_collection")
    collection = "test_qdrant_filter_collection"
    qdrant.ensure_collection(collection, vector_size=4)

    chunker = get_document_chunker()
    # Chunk 1: CSE S7 CST401
    c1 = chunker.chunk_document(
        full_text="A* algorithm and heuristic search algorithms in AI",
        document_id=str(uuid.uuid4()),
        subject="CST401 - Artificial Intelligence",
        branch="CSE",
        semester="S7",
        document_type="notes",
        subject_code="CST401",
        subject_name="Artificial Intelligence",
    )
    # Chunk 2: ECE S7 ECT401
    c2 = chunker.chunk_document(
        full_text="Digital Signal Processing filter design",
        document_id=str(uuid.uuid4()),
        subject="ECT401 - Digital Signal Processing",
        branch="ECE",
        semester="S7",
        document_type="notes",
        subject_code="ECT401",
        subject_name="Digital Signal Processing",
    )
    # Chunk 3: CSE S5 CST301
    c3 = chunker.chunk_document(
        full_text="Formal Language and Automata Theory Turing Machines",
        document_id=str(uuid.uuid4()),
        subject="CST301 - FLAT",
        branch="CSE",
        semester="S5",
        document_type="syllabus",
        subject_code="CST301",
        subject_name="FLAT",
    )

    all_chunks = c1 + c2 + c3
    embeddings = [
        [0.5, 0.5, 0.5, 0.5],
        [0.1, 0.2, 0.3, 0.4],
        [0.9, 0.1, 0.1, 0.1],
    ]
    qdrant.upsert_chunks(all_chunks, embeddings, collection_name=collection)

    # Search with CSE + S7 filters
    cse_s7_results = qdrant.search(
        query_vector=[0.5, 0.5, 0.5, 0.5],
        limit=10,
        filters={"branch": "CSE", "semester": "S7"},
        collection_name=collection,
    )
    assert len(cse_s7_results) == 1
    assert cse_s7_results[0]["metadata"]["subject_code"] == "CST401"
    assert cse_s7_results[0]["metadata"]["branch"] == "CSE"
    assert cse_s7_results[0]["metadata"]["semester"] == "S7"

    # Search with document_type filter
    syllabus_results = qdrant.search(
        query_vector=[0.9, 0.1, 0.1, 0.1],
        limit=10,
        filters={"document_type": "syllabus"},
        collection_name=collection,
    )
    assert len(syllabus_results) == 1
    assert syllabus_results[0]["metadata"]["subject_code"] == "CST301"

    # Search with non-existent branch yields empty list
    mech_results = qdrant.search(
        query_vector=[0.5, 0.5, 0.5, 0.5],
        limit=10,
        filters={"branch": "ME"},
        collection_name=collection,
    )
    assert len(mech_results) == 0


# ==============================================================================
# 3. BM25 KEYWORD RETRIEVAL TESTS
# ==============================================================================


def test_bm25_retrieval_exact_technical_algorithms_subject_codes():
    """Verify BM25 handles exact terms, technical words, algorithms (A*), and subject codes (CST401)."""
    bm25 = get_bm25_service()
    bm25.clear()

    corpus = [
        {
            "id": "c1",
            "content": "Module 1: Introduction to AI. The A* algorithm is an optimal heuristic search algorithm.",
            "metadata": {"branch": "CSE", "semester": "S7", "subject_code": "CST401", "module": "Module 1"},
        },
        {
            "id": "c2",
            "content": "Module 2: Relational database normalization forms 1NF 2NF 3NF and BCNF dependencies.",
            "metadata": {"branch": "CSE", "semester": "S7", "subject_code": "CST402", "module": "Module 2"},
        },
        {
            "id": "c3",
            "content": "Module 3: Computer Networks transport layer TCP/IP protocols and sliding window flow control.",
            "metadata": {"branch": "CSE", "semester": "S7", "subject_code": "CST403", "module": "Module 3"},
        },
    ]
    bm25.add_chunks(corpus)

    # 1. Algorithms: "A* algorithm" and "A star algorithm"
    r_alg = bm25.search("Explain A star algorithm", filters={"branch": "CSE"})
    assert len(r_alg) >= 1
    assert r_alg[0]["id"] == "c1"
    assert r_alg[0]["score"] > 0.0

    r_star = bm25.search("A* algorithm heuristic", filters={"branch": "CSE"})
    assert len(r_star) >= 1
    assert r_star[0]["id"] == "c1"

    # 2. Technical terms: "2NF" and "BCNF"
    r_tech = bm25.search("What is 2NF and BCNF normalization?", filters={"branch": "CSE"})
    assert len(r_tech) >= 1
    assert r_tech[0]["id"] == "c2"

    # 3. Exact subject code: "CST403"
    r_code = bm25.search("CST403 syllabus", filters={"branch": "CSE"})
    assert len(r_code) >= 1
    assert r_code[0]["id"] == "c3"

    # 4. Tokenizer verification
    tokens = academic_tokenize("CST401 A* 1NF TCP/IP")
    assert "cst401" in tokens
    assert "a_star" in tokens
    assert "1nf" in tokens
    assert "tcp_ip" in tokens


# ==============================================================================
# 4. HYBRID RANKING & RESULT FUSION TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_hybrid_ranking_and_score_fusion():
    """Verify result fusion combining vector scores and BM25 scores with configurable weights."""
    qdrant = get_qdrant_service(collection_name="test_fusion_collection")
    qdrant.ensure_collection("test_fusion_collection", vector_size=384)
    bm25 = get_bm25_service()
    bm25.clear()

    embedding_service = get_embedding_service()
    chunker = get_document_chunker()

    doc_text_1 = "Explain normalization forms in database systems 1NF 2NF 3NF"
    doc_text_2 = "Lexical analysis tokens and regular expressions in compiler design"

    chunks_1 = chunker.chunk_document(
        full_text=doc_text_1,
        document_id=str(uuid.uuid4()),
        subject="CST402 DBMS",
        branch="CSE",
        semester="S7",
        document_type="notes",
        subject_code="CST402",
        subject_name="DBMS",
    )
    chunks_2 = chunker.chunk_document(
        full_text=doc_text_2,
        document_id=str(uuid.uuid4()),
        subject="CST403 Compiler",
        branch="CSE",
        semester="S7",
        document_type="notes",
        subject_code="CST403",
        subject_name="Compiler",
    )

    all_chunks = chunks_1 + chunks_2
    vecs = embedding_service.generate_embeddings([c.content for c in all_chunks])

    qdrant.upsert_chunks(all_chunks, vecs, collection_name="test_fusion_collection")
    bm25.add_chunks(all_chunks)

    retrieval_service = HybridRetrievalService(
        qdrant_service=qdrant,
        embedding_service=embedding_service,
        bm25_service=bm25,
    )

    # 1. Search with default weights (0.7 vector, 0.3 BM25)
    results = await retrieval_service.search(
        query="Explain normalization 2NF",
        branch="CSE",
        semester="S7",
        top_k=2,
    )
    assert len(results) > 0
    top_hit = results[0]
    assert "normalization" in top_hit["content"]
    assert top_hit["metadata"]["subject_code"] == "CST402"
    assert 0.0 <= top_hit["score"] <= 1.0

    # 2. Configurable weights override: 0.1 vector, 0.9 BM25
    bm25_heavy = await retrieval_service.search(
        query="normalization",
        branch="CSE",
        semester="S7",
        vector_weight=0.1,
        bm25_weight=0.9,
        top_k=2,
    )
    assert len(bm25_heavy) > 0
    assert 0.0 <= bm25_heavy[0]["score"] <= 1.0


# ==============================================================================
# 5. SECURITY & UNAUTHORIZED ACCESS REJECTION TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_retrieval_api_unauthorized_access_rejected(async_client: AsyncClient):
    """Verify that unauthenticated requests to /api/v1/retrieval/search return HTTP 401."""
    # 1. Unauthenticated POST
    post_res = await async_client.post(
        "/api/v1/retrieval/search",
        json={"query": "Explain normalization", "branch": "CSE", "semester": "S7"},
    )
    assert post_res.status_code == 401

    # 2. Unauthenticated GET
    get_res = await async_client.get(
        "/api/v1/retrieval/search?query=Explain+normalization&branch=CSE&semester=S7"
    )
    assert get_res.status_code == 401

    # 3. Invalid token POST
    invalid_res = await async_client.post(
        "/api/v1/retrieval/search",
        headers={"Authorization": "Bearer invalid.token.value"},
        json={"query": "Explain normalization"},
    )
    assert invalid_res.status_code == 401


# ==============================================================================
# 6. RETRIEVAL API ENDPOINT TESTS (POST & GET)
# ==============================================================================


@pytest.mark.asyncio
async def test_retrieval_api_post_endpoint_format(async_client: AsyncClient):
    """Verify POST /api/v1/retrieval/search accepts student query and returns STAIR response format."""
    user, token = await seed_retrieval_test_user()

    # Preload mock chunk in BM25
    bm25 = get_bm25_service()
    bm25.add_chunks(
        [
            {
                "id": "post_doc_1",
                "content": "Normalization in relational databases eliminates data redundancy. 1NF, 2NF, 3NF.",
                "metadata": {
                    "branch": "CSE",
                    "semester": "S7",
                    "subject_code": "CST401",
                    "subject_name": "Database Systems",
                    "module": "Module 2",
                    "topic": "Normalization Forms",
                    "document_type": "notes",
                    "document_id": str(uuid.uuid4()),
                    "chunk_index": 0,
                },
            }
        ]
    )

    payload = {
        "query": "Explain normalization",
        "semester": "S7",
        "branch": "CSE",
        "subject_code": "CST401",
        "top_k": 5,
    }

    res = await async_client.post(
        "/api/v1/retrieval/search",
        headers={"Authorization": f"Bearer {token}"},
        json=payload,
    )
    assert res.status_code == 200

    data = res.json()
    assert "results" in data
    assert isinstance(data["results"], list)
    assert len(data["results"]) >= 1

    first = data["results"][0]
    assert "content" in first
    assert "metadata" in first
    assert "score" in first
    assert isinstance(first["score"], float)

    meta = first["metadata"]
    assert meta["branch"] == "CSE"
    assert meta["semester"] == "S7"
    assert meta["subject_code"] == "CST401"
    assert meta["subject_name"] == "Database Systems"
    assert meta["module"] == "Module 2"
    assert meta["topic"] == "Normalization Forms"


@pytest.mark.asyncio
async def test_retrieval_api_get_endpoint(async_client: AsyncClient):
    """Verify GET /api/v1/retrieval/search works with query parameters."""
    user, token = await seed_retrieval_test_user()

    bm25 = get_bm25_service()
    bm25.add_chunks(
        [
            {
                "id": "get_doc_1",
                "content": "A* search algorithm evaluates nodes by combining cost g(n) and heuristic h(n).",
                "metadata": {
                    "branch": "CSE",
                    "semester": "S7",
                    "subject_code": "CST401",
                    "subject_name": "Artificial Intelligence",
                    "module": "Module 1",
                    "topic": "Heuristic Search",
                    "document_type": "notes",
                    "document_id": str(uuid.uuid4()),
                    "chunk_index": 0,
                },
            }
        ]
    )

    res = await async_client.get(
        "/api/v1/retrieval/search?query=A+star+algorithm&branch=CSE&semester=S7&top_k=3",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "results" in data
    assert len(data["results"]) >= 1
    assert "A*" in data["results"][0]["content"] or "algorithm" in data["results"][0]["content"]


@pytest.mark.asyncio
async def test_retrieval_student_profile_fallback(async_client: AsyncClient):
    """Verify that when branch and semester are omitted in query, they default from the student's profile."""
    user, token = await seed_retrieval_test_user()
    # User's profile has branch="CSE", active_semester="S7"

    bm25 = get_bm25_service()
    bm25.add_chunks(
        [
            {
                "id": "profile_doc_1",
                "content": "CSE S7 compiler design and code optimization techniques.",
                "metadata": {
                    "branch": "CSE",
                    "semester": "S7",
                    "subject_code": "CST402",
                    "subject_name": "Compiler Design",
                    "module": "Module 1",
                    "topic": "Code Optimization",
                    "document_type": "notes",
                    "document_id": str(uuid.uuid4()),
                    "chunk_index": 0,
                },
            }
        ]
    )

    # Query without specifying branch or semester in payload
    res = await async_client.post(
        "/api/v1/retrieval/search",
        headers={"Authorization": f"Bearer {token}"},
        json={"query": "code optimization", "top_k": 3},
    )
    assert res.status_code == 200
    data = res.json()
    assert len(data["results"]) >= 1
    assert data["results"][0]["metadata"]["branch"] == "CSE"
    assert data["results"][0]["metadata"]["semester"] == "S7"
