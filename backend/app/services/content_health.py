import hashlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
from app.db.models.document_version import DocumentVersion
from app.db.models.subject import Subject
from app.schemas.content_health import (
    ContentHealthChunks,
    ContentHealthDocuments,
    ContentHealthIssues,
    ContentHealthResponse,
    ContentHealthSubjects,
    ContentHealthSummary,
    DocumentQualityResponse,
    DocumentReadinessStatus,
    DocumentVersionInfo,
    QdrantConsistencyResponse,
    QualityIssue,
    QualitySeverity,
    StairMetadataSummary,
)
from app.schemas.processing import DocumentProcessingJobResponse
from app.services.processor import get_document_processor, run_document_processing_task
from app.services.qdrant import QdrantService, get_qdrant_service

logger = logging.getLogger("app.content_health")


class ContentHealthService:
    """Service providing production-grade knowledge-base health metrics, STAIR validation,

    document quality inspection, duplicate detection, and safe reprocessing.
    """

    def __init__(self, qdrant_service: Optional[QdrantService] = None):
        self.qdrant = qdrant_service or get_qdrant_service()

    def validate_stair_metadata(
        self,
        chunks: List[DocumentChunk],
        subject: Optional[Subject],
        document_type: str,
    ) -> StairMetadataSummary:
        """Validate structural STAIR metadata extracted into document chunks."""
        errors: List[str] = []
        if not chunks:
            return StairMetadataSummary(
                branch=subject.branch if subject else None,
                semester=subject.semester if subject else None,
                subject=subject.name if subject else None,
                subject_code=subject.code if subject else None,
                module=None,
                document_type=document_type,
                is_valid=False,
                errors=["Document has no extracted chunks to inspect."],
            )

        # Inspect first chunk and aggregate discrepancies across chunks
        first_chunk = chunks[0]
        meta = first_chunk.metadata_json or {}
        chunk_branch = meta.get("branch")
        chunk_sem = str(meta.get("semester", "")).strip().upper() if meta.get("semester") is not None else None
        chunk_sub_code = meta.get("subject_code")
        chunk_module = meta.get("module")
        chunk_doc_type = meta.get("document_type")

        # 1. Missing required STAIR fields
        for idx, c in enumerate(chunks):
            c_meta = c.metadata_json or {}
            missing_fields = []
            if not c_meta.get("subject_code"):
                missing_fields.append("subject_code")
            if not c_meta.get("branch"):
                missing_fields.append("branch")
            if not c_meta.get("semester"):
                missing_fields.append("semester")

            if missing_fields:
                errors.append(f"Chunk #{c.chunk_index} is missing required STAIR metadata: {', '.join(missing_fields)}")
                break  # Record first instance to avoid clutter

        # 2. Subject code consistency with parent database record
        if subject and chunk_sub_code:
            if str(chunk_sub_code).strip().upper() != subject.code.strip().upper():
                errors.append(
                    f"Subject metadata mismatch: Chunk metadata specifies '{chunk_sub_code}', but database subject is '{subject.code}'."
                )

        # 3. Branch consistency
        if subject and chunk_branch:
            if str(chunk_branch).strip().upper() != subject.branch.strip().upper():
                errors.append(
                    f"Branch metadata mismatch: Chunk metadata specifies '{chunk_branch}', but database subject branch is '{subject.branch}'."
                )

        # 4. Semester consistency
        if subject and chunk_sem:
            sub_sem = str(subject.semester).strip().upper()
            # Normalize e.g. "S7" vs "7"
            norm_chunk = chunk_sem.replace("S", "")
            norm_sub = sub_sem.replace("S", "")
            if norm_chunk != norm_sub:
                errors.append(
                    f"Semester metadata mismatch: Chunk metadata specifies '{chunk_sem}', but database subject semester is '{subject.semester}'."
                )

        # 5. Document type consistency
        if chunk_doc_type and document_type:
            if str(chunk_doc_type).strip().lower() != document_type.strip().lower():
                errors.append(
                    f"Document type mismatch: Chunk metadata specifies '{chunk_doc_type}', but document record is '{document_type}'."
                )

        return StairMetadataSummary(
            branch=chunk_branch or (subject.branch if subject else None),
            semester=chunk_sem or (subject.semester if subject else None),
            subject=subject.name if subject else None,
            subject_code=chunk_sub_code or (subject.code if subject else None),
            module=chunk_module,
            document_type=chunk_doc_type or document_type,
            is_valid=len(errors) == 0,
            errors=errors,
        )

    def evaluate_document_quality(
        self,
        document: AcademicDocument,
        qdrant_point_count: Optional[int] = None,
        duplicate_peers: Optional[List[str]] = None,
    ) -> DocumentQualityResponse:
        """Deterministic evaluation of document quality, chunk health, and readiness."""
        issues: List[QualityIssue] = []

        latest_job: Optional[DocumentProcessingJob] = (
            document.processing_jobs[0] if document.processing_jobs else None
        )
        proc_status = latest_job.status if latest_job else "UPLOADED"
        chunk_count = len(document.chunks)
        embedded_chunk_count = 0

        # Processing state validation
        if not latest_job or proc_status == ProcessingStatus.UPLOADED.value:
            issues.append(
                QualityIssue(
                    code="NOT_PROCESSED",
                    severity=QualitySeverity.MEDIUM,
                    message="Document has been uploaded to storage but not yet processed.",
                )
            )
        elif proc_status == ProcessingStatus.PROCESSING.value:
            issues.append(
                QualityIssue(
                    code="PROCESSING_IN_PROGRESS",
                    severity=QualitySeverity.LOW,
                    message="Document is currently undergoing text extraction, chunking, and embedding.",
                )
            )
        elif proc_status == ProcessingStatus.FAILED.value:
            err_msg = latest_job.error_message or "Document processing failed."
            issues.append(
                QualityIssue(
                    code="PROCESSING_FAILED",
                    severity=QualitySeverity.HIGH,
                    message=f"Processing failed: {err_msg}",
                )
            )
        elif proc_status == ProcessingStatus.COMPLETED.value:
            if chunk_count == 0:
                issues.append(
                    QualityIssue(
                        code="NO_CHUNKS",
                        severity=QualitySeverity.HIGH,
                        message="Processing completed with 0 extracted chunks. The PDF may be scanned or empty.",
                    )
                )
            else:
                # In standard completed state, all chunks are embedded
                if qdrant_point_count is not None:
                    embedded_chunk_count = min(chunk_count, qdrant_point_count)
                    if qdrant_point_count < chunk_count:
                        issues.append(
                            QualityIssue(
                                code="MISSING_EMBEDDINGS",
                                severity=QualitySeverity.HIGH,
                                message=f"{chunk_count - qdrant_point_count} chunks are missing from the vector index ({qdrant_point_count}/{chunk_count} indexed).",
                            )
                        )
                else:
                    embedded_chunk_count = chunk_count

        # STAIR Metadata Validation
        stair_summary = self.validate_stair_metadata(
            document.chunks, document.subject, document.document_type
        )
        for err in stair_summary.errors:
            if "Subject metadata mismatch" in err:
                issues.append(QualityIssue(code="SUBJECT_MISMATCH", severity=QualitySeverity.HIGH, message=err))
            elif "Branch metadata mismatch" in err:
                issues.append(QualityIssue(code="BRANCH_MISMATCH", severity=QualitySeverity.MEDIUM, message=err))
            elif "Semester metadata mismatch" in err:
                issues.append(QualityIssue(code="SEMESTER_MISMATCH", severity=QualitySeverity.MEDIUM, message=err))
            elif "missing required STAIR" in err:
                issues.append(QualityIssue(code="MISSING_METADATA", severity=QualitySeverity.HIGH, message=err))
            else:
                issues.append(QualityIssue(code="METADATA_INCONSISTENCY", severity=QualitySeverity.LOW, message=err))

        # Version readiness check
        is_outdated = False
        active_version_num = 1
        if document.versions:
            latest_version = max(document.versions, key=lambda v: v.version_number)
            active_version_num = latest_version.version_number
            # If there is a newer version that was created after the latest completed job, mark outdated
            if latest_job and latest_job.processing_completed_at:
                if latest_version.created_at > latest_job.processing_completed_at and latest_version.version_number > 1:
                    is_outdated = True
                    issues.append(
                        QualityIssue(
                            code="OUTDATED_VERSION",
                            severity=QualitySeverity.MEDIUM,
                            message=f"A newer version (v{latest_version.version_number}) exists that has not been processed.",
                        )
                    )

        # Duplicate candidate check
        is_duplicate = False
        if duplicate_peers:
            is_duplicate = True
            peers_str = ", ".join(duplicate_peers[:3])
            issues.append(
                QualityIssue(
                    code="DUPLICATE_CANDIDATE",
                    severity=QualitySeverity.MEDIUM,
                    message=f"Possible duplicate candidate matching: {peers_str}.",
                )
            )

        # Derive overall readiness status
        has_high_issue = any(i.severity == QualitySeverity.HIGH for i in issues)
        readiness = False

        if proc_status == ProcessingStatus.PROCESSING.value:
            status_enum = DocumentReadinessStatus.PROCESSING
        elif proc_status == ProcessingStatus.FAILED.value:
            status_enum = DocumentReadinessStatus.FAILED
        elif chunk_count == 0 and proc_status == ProcessingStatus.COMPLETED.value:
            status_enum = DocumentReadinessStatus.EMPTY
        elif has_high_issue:
            status_enum = DocumentReadinessStatus.FAILED
        elif is_outdated:
            status_enum = DocumentReadinessStatus.OUTDATED
        elif is_duplicate:
            status_enum = DocumentReadinessStatus.DUPLICATE_CANDIDATE
        elif proc_status == ProcessingStatus.COMPLETED.value and chunk_count > 0 and stair_summary.is_valid:
            status_enum = DocumentReadinessStatus.READY
            readiness = True
        elif proc_status == ProcessingStatus.UPLOADED.value or chunk_count == 0:
            status_enum = DocumentReadinessStatus.EMPTY
        else:
            status_enum = DocumentReadinessStatus.PROCESSING

        # Formulate version list
        versions_resp = [
            DocumentVersionInfo(
                id=v.id,
                version_number=v.version_number,
                storage_path=v.storage_path,
                created_at=v.created_at,
                is_active=(v.version_number == active_version_num),
            )
            for v in sorted(document.versions, key=lambda x: x.version_number, reverse=True)
        ]

        return DocumentQualityResponse(
            document_id=document.id,
            title=document.title,
            file_name=document.file_name,
            subject=document.subject.code if document.subject else "UNKNOWN",
            subject_id=document.subject_id,
            document_type=document.document_type,
            version=active_version_num,
            status=status_enum,
            processing_status=proc_status,
            chunks=chunk_count,
            embedded_chunks=embedded_chunk_count,
            readiness=readiness,
            stair=stair_summary,
            issues=issues,
            processing_error=latest_job.error_message if latest_job else None,
            uploaded_at=document.created_at,
            processed_at=latest_job.processing_completed_at if latest_job else None,
            storage_path=document.storage_path,
            file_url=document.file_url,
            versions=versions_resp,
        )

    def detect_duplicate_candidates(
        self, documents: List[AcademicDocument]
    ) -> Dict[uuid.UUID, List[str]]:
        """Identify duplicate document candidates using content hash and metadata fingerprints."""
        duplicate_map: Dict[uuid.UUID, List[str]] = {}
        content_hash_map: Dict[str, List[AcademicDocument]] = {}
        name_subject_map: Dict[Tuple[uuid.UUID, str, str], List[AcademicDocument]] = {}

        for doc in documents:
            # 1. Content Hash (concatenated chunk content)
            if doc.chunks:
                c_text = "".join(c.content for c in sorted(doc.chunks, key=lambda x: x.chunk_index))
                c_hash = hashlib.sha256(c_text.encode("utf-8")).hexdigest()
                content_hash_map.setdefault(c_hash, []).append(doc)

            # 2. File Name + Subject + Document Type
            norm_filename = (doc.file_name or "").strip().lower()
            norm_doc_type = (doc.document_type or "").strip().lower()
            key = (doc.subject_id, norm_filename, norm_doc_type)
            name_subject_map.setdefault(key, []).append(doc)

        # Flag content duplicates
        for c_hash, docs in content_hash_map.items():
            if len(docs) > 1:
                for d in docs:
                    peers = [f"'{p.title}' ({p.id})" for p in docs if p.id != d.id]
                    duplicate_map.setdefault(d.id, []).extend(peers)

        # Flag exact filename & subject duplicates
        for key, docs in name_subject_map.items():
            if len(docs) > 1:
                for d in docs:
                    peers = [f"'{p.title}' ({p.id})" for p in docs if p.id != d.id]
                    for p in peers:
                        if p not in duplicate_map.setdefault(d.id, []):
                            duplicate_map[d.id].append(p)

        return duplicate_map

    async def get_content_health(self, db: AsyncSession) -> ContentHealthResponse:
        """Compute high-level knowledge-base health statistics across all documents, chunks, and subjects."""
        # 1. Documents breakdown by status
        docs_stmt = (
            select(AcademicDocument)
            .options(
                selectinload(AcademicDocument.subject),
                selectinload(AcademicDocument.processing_jobs),
                selectinload(AcademicDocument.chunks),
                selectinload(AcademicDocument.versions),
            )
        )
        res = await db.execute(docs_stmt)
        docs = list(res.scalars().all())

        total_docs = len(docs)
        completed_docs = 0
        processing_docs = 0
        failed_docs = 0
        docs_without_chunks = 0
        docs_with_failed = 0
        ready_docs = 0

        # Duplicate candidates detection
        duplicate_map = self.detect_duplicate_candidates(docs)
        duplicate_count = sum(1 for d in docs if d.id in duplicate_map)

        outdated_count = 0

        for d in docs:
            latest_job = d.processing_jobs[0] if d.processing_jobs else None
            p_status = latest_job.status if latest_job else "UPLOADED"

            if p_status == ProcessingStatus.COMPLETED.value:
                completed_docs += 1
            elif p_status == ProcessingStatus.PROCESSING.value:
                processing_docs += 1
            elif p_status == ProcessingStatus.FAILED.value:
                failed_docs += 1
                docs_with_failed += 1

            if len(d.chunks) == 0:
                docs_without_chunks += 1

            # Check outdated versions
            if d.versions:
                latest_v = max(d.versions, key=lambda v: v.version_number)
                if (
                    latest_job
                    and latest_job.processing_completed_at
                    and latest_v.created_at > latest_job.processing_completed_at
                    and latest_v.version_number > 1
                ):
                    outdated_count += 1

            # Evaluate readiness
            q_res = self.evaluate_document_quality(
                d, duplicate_peers=duplicate_map.get(d.id)
            )
            if q_res.readiness:
                ready_docs += 1

        # 2. Total and embedded chunks
        chunk_count_stmt = select(func.count(DocumentChunk.id))
        total_chunks = (await db.execute(chunk_count_stmt)).scalar() or 0
        # Embedded chunks = count of chunks belonging to completed documents
        embedded_chunks = sum(len(d.chunks) for d in docs if d.processing_jobs and d.processing_jobs[0].status == ProcessingStatus.COMPLETED.value)

        # 3. Subjects with vs without content
        sub_stmt = select(Subject).options(selectinload(Subject.documents))
        sub_res = await db.execute(sub_stmt)
        subjects = list(sub_res.scalars().all())

        subjects_with_content = sum(1 for s in subjects if any(len(d.chunks) > 0 for d in s.documents))
        subjects_without_content = len(subjects) - subjects_with_content

        # 4. Processing success rate
        finished = completed_docs + failed_docs
        success_rate = round(completed_docs / finished, 4) if finished > 0 else 1.0

        return ContentHealthResponse(
            documents=ContentHealthDocuments(
                total=total_docs,
                completed=completed_docs,
                processing=processing_docs,
                failed=failed_docs,
            ),
            chunks=ContentHealthChunks(
                total=total_chunks,
                embedded=embedded_chunks,
            ),
            subjects=ContentHealthSubjects(
                with_content=subjects_with_content,
                without_content=subjects_without_content,
            ),
            issues=ContentHealthIssues(
                duplicate_candidates=duplicate_count,
                outdated_candidates=outdated_count,
            ),
            summary=ContentHealthSummary(
                processing_success_rate=success_rate,
                documents_without_chunks=docs_without_chunks,
                documents_with_failed_processing=docs_with_failed,
                ready_documents=ready_docs,
            ),
        )

    async def get_document_quality_by_id(
        self,
        document_id: uuid.UUID,
        db: AsyncSession,
        check_qdrant: bool = False,
    ) -> DocumentQualityResponse:
        """Fetch and assess document quality and STAIR integrity for a specific document ID."""
        stmt = (
            select(AcademicDocument)
            .where(AcademicDocument.id == document_id)
            .options(
                selectinload(AcademicDocument.subject),
                selectinload(AcademicDocument.processing_jobs),
                selectinload(AcademicDocument.chunks),
                selectinload(AcademicDocument.versions),
            )
        )
        res = await db.execute(stmt)
        document = res.scalar_one_or_none()
        if not document:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Academic document with ID '{document_id}' not found",
            )

        # Check Qdrant point count if requested
        qdrant_points: Optional[int] = None
        if check_qdrant:
            try:
                # Count points for this document in Qdrant
                from qdrant_client.http.models import FieldCondition, Filter, MatchValue
                filter_cond = Filter(
                    must=[
                        FieldCondition(
                            key="document_id",
                            match=MatchValue(value=str(document.id)),
                        )
                    ]
                )
                if self.qdrant.client.collection_exists(self.qdrant.collection_name):
                    cnt_res = self.qdrant.client.count(
                        collection_name=self.qdrant.collection_name,
                        count_filter=filter_cond,
                    )
                    qdrant_points = cnt_res.count
            except Exception as exc:
                logger.warning(f"Failed to query Qdrant point count for {document_id}: {exc}")

        # Check duplicate peers within same subject
        sub_docs_stmt = (
            select(AcademicDocument)
            .where(AcademicDocument.subject_id == document.subject_id)
            .options(selectinload(AcademicDocument.chunks))
        )
        sub_docs = list((await db.execute(sub_docs_stmt)).scalars().all())
        dup_map = self.detect_duplicate_candidates(sub_docs)
        peer_list = dup_map.get(document.id)

        return self.evaluate_document_quality(
            document=document,
            qdrant_point_count=qdrant_points,
            duplicate_peers=peer_list,
        )

    async def list_documents_with_quality(
        self,
        db: AsyncSession,
        subject_id: Optional[uuid.UUID] = None,
        document_type: Optional[str] = None,
        quality_status: Optional[str] = None,
    ) -> List[DocumentQualityResponse]:
        """List documents annotated with calculated readiness, chunk metrics, and quality issues."""
        query = (
            select(AcademicDocument)
            .options(
                selectinload(AcademicDocument.subject),
                selectinload(AcademicDocument.processing_jobs),
                selectinload(AcademicDocument.chunks),
                selectinload(AcademicDocument.versions),
            )
            .order_by(AcademicDocument.created_at.desc())
        )
        if subject_id:
            query = query.where(AcademicDocument.subject_id == subject_id)
        if document_type:
            query = query.where(AcademicDocument.document_type == document_type.strip().lower())

        docs = list((await db.execute(query)).scalars().all())
        dup_map = self.detect_duplicate_candidates(docs)

        results: List[DocumentQualityResponse] = []
        for d in docs:
            q_res = self.evaluate_document_quality(
                d, duplicate_peers=dup_map.get(d.id)
            )
            if quality_status and quality_status.lower() != "all":
                target_stat = quality_status.strip().upper()
                if target_stat == "ISSUES" and not q_res.issues:
                    continue
                elif target_stat != "ISSUES" and q_res.status.value != target_stat:
                    continue
            results.append(q_res)

        return results

    async def reprocess_document(
        self,
        document_id: uuid.UUID,
        db: AsyncSession,
        background_tasks: Optional[BackgroundTasks] = None,
        sync: bool = False,
    ) -> DocumentProcessingJobResponse:
        """Trigger safe document reprocessing, preserving valid chunks until new extraction succeeds."""
        # 1. Verify document exists
        doc = await db.get(AcademicDocument, document_id)
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Academic document with ID '{document_id}' not found",
            )

        # 2. Prevent duplicate concurrent processing
        active_stmt = select(DocumentProcessingJob).where(
            DocumentProcessingJob.document_id == document_id,
            DocumentProcessingJob.status == ProcessingStatus.PROCESSING.value,
        )
        active_job = (await db.execute(active_stmt)).scalar_one_or_none()
        if active_job:
            logger.warning(f"Document {document_id} already has an active processing job {active_job.id}")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Document '{document_id}' is already undergoing active processing (job {active_job.id}).",
            )

        # 3. Create new processing job
        job = DocumentProcessingJob(
            document_id=document_id,
            status=ProcessingStatus.PROCESSING.value,
            processing_started_at=datetime.now(timezone.utc),
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)

        # 4. Execute synchronously or as background task
        processor = get_document_processor()
        if sync:
            logger.info(f"Running synchronous reprocessing for document {document_id}, job {job.id}")
            completed_job = await processor.process_document(document_id=document_id, job_id=job.id, session=db)
            return DocumentProcessingJobResponse(
                id=completed_job.id,
                document_id=completed_job.document_id,
                status=completed_job.status,
                processing_started_at=completed_job.processing_started_at,
                processing_completed_at=completed_job.processing_completed_at,
                error_message=completed_job.error_message,
                created_at=completed_job.created_at,
                updated_at=completed_job.updated_at,
            )
        elif background_tasks is not None:
            background_tasks.add_task(run_document_processing_task, document_id, job.id)
            logger.info(f"Enqueued background reprocessing for document {document_id}, job {job.id}")

        return DocumentProcessingJobResponse(
            id=job.id,
            document_id=job.document_id,
            status=job.status,
            processing_started_at=job.processing_started_at,
            processing_completed_at=job.processing_completed_at,
            error_message=job.error_message,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    async def check_qdrant_consistency(
        self,
        document_id: uuid.UUID,
        db: AsyncSession,
    ) -> QdrantConsistencyResponse:
        """Compare database chunk persistence against active Qdrant vector index points."""
        stmt = (
            select(AcademicDocument)
            .where(AcademicDocument.id == document_id)
            .options(selectinload(AcademicDocument.chunks))
        )
        doc = (await db.execute(stmt)).scalar_one_or_none()
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Academic document with ID '{document_id}' not found",
            )

        db_chunk_count = len(doc.chunks)
        qdrant_count = 0
        issues: List[QualityIssue] = []

        try:
            from qdrant_client.http.models import FieldCondition, Filter, MatchValue

            target_coll = self.qdrant.collection_name
            if self.qdrant.client.collection_exists(target_coll):
                count_filter = Filter(
                    must=[
                        FieldCondition(
                            key="document_id",
                            match=MatchValue(value=str(doc.id)),
                        )
                    ]
                )
                res = self.qdrant.client.count(
                    collection_name=target_coll,
                    count_filter=count_filter,
                )
                qdrant_count = res.count
        except Exception as exc:
            issues.append(
                QualityIssue(
                    code="QDRANT_UNAVAILABLE",
                    severity=QualitySeverity.HIGH,
                    message=f"Failed to query Qdrant collection: {exc}",
                )
            )

        is_consistent = (db_chunk_count == qdrant_count and db_chunk_count > 0)
        if db_chunk_count > 0 and qdrant_count == 0:
            issues.append(
                QualityIssue(
                    code="QDRANT_MISMATCH",
                    severity=QualitySeverity.HIGH,
                    message=f"Document has {db_chunk_count} chunks in database but 0 points in vector index.",
                )
            )
        elif db_chunk_count != qdrant_count:
            issues.append(
                QualityIssue(
                    code="QDRANT_MISMATCH",
                    severity=QualitySeverity.MEDIUM,
                    message=f"Chunk count ({db_chunk_count}) does not match Qdrant vector count ({qdrant_count}).",
                )
            )

        return QdrantConsistencyResponse(
            document_id=doc.id,
            title=doc.title,
            db_chunks=db_chunk_count,
            qdrant_points=qdrant_count,
            is_consistent=is_consistent,
            issues=issues,
        )


_content_health_service: Optional[ContentHealthService] = None


def get_content_health_service() -> ContentHealthService:
    """Retrieve singleton ContentHealthService instance."""
    global _content_health_service
    if _content_health_service is None:
        _content_health_service = ContentHealthService()
    return _content_health_service
