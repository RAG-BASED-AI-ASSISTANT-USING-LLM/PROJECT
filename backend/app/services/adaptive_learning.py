import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.db.models.academic_document import AcademicDocument
from app.db.models.daily_task import DailyTask
from app.db.models.document_chunk import DocumentChunk
from app.db.models.learning_activity import LearningActivity
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.schemas.adaptive import (
    AdaptiveNextResponse,
    AdaptiveRecommendation,
    AdaptiveRecommendationsResponse,
    AdaptiveStudyPlanDay,
    AdaptiveStudyPlanResponse,
    AdaptiveSubjectInfo,
)
from app.services.progress import progress_service

logger = logging.getLogger(__name__)


class AdaptiveLearningService:
    """Deterministic Adaptive Learning Engine for KTU students.

    Analyzes student learning activities, quiz performance, weak topics, and KTU curriculum
    to produce explainable next learning recommendations and multi-day study plans.
    """

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._rec_cache: Dict[str, Tuple[float, Any]] = {}

    def invalidate_cache(self, user_id: Any) -> None:
        """Invalidate cached next recommendation for user."""
        self._rec_cache.pop(str(user_id), None)

    async def build_adaptive_context(
        self,
        user: User,
        db: AsyncSession,
    ) -> Dict[str, Any]:
        """Aggregate authenticated student's grounded activities, quiz outcomes, tasks, and curriculum status.

        Returns an internal context dictionary used for deterministic recommendation evaluation.
        """
        user_id = user.id
        now = datetime.now(timezone.utc)
        recent_cutoff = now - timedelta(days=self.settings.ADAPTIVE_RECENT_DAYS)
        aging_cutoff = now - timedelta(days=self.settings.ADAPTIVE_AGING_DAYS)

        # 1. Fetch Student Profile for branch and semester context
        branch = "CSE"
        semester = "S7"
        if user.profile:
            branch = user.profile.branch
            semester = user.profile.active_semester
        else:
            p_stmt = select(StudentProfile).where(StudentProfile.user_id == user_id)
            prof_res = (await db.execute(p_stmt)).scalar_one_or_none()
            if prof_res:
                branch = prof_res.branch
                semester = prof_res.active_semester

        # 2. Fetch Verified Weak Topics from Phase 6D Progress Intelligence
        weak_topics_res = await progress_service.get_weak_topics(user, db)
        weak_topics = weak_topics_res.items

        # 3. Fetch Grounded Learning Activities for this student only (limit to recent 50)
        act_stmt = (
            select(LearningActivity)
            .options(selectinload(LearningActivity.subject))
            .where(
                LearningActivity.user_id == user_id,
                LearningActivity.subject_id.isnot(None),
                LearningActivity.topic.isnot(None),
                LearningActivity.topic != "",
            )
            .order_by(LearningActivity.created_at.desc())
            .limit(50)
        )
        all_acts = list((await db.execute(act_stmt)).scalars().all())

        # Filter strictly for genuine grounded academic interactions (reject ungrounded/rejected items)
        grounded_acts = [
            a
            for a in all_acts
            if a.metadata_json is None
            or (
                a.metadata_json.get("grounded") is not False
                and a.metadata_json.get("retrieval_sufficient") is not False
            )
        ]

        # Categorize activities by recency
        recent_acts: List[LearningActivity] = []
        aging_acts: List[LearningActivity] = []
        old_acts: List[LearningActivity] = []

        for a in grounded_acts:
            created = a.created_at if a.created_at.tzinfo else a.created_at.replace(tzinfo=timezone.utc)
            if created >= recent_cutoff:
                recent_acts.append(a)
            elif created >= aging_cutoff:
                aging_acts.append(a)
            else:
                old_acts.append(a)

        # 4. Fetch Recent Daily Tasks to avoid immediate repetition
        task_stmt = (
            select(DailyTask)
            .where(DailyTask.user_id == user_id)
            .order_by(DailyTask.created_at.desc())
            .limit(10)
        )
        recent_tasks = list((await db.execute(task_stmt)).scalars().all())
        recent_task_topics = {t.topic.strip().lower() for t in recent_tasks if t.topic}

        # 5. Determine Active vs Inactive Subjects in student's branch/semester
        # First find all subjects matching branch and semester that have academic documents
        subj_stmt = (
            select(Subject)
            .where(Subject.branch == branch, Subject.semester == semester)
            .order_by(Subject.code)
        )
        curriculum_subjs = list((await db.execute(subj_stmt)).scalars().all())

        # If no subjects match branch/semester, fallback to any subjects with documents
        if not curriculum_subjs:
            fb_stmt = (
                select(Subject)
                .order_by(Subject.code)
            )
            curriculum_subjs = list((await db.execute(fb_stmt)).scalars().all())

        # Determine which subjects have student activity
        active_subject_ids: Set[uuid.UUID] = {
            a.subject_id for a in grounded_acts if a.subject_id
        }
        for t in recent_tasks:
            if t.subject_id:
                active_subject_ids.add(t.subject_id)

        inactive_subjects = [s for s in curriculum_subjs if s.id not in active_subject_ids]
        active_subjects = [s for s in curriculum_subjs if s.id in active_subject_ids]

        return {
            "user_id": user_id,
            "branch": branch,
            "semester": semester,
            "weak_topics": weak_topics,
            "grounded_acts": grounded_acts,
            "recent_acts": recent_acts,
            "aging_acts": aging_acts,
            "old_acts": old_acts,
            "recent_tasks": recent_tasks,
            "recent_task_topics": recent_task_topics,
            "curriculum_subjects": curriculum_subjs,
            "active_subjects": active_subjects,
            "inactive_subjects": inactive_subjects,
            "last_activity_at": grounded_acts[0].created_at if grounded_acts else None,
        }

    async def _resolve_topic_for_subject(
        self,
        subject: Subject,
        db: AsyncSession,
    ) -> Tuple[str, str]:
        """Deterministically extract a valid KTU topic and module for a subject from its document chunks."""
        chunk_stmt = (
            select(DocumentChunk)
            .join(AcademicDocument, DocumentChunk.document_id == AcademicDocument.id)
            .where(AcademicDocument.subject_id == subject.id)
            .order_by(DocumentChunk.chunk_index)
            .limit(1)
        )
        chunk = (await db.execute(chunk_stmt)).scalar_one_or_none()
        if chunk:
            meta = chunk.metadata_json or {}
            topic = meta.get("topic") or meta.get("title") or "Course Introduction"
            module = meta.get("module") or "Module 1"
            return topic.strip(), module.strip()

        # Fallback to document title if chunks not loaded
        doc_stmt = (
            select(AcademicDocument)
            .where(AcademicDocument.subject_id == subject.id)
            .limit(1)
        )
        doc = (await db.execute(doc_stmt)).scalar_one_or_none()
        if doc:
            return doc.title.strip(), "Module 1"

        return f"{subject.name} Overview", "Module 1"

    async def _get_subject_by_code(
        self,
        subject_code: str,
        curriculum_subjs: List[Subject],
        db: AsyncSession,
    ) -> Optional[Subject]:
        """Find Subject entity matching code from pre-fetched list or database query."""
        for s in curriculum_subjs:
            if s.code.upper() == subject_code.upper():
                return s
        stmt = select(Subject).where(Subject.code == subject_code.upper()).limit(1)
        return (await db.execute(stmt)).scalar_one_or_none()

    async def get_next_recommendation(
        self,
        user: User,
        db: AsyncSession,
    ) -> AdaptiveNextResponse:
        """Deterministically calculate the single highest-priority next learning action for the student."""
        import time
        cache_key = str(user.id)
        now_ts = time.time()
        if cache_key in self._rec_cache:
            ts, cached_rec = self._rec_cache[cache_key]
            if now_ts - ts < 60:
                return cached_rec

        context = await self.build_adaptive_context(user, db)

        # Evaluate deterministic priority order
        rec = await self._evaluate_top_recommendation(context, db)
        if not rec:
            res = AdaptiveNextResponse(
                has_recommendation=False,
                message="No academic curriculum or learning history available.",
            )
            self._rec_cache[cache_key] = (now_ts, res)
            return res

        res = AdaptiveNextResponse(
            has_recommendation=True,
            recommendation_type=rec.recommendation_type,
            priority=rec.priority,
            subject_id=rec.subject_id,
            subject_code=rec.subject_code,
            subject_name=rec.subject_name,
            subject=rec.subject,
            module=rec.module,
            topic=rec.topic,
            reason=rec.reason,
            suggested_activity=rec.suggested_activity,
            estimated_minutes=rec.estimated_minutes,
            source=rec.source,
            generated_from=rec.generated_from,
        )
        self._rec_cache[cache_key] = (now_ts, res)
        return res

    async def _evaluate_top_recommendation(
        self,
        context: Dict[str, Any],
        db: AsyncSession,
    ) -> Optional[AdaptiveRecommendation]:
        """Internal helper implementing deterministic priority scoring (Weak > Recent > Inactive > Old)."""
        weak_topics = context["weak_topics"]
        recent_acts = context["recent_acts"]
        old_acts = context["old_acts"] + context["aging_acts"]
        inactive_subjs = context["inactive_subjects"]
        curriculum_subjs = context["curriculum_subjects"]

        # PRIORITY 1 — WEAK TOPIC
        if weak_topics:
            top_weak = weak_topics[0]
            subj = None
            if top_weak.subject_code:
                subj = await self._get_subject_by_code(top_weak.subject_code, curriculum_subjs, db)

            subj_info = (
                AdaptiveSubjectInfo(id=subj.id, code=subj.code, name=subj.name)
                if subj
                else (
                    AdaptiveSubjectInfo(code=top_weak.subject_code or "KTU", name=top_weak.subject_code or "Subject")
                    if top_weak.subject_code
                    else None
                )
            )

            return AdaptiveRecommendation(
                recommendation_type="REVIEW_WEAK_TOPIC",
                priority="HIGH",
                subject_id=subj.id if subj else None,
                subject_code=subj.code if subj else top_weak.subject_code,
                subject_name=subj.name if subj else None,
                subject=subj_info,
                module=top_weak.module or "Module 1",
                topic=top_weak.topic,
                reason=top_weak.reason or "Recent knowledge check score was below the passing threshold.",
                suggested_activity="QUIZ",
                estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                source="QUIZ_PERFORMANCE",
                generated_from="QUIZ_ATTEMPT",
            )

        # PRIORITY 2 — RECENTLY STUDIED TOPIC (<= ADAPTIVE_RECENT_DAYS)
        if recent_acts:
            top_act = recent_acts[0]
            subj = top_act.subject
            subj_info = (
                AdaptiveSubjectInfo(id=subj.id, code=subj.code, name=subj.name)
                if subj
                else None
            )

            return AdaptiveRecommendation(
                recommendation_type="REINFORCE_RECENT_TOPIC",
                priority="MEDIUM",
                subject_id=top_act.subject_id,
                subject_code=subj.code if subj else None,
                subject_name=subj.name if subj else None,
                subject=subj_info,
                module=top_act.module or "Module 1",
                topic=top_act.topic,
                reason=f"Reinforce your recently studied topic '{top_act.topic}' with a short recall or practice check.",
                suggested_activity="PRACTICE_TOPIC",
                estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                source="RECENT_LEARNING",
                generated_from="LEARNING_ACTIVITY",
            )

        # PRIORITY 3 — INACTIVE SUBJECT (Not yet started in student's curriculum)
        if inactive_subjs:
            top_inactive = inactive_subjs[0]
            topic, module = await self._resolve_topic_for_subject(top_inactive, db)
            subj_info = AdaptiveSubjectInfo(
                id=top_inactive.id,
                code=top_inactive.code,
                name=top_inactive.name,
            )

            return AdaptiveRecommendation(
                recommendation_type="START_NEW_SUBJECT",
                priority="LOW" if context["grounded_acts"] else "MEDIUM",
                subject_id=top_inactive.id,
                subject_code=top_inactive.code,
                subject_name=top_inactive.name,
                subject=subj_info,
                module=module,
                topic=topic,
                reason=f"Recommended because you have not studied {top_inactive.code} ({top_inactive.name}) yet.",
                suggested_activity="REVIEW",
                estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                source="CURRICULUM_SYLLABUS",
                generated_from="KTU_SYLLABUS",
            )

        # PRIORITY 4 — REVIEW OLD LEARNING (> ADAPTIVE_RECENT_DAYS)
        if old_acts:
            top_old = old_acts[0]
            subj = top_old.subject
            subj_info = (
                AdaptiveSubjectInfo(id=subj.id, code=subj.code, name=subj.name)
                if subj
                else None
            )

            return AdaptiveRecommendation(
                recommendation_type="REVIEW_OLD_TOPIC",
                priority="MEDIUM",
                subject_id=top_old.subject_id,
                subject_code=subj.code if subj else None,
                subject_name=subj.name if subj else None,
                subject=subj_info,
                module=top_old.module or "Module 1",
                topic=top_old.topic,
                reason=f"Revisit '{top_old.topic}' to refresh your memory and retain key concepts.",
                suggested_activity="REVIEW",
                estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                source="HISTORICAL_ACTIVITY",
                generated_from="PAST_LEARNING",
            )

        # Fallback: if student has curriculum subjects with documents, recommend first subject topic
        if curriculum_subjs:
            fallback_subj = curriculum_subjs[0]
            topic, module = await self._resolve_topic_for_subject(fallback_subj, db)
            subj_info = AdaptiveSubjectInfo(
                id=fallback_subj.id,
                code=fallback_subj.code,
                name=fallback_subj.name,
            )
            return AdaptiveRecommendation(
                recommendation_type="START_NEW_SUBJECT",
                priority="LOW",
                subject_id=fallback_subj.id,
                subject_code=fallback_subj.code,
                subject_name=fallback_subj.name,
                subject=subj_info,
                module=module,
                topic=topic,
                reason=f"Recommended because you have not studied {fallback_subj.code} yet.",
                suggested_activity="REVIEW",
                estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                source="CURRICULUM_SYLLABUS",
                generated_from="KTU_SYLLABUS",
            )

        return None

    async def get_recommendations(
        self,
        user: User,
        db: AsyncSession,
        limit: Optional[int] = None,
    ) -> AdaptiveRecommendationsResponse:
        """Produce an ordered, non-repeating list of personalized learning recommendations."""
        max_recs = limit or self.settings.ADAPTIVE_MAX_RECOMMENDATIONS
        context = await self.build_adaptive_context(user, db)

        recs: List[AdaptiveRecommendation] = []
        seen_topics: Set[str] = set()

        weak_topics = context["weak_topics"]
        recent_acts = context["recent_acts"]
        old_acts = context["old_acts"] + context["aging_acts"]
        inactive_subjs = context["inactive_subjects"]
        curriculum_subjs = context["curriculum_subjects"]

        # 1. Add Weak Topics (Priority 1 - HIGH)
        for wt in weak_topics:
            if len(recs) >= max_recs:
                break
            t_key = wt.topic.strip().lower()
            if t_key in seen_topics:
                continue

            subj = None
            if wt.subject_code:
                subj = await self._get_subject_by_code(wt.subject_code, curriculum_subjs, db)

            subj_info = (
                AdaptiveSubjectInfo(id=subj.id, code=subj.code, name=subj.name)
                if subj
                else (
                    AdaptiveSubjectInfo(code=wt.subject_code or "KTU", name=wt.subject_code or "Subject")
                    if wt.subject_code
                    else None
                )
            )

            recs.append(
                AdaptiveRecommendation(
                    recommendation_type="REVIEW_WEAK_TOPIC",
                    priority="HIGH",
                    subject_id=subj.id if subj else None,
                    subject_code=subj.code if subj else wt.subject_code,
                    subject_name=subj.name if subj else None,
                    subject=subj_info,
                    module=wt.module or "Module 1",
                    topic=wt.topic,
                    reason=wt.reason or "Recent knowledge check score was below the passing threshold.",
                    suggested_activity="QUIZ",
                    estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                    source="QUIZ_PERFORMANCE",
                    generated_from="QUIZ_ATTEMPT",
                )
            )
            seen_topics.add(t_key)

        # 2. Add Recent Topic Reinforcements (Priority 2 - MEDIUM)
        for act in recent_acts:
            if len(recs) >= max_recs:
                break
            if not act.topic:
                continue
            t_key = act.topic.strip().lower()
            if t_key in seen_topics:
                continue

            subj = act.subject
            subj_info = (
                AdaptiveSubjectInfo(id=subj.id, code=subj.code, name=subj.name)
                if subj
                else None
            )

            recs.append(
                AdaptiveRecommendation(
                    recommendation_type="REINFORCE_RECENT_TOPIC",
                    priority="MEDIUM",
                    subject_id=act.subject_id,
                    subject_code=subj.code if subj else None,
                    subject_name=subj.name if subj else None,
                    subject=subj_info,
                    module=act.module or "Module 1",
                    topic=act.topic,
                    reason=f"Reinforce your recently studied topic '{act.topic}' with a short recall or practice check.",
                    suggested_activity="PRACTICE_TOPIC",
                    estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                    source="RECENT_LEARNING",
                    generated_from="LEARNING_ACTIVITY",
                )
            )
            seen_topics.add(t_key)

        # 3. Add Inactive Subject Recommendations (Priority 3 - LOW / MEDIUM)
        for in_subj in inactive_subjs:
            if len(recs) >= max_recs:
                break
            topic, module = await self._resolve_topic_for_subject(in_subj, db)
            t_key = topic.strip().lower()
            if t_key in seen_topics:
                continue

            subj_info = AdaptiveSubjectInfo(
                id=in_subj.id,
                code=in_subj.code,
                name=in_subj.name,
            )

            recs.append(
                AdaptiveRecommendation(
                    recommendation_type="START_NEW_SUBJECT",
                    priority="LOW",
                    subject_id=in_subj.id,
                    subject_code=in_subj.code,
                    subject_name=in_subj.name,
                    subject=subj_info,
                    module=module,
                    topic=topic,
                    reason=f"Recommended because you have not studied {in_subj.code} ({in_subj.name}) yet.",
                    suggested_activity="REVIEW",
                    estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                    source="CURRICULUM_SYLLABUS",
                    generated_from="KTU_SYLLABUS",
                )
            )
            seen_topics.add(t_key)

        # 4. Add Historical / Old Learning Reviews (Priority 4 - MEDIUM)
        for act in old_acts:
            if len(recs) >= max_recs:
                break
            if not act.topic:
                continue
            t_key = act.topic.strip().lower()
            if t_key in seen_topics:
                continue

            subj = act.subject
            subj_info = (
                AdaptiveSubjectInfo(id=subj.id, code=subj.code, name=subj.name)
                if subj
                else None
            )

            recs.append(
                AdaptiveRecommendation(
                    recommendation_type="REVIEW_OLD_TOPIC",
                    priority="MEDIUM",
                    subject_id=act.subject_id,
                    subject_code=subj.code if subj else None,
                    subject_name=subj.name if subj else None,
                    subject=subj_info,
                    module=act.module or "Module 1",
                    topic=act.topic,
                    reason=f"Revisit '{act.topic}' to refresh your memory and retain key concepts.",
                    suggested_activity="REVIEW",
                    estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                    source="HISTORICAL_ACTIVITY",
                    generated_from="PAST_LEARNING",
                )
            )
            seen_topics.add(t_key)

        return AdaptiveRecommendationsResponse(items=recs, total=len(recs))

    async def get_study_plan(
        self,
        user: User,
        db: AsyncSession,
        duration_days: Optional[int] = None,
    ) -> AdaptiveStudyPlanResponse:
        """Generate a personalized day-by-day study plan covering a short configurable horizon (default 7 days).

        The plan deterministically sequences verified KTU topics grounded in the student's actual history
        and available curriculum.
        """
        days_count = duration_days or self.settings.ADAPTIVE_STUDY_PLAN_DAYS
        context = await self.build_adaptive_context(user, db)

        # Collect verified candidates in priority sequence:
        # Weak Topics -> Recent Activities -> Aging/Old Activities -> Inactive Subjects -> Other Curriculum Subjects
        candidates: List[Dict[str, Any]] = []
        seen_topics: Set[str] = set()

        # 1. Weak topics
        for wt in context["weak_topics"]:
            t_key = wt.topic.strip().lower()
            if t_key not in seen_topics:
                candidates.append({
                    "subject_code": wt.subject_code or "KTU",
                    "module": wt.module or "Module 1",
                    "topic": wt.topic,
                    "activity": "QUIZ",
                    "reason": "Review lower-scoring topic with targeted knowledge check",
                })
                seen_topics.add(t_key)

        # 2. Recent topics
        for act in context["recent_acts"]:
            if not act.topic:
                continue
            t_key = act.topic.strip().lower()
            if t_key not in seen_topics:
                code = act.subject.code if act.subject else "KTU"
                candidates.append({
                    "subject_code": code,
                    "module": act.module or "Module 1",
                    "topic": act.topic,
                    "activity": "APPLICATION",
                    "reason": "Reinforce recently studied core concepts",
                })
                seen_topics.add(t_key)

        # 3. Old / Aging topics
        for act in (context["aging_acts"] + context["old_acts"]):
            if not act.topic:
                continue
            t_key = act.topic.strip().lower()
            if t_key not in seen_topics:
                code = act.subject.code if act.subject else "KTU"
                candidates.append({
                    "subject_code": code,
                    "module": act.module or "Module 1",
                    "topic": act.topic,
                    "activity": "REVIEW",
                    "reason": "Revisit earlier material to sustain retention",
                })
                seen_topics.add(t_key)

        # 4. Inactive subjects in curriculum (batch resolved in a single DB query)
        inactive_subjs = context["inactive_subjects"]
        if inactive_subjs:
            in_subj_ids = [s.id for s in inactive_subjs]
            in_chunk_stmt = (
                select(DocumentChunk, AcademicDocument.subject_id)
                .join(AcademicDocument, DocumentChunk.document_id == AcademicDocument.id)
                .where(AcademicDocument.subject_id.in_(in_subj_ids))
                .order_by(AcademicDocument.subject_id, DocumentChunk.chunk_index)
            )
            in_rows = (await db.execute(in_chunk_stmt)).all()
            in_topic_map: Dict[uuid.UUID, Tuple[str, str]] = {}
            for chk, sid in in_rows:
                if sid not in in_topic_map:
                    meta = chk.metadata_json or {}
                    top = meta.get("topic") or meta.get("title") or "Course Introduction"
                    mod = meta.get("module") or "Module 1"
                    in_topic_map[sid] = (top.strip(), mod.strip())

            for in_subj in inactive_subjs:
                top, mod = in_topic_map.get(in_subj.id, (f"{in_subj.name} Overview", "Module 1"))
                t_key = top.strip().lower()
                if t_key not in seen_topics:
                    candidates.append({
                        "subject_code": in_subj.code,
                        "module": mod,
                        "topic": top,
                        "activity": "EXPLAIN",
                        "reason": f"Explore introductory concepts in {in_subj.code}",
                    })
                    seen_topics.add(t_key)

        # 5. Extract additional verified chunks from curriculum in a single batch query
        if len(candidates) < days_count and context["curriculum_subjects"]:
            curr_subj_ids = [s.id for s in context["curriculum_subjects"]]
            subj_code_map = {s.id: s.code for s in context["curriculum_subjects"]}
            batch_chunk_stmt = (
                select(DocumentChunk, AcademicDocument.subject_id)
                .join(AcademicDocument, DocumentChunk.document_id == AcademicDocument.id)
                .where(AcademicDocument.subject_id.in_(curr_subj_ids))
                .order_by(AcademicDocument.subject_id, DocumentChunk.chunk_index)
            )
            chunks_with_subjs = (await db.execute(batch_chunk_stmt)).all()
            for chk, sid in chunks_with_subjs:
                meta = chk.metadata_json or {}
                top = meta.get("topic") or meta.get("title")
                mod = meta.get("module") or "Module 1"
                if top and top.strip().lower() not in seen_topics:
                    code = subj_code_map.get(sid, "KTU")
                    candidates.append({
                        "subject_code": code,
                        "module": mod,
                        "topic": top.strip(),
                        "activity": "RECALL",
                        "reason": f"Study syllabus topic from {code}",
                    })
                    seen_topics.add(top.strip().lower())
                    if len(candidates) >= days_count:
                        break

        # If candidates is still empty (brand new student with zero documents), return empty plan
        if not candidates:
            return AdaptiveStudyPlanResponse(duration_days=days_count, days=[])

        # Distribute into days_count
        plan_days: List[AdaptiveStudyPlanDay] = []
        activity_cycle = ["QUIZ", "REVIEW", "APPLICATION", "RECALL", "EXPLAIN"]

        for i in range(days_count):
            day_num = i + 1
            cand = candidates[i % len(candidates)]
            activity = cand["activity"]
            # If candidate is repeated in cycle, vary activity
            if i >= len(candidates):
                activity = activity_cycle[i % len(activity_cycle)]

            # Look up subject name
            subj_name = None
            for s in context["curriculum_subjects"]:
                if s.code.upper() == cand["subject_code"].upper():
                    subj_name = s.name
                    break

            plan_days.append(
                AdaptiveStudyPlanDay(
                    day=day_num,
                    subject_code=cand["subject_code"],
                    subject_name=subj_name,
                    module=cand["module"],
                    topic=cand["topic"],
                    activity=activity,
                    estimated_minutes=self.settings.ADAPTIVE_DEFAULT_MINUTES,
                    reason=cand["reason"],
                )
            )

        return AdaptiveStudyPlanResponse(
            duration_days=days_count,
            days=plan_days,
        )


# Singleton instance
adaptive_learning_service = AdaptiveLearningService()


def get_adaptive_learning_service() -> AdaptiveLearningService:
    """Dependency injector for AdaptiveLearningService."""
    return adaptive_learning_service
