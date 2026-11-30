"""SQLAlchemy async/sync database configuration (MIT License)."""
from collections.abc import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, sessionmaker, Session
from sqlalchemy import create_engine
from app.config import settings

_db_url = settings.DATABASE_URL or "postgresql+asyncpg://localhost:5432/faers_pediatric"
_sync_url = (
    settings.DATABASE_URL_SYNC
    or _db_url.replace("+asyncpg", "+psycopg2").replace("asyncpg://", "psycopg2://")
)

engine = create_async_engine(_db_url, echo=False, pool_size=5, max_overflow=5, pool_recycle=300)
async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

sync_engine = create_engine(_sync_url, pool_size=5, max_overflow=5, pool_recycle=300)
sync_session_factory = sessionmaker(sync_engine, class_=Session, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


def get_sync_db():
    """Sync DB session for analytics queries."""
    session = sync_session_factory()
    try:
        yield session
    finally:
        session.close()


def get_sync_session():
    """Context-manager sync session for standalone scripts."""
    return sync_session_factory()
