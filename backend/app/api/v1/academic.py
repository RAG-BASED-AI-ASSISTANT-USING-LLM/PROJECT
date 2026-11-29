import uuid
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, selectinload

from app.api.deps import get_current_user_optional
from app.db.models.academic_document import AcademicDocument
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.document import (
    StudentDocumentListResponse,
    StudentDocumentResponse,
)
from app.schemas.subject import (
    SubjectListResponse,
    SubjectResponse,
)

router = APIRouter(tags=["Student Academic Content"])


@router.get("/subjects", response_model=SubjectListResponse)
async def get_student_subjects(
    branch: Optional[str] = Query(None, description="Filter by branch (e.g. CSE)"),
    semester: Optional[str] = Query(None, description="Filter by active semester (e.g. S7)"),
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve available academic subjects based on student active semester and branch."""
    # Determine target branch and semester: query params override user profile, user profile overrides default
    target_branch = branch
    target_semester = semester

    if not target_branch and current_user and current_user.profile and current_user.profile.branch:
        target_branch = current_user.profile.branch
    if not target_semester and current_user and current_user.profile and current_user.profile.active_semester:
        target_semester = current_user.profile.active_semester

    # Normalize defaults if completely unspecified (v1 default CSE S7)
    target_branch = (target_branch or "CSE").strip().upper()
    target_semester = (target_semester or "S7").strip().upper()

    # Efficient document count subquery avoiding cascade loading of documents and chunks
    doc_count_subq = (
        select(
            AcademicDocument.subject_id,
            func.count(AcademicDocument.id).label("doc_count"),
        )
        .group_by(AcademicDocument.subject_id)
        .subquery()
    )

    query = (
        select(Subject, func.coalesce(doc_count_subq.c.doc_count, 0).label("doc_count"))
        .outerjoin(doc_count_subq, Subject.id == doc_count_subq.c.subject_id)
        .where(Subject.branch == target_branch, Subject.semester == target_semester)
        .order_by(Subject.code)
    )
    result = await db.execute(query)
    rows = result.all()

    items = [
        SubjectResponse(
            id=s.id,
            branch=s.branch,
            semester=s.semester,
            code=s.code,
            name=s.name,
            description=s.description,
            created_at=s.created_at,
            updated_at=s.updated_at,
            document_count=doc_cnt,
        )
        for s, doc_cnt in rows
    ]

    return SubjectListResponse(items=items, total=len(items))


@router.get("/subjects/{subject_id}", response_model=SubjectResponse)
async def get_student_subject_detail(
    subject_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Retrieve details for a single academic subject with consolidated doc_count in a single query."""
    doc_count_subq = (
        select(func.count(AcademicDocument.id))
        .where(AcademicDocument.subject_id == subject_id)
        .scalar_subquery()
    )
    query = (
        select(Subject, doc_count_subq.label("doc_count"))
        .where(Subject.id == subject_id)
    )
    row = (await db.execute(query)).one_or_none()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subject not found",
        )

    subject, doc_count = row[0], row[1] or 0

    return SubjectResponse(
        id=subject.id,
        branch=subject.branch,
        semester=subject.semester,
        code=subject.code,
        name=subject.name,
        description=subject.description,
        created_at=subject.created_at,
        updated_at=subject.updated_at,
        document_count=doc_count,
    )


@router.get("/documents", response_model=StudentDocumentListResponse)
async def get_student_documents(
    subject_id: Optional[uuid.UUID] = Query(None, description="Filter by subject ID"),
    document_type: Optional[str] = Query(None, description="Filter by type (notes, syllabus, pyq)"),
    semester: Optional[str] = Query(None, description="Filter by subject semester"),
    branch: Optional[str] = Query(None, description="Filter by subject branch"),
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db),
):
    """Students can view available notes, syllabus, and PYQ materials without admin-only metadata."""
    query = (
        select(AcademicDocument)
        .join(Subject, AcademicDocument.subject_id == Subject.id)
        .options(contains_eager(AcademicDocument.subject))
        .order_by(AcademicDocument.created_at.desc())
    )

    if subject_id:
        query = query.where(AcademicDocument.subject_id == subject_id)
    if document_type:
        query = query.where(AcademicDocument.document_type == document_type.strip().lower())
    if semester:
        query = query.where(Subject.semester == semester.strip().upper())
    if branch:
        query = query.where(Subject.branch == branch.strip().upper())

    result = await db.execute(query)
    docs = result.scalars().all()

    items = [
        StudentDocumentResponse(
            id=d.id,
            subject_id=d.subject_id,
            subject_code=d.subject.code if d.subject else None,
            subject_name=d.subject.name if d.subject else None,
            title=d.title,
            document_type=d.document_type,
            file_name=d.file_name,
            file_url=d.file_url,
            created_at=d.created_at,
        )
        for d in docs
    ]

    return StudentDocumentListResponse(items=items, total=len(items))
