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


@pytest.mark.asyncio
async def test_supply_happy_path(async_session: AsyncSession):
    """supply: успешная поставка, остаток и стоимость увеличиваются, касса уменьшается."""
    service = OperationService()

    from sqlalchemy import select

    from app.db.models import Game, Product, Store, StoreProduct

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    product = await async_session.get(Product, 1)

    assert game is not None
    assert store is not None
    assert product is not None

    initial_cash = store.cash_cents
    amount_per_unit = 2000  # 20.00 за единицу
    qty = 5
    total = qty * amount_per_unit  # 10000

    # Убедимся, что в кассе достаточно средств через capital_in
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=20_000)
    await async_session.refresh(store)
    assert store.cash_cents >= total

    op = await service.supply(
        async_session,
        game_id=game.id,
        store_id=store.id,
        lines=[{'product_id': product.id, 'qty': qty, 'unit_price_cents': amount_per_unit}],
    )

    # Проверяем журнал
    assert op.id is not None
    assert op.type == OperationType.SUPPLY
    assert op.store_cash_delta_cents == -total
    assert op.store_cash_after_cents == initial_cash + 20_000 - total

    # Проверяем StoreProduct (перезагружаем из БД)
    sp_result = await async_session.execute(
        select(StoreProduct).where(
            StoreProduct.store_id == store.id,
            StoreProduct.product_id == product.id,
        )
    )
    sp = sp_result.scalar_one()
    assert sp.quantity == qty
    assert sp.inventory_value_cents == total

    await async_session.commit()


@pytest.mark.asyncio
async def test_supply_insufficient_cash(async_session: AsyncSession):
    """supply: нехватка денег в кассе → ошибка, операция не записана."""
    service = OperationService()

    from app.db.models import Game, Product, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    product = await async_session.get(Product, 1)

    assert game is not None and store is not None and product is not None

    # Касса пуста (0 копеек), пытаемся закупить на 10000
    with pytest.raises(Exception) as exc_info:
        await service.supply(
            async_session,
            game_id=game.id,
            store_id=store.id,
            lines=[{'product_id': product.id, 'qty': 5, 'unit_price_cents': 2000}],
        )

    assert exc_info.value.code == 'INSUFFICIENT_STORE_CASH'

    # Операция не записана
    result = await async_session.get(Operation, 1)
    assert result is None


@pytest.mark.asyncio
async def test_expense_happy_path(async_session: AsyncSession):
    """expense: успешное списание расхода из кассы, кэш уменьшается."""
    service = OperationService()

    from app.db.models import Game, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    assert game is not None and store is not None

    # Вносим капитал, чтобы в кассе были средства
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=10_000)
    await async_session.refresh(store)
    initial_cash = store.cash_cents
    assert initial_cash == 10_000

    amount = 3_000  # 30.00

    op = await service.expense(
        async_session,
        game_id=game.id,
        store_id=store.id,
        amount_cents=amount,
    )

    # Проверяем журнал
    assert op.id is not None
    assert op.type == OperationType.EXPENSE
    assert op.store_cash_delta_cents == -amount
    assert op.store_cash_after_cents == initial_cash - amount
    assert op.owner_delta_cents == 0
    assert op.owner_cash_after_cents == 0
    assert op.day == 1

    # Проверяем кэш точки
    await async_session.refresh(store)
    assert store.cash_cents == initial_cash - amount

    await async_session.commit()


@pytest.mark.asyncio
async def test_expense_insufficient_cash_rejected(async_session: AsyncSession):
    """expense: нехватка денег при allow_overdraft=False → ошибка, операция не записана."""
    service = OperationService()

    from app.db.models import Game, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    assert game is not None and store is not None

    # Касса пуста (0 копеек), пытаемся списать 1000
    with pytest.raises(Exception) as exc_info:
        await service.expense(
            async_session,
            game_id=game.id,
            store_id=store.id,
            amount_cents=1000,
            allow_overdraft=False,
        )

    assert exc_info.value.code == 'INSUFFICIENT_STORE_CASH'

    # Операция не записана
    result = await async_session.get(Operation, 1)
    assert result is None
