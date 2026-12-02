import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, patch
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from starlette.testclient import TestClient

from app.models import Base
from app.database import get_db
from app.main import app
from app.services import user_service

@pytest.fixture(autouse=True)
def mock_lifespan_services():
    """Mock external database init and scheduler threads during test executions"""
    with patch("app.main.init_db", new_callable=AsyncMock), \
         patch("app.main.scheduler_service.start_scheduler"), \
         patch("app.main.scheduler_service.shutdown_scheduler"):
        yield

# In-memory SQLite for tests
TEST_DB_URL = "sqlite+aiosqlite:///:memory:"

@pytest_asyncio.fixture(scope="function")
async def test_engine():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest_asyncio.fixture(scope="function")
async def db_session(test_engine) -> AsyncGenerator[AsyncSession, None]:
    async_session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False
    )
    async with async_session_factory() as session:
        yield session

@pytest.fixture(scope="function")
def client(db_session: AsyncSession):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def admin_headers() -> dict:
    """Return Authorization headers with a valid signed admin session token."""
    token = user_service.create_admin_session_token()
    return {"Authorization": f"Bearer {token}"}
