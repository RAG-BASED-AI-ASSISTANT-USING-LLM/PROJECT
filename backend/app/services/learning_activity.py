import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.academic_document import AcademicDocument
from app.db.models.learning_activity import LearningActivity
from app.db.models.subject import Subject
from app.db.session import async_session_factory
from app.schemas.learning_activity import (
    LearningActivityResponse,
    LearningSummaryResponse,
    RecentSubjectItem,
    SubjectSummaryItem,
)

logger = logging.getLogger("app.learning")


class LearningActivityService:
    """Service managing student learning activity tracking and study summaries."""

    def to_response(self, activity: LearningActivity) -> LearningActivityResponse:
        """Convert ORM model to API response schema, populating subject details."""
        subject_code = None
        subject_name = None
        if activity.subject:
            subject_code = activity.subject.code
            subject_name = activity.subject.name

        return LearningActivityResponse(
            id=activity.id,
            user_id=activity.user_id,
            subject_id=activity.subject_id,
            document_id=activity.document_id,
            topic=activity.topic,
            module=activity.module,
            activity_type=activity.activity_type,
            source=activity.source,
            query=activity.query,
            duration_seconds=activity.duration_seconds,
            metadata_json=activity.metadata_json,
            created_at=activity.created_at,
            subject_code=subject_code,
            subject_name=subject_name,
        )

    async def record_activity(
        self,
        user_id: uuid.UUID,
        activity_type: str,
        subject_id: Optional[uuid.UUID] = None,
        document_id: Optional[uuid.UUID] = None,
        topic: Optional[str] = None,
        module: Optional[str] = None,
        source: str = "ASSISTANT",
        query: Optional[str] = None,
        duration_seconds: Optional[int] = None,
        metadata_json: Optional[Dict[str, Any]] = None,
        db: Optional[AsyncSession] = None,
    ) -> LearningActivity:
        """Persist a student learning activity record, enforcing user ownership."""
        activity = LearningActivity(
            user_id=user_id,
            subject_id=subject_id,
            document_id=document_id,
            topic=topic.strip() if topic and topic.strip() else None,
            module=module.strip() if module and module.strip() else None,
            activity_type=activity_type.strip(),
            source=source.strip() if source else "ASSISTANT",
            query=query,
            duration_seconds=duration_seconds,
            metadata_json=metadata_json or {},
        )

        if db is not None:
            if activity.id is None:
                activity.id = uuid.uuid4()
            db.add(activity)
            logger.info(
                f"Recorded learning activity {activity.id} for user {user_id} "
                f"[{activity_type}] subject_id={subject_id} topic='{topic}'"
            )
            return activity

        async with async_session_factory() as session:
            session.add(activity)
            await session.commit()
            await session.refresh(activity)
            logger.info(
                f"Recorded learning activity {activity.id} for user {user_id} "
                f"[{activity_type}] subject_id={subject_id} topic='{topic}'"
            )
            return activity

    async def get_user_activities(
        self,
        user_id: uuid.UUID,
        activity_type: Optional[str] = None,
        subject_id: Optional[uuid.UUID] = None,
        limit: int = 20,
        offset: int = 0,
        db: Optional[AsyncSession] = None,
    ) -> Tuple[List[LearningActivity], int]:
        """Fetch paginated learning activities for an authenticated student."""
        limit = max(1, min(limit, 100))
        offset = max(0, offset)

        async def _run(session: AsyncSession) -> Tuple[List[LearningActivity], int]:
            # Count query
            count_q = (
                select(func.count(LearningActivity.id))
                .where(LearningActivity.user_id == user_id)
            )
            if activity_type:
                count_q = count_q.where(LearningActivity.activity_type == activity_type)
            if subject_id:
                count_q = count_q.where(LearningActivity.subject_id == subject_id)

            total = (await session.execute(count_q)).scalar_one()

            # Data query
            data_q = (
                select(LearningActivity)
                .options(selectinload(LearningActivity.subject))
                .where(LearningActivity.user_id == user_id)
            )
            if activity_type:
                data_q = data_q.where(LearningActivity.activity_type == activity_type)
            if subject_id:
                data_q = data_q.where(LearningActivity.subject_id == subject_id)

            data_q = data_q.order_by(LearningActivity.created_at.desc()).limit(limit).offset(offset)
            res = await session.execute(data_q)
            activities = list(res.scalars().all())
            return activities, total

        if db is not None:
            return await _run(db)
        async with async_session_factory() as session:
            return await _run(session)

    async def get_recent_activity(
        self,
        user_id: uuid.UUID,
        limit: int = 10,
        db: Optional[AsyncSession] = None,
    ) -> List[LearningActivity]:
        """Retrieve most recent learning activities for an authenticated student."""
        limit = max(1, min(limit, 50))

        async def _run(session: AsyncSession) -> List[LearningActivity]:
            stmt = (
                select(LearningActivity)
                .options(selectinload(LearningActivity.subject))
                .where(LearningActivity.user_id == user_id)
                .order_by(LearningActivity.created_at.desc())
                .limit(limit)
            )
            res = await session.execute(stmt)
            return list(res.scalars().all())

        if db is not None:
            return await _run(db)
        async with async_session_factory() as session:
            return await _run(session)

    async def get_subject_activity(
        self,
        user_id: uuid.UUID,
        subject_id: uuid.UUID,
        limit: int = 20,
        offset: int = 0,
        db: Optional[AsyncSession] = None,
    ) -> Tuple[List[LearningActivity], int]:
        """Fetch learning activities for a specific subject belonging to the student."""
        return await self.get_user_activities(
            user_id=user_id,
            subject_id=subject_id,
            limit=limit,
            offset=offset,
            db=db,
        )

    async def get_topic_activity(
        self,
        user_id: uuid.UUID,
        topic: str,
        limit: int = 20,
        offset: int = 0,
        db: Optional[AsyncSession] = None,
    ) -> Tuple[List[LearningActivity], int]:
        """Fetch learning activities matching a topic query for the authenticated student."""
        clean_topic = topic.strip().lower()
        limit = max(1, min(limit, 100))
        offset = max(0, offset)

        async def _run(session: AsyncSession) -> Tuple[List[LearningActivity], int]:
            # Count query
            count_q = (
                select(func.count(LearningActivity.id))
                .where(
                    LearningActivity.user_id == user_id,
                    func.lower(LearningActivity.topic) == clean_topic,
                )
            )
            total = (await session.execute(count_q)).scalar_one()

            # Data query
            data_q = (
                select(LearningActivity)
                .options(selectinload(LearningActivity.subject))
                .where(
                    LearningActivity.user_id == user_id,
                    func.lower(LearningActivity.topic) == clean_topic,
                )
                .order_by(LearningActivity.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
            res = await session.execute(data_q)
            activities = list(res.scalars().all())
            return activities, total

        if db is not None:
            return await _run(db)
        async with async_session_factory() as session:
            return await _run(session)

    async def get_activity_summary(
        self,
        user_id: uuid.UUID,
        db: Optional[AsyncSession] = None,
    ) -> LearningSummaryResponse:
        """Calculate comprehensive study activity summary for the student."""
        async def _run(session: AsyncSession) -> LearningSummaryResponse:
            # 1. Total activities
            total_stmt = (
                select(func.count(LearningActivity.id))
                .where(LearningActivity.user_id == user_id)
            )
            total_activities = (await session.execute(total_stmt)).scalar_one()

            # 2. Distinct subjects studied
            subjects_stmt = (
                select(func.count(func.distinct(LearningActivity.subject_id)))
                .where(
                    LearningActivity.user_id == user_id,
                    LearningActivity.subject_id.isnot(None),
                )
            )
            subjects_studied = (await session.execute(subjects_stmt)).scalar_one()

            # 3. Distinct topics studied
            topics_stmt = (
                select(func.count(func.distinct(func.lower(LearningActivity.topic))))
                .where(
                    LearningActivity.user_id == user_id,
                    LearningActivity.topic.isnot(None),
                    LearningActivity.topic != "",
                )
            )
            topics_studied = (await session.execute(topics_stmt)).scalar_one()

            # 4. Last activity timestamp
            last_stmt = (
                select(func.max(LearningActivity.created_at))
                .where(LearningActivity.user_id == user_id)
            )
            last_activity_at = (await session.execute(last_stmt)).scalar_one_or_none()

            # 5. Recent subjects (up to 5 most recently active)
            subq_recent_subj = (
                select(
                    LearningActivity.subject_id,
                    func.max(LearningActivity.created_at).label("latest_at"),
                )
                .where(
                    LearningActivity.user_id == user_id,
                    LearningActivity.subject_id.isnot(None),
                )
                .group_by(LearningActivity.subject_id)
                .order_by(desc("latest_at"))
                .limit(5)
            ).subquery()

            join_subj = (
                select(
                    Subject.id,
                    Subject.code,
                    Subject.name,
                )
                .join(subq_recent_subj, Subject.id == subq_recent_subj.c.subject_id)
                .order_by(desc(subq_recent_subj.c.latest_at))
            )
            subj_res = await session.execute(join_subj)
            recent_subjects = [
                RecentSubjectItem(id=row[0], code=row[1], name=row[2])
                for row in subj_res.all()
            ]

            # 6. Recent topics (up to 5 most recently active)
            recent_topics_stmt = (
                select(
                    LearningActivity.topic,
                    func.max(LearningActivity.created_at).label("latest_at"),
                )
                .where(
                    LearningActivity.user_id == user_id,
                    LearningActivity.topic.isnot(None),
                    LearningActivity.topic != "",
                )
                .group_by(LearningActivity.topic)
                .order_by(desc("latest_at"))
                .limit(5)
            )
            topics_res = await session.execute(recent_topics_stmt)
            recent_topics = [row[0] for row in topics_res.all() if row[0]]

            # 7. Activity grouped by subject
            by_subj_stmt = (
                select(
                    LearningActivity.subject_id,
                    Subject.code,
                    Subject.name,
                    func.count(LearningActivity.id).label("activity_count"),
                )
                .outerjoin(Subject, LearningActivity.subject_id == Subject.id)
                .where(
                    LearningActivity.user_id == user_id,
                    LearningActivity.subject_id.isnot(None),
                )
                .group_by(LearningActivity.subject_id, Subject.code, Subject.name)
                .order_by(desc("activity_count"))
            )
            by_subj_res = await session.execute(by_subj_stmt)
            activity_by_subject = [
                SubjectSummaryItem(
                    subject_id=row[0],
                    subject_code=row[1],
                    subject_name=row[2],
                    activity_count=row[3],
                )
                for row in by_subj_res.all()
            ]

            return LearningSummaryResponse(
                total_activities=total_activities,
                subjects_studied=subjects_studied,
                topics_studied=topics_studied,
                recent_subjects=recent_subjects,
                recent_topics=recent_topics,
                last_activity_at=last_activity_at,
                activity_by_subject=activity_by_subject,
            )

        if db is not None:
            return await _run(db)
        async with async_session_factory() as session:
            return await _run(session)


_learning_service: Optional[LearningActivityService] = None


def get_learning_activity_service() -> LearningActivityService:
    """Retrieve singleton LearningActivityService instance."""
    global _learning_service
    if _learning_service is None:
        _learning_service = LearningActivityService()
    return _learning_service
