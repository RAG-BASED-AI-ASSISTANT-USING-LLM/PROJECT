import logging
from typing import List, Optional, Tuple
from uuid import UUID

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.quiz import QuizAttempt
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.schemas.gamification import LeaderboardEntry, LeaderboardResponse

logger = logging.getLogger(__name__)


class LeaderboardService:
    """Deterministic, privacy-safe cohort leaderboard."""

    def __init__(self) -> None:
        self._cohort_cache: dict = {}

    async def get_cohort_leaderboard(
        self,
        current_user: User,
        db: AsyncSession,
        semester: Optional[str] = None,
        branch: Optional[str] = None,
        limit: int = 50,
    ) -> LeaderboardResponse:
        """Get leaderboard entries for the student's cohort with deterministic tie-breaking."""
        import time
        # Resolve active semester & branch (reuse eager current_user.profile if present)
        current_profile = getattr(current_user, "profile", None)
        if not current_profile:
            profile_stmt = select(StudentProfile).where(StudentProfile.user_id == current_user.id)
            current_profile = (await db.execute(profile_stmt)).scalar_one_or_none()

        active_sem = semester or (current_profile.active_semester if current_profile else "S7")
        active_br = branch or (current_profile.branch if current_profile else "CSE")

        cache_key = (active_sem, active_br)
        now_ts = time.time()
        cached = self._cohort_cache.get(cache_key)

        if cached and (now_ts - cached[0]) < 45.0:
            rows = cached[1]
        else:
            # 1. Query all profiles in the cohort joined with user and their average quiz accuracy
            # Subquery for student quiz accuracy
            acc_subq = (
                select(
                    QuizAttempt.user_id,
                    func.coalesce(func.avg(QuizAttempt.percentage), 0.0).label("avg_acc"),
                )
                .group_by(QuizAttempt.user_id)
                .subquery()
            )

            query = (
                select(
                    StudentProfile,
                    User.username,
                    func.coalesce(acc_subq.c.avg_acc, 0.0).label("accuracy"),
                )
                .join(User, User.id == StudentProfile.user_id)
                .outerjoin(acc_subq, acc_subq.c.user_id == StudentProfile.user_id)
                .where(
                    StudentProfile.active_semester == active_sem,
                    StudentProfile.branch == active_br,
                    User.role == "student",
                    User.username != "demo_student",
                )
                .order_by(
                    desc(StudentProfile.total_points),
                    desc("accuracy"),
                    StudentProfile.id.asc(),
                )
            )

            rows = (await db.execute(query)).all()
            self._cohort_cache[cache_key] = (now_ts, rows)
        cohort_size = len(rows)

        entries: List[LeaderboardEntry] = []
        current_user_entry: Optional[LeaderboardEntry] = None

        for rank_idx, row in enumerate(rows, start=1):
            prof: StudentProfile = row[0]
            uname: str = row[1]
            acc: float = float(row[2])

            display_name = uname.strip() if uname and uname.strip() else "Student"

            is_me = (prof.user_id == current_user.id)

            entry = LeaderboardEntry(
                rank=rank_idx,
                user_id=prof.user_id,
                display_name=display_name,
                total_points=prof.total_points,
                current_streak=prof.current_streak,
                accuracy_pct=round(acc, 1),
                is_current_user=is_me,
            )

            if rank_idx <= limit:
                entries.append(entry)

            if is_me:
                current_user_entry = entry

        # Fallback if current user has no profile or wasn't in rows
        if not current_user_entry:
            fallback_name = getattr(current_user, "username", None) or getattr(current_user, "full_name", None) or (current_user.email.split("@")[0].capitalize() if current_user.email else "User")
            current_user_entry = LeaderboardEntry(
                rank=cohort_size + 1,
                user_id=current_user.id,
                display_name=fallback_name,
                total_points=current_profile.total_points if current_profile else 0,
                current_streak=current_profile.current_streak if current_profile else 0,
                accuracy_pct=0.0,
                is_current_user=True,
            )

        return LeaderboardResponse(
            semester=active_sem,
            branch=active_br,
            cohort_size=cohort_size,
            top_entries=entries,
            current_user_entry=current_user_entry,
        )


_leaderboard_service: Optional[LeaderboardService] = None


def get_leaderboard_service() -> LeaderboardService:
    global _leaderboard_service
    if _leaderboard_service is None:
        _leaderboard_service = LeaderboardService()
    return _leaderboard_service
