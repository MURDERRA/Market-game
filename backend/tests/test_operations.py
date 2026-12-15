"""Тесты операций ядра (Этап 1)."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Operation, OperationType, Store
from app.services.operation_service import OperationService


@pytest.mark.asyncio
async def test_capital_in_happy_path(async_session: AsyncSession):
    """capital_in: успешное внесение капитала, кэш увеличивается, операция записана."""
    service = OperationService()

    # Получаем созданную в фикстуре игру и точку
    from app.db.models import Game

    result = await async_session.get(Game, 1)
    assert result is not None
    game_id = result.id

    store_result = await async_session.get(Store, 1)
    assert store_result is not None
    store_id = store_result.id
    initial_cash = store_result.cash_cents

    amount = 10_000  # 100.00

    op = await service.capital_in(
        async_session, game_id=game_id, store_id=store_id, amount_cents=amount
    )

    # Проверяем запись в журнале
    assert op.id is not None
    assert op.type == OperationType.CAPITAL_IN
    assert op.store_cash_delta_cents == amount
    assert op.store_cash_after_cents == initial_cash + amount
    assert op.owner_delta_cents == 0
    assert op.owner_cash_after_cents == 0
    assert op.day == 1

    # Проверяем кэш точки (обновлён в сессии)
    await async_session.refresh(store_result)
    assert store_result.cash_cents == initial_cash + amount

    # Коммит — ответственность вызывающего (в тесте фикстура уже закоммитила базу,
    # но изменения кэша ещё не закоммичены, так что делаем flush/commit здесь)
    await async_session.commit()

    # Проверяем после коммита
    await async_session.refresh(store_result)
    assert store_result.cash_cents == initial_cash + amount


@pytest.mark.asyncio
async def test_capital_in_zero_amount_rejected(async_session: AsyncSession):
    """capital_in: amount=0 должен быть отвергнут, операция не записана."""
    service = OperationService()

    from app.db.models import Game, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)

    with pytest.raises(Exception) as exc_info:
        await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=0)

    # Доменная ошибка
    assert exc_info.value.code == 'INVALID_AMOUNT'

    # Операция не записана в журнал (откат сессии вызывающего)
    result = await async_session.get(Operation, 1)
    assert result is None


@pytest.mark.asyncio
async def test_capital_in_negative_amount_rejected(async_session: AsyncSession):
    """capital_in: отрицательная сумма должна быть отвергнута."""
    service = OperationService()

    from app.db.models import Game, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)

    with pytest.raises(Exception) as exc_info:
        await service.capital_in(
            async_session, game_id=game.id, store_id=store.id, amount_cents=-100
        )

    assert exc_info.value.code == 'INVALID_AMOUNT'

    result = await async_session.get(Operation, 1)
    assert result is None


@pytest.mark.asyncio
async def test_capital_in_bool_rejected(async_session: AsyncSession):
    """capital_in: bool (True) не является допустимой суммой."""
    service = OperationService()

    from app.db.models import Game, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)

    with pytest.raises(Exception) as exc_info:
        await service.capital_in(
            async_session,
            game_id=game.id,
            store_id=store.id,
            amount_cents=True,  # type: ignore[arg-type]
        )

    assert exc_info.value.code == 'INVALID_AMOUNT'

    result = await async_session.get(Operation, 1)
    assert result is None
