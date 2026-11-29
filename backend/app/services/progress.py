import logging
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import HTTPException, status
from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.db.models.academic_document import AcademicDocument
from app.db.models.daily_task import DailyTask
from app.db.models.learning_activity import LearningActivity
from app.db.models.quiz import Quiz, QuizAnswer, QuizAttempt, QuizQuestion
from app.db.models.subject import Subject
from app.db.models.user import User
from app.schemas.progress import (
    DailyTaskSummary,
    ProgressOverviewResponse,
    QuizAttemptSummary,
    QuizPerformanceResponse,
    RecentActivityItem,
    RecentActivityResponse,
    SubjectDetailResponse,
    SubjectInfo,
    SubjectProgressItem,
    SubjectProgressResponse,
    SubjectQuizPerformance,
    SubjectStatistics,
    SubjectTopicProgress,
    TaskPerformanceResponse,
    TopicProgressItem,
    TopicsProgressResponse,
    WeakTopicItem,
    WeakTopicsResponse,
)

logger = logging.getLogger(__name__)


class ProgressService:
    """Service for deterministic student progress aggregation and learning intelligence."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._weak_topics_cache: Dict[str, Tuple[float, WeakTopicsResponse]] = {}
        self._subject_progress_cache: Dict[str, Tuple[float, SubjectProgressResponse]] = {}
        self._overview_cache: Dict[str, Tuple[float, ProgressOverviewResponse]] = {}
        self._subject_detail_cache: Dict[Tuple[str, str], Tuple[float, SubjectDetailResponse]] = {}

    def invalidate_student_cache(self, user_id: Any) -> None:
        """Clear all cached progress metrics for a student when learning activity occurs."""
        uid_str = str(user_id)
        self._weak_topics_cache.pop(uid_str, None)
        self._subject_progress_cache.pop(uid_str, None)
        self._overview_cache.pop(uid_str, None)
        # Invalidate any subject details for this student
        for key in list(self._subject_detail_cache.keys()):
            if key[0] == uid_str:
                self._subject_detail_cache.pop(key, None)
        try:
            from app.api.v1.dashboard import invalidate_dashboard_cache
            invalidate_dashboard_cache(uid_str)
        except Exception:
            pass

    invalidate_weak_topics = invalidate_student_cache
    invalidate_weak_topics_cache = invalidate_student_cache

    def _normalize_module_label(self, raw_mod: Optional[str]) -> Optional[str]:
        """Normalize module text to canonical 'Module X' format."""
        if not raw_mod:
            return None
        s = str(raw_mod).strip()
        m = re.search(r"\bmodule\s*([1-5])\b", s, re.IGNORECASE)
        if m:
            return f"Module {m.group(1)}"
        m_num = re.search(r"^\s*([1-5])\s*$", s)
        if m_num:
            return f"Module {m_num.group(1)}"
        return None

    def _resolve_mastery_weights(self, pyq_available: bool) -> Dict[str, float]:
        """Resolve weight distribution across the 4 mastery pillars with PYQ fallback redistribution."""
        if not pyq_available:
            return {"practice": 0.50, "topic_coverage": 0.375, "weak_recovery": 0.125, "pyq": 0.0}
        return {"practice": 0.40, "topic_coverage": 0.30, "pyq": 0.20, "weak_recovery": 0.10}

    async def get_overview(
        self,
        user: User,
        db: AsyncSession,
        subj_res: Optional[SubjectProgressResponse] = None,
        bypass_cache: bool = False,
    ) -> ProgressOverviewResponse:
        """Calculate overall deterministic progress metrics for the student."""
        import time
        now_ts = time.time()
        user_key = str(user.id)
        if not bypass_cache and user_key in self._overview_cache:
            cache_ts, cached_res = self._overview_cache[user_key]
            if (now_ts - cache_ts) < 60.0:
                return cached_res

        user_id = user.id

        # 1-4. Extract or query core learning activity metrics
        if subj_res is not None:
            # Re-use precomputed subject metrics (eliminates 6 sequential remote queries)
            subjects_active = len([s for s in subj_res.items if s.status == "ACTIVE"])
            topics_studied = sum(s.topics_studied for s in subj_res.items)
            grounded_activities = sum(s.grounded_activity_count for s in subj_res.items)
            tasks_completed = sum(s.tasks_completed for s in subj_res.items)
        else:
            # Fallback when get_overview is called standalone
            act_subjs_stmt = (
                select(LearningActivity.subject_id)
                .distinct()
                .where(
                    LearningActivity.user_id == user_id,
                    LearningActivity.subject_id.isnot(None),
                )
            )
            task_subjs_stmt = (
                select(DailyTask.subject_id)
                .distinct()
                .where(
                    DailyTask.user_id == user_id,
                    DailyTask.subject_id.isnot(None),
                )
            )
            quiz_subjs_stmt = (
                select(Quiz.subject_id)
                .distinct()
                .where(
                    Quiz.user_id == user_id,
                    Quiz.subject_id.isnot(None),
                )
            )

            act_subjs = set((await db.execute(act_subjs_stmt)).scalars().all())
            task_subjs = set((await db.execute(task_subjs_stmt)).scalars().all())
            quiz_subjs = set((await db.execute(quiz_subjs_stmt)).scalars().all())
            active_subject_ids = act_subjs | task_subjs | quiz_subjs
            subjects_active = len(active_subject_ids)

            # 2. Distinct topics studied from grounded learning activities
            topics_stmt = (
                select(LearningActivity.topic)
                .distinct()
                .where(
                    LearningActivity.user_id == user_id,
                    LearningActivity.topic.isnot(None),
                    LearningActivity.topic != "",
                )
            )
            distinct_topics = (await db.execute(topics_stmt)).scalars().all()
            topics_studied = len(distinct_topics)

            # 3. Total grounded activities
            act_count_stmt = select(func.count(LearningActivity.id)).where(
                LearningActivity.user_id == user_id
            )
            grounded_activities = (await db.execute(act_count_stmt)).scalar() or 0

            # 4. Daily tasks completed
            tasks_comp_stmt = select(func.count(DailyTask.id)).where(
                DailyTask.user_id == user_id,
                DailyTask.status == "COMPLETED",
            )
            tasks_completed = (await db.execute(tasks_comp_stmt)).scalar() or 0

        # Tasks generated count

        tasks_gen_stmt = select(func.count(DailyTask.id)).where(
            DailyTask.user_id == user_id
        )
        tasks_generated = (await db.execute(tasks_gen_stmt)).scalar() or 0

        # 5. Completed quizzes and average quiz percentage (optimized direct join, avoiding cascading selectinload)
        attempts_stmt = (
            select(
                QuizAttempt.percentage,
                QuizAttempt.metadata_json,
                Quiz.quiz_type,
            )
            .outerjoin(Quiz, QuizAttempt.quiz_id == Quiz.id)
            .where(QuizAttempt.user_id == user_id)
        )
        attempts_rows = (await db.execute(attempts_stmt)).all()
        quizzes_completed = len(attempts_rows)

        average_quiz_percentage: Optional[float] = None
        if quizzes_completed > 0:
            avg_val = sum(r.percentage for r in attempts_rows) / quizzes_completed
            average_quiz_percentage = round(avg_val, 1)

        # 5b. Exam Practice specific metrics (Phase 6F)
        exam_attempts = [
            r for r in attempts_rows
            if (r.quiz_type in ("EXAM_PRACTICE", "PYQ_PRACTICE"))
            or (r.metadata_json and r.metadata_json.get("exam_practice") is True)
        ]
        exam_practices_completed = len(exam_attempts)
        average_exam_practice_percentage: Optional[float] = None
        if exam_practices_completed > 0:
            average_exam_practice_percentage = round(
                sum(r.percentage for r in exam_attempts) / exam_practices_completed, 1
            )

        pyq_attempts = [
            r for r in exam_attempts
            if (r.quiz_type == "PYQ_PRACTICE")
            or (r.metadata_json and (r.metadata_json.get("mode") == "PYQ_PRACTICE" or r.metadata_json.get("source_type") == "PYQ"))
        ]
        pyqs_completed = len(pyq_attempts)

        # 6. Weak topics (using memoized / cached weak topics query)
        weak_topics_res = await self.get_weak_topics(user, db)
        weak_topics_count = weak_topics_res.total

        # 7. Deterministic academic recommendations
        recommendations = self._generate_recommendations(
            weak_topics=weak_topics_res.items,
            quizzes_completed=quizzes_completed,
            avg_percentage=average_quiz_percentage,
            tasks_completed=tasks_completed,
            topics_studied=topics_studied,
            grounded_activities=grounded_activities,
        )

        # 8. Overall Academic Mastery across active semester subjects (Phase 8)
        if subj_res is None:
            subj_res = await self.get_subject_progress(user, db)
        active_sem = user.profile.active_semester if user.profile else None
        sem_subjects = [s for s in subj_res.items if not active_sem or s.semester == active_sem]
        if sem_subjects:
            overall_mastery = round(sum(s.mastery_percentage for s in sem_subjects) / len(sem_subjects), 1)
        else:
            overall_mastery = round(sum(s.mastery_percentage for s in subj_res.items) / len(subj_res.items), 1) if subj_res.items else 0.0

        res = ProgressOverviewResponse(
            subjects_active=subjects_active,
            topics_studied=topics_studied,
            grounded_activities=grounded_activities,
            tasks_completed=tasks_completed,
            tasks_generated=tasks_generated,
            quizzes_completed=quizzes_completed,
            average_quiz_percentage=average_quiz_percentage,
            exam_practices_completed=exam_practices_completed,
            pyqs_completed=pyqs_completed,
            average_exam_practice_percentage=average_exam_practice_percentage,
            weak_topics_count=weak_topics_count,
            recommendations=recommendations,
            overall_mastery_percentage=overall_mastery,
        )
        self._overview_cache[user_key] = (time.time(), res)
        return res

    def _generate_recommendations(
        self,
        weak_topics: List[WeakTopicItem],
        quizzes_completed: int,
        avg_percentage: Optional[float],
        tasks_completed: int,
        topics_studied: int,
        grounded_activities: int,
    ) -> List[str]:
        """Generate deterministic, evidence-based academic recommendations."""
        recs: List[str] = []

        # 1. Prioritize weak topics
        if weak_topics:
            top_weak = weak_topics[0]
            subj_label = f" ({top_weak.subject_code})" if top_weak.subject_code else ""
            recs.append(
                f"Review '{top_weak.topic}'{subj_label} to reinforce concepts flagged in recent knowledge checks."
            )

        # 2. Check if student studied topics but hasn't taken knowledge checks yet
        if topics_studied > 0 and quizzes_completed == 0:
            recs.append(
                "Generate today's Knowledge Check to test and evaluate your recent KTU study sessions."
            )
        elif quizzes_completed > 0 and avg_percentage is not None:
            if avg_percentage >= 80.0:
                recs.append(
                    "Strong knowledge check performance! Continue exploring subsequent course modules."
                )
            elif avg_percentage < self.settings.QUIZ_PASSING_PERCENTAGE:
                recs.append(
                    "Focus on daily practice tasks to improve understanding of lower-scoring topics."
                )

        # 3. Check daily tasks
        if tasks_completed == 0 and grounded_activities > 0:
            recs.append(
                "Complete your personalized daily study task to build consistent learning momentum."
            )

        # 4. Default fallback if empty student
        if not recs:
            recs.append(
                "Ask KTU academic questions in the Assistant to begin tracking your subject progress."
            )

        return recs[:3]

    async def get_subject_progress(
        self,
        user: User,
        db: AsyncSession,
        bypass_cache: bool = False,
    ) -> SubjectProgressResponse:
        """Fetch subject-level progress metrics with 4-pillar demonstrated mastery."""
        import time
        now_ts = time.time()
        user_key = str(user.id)
        if not bypass_cache and user_key in self._subject_progress_cache:
            cache_ts, cached_res = self._subject_progress_cache[user_key]
            if (now_ts - cache_ts) < 60.0:
                return cached_res

        user_id = user.id
        branch = user.profile.branch if user.profile else None
        semester = user.profile.active_semester if user.profile else None

        # Fetch all relevant subjects: matching branch/semester OR where student has recorded activity
        stmt = select(Subject).order_by(Subject.code)
        all_subjects = list((await db.execute(stmt)).scalars().all())

        # Pre-fetch student's activity counts grouped by subject_id
        act_counts_stmt = (
            select(
                LearningActivity.subject_id,
                func.count(LearningActivity.id).label("activity_count"),
                func.count(distinct(LearningActivity.topic)).label("topic_count"),
                func.max(LearningActivity.created_at).label("last_activity"),
            )
            .where(
                LearningActivity.user_id == user_id,
                LearningActivity.subject_id.isnot(None),
            )
            .group_by(LearningActivity.subject_id)
        )
        act_rows = (await db.execute(act_counts_stmt)).all()
        act_map = {row[0]: {"activities": row[1], "topics": row[2], "last": row[3]} for row in act_rows}

        # Pre-fetch tasks completed grouped by subject_id
        tasks_stmt = (
            select(
                DailyTask.subject_id,
                func.count(DailyTask.id).label("completed_tasks"),
                func.max(DailyTask.completed_at).label("last_task"),
            )
            .where(
                DailyTask.user_id == user_id,
                DailyTask.subject_id.isnot(None),
                DailyTask.status == "COMPLETED",
            )
            .group_by(DailyTask.subject_id)
        )
        task_rows = (await db.execute(tasks_stmt)).all()
        task_map = {row[0]: {"completed": row[1], "last": row[2]} for row in task_rows}

        # Pre-fetch quiz attempts grouped by subject_id (via Quiz)
        quiz_stmt = (
            select(
                Quiz.subject_id,
                func.count(QuizAttempt.id).label("attempt_count"),
                func.avg(QuizAttempt.percentage).label("avg_percentage"),
                func.max(QuizAttempt.completed_at).label("last_quiz"),
            )
            .join(QuizAttempt, Quiz.id == QuizAttempt.quiz_id)
            .where(
                QuizAttempt.user_id == user_id,
                Quiz.subject_id.isnot(None),
            )
            .group_by(Quiz.subject_id)
        )
        quiz_rows = (await db.execute(quiz_stmt)).all()
        quiz_map = {row[0]: {"attempts": row[1], "avg_pct": row[2], "last": row[3]} for row in quiz_rows}

        # Pre-fetch PYQ materials existence per subject
        pyq_subjs_stmt = (
            select(AcademicDocument.subject_id)
            .where(
                AcademicDocument.document_type.in_(["pyq", "question_paper", "PYQ"]),
                AcademicDocument.subject_id.isnot(None),
            )
            .distinct()
        )
        pyq_subj_ids = set((await db.execute(pyq_subjs_stmt)).scalars().all())

        # Pre-fetch PYQ quiz attempts per subject
        pyq_attempts_stmt = (
            select(
                Quiz.subject_id,
                func.count(QuizAttempt.id).label("pyq_attempts"),
                func.avg(QuizAttempt.percentage).label("pyq_avg_pct"),
            )
            .join(QuizAttempt, Quiz.id == QuizAttempt.quiz_id)
            .where(
                QuizAttempt.user_id == user_id,
                Quiz.subject_id.isnot(None),
                Quiz.quiz_type == "PYQ_PRACTICE",
            )
            .group_by(Quiz.subject_id)
        )
        pyq_rows = (await db.execute(pyq_attempts_stmt)).all()
        pyq_map = {r[0]: {"attempts": r[1], "avg_pct": r[2]} for r in pyq_rows}

        # Pre-fetch weak topics per subject (using memoized get_weak_topics)
        weak_topics_res = await self.get_weak_topics(user, db)
        weak_counts_per_code: Dict[str, int] = {}
        for wt in weak_topics_res.items:
            if wt.subject_code:
                weak_counts_per_code[wt.subject_code] = weak_counts_per_code.get(wt.subject_code, 0) + 1

        # Pre-fetch all student quiz attempts with Quiz details for evidence-based module scoring
        module_attempts_stmt = (
            select(
                Quiz.subject_id,
                Quiz.module,
                QuizAttempt.percentage,
            )
            .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
            .where(
                QuizAttempt.user_id == user_id,
                Quiz.subject_id.isnot(None),
            )
        )
        mod_att_rows = (await db.execute(module_attempts_stmt)).all()
        subj_module_scores: Dict[uuid.UUID, Dict[str, List[float]]] = {}
        for r_subj_id, r_mod, r_pct in mod_att_rows:
            if r_subj_id not in subj_module_scores:
                subj_module_scores[r_subj_id] = {}
            norm_mod = self._normalize_module_label(r_mod)
            if norm_mod:
                subj_module_scores[r_subj_id].setdefault(norm_mod, []).append(float(r_pct))

        items: List[SubjectProgressItem] = []
        for s in all_subjects:
            # Filter relevance: either matches branch/semester or has activity
            act_info = act_map.get(s.id)
            task_info = task_map.get(s.id)
            quiz_info = quiz_map.get(s.id)

            has_activity = bool(act_info or task_info or quiz_info)
            is_branch_match = (not branch or s.branch == branch) and (not semester or s.semester == semester)

            if not has_activity and not is_branch_match:
                continue

            act_count = act_info["activities"] if act_info else 0
            topics_count = act_info["topics"] if act_info else 0
            tasks_comp = task_info["completed"] if task_info else 0
            quizzes_comp = quiz_info["attempts"] if quiz_info else 0
            avg_pct = round(quiz_info["avg_pct"], 1) if quiz_info and quiz_info["avg_pct"] is not None else None

            # Determine last activity timestamp
            timestamps = [
                ts for ts in [
                    act_info["last"] if act_info else None,
                    task_info["last"] if task_info else None,
                    quiz_info["last"] if quiz_info else None,
                ] if ts is not None
            ]
            last_act_at = max(timestamps) if timestamps else None

            status_str = "ACTIVE" if (act_count > 0 or tasks_comp > 0 or quizzes_comp > 0) else "NOT_STARTED"
            weak_count = weak_counts_per_code.get(s.code, 0)

            # --- Canonical Syllabus Module Discovery & Evidence-Based Knowledge Mastery ---
            canonical_modules = ["Module 1", "Module 2", "Module 3", "Module 4", "Module 5"]
            mod_scores_map = subj_module_scores.get(s.id, {})

            modules_breakdown: List[Dict[str, Any]] = []
            module_mastery_sum = 0.0
            modules_with_evidence = 0

            for mod_name in canonical_modules:
                scores = mod_scores_map.get(mod_name, [])
                att_count = len(scores)
                if att_count > 0:
                    modules_with_evidence += 1
                    avg_score = sum(scores) / att_count
                    # Sample-size confidence damping: 1 attempt gives max 50% confidence; 2+ attempts give full confidence
                    damping = min(1.0, att_count / 2.0)
                    mod_mastery = round(avg_score * damping, 1)
                else:
                    avg_score = None
                    mod_mastery = 0.0

                module_mastery_sum += mod_mastery
                modules_breakdown.append({
                    "module": mod_name,
                    "attempts_count": att_count,
                    "avg_score": round(avg_score, 1) if avg_score is not None else None,
                    "mastery_percentage": mod_mastery,
                })

            topics_covered = modules_with_evidence
            topics_total = len(canonical_modules)

            # Subject knowledge progress aggregates across ALL canonical syllabus modules
            if status_str == "NOT_STARTED" or topics_covered == 0:
                mastery_percentage = 0.0
                topic_coverage = 0.0
            else:
                mastery_percentage = round(min(100.0, max(0.0, module_mastery_sum / float(topics_total))), 1)
                topic_coverage = round((float(topics_covered) / float(topics_total)) * 100.0, 1)

            # Secondary / supporting pillars
            has_pyqs = (s.id in pyq_subj_ids)
            pyq_info = pyq_map.get(s.id)
            pyq_comp = pyq_info["attempts"] if pyq_info else 0
            pyq_avg_score = float(pyq_info["avg_pct"]) if pyq_info and pyq_info["avg_pct"] is not None else None

            if quizzes_comp == 0 or avg_pct is None:
                practice_competency = 0.0
                weak_recovery = 0.0
            else:
                p_damping = min(1.0, quizzes_comp / 3.0)
                practice_competency = round(avg_pct * p_damping, 1)
                if weak_count == 0:
                    weak_recovery = 100.0
                else:
                    weak_recovery = round(max(0.0, (1.0 - (weak_count / (weak_count + quizzes_comp))) * 100.0), 1)

            if not has_pyqs:
                pyq_readiness = None
            else:
                if pyq_comp == 0 or pyq_avg_score is None:
                    pyq_readiness = 0.0
                else:
                    pyq_damping = min(1.0, pyq_comp / 2.0)
                    pyq_readiness = round(pyq_avg_score * pyq_damping, 1)

            items.append(
                SubjectProgressItem(
                    subject_id=s.id,
                    subject_code=s.code,
                    subject_name=s.name,
                    semester=s.semester,
                    branch=s.branch,
                    status=status_str,
                    topics_studied=topics_count,
                    grounded_activity_count=act_count,
                    tasks_completed=tasks_comp,
                    quizzes_completed=quizzes_comp,
                    average_quiz_percentage=avg_pct,
                    last_activity_at=last_act_at,
                    weak_topic_count=weak_count,
                    practice_attempts=quizzes_comp,
                    practice_completed=quizzes_comp,
                    practice_average_score=avg_pct,
                    mastery_percentage=mastery_percentage,
                    practice_competency=practice_competency,
                    topic_coverage=topic_coverage,
                    topics_covered=topics_covered,
                    topics_total=topics_total,
                    modules_breakdown=modules_breakdown,
                    pyq_readiness=pyq_readiness,
                    weak_topic_recovery=weak_recovery,
                    pyq_available=has_pyqs,
                )
            )

        # Sort: ACTIVE subjects first (most recent activity first), then NOT_STARTED (by code)
        items.sort(
            key=lambda item: (
                0 if item.status == "ACTIVE" else 1,
                -(item.last_activity_at.timestamp() if item.last_activity_at else 0),
                item.subject_code,
            )
        )

        res = SubjectProgressResponse(items=items, total=len(items))
        self._subject_progress_cache[user_key] = (time.time(), res)
        return res

    async def get_subject_detail(
        self,
        subject_id: uuid.UUID,
        user: User,
        db: AsyncSession,
        bypass_cache: bool = False,
    ) -> SubjectDetailResponse:
        """Fetch detailed progress breakdown for a single KTU subject for the authenticated student."""
        import time
        now_ts = time.time()
        cache_key = (str(user.id), str(subject_id))
        if not bypass_cache and cache_key in self._subject_detail_cache:
            cache_ts, cached_res = self._subject_detail_cache[cache_key]
            if (now_ts - cache_ts) < 60.0:
                return cached_res

        user_id = user.id

        # 1. Fetch Subject
        subj_stmt = select(Subject).where(Subject.id == subject_id)
        subj = (await db.execute(subj_stmt)).scalar_one_or_none()
        if not subj:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Subject with ID {subject_id} not found.",
            )

        # 2. Activities for this subject and user
        acts_stmt = (
            select(LearningActivity)
            .where(
                LearningActivity.user_id == user_id,
                LearningActivity.subject_id == subject_id,
            )
            .order_by(LearningActivity.created_at.desc())
        )
        acts = list((await db.execute(acts_stmt)).scalars().all())

        # 3. Tasks completed for this subject
        tasks_stmt = (
            select(DailyTask)
            .where(
                DailyTask.user_id == user_id,
                DailyTask.subject_id == subject_id,
                DailyTask.status == "COMPLETED",
            )
        )
        tasks = list((await db.execute(tasks_stmt)).scalars().all())

        # 4. Quizzes and attempts for this subject
        quizzes_stmt = (
            select(Quiz)
            .options(selectinload(Quiz.attempts))
            .where(
                Quiz.user_id == user_id,
                Quiz.subject_id == subject_id,
            )
        )
        quizzes = list((await db.execute(quizzes_stmt)).scalars().all())

        all_attempts: List[QuizAttempt] = []
        for q in quizzes:
            all_attempts.extend(q.attempts)

        quizzes_completed = len(all_attempts)
        avg_pct: Optional[float] = None
        if quizzes_completed > 0:
            avg_pct = round(sum(a.percentage for a in all_attempts) / quizzes_completed, 1)

        # 5. Weak topics for this subject
        weak_topics_res = await self.get_weak_topics(user, db)
        subj_weak_topics = [
            wt.topic for wt in weak_topics_res.items if wt.subject_code == subj.code
        ]

        # 6. Topic-level aggregation for this subject
        # Group activities by topic
        topic_map: Dict[str, Dict[str, Any]] = {}
        for a in acts:
            if not a.topic:
                continue
            t_key = a.topic.strip()
            if t_key not in topic_map:
                topic_map[t_key] = {
                    "module": a.module,
                    "activities": 0,
                    "last_studied": a.created_at,
                    "quiz_attempts": [],
                }
            topic_map[t_key]["activities"] += 1
            if a.created_at > topic_map[t_key]["last_studied"]:
                topic_map[t_key]["last_studied"] = a.created_at
            if not topic_map[t_key]["module"] and a.module:
                topic_map[t_key]["module"] = a.module

        # Associate quizzes with topics (skipping generic placeholders)
        ignored_topic_keys = {
            "exam practice",
            "pyq practice",
            "knowledge check",
            "practice",
            "academic concept",
            "comprehensive curriculum",
            "all modules",
        }
        for q in quizzes:
            if not q.topic or q.topic.strip().lower() in ignored_topic_keys:
                continue
            t_key = q.topic.strip()
            if t_key not in topic_map:
                topic_map[t_key] = {
                    "module": q.module,
                    "activities": 0,
                    "last_studied": q.created_at,
                    "quiz_attempts": [],
                }
            for att in q.attempts:
                topic_map[t_key]["quiz_attempts"].append(att.percentage)

        # Associate individual question-level assessment results from practice sessions
        ans_stmt = (
            select(
                func.coalesce(QuizQuestion.topic, Quiz.topic).label("topic_name"),
                func.coalesce(QuizQuestion.module, Quiz.module).label("module_name"),
                QuizAnswer.is_correct,
                QuizAnswer.score,
                QuizAttempt.completed_at,
            )
            .join(QuizQuestion, QuizAnswer.question_id == QuizQuestion.id)
            .join(QuizAttempt, QuizAnswer.attempt_id == QuizAttempt.id)
            .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
            .where(
                QuizAttempt.user_id == user_id,
                Quiz.subject_id == subject_id,
                func.coalesce(QuizQuestion.topic, Quiz.topic).isnot(None),
            )
        )
        for row in (await db.execute(ans_stmt)).all():
            raw_top = str(row.topic_name).strip() if row.topic_name else ""
            if not raw_top or raw_top.lower() in ignored_topic_keys:
                continue
            if raw_top not in topic_map:
                topic_map[raw_top] = {
                    "module": row.module_name,
                    "activities": 0,
                    "last_studied": row.completed_at or datetime.now(timezone.utc),
                    "quiz_attempts": [],
                }
            score_pct = round(float(row.score or 0.0) * 100.0, 1)
            topic_map[raw_top]["quiz_attempts"].append(score_pct)
            if row.completed_at and row.completed_at > topic_map[raw_top]["last_studied"]:
                topic_map[raw_top]["last_studied"] = row.completed_at
            if not topic_map[raw_top]["module"] and row.module_name:
                topic_map[raw_top]["module"] = row.module_name

        topics_list: List[SubjectTopicProgress] = []
        for t_name, t_data in topic_map.items():
            att_scores = t_data["quiz_attempts"]
            q_count = len(att_scores)
            t_avg_pct = round(sum(att_scores) / q_count, 1) if q_count > 0 else None
            needs_rev = t_name in subj_weak_topics

            topics_list.append(
                SubjectTopicProgress(
                    topic=t_name,
                    module=t_data["module"],
                    activity_count=t_data["activities"],
                    quiz_count=q_count,
                    average_quiz_percentage=t_avg_pct,
                    needs_review=needs_rev,
                    last_studied_at=t_data["last_studied"],
                )
            )

        topics_list.sort(key=lambda t: (0 if t.needs_review else 1, -(t.last_studied_at.timestamp() if t.last_studied_at else 0)))

        # Recent activities mapped safely
        recent_items = [
            RecentActivityItem(
                id=a.id,
                activity_type=a.activity_type,
                source=a.source,
                subject_code=subj.code,
                subject_name=subj.name,
                module=a.module,
                topic=a.topic,
                query=a.query,
                created_at=a.created_at,
                metadata={k: v for k, v in (a.metadata_json or {}).items() if k in ("score", "percentage", "task_type", "status")},
            )
            for a in acts[:5]
        ]

        timestamps = [a.created_at for a in acts] + [t.completed_at for t in tasks if t.completed_at] + [att.completed_at for att in all_attempts if att.completed_at]
        last_activity_at = max(timestamps) if timestamps else None

        res = SubjectDetailResponse(
            subject=SubjectInfo(
                id=subj.id,
                code=subj.code,
                name=subj.name,
                semester=subj.semester,
                branch=subj.branch,
                description=subj.description,
            ),
            statistics=SubjectStatistics(
                topics_studied=len(topic_map),
                grounded_activities=len(acts),
                tasks_completed=len(tasks),
                quizzes_completed=quizzes_completed,
                average_quiz_percentage=avg_pct,
                weak_topic_count=len(subj_weak_topics),
                last_activity_at=last_activity_at,
                practice_attempts=quizzes_completed,
                practice_completed=quizzes_completed,
                practice_average_score=avg_pct,
            ),
            topics=topics_list,
            recent_activities=recent_items,
            weak_topics=subj_weak_topics,
        )
        self._subject_detail_cache[cache_key] = (time.time(), res)
        return res

    async def get_topic_progress(self, user: User, db: AsyncSession) -> TopicsProgressResponse:
        """Fetch aggregated topic-level learning and performance progress across all subjects."""
        user_id = user.id

        # 1. Activities by topic
        acts_stmt = (
            select(
                LearningActivity.topic,
                LearningActivity.subject_id,
                LearningActivity.module,
                func.count(LearningActivity.id).label("act_count"),
                func.max(LearningActivity.created_at).label("last_act"),
            )
            .where(
                LearningActivity.user_id == user_id,
                LearningActivity.topic.isnot(None),
                LearningActivity.topic != "",
            )
            .group_by(
                LearningActivity.topic,
                LearningActivity.subject_id,
                LearningActivity.module,
            )
        )
        act_rows = (await db.execute(acts_stmt)).all()

        # 2. Quizzes by topic (using QuizAnswer join to attribute individual question topics)
        quizzes_stmt = (
            select(
                func.coalesce(QuizQuestion.topic, Quiz.topic).label("topic_name"),
                Quiz.subject_id,
                func.coalesce(QuizQuestion.module, Quiz.module).label("module_name"),
                func.coalesce(QuizAnswer.score * 100.0, QuizAttempt.percentage).label("score_pct"),
                QuizAttempt.completed_at,
            )
            .select_from(QuizAttempt)
            .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
            .outerjoin(QuizAnswer, QuizAnswer.attempt_id == QuizAttempt.id)
            .outerjoin(QuizQuestion, QuizAnswer.question_id == QuizQuestion.id)
            .where(
                QuizAttempt.user_id == user_id,
                func.coalesce(QuizQuestion.topic, Quiz.topic).isnot(None),
                func.coalesce(QuizQuestion.topic, Quiz.topic) != "",
            )
        )
        quiz_rows = (await db.execute(quizzes_stmt)).all()

        # 3. Tasks by topic
        tasks_stmt = (
            select(
                DailyTask.topic,
                func.count(DailyTask.id).label("comp_tasks"),
            )
            .where(
                DailyTask.user_id == user_id,
                DailyTask.topic.isnot(None),
                DailyTask.status == "COMPLETED",
            )
            .group_by(DailyTask.topic)
        )
        task_rows = (await db.execute(tasks_stmt)).all()
        task_map = {row[0].strip().lower(): row[1] for row in task_rows if row[0]}

        # 4. Incorrect answers by topic (via QuizQuestion join)
        answers_stmt = (
            select(
                QuizQuestion.topic,
                func.count(QuizAnswer.id).label("wrong_count"),
            )
            .join(QuizAnswer, QuizQuestion.id == QuizAnswer.question_id)
            .join(QuizAttempt, QuizAnswer.attempt_id == QuizAttempt.id)
            .where(
                QuizAttempt.user_id == user_id,
                QuizAnswer.is_correct.is_(False),
                QuizQuestion.topic.isnot(None),
            )
            .group_by(QuizQuestion.topic)
        )
        wrong_rows = (await db.execute(answers_stmt)).all()
        wrong_map = {row[0].strip().lower(): row[1] for row in wrong_rows if row[0]}

        # Pre-fetch subjects mapping for subject codes
        subjects_stmt = select(Subject)
        all_subjs = {s.id: s for s in (await db.execute(subjects_stmt)).scalars().all()}

        ignored_placeholder_topics = {
            "exam practice", "academic concept", "core concept", "knowledge check",
            "general", "practice", "assessment", "pyq practice",
        }

        # Build topic records
        topic_dict: Dict[str, Dict[str, Any]] = {}
        for row in act_rows:
            t_name = row[0].strip()
            k = t_name.lower()
            if k in ignored_placeholder_topics:
                continue
            subj_obj = all_subjs.get(row[1])
            topic_dict[k] = {
                "topic": t_name,
                "subject_id": row[1],
                "subject_code": subj_obj.code if subj_obj else None,
                "module": row[2],
                "activity_count": row[3],
                "last_studied": row[4],
                "quiz_scores": [],
            }

        for row in quiz_rows:
            t_name = row[0].strip()
            k = t_name.lower()
            if k in ignored_placeholder_topics:
                continue
            subj_obj = all_subjs.get(row[1])
            if k not in topic_dict:
                topic_dict[k] = {
                    "topic": t_name,
                    "subject_id": row[1],
                    "subject_code": subj_obj.code if subj_obj else None,
                    "module": row[2],
                    "activity_count": 0,
                    "last_studied": row[4],
                    "quiz_scores": [],
                }
            topic_dict[k]["quiz_scores"].append(row[3])
            if row[4] and (not topic_dict[k]["last_studied"] or row[4] > topic_dict[k]["last_studied"]):
                topic_dict[k]["last_studied"] = row[4]

        # Weak topics lookup
        weak_topics_res = await self.get_weak_topics(user, db)
        weak_map = {wt.topic.strip().lower(): wt.reason for wt in weak_topics_res.items}

        items: List[TopicProgressItem] = []
        for k, v in topic_dict.items():
            scores = v["quiz_scores"]
            q_count = len(scores)
            avg_pct = round(sum(scores) / q_count, 1) if q_count > 0 else None
            t_comp = task_map.get(k, 0)
            wrong_c = wrong_map.get(k, 0)
            needs_rev = k in weak_map
            rev_reason = weak_map.get(k)
            if not needs_rev:
                if q_count < 2:
                    rev_reason = "Insufficient assessment evidence (< 2 evaluated questions)"
                elif avg_pct and avg_pct >= 75.0:
                    rev_reason = f"Strong demonstrated mastery ({avg_pct}%) across {q_count} questions"
                elif avg_pct:
                    rev_reason = f"Developing competency ({avg_pct}%) across {q_count} questions"

            items.append(
                TopicProgressItem(
                    topic=v["topic"],
                    subject_id=v["subject_id"],
                    subject_code=v["subject_code"],
                    module=v["module"],
                    activity_count=v["activity_count"],
                    quiz_attempt_count=q_count,
                    quiz_average_percentage=avg_pct,
                    tasks_completed=t_comp,
                    last_studied_at=v["last_studied"],
                    incorrect_answer_count=wrong_c,
                    needs_review=needs_rev,
                    review_reason=rev_reason,
                )
            )

        items.sort(
            key=lambda t: (
                0 if t.needs_review else 1,
                -(t.last_studied_at.timestamp() if t.last_studied_at else 0),
                t.topic,
            )
        )

        return TopicsProgressResponse(items=items, total=len(items))

    async def get_weak_topics(
        self,
        user: User,
        db: AsyncSession,
        bypass_cache: bool = False,
    ) -> WeakTopicsResponse:
        """Identify topics requiring academic review based strictly on assessment performance.

        Follows Section 8 & 9 and Evidence-Based Assessment:
        - Evaluates assessment questions from Practice, Knowledge Checks, Exam Practice, and PYQs.
        - Requires meaningful assessment evidence (>= 2 evaluated questions) before declaring a topic weak.
        - Low assessment performance (< passing percentage of 60%) => Weak topic needing review.
        - Single-question attempts (< 2 evaluated questions) have insufficient evidence to declare weak or mastered.
        - Non-assessment activities (chatbot usage, page views) do NOT count as evidence.
        """
        import time
        now_ts = time.time()
        user_key = str(user.id)
        if not bypass_cache and user_key in self._weak_topics_cache:
            cache_ts, cached_res = self._weak_topics_cache[user_key]
            if (now_ts - cache_ts) < 30.0:
                return cached_res

        user_id = user.id
        passing_pct = self.settings.QUIZ_PASSING_PERCENTAGE

        # Placeholder/generic topic names to ignore
        ignored_topic_keys = {
            "exam practice", "academic concept", "core concept", "knowledge check",
            "general", "practice", "assessment", "pyq practice",
        }

        # Query all completed assessment answers for this user
        ans_stmt = (
            select(
                func.coalesce(QuizQuestion.topic, Quiz.topic).label("topic_name"),
                func.coalesce(QuizQuestion.module, Quiz.module).label("module_name"),
                Subject.code.label("subject_code"),
                QuizAnswer.is_correct,
                QuizAnswer.score,
                QuizAttempt.completed_at,
            )
            .join(QuizQuestion, QuizAnswer.question_id == QuizQuestion.id)
            .join(QuizAttempt, QuizAnswer.attempt_id == QuizAttempt.id)
            .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
            .outerjoin(Subject, Quiz.subject_id == Subject.id)
            .where(
                QuizAttempt.user_id == user_id,
                func.coalesce(QuizQuestion.topic, Quiz.topic).isnot(None),
            )
            .order_by(QuizAttempt.completed_at.desc())
        )
        ans_rows = list((await db.execute(ans_stmt)).all())

        # Aggregate evidence per (subject_code, topic_name)
        topic_stats: Dict[Tuple[Optional[str], str], Dict[str, Any]] = {}
        for row in ans_rows:
            raw_top = str(row.topic_name).strip() if row.topic_name else ""
            if not raw_top or raw_top.lower() in ignored_topic_keys:
                continue

            subj_code = row.subject_code
            key = (subj_code, raw_top.lower())

            if key not in topic_stats:
                topic_stats[key] = {
                    "topic": raw_top,
                    "subject_code": subj_code,
                    "module": row.module_name,
                    "total_assessed": 0,
                    "correct_count": 0,
                    "scores": [],
                    "latest_completed_at": row.completed_at,
                }

            st = topic_stats[key]
            st["total_assessed"] += 1
            if row.is_correct or (row.score and row.score >= 0.6):
                st["correct_count"] += 1
            st["scores"].append(float(row.score or 0.0))
            if row.completed_at and (not st["latest_completed_at"] or row.completed_at > st["latest_completed_at"]):
                st["latest_completed_at"] = row.completed_at

        weak_dict: Dict[str, WeakTopicItem] = {}

        # 1. Process aggregated topic evidence
        for (subj_code, top_lower), st in topic_stats.items():
            tot = st["total_assessed"]
            if tot >= 2:
                # Meaningful assessment evidence exists
                avg_pct = round((sum(st["scores"]) / tot) * 100.0, 1)
                incorrect = tot - st["correct_count"]
                if avg_pct < passing_pct:
                    weak_dict[top_lower] = WeakTopicItem(
                        topic=st["topic"],
                        subject_code=st["subject_code"],
                        module=st["module"],
                        quiz_average_percentage=avg_pct,
                        incorrect_answers=incorrect,
                        reason=f"Assessment performance ({avg_pct}%) below passing threshold ({passing_pct}%) across {tot} evaluated questions.",
                        detected_at=st["latest_completed_at"],
                    )

        # 2. Check explicitly flagged weak_topics from QuizAttempt.metadata_json
        recent_attempts_stmt = (
            select(
                QuizAttempt.id,
                QuizAttempt.percentage,
                QuizAttempt.total_questions,
                QuizAttempt.correct_answers,
                QuizAttempt.completed_at,
                QuizAttempt.metadata_json,
                Subject.code.label("subject_code"),
                Quiz.module.label("quiz_module"),
            )
            .join(Quiz, QuizAttempt.quiz_id == Quiz.id)
            .outerjoin(Subject, Quiz.subject_id == Subject.id)
            .where(QuizAttempt.user_id == user_id)
            .order_by(QuizAttempt.completed_at.desc())
            .limit(20)
        )
        for att in (await db.execute(recent_attempts_stmt)).all():
            if att.metadata_json and isinstance(att.metadata_json, dict):
                meta_weaks = att.metadata_json.get("weak_topics", [])
                for wt in meta_weaks:
                    if isinstance(wt, str) and wt.strip() and wt.strip().lower() not in ignored_topic_keys:
                        wt_clean = wt.strip()
                        wt_lower = wt_clean.lower()
                        if wt_lower not in weak_dict:
                            st_item = topic_stats.get((att.subject_code, wt_lower))
                            tot_q = st_item["total_assessed"] if st_item else 1
                            scores_list = st_item["scores"] if st_item else [0.0]
                            avg_pct = round((sum(scores_list) / len(scores_list)) * 100.0, 1) if scores_list else att.percentage
                            if tot_q >= 2 and avg_pct < passing_pct:
                                weak_dict[wt_lower] = WeakTopicItem(
                                    topic=wt_clean,
                                    subject_code=att.subject_code,
                                    module=st_item["module"] if st_item else att.quiz_module,
                                    quiz_average_percentage=avg_pct,
                                    incorrect_answers=tot_q - (st_item["correct_count"] if st_item else 0),
                                    reason=f"Flagged during practice: {avg_pct}% average across {tot_q} questions.",
                                    detected_at=att.completed_at,
                                )
                            elif att.total_questions >= 2 and att.percentage < passing_pct:
                                weak_dict[wt_lower] = WeakTopicItem(
                                    topic=wt_clean,
                                    subject_code=att.subject_code,
                                    module=st_item["module"] if st_item else att.quiz_module,
                                    quiz_average_percentage=att.percentage,
                                    incorrect_answers=max(1, att.total_questions - att.correct_answers),
                                    reason=f"Assessment performance ({att.percentage}%) below passing threshold ({passing_pct}%) in knowledge check / practice across {att.total_questions} questions.",
                                    detected_at=att.completed_at,
                                )

        items = list(weak_dict.values())
        items.sort(key=lambda wt: -(wt.detected_at.timestamp() if wt.detected_at else 0))

        response = WeakTopicsResponse(items=items, total=len(items))
        self._weak_topics_cache[user_key] = (time.time(), response)
        return response

    async def get_recent_activity(
        self,
        user: User,
        db: AsyncSession,
        limit: int = 20,
        offset: int = 0,
    ) -> RecentActivityResponse:
        """Fetch recent grounded learning events for student activity feed."""
        user_id = user.id
        limit = min(max(1, limit), 100)
        offset = max(0, offset)

        total_stmt = select(func.count(LearningActivity.id)).where(LearningActivity.user_id == user_id)
        total = (await db.execute(total_stmt)).scalar() or 0

        acts_stmt = (
            select(LearningActivity)
            .options(
                selectinload(LearningActivity.subject),
                selectinload(LearningActivity.document),
            )
            .where(LearningActivity.user_id == user_id)
            .order_by(LearningActivity.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        acts = list((await db.execute(acts_stmt)).scalars().all())

        items = [
            RecentActivityItem(
                id=a.id,
                activity_type=a.activity_type,
                source=a.source,
                subject_code=a.subject.code if a.subject else None,
                subject_name=a.subject.name if a.subject else None,
                module=a.module,
                topic=a.topic,
                query=a.query,
                created_at=a.created_at,
                metadata={k: v for k, v in (a.metadata_json or {}).items() if k in ("score", "percentage", "task_type", "status")},
            )
            for a in acts
        ]

        return RecentActivityResponse(items=items, total=total)

    async def get_quiz_performance(self, user: User, db: AsyncSession) -> QuizPerformanceResponse:
        """Calculate deterministic quiz analytics for the student."""
        user_id = user.id

        # Total quizzes generated for this user
        gen_stmt = select(func.count(Quiz.id)).where(Quiz.user_id == user_id)
        total_quizzes_generated = (await db.execute(gen_stmt)).scalar() or 0

        # All completed attempts for this user
        attempts_stmt = (
            select(QuizAttempt)
            .options(
                selectinload(QuizAttempt.quiz).selectinload(Quiz.subject),
            )
            .where(QuizAttempt.user_id == user_id)
            .order_by(QuizAttempt.completed_at.desc())
        )
        attempts = list((await db.execute(attempts_stmt)).scalars().all())
        quizzes_completed = len(attempts)

        if quizzes_completed == 0:
            return QuizPerformanceResponse(
                total_quizzes_generated=total_quizzes_generated,
                quizzes_completed=0,
                average_score=None,
                average_percentage=None,
                highest_percentage=None,
                lowest_percentage=None,
                recent_attempts=[],
                subject_performance=[],
                weak_topics=[],
            )

        percentages = [a.percentage for a in attempts]
        scores = [a.score for a in attempts]
        avg_score = round(sum(scores) / quizzes_completed, 2)
        avg_pct = round(sum(percentages) / quizzes_completed, 1)
        highest_pct = round(max(percentages), 1)
        lowest_pct = round(min(percentages), 1)

        # Recent attempts mapped to summary
        recent_attempts = [
            QuizAttemptSummary(
                attempt_id=a.id,
                quiz_id=a.quiz_id,
                title=a.quiz.title if a.quiz else "Knowledge Check",
                subject_code=a.quiz.subject.code if a.quiz and a.quiz.subject else None,
                score=a.score,
                total_questions=a.total_questions,
                percentage=a.percentage,
                completed_at=a.completed_at,
                weak_topics=(a.metadata_json or {}).get("weak_topics", []),
            )
            for a in attempts[:10]
        ]

        # Subject-level performance aggregation
        subj_dict: Dict[str, Dict[str, Any]] = {}
        for a in attempts:
            if not a.quiz or not a.quiz.subject:
                continue
            s_code = a.quiz.subject.code
            if s_code not in subj_dict:
                subj_dict[s_code] = {
                    "name": a.quiz.subject.name,
                    "attempts": 0,
                    "percentages": [],
                }
            subj_dict[s_code]["attempts"] += 1
            subj_dict[s_code]["percentages"].append(a.percentage)

        subj_perf = [
            SubjectQuizPerformance(
                subject_code=code,
                subject_name=data["name"],
                quizzes_completed=data["attempts"],
                average_percentage=round(sum(data["percentages"]) / data["attempts"], 1),
            )
            for code, data in subj_dict.items()
        ]
        subj_perf.sort(key=lambda sp: -sp.average_percentage)

        # Weak topics from weak topic algorithm
        weak_topics_res = await self.get_weak_topics(user, db)
        weak_topics = [wt.topic for wt in weak_topics_res.items]

        return QuizPerformanceResponse(
            total_quizzes_generated=total_quizzes_generated,
            quizzes_completed=quizzes_completed,
            average_score=avg_score,
            average_percentage=avg_pct,
            highest_percentage=highest_pct,
            lowest_percentage=lowest_pct,
            recent_attempts=recent_attempts,
            subject_performance=subj_perf,
            weak_topics=weak_topics,
        )

    async def get_task_performance(self, user: User, db: AsyncSession) -> TaskPerformanceResponse:
        """Calculate deterministic daily task analytics for the student."""
        user_id = user.id

        tasks_stmt = (
            select(DailyTask)
            .options(selectinload(DailyTask.subject))
            .where(DailyTask.user_id == user_id)
            .order_by(DailyTask.created_at.desc())
        )
        tasks = list((await db.execute(tasks_stmt)).scalars().all())

        tasks_generated = len(tasks)
        tasks_completed = sum(1 for t in tasks if t.status == "COMPLETED")
        tasks_skipped = sum(1 for t in tasks if t.status == "SKIPPED")
        tasks_pending = sum(1 for t in tasks if t.status == "PENDING")

        comp_pct: Optional[float] = None
        if tasks_generated > 0:
            comp_pct = round((tasks_completed / tasks_generated) * 100.0, 1)

        recent_completed = [
            DailyTaskSummary(
                task_id=t.id,
                title=t.title,
                task_type=t.task_type,
                subject_code=t.subject.code if t.subject else None,
                module=t.module,
                topic=t.topic,
                status=t.status,
                completed_at=t.completed_at,
            )
            for t in tasks if t.status == "COMPLETED"
        ][:10]

        return TaskPerformanceResponse(
            tasks_generated=tasks_generated,
            tasks_completed=tasks_completed,
            tasks_skipped=tasks_skipped,
            tasks_pending=tasks_pending,
            completion_percentage=comp_pct,
            recent_completed_tasks=recent_completed,
        )


progress_service = ProgressService()


def get_progress_service() -> ProgressService:
    return progress_service
