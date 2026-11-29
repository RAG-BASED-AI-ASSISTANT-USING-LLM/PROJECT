import uuid
import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, patch

from app.core.config import Settings
from app.core.security import create_access_token, hash_password
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.chat import ChatRequest
from app.services.bm25 import get_bm25_service
from app.services.chat import ChatService, get_chat_service
from app.services.llm.mock import MockLLMProvider
from app.services.llm.service import LLMService
from app.services.prompt_builder import GROUNDED_UNAVAILABLE_RESPONSE
from app.services.retrieval_validator import (
    RetrievalValidationService,
    get_retrieval_validator,
)


async def create_validation_test_student(
    username: str,
    email: str,
    branch: str = "CSE",
    semester: str = "S7",
):
    """Helper to create an authenticated test student."""
    async with async_session_factory() as session:
        user = User(
            username=username,
            email=email,
            password_hash=hash_password("ValidPassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        profile = StudentProfile(
            user_id=user.id,
            branch=branch,
            active_semester=semester,
        )
        session.add(profile)
        await session.commit()
        await session.refresh(user)

        token = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role}
        )
        return user, token


# ==============================================================================
# 1. Configurable Settings & Threshold Tests
# ==============================================================================


def test_relevance_threshold_configuration():
    """Verify RETRIEVAL_MIN_SCORE, RETRIEVAL_MIN_RESULTS, RETRIEVAL_MAX_CONTEXT_CHUNKS."""
    custom_settings = Settings(
        RETRIEVAL_MIN_SCORE=0.65,
        RETRIEVAL_MIN_RESULTS=2,
        RETRIEVAL_MAX_CONTEXT_CHUNKS=3,
    )
    validator = RetrievalValidationService(settings=custom_settings)

    # Chunks with scores below 0.65
    chunks = [
        {"id": "c1", "content": "Topic Alpha definition", "score": 0.60, "metadata": {"subject": "CST401"}},
        {"id": "c2", "content": "Topic Beta definition", "score": 0.55, "metadata": {"subject": "CST401"}},
    ]
    res = validator.validate(chunks, "Explain Topic Alpha")
    assert res.is_valid is False
    assert "below_threshold" in str(res.rejection_reason)

    # Chunk with score >= 0.65 but only 1 result (min_results=2 requires 2)
    chunks2 = [
        {"id": "c1", "content": "Topic Alpha definition", "score": 0.75, "metadata": {"subject": "CST401"}},
    ]
    res2 = validator.validate(chunks2, "Explain Topic Alpha")
    assert res2.is_valid is False
    assert "below_min_results" in str(res2.rejection_reason)


# ==============================================================================
# 2. Duplicate Context Removal & Context Capping Tests
# ==============================================================================


def test_duplicate_context_removal_and_context_capping():
    """Verify duplicate chunks are removed and context is capped to max_context_chunks."""
    validator = RetrievalValidationService()

    doc_id = str(uuid.uuid4())
    chunks = [
        {
            "id": "c1",
            "content": "A* search algorithm heuristic path cost g(n) + h(n).",
            "score": 0.85,
            "metadata": {"document_id": doc_id, "chunk_index": 0, "subject_code": "CST401"},
        },
        # Duplicate of chunk 0 with lower score
        {
            "id": "c1_dup",
            "content": "A* search algorithm heuristic path cost g(n) + h(n).",
            "score": 0.70,
            "metadata": {"document_id": doc_id, "chunk_index": 0, "subject_code": "CST401"},
        },
        # Chunk 1
        {
            "id": "c2",
            "content": "Admissibility condition of heuristic h(n) in A* search.",
            "score": 0.80,
            "metadata": {"document_id": doc_id, "chunk_index": 1, "subject_code": "CST401"},
        },
        # Extra chunks to test capping
        {
            "id": "c3",
            "content": "Monotonicity and consistency of heuristic in A* search.",
            "score": 0.78,
            "metadata": {"document_id": doc_id, "chunk_index": 2, "subject_code": "CST401"},
        },
        {
            "id": "c4",
            "content": "Optimality of A* search under tree and graph search.",
            "score": 0.75,
            "metadata": {"document_id": doc_id, "chunk_index": 3, "subject_code": "CST401"},
        },
        {
            "id": "c5",
            "content": "Time and space complexity of A* search algorithm.",
            "score": 0.72,
            "metadata": {"document_id": doc_id, "chunk_index": 4, "subject_code": "CST401"},
        },
    ]

    res = validator.validate(chunks, "Explain A* algorithm", max_context_chunks=3)
    assert res.is_valid is True
    # Deduplication removed duplicate of chunk_index 0
    # And capped to max_context_chunks = 3
    assert len(res.accepted_chunks) == 3
    # Top chunk should have the higher score (0.85, not 0.70)
    assert res.accepted_chunks[0]["score"] == 0.85
    assert res.top_score == 0.85


# ==============================================================================
# 3. TEST A: "Four's of Safety" Retrieval & Acceptance
# ==============================================================================


def test_test_a_fours_of_safety_retrieved_and_accepted():
    """TEST A: Question 'Four's of Safety' retrieves and accepts MCN401 relevant chunks."""
    validator = get_retrieval_validator()

    mcn401_fours_chunk = {
        "id": "mcn401_1",
        "content": (
            "Fours of safety\n"
            "1. Engineering: safety at the design, equipment installation stage\n"
            "2. Education: education of employees in safe practices\n"
            "3. Enlistment: arouse interest of employees and management toward accident prevention\n"
            "4. Encouragement: enforce adherence to safety rules and incentives"
        ),
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "MCN401",
            "subject": "MCN401 - Industrial Safety Engineering",
            "module": "Module 1",
            "page_number": 1,
        },
        "score": 0.794,
    }

    res = validator.validate(
        retrieved_chunks=[mcn401_fours_chunk],
        query="Explain Four's of Safety",
        student_branch="CSE",
        student_semester="S7",
    )
    assert res.is_valid is True
    assert res.accepted_count == 1
    assert res.top_score == 0.794
    assert res.accepted_chunks[0]["metadata"]["subject_code"] == "MCN401"
    assert "Engineering" in res.accepted_chunks[0]["content"]


# ==============================================================================
# 4. TEST B: "Explain A* algorithm" Retrieval
# ==============================================================================


def test_test_b_a_star_algorithm_retrieved_when_available():
    """TEST B: Question 'Explain A* algorithm' retrieves CST401 AI content if available."""
    validator = get_retrieval_validator()

    cst401_ai_chunk = {
        "id": "cst401_ai_1",
        "content": "A* search algorithm evaluates nodes using f(n) = g(n) + h(n) where h is heuristic.",
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "CST401",
            "subject": "Artificial Intelligence",
            "module": "Module 1",
            "topic": "Informed Search",
            "page_number": 12,
        },
        "score": 0.88,
    }

    res = validator.validate(
        retrieved_chunks=[cst401_ai_chunk],
        query="Explain A* algorithm",
        student_branch="CSE",
        student_semester="S7",
    )
    assert res.is_valid is True
    assert res.accepted_count == 1
    assert res.top_score == 0.88
    assert res.accepted_chunks[0]["metadata"]["subject_code"] == "CST401"


# ==============================================================================
# 5. TEST C: "Explain blockchain architecture" (Unavailable in KTU Materials)
# ==============================================================================


def test_test_c_blockchain_architecture_unavailable_in_ktu():
    """TEST C: Question 'Explain blockchain architecture' when not present in KTU materials.

    Expected: Unrelated MCN401 chunks rejected; validator returns is_valid=False.
    """
    validator = get_retrieval_validator()

    # When blockchain is searched against an industrial safety database,
    # top results are unrelated safety chunks with low scores and zero keyword match.
    unrelated_safety_chunks = [
        {
            "id": "safety_domino",
            "content": "Heinrichs Domino Theory: According to Heinrich, an accident is one factor in a sequence.",
            "metadata": {
                "branch": "CSE",
                "semester": "S7",
                "subject_code": "MCN401",
                "subject": "Industrial Safety Engineering",
                "module": "Module 1",
            },
            "score": 0.4222,
        },
        {
            "id": "safety_systems",
            "content": "SYSTEMS THEORY: A system is a group of regularly interacting parts.",
            "metadata": {
                "branch": "CSE",
                "semester": "S7",
                "subject_code": "MCN401",
                "subject": "Industrial Safety Engineering",
                "module": "Module 1",
            },
            "score": 0.4075,
        },
    ]

    res = validator.validate(
        retrieved_chunks=unrelated_safety_chunks,
        query="Explain blockchain architecture",
        student_branch="CSE",
        student_semester="S7",
    )
    assert res.is_valid is False
    assert res.accepted_count == 0
    assert "below_threshold" in str(res.rejection_reason)


# ==============================================================================
# 6. TEST D: Common Word Query in Unrelated Documents Rejected
# ==============================================================================


def test_test_d_common_word_unrelated_context_rejected():
    """TEST D: Question containing common words ('process', 'systems') appearing in unrelated documents.

    Expected: Unrelated Industrial Safety documents must NOT be treated as sufficient evidence
    for an Operating Systems question.
    """
    validator = get_retrieval_validator()

    # Document contains 'process' and 'system' in safety context,
    # but does NOT contain 'operating systems' or 'scheduling'
    weak_common_word_chunk = {
        "id": "safety_org",
        "content": "Safety organization can be defined as the structure and process by which groups interact.",
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "MCN401",
            "subject": "Industrial Safety Engineering",
            "module": "Module 1",
        },
        "score": 0.52,  # weak score hovering near threshold
    }

    res = validator.validate(
        retrieved_chunks=[weak_common_word_chunk],
        query="Explain process scheduling in operating systems",
        student_branch="CSE",
        student_semester="S7",
    )
    # Rejection because primary domain keywords ('operating', 'scheduling') are completely absent
    assert res.is_valid is False
    assert res.accepted_count == 0


# ==============================================================================
# 7. TEST E: Low-Confidence Retrieval -> LLM Call Skipped
# ==============================================================================


@pytest.mark.asyncio
async def test_test_e_llm_call_skipped_when_retrieval_insufficient():
    """TEST E: Low-confidence retrieval.

    Expected: LLM is not called; grounded unavailable response returned.
    """
    mock_retrieval = AsyncMock()
    # Hybrid retrieval returns candidates below threshold
    mock_retrieval.search.return_value = [
        {
            "content": "General safety rules in manufacturing plants.",
            "metadata": {"subject_code": "MCN401"},
            "score": 0.38,
        }
    ]

    mock_llm = AsyncMock()
    mock_llm.generate.return_value = ("Fabricated answer", "mock")

    chat_service = ChatService(
        retrieval_service=mock_retrieval,
        llm_service=mock_llm,
    )

    user, token = await create_validation_test_student("test_e_student", "teste@ktu.edu.in")
    req = ChatRequest(message="Explain quantum cryptography")

    async with async_session_factory() as db:
        session, answer, sources = await chat_service.answer_chat(request=req, user=user, db=db)

    # 1. LLM must NOT be called
    assert not mock_llm.generate.called

    # 2. Grounded unavailable message returned
    assert answer == GROUNDED_UNAVAILABLE_RESPONSE

    # 3. Sources are empty
    assert len(sources) == 0


# ==============================================================================
# 8. STAIR Subject Metadata Validation (Section 6)
# ==============================================================================


def test_subject_metadata_validation():
    """Verify STAIR metadata semester and branch compatibility."""
    validator = get_retrieval_validator()

    # S1 chunk retrieved for an S7 student asking for S7 topic
    mismatched_sem_chunk = {
        "id": "s1_chunk",
        "content": "Basics of calculus and limits for first semester engineering students.",
        "metadata": {
            "branch": "CSE",
            "semester": "S1",
            "subject_code": "MAT101",
        },
        "score": 0.58,
    }

    res = validator.validate(
        retrieved_chunks=[mismatched_sem_chunk],
        query="Explain limits and continuity in calculus",
        student_branch="CSE",
        student_semester="S7",  # Mismatched semester
    )
    assert res.is_valid is False
    assert res.accepted_count == 0


# ==============================================================================
# 9. End-to-End Chat API: Grounded Four's of Safety vs Blockchain (Section 12)
# ==============================================================================


@pytest.mark.asyncio
async def test_grounded_fours_of_safety_chat_response(async_client: AsyncClient):
    """Verify POST /api/v1/chat for 'Explain Four's of Safety' generates explanation using

    MCN401 retrieved content (Engineering, Education, Enlistment, Encouragement).
    """
    user, token = await create_validation_test_student("safety_user", "safety@ktu.edu.in")
    headers = {"Authorization": f"Bearer {token}"}

    fours_chunk = {
        "content": (
            "Fours of safety\n"
            "1.Engineering:safetyatthedesign,equipmentinstallationstage\n"
            "2.Education:educationofemployeesinsafepractices\n"
            "3.Enlistment:arouseinterestofemployeesandmanagement\n"
            "4.Encouragement:toenforceadherencetosaferules"
        ),
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "MCN401",
            "subject": "Industrial Safety Engineering",
            "module": "Module 1",
            "page_number": 1,
        },
        "score": 0.85,
    }

    with patch("app.services.chat.HybridRetrievalService.search", new_callable=AsyncMock) as mock_search:
        mock_search.return_value = [fours_chunk]

        resp = await async_client.post(
            "/api/v1/chat",
            json={"message": "Explain Four's of Safety"},
            headers=headers,
        )

        assert resp.status_code == 200
        data = resp.json()

        # Verify Four E's are explained
        answer = data["answer"]
        assert "Engineering" in answer
        assert "Education" in answer
        assert "Enlistment" in answer
        assert "Encouragement" in answer

        # Verify source citation
        assert len(data["sources"]) == 1
        assert data["sources"][0]["title"] == "MCN401"
        assert data["sources"][0]["module"] == "Module 1"
        assert data["sources"][0]["page"] == 1


@pytest.mark.asyncio
async def test_blockchain_unavailable_chat_response(async_client: AsyncClient):
    """Verify POST /api/v1/chat for 'Explain blockchain architecture' when not present in KTU materials

    returns exact unavailable response without hallucination.
    """
    user, token = await create_validation_test_student("bc_user", "bc@ktu.edu.in")
    headers = {"Authorization": f"Bearer {token}"}

    # Simulate retrieval returning low-scoring unrelated safety chunks
    unrelated_chunk = {
        "content": "Heinrichs Domino Theory of accident causation in industrial environments.",
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "MCN401",
            "subject": "Industrial Safety Engineering",
        },
        "score": 0.42,
    }

    with patch("app.services.chat.HybridRetrievalService.search", new_callable=AsyncMock) as mock_search:
        mock_search.return_value = [unrelated_chunk]

        resp = await async_client.post(
            "/api/v1/chat",
            json={"message": "Explain blockchain architecture"},
            headers=headers,
        )

        assert resp.status_code == 200
        data = resp.json()

        # Answer must state topic was not found in available KTU materials
        assert data["answer"] == GROUNDED_UNAVAILABLE_RESPONSE
        # No sources returned for ungrounded topic
        assert data["sources"] == []


@pytest.mark.asyncio
async def test_stream_chat_unavailable_when_retrieval_insufficient(async_client: AsyncClient):
    """Verify streaming POST /api/v1/chat with stream=True returns unavailable message and sources=[]."""
    user, token = await create_validation_test_student("stream_fail_user", "streamfail@ktu.edu.in")
    headers = {"Authorization": f"Bearer {token}"}

    with patch("app.services.chat.HybridRetrievalService.search", new_callable=AsyncMock) as mock_search:
        mock_search.return_value = []

        resp = await async_client.post(
            "/api/v1/chat",
            json={"message": "Explain quantum computing algorithms", "stream": True},
            headers=headers,
        )

        assert resp.status_code == 200
        body = resp.text
        assert GROUNDED_UNAVAILABLE_RESPONSE in body
        assert '"done": true' in body
        assert '"sources": []' in body


# ==============================================================================
# 11. Generic Single-Word False Positive vs Multi-Term Semantic Grounding Tests
# ==============================================================================


def test_blockchain_proof_of_work_rejected_against_generic_proof_material():
    """Verify 'Explain blockchain proof of work consensus' is rejected when only
    unrelated materials with generic 'proof' or 'work' words exist (even at score 0.65+).
    """
    validator = get_retrieval_validator()

    # CST401 propositional logic chunk that contains the generic word 'proof'
    propositional_logic_chunk = {
        "id": "cst401_logic_proof",
        "content": "Formal Proof Step-by-Step in Propositional Logic: inference rules and resolution refutation.",
        "score": 0.6543,
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "CST401",
            "subject": "Artificial Intelligence",
            "module": "Module 2",
        },
    }

    res = validator.validate(
        retrieved_chunks=[propositional_logic_chunk],
        query="Explain blockchain proof of work consensus",
        student_branch="CSE",
        student_semester="S7",
    )
    assert res.is_valid is False
    assert res.accepted_count == 0


def test_fours_of_safety_remains_grounded():
    """Verify 'What are the Four's of Safety?' remains grounded with MCN401 material."""
    validator = get_retrieval_validator()

    fours_chunk = {
        "id": "mcn401_fours",
        "content": (
            "The Four's of Safety in industrial safety engineering are: "
            "Engineering, Education, Enforcement, and Enthusiasm."
        ),
        "score": 0.794,
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "MCN401",
            "subject": "Industrial Safety Engineering",
            "module": "Module 1",
        },
    }

    res = validator.validate(
        retrieved_chunks=[fours_chunk],
        query="What are the Four's of Safety?",
        student_branch="CSE",
        student_semester="S7",
    )
    assert res.is_valid is True
    assert res.accepted_count == 1
    assert res.accepted_chunks[0]["metadata"]["subject_code"] == "MCN401"


def test_industrial_safety_remains_grounded():
    """Verify 'What is industrial safety?' remains grounded with MCN401 material."""
    validator = get_retrieval_validator()

    safety_chunk = {
        "id": "mcn401_intro",
        "content": "Industrial safety engineering deals with hazards, risk assessment, and accident prevention.",
        "score": 0.80,
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "MCN401",
            "subject": "Industrial Safety Engineering",
            "module": "Module 1",
        },
    }

    res = validator.validate(
        retrieved_chunks=[safety_chunk],
        query="What is industrial safety?",
        student_branch="CSE",
        student_semester="S7",
    )
    assert res.is_valid is True
    assert res.accepted_count == 1


def test_unsafe_acts_and_unsafe_conditions_remains_grounded():
    """Verify 'What are unsafe acts and unsafe conditions?' remains grounded when MCN401 material exists."""
    validator = get_retrieval_validator()

    unsafe_chunk = {
        "id": "mcn401_unsafe",
        "content": "Unsafe acts by workers and unsafe conditions in the facility account for the majority of industrial accidents.",
        "score": 0.76,
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "MCN401",
            "subject": "Industrial Safety Engineering",
            "module": "Module 1",
        },
    }

    res = validator.validate(
        retrieved_chunks=[unsafe_chunk],
        query="What are unsafe acts and unsafe conditions?",
        student_branch="CSE",
        student_semester="S7",
    )
    assert res.is_valid is True
    assert res.accepted_count == 1


def test_legitimate_query_with_generic_word_proof_is_not_rejected():
    """Verify legitimate questions containing the word 'proof' are NOT rejected
    when multi-term topical support exists in the retrieved material.
    """
    validator = get_retrieval_validator()

    logic_proof_chunk = {
        "id": "cst401_proof_valid",
        "content": "Formal Proof Step-by-Step in Propositional Logic: deriving a conclusion from premises using inference rules.",
        "score": 0.78,
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "CST401",
            "subject": "Artificial Intelligence",
            "module": "Module 2",
        },
    }

    # Multi-term legitimate query where 'proof' + 'formal' or 'propositional logic' match
    res = validator.validate(
        retrieved_chunks=[logic_proof_chunk],
        query="Formal proof in propositional logic",
        student_branch="CSE",
        student_semester="S7",
    )
    assert res.is_valid is True
    assert res.accepted_count == 1

    # Another legitimate query: 'Explain proof by resolution'
    res2 = validator.validate(
        retrieved_chunks=[{
            "id": "cst401_resolution",
            "content": "Resolution refutation is a proof procedure by contradiction in propositional and first-order logic.",
            "score": 0.77,
            "metadata": {
                "branch": "CSE",
                "semester": "S7",
                "subject_code": "CST401",
                "subject": "Artificial Intelligence",
                "module": "Module 2",
            },
        }],
        query="Explain proof by resolution",
        student_branch="CSE",
        student_semester="S7",
    )
    assert res2.is_valid is True
    assert res2.accepted_count == 1
