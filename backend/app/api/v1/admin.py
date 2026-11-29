import uuid
import logging
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.core.config import get_settings
from app.core.rate_limit import rate_limit
from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
from app.db.models.document_version import DocumentVersion
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.content_health import (
    ContentHealthResponse,
    DocumentQualityResponse,
    QdrantConsistencyResponse,
)
from app.schemas.rag_evaluation import (
    RAGBenchmarkItemCreate,
    RAGBenchmarkItemResponse,
    RAGBenchmarkRunRequest,
    RAGBenchmarkRunResponse,
    RAGCoverageResponse,
    RAGDocumentCoverageResponse,
    RAGFailuresResponse,
    RAGLatencyResponse,
    RAGOverviewResponse,
    RAGQueryListResponse,
    RAGSubjectCoverageResponse,
)
from app.services.rag_evaluation import get_rag_evaluation_service
from app.schemas.document import (
    AdminDocumentResponse,
    DocumentListResponse,
    DocumentTypeEnum,
)
from app.schemas.processing import (
    DocumentProcessingJobResponse,
    ProcessingStatusResponse,
)
from app.schemas.subject import (
    SubjectCreate,
    SubjectListResponse,
    SubjectResponse,
    SubjectUpdate,
)
from app.services.content_health import get_content_health_service
from app.services.processor import run_document_processing_task
from app.services.qdrant import get_qdrant_service
from app.services.storage import get_storage_service, validate_academic_file, validate_pdf_file

logger = logging.getLogger("app.admin")

router = APIRouter(prefix="/admin", tags=["Admin Academic Management"])


@router.get("/content-health", response_model=ContentHealthResponse)
async def get_admin_content_health(
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve deterministic knowledge-base health metrics, chunk counts, and candidate issues."""
    service = get_content_health_service()
    return await service.get_content_health(db)


@router.get("/stats")
async def get_admin_dashboard_stats(
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve high-level dashboard metrics for subjects, documents, and content breakdown."""
    # Total subjects
    sub_count_stmt = select(func.count(Subject.id))
    total_subjects = (await db.execute(sub_count_stmt)).scalar() or 0

    # Total documents
    doc_count_stmt = select(func.count(AcademicDocument.id))
    total_documents = (await db.execute(doc_count_stmt)).scalar() or 0

    # Breakdown by document type
    type_breakdown_stmt = select(
        AcademicDocument.document_type,
        func.count(AcademicDocument.id),
    ).group_by(AcademicDocument.document_type)
    breakdown_rows = (await db.execute(type_breakdown_stmt)).all()
    by_type = {row[0]: row[1] for row in breakdown_rows}

    return {
        "total_subjects": total_subjects,
        "total_documents": total_documents,
        "by_type": {
            "notes": by_type.get("notes", 0),
            "syllabus": by_type.get("syllabus", 0),
            "pyq": by_type.get("pyq", 0),
        },
    }


# ==============================================================================
# SUBJECT MANAGEMENT
# ==============================================================================


@router.get("/subjects", response_model=SubjectListResponse)
async def list_admin_subjects(
    branch: Optional[str] = Query(None, description="Filter by engineering branch"),
    semester: Optional[str] = Query(None, description="Filter by semester (e.g. S7)"),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List academic subjects with optional branch and semester filters and document counts."""
    query = select(Subject).options(selectinload(Subject.documents))
    if branch:
        query = query.where(Subject.branch == branch.strip().upper())
    if semester:
        query = query.where(Subject.semester == semester.strip().upper())

    query = query.order_by(Subject.semester, Subject.code)
    result = await db.execute(query)
    subjects = result.scalars().all()

    items = []
    for s in subjects:
        items.append(
            SubjectResponse(
                id=s.id,
                branch=s.branch,
                semester=s.semester,
                code=s.code,
                name=s.name,
                description=s.description,
                created_at=s.created_at,
                updated_at=s.updated_at,
                document_count=len(s.documents),
            )
        )

    return SubjectListResponse(items=items, total=len(items))


@router.post("/subjects", response_model=SubjectResponse, status_code=status.HTTP_201_CREATED)
async def create_subject(
    payload: SubjectCreate,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    clean_code = payload.code.strip().upper()
    clean_branch = payload.branch.strip().upper()
    clean_semester = payload.semester.strip().upper()
    clean_name = payload.name.strip()

    # Check if subject code or exact academic identity already exists
    stmt = select(Subject).where(
        (func.upper(Subject.code) == clean_code) |
        (
            (func.upper(Subject.branch) == clean_branch) &
            (func.upper(Subject.semester) == clean_semester) &
            (func.upper(Subject.name) == clean_name.upper())
        )
    )
    existing = (await db.execute(stmt)).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Subject with code '{clean_code}' or identical academic identity already exists",
        )

    subject = Subject(
        branch=clean_branch,
        semester=clean_semester,
        code=clean_code,
        name=clean_name,
        description=payload.description.strip() if payload.description else None,
    )
    db.add(subject)
    await db.commit()
    await db.refresh(subject)

    return SubjectResponse(
        id=subject.id,
        branch=subject.branch,
        semester=subject.semester,
        code=subject.code,
        name=subject.name,
        description=subject.description,
        created_at=subject.created_at,
        updated_at=subject.updated_at,
        document_count=0,
    )


@router.get("/subjects/{subject_id}", response_model=SubjectResponse)
async def get_subject(
    subject_id: uuid.UUID,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve subject details by ID."""
    stmt = select(Subject).where(Subject.id == subject_id).options(selectinload(Subject.documents))
    subject = (await db.execute(stmt)).scalar_one_or_none()
    if not subject:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    return SubjectResponse(
        id=subject.id,
        branch=subject.branch,
        semester=subject.semester,
        code=subject.code,
        name=subject.name,
        description=subject.description,
        created_at=subject.created_at,
        updated_at=subject.updated_at,
        document_count=len(subject.documents),
    )


@router.patch("/subjects/{subject_id}", response_model=SubjectResponse)
async def update_subject(
    subject_id: uuid.UUID,
    payload: SubjectUpdate,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update subject attributes."""
    stmt = select(Subject).where(Subject.id == subject_id).options(selectinload(Subject.documents))
    subject = (await db.execute(stmt)).scalar_one_or_none()
    if not subject:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    # If code is changing, ensure uniqueness
    if payload.code and payload.code != subject.code:
        conflict_stmt = select(Subject).where(Subject.code == payload.code)
        conflict = (await db.execute(conflict_stmt)).scalar_one_or_none()
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Subject with code '{payload.code}' already exists",
            )
        subject.code = payload.code

    if payload.branch is not None:
        subject.branch = payload.branch.strip().upper()
    if payload.semester is not None:
        subject.semester = payload.semester.strip().upper()
    if payload.name is not None:
        subject.name = payload.name.strip()
    if payload.description is not None:
        subject.description = payload.description.strip() if payload.description else None

    await db.commit()
    await db.refresh(subject)

    return SubjectResponse(
        id=subject.id,
        branch=subject.branch,
        semester=subject.semester,
        code=subject.code,
        name=subject.name,
        description=subject.description,
        created_at=subject.created_at,
        updated_at=subject.updated_at,
        document_count=len(subject.documents),
    )


@router.delete("/subjects/{subject_id}", status_code=status.HTTP_200_OK)
async def delete_subject(
    subject_id: uuid.UUID,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Safely delete subject and all associated cloud storage documents."""
    stmt = (
        select(Subject)
        .where(Subject.id == subject_id)
        .options(selectinload(Subject.documents).selectinload(AcademicDocument.versions))
    )
    subject = (await db.execute(stmt)).scalar_one_or_none()
    if not subject:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found")

    storage_service = get_storage_service()
    # Delete cloud storage objects for all subject documents
    for doc in subject.documents:
        if doc.storage_path:
            await storage_service.delete_file(doc.storage_path)
        for ver in doc.versions:
            if ver.storage_path and ver.storage_path != doc.storage_path:
                await storage_service.delete_file(ver.storage_path)

    await db.delete(subject)
    await db.commit()

    return {
        "message": f"Subject '{subject.code} - {subject.name}' and all associated documents deleted successfully",
        "deleted_subject_id": str(subject_id),
    }


# ==============================================================================
# DOCUMENT MANAGEMENT & UPLOAD
# ==============================================================================


@router.post("/documents/upload", response_model=AdminDocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(..., description="PDF document file to upload"),
    subject_id: uuid.UUID = Form(..., description="Target subject UUID"),
    title: str = Form(..., min_length=2, max_length=255, description="Document display title"),
    document_type: str = Form(..., description="Type of document: notes, syllabus, or pyq"),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
    _rate_limit: None = Depends(rate_limit(max_requests=20, window_seconds=60, endpoint_tag="document_upload")),
):
    """Validate, upload PDF document to cloud storage, and persist metadata in PostgreSQL."""
    settings = get_settings()

    # 1. Validate document_type
    doc_type_clean = document_type.strip().lower()
    allowed_types = {t.value for t in DocumentTypeEnum}
    if doc_type_clean not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid document_type '{document_type}'. Allowed: {', '.join(sorted(allowed_types))}",
        )

    # 2. Verify subject exists
    sub_stmt = select(Subject).where(Subject.id == subject_id)
    subject = (await db.execute(sub_stmt)).scalar_one_or_none()
    if not subject:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Subject with ID '{subject_id}' does not exist",
        )

    # 3. Read and validate file content
    try:
        file_bytes = await file.read()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to read uploaded file: {exc}",
        )

    actual_content_type = validate_academic_file(
        filename=file.filename or "document.pdf",
        content_type=file.content_type,
        file_bytes=file_bytes,
        max_size_bytes=settings.MAX_FILE_SIZE_BYTES,
    )

    # 4. Upload to Cloud Storage
    storage_service = get_storage_service()
    folder_prefix = f"academic/{subject.branch.lower()}/{subject.semester.lower()}/{subject.code.lower()}"
    storage_path, file_url = await storage_service.upload_file(
        file_bytes=file_bytes,
        file_name=file.filename or "document.pdf",
        content_type=actual_content_type,
        folder=folder_prefix,
    )

    # 5. Persist AcademicDocument and initial DocumentVersion in PostgreSQL
    academic_doc = AcademicDocument(
        subject_id=subject.id,
        title=title.strip(),
        document_type=doc_type_clean,
        file_name=file.filename or "document.pdf",
        storage_path=storage_path,
        file_url=file_url,
        uploaded_by=current_admin.id,
    )
    db.add(academic_doc)
    await db.flush()

    # Initial version record (Version 1)
    doc_version = DocumentVersion(
        document_id=academic_doc.id,
        version_number=1,
        storage_path=storage_path,
    )
    db.add(doc_version)
    await db.commit()
    await db.refresh(academic_doc)

    return AdminDocumentResponse(
        id=academic_doc.id,
        subject_id=subject.id,
        subject_code=subject.code,
        subject_name=subject.name,
        title=academic_doc.title,
        document_type=academic_doc.document_type,
        file_name=academic_doc.file_name,
        storage_path=academic_doc.storage_path,
        file_url=academic_doc.file_url,
        uploaded_by=academic_doc.uploaded_by,
        created_at=academic_doc.created_at,
        updated_at=academic_doc.updated_at,
        versions=[
            {
                "id": doc_version.id,
                "document_id": doc_version.document_id,
                "version_number": doc_version.version_number,
                "storage_path": doc_version.storage_path,
                "created_at": doc_version.created_at,
            }
        ],
    )


@router.get("/documents", response_model=DocumentListResponse)
async def list_admin_documents(
    subject_id: Optional[uuid.UUID] = Query(None, description="Filter by subject UUID"),
    document_type: Optional[str] = Query(None, description="Filter by document type (notes, syllabus, pyq)"),
    quality_status: Optional[str] = Query(None, description="Filter by readiness: all, ready, processing, failed, empty, outdated, duplicate, issues"),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List uploaded academic documents with associated subject metadata, readiness, and quality status."""
    service = get_content_health_service()
    quality_docs = await service.list_documents_with_quality(
        db=db,
        subject_id=subject_id,
        document_type=document_type,
        quality_status=quality_status,
    )

    items = []
    for q in quality_docs:
        items.append(
            AdminDocumentResponse(
                id=q.document_id,
                subject_id=q.subject_id,
                subject_code=q.stair.subject_code or (q.subject if q.subject != "UNKNOWN" else None),
                subject_name=q.stair.subject,
                title=q.title,
                document_type=q.document_type,
                file_name=q.file_name or q.title,
                storage_path=q.storage_path or "",
                file_url=q.file_url or "",
                uploaded_by=None,
                processing_status=q.processing_status,
                readiness_status=q.status.value,
                chunk_count=q.chunks,
                embedded_chunk_count=q.embedded_chunks,
                readiness=q.readiness,
                issues=[i.model_dump() for i in q.issues],
                created_at=q.uploaded_at,
                updated_at=q.processed_at or q.uploaded_at,
                versions=[
                    {
                        "id": v.id,
                        "document_id": q.document_id,
                        "version_number": v.version_number,
                        "storage_path": v.storage_path,
                        "created_at": v.created_at,
                    }
                    for v in q.versions
                ],
            )
        )

    return DocumentListResponse(items=items, total=len(items))


@router.get("/documents/{document_id}", response_model=AdminDocumentResponse)
async def get_document_details(
    document_id: uuid.UUID,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve detailed document information including historical versions and processing status."""
    stmt = (
        select(AcademicDocument)
        .where(AcademicDocument.id == document_id)
        .options(
            selectinload(AcademicDocument.subject),
            selectinload(AcademicDocument.versions),
            selectinload(AcademicDocument.processing_jobs),
        )
    )
    doc = (await db.execute(stmt)).scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    proc_status = doc.processing_jobs[0].status if doc.processing_jobs else "UPLOADED"

    return AdminDocumentResponse(
        id=doc.id,
        subject_id=doc.subject_id,
        subject_code=doc.subject.code if doc.subject else None,
        subject_name=doc.subject.name if doc.subject else None,
        title=doc.title,
        document_type=doc.document_type,
        file_name=doc.file_name,
        storage_path=doc.storage_path,
        file_url=doc.file_url,
        uploaded_by=doc.uploaded_by,
        processing_status=proc_status,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        versions=[
            {
                "id": v.id,
                "document_id": v.document_id,
                "version_number": v.version_number,
                "storage_path": v.storage_path,
                "created_at": v.created_at,
            }
            for v in doc.versions
        ],
    )


@router.delete("/documents/{document_id}", status_code=status.HTTP_200_OK)
async def delete_document(
    document_id: uuid.UUID,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Remove document metadata, vector embeddings in Qdrant, and cloud storage object safely."""
    stmt = (
        select(AcademicDocument)
        .where(AcademicDocument.id == document_id)
        .options(selectinload(AcademicDocument.versions))
    )
    doc = (await db.execute(stmt)).scalar_one_or_none()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    storage_service = get_storage_service()

    # Delete primary storage object
    if doc.storage_path:
        await storage_service.delete_file(doc.storage_path)

    # Delete version objects if stored at distinct paths
    for ver in doc.versions:
        if ver.storage_path and ver.storage_path != doc.storage_path:
            await storage_service.delete_file(ver.storage_path)

    # Clean up Qdrant vector embeddings
    qdrant = get_qdrant_service()
    qdrant.delete_document_vectors(document_id)

    await db.delete(doc)
    await db.commit()

    return {
        "message": f"Document '{doc.title}' and associated knowledge vectors removed successfully",
        "deleted_document_id": str(document_id),
    }


# ==============================================================================
# PHASE 4A — RAG DOCUMENT PROCESSING PIPELINE APIS
# ==============================================================================


@router.post(
    "/documents/{document_id}/process",
    response_model=DocumentProcessingJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_document_processing(
    document_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Trigger background document extraction, cleaning, chunking, and Qdrant vector indexing."""
    # 1. Verify document exists
    doc = await db.get(AcademicDocument, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Academic document with ID '{document_id}' not found",
        )

    # 2. Check if an active processing job is already running
    active_stmt = select(DocumentProcessingJob).where(
        DocumentProcessingJob.document_id == document_id,
        DocumentProcessingJob.status == ProcessingStatus.PROCESSING.value,
    )
    active_job = (await db.execute(active_stmt)).scalar_one_or_none()
    if active_job:
        logger.info(f"Document {document_id} already has an active processing job {active_job.id}")
        return active_job

    # 3. Create a new processing job with UPLOADED status
    job = DocumentProcessingJob(
        document_id=document_id,
        status=ProcessingStatus.UPLOADED.value,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    # 4. Enqueue processing pipeline as background task
    background_tasks.add_task(run_document_processing_task, document_id, job.id)
    logger.info(f"Enqueued background processing task for document {document_id}, job {job.id}")

    return job


@router.get(
    "/documents/{document_id}/processing-status",
    response_model=ProcessingStatusResponse,
    status_code=status.HTTP_200_OK,
)
async def get_document_processing_status(
    document_id: uuid.UUID,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve detailed processing status, progress metrics, and error logs for an academic document."""
    doc = await db.get(AcademicDocument, document_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Academic document with ID '{document_id}' not found",
        )

    # Get most recent processing job
    job_stmt = (
        select(DocumentProcessingJob)
        .where(DocumentProcessingJob.document_id == document_id)
        .order_by(DocumentProcessingJob.created_at.desc())
        .limit(1)
    )
    job = (await db.execute(job_stmt)).scalar_one_or_none()

    # Query chunk count
    chunk_count_stmt = select(func.count(DocumentChunk.id)).where(
        DocumentChunk.document_id == document_id
    )
    chunk_count = (await db.execute(chunk_count_stmt)).scalar() or 0

    settings = get_settings()

    if not job:
        return ProcessingStatusResponse(
            document_id=document_id,
            job_id=None,
            status=ProcessingStatus.UPLOADED.value,
            chunk_count=chunk_count,
            processing_started_at=None,
            processing_completed_at=None,
            error_message=None,
            collection_name=settings.QDRANT_COLLECTION_NAME,
        )

    return ProcessingStatusResponse(
        document_id=document_id,
        job_id=job.id,
        status=job.status,
        chunk_count=chunk_count,
        processing_started_at=job.processing_started_at,
        processing_completed_at=job.processing_completed_at,
        error_message=job.error_message,
        collection_name=settings.QDRANT_COLLECTION_NAME,
    )


# ==============================================================================
# PHASE 7A — ACADEMIC CONTENT QUALITY & ADMIN INTELLIGENCE APIS
# ==============================================================================


@router.get(
    "/documents/{document_id}/quality",
    response_model=DocumentQualityResponse,
    status_code=status.HTTP_200_OK,
)
async def get_document_quality(
    document_id: uuid.UUID,
    check_qdrant: bool = Query(False, description="Verify point counts directly against Qdrant Cloud"),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve detailed quality assessment, STAIR integrity, version tracking, and readiness status."""
    service = get_content_health_service()
    return await service.get_document_quality_by_id(
        document_id=document_id,
        db=db,
        check_qdrant=check_qdrant,
    )


@router.post(
    "/documents/{document_id}/reprocess",
    response_model=DocumentProcessingJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def reprocess_document(
    document_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    sync: bool = Query(False, description="Execute pipeline synchronously"),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
    _rate_limit: None = Depends(rate_limit(max_requests=20, window_seconds=60, endpoint_tag="document_reprocess")),
):
    """Safely trigger document reprocessing, preserving valid chunks until new extraction succeeds."""
    service = get_content_health_service()
    return await service.reprocess_document(
        document_id=document_id,
        db=db,
        background_tasks=background_tasks,
        sync=sync,
    )


@router.get(
    "/documents/{document_id}/consistency",
    response_model=QdrantConsistencyResponse,
    status_code=status.HTTP_200_OK,
)
async def check_document_consistency(
    document_id: uuid.UUID,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Compare database chunk persistence against active Qdrant vector index points on-demand."""
    service = get_content_health_service()
    return await service.check_qdrant_consistency(
        document_id=document_id,
        db=db,
    )


# ==============================================================================
# PHASE 7B — PRODUCTION RAG QUALITY, EVALUATION & BENCHMARK APIS
# ==============================================================================


@router.get(
    "/rag/overview",
    response_model=RAGOverviewResponse,
    status_code=status.HTTP_200_OK,
)
async def get_rag_overview(
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve aggregate deterministic RAG retrieval, latency, and grounding quality metrics."""
    service = get_rag_evaluation_service()
    return await service.get_rag_overview(db)


@router.get(
    "/rag/queries",
    response_model=RAGQueryListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_rag_queries(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status: GROUNDED, INSUFFICIENT_CONTEXT, REJECTED"),
    subject_id: Optional[uuid.UUID] = Query(None, description="Filter by KTU Subject ID"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve paginated log of evaluated student and benchmark RAG queries."""
    service = get_rag_evaluation_service()
    return await service.get_rag_queries(
        db=db,
        status_filter=status_filter,
        subject_id=subject_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/rag/failures",
    response_model=RAGFailuresResponse,
    status_code=status.HTTP_200_OK,
)
async def get_rag_failures(
    limit: int = Query(20, ge=1, le=100),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Identify frequently rejected queries, queries with insufficient retrieval, and low scores."""
    service = get_rag_evaluation_service()
    return await service.get_rag_failures(db=db, limit=limit)


@router.get(
    "/rag/subjects",
    response_model=List[RAGSubjectCoverageResponse],
    status_code=status.HTTP_200_OK,
)
async def get_rag_subjects(
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Inspect RAG query activity, grounded rates, and document readiness across KTU subjects."""
    service = get_rag_evaluation_service()
    return await service.get_rag_subjects(db)


@router.get(
    "/rag/documents",
    response_model=RAGDocumentCoverageResponse,
    status_code=status.HTTP_200_OK,
)
async def get_rag_documents(
    limit: int = Query(20, ge=1, le=100),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Analyze document retrieval distribution: identify top-used vs. never-retrieved materials."""
    service = get_rag_evaluation_service()
    return await service.get_rag_documents(db=db, limit=limit)


@router.get(
    "/rag/latency",
    response_model=RAGLatencyResponse,
    status_code=status.HTTP_200_OK,
)
async def get_rag_latency(
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Inspect latency percentiles (min, max, avg, p50, p95) for retrieval, LLM, and end-to-end flow."""
    service = get_rag_evaluation_service()
    return await service.get_rag_latency(db)


@router.get(
    "/rag/coverage",
    response_model=RAGCoverageResponse,
    status_code=status.HTTP_200_OK,
)
async def get_rag_coverage(
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Detailed subject and module/topic level retrieval grounding coverage breakdown."""
    service = get_rag_evaluation_service()
    return await service.get_rag_coverage(db)


@router.get(
    "/rag/benchmarks",
    response_model=List[RAGBenchmarkItemResponse],
    status_code=status.HTTP_200_OK,
)
async def list_rag_benchmarks(
    is_active: Optional[bool] = Query(None),
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List controlled KTU benchmark reference questions."""
    service = get_rag_evaluation_service()
    return await service.get_benchmarks(db=db, is_active=is_active)


@router.post(
    "/rag/benchmarks",
    response_model=RAGBenchmarkItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_rag_benchmark(
    item: RAGBenchmarkItemCreate,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Add a controlled reference question to the academic benchmark suite."""
    service = get_rag_evaluation_service()
    return await service.create_benchmark(item=item, db=db)


@router.post(
    "/rag/benchmarks/run",
    response_model=RAGBenchmarkRunResponse,
    status_code=status.HTTP_200_OK,
)
async def run_rag_benchmark(
    request: RAGBenchmarkRunRequest,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
    _rate_limit: None = Depends(rate_limit(max_requests=20, window_seconds=60, endpoint_tag="rag_benchmark_run")),
):
    """Execute live deterministic evaluation across configured benchmark questions."""
    service = get_rag_evaluation_service()
    return await service.run_benchmark_evaluation(request=request, db=db)

