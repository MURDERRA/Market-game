"""Pytest configuration and fixtures."""

import os
import tempfile

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import Game, OwnerAccount, Product, Store, StoreProduct


@pytest.fixture
def fastapi_app():
    """Return the FastAPI app instance."""
    from app.main import app

    return app


@pytest_asyncio.fixture
async def async_session():
    """Async SQLAlchemy session on a temporary SQLite database."""
    tmp_fd, tmp_path = tempfile.mkstemp(suffix='.db')
    os.close(tmp_fd)
    database_url = f'sqlite+aiosqlite:///{tmp_path}'

    engine = create_async_engine(database_url, echo=False)

    # Pragmas SQLite (WAL, FK, busy_timeout)
    from sqlalchemy import event

    @event.listens_for(engine.sync_engine, 'connect')
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA journal_mode=WAL')
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.execute('PRAGMA busy_timeout=5000')
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    TestSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with TestSessionLocal() as session:
            game = Game(day=1, living_cost_cents=5000, living_cost_interval_days=7)
            session.add(game)
            await session.flush()

            store = Store(game_id=game.id, name='Тестовая точка', cash_cents=0)
            session.add(store)
            await session.flush()

            # Второй магазин для transfer тестов
            store2 = Store(game_id=game.id, name='Тестовая точка 2', cash_cents=0)
            session.add(store2)
            await session.flush()

            product = Product(
                game_id=game.id,
                code='TEST-PROD-1',
                name='Тестовый товар',
                category='Еда',
                base_buy_price_cents=2000,
                base_sell_price_cents=3000,
            )
            session.add(product)
            await session.flush()

            store_product = StoreProduct(
                store_id=store.id,
                product_id=product.id,
                quantity=0,
                inventory_value_cents=0,
            )
            session.add(store_product)
            await session.flush()

            owner = OwnerAccount(game_id=game.id, balance_cents=0)
            session.add(owner)
            await session.flush()

            await session.commit()

            yield session
    finally:
        await engine.dispose()
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


@pytest.fixture
def test_client():
    """Synchronic TestClient для проверки эндпоинтов."""
    from app.main import app

    return TestClient(app)
