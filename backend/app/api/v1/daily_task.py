import uuid
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models.daily_task import DailyTask
from app.db.models.user import User
from app.db.session import get_db

from app.schemas.daily_task import (
    DailyTaskActionResponse,
    DailyTaskGenerateResponse,
    DailyTaskListResponse,
    DailyTaskResponse,
    DailyTaskVerificationAnswer,
    DailyTaskVerificationQuestion,
    DailyTaskVerificationQuizResponse,
    DailyTaskVerificationResult,
    DailyTaskVerificationSubmitRequest,
)
from app.core.rate_limit import rate_limit
from app.schemas.quiz import StageAnswerRequest, StageAnswerResponse
from app.services.daily_task import (
    DailyTaskService,
    get_daily_task_service,
)


router = APIRouter(prefix="/daily-tasks", tags=["Personalized Daily Tasks"])


@router.post(
    "/generate",
    response_model=DailyTaskGenerateResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate personalized AI daily study task",
    description="Generates or retrieves today's grounded KTU study task based on recent student learning history.",
)
async def generate_daily_task_endpoint(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    task_service: DailyTaskService = Depends(get_daily_task_service),
    _rate_limit: None = Depends(rate_limit(max_requests=20, window_seconds=60, endpoint_tag="daily_task_generate")),
) -> DailyTaskGenerateResponse:
    """Generate today's task or return existing task enforcing one-task-per-day rule."""
    task, message, already_existed = await task_service.generate_daily_task(
        user=current_user,
        db=db,
    )
    if not task and not already_existed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=message,
        )

    return DailyTaskGenerateResponse(
        task=task_service.to_response(task) if task else None,
        message=message,
        already_existed=already_existed,
    )


@router.get(
    "/today",
    response_model=DailyTaskResponse,
    status_code=status.HTTP_200_OK,
    summary="Get today's active daily task",
    description="Retrieve the current student's daily task scheduled for today.",
)
async def get_today_task_endpoint(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    task_service: DailyTaskService = Depends(get_daily_task_service),
) -> DailyTaskResponse:
    """Fetch today's active task ensuring strict user isolation."""
    task = await task_service.get_today_task(user_id=current_user.id, db=db)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No daily task found for today.",
        )
    return task_service.to_response(task)


@router.get(
    "",
    response_model=DailyTaskListResponse,
    status_code=status.HTTP_200_OK,
    summary="Get daily task history (paginated)",
    description="Retrieve historical daily tasks for the authenticated student.",
)
async def get_daily_tasks_endpoint(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status (PENDING, COMPLETED, SKIPPED)"),
    limit: int = Query(20, ge=1, le=100, description="Items per page"),
    offset: int = Query(0, ge=0, description="Page offset"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    task_service: DailyTaskService = Depends(get_daily_task_service),
) -> DailyTaskListResponse:
    """Fetch paginated daily tasks strictly isolated to the authenticated student."""
    tasks, total = await task_service.get_recent_tasks(
        user_id=current_user.id,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
        db=db,
    )
    return DailyTaskListResponse(
        items=[task_service.to_response(t) for t in tasks],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{task_id}/verification/generate",
    response_model=DailyTaskVerificationQuizResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate daily task verification quiz",
    description="Generates or retrieves 5-question curriculum-grounded verification test for this specific task.",
)
async def generate_daily_task_verification_endpoint(
    task_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    task_service: DailyTaskService = Depends(get_daily_task_service),
    _rate_limit: None = Depends(rate_limit(max_requests=15, window_seconds=60, endpoint_tag="daily_task_verify_generate")),
) -> DailyTaskVerificationQuizResponse:
    """Generate verification quiz without leaking answers."""
    quiz, message = await task_service.generate_verification_quiz(
        task_id=task_id,
        user=current_user,
        db=db,
    )
    if not quiz:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=message,
        )

    q_items = [
        DailyTaskVerificationQuestion(
            id=q.id,
            question_order=q.question_order,
            question_type=q.question_type,
            question_text=q.question_text,
            options=q.options_json if q.question_type.upper() in ("MCQ", "TRUE_FALSE") else None,
        )
        for q in sorted(quiz.questions, key=lambda x: x.question_order)
    ]

    return DailyTaskVerificationQuizResponse(
        quiz_id=quiz.id,
        task_id=task_id,
        title=quiz.title,
        description=quiz.description,
        question_count=len(q_items),
        estimated_minutes=quiz.estimated_minutes,
        questions=q_items,
        message=message,
    )


@router.post(
    "/{task_id}/verification/stage-answer",
    response_model=StageAnswerResponse,
    status_code=status.HTTP_200_OK,
    summary="Stage and pre-evaluate a daily task verification answer in background",
    description="Pre-evaluates answer server-side without leaking the correct answer to accelerate final submission.",
)
async def stage_daily_task_verification_answer_endpoint(
    task_id: uuid.UUID,
    payload: StageAnswerRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    task_service: DailyTaskService = Depends(get_daily_task_service),
) -> StageAnswerResponse:
    """Stage an individual daily task verification answer in background."""
    # Lookup task to get verification quiz_id
    stmt = select(DailyTask).where(DailyTask.id == task_id, DailyTask.user_id == current_user.id)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Daily task not found.")
    meta = dict(task.metadata_json or {})
    quiz_id_str = meta.get("verification_quiz_id")
    if not quiz_id_str:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification quiz not found.")

    res = await task_service.quiz_service.stage_answer(
        quiz_id=uuid.UUID(str(quiz_id_str)),
        question_id=payload.question_id,
        answer=payload.answer,
        user_id=current_user.id,
        db=db,
    )
    return StageAnswerResponse(question_id=res["question_id"], status=res["status"])


@router.post(
    "/{task_id}/verification/submit",
    response_model=DailyTaskVerificationResult,
    status_code=status.HTTP_200_OK,
    summary="Submit daily task verification test answers",
    description="Evaluates verification test answers. Passing (>=70%) completes task and awards points.",
)
async def submit_daily_task_verification_endpoint(
    task_id: uuid.UUID,
    payload: DailyTaskVerificationSubmitRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    task_service: DailyTaskService = Depends(get_daily_task_service),
    _rate_limit: None = Depends(rate_limit(max_requests=20, window_seconds=60, endpoint_tag="daily_task_verify_submit")),
) -> DailyTaskVerificationResult:
    """Evaluate verification answers, mark task COMPLETED if passed, or require review if failed."""
    return await task_service.submit_verification_quiz(
        task_id=task_id,
        answers=payload.answers,
        user=current_user,
        db=db,
    )


@router.post(
    "/{task_id}/complete",
    response_model=DailyTaskActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Mark daily task as completed",
    description="Transitions task to COMPLETED and creates a TASK_COMPLETED learning activity record.",
)
async def complete_daily_task_endpoint(
    task_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    task_service: DailyTaskService = Depends(get_daily_task_service),
) -> DailyTaskActionResponse:
    """Complete daily task enforcing student ownership, verification pass requirement, and recording learning event."""
    task = await task_service.complete_task(
        task_id=task_id,
        user_id=current_user.id,
        db=db,
    )
    return DailyTaskActionResponse(
        task=task_service.to_response(task),
        message="Daily task successfully marked as completed.",
    )


@router.post(
    "/{task_id}/skip",
    response_model=DailyTaskActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Skip daily task",
    description="Transitions daily task to SKIPPED without awarding completion credit.",
)
async def skip_daily_task_endpoint(
    task_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    task_service: DailyTaskService = Depends(get_daily_task_service),
) -> DailyTaskActionResponse:
    """Skip daily task enforcing student ownership."""
    task = await task_service.skip_task(
        task_id=task_id,
        user_id=current_user.id,
        db=db,
    )
    return DailyTaskActionResponse(
        task=task_service.to_response(task),
        message="Daily task marked as skipped.",
    )

