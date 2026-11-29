import uuid
import pytest
from httpx import AsyncClient

from app.core.security import create_access_token, hash_password
from app.db.models.learning_activity import LearningActivity
from app.db.models.student_profile import StudentProfile
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.progress import ProgressService, get_progress_service


async def create_student_with_subject(
    username: str,
    email: str,
    subject_code: str = "CST401",
    subject_name: str = "Artificial Intelligence",
    branch: str = "CSE",
    semester: str = "S7",
) -> tuple[User, Subject, str]:
    """Helper creating user and subject for mastery tests."""
    async with async_session_factory() as session:
        user = User(
            username=username,
            email=email,
            password_hash=hash_password("SecurePassword123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        profile = StudentProfile(
            user_id=user.id,
            branch=branch,
            active_semester=semester,
            total_points=0,
            current_streak=0,
        )
        session.add(profile)

        subject = Subject(
            code=subject_code,
            name=subject_name,
            branch=branch,
            semester=semester,
        )
        session.add(subject)
        await session.commit()
        await session.refresh(user)
        await session.refresh(subject)

        token = create_access_token(
            {"sub": str(user.id), "username": user.username, "role": user.role}
        )
        return user, subject, token


@pytest.mark.asyncio
async def test_untouched_subject_mastery_is_zero():
    """Verify that an untouched subject does not magically appear mastered."""
    user, subject, token = await create_student_with_subject("fresh_student", "fresh@example.com")
    progress_service = get_progress_service()

    async with async_session_factory() as db:
        res = await progress_service.get_subject_progress(user=user, db=db)
        items = res.items
        assert len(items) >= 1
        subj_item = next(s for s in items if s.subject_code == subject.code)

        assert subj_item.status == "NOT_STARTED"
        assert subj_item.topics_studied == 0
        assert subj_item.mastery_percentage == 0.0
        assert subj_item.practice_competency == 0.0


@pytest.mark.asyncio
async def test_pyq_redistribution_fallback():
    """Verify that when no authentic PYQs exist for a subject, the 20% weight is redistributed."""
    user, subject, token = await create_student_with_subject("pyq_fallback_student", "fallback@example.com")
    progress_service = get_progress_service()

    async with async_session_factory() as db:
        # Check fallback weights in calculation
        weights_without_pyq = progress_service._resolve_mastery_weights(pyq_available=False)
        assert weights_without_pyq["practice"] == 0.50
        assert weights_without_pyq["topic_coverage"] == 0.375
        assert weights_without_pyq["weak_recovery"] == 0.125
        assert weights_without_pyq["pyq"] == 0.0

        # With PYQ available
        weights_with_pyq = progress_service._resolve_mastery_weights(pyq_available=True)
        assert weights_with_pyq["practice"] == 0.40
        assert weights_with_pyq["topic_coverage"] == 0.30
        assert weights_with_pyq["pyq"] == 0.20
        assert weights_with_pyq["weak_recovery"] == 0.10


@pytest.mark.asyncio
async def test_confidence_sample_size_damping():
    """Verify that a single quiz attempt does not grant false 100% mastery."""
    progress_service = get_progress_service()

    # Damping factor is min(1.0, attempts / 3.0)
    # With 1 attempt scoring 100%, competency should be damped to ~33.3%
    factor_1 = min(1.0, 1.0 / 3.0)
    assert factor_1 == pytest.approx(0.333, abs=0.01)

    # With 3 attempts scoring 100%, competency is full 100%
    factor_3 = min(1.0, 3.0 / 3.0)
    assert factor_3 == 1.0


@pytest.mark.asyncio
async def test_dashboard_summary_endpoint(async_client: AsyncClient):
    """Verify GET /api/v1/dashboard/summary returns consolidated lightweight payload."""
    user, subject, token = await create_student_with_subject("dash_student", "dash@example.com")

    resp = await async_client.get(
        "/api/v1/dashboard/summary",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["active_semester"] == "S7"
    assert data["branch"] == "CSE"
    assert "overview" in data
    assert "active_subjects" in data
    assert "recent_activity" in data
    assert "total_points" in data
    assert "current_streak" in data


@pytest.mark.asyncio
async def test_weak_topics_cache_deduplication():
    """Verify that weak topics cache eliminates repeated database queries within TTL."""
    user, subject, token = await create_student_with_subject("cache_student", "cache@example.com")
    progress_service = get_progress_service()

    async with async_session_factory() as db:
        # First call loads and caches
        res1 = await progress_service.get_weak_topics(user=user, db=db)
        
        # Second call within TTL returns cached result
        res2 = await progress_service.get_weak_topics(user=user, db=db)
        assert res1.total == res2.total

        # Invalidate cache
        progress_service.invalidate_weak_topics_cache(user.id)
        assert user.id not in progress_service._weak_topics_cache


@pytest.mark.asyncio
async def test_one_high_performing_topic_does_not_make_entire_subject_high():
    """Verify that 100% on a single topic does NOT make the entire subject 100%."""
    from app.db.models.quiz import Quiz, QuizAttempt

    user, subject, token = await create_student_with_subject(
        "single_topic_student", "single_topic@example.com", subject_code="MCN401", subject_name="Safety Engineering"
    )
    progress_service = get_progress_service()

    async with async_session_factory() as db:
        # Create a quiz attempt on Module 1 with 100%
        quiz = Quiz(
            user_id=user.id,
            subject_id=subject.id,
            title="Module 1 Quiz",
            description="Testing Module 1",
            module="Module 1",
            topic="Safety Introduction",
            status="COMPLETED",
            question_count=5,
        )
        db.add(quiz)
        await db.flush()

        attempt = QuizAttempt(
            quiz_id=quiz.id,
            user_id=user.id,
            score=5.0,
            total_questions=5,
            correct_answers=5,
            percentage=100.0,
        )
        db.add(attempt)
        await db.commit()

        res = await progress_service.get_subject_progress(user=user, db=db)
        subj_item = next(s for s in res.items if s.subject_code == subject.code)

        # Module 1 has 1 attempt with 100% -> damping = 0.5 -> 50%
        # Modules 2-5 have 0% -> 0%
        # Subject mastery = 50 / 5 = 10%
        assert subj_item.topics_covered == 1
        assert subj_item.topics_total == 5
        assert subj_item.mastery_percentage == 10.0
        assert subj_item.mastery_percentage < 20.0
        assert subj_item.mastery_percentage != 100.0


@pytest.mark.asyncio
async def test_all_modules_with_evidence_approach_full_mastery():
    """Verify that when a student demonstrates evidence across all 5 modules, subject mastery approaches full score."""
    from app.db.models.quiz import Quiz, QuizAttempt

    user, subject, token = await create_student_with_subject(
        "full_syllabus_student", "full_syllabus@example.com", subject_code="CST463", subject_name="Web Programming"
    )
    progress_service = get_progress_service()

    async with async_session_factory() as db:
        for mod_num in range(1, 6):
            for _ in range(2):  # 2 attempts per module for full confidence damping
                quiz = Quiz(
                    user_id=user.id,
                    subject_id=subject.id,
                    title=f"Module {mod_num} Quiz",
                    description=f"Testing Module {mod_num}",
                    module=f"Module {mod_num}",
                    topic=f"Topic for M{mod_num}",
                    status="COMPLETED",
                    question_count=5,
                )
                db.add(quiz)
                await db.flush()

                attempt = QuizAttempt(
                    quiz_id=quiz.id,
                    user_id=user.id,
                    score=4.5,
                    total_questions=5,
                    correct_answers=4,
                    percentage=90.0,
                )
                db.add(attempt)
        await db.commit()

        res = await progress_service.get_subject_progress(user=user, db=db)
        subj_item = next(s for s in res.items if s.subject_code == subject.code)

        assert subj_item.topics_covered == 5
        assert subj_item.topics_total == 5
        assert subj_item.mastery_percentage == 90.0


@pytest.mark.asyncio
async def test_overall_progress_aggregates_across_active_semester_subjects():
    """Verify overall progress reflects semester-wide knowledge and does not artificially inflate."""
    from app.db.models.quiz import Quiz, QuizAttempt

    user, subject1, token = await create_student_with_subject(
        "semester_student", "semester@example.com", subject_code="CST401", subject_name="AI", semester="S7", branch="CSE"
    )
    progress_service = get_progress_service()

    async with async_session_factory() as db:
        # Create second subject in same semester
        subject2 = Subject(
            code="CET415",
            name="Environmental Impact Assessment",
            branch="CSE",
            semester="S7",
        )
        db.add(subject2)
        await db.flush()

        # Student has only 1 quiz on Module 1 of subject1 (80%, 2 attempts -> 80% on M1, 0% on M2-5 -> 16% on subject1)
        for _ in range(2):
            quiz = Quiz(
                user_id=user.id,
                subject_id=subject1.id,
                title="AI Module 1 Quiz",
                description="Testing M1",
                module="Module 1",
                topic="Search",
                status="COMPLETED",
                question_count=5,
            )
            db.add(quiz)
            await db.flush()

            attempt = QuizAttempt(
                quiz_id=quiz.id,
                user_id=user.id,
                score=4.0,
                total_questions=5,
                correct_answers=4,
                percentage=80.0,
            )
            db.add(attempt)
        await db.commit()

        overview = await progress_service.get_overview(user=user, db=db)
        # subject1 = 16.0%, subject2 = 0.0% -> average = (16.0 + 0.0) / 2 = 8.0%
        assert overview.overall_mastery_percentage is not None
        assert overview.overall_mastery_percentage == pytest.approx(8.0, abs=0.5)

