import uuid
from datetime import datetime, timedelta, timezone
import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, patch

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.daily_task import DailyTask
from app.db.models.document_chunk import DocumentChunk
from app.db.models.learning_activity import LearningActivity
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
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


async def create_subject_with_document(
    code: str,
    name: str,
    branch: str = "CSE",
    semester: str = "S7",
    topic: str = "Introduction",
    module: str = "Module 1",
) -> tuple[Subject, AcademicDocument]:
    """Helper creating a subject, academic document, and indexed chunk."""
    async with async_session_factory() as session:
        subj = Subject(
            code=code,
            name=name,
            branch=branch,
            semester=semester,
            description=f"Course syllabus for {name}",
        )
        session.add(subj)
        await session.flush()

        doc = AcademicDocument(
            subject_id=subj.id,
            title=f"{code} Notes",
            document_type="notes",
            file_name="notes.pdf",
            storage_path="notes/notes.pdf",
            file_url="http://storage/notes.pdf",
        )
        session.add(doc)
        await session.flush()

        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content=f"KTU curriculum notes for {code} {name}. Topic: {topic}. Module: {module}.",
            metadata_json={
                "subject_code": code,
                "module": module,
                "topic": topic,
                "branch": branch,
                "semester": semester,
            },
        )
        session.add(chunk)
        await session.commit()
        await session.refresh(subj)
        await session.refresh(doc)
        return subj, doc


# =========================================================================
# TEST 1: Brand-new student gets first-time recommendation
# =========================================================================
@pytest.mark.asyncio
async def test_brand_new_student_first_time_recommendation(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_new_{uid}", f"new_{uid}@ktu.edu.in")
    subj, doc = await create_subject_with_document(
        f"MCN_{uid[:4]}", "Industrial Safety Engineering", topic="Safety Introduction"
    )

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/next", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["has_recommendation"] is True
    assert data["recommendation_type"] in ["START_NEW_SUBJECT", "PRACTICE_TOPIC", "REINFORCE_RECENT_TOPIC"]
    assert data["subject_code"] == subj.code
    assert data["topic"] == "Safety Introduction"
    assert "not studied" in data["reason"].lower() or "explore" in data["reason"].lower() or "recommended" in data["reason"].lower()


# =========================================================================
# TEST 2: Student with weak topic receives weak-topic recommendation
# =========================================================================
@pytest.mark.asyncio
async def test_student_with_weak_topic_receives_weak_topic_recommendation(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_wt_{uid}", f"wt_{uid}@ktu.edu.in")
    subj, doc = await create_subject_with_document(
        f"MCN_{uid[:4]}", "Industrial Safety", topic="Four's of Safety"
    )

    # Insert a low-scoring quiz attempt (< 70%)
    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            module="Module 1",
            topic="Four's of Safety",
            title="Four's of Safety Check",
            description="Knowledge check on safety principles",
            question_count=2,
            status="COMPLETED",
        )
        session.add(quiz)
        await session.flush()

        att = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=0,
            total_questions=2,
            correct_answers=0,
            percentage=0.0,
            completed_at=datetime.now(timezone.utc),
            metadata_json={"weak_topics": ["Four's of Safety"]},
        )
        session.add(att)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/next", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["has_recommendation"] is True
    assert data["recommendation_type"] == "REVIEW_WEAK_TOPIC"
    assert data["priority"] == "HIGH"
    assert data["topic"] == "Four's of Safety"
    assert data["subject_code"] == subj.code
    assert data["suggested_activity"] == "QUIZ"
    assert data["source"] == "QUIZ_PERFORMANCE"


# =========================================================================
# TEST 3: Weak topic has higher priority than recent topic
# =========================================================================
@pytest.mark.asyncio
async def test_weak_topic_higher_priority_than_recent_topic(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_wpri_{uid}", f"wpri_{uid}@ktu.edu.in")
    subj1, _ = await create_subject_with_document(f"SUB1_{uid[:4]}", "Course One", topic="Weak Subject Topic")
    subj2, _ = await create_subject_with_document(f"SUB2_{uid[:4]}", "Course Two", topic="Recent Studied Topic")

    now = datetime.now(timezone.utc)
    async with async_session_factory() as session:
        # Grounded learning activity on subj2 just now
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj2.id,
            topic="Recent Studied Topic",
            module="Module 2",
            activity_type="CHAT_QUERY",
            source="ASSISTANT",
            created_at=now,
            metadata_json={"grounded": True, "retrieval_sufficient": True},
        )
        session.add(act)

        # Weak quiz attempt on subj1
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj1.id,
            module="Module 1",
            topic="Weak Subject Topic",
            title="Course One Check",
            description="Knowledge check on course one",
            question_count=2,
            status="COMPLETED",
        )
        session.add(quiz)
        await session.flush()

        att = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=1,
            total_questions=4,
            correct_answers=1,
            percentage=25.0,
            completed_at=now - timedelta(hours=2),
            metadata_json={"weak_topics": ["Weak Subject Topic"]},
        )
        session.add(att)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/next", headers=headers)
    assert res.status_code == 200
    data = res.json()

    # Priority 1 (Weak topic) must take precedence over Priority 2 (Recent activity)
    assert data["recommendation_type"] == "REVIEW_WEAK_TOPIC"
    assert data["priority"] == "HIGH"
    assert data["topic"] == "Weak Subject Topic"
    assert data["subject_code"] == subj1.code


# =========================================================================
# TEST 4: Recent grounded topic is recommended when no weak topic exists
# =========================================================================
@pytest.mark.asyncio
async def test_recent_grounded_topic_recommended_when_no_weak_topic(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_rec_{uid}", f"rec_{uid}@ktu.edu.in")
    subj, _ = await create_subject_with_document(f"MCN_{uid[:4]}", "Industrial Safety", topic="Safety Introduction")

    now = datetime.now(timezone.utc)
    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Safety Introduction",
            module="Module 1",
            activity_type="CHAT_QUERY",
            source="ASSISTANT",
            created_at=now - timedelta(hours=5),
            metadata_json={"grounded": True, "retrieval_sufficient": True},
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/next", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["has_recommendation"] is True
    assert data["recommendation_type"] == "REINFORCE_RECENT_TOPIC"
    assert data["priority"] == "MEDIUM"
    assert data["topic"] == "Safety Introduction"
    assert data["subject_code"] == subj.code
    assert data["source"] == "RECENT_LEARNING"


# =========================================================================
# TEST 5: Old topic can be recommended for review
# =========================================================================
@pytest.mark.asyncio
async def test_old_topic_recommended_for_review(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_old_{uid}", f"old_{uid}@ktu.edu.in")
    subj, _ = await create_subject_with_document(f"CST_{uid[:4]}", "Computer Networks", topic="OSI Model")

    # Activity recorded 5 days ago (> ADAPTIVE_RECENT_DAYS of 3)
    old_time = datetime.now(timezone.utc) - timedelta(days=5)
    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="OSI Model",
            module="Module 1",
            activity_type="CHAT_QUERY",
            source="ASSISTANT",
            created_at=old_time,
            metadata_json={"grounded": True, "retrieval_sufficient": True},
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/next", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["has_recommendation"] is True
    # Can be REVIEW_OLD_TOPIC or START_NEW_SUBJECT
    assert data["recommendation_type"] in ["REVIEW_OLD_TOPIC", "START_NEW_SUBJECT"]
    assert data["topic"] in ["OSI Model", "Course Introduction"]


# =========================================================================
# TEST 6: Inactive subject can be recommended
# =========================================================================
@pytest.mark.asyncio
async def test_inactive_subject_can_be_recommended(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_inact_{uid}", f"inact_{uid}@ktu.edu.in")
    # Active subject
    subj1, _ = await create_subject_with_document(f"ACT_{uid[:4]}", "Active Course", topic="Topic A")
    # Inactive subject
    subj2, _ = await create_subject_with_document(f"INACT_{uid[:4]}", "Inactive Course", topic="Topic B")

    now = datetime.now(timezone.utc)
    async with async_session_factory() as session:
        # Add old activity on subj1 so recent acts is empty
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj1.id,
            topic="Topic A",
            module="Module 1",
            activity_type="CHAT_QUERY",
            source="ASSISTANT",
            created_at=now - timedelta(days=20),
            metadata_json={"grounded": True, "retrieval_sufficient": True},
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/recommendations?limit=3", headers=headers)
    assert res.status_code == 200
    data = res.json()

    # Should contain START_NEW_SUBJECT for subj2
    subj_codes = [r["subject_code"] for r in data["items"]]
    assert subj2.code in subj_codes
    new_subj_recs = [r for r in data["items"] if r["recommendation_type"] == "START_NEW_SUBJECT"]
    assert len(new_subj_recs) > 0
    # Must not claim weakness
    assert "weak" not in new_subj_recs[0]["reason"].lower()


# =========================================================================
# TEST 7: Low activity alone does NOT create weakness
# =========================================================================
@pytest.mark.asyncio
async def test_low_activity_alone_does_not_create_weakness(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_low_{uid}", f"low_{uid}@ktu.edu.in")
    subj, _ = await create_subject_with_document(f"CST_{uid[:4]}", "Operating Systems", topic="Process Synchronization")

    # Only 1 activity, no quizzes taken
    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Process Synchronization",
            module="Module 2",
            activity_type="CHAT_QUERY",
            source="ASSISTANT",
            created_at=datetime.now(timezone.utc),
            metadata_json={"grounded": True, "retrieval_sufficient": True},
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/next", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["has_recommendation"] is True
    # Must NOT be REVIEW_WEAK_TOPIC because no failing quiz was taken
    assert data["recommendation_type"] != "REVIEW_WEAK_TOPIC"
    assert data["priority"] != "HIGH"


# =========================================================================
# TEST 8: Ungrounded blockchain query does NOT create blockchain recommendation
# =========================================================================
@pytest.mark.asyncio
async def test_ungrounded_blockchain_query_does_not_create_blockchain_recommendation(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_blk_{uid}", f"blk_{uid}@ktu.edu.in")
    subj, _ = await create_subject_with_document(f"MCN_{uid[:4]}", "Industrial Safety", topic="Workplace Hazards")

    # Simulate an ungrounded activity where grounded is False
    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Blockchain Architecture",
            module="Module 1",
            activity_type="CHAT_QUERY",
            source="ASSISTANT",
            query="Explain blockchain architecture",
            created_at=datetime.now(timezone.utc),
            metadata_json={"grounded": False, "retrieval_sufficient": False},
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/next", headers=headers)
    assert res.status_code == 200
    data = res.json()

    # Blockchain MUST NOT be recommended
    assert "blockchain" not in (data.get("topic") or "").lower()
    assert "blockchain" not in (data.get("reason") or "").lower()


# =========================================================================
# TEST 9: Recommendation uses actual KTU subject/topic
# =========================================================================
@pytest.mark.asyncio
async def test_recommendation_uses_actual_ktu_subject_topic(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_real_{uid}", f"real_{uid}@ktu.edu.in")
    subj, _ = await create_subject_with_document(
        f"MCN_{uid[:4]}", "Industrial Safety Engineering", topic="Safety Management Systems"
    )

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/next", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["has_recommendation"] is True
    assert data["subject_code"] == subj.code
    assert data["topic"] == "Safety Management Systems"


# =========================================================================
# TEST 10: Student A cannot see Student B's recommendations
# =========================================================================
@pytest.mark.asyncio
async def test_student_isolation(async_client: AsyncClient):
    uidA = uuid.uuid4().hex[:8]
    uidB = uuid.uuid4().hex[:8]
    userA, tokenA = await create_student(f"ad_isoA_{uidA}", f"isoA_{uidA}@ktu.edu.in")
    userB, tokenB = await create_student(f"ad_isoB_{uidB}", f"isoB_{uidB}@ktu.edu.in")

    subjA, _ = await create_subject_with_document(f"SUB_A_{uidA[:4]}", "Student A Subject", topic="Private A Topic")
    subjB, _ = await create_subject_with_document(f"SUB_B_{uidB[:4]}", "Student B Subject", topic="Private B Topic")

    # Give Student A a weak topic on subjA
    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=userA.id,
            subject_id=subjA.id,
            module="Module 1",
            topic="Private A Topic",
            title="Quiz A",
            description="Knowledge check for Student A",
            question_count=2,
            status="COMPLETED",
        )
        session.add(quiz)
        await session.flush()
        att = QuizAttempt(
            quiz_id=quiz.id,
            user_id=userA.id,
            score=0,
            total_questions=2,
            correct_answers=0,
            percentage=0.0,
            completed_at=datetime.now(timezone.utc),
            metadata_json={"weak_topics": ["Private A Topic"]},
        )
        session.add(att)

        # Give Student B their own activity on subjB
        actB = LearningActivity(
            user_id=userB.id,
            subject_id=subjB.id,
            topic="Private B Topic",
            module="Module 1",
            activity_type="CHAT_QUERY",
            source="ASSISTANT",
            created_at=datetime.now(timezone.utc),
            metadata_json={"grounded": True, "retrieval_sufficient": True},
        )
        session.add(actB)
        await session.commit()

    # Student B queries adaptive next
    headersB = {"Authorization": f"Bearer {tokenB}"}
    resB = await async_client.get("/api/v1/adaptive/next", headers=headersB)
    assert resB.status_code == 200
    dataB = resB.json()

    # Student B MUST NOT see Student A's weak topic or Student A's subject
    assert dataB.get("topic") == "Private B Topic"
    assert dataB.get("subject_code") == subjB.code
    assert dataB.get("recommendation_type") != "REVIEW_WEAK_TOPIC"
    assert dataB.get("priority") != "HIGH"


# =========================================================================
# TEST 11: Unauthenticated requests return 401
# =========================================================================
@pytest.mark.asyncio
async def test_unauthenticated_requests_return_401(async_client: AsyncClient):
    res1 = await async_client.get("/api/v1/adaptive/next")
    assert res1.status_code == 401

    res2 = await async_client.get("/api/v1/adaptive/recommendations")
    assert res2.status_code == 401

    res3 = await async_client.get("/api/v1/adaptive/study-plan")
    assert res3.status_code == 401


# =========================================================================
# TEST 12: Recommendations are deterministic
# =========================================================================
@pytest.mark.asyncio
async def test_recommendations_are_deterministic(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_det_{uid}", f"det_{uid}@ktu.edu.in")
    subj, _ = await create_subject_with_document(f"MCN_{uid[:4]}", "Industrial Safety", topic="Safety Rules")

    headers = {"Authorization": f"Bearer {token}"}
    res1 = await async_client.get("/api/v1/adaptive/recommendations", headers=headers)
    res2 = await async_client.get("/api/v1/adaptive/recommendations", headers=headers)

    assert res1.status_code == 200
    assert res2.status_code == 200
    assert res1.json() == res2.json()


# =========================================================================
# TEST 13: Maximum recommendation count is respected
# =========================================================================
@pytest.mark.asyncio
async def test_maximum_recommendation_count_is_respected(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_cnt_{uid}", f"cnt_{uid}@ktu.edu.in")
    await create_subject_with_document(f"SUB1_{uid[:4]}", "Course 1", topic="Topic 1")
    await create_subject_with_document(f"SUB2_{uid[:4]}", "Course 2", topic="Topic 2")
    await create_subject_with_document(f"SUB3_{uid[:4]}", "Course 3", topic="Topic 3")

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/recommendations?limit=2", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert len(data["items"]) <= 2
    assert data["total"] <= 2


# =========================================================================
# TEST 14: Study plan contains only valid KTU subjects/topics
# =========================================================================
@pytest.mark.asyncio
async def test_study_plan_contains_only_valid_ktu_subjects_topics(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_sp_{uid}", f"sp_{uid}@ktu.edu.in")
    subj, _ = await create_subject_with_document(f"MCN_{uid[:4]}", "Industrial Safety", topic="Accident Prevention")

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/adaptive/study-plan?duration_days=7", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["duration_days"] == 7
    assert len(data["days"]) == 7
    for d in data["days"]:
        assert d["subject_code"] == subj.code
        assert d["topic"] == "Accident Prevention"
        assert d["activity"] in ["QUIZ", "REVIEW", "APPLICATION", "RECALL", "EXPLAIN"]
        assert d["estimated_minutes"] == 15


# =========================================================================
# TEST 15: Existing DailyTask generation still works
# =========================================================================
@pytest.mark.asyncio
async def test_existing_daily_task_generation_still_works(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_dt_{uid}", f"dt_{uid}@ktu.edu.in")
    subj, _ = await create_subject_with_document(f"MCN_{uid[:4]}", "Industrial Safety", topic="Safety Policies")

    mock_llm_response = (
        '{"title": "Review Safety Policies", "task_type": "REVIEW", '
        '"description": "Review key industrial safety policies and regulatory standards.", '
        '"instructions": ["Read syllabus", "Answer questions"], '
        '"estimated_minutes": 15, "priority": "HIGH"}'
    )

    with patch.object(LLMService, "generate", new_callable=AsyncMock) as mock_gen:
        mock_gen.return_value = (mock_llm_response, "mock-provider")

        headers = {"Authorization": f"Bearer {token}"}
        res = await async_client.post("/api/v1/daily-tasks/generate", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["task"] is not None
        assert data["task"]["subject_code"] == subj.code
        assert data["task"]["topic"] == "Safety Policies"


# =========================================================================
# TEST 16: Existing Quiz generation still works
# =========================================================================
@pytest.mark.asyncio
async def test_existing_quiz_generation_still_works(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_qz_{uid}", f"qz_{uid}@ktu.edu.in")
    subj, _ = await create_subject_with_document(f"MCN_{uid[:4]}", "Industrial Safety", topic="Safety Audits")

    mock_quiz_json = (
        '{"title": "Safety Audits Check", "description": "Assess understanding of safety audits.", '
        '"instructions": "Complete the questions below.", '
        '"questions": ['
        '{"question_order": 1, "question_type": "MCQ", "question_text": "What is a safety audit?", '
        '"options": ["A", "B", "C", "D"], "correct_answer": "A", "explanation": "Explanation", '
        '"topic": "Safety Audits", "module": "Module 1"},'
        '{"question_order": 2, "question_type": "TRUE_FALSE", "question_text": "Audits are periodic.", '
        '"options": ["True", "False"], "correct_answer": "True", "explanation": "Explanation", '
        '"topic": "Safety Audits", "module": "Module 1"}'
        ']}'
    )

    with patch.object(LLMService, "generate", new_callable=AsyncMock) as mock_gen:
        mock_gen.return_value = (mock_quiz_json, "mock-provider")

        headers = {"Authorization": f"Bearer {token}"}
        res = await async_client.post("/api/v1/quizzes/generate", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["quiz"] is not None
        assert len(data["quiz"]["questions"]) == 2


# =========================================================================
# TEST 17: Existing Progress tests still pass
# =========================================================================
@pytest.mark.asyncio
async def test_existing_progress_overview_still_works(async_client: AsyncClient):
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"ad_prg_{uid}", f"prg_{uid}@ktu.edu.in")

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/overview", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "subjects_active" in data
    assert "topics_studied" in data
    assert "recommendations" in data
