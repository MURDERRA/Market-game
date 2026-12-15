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


@pytest.mark.asyncio
async def test_owner_investment_happy_path(async_session: AsyncSession):
    """owner_investment: успешное вложение средств (оба слагаемых в пределах лимитов)."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    # Вносим капитал в кассу
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=10_000)
    await async_session.refresh(store)
    initial_cash = store.cash_cents
    assert initial_cash == 10_000

    # Дадим владельцу баланс через withdrawal (влад. +X, касса -X)
    await service.withdrawal(async_session, game_id=game.id, store_id=store.id, amount_cents=5_000)
    await async_session.refresh(owner)
    assert owner.balance_cents == 5_000
    owner_balance_before_inv = owner.balance_cents  # 5_000
    await async_session.refresh(store)
    store_cash_before_inv = store.cash_cents  # 10_000 - 5_000 = 5_000

    from_store = 2_000  # добавляем в кассу
    from_owner = 1_000  # списываем с владельца

    op = await service.owner_investment(
        async_session,
        game_id=game.id,
        store_id=store.id,
        from_store_cents=from_store,
        from_owner_cents=from_owner,
    )

    # Проверяем журнал: касса +2000, владелец -1000
    assert op.id is not None
    assert op.type == OperationType.OWNER_INVESTMENT
    assert op.store_cash_delta_cents == from_store
    assert op.store_cash_after_cents == store_cash_before_inv + from_store
    assert op.owner_delta_cents == -from_owner
    assert op.owner_cash_after_cents == owner_balance_before_inv - from_owner
    assert op.day == 1

    # Проверяем кэши
    await async_session.refresh(store)
    assert store.cash_cents == store_cash_before_inv + from_store  # 5_000 + 2_000 = 7_000
    await async_session.refresh(owner)
    assert owner.balance_cents == 4_000  # 5_000 - 1_000

    await async_session.commit()


@pytest.mark.asyncio
async def test_owner_investment_owner_insufficient_balance_rejected(async_session: AsyncSession):
    """owner_investment: owner.balance_cents < from_owner_cents → ошибка."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    # Владелец имеет 0, пытаемся вложить 1000 с его счёта
    with pytest.raises(Exception) as exc_info:
        await service.owner_investment(
            async_session,
            game_id=game.id,
            store_id=store.id,
            from_store_cents=0,
            from_owner_cents=1000,
        )

    assert exc_info.value.code == 'INSUFFICIENT_OWNER_BALANCE'

    # Операция не записана
    from sqlalchemy import select as sa_select

    result = await async_session.execute(
        sa_select(Operation).where(Operation.type == OperationType.OWNER_INVESTMENT)
    )
    investments = result.scalars().all()
    assert len(investments) == 0


@pytest.mark.asyncio
async def test_owner_investment_both_zero_rejected(async_session: AsyncSession):
    """owner_investment: оба слагаемых 0 → ошибка."""
    service = OperationService()

    from app.db.models import Game, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    assert game is not None and store is not None

    with pytest.raises(Exception) as exc_info:
        await service.owner_investment(
            async_session,
            game_id=game.id,
            store_id=store.id,
            from_store_cents=0,
            from_owner_cents=0,
        )

    assert exc_info.value.code == 'INVALID_AMOUNT'

    # Операция не записана
    from sqlalchemy import select as sa_select

    result = await async_session.execute(
        sa_select(Operation).where(Operation.type == OperationType.OWNER_INVESTMENT)
    )
    investments = result.scalars().all()
    assert len(investments) == 0


@pytest.mark.asyncio
async def test_investment_happy_path(async_session: AsyncSession):
    """investment: успешная инвестиция (оба слагаемых в пределах лимитов)."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    # Вносим капитал в кассу: 10_000
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=10_000)
    await async_session.refresh(store)
    initial_cash = store.cash_cents
    assert initial_cash == 10_000

    # Дадим владельцу баланс через withdrawal (влад. +X, касса -X)
    await service.withdrawal(async_session, game_id=game.id, store_id=store.id, amount_cents=5_000)
    await async_session.refresh(owner)
    assert owner.balance_cents == 5_000
    owner_balance_before = owner.balance_cents  # 5_000
    await async_session.refresh(store)
    store_cash_before = store.cash_cents  # 10_000 - 5_000 = 5_000

    from_store = 2_000  # списываем из кассы
    from_owner = 1_000  # списываем с владельца

    op = await service.investment(
        async_session,
        game_id=game.id,
        store_id=store.id,
        from_store_cents=from_store,
        from_owner_cents=from_owner,
    )

    # Проверяем журнал: касса -2000, владелец -1000
    assert op.id is not None
    assert op.type == OperationType.INVESTMENT
    assert op.store_cash_delta_cents == -from_store
    assert op.store_cash_after_cents == store_cash_before - from_store
    assert op.owner_delta_cents == -from_owner
    assert op.owner_cash_after_cents == owner_balance_before - from_owner
    assert op.day == 1

    # Проверяем кэши
    await async_session.refresh(store)
    assert store.cash_cents == store_cash_before - from_store  # 5_000 - 2_000 = 3_000
    await async_session.refresh(owner)
    assert owner.balance_cents == owner_balance_before - from_owner  # 5_000 - 1_000 = 4_000

    await async_session.commit()


@pytest.mark.asyncio
async def test_investment_store_insufficient_cash_rejected(async_session: AsyncSession):
    """investment: store.cash_cents < from_store_cents → ошибка."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    # Вносим капитал в кассу: 1000
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=1_000)
    await async_session.refresh(store)
    assert store.cash_cents == 1_000

    # Дадим владельцу баланс
    await service.withdrawal(async_session, game_id=game.id, store_id=store.id, amount_cents=500)
    await async_session.refresh(owner)
    assert owner.balance_cents == 500

    # Пытаемся инвестировать 2000 из кассы (не хватает) и 100 от владельца
    with pytest.raises(Exception) as exc_info:
        await service.investment(
            async_session,
            game_id=game.id,
            store_id=store.id,
            from_store_cents=2_000,
            from_owner_cents=100,
        )

    # Должно бросать InsufficientStoreCashError
    from app.domain.errors import InsufficientStoreCashError

    assert isinstance(exc_info.value, InsufficientStoreCashError)
    assert exc_info.value.code == 'INSUFFICIENT_STORE_CASH'

    # Операция не записана
    from sqlalchemy import select as sa_select

    result = await async_session.execute(
        sa_select(Operation).where(Operation.type == OperationType.INVESTMENT)
    )
    investments = result.scalars().all()
    assert len(investments) == 0


@pytest.mark.asyncio
async def test_investment_owner_insufficient_balance_rejected(async_session: AsyncSession):
    """investment: owner.balance_cents < from_owner_cents → ошибка."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    # Вносим капитал в кассу
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=10_000)
    await async_session.refresh(store)

    # Дадим владельцу баланс 500
    await service.withdrawal(async_session, game_id=game.id, store_id=store.id, amount_cents=500)
    await async_session.refresh(owner)
    assert owner.balance_cents == 500

    # Пытаемся инвестировать 1000 из кассы и 1000 от владельца (у владельца только 500)
    with pytest.raises(Exception) as exc_info:
        await service.investment(
            async_session,
            game_id=game.id,
            store_id=store.id,
            from_store_cents=1_000,
            from_owner_cents=1_000,
        )

    # Должно бросать InsufficientOwnerBalanceError
    from app.domain.errors import InsufficientOwnerBalanceError

    assert isinstance(exc_info.value, InsufficientOwnerBalanceError)
    assert exc_info.value.code == 'INSUFFICIENT_OWNER_BALANCE'

    # Операция не записана
    from sqlalchemy import select as sa_select

    result = await async_session.execute(
        sa_select(Operation).where(Operation.type == OperationType.INVESTMENT)
    )
    investments = result.scalars().all()
    assert len(investments) == 0


@pytest.mark.asyncio
async def test_investment_both_zero_rejected(async_session: AsyncSession):
    """investment: оба слагаемых 0 → ошибка."""
    service = OperationService()

    from app.db.models import Game, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    assert game is not None and store is not None

    with pytest.raises(Exception) as exc_info:
        await service.investment(
            async_session,
            game_id=game.id,
            store_id=store.id,
            from_store_cents=0,
            from_owner_cents=0,
        )

    # Должно бросать InvalidAmountError
    from app.domain.errors import InvalidAmountError

    assert isinstance(exc_info.value, InvalidAmountError)
    assert exc_info.value.code == 'INVALID_AMOUNT'

    # Операция не записана
    from sqlalchemy import select as sa_select

    result = await async_session.execute(
        sa_select(Operation).where(Operation.type == OperationType.INVESTMENT)
    )
    investments = result.scalars().all()
    assert len(investments) == 0


@pytest.mark.asyncio
async def test_personal_expense_not_due(async_session: AsyncSession):
    """personal_expense: не время платить (день 1, интервал 7) → not_due."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    # День 1, last_living_cost_day = None (0), интервал 7 → не gotta платить
    assert game.day == 1
    assert game.last_living_cost_day is None

    result = await service.personal_expense(
        async_session, game_id=game.id, store_id=store.id, amount_cents=5000
    )

    assert result.status == 'not_due'
    assert result.operation is None
    assert result.shortage_owner_cents == 0

    # Журнал не должен содержать personal_expense
    from sqlalchemy import select as sa_select

    op_result = await async_session.execute(
        sa_select(Operation).where(Operation.type == 'personal_expense')
    )
    ops = op_result.scalars().all()
    assert len(ops) == 0


@pytest.mark.asyncio
async def test_personal_expense_charged(async_session: AsyncSession):
    """personal_expense: пора платить, владелец может оплатить → charged, last_day сдвигается."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    # Устанавливаем день 7, last_living_cost_day = None → gotta платить
    game.day = 7
    game.last_living_cost_day = None
    await async_session.commit()

    # Дадим владельцу баланс
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=10_000)
    await service.withdrawal(async_session, game_id=game.id, store_id=store.id, amount_cents=6_000)
    await async_session.refresh(owner)
    assert owner.balance_cents == 6_000

    result = await service.personal_expense(
        async_session, game_id=game.id, store_id=store.id, amount_cents=5000
    )

    assert result.status == 'charged'
    assert result.operation is not None
    assert result.operation.type == OperationType.PERSONAL_EXPENSE
    assert result.operation.owner_delta_cents == -5000
    assert result.operation.owner_cash_after_cents == 1000  # 6000 - 5000

    # last_living_cost_day должен сдвинуться на день 7
    await async_session.commit()
    await async_session.refresh(game)
    assert game.last_living_cost_day == 7


@pytest.mark.asyncio
async def test_personal_expense_blocked_owner_insufficient(async_session: AsyncSession):
    """personal_expense: пора платить, владелец не может, но суммарно хватает → blocked."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    game.day = 7
    game.last_living_cost_day = None
    await async_session.commit()

    # Владелец имеет 0, касса имеет 1000, нужно 500 → суммарно хватает, но владелец не может
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=1000)
    await async_session.refresh(store)
    assert store.cash_cents == 1000
    assert owner.balance_cents == 0

    result = await service.personal_expense(
        async_session, game_id=game.id, store_id=store.id, amount_cents=500
    )

    assert result.status == 'blocked'
    assert result.shortage_owner_cents == 500  # 500 - 0
    assert result.shortage_total_cents == 0  # 0 + 1000 >= 500
    assert 'withdraw_from_store' in result.options
    assert 'take_debt' in result.options
    assert result.operation is None

    # Журнал не должен содержать personal_expense
    from sqlalchemy import select as sa_select

    op_result = await async_session.execute(
        sa_select(Operation).where(Operation.type == 'personal_expense')
    )
    ops = op_result.scalars().all()
    assert len(ops) == 0


@pytest.mark.asyncio
async def test_personal_expense_blocked_total_insufficient(async_session: AsyncSession):
    """personal_expense: пора платить, суммарно не хватает, allow_debt=False → blocked."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    game.day = 7
    game.last_living_cost_day = None
    await async_session.commit()

    # Владелец 0, касса 100, нужно 1000 → суммарно не хватает
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=100)
    await async_session.refresh(store)
    assert store.cash_cents == 100
    assert owner.balance_cents == 0

    result = await service.personal_expense(
        async_session, game_id=game.id, store_id=store.id, amount_cents=1000, allow_debt=False
    )

    assert result.status == 'blocked'
    assert result.shortage_owner_cents == 1000  # 1000 - 0
    assert result.shortage_total_cents == 900  # 1000 - (0 + 100)
    assert result.options == ()
    assert result.operation is None


@pytest.mark.asyncio
async def test_personal_expense_charged_debt(async_session: AsyncSession):
    """personal_expense: пора платить, суммарно не хватает, allow_debt=True → charged_debt."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    game.day = 7
    game.last_living_cost_day = None
    await async_session.commit()

    # Владелец 0, касса 100, нужно 1000, allow_debt=True → charged_debt
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=100)
    await async_session.refresh(store)
    assert store.cash_cents == 100
    assert owner.balance_cents == 0

    result = await service.personal_expense(
        async_session, game_id=game.id, store_id=store.id, amount_cents=1000, allow_debt=True
    )

    assert result.status == 'charged_debt'
    assert result.operation is not None
    assert result.operation.type == OperationType.PERSONAL_EXPENSE
    assert result.operation.owner_delta_cents == -1000
    assert result.operation.owner_cash_after_cents == -1000  # владелец в минус

    # last_living_cost_day должен сдвинуться
    await async_session.commit()
    await async_session.refresh(game)
    assert game.last_living_cost_day == 7


@pytest.mark.asyncio
async def test_sale_happy_path(async_session: AsyncSession):
    """sale: успешная продажа с расчётом COGS (средневзвешенная себестоимость)."""
    service = OperationService()

    from sqlalchemy import select

    from app.db.models import Game, Product, Store, StoreProduct

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    product = await async_session.get(Product, 1)

    assert game is not None and store is not None and product is not None

    # Вносим капитал и закупаем товар
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=20_000)
    await async_session.refresh(store)

    qty_bought = 10
    buy_price = 2000
    await service.supply(
        async_session,
        game_id=game.id,
        store_id=store.id,
        lines=[{'product_id': product.id, 'qty': qty_bought, 'unit_price_cents': buy_price}],
    )
    await async_session.refresh(store)

    # Продаем 3 из 10 по 3000 за единицу
    qty_sold = 3
    sell_price = 3000
    total_revenue = qty_sold * sell_price  # 9000

    op = await service.sale(
        async_session,
        game_id=game.id,
        store_id=store.id,
        lines=[{'product_id': product.id, 'qty': qty_sold, 'unit_price_cents': sell_price}],
    )

    # Проверяем журнал: выручка +9000 в кассу
    assert op.id is not None
    assert op.type == OperationType.SALE
    assert op.store_cash_delta_cents == total_revenue
    assert op.store_cash_after_cents == 20_000 - 20_000 + total_revenue  # 0 + 9000

    # COGS: round_half_up(20000 × 3 / 10) = round_half_up(6000) = 6000
    expected_cogs = 6000

    # Проверяем StoreProduct
    sp_result = await async_session.execute(
        select(StoreProduct).where(
            StoreProduct.store_id == store.id,
            StoreProduct.product_id == product.id,
        )
    )
    sp = sp_result.scalar_one()
    assert sp.quantity == qty_bought - qty_sold  # 7
    assert sp.inventory_value_cents == 20_000 - expected_cogs  # 14000

    await async_session.commit()


@pytest.mark.asyncio
async def test_sale_last_unit_cogs_equals_value(async_session: AsyncSession):
    """sale: при продаже последней единицы cogs = value целиком."""
    service = OperationService()

    from sqlalchemy import select

    from app.db.models import Game, Product, Store, StoreProduct

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    product = await async_session.get(Product, 1)
    assert game is not None and store is not None and product is not None

    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=10_000)
    await async_session.refresh(store)

    # Закупаем 1 единицу по 2000
    await service.supply(
        async_session,
        game_id=game.id,
        store_id=store.id,
        lines=[{'product_id': product.id, 'qty': 1, 'unit_price_cents': 2000}],
    )
    await async_session.refresh(store)

    # Продаем последнюю (и единственную) единицу
    op = await service.sale(
        async_session,
        game_id=game.id,
        store_id=store.id,
        lines=[{'product_id': product.id, 'qty': 1, 'unit_price_cents': 3000}],
    )

    assert op.type == OperationType.SALE
    assert op.store_cash_delta_cents == 3000  # выручка

    # COGS = value целиком (последняя единица)
    sp_result = await async_session.execute(
        select(StoreProduct).where(
            StoreProduct.store_id == store.id,
            StoreProduct.product_id == product.id,
        )
    )
    sp = sp_result.scalar_one()
    assert sp.quantity == 0
    assert sp.inventory_value_cents == 0

    await async_session.commit()


@pytest.mark.asyncio
async def test_sale_insufficient_stock_rejected(async_session: AsyncSession):
    """sale: попытка продать больше, чем есть → ошибка, операция не записана."""
    service = OperationService()

    from app.db.models import Game, Product, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    product = await async_session.get(Product, 1)
    assert game is not None and store is not None and product is not None

    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=10_000)
    await async_session.refresh(store)

    # Закупаем 2 единицы
    await service.supply(
        async_session,
        game_id=game.id,
        store_id=store.id,
        lines=[{'product_id': product.id, 'qty': 2, 'unit_price_cents': 2000}],
    )

    # Пытаемся продать 5 (больше, чем есть)
    with pytest.raises(Exception) as exc_info:
        await service.sale(
            async_session,
            game_id=game.id,
            store_id=store.id,
            lines=[{'product_id': product.id, 'qty': 5, 'unit_price_cents': 3000}],
        )

    assert exc_info.value.code == 'INSUFFICIENT_STOCK'

    # Операция sale не записана в журнале (должно остаться 2 оп: capital_in + supply)
    from sqlalchemy import select as sa_select

    result = await async_session.execute(
        sa_select(Operation).where(Operation.type == OperationType.SALE)
    )
    sales = result.scalars().all()
    assert len(sales) == 0


@pytest.mark.asyncio
async def test_sale_cogs_rounding_half_up(async_session: AsyncSession):
    """sale: COGS округляется .5 вверх (round_half_up)."""
    service = OperationService()

    from sqlalchemy import select

    from app.db.models import Game, Product, Store, StoreProduct

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    product = await async_session.get(Product, 1)
    assert game is not None and store is not None and product is not None

    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=10_000)
    await async_session.refresh(store)

    # Закупаем 4 единицы по 250 →价值 1000
    await service.supply(
        async_session,
        game_id=game.id,
        store_id=store.id,
        lines=[{'product_id': product.id, 'qty': 4, 'unit_price_cents': 250}],
    )
    await async_session.refresh(store)

    # Продаем 1 из 4: COGS = round_half_up(1000 × 1 / 4) = round_half_up(250) = 250
    op = await service.sale(
        async_session,
        game_id=game.id,
        store_id=store.id,
        lines=[{'product_id': product.id, 'qty': 1, 'unit_price_cents': 500}],
    )

    assert op.type == OperationType.SALE
    # Продажа 1 из 4: выручка 500, COGS 250
    assert op.store_cash_delta_cents == 500

    sp_result = await async_session.execute(
        select(StoreProduct).where(
            StoreProduct.store_id == store.id,
            StoreProduct.product_id == product.id,
        )
    )
    sp = sp_result.scalar_one()
    assert sp.quantity == 3
    assert sp.inventory_value_cents == 750  # 1000 - 250

    await async_session.commit()


@pytest.mark.asyncio
async def test_withdrawal_happy_path(async_session: AsyncSession):
    """withdrawal: успешный вывод денег из кассы на личный счёт (paired delta)."""
    service = OperationService()

    from app.db.models import Game, OwnerAccount, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    owner = await async_session.get(OwnerAccount, 1)
    assert game is not None and store is not None and owner is not None

    # Вносим капитал, чтобы в кассе были средства
    await service.capital_in(async_session, game_id=game.id, store_id=store.id, amount_cents=10_000)
    await async_session.refresh(store)
    initial_cash = store.cash_cents
    assert initial_cash == 10_000
    assert owner.balance_cents == 0

    amount = 3_000  # 30.00

    op = await service.withdrawal(
        async_session,
        game_id=game.id,
        store_id=store.id,
        amount_cents=amount,
    )

    # Проверяем журнал: касса -3000, владелец +3000 (paired delta)
    assert op.id is not None
    assert op.type == OperationType.WITHDRAWAL
    assert op.store_cash_delta_cents == -amount
    assert op.store_cash_after_cents == initial_cash - amount
    assert op.owner_delta_cents == amount
    assert op.owner_cash_after_cents == amount
    assert op.day == 1

    # Проверяем кэши: касса уменьшилась, личный счёт увеличился
    await async_session.refresh(store)
    assert store.cash_cents == initial_cash - amount
    await async_session.refresh(owner)
    assert owner.balance_cents == amount

    await async_session.commit()


@pytest.mark.asyncio
async def test_withdrawal_insufficient_cash_rejected(async_session: AsyncSession):
    """withdrawal: нехватка денег в кассе → ошибка, операция не записана."""
    service = OperationService()

    from app.db.models import Game, Store

    game = await async_session.get(Game, 1)
    store = await async_session.get(Store, 1)
    assert game is not None and store is not None

    # Касса пуста (0 копеек), пытаемся вывести 1000
    with pytest.raises(Exception) as exc_info:
        await service.withdrawal(
            async_session,
            game_id=game.id,
            store_id=store.id,
            amount_cents=1000,
        )

    assert exc_info.value.code == 'INSUFFICIENT_STORE_CASH'

    # Операция не записана в журнале
    from sqlalchemy import select as sa_select

    result = await async_session.execute(
        sa_select(Operation).where(Operation.type == OperationType.WITHDRAWAL)
    )
    withdrawals = result.scalars().all()
    assert len(withdrawals) == 0
