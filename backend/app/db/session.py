"""Database session factory."""

from contextlib import asynccontextmanager

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base

engine = None
AsyncSessionLocal = None


def init_db(database_url: str) -> None:
    """Initialize async engine and session factory."""
    global engine, AsyncSessionLocal
    engine = create_async_engine(database_url, echo=False)
    AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # Configure SQLite pragmas on connect
    if database_url.startswith('sqlite'):
        _configure_sqlite_pragmas()


def _configure_sqlite_pragmas() -> None:
    """Configure SQLite pragmas for WAL mode, FK enforcement and busy timeout."""

    @event.listens_for(engine.sync_engine, 'connect')
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA journal_mode=WAL')
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.execute('PRAGMA busy_timeout=5000')
        cursor.close()


async def get_session() -> AsyncSession:
    """Dependency for FastAPI to get an async database session."""
    async with AsyncSessionLocal() as session:
        yield session


@asynccontextmanager
async def session_scope():
    """Context manager for manual session handling (tests, services)."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def create_all_tables() -> None:
    """Create all tables defined in models."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def dispose_engine() -> None:
    """Dispose engine on application shutdown."""
    global engine
    if engine is not None:
        await engine.dispose()
        engine = None
