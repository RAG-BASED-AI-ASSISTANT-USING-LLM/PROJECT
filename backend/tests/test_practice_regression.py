import json
import uuid
from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.exam_practice import ExamPracticeGenerateRequest
from app.schemas.quiz import QuizSubmitAnswerItem
from app.services.exam_practice import ExamPracticeService
from app.services.progress import progress_service
from app.services.question_quality import QuestionQualityGate


async def create_regression_test_user(prefix: str = "reg_user") -> User:
    async with async_session_factory() as session:
        user = User(
            username=f"{prefix}_{uuid.uuid4().hex[:6]}",
            email=f"{prefix}_{uuid.uuid4().hex[:6]}@ktu.edu.in",
            password_hash="TestPassword123!",
            role="STUDENT",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()
        profile = StudentProfile(
            user_id=user.id,
            branch="CSE",
            active_semester="S7",
            total_points=0,
            current_streak=0,
        )
        session.add(profile)
        await session.commit()
        await session.refresh(user)
        return user


async def create_regression_test_subject(code: str, name: str) -> Subject:
    async with async_session_factory() as session:
        subj = Subject(
            code=code,
            name=name,
            branch="CSE",
            semester="S7",
            description=f"Course syllabus for {name}",
        )
        session.add(subj)
        await session.commit()
        await session.refresh(subj)
        return subj


@pytest.mark.asyncio
async def test_exact_question_count_5_10_20():
    """Verify backend returns exactly 5, 10, or 20 valid questions when requested."""
    user = await create_regression_test_user("cnt_test")
    subj = await create_regression_test_subject(f"CST_{uuid.uuid4().hex[:4].upper()}", "Artificial Intelligence")

    for target_count in [5, 10, 20]:
        mock_retrieval = MagicMock()
        mock_retrieval.search = AsyncMock(
            return_value=[
                {
                    "chunk_id": str(uuid.uuid4()),
                    "content": "A* search evaluates nodes by combining g(n) and h(n). Admissible heuristics never overestimate cost.",
                    "metadata": {"document_title": "AI Lecture Notes", "module": "Module 2"},
                }
            ]
        )
        mock_validator = MagicMock()
        mock_validator.validate.return_value = MagicMock(is_valid=True)

        # Generate target_count + 4 candidates
        candidates = [
            {
                "question_order": i,
                "question_type": "MCQ",
                "concept": f"A* Search Concept {i}",
                "source_excerpt_index": 1,
                "grounding_evidence": "Admissible heuristics never overestimate cost.",
                "question_text": f"Why does admissibility in heuristic function h(n) guarantee optimality in search algorithm variant {i}?",
                "options": ["Never overestimates cost", "Always overestimates cost", "Ignores path cost", "None of these"],
                "correct_answer": "Never overestimates cost",
                "explanation": f"Admissibility ensures optimality in search variant {i}.",
            }
            for i in range(1, target_count + 5)
        ]

        mock_llm = MagicMock()
        mock_llm.generate = AsyncMock(
            return_value=(
                json.dumps({"title": f"A* Search {target_count}", "questions": candidates}),
                "mock-gemini",
            )
        )

        service = ExamPracticeService(
            retrieval_service=mock_retrieval,
            llm_service=mock_llm,
            validator_service=mock_validator,
            quiz_service=MagicMock(),
        )

        async with async_session_factory() as session:
            req = ExamPracticeGenerateRequest(
                subject_id=subj.id,
                mode="MODULE_PRACTICE",
                module="Module 2",
                question_count=target_count,
            )
            res = await service.generate_exam_practice(request=req, user=user, db=session)

            assert len(res.questions) == target_count
            assert res.question_count == target_count
            # Verify each question has possible_points populated
            for q in res.questions:
                assert q.possible_points is not None
                assert q.possible_points >= 1
            # Verify total possible points sum to session pool (25 for EXAM_PRACTICE)
            total_possible = sum(q.possible_points for q in res.questions)
            assert total_possible == 25


@pytest.mark.asyncio
async def test_replenishment_loop_replaces_rejected_questions():
    """Verify quality gate rejections trigger targeted replenishment to return exact requested count."""
    user = await create_regression_test_user("regen_test")
    subj = await create_regression_test_subject(f"CST_{uuid.uuid4().hex[:4].upper()}", "Artificial Intelligence")

    mock_retrieval = MagicMock()
    mock_retrieval.search = AsyncMock(
        return_value=[
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "Heuristic search uses evaluation function f(n) = g(n) + h(n).",
                "metadata": {"document_title": "AI Notes", "module": "Module 1"},
            }
        ]
    )
    mock_validator = MagicMock()
    mock_validator.validate.return_value = MagicMock(is_valid=True)

    # Initial batch: 5 candidates, but 2 are BAD metadata questions
    initial_candidates = [
        {
            "question_order": 1,
            "question_type": "MCQ",
            "concept": "Heuristic Search",
            "question_text": "How does the evaluation function f(n) = g(n) + h(n) guide search in A* algorithms?",
            "options": ["Combines path cost and heuristic", "Only uses path cost", "Only uses heuristic", "Ignores cost"],
            "correct_answer": "Combines path cost and heuristic",
            "explanation": "f(n) estimates total cost through n.",
        },
        {
            "question_order": 2,
            "question_type": "MCQ",
            "concept": "Textbook Author Metadata",
            "question_text": "Who are the authors of the prescribed textbook Artificial Intelligence: A Modern Approach?",
            "options": ["Stuart Russell and Peter Norvig", "Andrew Ng", "Alan Turing", "Geoffrey Hinton"],
            "correct_answer": "Stuart Russell and Peter Norvig",
            "explanation": "Russell and Norvig wrote the textbook.",
        },
        {
            "question_order": 3,
            "question_type": "MCQ",
            "concept": "Greedy Best First",
            "question_text": "Which property distinguishes greedy best-first search from uniform-cost search?",
            "options": ["Uses only h(n)", "Uses only g(n)", "Uses both", "Uses neither"],
            "correct_answer": "Uses only h(n)",
            "explanation": "Greedy best-first search expands the node closest to goal.",
        },
        {
            "question_order": 4,
            "question_type": "MCQ",
            "concept": "Curriculum Metadata",
            "question_text": "In the structural breakdown of course materials, what typically follows immediately after Course Outcomes?",
            "options": ["Program Outcomes", "Course Modules", "Evaluation Scheme", "References"],
            "correct_answer": "Program Outcomes",
            "explanation": "Course materials outline syllabus structure.",
        },
        {
            "question_order": 5,
            "question_type": "MCQ",
            "concept": "Admissibility",
            "question_text": "Why must an admissible heuristic never overestimate the cost to reach the goal node?",
            "options": ["To guarantee optimal solution", "To reduce memory", "To stop infinite loops", "None of these"],
            "correct_answer": "To guarantee optimal solution",
            "explanation": "Admissibility guarantees optimality.",
        },
    ]

    # Replenishment batch: 2 valid candidates
    replacement_candidates = [
        {
            "question_order": 1,
            "question_type": "MCQ",
            "concept": "Consistent Heuristic",
            "question_text": "What condition must a heuristic satisfy to be considered monotonic or consistent?",
            "options": ["h(n) <= c(n,a,n') + h(n')", "h(n) >= c(n,a,n')", "h(n) == 0", "h(n) > 1"],
            "correct_answer": "h(n) <= c(n,a,n') + h(n')",
            "explanation": "Triangle inequality condition defines consistency.",
        },
        {
            "question_order": 2,
            "question_type": "MCQ",
            "concept": "Iterative Deepening A*",
            "question_text": "How does IDA* reduce memory consumption compared to standard A* graph search?",
            "options": ["Uses depth-first cutoff bounds", "Stores all open nodes", "Caches visited states", "Uses BFS"],
            "correct_answer": "Uses depth-first cutoff bounds",
            "explanation": "IDA* performs DFS with f-cost limits.",
        },
    ]

    mock_llm = MagicMock()
    mock_llm.generate = AsyncMock(
        side_effect=[
            (json.dumps({"title": "Initial", "questions": initial_candidates}), "mock-gemini"),
            (json.dumps({"title": "Replenished", "questions": replacement_candidates}), "mock-gemini"),
        ]
    )

    service = ExamPracticeService(
        retrieval_service=mock_retrieval,
        llm_service=mock_llm,
        validator_service=mock_validator,
        quiz_service=MagicMock(),
    )

    async with async_session_factory() as session:
        req = ExamPracticeGenerateRequest(
            subject_id=subj.id,
            mode="MODULE_PRACTICE",
            module="Module 1",
            question_count=5,
        )
        res = await service.generate_exam_practice(request=req, user=user, db=session)

        # Must return exactly 5 valid questions
        assert len(res.questions) == 5
        assert res.question_count == 5
        # Verify bad metadata questions were filtered out
        for q in res.questions:
            assert "authors of the prescribed textbook" not in q.question_text.lower()
            assert "structural breakdown" not in q.question_text.lower()


@pytest.mark.asyncio
async def test_insufficient_source_material_controlled_error():
    """Verify backend raises controlled HTTP 400 when insufficient grounded questions exist."""
    user = await create_regression_test_user("insuff_test")
    subj = await create_regression_test_subject(f"CET_{uuid.uuid4().hex[:4].upper()}", "Environmental Impact Assessment")

    mock_retrieval = MagicMock()
    mock_retrieval.search = AsyncMock(
        return_value=[
            {
                "chunk_id": str(uuid.uuid4()),
                "content": "EIA screening determines whether a project requires environmental assessment.",
                "metadata": {"document_title": "EIA Manual", "module": "Module 1"},
            }
        ]
    )
    mock_validator = MagicMock()
    mock_validator.validate.return_value = MagicMock(is_valid=True)

    # Return only 2 valid questions on every call (requesting 10)
    sparse_candidates = [
        {
            "question_order": 1,
            "question_type": "MCQ",
            "concept": "EIA Screening",
            "question_text": "What is the primary role of screening in the Environmental Impact Assessment process?",
            "options": ["Determines need for EIA", "Approves funding", "Selects site", "None"],
            "correct_answer": "Determines need for EIA",
            "explanation": "Screening decides whether full EIA is necessary.",
        },
        {
            "question_order": 2,
            "question_type": "MCQ",
            "concept": "EIA Scoping",
            "question_text": "Which activity defines the terms of reference and significant impacts during EIA scoping?",
            "options": ["Identifying key issues", "Project financing", "Tax assessment", "Procurement"],
            "correct_answer": "Identifying key issues",
            "explanation": "Scoping defines key impacts to investigate.",
        },
    ]

    mock_llm = MagicMock()
    mock_llm.generate = AsyncMock(
        return_value=(
            json.dumps({"title": "Sparse EIA", "questions": sparse_candidates}),
            "mock-gemini",
        )
    )

    service = ExamPracticeService(
        retrieval_service=mock_retrieval,
        llm_service=mock_llm,
        validator_service=mock_validator,
        quiz_service=MagicMock(),
    )

    async with async_session_factory() as session:
        req = ExamPracticeGenerateRequest(
            subject_id=subj.id,
            mode="MODULE_PRACTICE",
            module="Module 1",
            question_count=10,
        )
        with pytest.raises(HTTPException) as exc_info:
            await service.generate_exam_practice(request=req, user=user, db=session)

        assert exc_info.value.status_code == 400
        assert "Only" in exc_info.value.detail
        assert "grounded questions could be generated" in exc_info.value.detail


@pytest.mark.asyncio
async def test_practice_attempt_contributes_to_weak_topic_evidence():
    """Verify that completed practice sessions contribute assessment evidence to weak topics pipeline."""
    user = await create_regression_test_user("weak_evid_test")
    subj = await create_regression_test_subject(f"CST_{uuid.uuid4().hex[:4].upper()}", "Web Programming")

    async with async_session_factory() as session:
        # Create Practice session
        practice_quiz = Quiz(
            id=uuid.uuid4(),
            user_id=user.id,
            subject_id=subj.id,
            title="Practice: Web Sockets & State",
            description="Testing WebSocket protocols and state management",
            module="Module 3",
            topic="Exam Practice",  # Generic session topic
            quiz_type="EXAM_PRACTICE",
            status="PENDING",
            question_count=3,
            estimated_minutes=10,
            metadata_json={"mode": "SUBJECT_PRACTICE"},
        )
        session.add(practice_quiz)
        await session.flush()

        # Question 1: WebSocket Handshake (Student misses)
        q1 = QuizQuestion(
            id=uuid.uuid4(),
            quiz_id=practice_quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="Which HTTP status code is returned during a successful WebSocket handshake?",
            options_json=["101 Switching Protocols", "200 OK", "301 Moved", "500 Error"],
            correct_answer="101 Switching Protocols",
            explanation="HTTP 101 switches protocol to websocket.",
            module="Module 3",
            topic="WebSocket Handshake Protocol",
            metadata_json={"possible_points": 2},
        )
        # Question 2: WebSocket Handshake (Student misses again -> 2 evaluations)
        q2 = QuizQuestion(
            id=uuid.uuid4(),
            quiz_id=practice_quiz.id,
            question_order=2,
            question_type="MCQ",
            question_text="What header is sent by client to request upgrade in WebSocket handshake?",
            options_json=["Upgrade: websocket", "Connection: keep-alive", "Host: ws", "Accept: text"],
            correct_answer="Upgrade: websocket",
            explanation="Upgrade header initiates protocol transition.",
            module="Module 3",
            topic="WebSocket Handshake Protocol",
            metadata_json={"possible_points": 2},
        )
        # Question 3: PHP Sessions (Student answers correctly -> 1 evaluation, 100%)
        q3 = QuizQuestion(
            id=uuid.uuid4(),
            quiz_id=practice_quiz.id,
            question_order=3,
            question_type="MCQ",
            question_text="Which PHP function initiates a user session?",
            options_json=["session_start()", "start_session()", "init_session()", "open_session()"],
            correct_answer="session_start()",
            explanation="session_start() initializes session data.",
            module="Module 3",
            topic="PHP Session Management",
            metadata_json={"possible_points": 2},
        )
        session.add_all([q1, q2, q3])
        await session.flush()

        # Submit practice through exam_practice_service
        service = ExamPracticeService()
        submit_answers = [
            QuizSubmitAnswerItem(question_id=q1.id, answer="200 OK"),      # Incorrect (0%)
            QuizSubmitAnswerItem(question_id=q2.id, answer="Host: ws"),     # Incorrect (0%)
            QuizSubmitAnswerItem(question_id=q3.id, answer="session_start()"), # Correct (100%)
        ]
        submit_res = await service.submit_exam_practice(
            practice_id=practice_quiz.id,
            answers=submit_answers,
            user=user,
            db=session,
        )

        assert submit_res.score == 1.0
        assert submit_res.total_questions == 3
        # Check that individual question results return possible_points and earned_points
        for res_item in submit_res.results:
            assert res_item.possible_points == 2
            if res_item.is_correct:
                assert res_item.earned_points == 2
            else:
                assert res_item.earned_points == 0

        # Now verify weak-topics evidence calculation
        weak_res = await progress_service.get_weak_topics(user, session, bypass_cache=True)

        weak_topic_names = [wt.topic for wt in weak_res.items]
        # WebSocket Handshake Protocol has 2 evaluated questions with 0% score -> MUST BE IDENTIFIED AS WEAK
        assert any("websocket handshake" in name.lower() for name in weak_topic_names)

        # PHP Session Management has 1 evaluation with 100% -> MUST NOT be in weak topics
        assert not any("php session" in name.lower() for name in weak_topic_names)


@pytest.mark.asyncio
async def test_multi_subject_dynamic_quality_gate():
    """Verify that QuestionQualityGate dynamically screens questions across all 4 target KTU subjects."""
    subjects_to_test = [
        ("CST401", "Artificial Intelligence"),
        ("CET415", "Environmental Impact Assessment"),
        ("CST463", "Web Programming"),
        ("MCN401", "Industrial Safety Engineering"),
    ]

    for code, name in subjects_to_test:
        bad_questions = [
            {
                "question_text": f"Who are the authors of the prescribed textbook for {name}?",
                "options": ["Author 1", "Author 2", "Author 3", "Author 4"],
                "correct_answer": "Author 1",
            },
            {
                "question_text": f"Which organization defines the abstract POs referenced in {code}?",
                "options": ["NBA", "NAAC", "AICTE", "KTU"],
                "correct_answer": "NBA",
            },
            {
                "question_text": f"In the structural breakdown of the course materials for {code}, what typically follows immediately after the Course Outcomes?",
                "options": ["Program Outcomes", "Module 1", "Books", "Scheme"],
                "correct_answer": "Program Outcomes",
            },
            {
                "question_text": f"What is the subject code of {name}?",
                "options": [code, "CS100", "ME200", "EC300"],
                "correct_answer": code,
            },
            {
                "question_text": f"What topics are included in Module 1 of {code}?",
                "options": ["Topic A", "Topic B", "Topic C", "Topic D"],
                "correct_answer": "Topic A",
            },
        ]

        valid, rejected = QuestionQualityGate.filter_questions(
            questions=bad_questions,
            subject_code=code,
            subject_name=name,
            module="Module 1",
            retrieved_text="Academic technical definitions and principles.",
        )

        # All 5 bad questions MUST be rejected across all subjects
        assert len(valid) == 0
        assert len(rejected) == 5
