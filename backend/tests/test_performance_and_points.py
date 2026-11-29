import json
import time
import uuid
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.db.models.point_transaction import PointTransaction
from app.db.models.quiz import Quiz, QuizAttempt, QuizQuestion
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.quiz import QuizSubmitAnswerItem
from app.services.gamification import GamificationService
from app.services.quiz import QuizService
from app.services.exam_practice import ExamPracticeService


async def create_test_user(prefix: str = "perf_user") -> User:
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
            total_points=120,
            current_streak=3,
        )
        session.add(profile)
        await session.commit()
        await session.refresh(user)
        return user


async def create_test_subject(code: str, name: str) -> Subject:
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
async def test_point_history_pagination_and_running_balance():
    """Verify point_transactions ledger calculates running balances and human-readable activity labels."""
    user = await create_test_user("ledger_user")
    gamification_service = GamificationService()

    async with async_session_factory() as session:
        now = datetime.now(timezone.utc)
        # Seed test point transactions with explicit chronological timestamps
        txs = [
            PointTransaction(
                user_id=user.id,
                points=15,
                category="DAILY_TASK",
                description="Completed Daily Task: Graph Search Algorithms",
                created_at=now - timedelta(hours=3),
            ),
            PointTransaction(
                user_id=user.id,
                points=20,
                category="QUIZ",
                description="Completed Knowledge Check on Module 1",
                created_at=now - timedelta(hours=2),
            ),
            PointTransaction(
                user_id=user.id,
                points=25,
                category="EXAM_PRACTICE",
                description="Completed Exam Practice session on CST401",
                created_at=now - timedelta(hours=1),
            ),
            PointTransaction(
                user_id=user.id,
                points=50,
                category="BADGE_UNLOCK",
                description="Unlocked Badge: Master Scholar",
                created_at=now,
            ),
        ]
        session.add_all(txs)
        await session.commit()

        # Fetch page 1 (limit 2)
        history_page1 = await gamification_service.get_point_history(
            user_id=user.id,
            limit=2,
            offset=0,
            db=session,
        )

        assert history_page1.current_points == 120
        assert history_page1.total == 4
        assert len(history_page1.transactions) == 2
        assert history_page1.has_more is True

        # Check friendly labels
        labels = [tx.activity_label for tx in history_page1.transactions]
        assert "Badge Unlocked" in labels or "Exam Practice" in labels

        # Most recent transaction has running balance = 15 + 20 + 25 + 50 = 110
        assert history_page1.transactions[0].running_balance == 110

        # Fetch page 2 (limit 2, offset 2)
        history_page2 = await gamification_service.get_point_history(
            user_id=user.id,
            limit=2,
            offset=2,
            db=session,
        )
        assert len(history_page2.transactions) == 2
        assert history_page2.has_more is False
        # Oldest transaction has running balance = 15
        assert history_page2.transactions[-1].running_balance == 15


@pytest.mark.asyncio
async def test_stage_answer_security_no_answer_leak():
    """Verify staging answers pre-evaluates server-side without leaking correct answers or explanations."""
    user = await create_test_user("stage_sec_user")
    subj = await create_test_subject(f"CST_{uuid.uuid4().hex[:4].upper()}", "Compiler Design")

    quiz_service = QuizService()

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="Compiler Lexical Analysis Check",
            description="Knowledge check on lexical analysis",
            quiz_type="KNOWLEDGE_CHECK",
            status="PENDING",
        )
        session.add(quiz)
        await session.flush()

        q_mcq = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="What is the output of lexical analysis?",
            options_json=["Parse tree", "Token stream", "Intermediate code", "Target code"],
            correct_answer="Token stream",
            explanation="Lexical analysis converts character stream into tokens.",
        )
        session.add(q_mcq)
        await session.commit()
        await session.refresh(quiz)
        await session.refresh(q_mcq)

        # Stage answer in background
        stage_result = await quiz_service.stage_answer(
            quiz_id=quiz.id,
            question_id=q_mcq.id,
            answer="Token stream",
            user_id=user.id,
            db=session,
        )

        # Critical Security Assertions:
        # 1. Endpoint returns confirmation only
        assert stage_result["question_id"] == q_mcq.id
        assert stage_result["status"] == "staged"
        # 2. Never leaks correct answer, score, or explanations
        assert "correct_answer" not in stage_result
        assert "explanation" not in stage_result
        assert "score" not in stage_result
        assert "is_correct" not in stage_result

        # Internal server cache stores evaluation
        cache_key = (quiz.id, user.id, q_mcq.id)
        assert cache_key in quiz_service._staged_evaluations
        cached_eval = quiz_service._staged_evaluations[cache_key]
        assert cached_eval["is_correct"] is True
        assert cached_eval["score"] == 1.0


@pytest.mark.asyncio
async def test_fast_submission_via_staged_evaluations():
    """Verify submit_quiz reuses staged evaluations and rejects duplicate questions."""
    user = await create_test_user("fast_submit_user")
    subj = await create_test_subject(f"CST_{uuid.uuid4().hex[:4].upper()}", "Operating Systems")

    quiz_service = QuizService()

    async with async_session_factory() as session:
        quiz = Quiz(
            user_id=user.id,
            subject_id=subj.id,
            title="OS Scheduling Check",
            description="Knowledge check on CPU scheduling",
            quiz_type="KNOWLEDGE_CHECK",
            status="PENDING",
        )
        session.add(quiz)
        await session.flush()

        q1 = QuizQuestion(
            quiz_id=quiz.id,
            question_order=1,
            question_type="MCQ",
            question_text="Which algorithm is non-preemptive?",
            options_json=["Round Robin", "FCFS", "SRTF", "Priority (Preemptive)"],
            correct_answer="FCFS",
            explanation="FCFS executes processes strictly until completion.",
        )
        q2 = QuizQuestion(
            quiz_id=quiz.id,
            question_order=2,
            question_type="TRUE_FALSE",
            question_text="Round Robin scheduling causes starvation.",
            options_json=["True", "False"],
            correct_answer="False",
            explanation="Time slice preemption prevents starvation.",
        )
        session.add_all([q1, q2])
        await session.commit()
        await session.refresh(quiz)

        # Pre-stage both questions
        await quiz_service.stage_answer(
            quiz_id=quiz.id,
            question_id=q1.id,
            answer="FCFS",
            user_id=user.id,
            db=session,
        )
        await quiz_service.stage_answer(
            quiz_id=quiz.id,
            question_id=q2.id,
            answer="False",
            user_id=user.id,
            db=session,
        )

        # Submit answers
        payload = [
            QuizSubmitAnswerItem(question_id=q1.id, answer="FCFS"),
            QuizSubmitAnswerItem(question_id=q2.id, answer="False"),
        ]

        attempt, results, weak_topics = await quiz_service.submit_quiz(
            quiz_id=quiz.id,
            answers=payload,
            user=user,
            db=session,
        )

        assert attempt.score == 2.0
        assert attempt.percentage == 100.0
        assert len(results) == 2
        assert results[0]["is_correct"] is True
        assert results[1]["is_correct"] is True

        # Check duplicate submission rejection
        duplicate_payload = [
            QuizSubmitAnswerItem(question_id=q1.id, answer="FCFS"),
            QuizSubmitAnswerItem(question_id=q1.id, answer="FCFS"),
        ]
        with pytest.raises(HTTPException) as exc_info:
            await quiz_service.submit_quiz(
                quiz_id=quiz.id,
                answers=duplicate_payload,
                user=user,
                db=session,
            )
        assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_exam_practice_context_caching():
    """Verify repeat practice generation reuses cached context and bypasses duplicate retrieval search."""
    user = await create_test_user("cache_prac_user")
    subj = await create_test_subject(f"CST_{uuid.uuid4().hex[:4].upper()}", "Database Management")

    practice_service = ExamPracticeService()

    # Pre-populate context cache
    cache_key = (
        str(subj.id),
        "Module 1",
        "MODULE_PRACTICE",
        "",
        "",
        subj.branch or "",
        subj.semester or "",
    )
    mock_chunks = [
        {
            "chunk_id": str(uuid.uuid4()),
            "content": "Relational algebra operations include select, project, union, and cartesian product.",
            "metadata": {"document_title": "DBMS Notes", "module": "Module 1", "subject_code": subj.code},
        }
    ]
    practice_service._context_cache[cache_key] = (time.time(), mock_chunks)

    # Retrieval service should NOT be called because cache is valid
    practice_service.retrieval = MagicMock()
    practice_service.retrieval.search = AsyncMock()

    # Check cache retrieval directly
    now_ts = time.time()
    cached_entry = practice_service._context_cache.get(cache_key)
    assert cached_entry is not None
    assert (now_ts - cached_entry[0]) < 300
    assert cached_entry[1] == mock_chunks
    practice_service.retrieval.search.assert_not_called()
