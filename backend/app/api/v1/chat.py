import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.chat import (
    ChatMessageResponse,
    ChatRequest,
    ChatResponse,
    ChatSessionDetailResponse,
    ChatSessionListResponse,
    ChatSessionResponse,
)
from app.core.rate_limit import rate_limit
from app.services.chat import ChatService, get_chat_service

router = APIRouter(prefix="/chat", tags=["Academic Assistant Chat"])


@router.post(
    "",
    response_model=ChatResponse,
    status_code=status.HTTP_200_OK,
    summary="Send chat message (supports JSON or SSE streaming)",
    description="Processes user question, retrieves relevant KTU academic context, prompts the LLM, and stores history.",
)
async def send_chat_message(
    request: ChatRequest,
    stream: Optional[bool] = Query(None, description="Request token-by-token SSE streaming response"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    chat_service: ChatService = Depends(get_chat_service),
    _rate_limit: None = Depends(rate_limit(max_requests=20, window_seconds=60, endpoint_tag="chat")),
):
    """Chat endpoint supporting both standard JSON and real-time Server-Sent Events (SSE)."""
    should_stream = request.stream if stream is None else stream

    if should_stream:
        return StreamingResponse(
            chat_service.stream_chat(request=request, user=current_user),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    session, answer_text, sources = await chat_service.answer_chat(
        request=request,
        user=current_user,
        db=db,
    )

    return ChatResponse(
        session_id=str(session.id),
        message=request.message,
        answer=answer_text,
        sources=sources,
        role="assistant",
    )


@router.get(
    "/sessions",
    response_model=ChatSessionListResponse,
    status_code=status.HTTP_200_OK,
    summary="Get user's chat sessions",
    description="Retrieve list of past conversations belonging to the authenticated student.",
)
async def get_user_chat_sessions(
    limit: int = Query(default=50, ge=1, le=100, description="Max sessions to retrieve"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    chat_service: ChatService = Depends(get_chat_service),
) -> ChatSessionListResponse:
    """Retrieve chat session history for current user."""
    sessions = await chat_service.get_user_sessions(user_id=current_user.id, db=db, limit=limit)
    items = [
        ChatSessionResponse(
            id=s.id,
            user_id=s.user_id,
            title=s.title,
            created_at=s.created_at,
            updated_at=s.updated_at,
        )
        for s in sessions
    ]
    return ChatSessionListResponse(sessions=items, total=len(items))


@router.get(
    "/{session_id}",
    response_model=ChatSessionDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get session details and message history",
    description="Retrieve all messages for a specific session with user ownership validation.",
)
async def get_session_detail(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    chat_service: ChatService = Depends(get_chat_service),
) -> ChatSessionDetailResponse:
    """Retrieve conversation messages for a specific session."""
    session = await chat_service.get_session_detail(
        session_id=session_id,
        user_id=current_user.id,
        db=db,
    )
    messages = [
        ChatMessageResponse(
            id=m.id,
            session_id=m.session_id,
            role=m.role,
            content=m.content,
            created_at=m.created_at,
        )
        for m in session.messages
    ]
    return ChatSessionDetailResponse(
        id=session.id,
        title=session.title,
        created_at=session.created_at,
        updated_at=session.updated_at,
        messages=messages,
    )


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete chat session",
    description="Permanently delete a conversation and its messages with user ownership enforcement.",
)
async def delete_chat_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    chat_service: ChatService = Depends(get_chat_service),
):
    """Delete a conversation belonging to the student."""
    await chat_service.delete_session(
        session_id=session_id,
        user_id=current_user.id,
        db=db,
    )
    return {
        "message": "Chat session deleted successfully.",
        "deleted_session_id": str(session_id),
    }
