import uuid
import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, patch

from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.learning_activity import LearningActivity
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.chat import get_chat_service
from app.services.learning_activity import (
    LearningActivityService,
    get_learning_activity_service,
)
from app.services.llm.mock import MockLLMProvider
from app.services.llm.service import LLMService


async def create_student(
    username: str,
    email: str,
    branch: str = "CSE",
    semester: str = "S7",
) -> tuple[User, str]:
    """Helper creating an active student and returning (user, token)."""
    async with async_session_factory() as session:
        user = User(
            username=username,
            email=email,
            password_hash=hash_password("SecurePassword123!"),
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


async def create_subject(
    code: str,
    name: str,
    branch: str = "CSE",
    semester: str = "S7",
) -> Subject:
    """Helper creating a KTU subject in the database."""
    async with async_session_factory() as session:
        subject = Subject(
            code=code,
            name=name,
            branch=branch,
            semester=semester,
            description=f"Course syllabus for {name}",
        )
        session.add(subject)
        await session.commit()
        await session.refresh(subject)
        return subject


# =========================================================================
# TEST A: Activity Creation
# =========================================================================

@pytest.mark.asyncio
async def test_learning_activity_creation_service():
    """Verify LearningActivityService creates and persists an activity correctly."""
    user, _ = await create_student("act_user_a", "act_a@ktu.edu.in")
    subject = await create_subject("MCN401", "Industrial Safety Engineering")

    service = get_learning_activity_service()
    activity = await service.record_activity(
        user_id=user.id,
        activity_type="CHAT",
        subject_id=subject.id,
        topic="Four's of Safety",
        module="Module 1",
        source="ASSISTANT",
        query="Explain Four's of Safety",
        metadata_json={"grounded": True, "top_score": 0.92},
    )

    assert activity.id is not None
    assert activity.user_id == user.id
    assert activity.subject_id == subject.id
    assert activity.topic == "Four's of Safety"
    assert activity.module == "Module 1"
    assert activity.activity_type == "CHAT"
    assert activity.query == "Explain Four's of Safety"
    assert activity.metadata_json["grounded"] is True


# =========================================================================
# TEST B & H: Activity Retrieval and Pagination
# =========================================================================

@pytest.mark.asyncio
async def test_get_learning_activities_paginated(async_client: AsyncClient):
    """Verify GET /api/v1/learning/activity returns paginated results."""
    user, token = await create_student("act_user_b", "act_b@ktu.edu.in")
    service = get_learning_activity_service()

    # Create 5 activities
    for i in range(5):
        await service.record_activity(
            user_id=user.id,
            activity_type="CHAT",
            topic=f"Topic {i}",
            query=f"Question {i}",
        )

    # Page 1: limit 2, offset 0
    res = await async_client.get(
        "/api/v1/learning/activity?limit=2&offset=0",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 5
    assert data["limit"] == 2
    assert data["offset"] == 0
    assert len(data["items"]) == 2

    # Page 2: limit 2, offset 2
    res2 = await async_client.get(
        "/api/v1/learning/activity?limit=2&offset=2",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res2.status_code == 200
    data2 = res2.json()
    assert len(data2["items"]) == 2
    assert data2["items"][0]["topic"] != data["items"][0]["topic"]


# =========================================================================
# TEST C: Recent Activity
# =========================================================================

@pytest.mark.asyncio
async def test_get_recent_learning_activities(async_client: AsyncClient):
    """Verify GET /api/v1/learning/activity/recent returns latest records."""
    user, token = await create_student("act_user_c", "act_c@ktu.edu.in")
    service = get_learning_activity_service()

    for i in range(4):
        await service.record_activity(
            user_id=user.id,
            activity_type="TOPIC_STUDIED",
            topic=f"Recent Topic {i}",
        )

    res = await async_client.get(
        "/api/v1/learning/activity/recent?limit=2",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 2
    assert items[0]["activity_type"] == "TOPIC_STUDIED"


# =========================================================================
# TEST D: Subject Filtering
# =========================================================================

@pytest.mark.asyncio
async def test_get_activities_by_subject(async_client: AsyncClient):
    """Verify filtering activities by subject_id."""
    user, token = await create_student("act_user_d", "act_d@ktu.edu.in")
    s1 = await create_subject("CST401", "Artificial Intelligence")
    s2 = await create_subject("CSL411", "Compiler Lab")

    service = get_learning_activity_service()
    await service.record_activity(user_id=user.id, activity_type="CHAT", subject_id=s1.id, topic="A* Search")
    await service.record_activity(user_id=user.id, activity_type="CHAT", subject_id=s1.id, topic="Heuristics")
    await service.record_activity(user_id=user.id, activity_type="CHAT", subject_id=s2.id, topic="Lexical Analysis")

    res = await async_client.get(
        f"/api/v1/learning/activity/subjects/{s1.id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 2
    for item in data["items"]:
        assert item["subject_id"] == str(s1.id)
        assert item["subject_code"] == "CST401"


# =========================================================================
# TEST E: Topic Filtering
# =========================================================================

@pytest.mark.asyncio
async def test_get_activities_by_topic(async_client: AsyncClient):
    """Verify filtering activities by topic string."""
    user, token = await create_student("act_user_e", "act_e@ktu.edu.in")
    service = get_learning_activity_service()

    await service.record_activity(user_id=user.id, activity_type="CHAT", topic="Neural Networks")
    await service.record_activity(user_id=user.id, activity_type="TOPIC_STUDIED", topic="Neural Networks")
    await service.record_activity(user_id=user.id, activity_type="CHAT", topic="Genetic Algorithms")

    res = await async_client.get(
        "/api/v1/learning/activity/topics/Neural Networks",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 2
    for item in data["items"]:
        assert item["topic"] == "Neural Networks"


# =========================================================================
# TEST F: Summary Generation
# =========================================================================

@pytest.mark.asyncio
async def test_get_learning_summary(async_client: AsyncClient):
    """Verify aggregated learning summary calculation."""
    user, token = await create_student("act_user_f", "act_f@ktu.edu.in")
    s1 = await create_subject("MCN401_SUM", "Safety Engineering")
    s2 = await create_subject("CST401_SUM", "AI Systems")

    service = get_learning_activity_service()
    await service.record_activity(user_id=user.id, activity_type="CHAT", subject_id=s1.id, topic="Accident Prevention")
    await service.record_activity(user_id=user.id, activity_type="CHAT", subject_id=s1.id, topic="Safety Audits")
    await service.record_activity(user_id=user.id, activity_type="CHAT", subject_id=s2.id, topic="Search Algorithms")

    res = await async_client.get(
        "/api/v1/learning/summary",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    summary = res.json()
    assert summary["total_activities"] == 3
    assert summary["subjects_studied"] == 2
    assert summary["topics_studied"] == 3
    assert len(summary["recent_subjects"]) == 2
    assert len(summary["recent_topics"]) == 3
    assert summary["last_activity_at"] is not None
    assert len(summary["activity_by_subject"]) == 2
    # Verify subject breakdown
    codes = [item["subject_code"] for item in summary["activity_by_subject"]]
    assert "MCN401_SUM" in codes
    assert "CST401_SUM" in codes


# =========================================================================
# TEST G: User Isolation
# =========================================================================

@pytest.mark.asyncio
async def test_user_isolation(async_client: AsyncClient):
    """Verify Student A and Student B cannot view or access each other's learning data."""
    user_a, token_a = await create_student("student_iso_a", "iso_a@ktu.edu.in")
    user_b, token_b = await create_student("student_iso_b", "iso_b@ktu.edu.in")

    service = get_learning_activity_service()
    await service.record_activity(user_id=user_a.id, activity_type="CHAT", topic="Student A Confidential Topic")
    await service.record_activity(user_id=user_b.id, activity_type="CHAT", topic="Student B Confidential Topic")

    # Student B views activities
    res_b = await async_client.get(
        "/api/v1/learning/activity",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res_b.status_code == 200
    data_b = res_b.json()
    assert data_b["total"] == 1
    assert data_b["items"][0]["topic"] == "Student B Confidential Topic"

    # Student B queries topic of Student A
    res_b_topic = await async_client.get(
        "/api/v1/learning/activity/topics/Student A Confidential Topic",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res_b_topic.status_code == 200
    assert res_b_topic.json()["total"] == 0

    # Student B summary shows only 1 activity
    res_b_sum = await async_client.get(
        "/api/v1/learning/summary",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res_b_sum.status_code == 200
    assert res_b_sum.json()["total_activities"] == 1


# =========================================================================
# TEST I: Chat → Learning Activity Integration (Successful Grounded Question)
# =========================================================================

@pytest.mark.asyncio
async def test_chat_learning_activity_integration_success(async_client: AsyncClient):
    """Verify asking an academic question records a LearningActivity with metadata."""
    user, token = await create_student("chat_act_user", "chat_act@ktu.edu.in")
    subject = await create_subject("MCN401_CHAT", "Industrial Safety Engineering")

    mock_llm = LLMService(providers={"mock": MockLLMProvider()})
    mock_llm._active_provider_name = "mock"
    chat_svc = get_chat_service()

    # Mock retrieval returning validated chunk
    mock_retrieved = [
        {
            "content": "Four's of safety: Engineering, Education, Enlistment, Encouragement.",
            "metadata": {
                "subject_code": "MCN401_CHAT",
                "subject": "MCN401_CHAT Industrial Safety Engineering",
                "module": "Module 1",
                "topic": "Four's of Safety",
                "branch": "CSE",
                "semester": "S7",
            },
            "score": 0.95,
        }
    ]

    with patch.object(chat_svc.retrieval, "search", new_callable=AsyncMock) as mock_search, \
         patch.object(chat_svc, "llm", mock_llm):
        mock_search.return_value = mock_retrieved

        res = await async_client.post(
            "/api/v1/chat",
            json={"message": "Explain Four's of Safety"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        answer = res.json()["answer"]
        assert "Engineering" in answer

    # Verify LearningActivity was recorded in database
    service = get_learning_activity_service()
    activities = await service.get_recent_activity(user_id=user.id, limit=5)
    assert len(activities) >= 1
    recent = activities[0]
    assert recent.activity_type == "CHAT"
    assert recent.subject_id == subject.id
    assert recent.module == "Module 1"
    assert recent.topic == "Four's of Safety"
    assert recent.metadata_json.get("grounded") is True


# =========================================================================
# TEST J: Low Relevance / Insufficient RAG Retrieval Handling
# =========================================================================

@pytest.mark.asyncio
async def test_chat_learning_activity_insufficient_retrieval(async_client: AsyncClient):
    """Verify rejected retrieval records an ungrounded interaction without corrupting study progress."""
    user, token = await create_student("rej_act_user", "rej_act@ktu.edu.in")
    chat_svc = get_chat_service()

    # Mock empty retrieval -> triggers Phase 5.2 validation rejection
    with patch.object(chat_svc.retrieval, "search", new_callable=AsyncMock) as mock_search:
        mock_search.return_value = []

        res = await async_client.post(
            "/api/v1/chat",
            json={"message": "Explain blockchain architecture"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        assert "could not find sufficient information" in res.json()["answer"].lower()

    # Verify the recorded activity has NO subject or topic inferred
    service = get_learning_activity_service()
    activities = await service.get_recent_activity(user_id=user.id, limit=5)
    assert len(activities) >= 1
    rec = activities[0]
    assert rec.subject_id is None
    assert rec.topic is None
    assert rec.metadata_json.get("retrieval_sufficient") is False

    # Verify summary reports 0 subjects and 0 topics studied
    summary = await service.get_activity_summary(user_id=user.id)
    assert summary.total_activities == 1
    assert summary.subjects_studied == 0
    assert summary.topics_studied == 0


# =========================================================================
# TEST K: Authentication Requirement
# =========================================================================

@pytest.mark.asyncio
async def test_learning_endpoints_require_auth(async_client: AsyncClient):
    """Verify unauthenticated requests to learning endpoints are rejected with 401."""
    res1 = await async_client.get("/api/v1/learning/activity")
    assert res1.status_code == 401

    res2 = await async_client.get("/api/v1/learning/activity/recent")
    assert res2.status_code == 401

    res3 = await async_client.get("/api/v1/learning/summary")
    assert res3.status_code == 401


# =========================================================================
# TEST L: Streaming Chat Integration
# =========================================================================

@pytest.mark.asyncio
async def test_stream_chat_learning_activity_integration(async_client: AsyncClient):
    """Verify streaming chat (SSE) records a learning activity upon completion."""
    user, token = await create_student("stream_act_user", "stream_act@ktu.edu.in")
    subject = await create_subject("MCN401_STREAM", "Industrial Safety Engineering")

    mock_llm = LLMService(providers={"mock": MockLLMProvider()})
    mock_llm._active_provider_name = "mock"
    chat_svc = get_chat_service()

    mock_retrieved = [
        {
            "content": "Four's of safety: Engineering, Education, Enlistment, Encouragement.",
            "metadata": {
                "subject_code": "MCN401_STREAM",
                "subject": "MCN401_STREAM Industrial Safety Engineering",
                "module": "Module 1",
                "topic": "Four's of Safety",
                "branch": "CSE",
                "semester": "S7",
            },
            "score": 0.95,
        }
    ]

    with patch.object(chat_svc.retrieval, "search", new_callable=AsyncMock) as mock_search, \
         patch.object(chat_svc, "llm", mock_llm):
        mock_search.return_value = mock_retrieved

        res = await async_client.post(
            "/api/v1/chat?stream=true",
            json={"message": "Explain Four's of Safety", "stream": True},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        stream_text = res.text
        assert "Engineering" in stream_text

    # Verify LearningActivity was recorded in database
    service = get_learning_activity_service()
    activities = await service.get_recent_activity(user_id=user.id, limit=5)
    assert len(activities) >= 1
    recent = activities[0]
    assert recent.activity_type == "CHAT"
    assert recent.subject_id == subject.id
    assert recent.module == "Module 1"
    assert recent.topic == "Four's of Safety"
