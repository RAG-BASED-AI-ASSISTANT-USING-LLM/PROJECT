import pytest
from app.core.config import get_settings
from app.db.session import engine, async_session_factory
from app.db.models.academic_document import AcademicDocument
from sqlalchemy import select


def test_database_is_isolated_sqlite_memory():
    """Verify that test suite environment is strictly isolated to in-memory SQLite."""
    settings = get_settings()
    assert settings.APP_ENV == "test"
    db_url = str(engine.url).lower()
    assert "sqlite" in db_url
    assert "memory" in db_url
    assert "supabase" not in db_url
    assert "postgresql" not in db_url


@pytest.mark.asyncio
async def test_test_data_does_not_leak_across_tests():
    """Verify that document table starts clean in each test."""
    async with async_session_factory() as session:
        docs = (await session.execute(select(AcademicDocument))).scalars().all()
        # In a freshly initialized test database, there should be 0 documents
        assert len(docs) == 0
