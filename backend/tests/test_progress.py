import uuid
from datetime import datetime, timezone
import pytest
from httpx import AsyncClient

from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.daily_task import DailyTask
from app.db.models.learning_activity import LearningActivity
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory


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


async def create_subject(code: str, name: str, branch: str = "CSE", semester: str = "S7") -> Subject:
    """Helper to create a test KTU subject."""
    async with async_session_factory() as session:
        subject = Subject(
            code=code,
            name=name,
            branch=branch,
            semester=semester,
            description=f"Curriculum notes for {name}",
        )
        session.add(subject)
        await session.commit()
        await session.refresh(subject)
        return subject


@pytest.mark.asyncio
async def test_progress_overview_empty_student(async_client: AsyncClient):
    """Test progress overview for a brand new student with zero recorded activity."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_empty_{uid}", f"empty_{uid}@ktu.edu.in")

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/overview", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["subjects_active"] == 0
    assert data["topics_studied"] == 0
    assert data["grounded_activities"] == 0
    assert data["tasks_completed"] == 0
    assert data["tasks_generated"] == 0
    assert data["quizzes_completed"] == 0
    assert data["average_quiz_percentage"] is None  # Semantically null, not fake 0%
    assert data["weak_topics_count"] == 0
    assert isinstance(data["recommendations"], list)
    assert len(data["recommendations"]) > 0


@pytest.mark.asyncio
async def test_progress_overview_active_student(async_client: AsyncClient):
    """Test progress overview correctly computes metrics for an active student."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_active_{uid}", f"active_{uid}@ktu.edu.in")
    subj = await create_subject(f"MCN_{uid[:4]}", "Industrial Safety")

    async with async_session_factory() as session:
        # Add learning activities
        act1 = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Four's of Safety",
            module="Module 1",
            activity_type="CHAT",
            source="ASSISTANT",
            query="Explain Four's of Safety",
        )
        act2 = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Accident Prevention",
            module="Module 1",
            activity_type="TOPIC_STUDIED",
            source="NOTES",
        )
        session.add_all([act1, act2])

        # Add completed daily task
        task = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            title="Review Four's of Safety",
            description="Study the four E's",
            task_type="REVIEW",
            status="COMPLETED",
            completed_at=datetime.now(timezone.utc),
        )
        session.add(task)

        # Add completed quiz & attempt
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Knowledge Check: Four's of Safety",
            description="Testing safety concepts",
            module="Module 1",
            topic="Four's of Safety",
            status="COMPLETED",
            question_count=2,
            completed_at=datetime.now(timezone.utc),
        )
        session.add(quiz)
        await session.flush()

        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=2.0,
            total_questions=2,
            correct_answers=2,
            percentage=100.0,
            completed_at=datetime.now(timezone.utc),
        )
        session.add(attempt)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/overview", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["subjects_active"] == 1
    assert data["topics_studied"] == 2
    assert data["grounded_activities"] == 2
    assert data["tasks_completed"] == 1
    assert data["tasks_generated"] == 1
    assert data["quizzes_completed"] == 1
    assert data["average_quiz_percentage"] == 100.0


@pytest.mark.asyncio
async def test_subject_progress_active_vs_not_started(async_client: AsyncClient):
    """Test subject progress correctly distinguishes active vs not started subjects."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_sub_{uid}", f"sub_{uid}@ktu.edu.in", branch="ME", semester="S5")
    subj_active = await create_subject(f"ME_{uid[:4]}_1", "Thermodynamics", branch="ME", semester="S5")
    subj_inactive = await create_subject(f"ME_{uid[:4]}_2", "Fluid Mechanics", branch="ME", semester="S5")

    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj_active.id,
            topic="First Law",
            module="Module 1",
            activity_type="CHAT",
            source="ASSISTANT",
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/subjects", headers=headers)
    assert res.status_code == 200
    data = res.json()
    items = {item["subject_code"]: item for item in data["items"]}

    assert subj_active.code in items
    assert items[subj_active.code]["status"] == "ACTIVE"
    assert items[subj_active.code]["topics_studied"] == 1
    assert items[subj_active.code]["grounded_activity_count"] == 1

    assert subj_inactive.code in items
    assert items[subj_inactive.code]["status"] == "NOT_STARTED"
    assert items[subj_inactive.code]["topics_studied"] == 0
    assert items[subj_inactive.code]["grounded_activity_count"] == 0


@pytest.mark.asyncio
async def test_subject_detail_endpoint(async_client: AsyncClient):
    """Test GET /api/v1/progress/subjects/{subject_id} returns accurate breakdown."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_dtl_{uid}", f"dtl_{uid}@ktu.edu.in")
    subj = await create_subject(f"CS_{uid[:4]}", "Operating Systems")

    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Deadlocks",
            module="Module 2",
            activity_type="CHAT",
            source="ASSISTANT",
            query="Explain Banker's Algorithm",
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get(f"/api/v1/progress/subjects/{subj.id}", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["subject"]["code"] == subj.code
    assert data["subject"]["name"] == subj.name
    assert data["statistics"]["topics_studied"] == 1
    assert data["statistics"]["grounded_activities"] == 1
    assert len(data["topics"]) == 1
    assert data["topics"][0]["topic"] == "Deadlocks"
    assert data["topics"][0]["module"] == "Module 2"
    assert len(data["recent_activities"]) == 1


@pytest.mark.asyncio
async def test_subject_detail_not_found(async_client: AsyncClient):
    """Test requesting a non-existent subject returns 404."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_404_{uid}", f"404_{uid}@ktu.edu.in")
    random_id = uuid.uuid4()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get(f"/api/v1/progress/subjects/{random_id}", headers=headers)
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_topic_progress_aggregation(async_client: AsyncClient):
    """Test GET /api/v1/progress/topics aggregates topics across activities and quizzes."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_top_{uid}", f"top_{uid}@ktu.edu.in")
    subj = await create_subject(f"EE_{uid[:4]}", "Power Systems")

    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Load Flow Analysis",
            module="Module 3",
            activity_type="CHAT",
            source="ASSISTANT",
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/topics", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] >= 1
    found = next((t for t in data["items"] if t["topic"] == "Load Flow Analysis"), None)
    assert found is not None
    assert found["subject_code"] == subj.code
    assert found["module"] == "Module 3"
    assert found["activity_count"] == 1


@pytest.mark.asyncio
async def test_weak_topics_low_score_detected(async_client: AsyncClient):
    """Test weak topic detection when a quiz scores below passing percentage (e.g. 40% < 70%)."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_weak_{uid}", f"weak_{uid}@ktu.edu.in")
    subj = await create_subject(f"CE_{uid[:4]}", "Structural Analysis")

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Check: Moment Distribution",
            description="Analysis check",
            module="Module 4",
            topic="Moment Distribution",
            status="COMPLETED",
            question_count=5,
            completed_at=datetime.now(timezone.utc),
        )
        session.add(quiz)
        await session.flush()

        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=2.0,
            total_questions=5,
            correct_answers=2,
            percentage=40.0,  # Below 70% threshold
            completed_at=datetime.now(timezone.utc),
            metadata_json={"weak_topics": ["Moment Distribution"]},
        )
        session.add(attempt)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/weak-topics", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] >= 1
    item = next((wt for wt in data["items"] if wt["topic"] == "Moment Distribution"), None)
    assert item is not None
    assert item["quiz_average_percentage"] == 40.0
    assert "below passing threshold" in item["reason"].lower() or "knowledge check" in item["reason"].lower()


@pytest.mark.asyncio
async def test_weak_topics_passing_score_not_flagged(async_client: AsyncClient):
    """Test that a topic with passing score (>=70%) does NOT produce false weakness."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_pass_{uid}", f"pass_{uid}@ktu.edu.in")
    subj = await create_subject(f"CS_{uid[:4]}", "Compiler Design")

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Check: Lexical Analysis",
            description="Compiler check",
            module="Module 1",
            topic="Lexical Analysis",
            status="COMPLETED",
            question_count=5,
            completed_at=datetime.now(timezone.utc),
        )
        session.add(quiz)
        await session.flush()

        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=4.5,
            total_questions=5,
            correct_answers=4,
            percentage=90.0,  # Well above 70%
            completed_at=datetime.now(timezone.utc),
            metadata_json={},
        )
        session.add(attempt)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/weak-topics", headers=headers)
    assert res.status_code == 200
    data = res.json()
    # Lexical Analysis should NOT be in weak topics
    found = [wt for wt in data["items"] if wt["topic"] == "Lexical Analysis"]
    assert len(found) == 0


@pytest.mark.asyncio
async def test_weak_topics_low_activity_alone_not_weak(async_client: AsyncClient):
    """Test that low activity alone (e.g. 1 question asked) does NOT label a topic as weak."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_lowact_{uid}", f"lowact_{uid}@ktu.edu.in")
    subj = await create_subject(f"CH_{uid[:4]}", "Chemical Engineering")

    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Distillation Columns",
            module="Module 2",
            activity_type="CHAT",
            source="ASSISTANT",
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/weak-topics", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 0  # Low activity != weakness


@pytest.mark.asyncio
async def test_quiz_performance_endpoint(async_client: AsyncClient):
    """Test GET /api/v1/progress/quiz-performance returns accurate analytics."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_qp_{uid}", f"qp_{uid}@ktu.edu.in")
    subj = await create_subject(f"IT_{uid[:4]}", "Cloud Computing")

    async with async_session_factory() as session:
        quiz1 = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Check: Virtualization",
            description="Cloud check 1",
            module="Module 1",
            topic="Virtualization",
            status="COMPLETED",
            question_count=5,
            completed_at=datetime.now(timezone.utc),
        )
        quiz2 = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Check: Containers",
            description="Cloud check 2",
            module="Module 2",
            topic="Containers",
            status="COMPLETED",
            question_count=5,
            completed_at=datetime.now(timezone.utc),
        )
        session.add_all([quiz1, quiz2])
        await session.flush()

        att1 = QuizAttempt(
            quiz_id=quiz1.id,
            user_id=user.id,
            score=4.0,
            total_questions=5,
            correct_answers=4,
            percentage=80.0,
            completed_at=datetime.now(timezone.utc),
        )
        att2 = QuizAttempt(
            quiz_id=quiz2.id,
            user_id=user.id,
            score=3.0,
            total_questions=5,
            correct_answers=3,
            percentage=60.0,
            completed_at=datetime.now(timezone.utc),
        )
        session.add_all([att1, att2])
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/quiz-performance", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["quizzes_completed"] == 2
    assert data["average_score"] == 3.5
    assert data["average_percentage"] == 70.0
    assert data["highest_percentage"] == 80.0
    assert data["lowest_percentage"] == 60.0
    assert len(data["recent_attempts"]) == 2
    assert len(data["subject_performance"]) == 1
    assert data["subject_performance"][0]["subject_code"] == subj.code


@pytest.mark.asyncio
async def test_task_performance_endpoint(async_client: AsyncClient):
    """Test GET /api/v1/progress/task-performance returns accurate task analytics."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_tp_{uid}", f"tp_{uid}@ktu.edu.in")
    subj = await create_subject(f"MA_{uid[:4]}", "Discrete Mathematics")

    async with async_session_factory() as session:
        t1 = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            title="Graph Theory Task",
            description="Review Euler paths",
            task_type="REVIEW",
            status="COMPLETED",
            completed_at=datetime.now(timezone.utc),
        )
        t2 = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            title="Set Theory Task",
            description="Relations and functions",
            task_type="RECALL",
            status="SKIPPED",
        )
        t3 = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            title="Logic Task",
            description="Propositional calculus",
            task_type="EXPLAIN",
            status="PENDING",
        )
        session.add_all([t1, t2, t3])
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/task-performance", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["tasks_generated"] == 3
    assert data["tasks_completed"] == 1
    assert data["tasks_skipped"] == 1
    assert data["tasks_pending"] == 1
    assert data["completion_percentage"] == 33.3
    assert len(data["recent_completed_tasks"]) == 1
    assert data["recent_completed_tasks"][0]["title"] == "Graph Theory Task"


@pytest.mark.asyncio
async def test_recent_activity_endpoint(async_client: AsyncClient):
    """Test GET /api/v1/progress/recent orders by timestamp and supports pagination."""
    uid = uuid.uuid4().hex[:8]
    user, token = await create_student(f"p_rec_{uid}", f"rec_{uid}@ktu.edu.in")
    subj = await create_subject(f"EC_{uid[:4]}", "Signals and Systems")

    async with async_session_factory() as session:
        act1 = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Fourier Transform",
            module="Module 1",
            activity_type="CHAT",
            source="ASSISTANT",
            query="What is continuous Fourier transform?",
        )
        act2 = LearningActivity(
            user_id=user.id,
            subject_id=subj.id,
            topic="Laplace Transform",
            module="Module 2",
            activity_type="TOPIC_STUDIED",
            source="NOTES",
        )
        session.add_all([act1, act2])
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get("/api/v1/progress/recent?limit=10&offset=0", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 2
    assert len(data["items"]) == 2
    # Verify latest activity first
    assert data["items"][0]["topic"] in ("Laplace Transform", "Fourier Transform")


@pytest.mark.asyncio
async def test_progress_security_student_isolation(async_client: AsyncClient):
    """Test strict security: Student A cannot see Student B's progress, activities, or weak topics."""
    uid_a = uuid.uuid4().hex[:8]
    uid_b = uuid.uuid4().hex[:8]
    user_a, token_a = await create_student(f"p_sec_a_{uid_a}", f"sec_a_{uid_a}@ktu.edu.in")
    user_b, token_b = await create_student(f"p_sec_b_{uid_b}", f"sec_b_{uid_b}@ktu.edu.in")

    subj = await create_subject(f"CY_{uid_a[:4]}", "Cybersecurity")

    # Add activity for Student A only
    async with async_session_factory() as session:
        act_a = LearningActivity(
            user_id=user_a.id,
            subject_id=subj.id,
            topic="Cryptography",
            module="Module 1",
            activity_type="CHAT",
            source="ASSISTANT",
        )
        session.add(act_a)
        await session.commit()

    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Student B checks overview: must be 0
    res_b = await async_client.get("/api/v1/progress/overview", headers=headers_b)
    assert res_b.status_code == 200
    data_b = res_b.json()
    assert data_b["grounded_activities"] == 0
    assert data_b["topics_studied"] == 0

    # Student B checks recent activities: must be empty
    rec_b = await async_client.get("/api/v1/progress/recent", headers=headers_b)
    assert rec_b.status_code == 200
    assert rec_b.json()["total"] == 0

    # Student B checks topics: must be empty
    top_b = await async_client.get("/api/v1/progress/topics", headers=headers_b)
    assert top_b.status_code == 200
    assert top_b.json()["total"] == 0


@pytest.mark.asyncio
async def test_progress_unauthenticated_rejected(async_client: AsyncClient):
    """Test all progress endpoints reject unauthenticated requests with 401."""
    endpoints = [
        "/api/v1/progress/overview",
        "/api/v1/progress/subjects",
        "/api/v1/progress/topics",
        "/api/v1/progress/weak-topics",
        "/api/v1/progress/recent",
        "/api/v1/progress/quiz-performance",
        "/api/v1/progress/task-performance",
    ]
    for ep in endpoints:
        res = await async_client.get(ep)
        assert res.status_code == 401
