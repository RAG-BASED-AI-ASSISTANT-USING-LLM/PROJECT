import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, patch

from app.core.security import create_access_token, hash_password
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.llm.base import BaseLLMProvider, LLMProviderError
from app.services.llm.mock import MockLLMProvider
from app.services.llm.service import LLMService, get_llm_service
from app.services.prompt_builder import (
    KTU_ACADEMIC_SYSTEM_PROMPT,
    INSUFFICIENT_CONTEXT_MESSAGE,
    clean_academic_response,
    format_retrieved_context,
    format_structured_citations,
    is_short_definition_query,
    resolve_retrieval_query,
)
from app.services.bm25 import get_bm25_service
from app.services.retrieval import HybridRetrievalService


async def create_test_user(
    username: str,
    email: str,
    role: str = "student",
    branch: str = "CSE",
    semester: str = "S7",
):
    """Helper to create a user with student profile and generate access token."""
    async with async_session_factory() as session:
        user = User(
            username=username,
            email=email,
            password_hash=hash_password("SecurePassword123!"),
            role=role,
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


# =========================================================================
# 1. LLM Provider Tests
# =========================================================================

@pytest.mark.asyncio
async def test_mock_llm_provider():
    """Verify MockLLMProvider generates academic response and streams tokens."""
    provider = MockLLMProvider()
    messages = [{"role": "user", "content": "Explain A* algorithm"}]
    system_prompt = "You are KTU AI Academic Assistant."
    response = await provider.generate_response(messages, system_prompt)
    assert "A*" in response or "algorithm" in response or "KTU" in response
    assert len(response) > 20

    tokens = []
    async for token in provider.stream_response(messages, system_prompt):
        tokens.append(token)
    assert len(tokens) > 0
    assert "".join(tokens) == response


@pytest.mark.asyncio
async def test_llm_service_provider_selection():
    """Verify LLMService configures provider and handles fallback properly."""
    service = LLMService()
    assert "gemini" in service._providers
    assert "groq" in service._providers
    assert "mock" in service._providers

    # Switch provider
    service.switch_provider("mock")
    assert service.active_provider_name == "mock"

    messages = [{"role": "user", "content": "What is BFS?"}]
    resp, provider_used = await service.generate(messages, system_prompt="Answer academically")
    assert len(resp) > 0
    assert provider_used == "mock"


@pytest.mark.asyncio
async def test_llm_service_fallback_handling():
    """Verify LLMService switches to fallback provider if primary provider fails."""
    class FailingProvider(BaseLLMProvider):
        name = "failing"

        def is_available(self) -> bool:
            return True

        async def generate_response(self, messages, system_prompt, temperature=0.3, max_tokens=2048):
            raise LLMProviderError("Primary provider connection timeout", provider=self.name)

        async def stream_response(self, messages, system_prompt, temperature=0.3, max_tokens=2048):
            raise LLMProviderError("Primary provider stream error", provider=self.name)
            yield ""

    custom_providers = {
        "failing": FailingProvider(),
        "mock": MockLLMProvider(),
    }
    service = LLMService(providers=custom_providers)
    service._active_provider_name = "failing"

    messages = [{"role": "user", "content": "Explain Minimax algorithm"}]
    # Test fallback on generate
    resp, used = await service.generate(messages, system_prompt="System instructions")
    assert used == "mock"
    assert len(resp) > 0

    # Test fallback on stream
    streamed = []
    async for chunk in service.stream(messages, system_prompt="System instructions"):
        streamed.append(chunk)
    assert len(streamed) > 0


# =========================================================================
# 2. Chat API & Session Tests
# =========================================================================

@pytest.mark.asyncio
async def test_create_chat_session_and_send_message(async_client: AsyncClient):
    """Verify POST /api/v1/chat creates a new session and returns academic answer."""
    _, token = await create_test_user("student_chat_1", "chat1@ktu.edu.in")
    headers = {"Authorization": f"Bearer {token}"}

    payload = {
        "message": "Explain the A* search algorithm in artificial intelligence.",
        "stream": False,
    }

    response = await async_client.post("/api/v1/chat", json=payload, headers=headers)
    assert response.status_code == 200

    data = response.json()
    assert "session_id" in data
    assert data["message"] == payload["message"]
    assert len(data["answer"]) > 10
    assert data["role"] == "assistant"
    assert isinstance(data["sources"], list)
    session_id = data["session_id"]

    # Send second message in same session
    follow_up = {
        "session_id": session_id,
        "message": "What is the admissibility condition of heuristic h(n)?",
        "stream": False,
    }
    follow_up_resp = await async_client.post("/api/v1/chat", json=follow_up, headers=headers)
    assert follow_up_resp.status_code == 200
    f_data = follow_up_resp.json()
    assert f_data["session_id"] == session_id
    assert len(f_data["answer"]) > 10


@pytest.mark.asyncio
async def test_get_chat_sessions_and_detail(async_client: AsyncClient):
    """Verify GET /api/v1/chat/sessions and GET /api/v1/chat/{session_id}."""
    _, token = await create_test_user("student_history", "history@ktu.edu.in")
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Initially sessions list is empty
    list_resp = await async_client.get("/api/v1/chat/sessions", headers=headers)
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 0

    # 2. Create a session via chat
    chat_resp = await async_client.post(
        "/api/v1/chat",
        json={"message": "What is Dijkstra algorithm?"},
        headers=headers,
    )
    assert chat_resp.status_code == 200
    session_id = chat_resp.json()["session_id"]

    # 3. Retrieve sessions list
    list_resp2 = await async_client.get("/api/v1/chat/sessions", headers=headers)
    assert list_resp2.status_code == 200
    assert list_resp2.json()["total"] == 1
    session_item = list_resp2.json()["sessions"][0]
    assert session_item["id"] == session_id
    assert "Dijkstra" in session_item["title"]

    # 4. Retrieve session detail with messages
    detail_resp = await async_client.get(f"/api/v1/chat/{session_id}", headers=headers)
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["id"] == session_id
    assert len(detail["messages"]) == 2  # user + assistant
    assert detail["messages"][0]["role"] == "user"
    assert detail["messages"][1]["role"] == "assistant"


@pytest.mark.asyncio
async def test_delete_chat_session(async_client: AsyncClient):
    """Verify DELETE /api/v1/chat/{session_id} deletes session and its messages."""
    _, token = await create_test_user("student_delete", "delete@ktu.edu.in")
    headers = {"Authorization": f"Bearer {token}"}

    # Create session
    chat_resp = await async_client.post(
        "/api/v1/chat",
        json={"message": "Temporary conversation"},
        headers=headers,
    )
    session_id = chat_resp.json()["session_id"]

    # Delete session
    del_resp = await async_client.delete(f"/api/v1/chat/{session_id}", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted_session_id"] == session_id

    # Confirm session is gone
    get_resp = await async_client.get(f"/api/v1/chat/{session_id}", headers=headers)
    assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_chat_streaming_response(async_client: AsyncClient):
    """Verify POST /api/v1/chat with stream=true returns Server-Sent Events."""
    _, token = await create_test_user("student_streamer", "stream@ktu.edu.in")
    headers = {"Authorization": f"Bearer {token}"}

    payload = {
        "message": "Explain Dynamic Programming with an example.",
        "stream": True,
    }

    response = await async_client.post("/api/v1/chat", json=payload, headers=headers)
    assert response.status_code == 200
    assert "text/event-stream" in response.headers.get("content-type", "")

    # Read SSE events
    body = response.text
    assert "data: " in body
    assert '"token":' in body
    assert '"done": true' in body


# =========================================================================
# 3. Security & User Isolation Tests
# =========================================================================

@pytest.mark.asyncio
async def test_chat_unauthorized_rejected(async_client: AsyncClient):
    """Verify unauthorized requests without token are rejected with 401."""
    # Missing token
    resp = await async_client.post("/api/v1/chat", json={"message": "Hello"})
    assert resp.status_code == 401

    resp2 = await async_client.get("/api/v1/chat/sessions")
    assert resp2.status_code == 401

    resp3 = await async_client.get("/api/v1/chat/some-uuid")
    assert resp3.status_code == 401

    resp4 = await async_client.delete("/api/v1/chat/some-uuid")
    assert resp4.status_code == 401


@pytest.mark.asyncio
async def test_chat_user_isolation(async_client: AsyncClient):
    """Verify students cannot view, modify, or delete other students' chat sessions."""
    # User A
    _, token_a = await create_test_user("user_a", "usera@ktu.edu.in")
    headers_a = {"Authorization": f"Bearer {token_a}"}

    # User B
    _, token_b = await create_test_user("user_b", "userb@ktu.edu.in")
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # User A creates a chat session
    chat_resp = await async_client.post(
        "/api/v1/chat",
        json={"message": "Secret notes for User A"},
        headers=headers_a,
    )
    assert chat_resp.status_code == 200
    session_id_a = chat_resp.json()["session_id"]

    # User B attempts to read User A's session
    b_get_resp = await async_client.get(f"/api/v1/chat/{session_id_a}", headers=headers_b)
    assert b_get_resp.status_code == 404

    # User B lists sessions -> does not include User A's session
    b_list_resp = await async_client.get("/api/v1/chat/sessions", headers=headers_b)
    assert b_list_resp.status_code == 200
    b_session_ids = [s["id"] for s in b_list_resp.json()["sessions"]]
    assert session_id_a not in b_session_ids

    # User B attempts to delete User A's session
    b_del_resp = await async_client.delete(f"/api/v1/chat/{session_id_a}", headers=headers_b)
    assert b_del_resp.status_code == 404

    # User A can still access their session
    a_get_resp = await async_client.get(f"/api/v1/chat/{session_id_a}", headers=headers_a)
    assert a_get_resp.status_code == 200


# =========================================================================
# 4. Retrieval Grounding Verification
# =========================================================================

@pytest.mark.asyncio
async def test_chat_uses_retrieval_service(async_client: AsyncClient):
    """Verify chat pipeline calls hybrid retrieval service with student context."""
    user, token = await create_test_user("grounding_student", "ground@ktu.edu.in", branch="CSE", semester="S7")
    headers = {"Authorization": f"Bearer {token}"}

    mock_result = {
        "content": "A* search combines path cost g(n) with heuristic estimate h(n) to achieve optimality.",
        "metadata": {
            "branch": "CSE",
            "semester": "S7",
            "subject_code": "CST401",
            "subject": "Artificial Intelligence",
            "module": "Module 1",
            "topic": "Heuristic Search",
            "document_type": "notes",
            "page_number": 12,
        },
        "score": 0.95,
    }

    with patch("app.services.chat.HybridRetrievalService.search", new_callable=AsyncMock) as mock_search:
        mock_search.return_value = [mock_result]

        chat_resp = await async_client.post(
            "/api/v1/chat",
            json={"message": "How does A* calculate f(n)?"},
            headers=headers,
        )

        assert chat_resp.status_code == 200
        data = chat_resp.json()

        # Check that search was called with student profile branch & semester
        assert mock_search.called
        call_kwargs = mock_search.call_args.kwargs
        assert call_kwargs.get("branch") == "CSE"
        assert call_kwargs.get("semester") == "S7"

        # Check that retrieved source is in response
        assert len(data["sources"]) == 1
        assert data["sources"][0]["title"] == "CST401"
        assert data["sources"][0]["module"] == "Module 1"
        assert data["sources"][0]["page"] == 12


# =========================================================================
# 5. Phase 5.1 Prompt Optimization & Formatting Tests
# =========================================================================

def test_prompt_context_leakage_prevention():
    """Verify that internal prompt delimiters and meta-phrases are stripped from output."""
    # Test leak cleaning
    dirty_output = (
        "--- RELEVANT KTU ACADEMIC CONTEXT ---\n"
        "[Source 1: CST401 | 12]\n"
        "Student Question: What is A*?\n"
        "Based on the provided context, the A* algorithm is a heuristic search.\n"
        "[Source 1: CST401 - Artificial Intelligence | 12]"
    )
    cleaned = clean_academic_response(dirty_output)
    assert "--- RELEVANT KTU ACADEMIC CONTEXT ---" not in cleaned
    assert "Student Question:" not in cleaned
    assert "Based on the provided context" not in cleaned
    assert "[Source 1:" not in cleaned
    assert "A* algorithm is a heuristic search" in cleaned

    # Test clean context formatting
    sample_chunks = [
        {
            "content": "A* search combines g(n) and h(n).",
            "metadata": {
                "subject_code": "CST401",
                "subject": "Artificial Intelligence",
                "module": "Module 1",
                "page_number": 12,
            },
        }
    ]
    xml_context = format_retrieved_context(sample_chunks)
    assert "<academic_context>" in xml_context
    assert '<document id="1" subject_code="CST401"' in xml_context
    assert "--- RELEVANT KTU ACADEMIC CONTEXT ---" not in xml_context


def test_grounded_answer_structure():
    """Verify PADAM system prompt identity and grounded exam response format."""
    # System prompt requirements
    assert "You are PADAM, a KTU academic learning assistant." in KTU_ACADEMIC_SYSTEM_PROMPT
    assert "GROUNDING & INTEGRITY RULES:" in KTU_ACADEMIC_SYSTEM_PROMPT
    assert "ANSWER STYLE (KTU EXAM ORIENTED):" in KTU_ACADEMIC_SYSTEM_PROMPT
    assert "Sources:" in KTU_ACADEMIC_SYSTEM_PROMPT

    # Verify MockLLMProvider starts directly with technical content and no meta-phrases
    provider = MockLLMProvider()
    resp = provider._generate_academic_answer(
        [{"role": "user", "content": "Explain A* algorithm"}],
        KTU_ACADEMIC_SYSTEM_PROMPT,
    )
    assert resp.startswith("### A* Search Algorithm")
    assert "Based on the provided context" not in resp
    assert "Based on the provided KTU academic syllabus" not in resp
    assert "$$f(n) = g(n) + h(n)$$" in resp


def test_missing_context_handling():
    """Verify assistant handles ungrounded topics by clearly stating missing context."""
    provider = MockLLMProvider()
    resp = provider._generate_academic_answer(
        [{"role": "user", "content": "Explain quantum teleportation in KTU syllabus"}],
        KTU_ACADEMIC_SYSTEM_PROMPT,
    )
    assert resp == INSUFFICIENT_CONTEXT_MESSAGE


def test_short_and_long_question_response():
    """Verify adaptive response length for short definitions vs detailed questions."""
    # Test query classification
    assert is_short_definition_query("What is AI?") is True
    assert is_short_definition_query("Define BFS.") is True
    assert is_short_definition_query("Explain database normalization in detail") is False

    provider = MockLLMProvider()

    # Short question response
    short_resp = provider._generate_academic_answer(
        [{"role": "user", "content": "What is AI?"}],
        KTU_ACADEMIC_SYSTEM_PROMPT,
    )
    assert "Artificial Intelligence (AI)" in short_resp
    assert len(short_resp.split()) < 90  # Concise definition

    # Long question response
    long_resp = provider._generate_academic_answer(
        [{"role": "user", "content": "Explain database normalization in detail"}],
        KTU_ACADEMIC_SYSTEM_PROMPT,
    )
    assert "Database Normalization" in long_resp
    assert "1NF" in long_resp and "2NF" in long_resp and "3NF" in long_resp
    assert len(long_resp.split()) > 80  # Comprehensive exam response


def test_citation_formatting():
    """Verify structured KTU citation formatting at the end of responses."""
    chunks = [
        {
            "metadata": {
                "subject_code": "MCN401",
                "subject": "Industrial Safety Engineering",
                "module": "Module 1",
                "page_number": 1,
            }
        }
    ]
    citations = format_structured_citations(chunks)
    assert "Sources:" in citations
    assert "📘 MCN401 Industrial Safety Engineering" in citations
    assert "Module:\nModule 1" in citations
    assert "Page:\n1" in citations
    assert "[Source 1:" not in citations


@pytest.mark.asyncio
async def test_multi_turn_followup_understanding(async_client: AsyncClient):
    """Verify assistant maintains conversational memory across dialogue turns."""
    _, token = await create_test_user("multiturn_student", "multiturn@ktu.edu.in")
    headers = {"Authorization": f"Bearer {token}"}

    # Seed academic context into BM25 for grounded multi-turn testing
    bm25 = get_bm25_service()
    bm25.add_chunks([
        {
            "id": "test_norm_chunk",
            "content": "Database Normalization is the process of organizing data in a database. It includes 1NF, 2NF, 3NF to eliminate anomalies.",
            "metadata": {
                "branch": "CSE",
                "semester": "S7",
                "subject_code": "CST402",
                "subject": "Database Management Systems",
                "module": "Module 2",
                "page_number": 45,
            },
        }
    ])

    # Turn 1: Explain normalization
    turn1_resp = await async_client.post(
        "/api/v1/chat",
        json={"message": "Explain normalization"},
        headers=headers,
    )
    assert turn1_resp.status_code == 200
    turn1_data = turn1_resp.json()
    session_id = turn1_data["session_id"]
    assert "Normalization" in turn1_data["answer"]

    # Turn 2: Follow-up "Give example" without repeating "normalization"
    turn2_resp = await async_client.post(
        "/api/v1/chat",
        json={"session_id": session_id, "message": "Give example"},
        headers=headers,
    )
    assert turn2_resp.status_code == 200
    turn2_data = turn2_resp.json()
    assert turn2_data["session_id"] == session_id
    # Answer should provide example of normalization (3NF)
    assert "normalization" in turn2_data["answer"].lower()
    assert "example" in turn2_data["answer"].lower()
    assert "3NF" in turn2_data["answer"]


def test_subject_agnostic_query_resolution_and_followup():
    """Verify that resolve_retrieval_query preserves standalone cross-subject queries
    without contamination from previous conversational turns, while still properly
    resolving genuine elliptical/anaphoric follow-up questions."""
    history = [
        {"role": "user", "content": "Vacuum World Problem"},
        {"role": "assistant", "content": "The Vacuum World problem is a classic AI problem in CST401..."},
    ]

    # Standalone queries across different S7 CSE subjects must NOT be contaminated:
    assert resolve_retrieval_query("what is industrial safety", history) == "what is industrial safety"
    assert resolve_retrieval_query("HAZARDS IN MACHINES", history) == "HAZARDS IN MACHINES"
    assert resolve_retrieval_query("environmental impact assessment", history) == "environmental impact assessment"
    assert resolve_retrieval_query("web sockets", history) == "web sockets"
    assert resolve_retrieval_query("intelligent agents", history) == "intelligent agents"
    assert resolve_retrieval_query("Explain industrial safety", history) == "Explain industrial safety"

    # Genuine follow-up queries without standalone academic topic MUST anchor to antecedent:
    assert resolve_retrieval_query("Give an example", history) == "Vacuum World Problem Give an example"
    assert resolve_retrieval_query("What are its advantages?", history) == "Vacuum World Problem What are its advantages?"
    assert resolve_retrieval_query("How does it work?", history) == "Vacuum World Problem How does it work?"
    assert resolve_retrieval_query("What is its time complexity?", history) == "Vacuum World Problem What is its time complexity?"


