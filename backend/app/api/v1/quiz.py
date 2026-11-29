import logging
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models.quiz import Quiz
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.quiz import (
    QuizGenerateResponse,
    QuizHistoryItemResponse,
    QuizHistoryResponse,
    QuizQuestionResponse,
    QuizQuestionResultResponse,
    QuizResponse,
    QuizSubmitRequest,
    QuizSubmitResponse,
    StageAnswerRequest,
    StageAnswerResponse,
)
from app.core.rate_limit import rate_limit
from app.services.quiz import QuizService, get_quiz_service


logger = logging.getLogger("app.api.v1.quiz")

router = APIRouter(prefix="/quizzes", tags=["Knowledge Checks / Quizzes"])


def _to_student_safe_quiz(quiz: Quiz) -> QuizResponse:
    """Format Quiz into a student-safe response hiding correct answers and internal metadata."""
    sorted_questions = sorted(quiz.questions, key=lambda q: q.question_order)
    return QuizResponse(
        id=quiz.id,
        title=quiz.title,
        description=quiz.description,
        subject_code=quiz.subject.code if quiz.subject else None,
        subject_name=quiz.subject.name if quiz.subject else None,
        module=quiz.module,
        topic=quiz.topic,
        status=quiz.status,
        question_count=quiz.question_count,
        estimated_minutes=quiz.estimated_minutes,
        created_at=quiz.created_at,
        completed_at=quiz.completed_at,
        questions=[
            QuizQuestionResponse(
                id=q.id,
                question_order=q.question_order,
                question_type=q.question_type,
                question_text=q.question_text,
                options=q.options_json,
                module=q.module,
                topic=q.topic,
            )
            for q in sorted_questions
        ],
    )


@router.post(
    "/generate",
    response_model=QuizGenerateResponse,
    summary="Generate today's personalized AI knowledge check",
    description="Generates or retrieves today's AI knowledge check grounded in the student's learning history and KTU syllabus.",
)
async def generate_quiz(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    quiz_service: QuizService = Depends(get_quiz_service),
    _rate_limit: None = Depends(rate_limit(max_requests=20, window_seconds=60, endpoint_tag="quiz_generate")),
) -> QuizGenerateResponse:
    """Generate or retrieve today's knowledge check."""
    quiz, message, already_existed = await quiz_service.generate_quiz(user=user, db=db)
    if not quiz:
        return QuizGenerateResponse(
            quiz=None,
            message=message,
            already_existed=False,
        )

    return QuizGenerateResponse(
        quiz=_to_student_safe_quiz(quiz),
        message=message,
        already_existed=already_existed,
    )


@router.get(
    "/today",
    response_model=Optional[QuizResponse],
    summary="Get today's active knowledge check",
    description="Retrieves the current active knowledge check for today for the authenticated student.",
)
async def get_today_quiz(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    quiz_service: QuizService = Depends(get_quiz_service),
) -> Optional[QuizResponse]:
    """Retrieve today's active quiz if one exists."""
    quiz = await quiz_service.get_today_quiz(user_id=user.id, db=db)
    if not quiz:
        return None
    return _to_student_safe_quiz(quiz)


@router.get(
    "/history",
    response_model=QuizHistoryResponse,
    summary="Get student's quiz history",
    description="Retrieves paginated past knowledge checks taken by the authenticated student.",
)
async def get_quiz_history(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    quiz_service: QuizService = Depends(get_quiz_service),
) -> QuizHistoryResponse:
    """Retrieve paginated quiz history."""
    quizzes, total = await quiz_service.get_quiz_history(
        user_id=user.id,
        limit=limit,
        offset=offset,
        db=db,
    )

    items: List[QuizHistoryItemResponse] = []
    for q in quizzes:
        score = None
        percentage = None
        if q.attempts:
            latest_attempt = q.attempts[0]
            score = latest_attempt.score
            percentage = latest_attempt.percentage

        items.append(
            QuizHistoryItemResponse(
                id=q.id,
                title=q.title,
                subject_code=q.subject.code if q.subject else None,
                module=q.module,
                topic=q.topic,
                status=q.status,
                question_count=q.question_count,
                score=score,
                percentage=percentage,
                created_at=q.created_at,
                completed_at=q.completed_at,
            )
        )

    return QuizHistoryResponse(
        items=items,
        total=total,
    )


@router.get(
    "/{quiz_id}",
    response_model=QuizResponse,
    summary="Get specific knowledge check",
    description="Retrieves a specific knowledge check strictly scoped to the authenticated student.",
)
async def get_quiz(
    quiz_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    quiz_service: QuizService = Depends(get_quiz_service),
) -> QuizResponse:
    """Retrieve a specific quiz ensuring user isolation."""
    quiz = await quiz_service.get_quiz_by_id(quiz_id=quiz_id, user_id=user.id, db=db)
    return _to_student_safe_quiz(quiz)


@router.post(
    "/{quiz_id}/stage-answer",
    response_model=StageAnswerResponse,
    summary="Stage and pre-evaluate a student's answer in background",
    description="Pre-evaluates answer server-side without leaking the correct answer to accelerate final submission.",
)
async def stage_quiz_answer(
    quiz_id: uuid.UUID,
    payload: StageAnswerRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    quiz_service: QuizService = Depends(get_quiz_service),
) -> StageAnswerResponse:
    """Stage an individual question answer in background."""
    res = await quiz_service.stage_answer(
        quiz_id=quiz_id,
        question_id=payload.question_id,
        answer=payload.answer,
        user_id=user.id,
        db=db,
    )
    return StageAnswerResponse(question_id=res["question_id"], status=res["status"])


@router.post(
    "/{quiz_id}/submit",
    response_model=QuizSubmitResponse,
    summary="Submit answers and evaluate knowledge check",
    description="Evaluates student answers via deterministic and LLM grading, calculates server-side score, and logs learning progress.",
)
async def submit_quiz(
    quiz_id: uuid.UUID,
    submission: QuizSubmitRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    quiz_service: QuizService = Depends(get_quiz_service),
) -> QuizSubmitResponse:
    """Submit answers for grading and receive score, feedback, and explanation."""
    attempt, results, weak_topics = await quiz_service.submit_quiz(
        quiz_id=quiz_id,
        answers=submission.answers,
        user=user,
        db=db,
    )

    formatted_results = [
        QuizQuestionResultResponse(
            question_id=item["question"].id,
            question_order=item["question"].question_order,
            question_type=item["question"].question_type,
            question_text=item["question"].question_text,
            student_answer=item["student_answer"],
            correct_answer=item["correct_answer"],
            is_correct=item["is_correct"],
            score=item["score"],
            feedback=item["feedback"],
            explanation=item["explanation"],
            possible_points=item.get("possible_points", 4),
            earned_points=item.get("earned_points", 0),
        )
        for item in results
    ]

    gam_meta = (attempt.metadata_json or {}).get("gamification") or {}

    return QuizSubmitResponse(
        attempt_id=attempt.id,
        quiz_id=quiz_id,
        score=attempt.score,
        total_questions=attempt.total_questions,
        correct_answers=attempt.correct_answers,
        percentage=attempt.percentage,
        results=formatted_results,
        weak_topics=weak_topics,
        message=f"Evaluation complete. You scored {attempt.score}/{attempt.total_questions} ({attempt.percentage}%).",
        earned_points=gam_meta.get("earned_points", 0),
        streak_bonus=gam_meta.get("streak_bonus", 0),
        new_streak=gam_meta.get("new_streak", 0),
        updated_total_points=gam_meta.get("updated_total_points", 0),
        newly_unlocked_badges=gam_meta.get("newly_unlocked_badges", []),
    )
