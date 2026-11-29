import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.exam_practice import (
    ExamPracticeGenerateRequest,
    ExamPracticeHistoryResponse,
    ExamPracticeResponse,
    ExamPracticeSubjectAvailabilityResponse,
    ExamPracticeSubmitResponse,
    ExamPracticeWeakTopicsResponse,
)
from app.core.rate_limit import rate_limit
from app.schemas.quiz import QuizSubmitRequest, StageAnswerRequest, StageAnswerResponse
from app.services.exam_practice import ExamPracticeService, get_exam_practice_service

logger = logging.getLogger("app.api.v1.exam_practice")


router = APIRouter(prefix="/exam-practice", tags=["KTU Exam Preparation & PYQ Engine"])


@router.post(
    "/generate",
    response_model=ExamPracticeResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate exam practice session",
    description="Generate a practice session grounded strictly in KTU syllabus notes or verified PYQ question papers.",
)
async def generate_exam_practice(
    request: ExamPracticeGenerateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    practice_service: ExamPracticeService = Depends(get_exam_practice_service),
    _rate_limit: None = Depends(rate_limit(max_requests=20, window_seconds=60, endpoint_tag="exam_practice_generate")),
) -> ExamPracticeResponse:
    """Generate a KTU exam practice or PYQ practice session."""
    return await practice_service.generate_exam_practice(request=request, user=user, db=db)


@router.get(
    "/history",
    response_model=ExamPracticeHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get exam practice history",
    description="Retrieve paginated history of past exam practices taken by the student.",
)
async def get_exam_practice_history(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    practice_service: ExamPracticeService = Depends(get_exam_practice_service),
) -> ExamPracticeHistoryResponse:
    """Retrieve exam practice session history."""
    return await practice_service.get_exam_practice_history(user_id=user.id, limit=limit, offset=offset, db=db)


@router.get(
    "/weak-topics",
    response_model=ExamPracticeWeakTopicsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get weak topics for exam practice targeting",
    description="List of weak topics identified from assessment performance for targeted practice.",
)
async def get_weak_topics_for_practice(
    subject_id: Optional[uuid.UUID] = Query(None, description="Optional subject filter"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    practice_service: ExamPracticeService = Depends(get_exam_practice_service),
) -> ExamPracticeWeakTopicsResponse:
    """Retrieve student's weak topics available for exam practice targeting."""
    return await practice_service.get_weak_topics(user=user, db=db, subject_id=subject_id)


@router.get(
    "/subjects/{subject_id}/available",
    response_model=ExamPracticeSubjectAvailabilityResponse,
    status_code=status.HTTP_200_OK,
    summary="Get subject exam material and PYQ availability",
    description="Check available notes, modules, and verified PYQ papers for a KTU subject.",
)
async def get_subject_availability(
    subject_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    practice_service: ExamPracticeService = Depends(get_exam_practice_service),
) -> ExamPracticeSubjectAvailabilityResponse:
    """Check material and PYQ availability for a KTU subject."""
    return await practice_service.get_subject_availability(subject_id=subject_id, user=user, db=db)


@router.get(
    "/{practice_id}",
    response_model=ExamPracticeResponse,
    status_code=status.HTTP_200_OK,
    summary="Get specific exam practice session",
    description="Retrieve student-safe questions for a specific exam practice session.",
)
async def get_exam_practice(
    practice_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    practice_service: ExamPracticeService = Depends(get_exam_practice_service),
) -> ExamPracticeResponse:
    """Retrieve an exam practice session with user ownership enforcement."""
    return await practice_service.get_exam_practice_by_id(practice_id=practice_id, user_id=user.id, db=db)


@router.post(
    "/{practice_id}/stage-answer",
    response_model=StageAnswerResponse,
    status_code=status.HTTP_200_OK,
    summary="Stage and pre-evaluate an exam practice answer in background",
    description="Pre-evaluates answer server-side without leaking the correct answer to accelerate final submission.",
)
async def stage_exam_practice_answer(
    practice_id: uuid.UUID,
    payload: StageAnswerRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    practice_service: ExamPracticeService = Depends(get_exam_practice_service),
) -> StageAnswerResponse:
    """Stage an individual exam practice answer in background."""
    res = await practice_service.quiz_service.stage_answer(
        quiz_id=practice_id,
        question_id=payload.question_id,
        answer=payload.answer,
        user_id=user.id,
        db=db,
    )
    return StageAnswerResponse(question_id=res["question_id"], status=res["status"])


@router.post(
    "/{practice_id}/submit",
    response_model=ExamPracticeSubmitResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit answers for exam practice evaluation",
    description="Grade answers server-side, calculate score/percentage, log learning activity, and return results.",
)
async def submit_exam_practice(
    practice_id: uuid.UUID,
    submission: QuizSubmitRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    practice_service: ExamPracticeService = Depends(get_exam_practice_service),
) -> ExamPracticeSubmitResponse:
    """Submit exam practice answers for grading and feedback."""
    return await practice_service.submit_exam_practice(
        practice_id=practice_id,
        answers=submission.answers,
        user=user,
        db=db,
    )
