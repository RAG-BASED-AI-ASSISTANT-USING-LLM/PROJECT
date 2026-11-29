import uuid
import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, patch

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.security import create_access_token, hash_password
from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.learning_activity import LearningActivity
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.quiz import QuizSubmitAnswerItem
from app.services.daily_task import DailyTaskService
from app.services.llm.mock import MockLLMProvider
from app.services.llm.service import LLMService
from app.services.quiz import QuizService, get_quiz_service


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
# TEST 1: Quiz Domain Model Persistence
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_models_creation():
    """Verify Quiz, QuizQuestion, QuizAttempt, and QuizAnswer model persistence."""
    user, _ = await create_student("quiz_mod_u", "quiz_mod@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_QMOD", "Industrial Safety")

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Knowledge Check: Four's of Safety",
            description="Evaluate understanding of industrial safety principles.",
            module="Module 1",
            topic="Four's of Safety",
            status="PENDING",
            question_count=2,
            estimated_minutes=10,
        )
        session.add(quiz)
        await session.flush()

        q1 = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="Which of the following is not one of the Four E's?",
            options_json=["Engineering", "Education", "Elimination", "Enlistment"],
            correct_answer="Elimination",
            explanation="The four E's are Engineering, Education, Enlistment, Encouragement.",
        )
        q2 = QuizQuestion(
            quiz_id=quiz.id,
            question_order=2,
            question_type="TRUE_FALSE",
            question_text="Education focuses on safety training.",
            options_json=["True", "False"],
            correct_answer="True",
            explanation="Education covers worker training.",
        )
        session.add_all([q1, q2])
        await session.flush()

        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=2.0,
            total_questions=2,
            correct_answers=2,
            percentage=100.0,
        )
        session.add(attempt)
        await session.flush()

        ans1 = QuizAnswer(
            attempt_id=attempt.id,
            question_id=q1.id,
            answer_text="Elimination",
            is_correct=True,
            score=1.0,
            feedback="Correct.",
            evaluated_by="DETERMINISTIC",
        )
        session.add(ans1)
        await session.commit()

        stmt = (
            select(Quiz)
            .options(
                selectinload(Quiz.questions),
                selectinload(Quiz.attempts).selectinload(QuizAttempt.answers),
            )
            .where(Quiz.id == quiz.id)
        )
        loaded = (await session.execute(stmt)).scalar_one()
        assert len(loaded.questions) == 2
        assert len(loaded.attempts) == 1
        assert loaded.attempts[0].score == 2.0
        assert loaded.attempts[0].answers[0].is_correct is True


# =========================================================================
# TEST 2: Quiz Generation from Grounded Activity
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_generation_from_grounded_activity(async_client: AsyncClient):
    """Verify that recent grounded learning activity steers quiz generation to the same subject/topic."""
    user, token = await create_student("quiz_gen_user", "quiz_gen@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_QGEN", "Safety Engineering", topic="Four's of Safety")

    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            activity_type="CHAT",
            subject_id=subj.id,
            document_id=doc.id,
            module="Module 1",
            topic="Four's of Safety",
            query="Explain Four's of Safety in detail",
            source="CHAT",
            metadata_json={"grounded": True, "retrieval_sufficient": True},
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.post("/api/v1/quizzes/generate", headers=headers)
    assert res.status_code == 200
    data = res.json()
    quiz = data["quiz"]
    assert quiz is not None
    assert quiz["subject_code"] == "MCN401_QGEN"
    assert "Safety" in quiz["title"]
    assert len(quiz["questions"]) >= 3
    assert data["already_existed"] is False


# =========================================================================
# TEST 3: Quiz Generation Idempotency (One Active Quiz per Day)
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_generation_idempotency(async_client: AsyncClient):
    """Calling generate twice on the same day must return the same active quiz without creating duplicates."""
    user, token = await create_student("quiz_idem_user", "quiz_idem@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_IDEM", "Safety Engineering", topic="Safety Rules")

    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            activity_type="CHAT",
            subject_id=subj.id,
            document_id=doc.id,
            module="Module 1",
            topic="Safety Rules",
            query="What are safety rules?",
            source="CHAT",
            metadata_json={"grounded": True},
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    res1 = await async_client.post("/api/v1/quizzes/generate", headers=headers)
    assert res1.status_code == 200
    quiz1 = res1.json()["quiz"]

    # Second generation call
    res2 = await async_client.post("/api/v1/quizzes/generate", headers=headers)
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["already_existed"] is True
    assert data2["quiz"]["id"] == quiz1["id"]

    # GET /api/v1/quizzes/today returns the same quiz
    res_today = await async_client.get("/api/v1/quizzes/today", headers=headers)
    assert res_today.status_code == 200
    assert res_today.json()["id"] == quiz1["id"]


# =========================================================================
# TEST 4: First-Time Student Fallback
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_first_time_student_fallback(async_client: AsyncClient):
    """Student with no learning history generates quiz from available syllabus documents."""
    user, token = await create_student("quiz_newbie_user", "quiz_newbie@ktu.edu.in", branch="CSE", semester="S7")
    subj, doc = await create_subject_with_document("CST401_NEW", "AI", branch="CSE", semester="S7", topic="A* Search")

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.post("/api/v1/quizzes/generate", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["quiz"] is not None
    assert len(data["quiz"]["questions"]) >= 1


# =========================================================================
# TEST 5: Insufficient Retrieval Rejection
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_insufficient_retrieval_rejection(async_client: AsyncClient):
    """When retrieval validation fails, LLM is not called and a safe failure response is returned."""
    user, token = await create_student("quiz_rej_user", "quiz_rej@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_REJ", "Safety Engineering", topic="Safety")

    with patch("app.services.retrieval_validator.RetrievalValidationService.validate") as mock_val, \
         patch("app.services.llm.service.LLMService.generate") as mock_llm:
        mock_val.return_value.is_valid = False
        mock_val.return_value.rejection_reason = "No relevant curriculum match"

        headers = {"Authorization": f"Bearer {token}"}
        res = await async_client.post("/api/v1/quizzes/generate", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["quiz"] is None
        assert "could not be verified" in data["message"]
        # LLM must NOT be called
        mock_llm.assert_not_called()


# =========================================================================
# TEST 6: Generated Quiz Validation (Malformed JSON & Grounding Check)
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_generated_validation_rejection(async_client: AsyncClient):
    """Malformed or ungrounded LLM JSON output must be safely rejected without saving."""
    user, token = await create_student("quiz_val_user", "quiz_val@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_QVAL", "Industrial Safety", topic="Four's of Safety")

    async with async_session_factory() as session:
        act = LearningActivity(
            user_id=user.id,
            activity_type="CHAT",
            subject_id=subj.id,
            document_id=doc.id,
            module="Module 1",
            topic="Four's of Safety",
            query="Explain Four's of Safety",
            source="CHAT",
            metadata_json={"grounded": True},
        )
        session.add(act)
        await session.commit()

    quiz_service = get_quiz_service()
    with patch.object(quiz_service.llm, "generate") as mock_llm_gen:
        # Return malformed JSON
        mock_llm_gen.return_value = ("{malformed_json: true", "mock")
        headers = {"Authorization": f"Bearer {token}"}
        res = await async_client.post("/api/v1/quizzes/generate", headers=headers)
        assert res.status_code == 200
        assert res.json()["quiz"] is None
        assert "Malformed output" in res.json()["message"]


# =========================================================================
# TEST 7: Student-Safe Response (Correct Answers Hidden)
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_student_safe_response(async_client: AsyncClient):
    """Pre-submission responses must never expose correct_answer, explanation, or source chunk IDs."""
    user, token = await create_student("quiz_safe_user", "quiz_safe@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_SAFE", "Safety Engineering", topic="Safety Introduction")

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Knowledge Check: Industrial Safety",
            description="Testing safety concepts",
            module="Module 1",
            topic="Safety Introduction",
            status="PENDING",
            question_count=1,
            estimated_minutes=10,
        )
        session.add(quiz)
        await session.flush()

        q = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="What does PPE stand for?",
            options_json=["Personal Protective Equipment", "Private Protection Engine", "Primary Plant Entry", "Public Policy Exam"],
            correct_answer="Personal Protective Equipment",
            explanation="PPE stands for Personal Protective Equipment.",
        )
        session.add(q)
        await session.commit()
        quiz_id = quiz.id

    headers = {"Authorization": f"Bearer {token}"}
    res = await async_client.get(f"/api/v1/quizzes/{quiz_id}", headers=headers)
    assert res.status_code == 200
    q_data = res.json()["questions"][0]

    # Verify student safety
    assert "correct_answer" not in q_data
    assert "explanation" not in q_data
    assert "source_chunk_ids" not in q_data
    assert q_data["question_text"] == "What does PPE stand for?"
    assert len(q_data["options"]) == 4


# =========================================================================
# TEST 8: Security & User Isolation
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_user_isolation(async_client: AsyncClient):
    """Student A must never view or submit answers to Student B's quiz (404 Not Found)."""
    user_a, token_a = await create_student("quiz_user_a", "quiz_a@ktu.edu.in")
    user_b, token_b = await create_student("quiz_user_b", "quiz_b@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_ISO", "Safety Engineering")

    async with async_session_factory() as session:
        quiz_b = Quiz(
            user_id=user_b.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Student B Quiz",
            description="Confidential to Student B",
            module="Module 1",
            topic="Safety",
            status="PENDING",
        )
        session.add(quiz_b)
        await session.flush()
        q = QuizQuestion(
            quiz_id=quiz_b.id,
            question_order=1,
            question_type="TRUE_FALSE",
            question_text="Safety first?",
            options_json=["True", "False"],
            correct_answer="True",
        )
        session.add(q)
        await session.commit()
        quiz_b_id = quiz_b.id
        q_id = q.id

    headers_a = {"Authorization": f"Bearer {token_a}"}

    # Attempt to GET Student B's quiz
    get_res = await async_client.get(f"/api/v1/quizzes/{quiz_b_id}", headers=headers_a)
    assert get_res.status_code == 404

    # Attempt to SUBMIT to Student B's quiz
    sub_payload = {"answers": [{"question_id": str(q_id), "answer": "True"}]}
    sub_res = await async_client.post(f"/api/v1/quizzes/{quiz_b_id}/submit", json=sub_payload, headers=headers_a)
    assert sub_res.status_code == 404


# =========================================================================
# TEST 9: Answer Evaluation (MCQ, True/False Deterministic & Case-Insensitive)
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_submission_deterministic_mcq_and_tf(async_client: AsyncClient):
    """MCQ and True/False questions must be graded deterministically with case normalization."""
    user, token = await create_student("quiz_eval_dt", "quiz_eval_dt@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_EDT", "Industrial Safety")

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Evaluation Test Quiz",
            description="Testing grading logic",
            module="Module 1",
            topic="Four's of Safety",
            status="PENDING",
            question_count=3,
        )
        session.add(quiz)
        await session.flush()

        q_mcq_correct = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="Which E relates to machinery design?",
            options_json=["Education", "Engineering", "Encouragement", "Enlistment"],
            correct_answer="Engineering",
            explanation="Engineering relates to design.",
        )
        q_mcq_wrong = QuizQuestion(
            quiz_id=quiz.id,
            question_order=2,
            question_type="MCQ",
            question_text="Which E is not part of the 4 E's?",
            options_json=["Engineering", "Elimination", "Education", "Enlistment"],
            correct_answer="Elimination",
            explanation="Elimination is not an E.",
        )
        q_tf_correct = QuizQuestion(
            quiz_id=quiz.id,
            question_order=3,
            question_type="TRUE_FALSE",
            question_text="Education involves worker training.",
            options_json=["True", "False"],
            correct_answer="True",
            explanation="Education covers training.",
        )
        session.add_all([q_mcq_correct, q_mcq_wrong, q_tf_correct])
        await session.commit()

        quiz_id = quiz.id
        q1_id = str(q_mcq_correct.id)
        q2_id = str(q_mcq_wrong.id)
        q3_id = str(q_tf_correct.id)

    headers = {"Authorization": f"Bearer {token}"}
    submission = {
        "answers": [
            {"question_id": q1_id, "answer": "engineering"},  # Case-insensitive match -> Correct
            {"question_id": q2_id, "answer": "Education"},    # Incorrect choice -> Wrong
            {"question_id": q3_id, "answer": "TRUE"},         # Case-insensitive normalized -> Correct
        ]
    }
    res = await async_client.post(f"/api/v1/quizzes/{quiz_id}/submit", json=submission, headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert data["total_questions"] == 3
    assert data["correct_answers"] == 2
    assert data["score"] == 2.0
    assert data["percentage"] == 66.7

    res_q1 = next(r for r in data["results"] if str(r["question_id"]) == q1_id)
    assert res_q1["is_correct"] is True
    assert res_q1["score"] == 1.0

    res_q2 = next(r for r in data["results"] if str(r["question_id"]) == q2_id)
    assert res_q2["is_correct"] is False
    assert res_q2["score"] == 0.0

    res_q3 = next(r for r in data["results"] if str(r["question_id"]) == q3_id)
    assert res_q3["is_correct"] is True
    assert res_q3["score"] == 1.0


# =========================================================================
# TEST 10: Short Answer Evaluation
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_submission_short_answer_evaluation(async_client: AsyncClient):
    """Short-answer questions must be evaluated against the authoritative expected answer."""
    user, token = await create_student("quiz_sa_user", "quiz_sa@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_SA", "Industrial Safety")

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Short Answer Quiz",
            description="Testing short answers",
            module="Module 1",
            topic="Four's of Safety",
            status="PENDING",
            question_count=1,
        )
        session.add(quiz)
        await session.flush()

        q_sa = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="SHORT_ANSWER",
            question_text="What is the objective of Enlistment?",
            correct_answer="Securing active cooperation, involvement, and participation of workers and management in safety programs.",
            explanation="Enlistment secures cooperation.",
        )
        session.add(q_sa)
        await session.commit()
        quiz_id = quiz.id
        q_sa_id = str(q_sa.id)

    headers = {"Authorization": f"Bearer {token}"}
    submission = {
        "answers": [
            {"question_id": q_sa_id, "answer": "Securing worker cooperation and participation in safety programs."}
        ]
    }
    res = await async_client.post(f"/api/v1/quizzes/{quiz_id}/submit", json=submission, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total_questions"] == 1
    assert data["score"] >= 0.8
    assert data["results"][0]["is_correct"] is True


# =========================================================================
# TEST 11: Duplicate Question IDs and Re-submission Prevention
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_completed_cannot_resubmit(async_client: AsyncClient):
    """A completed quiz cannot be re-submitted, and duplicate question IDs are rejected."""
    user, token = await create_student("quiz_dup_user", "quiz_dup@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_DUP", "Industrial Safety")

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Duplicate Test Quiz",
            description="Testing validation",
            module="Module 1",
            topic="Safety",
            status="PENDING",
        )
        session.add(quiz)
        await session.flush()
        q = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="TRUE_FALSE",
            question_text="Is safety essential?",
            options_json=["True", "False"],
            correct_answer="True",
        )
        session.add(q)
        await session.commit()
        quiz_id = quiz.id
        q_id = str(q.id)

    headers = {"Authorization": f"Bearer {token}"}

    # Duplicate question ID in submission
    dup_submission = {
        "answers": [
            {"question_id": q_id, "answer": "True"},
            {"question_id": q_id, "answer": "False"},
        ]
    }
    dup_res = await async_client.post(f"/api/v1/quizzes/{quiz_id}/submit", json=dup_submission, headers=headers)
    assert dup_res.status_code == 400
    dup_detail = dup_res.json().get("error", {}).get("message") or dup_res.json().get("detail", "")
    assert "Duplicate submission" in dup_detail

    # Valid submission
    valid_res = await async_client.post(
        f"/api/v1/quizzes/{quiz_id}/submit",
        json={"answers": [{"question_id": q_id, "answer": "True"}]},
        headers=headers,
    )
    assert valid_res.status_code == 200

    # Attempt re-submission on completed quiz
    resub_res = await async_client.post(
        f"/api/v1/quizzes/{quiz_id}/submit",
        json={"answers": [{"question_id": q_id, "answer": "True"}]},
        headers=headers,
    )
    assert resub_res.status_code == 400
    resub_detail = resub_res.json().get("error", {}).get("message") or resub_res.json().get("detail", "")
    assert "already been completed" in resub_detail


# =========================================================================
# TEST 12: LearningActivity & Personalization Connection (Weak Topics)
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_learning_activity_and_personalization_connection(async_client: AsyncClient):
    """Weak quiz performance (< 70%) must be logged as LearningActivity and prioritize the next Daily Task."""
    user, token = await create_student("quiz_conn_user", "quiz_conn@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_CONN", "Industrial Safety", topic="Hazard Identification")

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Hazard Identification Check",
            description="Testing hazard principles",
            module="Module 2",
            topic="Hazard Identification",
            status="PENDING",
            question_count=2,
        )
        session.add(quiz)
        await session.flush()

        q1 = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="Hazard question 1",
            options_json=["A", "B", "C", "D"],
            correct_answer="A",
            topic="Hazard Identification",
        )
        q2 = QuizQuestion(
            quiz_id=quiz.id,
            question_order=2,
            question_type="MCQ",
            question_text="Hazard question 2",
            options_json=["A", "B", "C", "D"],
            correct_answer="B",
            topic="Hazard Identification",
        )
        session.add_all([q1, q2])
        await session.commit()
        quiz_id = quiz.id
        q1_id = str(q1.id)
        q2_id = str(q2.id)

    headers = {"Authorization": f"Bearer {token}"}
    # Submit 1 correct and 1 wrong -> 50% score (< 70% threshold)
    sub = {
        "answers": [
            {"question_id": q1_id, "answer": "A"},  # Correct
            {"question_id": q2_id, "answer": "C"},  # Wrong
        ]
    }
    res = await async_client.post(f"/api/v1/quizzes/{quiz_id}/submit", json=sub, headers=headers)
    assert res.status_code == 200
    assert "Hazard Identification" in res.json()["weak_topics"]

    # Verify QUIZ_COMPLETED LearningActivity recorded
    act_res = await async_client.get("/api/v1/learning/activity", headers=headers)
    assert act_res.status_code == 200
    acts = act_res.json()["items"]
    quiz_acts = [a for a in acts if a["activity_type"] == "QUIZ_COMPLETED"]
    assert len(quiz_acts) >= 1
    assert quiz_acts[0]["topic"] == "Hazard Identification"

    # Now verify that DailyTaskService prioritizes this weak topic for the next task
    daily_service = DailyTaskService()
    async with async_session_factory() as session:
        context = await daily_service._select_learning_context(user, session)
        assert context is not None
        assert context["topic"] == "Hazard Identification"
        assert context["preferred_task_type"] == "REVIEW"


# =========================================================================
# TEST 13: Quiz History Endpoint
# =========================================================================

@pytest.mark.asyncio
async def test_quiz_history_endpoint(async_client: AsyncClient):
    """GET /api/v1/quizzes/history returns past quizzes with scores."""
    user, token = await create_student("quiz_hist_user", "quiz_hist@ktu.edu.in")
    subj, doc = await create_subject_with_document("MCN401_HIST", "Safety Engineering", topic="Four's of Safety")

    headers = {"Authorization": f"Bearer {token}"}
    # Initially empty history
    res0 = await async_client.get("/api/v1/quizzes/history", headers=headers)
    assert res0.status_code == 200
    assert res0.json()["total"] == 0

    # Generate and submit a quiz
    gen_res = await async_client.post("/api/v1/quizzes/generate", headers=headers)
    assert gen_res.status_code == 200
    quiz_data = gen_res.json()["quiz"]
    quiz_id = quiz_data["id"]
    q_ids = [q["id"] for q in quiz_data["questions"]]

    sub_payload = {"answers": [{"question_id": q_id, "answer": "Engineering"} for q_id in q_ids]}
    sub_res = await async_client.post(f"/api/v1/quizzes/{quiz_id}/submit", json=sub_payload, headers=headers)
    assert sub_res.status_code == 200

    # History should now contain 1 completed quiz
    hist_res = await async_client.get("/api/v1/quizzes/history", headers=headers)
    assert hist_res.status_code == 200
    data = hist_res.json()
    assert data["total"] == 1
    assert data["items"][0]["id"] == quiz_id
    assert data["items"][0]["score"] is not None
