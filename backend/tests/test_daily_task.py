import json
import uuid
import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, patch

from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.daily_task import DailyTask
from app.db.models.document_chunk import DocumentChunk
from app.db.models.learning_activity import LearningActivity
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.daily_task import (
    DailyTaskService,
    get_daily_task_service,
)
from app.services.learning_activity import get_learning_activity_service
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
# TEST A: Daily Task Model Creation
# =========================================================================

@pytest.mark.asyncio
async def test_daily_task_model_creation():
    """Verify DailyTask model directly persists and loads fields correctly."""
    user, _ = await create_student("task_mod_user", "task_mod@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_MOD", "Safety Engineering")

    async with async_session_factory() as session:
        task = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Review Safety Principles",
            description="Review basic safety measures.",
            task_type="REVIEW",
            module="Module 1",
            topic="Safety Introduction",
            estimated_minutes=15,
            status="PENDING",
            metadata_json={"grounded": True},
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)

        assert task.id is not None
        assert task.status == "PENDING"
        assert task.estimated_minutes == 15
        assert task.title == "Review Safety Principles"


# =========================================================================
# TEST B, C, D, E: Task Generation from Grounded Learning Activity & Personalization
# =========================================================================

@pytest.mark.asyncio
async def test_task_generation_from_grounded_activity(async_client: AsyncClient):
    """Verify daily task is generated based on recent grounded learning activity."""
    user, token = await create_student("grounded_stud", "grounded_stud@ktu.edu.in")
    subj, doc = await create_subject_with_document(
        "MCN401", "Industrial Safety Engineering", topic="Four's of Safety", module="Module 1"
    )

    # 1. Simulate recent grounded activity from Phase 6A
    learning_svc = get_learning_activity_service()
    await learning_svc.record_activity(
        user_id=user.id,
        activity_type="CHAT",
        subject_id=subj.id,
        document_id=doc.id,
        topic="Four's of Safety",
        module="Module 1",
        query="Explain Four's of Safety",
        metadata_json={"grounded": True, "retrieval_sufficient": True},
    )

    task_svc = get_daily_task_service()
    mock_llm = LLMService(providers={"mock": MockLLMProvider()})
    mock_llm._active_provider_name = "mock"

    mock_retrieved = [
        {
            "content": "Four's of Safety: Engineering, Education, Enlistment, Encouragement.",
            "metadata": {
                "subject_code": "MCN401",
                "subject": "MCN401 Industrial Safety Engineering",
                "module": "Module 1",
                "topic": "Four's of Safety",
                "branch": "CSE",
                "semester": "S7",
                "document_id": str(doc.id),
            },
            "score": 0.95,
        }
    ]

    with patch.object(task_svc.retrieval, "search", new_callable=AsyncMock) as mock_search, \
         patch.object(task_svc, "llm", mock_llm):
        mock_search.return_value = mock_retrieved

        # Call generate endpoint
        res = await async_client.post(
            "/api/v1/daily-tasks/generate",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        data = res.json()
        task = data["task"]
        assert task is not None
        assert task["subject_code"] == "MCN401"
        assert task["module"] == "Module 1"
        assert task["status"] == "PENDING"
        assert "Safety" in task["title"]
        assert data["already_existed"] is False
        assert mock_search.called


# =========================================================================
# TEST F & G: Insufficient Retrieval Prevents Task Generation & LLM Not Called
# =========================================================================

@pytest.mark.asyncio
async def test_insufficient_retrieval_prevents_task_generation(async_client: AsyncClient):
    """Verify that if RAG retrieval fails validation, LLM is never called and error returned."""
    user, token = await create_student("rej_task_stud", "rej_task@ktu.edu.in")
    subj, doc = await create_subject_with_document("CST401_AI", "Artificial Intelligence")

    learning_svc = get_learning_activity_service()
    await learning_svc.record_activity(
        user_id=user.id,
        activity_type="CHAT",
        subject_id=subj.id,
        document_id=doc.id,
        topic="Unobtainable Topic",
        query="Explain unobtainable topic",
        metadata_json={"grounded": True},
    )

    task_svc = get_daily_task_service()
    with patch.object(task_svc.retrieval, "search", new_callable=AsyncMock) as mock_search, \
         patch.object(task_svc.llm, "generate", new_callable=AsyncMock) as mock_generate:
        # Retrieval returns empty or out-of-context results
        mock_search.return_value = []

        res = await async_client.post(
            "/api/v1/daily-tasks/generate",
            headers={"Authorization": f"Bearer {token}"},
        )
        # Should return 400 Bad Request
        assert res.status_code == 400
        err_msg = res.json().get("detail") or res.json().get("error", {}).get("message", "")
        assert "insufficient" in err_msg.lower()
        # Ensure LLM was NEVER called
        assert not mock_generate.called


# =========================================================================
# TEST H: Generated Task Validation
# =========================================================================

@pytest.mark.asyncio
async def test_generated_task_validation():
    """Verify _validate_generated_task rejects malformed JSON and ungrounded tasks."""
    task_svc = get_daily_task_service()
    context = {"topic": "Four's of Safety", "preferred_task_type": "REVIEW"}
    accepted_chunks = [{"content": "Engineering, Education, Enlistment, Encouragement in safety."}]

    # 1. Malformed JSON
    valid, _, err = task_svc._validate_generated_task("Not JSON", context, accepted_chunks)
    assert not valid
    assert "Malformed JSON" in err

    # 2. Empty title
    valid, _, err = task_svc._validate_generated_task(
        '{"title": "", "description": "desc", "task_type": "REVIEW"}',
        context,
        accepted_chunks,
    )
    assert not valid
    assert "title is empty" in err

    # 3. Completely unrelated topic (grounding check fails)
    valid, _, err = task_svc._validate_generated_task(
        '{"title": "Study French Cooking", "description": "Bake a croissant with butter.", "task_type": "REVIEW"}',
        context,
        accepted_chunks,
    )
    assert not valid
    assert "lacks substantive grounding" in err


# =========================================================================
# TEST I & J & K: One Task Per Day & Get Today's Task
# =========================================================================

@pytest.mark.asyncio
async def test_one_task_per_day_and_get_today(async_client: AsyncClient):
    """Verify student receives at most one task per day and duplicate calls return existing task."""
    user, token = await create_student("single_day_stud", "single_day@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_DAY", "Safety Engineering")

    learning_svc = get_learning_activity_service()
    await learning_svc.record_activity(
        user_id=user.id,
        activity_type="CHAT",
        subject_id=subj.id,
        document_id=doc.id,
        topic="Four's of Safety",
        query="Four's of Safety",
        metadata_json={"grounded": True},
    )

    task_svc = get_daily_task_service()
    mock_llm = LLMService(providers={"mock": MockLLMProvider()})
    mock_llm._active_provider_name = "mock"

    mock_retrieved = [
        {
            "content": "Four's of Safety: Engineering, Education, Enlistment, Encouragement.",
            "metadata": {
                "subject_code": "MCN401_DAY",
                "subject": "Safety Engineering",
                "module": "Module 1",
                "topic": "Four's of Safety",
                "branch": "CSE",
                "semester": "S7",
                "document_id": str(doc.id),
            },
            "score": 0.95,
        }
    ]

    with patch.object(task_svc.retrieval, "search", new_callable=AsyncMock) as mock_search, \
         patch.object(task_svc, "llm", mock_llm):
        mock_search.return_value = mock_retrieved

        # First generate call -> creates task
        res1 = await async_client.post(
            "/api/v1/daily-tasks/generate",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res1.status_code == 200
        task1 = res1.json()["task"]
        assert res1.json()["already_existed"] is False

        # Second generate call -> returns same task without creating duplicate
        res2 = await async_client.post(
            "/api/v1/daily-tasks/generate",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res2.status_code == 200
        task2 = res2.json()["task"]
        assert res2.json()["already_existed"] is True
        assert task1["id"] == task2["id"]

        # GET /today endpoint returns same task
        res_today = await async_client.get(
            "/api/v1/daily-tasks/today",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res_today.status_code == 200
        assert res_today.json()["id"] == task1["id"]


# =========================================================================
# TEST L & N: Task Completion & LearningActivity Record
# =========================================================================

@pytest.mark.asyncio
async def test_complete_task_and_record_activity(async_client: AsyncClient):
    """Verify completing a task requires verification, sets status COMPLETED, and logs TASK_COMPLETED activity."""
    user, token = await create_student("comp_stud", "comp_stud@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_COMP", "Safety Engineering")

    # Directly create a pending task without verification
    async with async_session_factory() as session:
        task = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Complete Safety Drill",
            description="Understand emergency protocols.",
            task_type="REVIEW",
            module="Module 1",
            topic="Safety Drill",
            estimated_minutes=15,
            status="PENDING",
            metadata_json={"verification_required": True, "verification_status": "ASSIGNED"},
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)
        task_id = task.id

    # 1. Attempting to complete unverified task must fail with HTTP 400
    unverified_res = await async_client.post(
        f"/api/v1/daily-tasks/{task_id}/complete",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert unverified_res.status_code == 400
    err_body = unverified_res.json()
    err_msg = err_body.get("detail") or err_body.get("error", {}).get("message", "")
    assert "Verification test must be completed" in err_msg

    # 2. Mark verification as passed
    async with async_session_factory() as session:
        t = await session.get(DailyTask, task_id)
        t.metadata_json = {
            "verification_required": True,
            "verification_status": "COMPLETED",
            "verification_score": 85.0,
        }
        await session.commit()

    # 3. Now complete the task via endpoint
    res = await async_client.post(
        f"/api/v1/daily-tasks/{task_id}/complete",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    comp_data = res.json()["task"]
    assert comp_data["status"] == "COMPLETED"
    assert comp_data["completed_at"] is not None

    # Verify TASK_COMPLETED learning activity was recorded
    learning_svc = get_learning_activity_service()
    activities = await learning_svc.get_recent_activity(user_id=user.id, limit=5)
    assert len(activities) >= 1
    recent_act = activities[0]
    assert recent_act.activity_type == "TASK_COMPLETED"
    assert recent_act.source == "DAILY_TASK"
    assert recent_act.subject_id == subj.id
    assert recent_act.duration_seconds == 15 * 60


# =========================================================================
# TEST M: Task Skipping
# =========================================================================

@pytest.mark.asyncio
async def test_skip_task(async_client: AsyncClient):
    """Verify skipping a task marks it SKIPPED without completion credit."""
    user, token = await create_student("skip_stud", "skip_stud@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_SKIP", "Safety Engineering")

    async with async_session_factory() as session:
        task = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Skip Task Example",
            description="Skip this task.",
            task_type="RECALL",
            status="PENDING",
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)
        task_id = task.id

    # Skip task
    res = await async_client.post(
        f"/api/v1/daily-tasks/{task_id}/skip",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    skip_data = res.json()["task"]
    assert skip_data["status"] == "SKIPPED"
    assert skip_data["completed_at"] is None

    # Verify NO TASK_COMPLETED learning activity was created
    learning_svc = get_learning_activity_service()
    activities = await learning_svc.get_recent_activity(user_id=user.id, limit=5)
    comp_acts = [a for a in activities if a.activity_type == "TASK_COMPLETED"]
    assert len(comp_acts) == 0


# =========================================================================
# TEST O: First-Time Student Behavior
# =========================================================================

@pytest.mark.asyncio
async def test_first_time_student_generation(async_client: AsyncClient):
    """Verify first-time student with no history gets a task from available curriculum."""
    user, token = await create_student("first_time_stud", "first_time@ktu.edu.in", branch="CSE", semester="S7")
    subj, doc = await create_subject_with_document(
        "MCN401_FIRST", "Safety Engineering", branch="CSE", semester="S7", topic="Safety Introduction"
    )

    task_svc = get_daily_task_service()
    mock_llm = LLMService(providers={"mock": MockLLMProvider()})
    mock_llm._active_provider_name = "mock"

    mock_retrieved = [
        {
            "content": "Four's of safety: Engineering, Education, Enlistment, Encouragement.",
            "metadata": {
                "subject_code": "MCN401_FIRST",
                "subject": "Safety Engineering",
                "module": "Module 1",
                "topic": "Safety Introduction",
                "branch": "CSE",
                "semester": "S7",
                "document_id": str(doc.id),
            },
            "score": 0.95,
        }
    ]

    with patch.object(task_svc.retrieval, "search", new_callable=AsyncMock) as mock_search, \
         patch.object(task_svc, "llm", mock_llm):
        mock_search.return_value = mock_retrieved

        res = await async_client.post(
            "/api/v1/daily-tasks/generate",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        task = res.json()["task"]
        assert task["subject_code"] == "MCN401_FIRST"


# =========================================================================
# TEST P: User Isolation
# =========================================================================

@pytest.mark.asyncio
async def test_daily_task_user_isolation(async_client: AsyncClient):
    """Verify Student A and Student B cannot access, list, or mutate each other's tasks."""
    user_a, token_a = await create_student("task_iso_a", "task_iso_a@ktu.edu.in")
    user_b, token_b = await create_student("task_iso_b", "task_iso_b@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_ISO", "Safety Engineering")

    # Create task for Student A
    async with async_session_factory() as session:
        task_a = DailyTask(
            user_id=user_a.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Student A Private Task",
            description="Confidential to Student A.",
            task_type="REVIEW",
            status="PENDING",
        )
        session.add(task_a)
        await session.commit()
        await session.refresh(task_a)
        task_a_id = task_a.id

    # Student B queries list
    res_b_list = await async_client.get(
        "/api/v1/daily-tasks",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res_b_list.status_code == 200
    assert res_b_list.json()["total"] == 0

    # Student B attempts to complete Student A's task
    res_b_comp = await async_client.post(
        f"/api/v1/daily-tasks/{task_a_id}/complete",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res_b_comp.status_code == 404

    # Student B attempts to skip Student A's task
    res_b_skip = await async_client.post(
        f"/api/v1/daily-tasks/{task_a_id}/skip",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res_b_skip.status_code == 404


# =========================================================================
# TEST Q: Authentication Requirements
# =========================================================================

@pytest.mark.asyncio
async def test_daily_task_endpoints_require_auth(async_client: AsyncClient):
    """Verify unauthenticated requests are rejected with 401 Unauthorized."""
    res1 = await async_client.post("/api/v1/daily-tasks/generate")
    assert res1.status_code == 401

    res2 = await async_client.get("/api/v1/daily-tasks/today")
    assert res2.status_code == 401

    res3 = await async_client.get("/api/v1/daily-tasks")
    assert res3.status_code == 401


# =========================================================================
# TEST R: Out of Syllabus Latest Activity Ignored for Personalization
# =========================================================================

@pytest.mark.asyncio
async def test_out_of_syllabus_latest_activity_ignored(async_client: AsyncClient):
    """Verify that an ungrounded interaction (e.g. blockchain) is bypassed in favor of grounded history."""
    user, token = await create_student("oos_stud", "oos_stud@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_OOS", "Safety Engineering", topic="Safety Rules")

    learning_svc = get_learning_activity_service()
    # 1. Grounded earlier activity
    await learning_svc.record_activity(
        user_id=user.id,
        activity_type="CHAT",
        subject_id=subj.id,
        document_id=doc.id,
        topic="Safety Rules",
        module="Module 1",
        query="Explain Safety Rules",
        metadata_json={"grounded": True, "retrieval_sufficient": True},
    )

    # 2. Latest activity was out of syllabus (e.g. blockchain rejected by Phase 5.2)
    await learning_svc.record_activity(
        user_id=user.id,
        activity_type="CHAT",
        subject_id=None,
        document_id=None,
        topic=None,
        module=None,
        query="Explain blockchain architecture",
        metadata_json={"grounded": False, "retrieval_sufficient": False},
    )

    task_svc = get_daily_task_service()
    mock_llm = LLMService(providers={"mock": MockLLMProvider()})
    mock_llm._active_provider_name = "mock"

    mock_retrieved = [
        {
            "content": "Safety rules and engineering principles for industrial plants.",
            "metadata": {
                "subject_code": "MCN401_OOS",
                "subject": "Safety Engineering",
                "module": "Module 1",
                "topic": "Safety Rules",
                "branch": "CSE",
                "semester": "S7",
                "document_id": str(doc.id),
            },
            "score": 0.93,
        }
    ]

    with patch.object(task_svc.retrieval, "search", new_callable=AsyncMock) as mock_search, \
         patch.object(task_svc, "llm", mock_llm):
        mock_search.return_value = mock_retrieved

        res = await async_client.post(
            "/api/v1/daily-tasks/generate",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        task = res.json()["task"]
        # Grounded task created from Safety Rules, NOT blockchain
        assert task["subject_code"] == "MCN401_OOS"
        assert "blockchain" not in task["title"].lower()
        assert "blockchain" not in task["description"].lower()


# =========================================================================
# TEST S: Paginated List and Status Filter
# =========================================================================

@pytest.mark.asyncio
async def test_daily_task_list_pagination_and_filter(async_client: AsyncClient):
    """Verify listing tasks with pagination and status filtering."""
    user, token = await create_student("list_stud", "list_stud@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_LIST", "Safety Engineering")

    async with async_session_factory() as session:
        t1 = DailyTask(user_id=user.id, subject_id=subj.id, title="Task 1", description="D1", task_type="REVIEW", status="PENDING")
        t2 = DailyTask(user_id=user.id, subject_id=subj.id, title="Task 2", description="D2", task_type="EXPLAIN", status="COMPLETED")
        t3 = DailyTask(user_id=user.id, subject_id=subj.id, title="Task 3", description="D3", task_type="RECALL", status="SKIPPED")
        session.add_all([t1, t2, t3])
        await session.commit()

    # Query all
    res_all = await async_client.get("/api/v1/daily-tasks?limit=2&offset=0", headers={"Authorization": f"Bearer {token}"})
    assert res_all.status_code == 200
    assert res_all.json()["total"] == 3
    assert len(res_all.json()["items"]) == 2

    # Filter COMPLETED
    res_comp = await async_client.get("/api/v1/daily-tasks?status=COMPLETED", headers={"Authorization": f"Bearer {token}"})
    assert res_comp.status_code == 200
    assert res_comp.json()["total"] == 1
    assert res_comp.json()["items"][0]["title"] == "Task 2"


# =========================================================================
# TEST T: Verification Quiz Generation, Submission, Threshold, Retries, and Mastery
# =========================================================================

@pytest.mark.asyncio
async def test_verification_quiz_generation_and_anti_cheat(async_client: AsyncClient):
    """Verify verification quiz generation produces 5 questions and does not leak answers to student."""
    user, token = await create_student("verify_gen_stud", "verify_gen@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_VGEN", "Safety Engineering", topic="Machine Hazards")

    async with async_session_factory() as session:
        task = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Study Machine Hazards",
            description="Understand point-of-operation safeguards and interlocks.",
            task_type="REVIEW",
            module="Module 4",
            topic="Machine Hazards",
            status="PENDING",
            metadata_json={"verification_required": True, "verification_status": "ASSIGNED"},
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)
        task_id = task.id

    mock_llm_json = json.dumps({
        "title": "Verification: Study Machine Hazards",
        "description": "Daily Task verification quiz for Machine Hazards",
        "questions": [
            {
                "question_order": 1,
                "question_type": "MCQ",
                "question_text": "What is the primary function of an interlocking guard?",
                "options": ["Shuts off power if opened", "Increases machine speed", "Lubricates machine", "None of the above"],
                "correct_answer": "Shuts off power if opened",
                "explanation": "Interlocking guards disconnect machine power when opened.",
            },
            {
                "question_order": 2,
                "question_type": "MCQ",
                "question_text": "Which zone is the point of operation?",
                "options": ["Where work is performed on material", "The electrical outlet", "The operator chair", "The ventilation duct"],
                "correct_answer": "Where work is performed on material",
                "explanation": "Point of operation is where cutting, shaping, or boring happens.",
            },
            {
                "question_order": 3,
                "question_type": "MCQ",
                "question_text": "What mechanism stops a machine when hands enter a danger zone?",
                "options": ["Presence sensing device", "Color sensor", "Sound sensor", "Temperature gauge"],
                "correct_answer": "Presence sensing device",
                "explanation": "Photoelectric or light curtain presence sensing devices halt operation.",
            },
            {
                "question_order": 4,
                "question_type": "TRUE_FALSE",
                "question_text": "Machine hazards can be eliminated entirely without proper maintenance.",
                "options": ["True", "False"],
                "correct_answer": "False",
                "explanation": "Regular maintenance is mandatory for machine safety safeguards.",
            },
            {
                "question_order": 5,
                "question_type": "SHORT_ANSWER",
                "question_text": "Define what constitutes a mechanical machine hazard.",
                "correct_answer": "Hazards created by moving parts like rotating shafts, nip points, and reciprocating tools.",
                "explanation": "Mechanical hazards arise from moving machinery components.",
            },
        ],
    })

    task_svc = get_daily_task_service()
    with patch.object(task_svc.llm, "generate", new_callable=AsyncMock) as mock_gen:
        mock_gen.return_value = (mock_llm_json, "mock")

        res = await async_client.post(
            f"/api/v1/daily-tasks/{task_id}/verification/generate",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        quiz_data = res.json()
        assert quiz_data["task_id"] == str(task_id)
        assert len(quiz_data["questions"]) == 5

        # Anti-cheat check: questions must NOT leak correct_answer or explanation
        for q in quiz_data["questions"]:
            assert "correct_answer" not in q
            assert "explanation" not in q
            assert "question_text" in q
            assert "question_type" in q


@pytest.mark.asyncio
async def test_verification_quiz_fail_and_pass_lifecycle(async_client: AsyncClient):
    """Verify failing verification keeps task pending with 0 points, then passing completes task and awards points once."""
    from app.db.models.quiz import Quiz, QuizQuestion

    user, token = await create_student("verify_pass_stud", "verify_pass@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_VPASS", "Safety Engineering", topic="Safety Management")

    async with async_session_factory() as session:
        task = DailyTask(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Learn Safety Audits",
            description="Understand types of safety audits and procedures.",
            task_type="REVIEW",
            module="Module 2",
            topic="Safety Audits",
            status="PENDING",
            metadata_json={"verification_required": True, "verification_status": "ASSIGNED"},
        )
        session.add(task)
        await session.flush()

        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title=f"Verification Test: {task.title}",
            description="Audit verification",
            module="Module 2",
            topic="Safety Audits",
            quiz_type="DAILY_TASK_VERIFICATION",
            status="PENDING",
            question_count=5,
            metadata_json={"daily_task_id": str(task.id)},
        )
        session.add(quiz)
        await session.flush()

        questions = [
            QuizQuestion(quiz_id=quiz.id, question_order=1, question_type="MCQ", question_text="Q1", correct_answer="Alpha", options_json=["Alpha", "Beta"]),
            QuizQuestion(quiz_id=quiz.id, question_order=2, question_type="MCQ", question_text="Q2", correct_answer="Beta", options_json=["Alpha", "Beta"]),
            QuizQuestion(quiz_id=quiz.id, question_order=3, question_type="MCQ", question_text="Q3", correct_answer="Alpha", options_json=["Alpha", "Beta"]),
            QuizQuestion(quiz_id=quiz.id, question_order=4, question_type="TRUE_FALSE", question_text="Q4", correct_answer="True", options_json=["True", "False"]),
            QuizQuestion(quiz_id=quiz.id, question_order=5, question_type="SHORT_ANSWER", question_text="Q5", correct_answer="Periodic systematic safety inspection", options_json=None),
        ]
        session.add_all(questions)
        task.metadata_json = {
            "verification_required": True,
            "verification_status": "VERIFICATION_REQUIRED",
            "verification_quiz_id": str(quiz.id),
            "passing_threshold": 70.0,
        }
        await session.commit()
        await session.refresh(task)
        task_id = task.id
        q_ids = [q.id for q in questions]

    # 1. FAILED ATTEMPT: Student answers only 2 out of 5 correctly (40% < 70%)
    fail_payload = {
        "answers": [
            {"question_id": str(q_ids[0]), "answer": "Alpha"},  # Correct (+1)
            {"question_id": str(q_ids[1]), "answer": "Alpha"},  # Wrong
            {"question_id": str(q_ids[2]), "answer": "Beta"},   # Wrong
            {"question_id": str(q_ids[3]), "answer": "True"},   # Correct (+1)
            {"question_id": str(q_ids[4]), "answer": "Irrelevant random text"}, # Wrong
        ]
    }
    fail_res = await async_client.post(
        f"/api/v1/daily-tasks/{task_id}/verification/submit",
        headers={"Authorization": f"Bearer {token}"},
        json=fail_payload,
    )
    assert fail_res.status_code == 200
    fail_data = fail_res.json()
    assert fail_data["passed"] is False
    assert fail_data["percentage"] == 40.0
    assert fail_data["earned_points"] == 0
    assert fail_data["task"]["status"] == "PENDING"
    assert fail_data["task"]["verification_status"] == "NEEDS_REVIEW"

    # Verify task in DB remains PENDING
    async with async_session_factory() as session:
        t_check = await session.get(DailyTask, task_id)
        assert t_check.status == "PENDING"
        assert t_check.completed_at is None

    # 2. SUCCESSFUL RETRY: Student reviews topic and answers 4 out of 5 correctly (80% >= 70%)
    pass_payload = {
        "answers": [
            {"question_id": str(q_ids[0]), "answer": "Alpha"},  # Correct (+1)
            {"question_id": str(q_ids[1]), "answer": "Beta"},   # Correct (+1)
            {"question_id": str(q_ids[2]), "answer": "Alpha"},  # Correct (+1)
            {"question_id": str(q_ids[3]), "answer": "True"},   # Correct (+1)
            {"question_id": str(q_ids[4]), "answer": "wrong"},  # Wrong
        ]
    }
    pass_res = await async_client.post(
        f"/api/v1/daily-tasks/{task_id}/verification/submit",
        headers={"Authorization": f"Bearer {token}"},
        json=pass_payload,
    )
    assert pass_res.status_code == 200
    pass_data = pass_res.json()
    assert pass_data["passed"] is True
    assert pass_data["percentage"] == 80.0
    assert pass_data["earned_points"] == 15
    assert pass_data["task"]["status"] == "COMPLETED"
    assert pass_data["task"]["completed_at"] is not None

    # Verify task in DB is now COMPLETED
    async with async_session_factory() as session:
        t_comp = await session.get(DailyTask, task_id)
        assert t_comp.status == "COMPLETED"
        assert t_comp.completed_at is not None

    # 3. FARMING PROTECTION: Repeating pass submission does not award points again
    repeat_res = await async_client.post(
        f"/api/v1/daily-tasks/{task_id}/verification/submit",
        headers={"Authorization": f"Bearer {token}"},
        json=pass_payload,
    )
    assert repeat_res.status_code == 200
    repeat_data = repeat_res.json()
    assert repeat_data["earned_points"] == 0  # Idempotent: 0 points on repeated pass

    # 4. SUBJECT MASTERY: Check that this passed verification test contributes to Module 2 mastery
    from app.services.progress import get_progress_service
    prog_svc = get_progress_service()
    async with async_session_factory() as session:
        subj_res = await prog_svc.get_subject_progress(user=user, db=session)
        s_item = next(s for s in subj_res.items if s.subject_code == subj.code)
        assert s_item.topics_covered == 1
        assert s_item.topics_total == 5
        # 3 attempts on Module 2 ([40%, 80%, 80%]) -> avg = 66.67%, damping = 1.0 -> 66.7% on Module 2
        # Subject mastery = 66.67 / 5 = 13.3%
        assert s_item.mastery_percentage == 13.3
        assert s_item.mastery_percentage != 100.0

