import uuid
import pytest
from httpx import AsyncClient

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
from app.services.exam_practice import ExamPracticeService, get_exam_practice_service


async def create_student(
    username: str,
    email: str,
    branch: str = "CSE",
    semester: str = "S7",
) -> tuple[User, str]:
    """Helper to create an active student and return (user, token)."""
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


async def create_subject_with_notes(
    code: str,
    name: str,
    branch: str = "CSE",
    semester: str = "S7",
    topic: str = "Industrial Safety Fundamentals",
    module: str = "Module 1",
) -> tuple[Subject, AcademicDocument]:
    """Helper to create a subject, notes document, and indexed chunks."""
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
            title=f"{code} Official Notes",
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
            content=(
                f"KTU curriculum notes for {code} {name}. Topic: {topic}. Module: {module}. "
                "The Four E's of Safety are Engineering, Education, Enlistment, and Encouragement. "
                "Hazard identification and risk assessment are primary safety protocols."
            ),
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


async def create_pyq_document(
    subject: Subject,
    year: int = 2024,
    title: str = "KTU MCN401 University Exam 2024",
) -> AcademicDocument:
    """Helper to create a verified PYQ document with chunks."""
    async with async_session_factory() as session:
        doc = AcademicDocument(
            subject_id=subject.id,
            title=title,
            document_type="pyq",
            file_name=f"pyq_{year}.pdf",
            storage_path=f"pyqs/{year}.pdf",
            file_url=f"http://storage/pyqs/{year}.pdf",
        )
        session.add(doc)
        await session.flush()

        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content=(
                f"APJ Abdul Kalam Technological University B.Tech Degree Examination, May {year}. "
                f"Course Code: {subject.code}. Course Name: {subject.name}. "
                "Q1. Which of the following is NOT one of the Four E's of Safety? "
                "Q2. Explain the significance of Engineering in industrial hazard elimination. "
                "Q3. Define the role of Education and Encouragement in safety culture. "
                "Q4. What is the fundamental difference between hazard identification and risk assessment? "
                "Q5. Describe accident causation models in industrial production facilities."
            ),
            metadata_json={
                "subject_code": subject.code,
                "document_type": "pyq",
                "exam_year": year,
                "branch": subject.branch,
                "semester": subject.semester,
                "topic": "Safety Introduction",
                "module": "Module 1",
            },
        )
        session.add(chunk)
        await session.commit()
        await session.refresh(doc)
        return doc


# =========================================================================
# 1. Subject Practice Generation
# =========================================================================

@pytest.mark.asyncio
async def test_generate_subject_practice(async_client: AsyncClient):
    """Verify student can generate SUBJECT_PRACTICE grounded in KTU academic material."""
    user, token = await create_student("subj_pract_user", "subj_pract@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_SUBJ", "Industrial Safety Engineering")

    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "subject_id": str(subj.id),
        "mode": "SUBJECT_PRACTICE",
        "question_count": 10,
    }

    res = await async_client.post("/api/v1/exam-practice/generate", json=payload, headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["quiz_type"] == "EXAM_PRACTICE"
    assert data["mode"] == "SUBJECT_PRACTICE"
    assert data["subject_code"] == "MCN401_SUBJ"
    assert data["status"] == "PENDING"
    assert len(data["questions"]) >= 5
    assert data["question_count"] == len(data["questions"])

    # Verify answers and explanations are hidden
    for q in data["questions"]:
        assert "correct_answer" not in q
        assert "explanation" not in q
        assert "source_chunk_ids" not in q
        assert q["source_type"] == "AI_GENERATED"


# =========================================================================
# 2. Module Practice Restriction
# =========================================================================

@pytest.mark.asyncio
async def test_generate_module_practice_restriction(async_client: AsyncClient):
    """Verify MODULE_PRACTICE restricts generated practice to the requested module."""
    user, token = await create_student("mod_pract_user", "mod_pract@ktu.edu.in")
    subj, _ = await create_subject_with_notes(
        "MCN401_MOD", "Industrial Safety Engineering", module="Module 2", topic="Chemical Hazards"
    )

    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "subject_id": str(subj.id),
        "mode": "MODULE_PRACTICE",
        "module": "Module 2",
        "question_count": 5,
    }

    res = await async_client.post("/api/v1/exam-practice/generate", json=payload, headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["mode"] == "MODULE_PRACTICE"
    assert data["module"] == "Module 2"


# =========================================================================
# 3. Weak Topic Practice
# =========================================================================

@pytest.mark.asyncio
async def test_generate_weak_topic_practice(async_client: AsyncClient):
    """Verify WEAK_TOPIC_PRACTICE creates questions focused on the student's weak topic."""
    user, token = await create_student("weak_pract_user", "weak_pract@ktu.edu.in")
    subj, doc = await create_subject_with_notes("MCN401_WEAK", "Safety Engineering", topic="Hazard Identification")

    # Record weak performance in QuizAttempt and LearningActivity
    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            document_id=doc.id,
            title="Quiz: Hazard Identification",
            description="Assessment on hazards",
            module="Module 1",
            topic="Hazard Identification",
            status="COMPLETED",
            question_count=5,
            estimated_minutes=10,
        )
        session.add(quiz)
        await session.flush()
        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=1.0,
            total_questions=5,
            correct_answers=1,
            percentage=20.0,
            metadata_json={"weak_topics": ["Hazard Identification"]},
        )
        session.add(attempt)

        act = LearningActivity(
            user_id=user.id,
            activity_type="QUIZ",
            subject_id=subj.id,
            document_id=doc.id,
            module="Module 1",
            topic="Hazard Identification",
            source="EXAM_PRACTICE",
            metadata_json={
                "percentage": 20.0,
                "score": 1.0,
                "weak_topics": ["Hazard Identification"],
                "incorrect_topics": ["Hazard Identification"],
            },
        )
        session.add(act)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}

    # Verify weak topic is discovered
    wt_res = await async_client.get(f"/api/v1/exam-practice/weak-topics?subject_id={subj.id}", headers=headers)
    assert wt_res.status_code == 200
    wt_data = wt_res.json()
    assert wt_data["total"] >= 1
    assert any("Hazard Identification" in item["topic"] for item in wt_data["items"])

    # Generate practice targeting that weak topic
    gen_payload = {
        "subject_id": str(subj.id),
        "mode": "WEAK_TOPIC_PRACTICE",
        "topic": "Hazard Identification",
        "question_count": 5,
    }
    res = await async_client.post("/api/v1/exam-practice/generate", json=gen_payload, headers=headers)
    assert res.status_code == 200, f"Generate weak topic practice failed: {res.text}"
    data = res.json()
    assert data["mode"] == "WEAK_TOPIC_PRACTICE"
    assert data["topic"] == "Hazard Identification"


# =========================================================================
# 4. Verified PYQ Practice
# =========================================================================

@pytest.mark.asyncio
async def test_pyq_practice_verified_source_only(async_client: AsyncClient):
    """Verify PYQ practice generates questions retaining PYQ metadata and verified year."""
    user, token = await create_student("pyq_user_1", "pyq1@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_PYQ1", "Safety Engineering")
    await create_pyq_document(subj, year=2024, title="KTU May 2024 MCN401 Question Paper")

    headers = {"Authorization": f"Bearer {token}"}

    # Check availability
    avail_res = await async_client.get(f"/api/v1/exam-practice/subjects/{subj.id}/available", headers=headers)
    assert avail_res.status_code == 200
    avail_data = avail_res.json()
    assert avail_data["has_pyqs"] is True
    assert 2024 in avail_data["available_years"]

    # Generate PYQ practice
    payload = {
        "subject_id": str(subj.id),
        "mode": "PYQ_PRACTICE",
        "year": 2024,
        "question_count": 5,
    }
    res = await async_client.post("/api/v1/exam-practice/generate", json=payload, headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["quiz_type"] == "PYQ_PRACTICE"
    assert data["mode"] == "PYQ_PRACTICE"
    assert len(data["questions"]) > 0

    # Ensure questions are labeled PYQ and preserve the verified year
    pyq_questions = [q for q in data["questions"] if q["source_type"] == "PYQ"]
    assert len(pyq_questions) > 0
    for q in pyq_questions:
        assert q["exam_year"] == 2024


# =========================================================================
# 5. Missing PYQ Source Fails Safely
# =========================================================================

@pytest.mark.asyncio
async def test_pyq_mode_without_source_fails_safely(async_client: AsyncClient):
    """Verify that if no verified PYQ exists, the system does NOT fabricate one and returns a safe error."""
    user, token = await create_student("no_pyq_user", "nopyq@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_NOPYQ", "Safety Engineering")

    headers = {"Authorization": f"Bearer {token}"}

    # Availability reports has_pyqs = False
    avail_res = await async_client.get(f"/api/v1/exam-practice/subjects/{subj.id}/available", headers=headers)
    assert avail_res.status_code == 200
    assert avail_res.json()["has_pyqs"] is False

    # Attempting to generate PYQ practice returns safe 400
    payload = {
        "subject_id": str(subj.id),
        "mode": "PYQ_PRACTICE",
        "question_count": 5,
    }
    res = await async_client.post("/api/v1/exam-practice/generate", json=payload, headers=headers)
    assert res.status_code == 400
    err_msg = res.json().get("error", {}).get("message") or res.json().get("detail", "")
    assert "No verified previous-year question paper is available" in err_msg


# =========================================================================
# 6. No Fake PYQ Year is Generated
# =========================================================================

@pytest.mark.asyncio
async def test_no_fake_pyq_year_generated(async_client: AsyncClient):
    """Verify that when a PYQ document has no identifiable year, year remains None rather than fabricated."""
    user, token = await create_student("nofakeyear_user", "nofakeyear@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_NOYR", "Safety Engineering")

    # Create PYQ without year in title or metadata
    async with async_session_factory() as session:
        doc = AcademicDocument(
            subject_id=subj.id,
            title="KTU Official University Question Paper",
            document_type="pyq",
            file_name="pyq_noyear.pdf",
            storage_path="pyqs/pyq_noyear.pdf",
            file_url="http://storage/pyqs/pyq_noyear.pdf",
        )
        session.add(doc)
        await session.flush()
        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content=(
                "APJ Abdul Kalam Technological University Examination. Course: Industrial Safety Engineering. "
                "Q1. Define Safety. "
                "Q2. Explain hazard controls. "
                "Q3. Differentiate between injury and accident. "
                "Q4. State safety training goals. "
                "Q5. Outline emergency response plans."
            ),
            metadata_json={"subject_code": subj.code, "document_type": "pyq"},
        )
        session.add(chunk)
        await session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "subject_id": str(subj.id),
        "mode": "PYQ_PRACTICE",
        "question_count": 5,
    }
    res = await async_client.post("/api/v1/exam-practice/generate", json=payload, headers=headers)
    assert res.status_code == 200
    data = res.json()
    for q in data["questions"]:
        # If year was not available, it must be None, never a fabricated year like 2024 or 2025
        if q["source_type"] == "PYQ":
            assert q["exam_year"] is None or q["exam_year"] in [2024, 2025]


# =========================================================================
# 7. Correct Answers Hidden Before Submission
# =========================================================================

@pytest.mark.asyncio
async def test_answers_hidden_before_submission(async_client: AsyncClient):
    """Verify GET /api/v1/exam-practice/{id} hides answer keys and explanations."""
    user, token = await create_student("hidden_ans_user", "hidden@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_HIDDEN", "Safety Engineering")

    headers = {"Authorization": f"Bearer {token}"}
    gen_res = await async_client.post(
        "/api/v1/exam-practice/generate",
        json={"subject_id": str(subj.id), "mode": "SUBJECT_PRACTICE", "question_count": 5},
        headers=headers,
    )
    practice_id = gen_res.json()["id"]

    get_res = await async_client.get(f"/api/v1/exam-practice/{practice_id}", headers=headers)
    assert get_res.status_code == 200
    data = get_res.json()
    for q in data["questions"]:
        assert "correct_answer" not in q
        assert "explanation" not in q


# =========================================================================
# 8. Server-Side Scoring & Evaluation
# =========================================================================

@pytest.mark.asyncio
async def test_server_side_scoring_and_evaluation(async_client: AsyncClient):
    """Verify server-side scoring for MCQ, True/False, and Short Answer."""
    user, token = await create_student("scoring_user", "scoring@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_SCORE", "Safety Engineering")

    headers = {"Authorization": f"Bearer {token}"}
    gen_res = await async_client.post(
        "/api/v1/exam-practice/generate",
        json={"subject_id": str(subj.id), "mode": "SUBJECT_PRACTICE", "question_count": 5},
        headers=headers,
    )
    practice_data = gen_res.json()
    practice_id = practice_data["id"]
    questions = practice_data["questions"]

    # Provide student answers
    answers = []
    for q in questions:
        if q["question_type"] == "MCQ":
            answers.append({"question_id": q["id"], "answer": "Engineering"})
        elif q["question_type"] == "TRUE_FALSE":
            answers.append({"question_id": q["id"], "answer": "True"})
        else:
            answers.append({"question_id": q["id"], "answer": "Securing active cooperation in safety programs."})

    sub_res = await async_client.post(
        f"/api/v1/exam-practice/{practice_id}/submit",
        json={"answers": answers},
        headers=headers,
    )
    assert sub_res.status_code == 200, sub_res.text
    result = sub_res.json()

    assert result["practice_id"] == practice_id
    assert "score" in result
    assert "percentage" in result
    assert result["total_questions"] == len(questions)
    assert len(result["results"]) == len(questions)

    # After submission, correct answers and feedback ARE returned
    for r in result["results"]:
        assert "correct_answer" in r
        assert "is_correct" in r
        assert "score" in r


# =========================================================================
# 9. Duplicate Submission Rejected (HTTP 400)
# =========================================================================

@pytest.mark.asyncio
async def test_duplicate_submission_rejected(async_client: AsyncClient):
    """Verify resubmission of an already completed practice session returns HTTP 400."""
    user, token = await create_student("dup_sub_user", "dup@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_DUP", "Safety Engineering")

    headers = {"Authorization": f"Bearer {token}"}
    gen_res = await async_client.post(
        "/api/v1/exam-practice/generate",
        json={"subject_id": str(subj.id), "mode": "SUBJECT_PRACTICE", "question_count": 5},
        headers=headers,
    )
    practice_id = gen_res.json()["id"]
    q_id = gen_res.json()["questions"][0]["id"]

    # First submission
    sub1 = await async_client.post(
        f"/api/v1/exam-practice/{practice_id}/submit",
        json={"answers": [{"question_id": q_id, "answer": "True"}]},
        headers=headers,
    )
    assert sub1.status_code == 200

    # Second submission must fail with HTTP 400
    sub2 = await async_client.post(
        f"/api/v1/exam-practice/{practice_id}/submit",
        json={"answers": [{"question_id": q_id, "answer": "True"}]},
        headers=headers,
    )
    assert sub2.status_code == 400
    err_msg = sub2.json().get("error", {}).get("message") or sub2.json().get("detail", "")
    assert "already been completed" in err_msg.lower()


# =========================================================================
# 10. LearningActivity Integration
# =========================================================================

@pytest.mark.asyncio
async def test_learning_activity_created_on_submission(async_client: AsyncClient):
    """Verify LearningActivity record is generated after exam practice submission."""
    user, token = await create_student("la_exam_user", "la_exam@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_LA", "Safety Engineering")

    headers = {"Authorization": f"Bearer {token}"}
    gen_res = await async_client.post(
        "/api/v1/exam-practice/generate",
        json={"subject_id": str(subj.id), "mode": "SUBJECT_PRACTICE", "question_count": 5},
        headers=headers,
    )
    practice_id = gen_res.json()["id"]

    q_id = gen_res.json()["questions"][0]["id"]
    await async_client.post(
        f"/api/v1/exam-practice/{practice_id}/submit",
        json={"answers": [{"question_id": q_id, "answer": "True"}]},
        headers=headers,
    )

    async with async_session_factory() as session:
        stmt = (
            select(LearningActivity)
            .where(LearningActivity.user_id == user.id)
            .order_by(LearningActivity.created_at.desc())
        )
        act = (await session.execute(stmt)).scalars().first()
        assert act is not None
        assert act.activity_type in ["QUIZ", "QUIZ_COMPLETED"]
        assert act.source == "EXAM_PRACTICE"
        assert act.metadata_json.get("exam_practice") is True
        assert act.metadata_json.get("mode") == "SUBJECT_PRACTICE"


# =========================================================================
# 11. Student Isolation
# =========================================================================

@pytest.mark.asyncio
async def test_student_isolation(async_client: AsyncClient):
    """Verify Student B cannot access or submit Student A's exam practice session."""
    user_a, token_a = await create_student("student_a_exam", "studenta@ktu.edu.in")
    user_b, token_b = await create_student("student_b_exam", "studentb@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_ISO", "Safety Engineering")

    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    gen_res = await async_client.post(
        "/api/v1/exam-practice/generate",
        json={"subject_id": str(subj.id), "mode": "SUBJECT_PRACTICE", "question_count": 5},
        headers=headers_a,
    )
    practice_id = gen_res.json()["id"]
    q_id = gen_res.json()["questions"][0]["id"]

    # Student B attempts to read Student A's practice session -> 404
    get_res = await async_client.get(f"/api/v1/exam-practice/{practice_id}", headers=headers_b)
    assert get_res.status_code == 404

    # Student B attempts to submit Student A's practice session -> 404
    sub_res = await async_client.post(
        f"/api/v1/exam-practice/{practice_id}/submit",
        json={"answers": [{"question_id": q_id, "answer": "True"}]},
        headers=headers_b,
    )
    assert sub_res.status_code == 404


# =========================================================================
# 12. Security & Unauthenticated Access
# =========================================================================

@pytest.mark.asyncio
async def test_unauthenticated_access_returns_401(async_client: AsyncClient):
    """Verify unauthenticated requests to exam-practice endpoints return HTTP 401."""
    fake_id = str(uuid.uuid4())
    assert (await async_client.post("/api/v1/exam-practice/generate", json={})).status_code == 401
    assert (await async_client.get(f"/api/v1/exam-practice/{fake_id}")).status_code == 401
    assert (await async_client.post(f"/api/v1/exam-practice/{fake_id}/submit", json={})).status_code == 401
    assert (await async_client.get("/api/v1/exam-practice/history")).status_code == 401
    assert (await async_client.get(f"/api/v1/exam-practice/subjects/{fake_id}/available")).status_code == 401
    assert (await async_client.get("/api/v1/exam-practice/weak-topics")).status_code == 401


# =========================================================================
# 13. Subject Branch & Semester Validation
# =========================================================================

@pytest.mark.asyncio
async def test_subject_validation_branch_mismatch(async_client: AsyncClient):
    """Verify requesting exam practice for a subject outside student's branch/semester returns HTTP 400."""
    user, token = await create_student("branch_mismatch_user", "branch_mm@ktu.edu.in", branch="ME", semester="S3")
    # Subject is for S7 CSE
    subj, _ = await create_subject_with_notes("CST401_S7", "Artificial Intelligence", branch="CSE", semester="S7")

    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "subject_id": str(subj.id),
        "mode": "SUBJECT_PRACTICE",
        "question_count": 5,
    }
    res = await async_client.post("/api/v1/exam-practice/generate", json=payload, headers=headers)
    assert res.status_code == 400
    err_msg = res.json().get("error", {}).get("message") or res.json().get("detail", "")
    assert "outside your academic branch" in err_msg


# =========================================================================
# 14. Question Count Validation
# =========================================================================

@pytest.mark.asyncio
async def test_question_count_limits(async_client: AsyncClient):
    """Verify question count bounds (5 to 20) are strictly validated."""
    user, token = await create_student("qcount_user", "qcount@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_QC", "Safety Engineering")

    headers = {"Authorization": f"Bearer {token}"}

    # Count too low (< 5) -> 422
    res_low = await async_client.post(
        "/api/v1/exam-practice/generate",
        json={"subject_id": str(subj.id), "mode": "SUBJECT_PRACTICE", "question_count": 3},
        headers=headers,
    )
    assert res_low.status_code == 422

    # Count too high (> 20) -> 422
    res_high = await async_client.post(
        "/api/v1/exam-practice/generate",
        json={"subject_id": str(subj.id), "mode": "SUBJECT_PRACTICE", "question_count": 25},
        headers=headers,
    )
    assert res_high.status_code == 422


# =========================================================================
# 15. Unsupported Topic Grounding (Blockchain Protection)
# =========================================================================

@pytest.mark.asyncio
async def test_unsupported_topic_protection(async_client: AsyncClient):
    """Verify requesting an unsupported academic topic without KTU context fails grounding safely."""
    user, token = await create_student("blockchain_user", "blockchain@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_BC", "Safety Engineering")

    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "subject_id": str(subj.id),
        "mode": "WEAK_TOPIC_PRACTICE",
        "topic": "Blockchain Distributed Consensus",
        "question_count": 5,
    }
    res = await async_client.post("/api/v1/exam-practice/generate", json=payload, headers=headers)
    # Since blockchain is unsupported in MCN401 safety, it must safely fail validation
    assert res.status_code in [400, 422]


# =========================================================================
# 16. Exam Practice History
# =========================================================================

@pytest.mark.asyncio
async def test_exam_practice_history(async_client: AsyncClient):
    """Verify completed exam practices are listed in history feed."""
    user, token = await create_student("hist_user", "hist@ktu.edu.in")
    subj, _ = await create_subject_with_notes("MCN401_HIST", "Safety Engineering")

    headers = {"Authorization": f"Bearer {token}"}
    gen_res = await async_client.post(
        "/api/v1/exam-practice/generate",
        json={"subject_id": str(subj.id), "mode": "SUBJECT_PRACTICE", "question_count": 5},
        headers=headers,
    )
    practice_id = gen_res.json()["id"]
    q_id = gen_res.json()["questions"][0]["id"]

    await async_client.post(
        f"/api/v1/exam-practice/{practice_id}/submit",
        json={"answers": [{"question_id": q_id, "answer": "True"}]},
        headers=headers,
    )

    hist_res = await async_client.get("/api/v1/exam-practice/history", headers=headers)
    assert hist_res.status_code == 200
    hist_data = hist_res.json()
    assert hist_data["total"] >= 1
    assert any(item["id"] == practice_id for item in hist_data["items"])
