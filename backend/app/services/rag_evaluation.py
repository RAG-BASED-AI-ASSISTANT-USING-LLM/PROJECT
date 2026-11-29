import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from fastapi import HTTPException, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.academic_document import AcademicDocument
from app.db.models.document_chunk import DocumentChunk
from app.db.models.document_processing_job import DocumentProcessingJob, ProcessingStatus
from app.db.models.rag_evaluation import RAGBenchmarkItem, RAGEvaluation
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.schemas.rag_evaluation import (
    RAGBenchmarkItemCreate,
    RAGBenchmarkItemResponse,
    RAGBenchmarkItemResult,
    RAGBenchmarkRunRequest,
    RAGBenchmarkRunResponse,
    RAGCoverageResponse,
    RAGDocumentCoverageItem,
    RAGDocumentCoverageResponse,
    RAGFailuresResponse,
    RAGLatencyPercentiles,
    RAGLatencyResponse,
    RAGOverviewResponse,
    RAGQueryListResponse,
    RAGQueryResponse,
    RAGSubjectCoverageResponse,
    RAGTopicCoverageItem,
)
from app.services.retrieval import HybridRetrievalService, get_retrieval_service
from app.services.retrieval_validator import RetrievalValidationService, get_retrieval_validator

logger = logging.getLogger("app.rag_evaluation")


class RAGEvaluationService:
    """Service handling deterministic RAG quality metrics, query evaluation persistence,

    admin analytics, and controlled benchmark testing.
    """

    def __init__(
        self,
        retrieval_service: Optional[HybridRetrievalService] = None,
        validator_service: Optional[RetrievalValidationService] = None,
    ):
        self.retrieval = retrieval_service or get_retrieval_service()
        self.validator = validator_service or get_retrieval_validator()

    async def record_evaluation(
        self,
        query: str,
        user_id: Optional[uuid.UUID] = None,
        subject_id: Optional[uuid.UUID] = None,
        session_id: Optional[uuid.UUID] = None,
        chat_message_id: Optional[uuid.UUID] = None,
        retrieval_sufficient: bool = False,
        retrieved_chunk_count: int = 0,
        top_score: Optional[float] = None,
        average_retrieval_score: Optional[float] = None,
        retrieved_document_ids: Optional[List[str]] = None,
        retrieved_chunk_ids: Optional[List[str]] = None,
        retrieved_subjects: Optional[List[str]] = None,
        retrieval_latency_ms: Optional[float] = None,
        llm_latency_ms: Optional[float] = None,
        total_latency_ms: Optional[float] = None,
        answer_generated: bool = False,
        grounding_status: str = "INSUFFICIENT_CONTEXT",
        citation_count: int = 0,
        metadata_json: Optional[Dict[str, Any]] = None,
        db: Optional[AsyncSession] = None,
    ) -> Optional[RAGEvaluation]:
        """Safely record RAG evaluation metrics without breaking the calling flow on failure."""
        try:
            eval_record = RAGEvaluation(
                query=query.strip(),
                user_id=user_id,
                subject_id=subject_id,
                session_id=session_id,
                chat_message_id=chat_message_id,
                retrieval_sufficient=retrieval_sufficient,
                retrieved_chunk_count=retrieved_chunk_count,
                top_score=top_score,
                average_retrieval_score=average_retrieval_score,
                retrieved_document_ids=retrieved_document_ids or [],
                retrieved_chunk_ids=retrieved_chunk_ids or [],
                retrieved_subjects=retrieved_subjects or [],
                retrieval_latency_ms=round(retrieval_latency_ms, 2) if retrieval_latency_ms is not None else None,
                llm_latency_ms=round(llm_latency_ms, 2) if llm_latency_ms is not None else None,
                total_latency_ms=round(total_latency_ms, 2) if total_latency_ms is not None else None,
                answer_generated=answer_generated,
                grounding_status=grounding_status,
                citation_count=citation_count,
                created_at=datetime.now(timezone.utc),
                metadata_json=metadata_json or {},
            )

            if db is not None:
                db.add(eval_record)
                await db.commit()
                await db.refresh(eval_record)
                return eval_record
            else:
                async with async_session_factory() as local_db:
                    local_db.add(eval_record)
                    await local_db.commit()
                    await local_db.refresh(eval_record)
                    return eval_record
        except Exception as exc:
            logger.warning(f"Failed to persist RAG evaluation record for query '{query[:30]}...': {exc}")
            return None

    async def get_rag_overview(self, db: AsyncSession) -> RAGOverviewResponse:
        """Calculate deterministic aggregate metrics across all recorded RAG evaluations."""
        # Query aggregate counts and averages
        stmt = select(
            func.count(RAGEvaluation.id).label("total"),
            func.count(RAGEvaluation.id).filter(RAGEvaluation.grounding_status == "GROUNDED").label("grounded"),
            func.count(RAGEvaluation.id).filter(RAGEvaluation.grounding_status == "INSUFFICIENT_CONTEXT").label("insufficient"),
            func.count(RAGEvaluation.id).filter(RAGEvaluation.grounding_status == "REJECTED").label("rejected"),
            func.avg(RAGEvaluation.retrieval_latency_ms).label("avg_retrieval_latency"),
            func.avg(RAGEvaluation.llm_latency_ms).filter(RAGEvaluation.llm_latency_ms.isnot(None)).label("avg_llm_latency"),
            func.avg(RAGEvaluation.total_latency_ms).label("avg_total_latency"),
            func.avg(RAGEvaluation.top_score).filter(RAGEvaluation.top_score.isnot(None)).label("avg_top_score"),
            func.avg(RAGEvaluation.retrieved_chunk_count).label("avg_chunks"),
        )
        res = (await db.execute(stmt)).one()

        total = res.total or 0
        grounded = res.grounded or 0
        insufficient = res.insufficient or 0
        rejected = res.rejected or 0
        answer_gen_rate = round(grounded / total, 4) if total > 0 else 0.0

        # Unique documents used and subjects activity
        eval_docs_stmt = select(RAGEvaluation.retrieved_document_ids, RAGEvaluation.subject_id, RAGEvaluation.retrieval_sufficient)
        eval_rows = (await db.execute(eval_docs_stmt)).all()

        unique_doc_ids: Set[str] = set()
        active_subjects: Set[uuid.UUID] = set()
        insufficient_subjects: Set[uuid.UUID] = set()

        for doc_ids_json, subj_id, suff in eval_rows:
            if doc_ids_json and isinstance(doc_ids_json, list):
                for d_id in doc_ids_json:
                    if d_id:
                        unique_doc_ids.add(str(d_id))
            if subj_id:
                active_subjects.add(subj_id)
                if not suff:
                    insufficient_subjects.add(subj_id)

        return RAGOverviewResponse(
            total_evaluated_queries=total,
            grounded_queries=grounded,
            insufficient_context_queries=insufficient,
            rejected_queries=rejected,
            answer_generation_rate=answer_gen_rate,
            average_retrieval_latency_ms=round(float(res.avg_retrieval_latency or 0.0), 2),
            average_llm_latency_ms=round(float(res.avg_llm_latency or 0.0), 2),
            average_total_latency_ms=round(float(res.avg_total_latency or 0.0), 2),
            average_top_retrieval_score=round(float(res.avg_top_score or 0.0), 4),
            average_retrieved_chunks=round(float(res.avg_chunks or 0.0), 2),
            unique_documents_used=len(unique_doc_ids),
            subjects_with_activity=len(active_subjects),
            subjects_with_insufficient_retrieval=len(insufficient_subjects),
        )

    async def get_rag_queries(
        self,
        db: AsyncSession,
        status_filter: Optional[str] = None,
        subject_id: Optional[uuid.UUID] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> RAGQueryListResponse:
        """Retrieve paginated list of RAG evaluation logs."""
        query = (
            select(RAGEvaluation)
            .options(
                selectinload(RAGEvaluation.user),
                selectinload(RAGEvaluation.subject),
            )
            .order_by(desc(RAGEvaluation.created_at))
        )
        if status_filter:
            query = query.where(RAGEvaluation.grounding_status == status_filter.strip().upper())
        if subject_id:
            query = query.where(RAGEvaluation.subject_id == subject_id)

        count_stmt = select(func.count(RAGEvaluation.id))
        if status_filter:
            count_stmt = count_stmt.where(RAGEvaluation.grounding_status == status_filter.strip().upper())
        if subject_id:
            count_stmt = count_stmt.where(RAGEvaluation.subject_id == subject_id)
        total_count = (await db.execute(count_stmt)).scalar() or 0

        rows = (await db.execute(query.limit(limit).offset(offset))).scalars().all()

        items: List[RAGQueryResponse] = []
        for r in rows:
            rej_reason = r.metadata_json.get("rejection_reason") if r.metadata_json else None
            items.append(
                RAGQueryResponse(
                    id=r.id,
                    query=r.query,
                    user_id=r.user_id,
                    username=r.user.username if r.user else None,
                    subject_code=r.subject.code if r.subject else (r.retrieved_subjects[0] if r.retrieved_subjects else None),
                    subject_name=r.subject.name if r.subject else None,
                    retrieval_sufficient=r.retrieval_sufficient,
                    retrieved_chunk_count=r.retrieved_chunk_count,
                    top_score=r.top_score,
                    average_retrieval_score=r.average_retrieval_score,
                    retrieval_latency_ms=r.retrieval_latency_ms,
                    llm_latency_ms=r.llm_latency_ms,
                    total_latency_ms=r.total_latency_ms,
                    grounding_status=r.grounding_status,
                    citation_count=r.citation_count,
                    created_at=r.created_at,
                    rejection_reason=rej_reason,
                )
            )

        return RAGQueryListResponse(
            items=items,
            total=total_count,
            limit=limit,
            offset=offset,
        )

    async def get_rag_failures(self, db: AsyncSession, limit: int = 20) -> RAGFailuresResponse:
        """Analyze and group retrieval failures, frequent rejections, and low-scoring queries."""
        # 1. Frequently rejected queries
        rej_stmt = (
            select(
                RAGEvaluation.query,
                func.count(RAGEvaluation.id).label("count"),
                func.max(RAGEvaluation.created_at).label("last_attempted"),
            )
            .where(RAGEvaluation.grounding_status == "REJECTED")
            .group_by(RAGEvaluation.query)
            .order_by(desc("count"))
            .limit(limit)
        )
        rej_rows = (await db.execute(rej_stmt)).all()
        frequently_rejected = [
            {
                "query": r.query,
                "count": r.count,
                "last_attempted": r.last_attempted.isoformat() if r.last_attempted else None,
            }
            for r in rej_rows
        ]

        # 2. Insufficient context queries
        ins_stmt = (
            select(
                RAGEvaluation.query,
                func.count(RAGEvaluation.id).label("count"),
                func.max(RAGEvaluation.created_at).label("last_attempted"),
                func.avg(RAGEvaluation.top_score).label("avg_top_score"),
            )
            .where(RAGEvaluation.grounding_status == "INSUFFICIENT_CONTEXT")
            .group_by(RAGEvaluation.query)
            .order_by(desc("count"))
            .limit(limit)
        )
        ins_rows = (await db.execute(ins_stmt)).all()
        insufficient_queries = [
            {
                "query": r.query,
                "count": r.count,
                "last_attempted": r.last_attempted.isoformat() if r.last_attempted else None,
                "avg_top_score": round(float(r.avg_top_score), 4) if r.avg_top_score else None,
            }
            for r in ins_rows
        ]

        # 3. Low scoring queries (score < 0.65)
        low_stmt = (
            select(
                RAGEvaluation.query,
                RAGEvaluation.top_score,
                RAGEvaluation.grounding_status,
                RAGEvaluation.created_at,
            )
            .where(RAGEvaluation.top_score.isnot(None), RAGEvaluation.top_score < 0.65)
            .order_by(RAGEvaluation.top_score.asc())
            .limit(limit)
        )
        low_rows = (await db.execute(low_stmt)).all()
        low_scoring = [
            {
                "query": r.query,
                "top_score": round(float(r.top_score), 4) if r.top_score else None,
                "grounding_status": r.grounding_status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in low_rows
        ]

        total_failures = len(frequently_rejected) + len(insufficient_queries)
        return RAGFailuresResponse(
            total_failures=total_failures,
            frequently_rejected_queries=frequently_rejected,
            insufficient_context_queries=insufficient_queries,
            low_scoring_queries=low_scoring,
        )

    async def get_rag_subjects(self, db: AsyncSession) -> List[RAGSubjectCoverageResponse]:
        """Subject-level knowledge base grounding and retrieval coverage breakdown."""
        subj_stmt = select(Subject).options(
            selectinload(Subject.documents).selectinload(AcademicDocument.processing_jobs),
            selectinload(Subject.documents).selectinload(AcademicDocument.chunks),
        )
        subjects = list((await db.execute(subj_stmt)).scalars().all())

        # Load evaluations by subject_id
        eval_counts_stmt = select(
            RAGEvaluation.subject_id,
            func.count(RAGEvaluation.id).label("total"),
            func.count(RAGEvaluation.id).filter(RAGEvaluation.grounding_status == "GROUNDED").label("grounded"),
            func.count(RAGEvaluation.id).filter(RAGEvaluation.retrieval_sufficient == False).label("insufficient"),
        ).group_by(RAGEvaluation.subject_id)
        eval_counts = {r.subject_id: r for r in (await db.execute(eval_counts_stmt)).all()}

        results: List[RAGSubjectCoverageResponse] = []
        for s in subjects:
            docs = s.documents or []
            total_docs = len(docs)
            ready_docs = sum(
                1 for d in docs
                if d.processing_jobs and d.processing_jobs[0].status == ProcessingStatus.COMPLETED.value and len(d.chunks) > 0
            )
            total_chunks = sum(len(d.chunks) for d in docs)

            eval_stat = eval_counts.get(s.id)
            eval_total = eval_stat.total if eval_stat else 0
            eval_grounded = eval_stat.grounded if eval_stat else 0
            eval_insufficient = eval_stat.insufficient if eval_stat else 0
            g_rate = round(eval_grounded / eval_total, 4) if eval_total > 0 else 0.0

            results.append(
                RAGSubjectCoverageResponse(
                    subject_id=s.id,
                    subject_code=s.code,
                    subject_name=s.name,
                    branch=s.branch,
                    semester=s.semester,
                    total_documents=total_docs,
                    ready_documents=ready_docs,
                    total_chunks=total_chunks,
                    evaluated_queries=eval_total,
                    grounded_queries=eval_grounded,
                    insufficient_queries=eval_insufficient,
                    grounding_rate=g_rate,
                )
            )

        return results

    async def get_rag_documents(self, db: AsyncSession, limit: int = 20) -> RAGDocumentCoverageResponse:
        """Inspect document retrieval distribution: top retrieved vs. never retrieved."""
        # 1. Fetch all documents
        doc_stmt = select(AcademicDocument).options(selectinload(AcademicDocument.subject))
        all_docs = list((await db.execute(doc_stmt)).scalars().all())

        # 2. Count occurrences of document_id in RAGEvaluation.retrieved_document_ids
        evals_stmt = select(RAGEvaluation.retrieved_document_ids, RAGEvaluation.created_at)
        eval_rows = (await db.execute(evals_stmt)).all()

        retrieval_counts: Dict[str, int] = {}
        last_retrieved: Dict[str, datetime] = {}

        for doc_ids_json, dt in eval_rows:
            if doc_ids_json and isinstance(doc_ids_json, list):
                for raw_id in doc_ids_json:
                    s_id = str(raw_id).strip()
                    retrieval_counts[s_id] = retrieval_counts.get(s_id, 0) + 1
                    if s_id not in last_retrieved or dt > last_retrieved[s_id]:
                        last_retrieved[s_id] = dt

        top_items: List[RAGDocumentCoverageItem] = []
        never_items: List[RAGDocumentCoverageItem] = []

        for d in all_docs:
            d_str = str(d.id)
            cnt = retrieval_counts.get(d_str, 0)
            item = RAGDocumentCoverageItem(
                document_id=d.id,
                title=d.title,
                subject_code=d.subject.code if d.subject else None,
                retrieval_count=cnt,
                last_retrieved_at=last_retrieved.get(d_str),
                is_never_retrieved=(cnt == 0),
            )
            if cnt > 0:
                top_items.append(item)
            else:
                never_items.append(item)

        top_items.sort(key=lambda x: x.retrieval_count, reverse=True)

        return RAGDocumentCoverageResponse(
            total_documents=len(all_docs),
            never_retrieved_count=len(never_items),
            top_retrieved_documents=top_items[:limit],
            never_retrieved_documents=never_items[:limit],
        )

    def _calculate_percentiles(self, values: List[float]) -> RAGLatencyPercentiles:
        """Helper to calculate min, max, avg, p50, and p95 from latency values."""
        if not values:
            return RAGLatencyPercentiles(average=0.0, min=0.0, max=0.0, p50=0.0, p95=0.0)
        sorted_vals = sorted(values)
        n = len(sorted_vals)
        avg_val = sum(sorted_vals) / n
        min_val = sorted_vals[0]
        max_val = sorted_vals[-1]
        p50_val = sorted_vals[int(n * 0.50)]
        p95_idx = min(int(n * 0.95), n - 1)
        p95_val = sorted_vals[p95_idx]
        return RAGLatencyPercentiles(
            average=round(avg_val, 2),
            min=round(min_val, 2),
            max=round(max_val, 2),
            p50=round(p50_val, 2),
            p95=round(p95_val, 2),
        )

    async def get_rag_latency(self, db: AsyncSession) -> RAGLatencyResponse:
        """Calculate retrieval, LLM, and end-to-end latency percentiles."""
        stmt = select(
            RAGEvaluation.retrieval_latency_ms,
            RAGEvaluation.llm_latency_ms,
            RAGEvaluation.total_latency_ms,
        ).where(RAGEvaluation.total_latency_ms.isnot(None))
        rows = (await db.execute(stmt)).all()

        retrieval_vals = [r.retrieval_latency_ms for r in rows if r.retrieval_latency_ms is not None]
        llm_vals = [r.llm_latency_ms for r in rows if r.llm_latency_ms is not None]
        total_vals = [r.total_latency_ms for r in rows if r.total_latency_ms is not None]

        return RAGLatencyResponse(
            retrieval_latency=self._calculate_percentiles(retrieval_vals),
            llm_latency=self._calculate_percentiles(llm_vals),
            total_latency=self._calculate_percentiles(total_vals),
            sample_count=len(rows),
        )

    async def get_rag_coverage(self, db: AsyncSession) -> RAGCoverageResponse:
        """Combine subject and module/topic coverage metrics."""
        subjects = await self.get_rag_subjects(db)

        # Aggregate module / topic activity from RAGEvaluation metadata_json
        eval_stmt = select(RAGEvaluation.metadata_json, RAGEvaluation.grounding_status)
        eval_rows = (await db.execute(eval_stmt)).all()

        topic_stats: Dict[Tuple[Optional[str], Optional[str]], Dict[str, int]] = {}
        for meta, status_val in eval_rows:
            if not meta or not isinstance(meta, dict):
                continue
            module = meta.get("module")
            topic = meta.get("topic")
            if not module and not topic:
                continue
            key = (str(module) if module else None, str(topic) if topic else None)
            if key not in topic_stats:
                topic_stats[key] = {"total": 0, "grounded": 0, "insufficient": 0}
            topic_stats[key]["total"] += 1
            if status_val == "GROUNDED":
                topic_stats[key]["grounded"] += 1
            else:
                topic_stats[key]["insufficient"] += 1

        topic_items: List[RAGTopicCoverageItem] = [
            RAGTopicCoverageItem(
                module=mod,
                topic=top,
                query_count=st["total"],
                grounded_count=st["grounded"],
                insufficient_count=st["insufficient"],
            )
            for (mod, top), st in topic_stats.items()
        ]
        topic_items.sort(key=lambda x: x.query_count, reverse=True)

        return RAGCoverageResponse(
            subjects=subjects,
            topics=topic_items,
        )

    # ==========================================================================
    # BENCHMARK FRAMEWORK METHODS
    # ==========================================================================

    async def get_benchmarks(
        self,
        db: AsyncSession,
        is_active: Optional[bool] = None,
    ) -> List[RAGBenchmarkItemResponse]:
        """Fetch controlled academic benchmark reference questions."""
        stmt = select(RAGBenchmarkItem).order_by(RAGBenchmarkItem.created_at.asc())
        if is_active is not None:
            stmt = stmt.where(RAGBenchmarkItem.is_active == is_active)
        items = (await db.execute(stmt)).scalars().all()
        return [RAGBenchmarkItemResponse.model_validate(i) for i in items]

    async def create_benchmark(
        self,
        item: RAGBenchmarkItemCreate,
        db: AsyncSession,
    ) -> RAGBenchmarkItemResponse:
        """Add a controlled academic reference question to the benchmark suite."""
        benchmark = RAGBenchmarkItem(
            question=item.question.strip(),
            expected_subject_code=item.expected_subject_code.strip().upper() if item.expected_subject_code else None,
            expected_topic=item.expected_topic.strip() if item.expected_topic else None,
            expected_module=item.expected_module.strip() if item.expected_module else None,
            expected_document_ids=item.expected_document_ids or [],
            expected_chunk_ids=item.expected_chunk_ids or [],
            expected_answer=item.expected_answer.strip() if item.expected_answer else None,
            category=item.category or "CONCEPT",
            difficulty=item.difficulty or "MEDIUM",
            is_active=item.is_active,
            created_at=datetime.now(timezone.utc),
            metadata_json=item.metadata_json or {},
        )
        db.add(benchmark)
        await db.commit()
        await db.refresh(benchmark)
        return RAGBenchmarkItemResponse.model_validate(benchmark)

    async def run_benchmark_evaluation(
        self,
        request: RAGBenchmarkRunRequest,
        db: AsyncSession,
    ) -> RAGBenchmarkRunResponse:
        """Run controlled benchmark queries through actual retrieval and validation.

        Measures deterministic metrics (top score, retrieval sufficiency, latency, subject match)
        without claiming unsupported accuracy percentages.
        """
        stmt = select(RAGBenchmarkItem).where(RAGBenchmarkItem.is_active == True)
        if request.benchmark_ids:
            stmt = stmt.where(RAGBenchmarkItem.id.in_(request.benchmark_ids))
        stmt = stmt.limit(request.limit)
        items = list((await db.execute(stmt)).scalars().all())

        if not items:
            return RAGBenchmarkRunResponse(
                total_evaluated=0,
                sufficient_retrieval_count=0,
                grounded_count=0,
                subject_match_count=0,
                average_retrieval_latency_ms=0.0,
                average_score=0.0,
                results=[],
                note="No active benchmark items found matching request criteria.",
            )

        results: List[RAGBenchmarkItemResult] = []
        sufficient_cnt = 0
        grounded_cnt = 0
        subj_match_cnt = 0
        latencies: List[float] = []
        scores: List[float] = []

        for item in items:
            t0 = time.perf_counter()
            retrieved_chunks = await self.retrieval.search(
                query=item.question,
                top_k=4,
                db_session=db,
            )
            lat_ms = (time.perf_counter() - t0) * 1000
            latencies.append(lat_ms)

            validation = self.validator.validate(
                retrieved_chunks=retrieved_chunks,
                query=item.question,
            )

            retrieved_subjs: List[str] = []
            for c in retrieved_chunks:
                m = c.get("metadata", {})
                code = m.get("subject_code") or m.get("subject")
                if code and str(code) not in retrieved_subjs:
                    retrieved_subjs.append(str(code))

            top_sc = validation.top_score if validation.top_score is not None else 0.0
            if top_sc > 0:
                scores.append(top_sc)

            is_suff = validation.is_valid
            if is_suff:
                sufficient_cnt += 1
                grounded_cnt += 1

            matched_subj = False
            if item.expected_subject_code:
                exp_clean = item.expected_subject_code.strip().upper()
                matched_subj = any(exp_clean in s.upper() for s in retrieved_subjs)
                if matched_subj:
                    subj_match_cnt += 1

            results.append(
                RAGBenchmarkItemResult(
                    benchmark_id=item.id,
                    question=item.question,
                    expected_subject=item.expected_subject_code,
                    retrieved_subjects=retrieved_subjs,
                    top_score=top_sc,
                    retrieval_sufficient=is_suff,
                    grounding_status="GROUNDED" if is_suff else "INSUFFICIENT_CONTEXT",
                    citation_count=len(validation.accepted_chunks),
                    is_subject_matched=matched_subj,
                    retrieval_latency_ms=round(lat_ms, 2),
                )
            )

        avg_lat = sum(latencies) / len(latencies) if latencies else 0.0
        avg_sc = sum(scores) / len(scores) if scores else 0.0

        return RAGBenchmarkRunResponse(
            total_evaluated=len(items),
            sufficient_retrieval_count=sufficient_cnt,
            grounded_count=grounded_cnt,
            subject_match_count=subj_match_cnt,
            average_retrieval_latency_ms=round(avg_lat, 2),
            average_score=round(avg_sc, 4),
            results=results,
            note="Benchmark execution complete with deterministic retrieval and grounding metrics.",
        )


_rag_evaluation_service: Optional[RAGEvaluationService] = None


def get_rag_evaluation_service() -> RAGEvaluationService:
    """Retrieve singleton instance of RAGEvaluationService."""
    global _rag_evaluation_service
    if _rag_evaluation_service is None:
        _rag_evaluation_service = RAGEvaluationService()
    return _rag_evaluation_service
