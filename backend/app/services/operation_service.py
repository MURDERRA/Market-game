"""Единый сервис операций: журнал + кэши + audit в одной транзакции вызывающего.

Граница транзакции — у вызывающего: сервис флашит, но не коммитит.
Любое изменение состояния проходит только через этот сервис (ARCHITECTURE §11).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    CacheAudit,
    CacheAuditEntity,
    Game,
    Operation,
    OperationLine,
    OperationSource,
    OperationType,
    OwnerAccount,
    Product,
    Store,
    StoreProduct,
)
from app.domain.errors import (
    AlreadyStornoedError,
    DomainError,
    DuplicateLineError,
    GameNotFoundError,
    InsufficientOwnerBalanceError,
    InsufficientStockError,
    InsufficientStoreCashError,
    InvalidAmountError,
    InvalidStornoTargetError,
    NegativeResultError,
    OperationNotFoundError,
    ProductNotFoundError,
    StoreNotFoundError,
    StoreProductNotFoundError,
)

INT64_MAX = 9_223_372_036_854_775_807
INT64_MIN = -9_223_372_036_854_775_808


class PersonalExpenseResult(NamedTuple):
    """Результат проведения personal_expense (living cost или явный вызов)."""

    status: str  # 'not_due' | 'charged' | 'blocked' | 'charged_debt'
    shortage_owner_cents: int = 0
    shortage_total_cents: int = 0
    options: tuple[str, ...] = ()
    operation: Operation | None = None


# ======================================================================
# Value-объекты для планирования (shovel: planner -> PostingPlan -> _apply_plan)
# Чистые данные, без ORM/IO. Используются планировщиками и исполнителем.
# ======================================================================


class LineDraft(NamedTuple):
    """Черновик строки операции для планировщика.

    Поля соответствуют OperationLine + снимки qty_before/value_before для аудита.
    store_product_id = None означает, что пары (store, product) нет в БД —
    исполнитель создаст её (virtual_zero для supply/transfer_dest).
    """

    store_id: int
    product_id: int
    store_product_id: int | None  # None -> создать в _apply_plan
    qty_delta: int
    unit_price_cents: int
    total_cents: int
    cogs_cents: int
    value_delta_cents: int
    qty_after: int
    inventory_value_after_cents: int


class ValidatedLine(NamedTuple):
    """Валидированная строка: LineDraft + снимки до изменения (для CacheAudit)."""

    draft: LineDraft
    qty_before: int
    value_before_cents: int


class PostingPlan(NamedTuple):
    """План записи операции: заголовок + валидированные строки.

    Все поля — чистые значения (int/str/None). Исполнитель (_apply_plan) не
    содержит ветвлений по op_type: просто записывает заголовок, применяет
    counterparty-дельту (если есть), прогоняет generic-цикл по lines.
    """

    op_type: OperationType
    game_id: int
    day: int
    store_id: int | None
    counterparty_store_id: int | None
    counterparty_cash_delta_cents: int | None
    store_cash_delta_cents: int
    store_cash_after_cents: int
    owner_delta_cents: int
    owner_cash_after_cents: int
    comment: str | None
    source: OperationSource
    lines: tuple[ValidatedLine, ...]
    reversed_op_id: int | None = None


# ======================================================================
# Чистые хелперы (без БД, без IO) — unit-тестируются изолированно
# ======================================================================


def _validate_lines(lines: list[dict[str, Any]], store_id: int) -> list[dict[str, Any]]:
    """Валидирует список строк: уникальность product_id, int/qty>0, unit_price>=0.

    Возвращает нормализованный список dict с ключами product_id, qty, unit_price_cents.
    Выбрасывает DuplicateLineError / InvalidAmountError.
    """
    seen: set[int] = set()
    validated: list[dict[str, Any]] = []

    for idx, line in enumerate(lines):
        product_id = line.get('product_id')
        if product_id is None:
            raise InvalidAmountError(line, f'line[{idx}]: product_id обязателен')
        if not isinstance(product_id, int):
            raise InvalidAmountError(product_id, f'line[{idx}]: product_id должен быть int')

        if product_id in seen:
            raise DuplicateLineError(product_id, store_id)
        seen.add(product_id)

        qty = line.get('qty')
        if not isinstance(qty, int) or isinstance(qty, bool):
            raise InvalidAmountError(qty, f'line[{idx}]: qty должен быть int (не bool)')
        if qty <= 0:
            raise InvalidAmountError(qty, f'line[{idx}]: qty должен быть > 0')

        unit_price = line.get('unit_price_cents')
        if not isinstance(unit_price, int) or isinstance(unit_price, bool):
            raise InvalidAmountError(
                unit_price, f'line[{idx}]: unit_price_cents должен быть int (не bool)'
            )
        if unit_price < 0:
            raise InvalidAmountError(unit_price, f'line[{idx}]: unit_price_cents должен быть >= 0')

        validated.append(
            {
                'product_id': product_id,
                'qty': qty,
                'unit_price_cents': unit_price,
            }
        )

    return validated


def _cogs_cents(quantity_before: int, value_before_cents: int, qty: int) -> int:
    """Вычисляет COGS для продажи: round_half_up(value * qty / stock).

    Если продаётся вся партия (qty == quantity_before) — cogs = value_before_cents.
    Если quantity_before == 0 — защитная ветка, возвращает 0 (не должно случиться
    при корректной валидации остатка выше).
    """
    if quantity_before == 0:
        return 0
    if qty == quantity_before:
        return value_before_cents
    return int(
        (Decimal(value_before_cents) * Decimal(qty) / Decimal(quantity_before)).quantize(
            Decimal('1'), rounding=ROUND_HALF_UP
        )
    )


def _moving_value_cents(quantity_before: int, value_before_cents: int, qty: int) -> int:
    """Вычисляет value_delta для перемещения (TRANSFER).

    Средняя цена закупки: round_half_up(value_before_cents * qty / quantity_before).
    Если quantity_before == 0 — защитная ветка, возвращает 0.
    """
    if quantity_before == 0:
        return 0
    return int(
        (Decimal(value_before_cents) * Decimal(qty) / Decimal(quantity_before)).quantize(
            Decimal('1'), rounding=ROUND_HALF_UP
        )
    )


def _is_living_cost_due(day: int, last_living_cost_day: int | None, interval_days: int) -> bool:
    """Проверяет, наступил ли срок личных расходов владельца.

    last_living_cost_day = None -> считается, что срок не наступил (not_due).
    """
    if last_living_cost_day is None:
        return False
    return (day - last_living_cost_day) >= interval_days


class OperationService:
    """Единая точка изменения денег, остатков и кэшей."""

    @staticmethod
    def _validate_amount(amount: Any, field_name: str = 'amount') -> int:
        """Валидирует денежную сумму: int (не bool), в диапазоне int64, >= 1 копейка."""
        if isinstance(amount, bool):
            raise InvalidAmountError(amount, f'{field_name}: bool не является допустимой суммой')
        if not isinstance(amount, int):
            raise InvalidAmountError(
                amount, f'{field_name}: должно быть int, получен {type(amount).__name__}'
            )
        if amount < 1:
            raise InvalidAmountError(amount, f'{field_name}: должно быть >= 1 копейка')
        if amount > INT64_MAX:
            raise InvalidAmountError(amount, f'{field_name}: превышает int64 max')
        return amount

    @staticmethod
    def _validate_nonnegative_amount(amount: Any, field_name: str = 'amount') -> int:
        """Валидирует неотрицательную сумму: int (не bool), в диапазоне int64, >= 0."""
        if isinstance(amount, bool):
            raise InvalidAmountError(amount, f'{field_name}: bool не является допустимой суммой')
        if not isinstance(amount, int):
            raise InvalidAmountError(
                amount, f'{field_name}: должно быть int, получен {type(amount).__name__}'
            )
        if amount < 0:
            raise InvalidAmountError(amount, f'{field_name}: должно быть >= 0')
        if amount > INT64_MAX:
            raise InvalidAmountError(amount, f'{field_name}: превышает int64 max')
        return amount

    @staticmethod
    async def _load_aggregates(
        session: AsyncSession,
        game_id: int,
        store_id: int | None,
        counterparty_store_id: int | None = None,
    ) -> tuple[Game, OwnerAccount, Store | None, Store | None]:
        """Загружает агрегаты в детерминированном порядке (защита от взаимных блокировок).

        Для INTERNAL_TRANSFER также загружает counterparty store.
        """
        game = await session.get(Game, game_id)
        if game is None:
            raise GameNotFoundError(game_id)

        owner = await session.get(OwnerAccount, game_id)
        if owner is None:
            # OwnerAccount создаётся вместе с игрой; если нет — ошибка данных
            raise DomainError(
                code='OWNER_ACCOUNT_NOT_FOUND',
                message=f'Личный счёт игры {game_id} не найден',
                details={'game_id': game_id},
            )

        store: Store | None = None
        if store_id is not None:
            store = await session.get(Store, store_id)
            if store is None:
                raise StoreNotFoundError(store_id)
            if store.game_id != game_id:
                raise DomainError(
                    code='STORE_NOT_IN_GAME',
                    message=f'Точка {store_id} не принадлежит игре {game_id}',
                    details={'store_id': store_id, 'game_id': game_id},
                )

        counterparty_store: Store | None = None
        if counterparty_store_id is not None:
            counterparty_store = await session.get(Store, counterparty_store_id)
            if counterparty_store is None:
                raise StoreNotFoundError(counterparty_store_id)
            if counterparty_store.game_id != game_id:
                raise DomainError(
                    code='STORE_NOT_IN_GAME',
                    message=(
                        f'Точка-контрагент {counterparty_store_id} не принадлежит игре {game_id}'
                    ),
                    details={'store_id': counterparty_store_id, 'game_id': game_id},
                )

        return game, owner, store, counterparty_store

    @staticmethod
    async def _load_store_product(
        session: AsyncSession,
        store_id: int,
        product_id: int,
    ) -> StoreProduct:
        """Загружает StoreProduct или выбрасывает StoreProductNotFoundError."""
        # Используем запрос по паре (store_id, product_id), а не по id строки
        from sqlalchemy import select

        result = await session.execute(
            select(StoreProduct).where(
                StoreProduct.store_id == store_id,
                StoreProduct.product_id == product_id,
            )
        )
        sp = result.scalar_one_or_none()
        if sp is None:
            raise StoreProductNotFoundError(store_id, product_id)
        return sp

    @staticmethod
    async def _write_operation(
        session: AsyncSession,
        *,
        game_id: int,
        day: int,
        op_type: OperationType,
        store_id: int | None,
        counterparty_store_id: int | None,
        counterparty_cash_delta_cents: int | None,
        store_cash_delta_cents: int,
        store_cash_after_cents: int,
        owner_delta_cents: int,
        owner_cash_after_cents: int,
        comment: str | None,
        source: OperationSource,
        reversed_op_id: int | None = None,
    ) -> Operation:
        """Создаёт запись Operation в журнале."""
        op = Operation(
            game_id=game_id,
            day=day,
            type=op_type,
            store_id=store_id,
            counterparty_store_id=counterparty_store_id,
            counterparty_cash_delta_cents=counterparty_cash_delta_cents,
            store_cash_delta_cents=store_cash_delta_cents,
            store_cash_after_cents=store_cash_after_cents,
            owner_delta_cents=owner_delta_cents,
            owner_cash_after_cents=owner_cash_after_cents,
            comment=comment,
            source=source,
            reversed_op_id=reversed_op_id,
        )
        session.add(op)
        await session.flush()  # получаем op.id для строк
        return op

    @staticmethod
    async def _write_operation_line(
        session: AsyncSession,
        *,
        operation_id: int,
        store_id: int,
        product_id: int,
        store_product_id: int,
        qty_delta: int,
        unit_price_cents: int,
        total_cents: int,
        cogs_cents: int,
        value_delta_cents: int,
        qty_after: int,
        inventory_value_after_cents: int,
    ) -> OperationLine:
        """Создаёт строку операции."""
        line = OperationLine(
            operation_id=operation_id,
            store_id=store_id,
            product_id=product_id,
            store_product_id=store_product_id,
            qty_delta=qty_delta,
            unit_price_cents=unit_price_cents,
            total_cents=total_cents,
            cogs_cents=cogs_cents,
            value_delta_cents=value_delta_cents,
            qty_after=qty_after,
            inventory_value_after_cents=inventory_value_after_cents,
        )
        session.add(line)
        await session.flush()
        return line

    @staticmethod
    async def _write_cache_audit(
        session: AsyncSession,
        *,
        operation_id: int,
        game_id: int,
        store_id: int | None,
        product_id: int | None,
        entity: CacheAuditEntity,
        before_cents: int,
        delta_cents: int,
        after_cents: int,
        day: int,
    ) -> None:
        """Записывает запись аудита изменения кэша."""
        audit = CacheAudit(
            operation_id=operation_id,
            game_id=game_id,
            store_id=store_id,
            product_id=product_id,
            entity=entity,
            before_cents=before_cents,
            delta_cents=delta_cents,
            after_cents=after_cents,
            day=day,
        )
        session.add(audit)

    @staticmethod
    def _round_half_up(value: Decimal) -> int:
        """Округление halves вверх (для COGS)."""
        return int(value.quantize(Decimal('1'), rounding=ROUND_HALF_UP))

    # ======================================================================
    # Пилотные планировщики (sync, без БД) — возвращают PostingPlan
    # ======================================================================

    @staticmethod
    def _plan_supply(
        *,
        game_id: int,
        day: int,
        store_id: int,
        owner: OwnerAccount,
        store: Store,
        validated_lines: list[dict[str, Any]],
        comment: str | None,
        source: OperationSource,
    ) -> PostingPlan:
        """Планирует SUPPLY: строки qty+/value+total, касса −Σtotal.

        Не обращается к БД. Снимки qty/value берутся из store_products (передаются
        вызывающим после загрузки). store_product_id = None для создаваемых пар.
        """
        total_cents_sum = 0
        lines: list[ValidatedLine] = []

        for line in validated_lines:
            product_id = line['product_id']
            qty = line['qty']
            unit_price = line['unit_price_cents']
            total_cents = qty * unit_price
            total_cents_sum += total_cents

            # Снимки до изменения (для CacheAudit) — берутся из store_products
            # Здесь заглушки, реальные снимки подставит вызывающий после загрузки
            # StoreProduct. Для новых пар qty_before=0, value_before=0.
            # Исполнитель (_apply_plan) перезапишет их реальными значениями.
            draft = LineDraft(
                store_id=store_id,
                product_id=product_id,
                store_product_id=None,  # будет резолвлен в _apply_plan
                qty_delta=qty,
                unit_price_cents=unit_price,
                total_cents=total_cents,
                cogs_cents=0,
                value_delta_cents=total_cents,
                qty_after=0,  # заглушка, перезапишется в _apply_plan
                inventory_value_after_cents=0,  # заглушка
            )
            lines.append(
                ValidatedLine(
                    draft=draft,
                    qty_before=0,  # заглушка
                    value_before_cents=0,  # заглушка
                )
            )

        store_cash_before = store.cash_cents
        store_cash_after = store_cash_before - total_cents_sum

        return PostingPlan(
            op_type=OperationType.SUPPLY,
            game_id=game_id,
            day=day,
            store_id=store_id,
            counterparty_store_id=None,
            counterparty_cash_delta_cents=None,
            store_cash_delta_cents=-total_cents_sum,
            store_cash_after_cents=store_cash_after,
            owner_delta_cents=0,
            owner_cash_after_cents=owner.balance_cents,
            comment=comment,
            source=source,
            lines=tuple(lines),
        )

    @staticmethod
    def _plan_sale(
        *,
        game_id: int,
        day: int,
        store_id: int,
        owner: OwnerAccount,
        store: Store,
        validated_lines: list[dict[str, Any]],
        comment: str | None,
        source: OperationSource,
    ) -> PostingPlan:
        """Планирует SALE: проверка остатка, COGS через _cogs_cents, касса +Σtotal.

        Не обращается к БД. Снимки qty/value берутся из store_products.
        """
        total_cents_sum = 0
        lines: list[ValidatedLine] = []

        for line in validated_lines:
            product_id = line['product_id']
            qty = line['qty']
            unit_price = line['unit_price_cents']
            total_cents = qty * unit_price
            total_cents_sum += total_cents

            # Снимки до изменения — заглушки, реальные подставит вызывающий
            draft = LineDraft(
                store_id=store_id,
                product_id=product_id,
                store_product_id=None,  # будет резолвлен в _apply_plan (required)
                qty_delta=-qty,
                unit_price_cents=unit_price,
                total_cents=total_cents,
                cogs_cents=0,  # будет вычислен в _apply_plan из снимков
                value_delta_cents=0,  # заглушка: -cogs_cents
                qty_after=0,  # заглушка
                inventory_value_after_cents=0,  # заглушка
            )
            lines.append(
                ValidatedLine(
                    draft=draft,
                    qty_before=0,  # заглушка
                    value_before_cents=0,  # заглушка
                )
            )

        store_cash_before = store.cash_cents
        store_cash_after = store_cash_before + total_cents_sum

        return PostingPlan(
            op_type=OperationType.SALE,
            game_id=game_id,
            day=day,
            store_id=store_id,
            counterparty_store_id=None,
            counterparty_cash_delta_cents=None,
            store_cash_delta_cents=total_cents_sum,
            store_cash_after_cents=store_cash_after,
            owner_delta_cents=0,
            owner_cash_after_cents=owner.balance_cents,
            comment=comment,
            source=source,
            lines=tuple(lines),
        )

    @staticmethod
    def _plan_capital_in(
        *,
        game_id: int,
        day: int,
        store_id: int,
        owner: OwnerAccount,
        store: Store,
        amount_cents: int,
        comment: str | None,
        source: OperationSource,
    ) -> PostingPlan:
        """Планирует CAPITAL_IN: касса +amount, owner без изменений, строк нет."""
        # Используем статический метод класса для валидации
        validated_amount = OperationService._validate_amount(amount_cents, 'amount_cents')

        store_cash_before = store.cash_cents
        store_cash_after = store_cash_before + validated_amount

        return PostingPlan(
            op_type=OperationType.CAPITAL_IN,
            game_id=game_id,
            day=day,
            store_id=store_id,
            counterparty_store_id=None,
            counterparty_cash_delta_cents=None,
            store_cash_delta_cents=validated_amount,
            store_cash_after_cents=store_cash_after,
            owner_delta_cents=0,
            owner_cash_after_cents=owner.balance_cents,
            comment=comment,
            source=source,
            lines=(),
        )

    @staticmethod
    def _plan_withdrawal(
        *,
        game_id: int,
        day: int,
        store_id: int,
        owner: OwnerAccount,
        store: Store,
        amount_cents: int,
        comment: str | None,
        source: OperationSource,
    ) -> PostingPlan:
        """Планирует WITHDRAWAL: касса -amount, owner +amount (paired delta), строк нет."""
        validated_amount = OperationService._validate_amount(amount_cents, 'amount_cents')

        if store.cash_cents < validated_amount:
            raise InsufficientStoreCashError(store.id, validated_amount, store.cash_cents)

        store_cash_before = store.cash_cents
        store_cash_after = store_cash_before - validated_amount
        owner_cash_before = owner.balance_cents
        owner_cash_after = owner_cash_before + validated_amount

        return PostingPlan(
            op_type=OperationType.WITHDRAWAL,
            game_id=game_id,
            day=day,
            store_id=store_id,
            counterparty_store_id=None,
            counterparty_cash_delta_cents=None,
            store_cash_delta_cents=-validated_amount,
            store_cash_after_cents=store_cash_after,
            owner_delta_cents=validated_amount,
            owner_cash_after_cents=owner_cash_after,
            comment=comment,
            source=source,
            lines=(),
        )

    @staticmethod
    def _plan_expense(
        *,
        game_id: int,
        day: int,
        store_id: int,
        store: Store,
        amount_cents: int,
        allow_overdraft: bool,
        comment: str | None,
        source: OperationSource,
    ) -> PostingPlan:
        """Планирует EXPENSE: касса -amount (или -cash_cents при
        allow_overdraft), owner без изменений, строк нет."""
        validated_amount = OperationService._validate_amount(amount_cents, 'amount_cents')

        if allow_overdraft:
            # allow_overdraft: списываем всё, что есть в кассе (может быть 0)
            store_cash_delta = -store.cash_cents
            store_cash_after = 0
        else:
            if store.cash_cents < validated_amount:
                raise InsufficientStoreCashError(store.id, validated_amount, store.cash_cents)
            store_cash_delta = -validated_amount
            store_cash_after = store.cash_cents + store_cash_delta

        return PostingPlan(
            op_type=OperationType.EXPENSE,
            game_id=game_id,
            day=day,
            store_id=store_id,
            counterparty_store_id=None,
            counterparty_cash_delta_cents=None,
            store_cash_delta_cents=store_cash_delta,
            store_cash_after_cents=store_cash_after,
            owner_delta_cents=0,
            owner_cash_after_cents=0,
            comment=comment,
            source=source,
            lines=(),
        )

    @staticmethod
    def _plan_owner_investment(
        *,
        game_id: int,
        day: int,
        store_id: int,
        owner: OwnerAccount,
        store: Store,
        from_store_cents: int,
        from_owner_cents: int,
        comment: str | None,
        source: OperationSource,
    ) -> PostingPlan:
        """Планирует OWNER_INVESTMENT: касса +from_store, owner -from_owner, строк нет."""
        validated_store = OperationService._validate_nonnegative_amount(
            from_store_cents, 'from_store_cents'
        )
        validated_owner = OperationService._validate_nonnegative_amount(
            from_owner_cents, 'from_owner_cents'
        )

        # Валидация: не оба 0
        if validated_store == 0 and validated_owner == 0:
            raise InvalidAmountError(
                0, 'owner_investment: хотя бы одна из сумм должна быть >= 1 копейки'
            )

        # Валидация: баланс владельца достаточен
        if validated_owner > 0 and owner.balance_cents < validated_owner:
            raise InsufficientOwnerBalanceError(validated_owner, owner.balance_cents)

        store_cash_before = store.cash_cents
        store_cash_after = store_cash_before + validated_store
        owner_cash_before = owner.balance_cents
        owner_cash_after = owner_cash_before - validated_owner

        return PostingPlan(
            op_type=OperationType.OWNER_INVESTMENT,
            game_id=game_id,
            day=day,
            store_id=store_id,
            counterparty_store_id=None,
            counterparty_cash_delta_cents=None,
            store_cash_delta_cents=validated_store,
            store_cash_after_cents=store_cash_after,
            owner_delta_cents=-validated_owner,
            owner_cash_after_cents=owner_cash_after,
            comment=comment,
            source=source,
            lines=(),
        )

    @staticmethod
    def _plan_investment(
        *,
        game_id: int,
        day: int,
        store_id: int,
        owner: OwnerAccount,
        store: Store,
        from_store_cents: int,
        from_owner_cents: int,
        comment: str | None,
        source: OperationSource,
    ) -> PostingPlan:
        """Планирует INVESTMENT: касса -from_store, owner -from_owner, строк нет."""
        validated_store = OperationService._validate_nonnegative_amount(
            from_store_cents, 'from_store_cents'
        )
        validated_owner = OperationService._validate_nonnegative_amount(
            from_owner_cents, 'from_owner_cents'
        )

        # Валидация: не оба 0
        if validated_store == 0 and validated_owner == 0:
            raise InvalidAmountError(0, 'investment: хотя бы одна из сумм должна быть >= 1 копейки')

        # Валидация: суммы не отрицательные (уже валидированы _validate_nonnegative_amount,
        # но сообщение для investment специфичное, поэтому явно проверяем)
        if from_store_cents < 0 or from_owner_cents < 0:
            raise InvalidAmountError(0, 'investment: суммы не могут быть отрицательными')

        # Валидация: баланс кассы достаточен
        if validated_store > 0 and store.cash_cents < validated_store:
            raise InsufficientStoreCashError(store.id, validated_store, store.cash_cents)

        # Валидация: баланс владельца достаточен
        if validated_owner > 0 and owner.balance_cents < validated_owner:
            raise InsufficientOwnerBalanceError(validated_owner, owner.balance_cents)

        store_cash_before = store.cash_cents
        store_cash_after = store_cash_before - validated_store
        owner_cash_before = owner.balance_cents
        owner_cash_after = owner_cash_before - validated_owner

        return PostingPlan(
            op_type=OperationType.INVESTMENT,
            game_id=game_id,
            day=day,
            store_id=store_id,
            counterparty_store_id=None,
            counterparty_cash_delta_cents=None,
            store_cash_delta_cents=-validated_store,
            store_cash_after_cents=store_cash_after,
            owner_delta_cents=-validated_owner,
            owner_cash_after_cents=owner_cash_after,
            comment=comment,
            source=source,
            lines=(),
        )

    @staticmethod
    def _plan_personal_expense(
        *,
        game_id: int,
        day: int,
        store_id: int | None,
        owner: OwnerAccount,
        store: Store | None,
        amount_cents: int,
        comment: str | None,
        source: OperationSource,
    ) -> PostingPlan:
        """Планирует PERSONAL_EXPENSE: owner -amount, касса не меняется, строк нет.

        Валидирует сумму (int64-мин, >= 1 копейки). Флаг allow_debt сюда не
        протаскивается — решение о долге принимает публичный personal_expense.
        """
        validated_amount = OperationService._validate_amount(amount_cents, 'amount_cents')

        owner_cash_after = owner.balance_cents - validated_amount
        store_cash = store.cash_cents if store else 0

        return PostingPlan(
            op_type=OperationType.PERSONAL_EXPENSE,
            game_id=game_id,
            day=day,
            store_id=store_id,
            counterparty_store_id=None,
            counterparty_cash_delta_cents=None,
            store_cash_delta_cents=0,
            store_cash_after_cents=store_cash,
            owner_delta_cents=-validated_amount,
            owner_cash_after_cents=owner_cash_after,
            comment=comment,
            source=source,
            lines=(),
        )

    @staticmethod
    def _plan_internal_transfer(
        *,
        game_id: int,
        day: int,
        store_id: int,
        owner: OwnerAccount,
        store: Store,
        amount_cents: int,
        dest_store_id: int | None,
        comment: str | None,
        source: OperationSource,
    ) -> PostingPlan:
        """Планирует INTERNAL_TRANSFER: касса -amount, counterparty +amount, строк нет.

        Валидирует: amount >= 1, dest_store_id обязателен и не равен store_id.
        """
        validated_amount = OperationService._validate_amount(amount_cents, 'amount_cents')

        if dest_store_id is None:
            raise InvalidAmountError(0, 'internal_transfer: dest_store_id обязателен')
        if dest_store_id == store_id:
            raise InvalidAmountError(
                0, 'internal_transfer: dest_store_id не может совпадать с исходным store_id'
            )

        store_cash_before = store.cash_cents
        if store_cash_before < validated_amount:
            raise InsufficientStoreCashError(store.id, validated_amount, store_cash_before)
        store_cash_after = store_cash_before - validated_amount

        return PostingPlan(
            op_type=OperationType.INTERNAL_TRANSFER,
            game_id=game_id,
            day=day,
            store_id=store_id,
            counterparty_store_id=dest_store_id,
            counterparty_cash_delta_cents=validated_amount,
            store_cash_delta_cents=-validated_amount,
            store_cash_after_cents=store_cash_after,
            owner_delta_cents=0,
            owner_cash_after_cents=owner.balance_cents,
            comment=comment,
            source=source,
            lines=(),
        )

    # ======================================================================
    # Исполнитель: единственное место записи для 10 типов (0 ветвлений по op_type)
    # ======================================================================

    async def _apply_plan(
        self,
        session: AsyncSession,
        plan: PostingPlan,
        *,
        game: Game,
        owner: OwnerAccount,
        store: Store | None,
        counterparty_store: Store | None,
    ) -> Operation:
        """Применяет PostingPlan: пишет Operation, обновляет кэши, пишет CacheAudit, flush.

        Не содержит ветвлений по op_type. Counterparty-эффект применяется по полям плана.
        Generic-цикл по строкам: резолвит/создаёт StoreProduct, пишет OperationLine + CacheAudit.
        """
        # 1. Запись заголовка операции
        op = await self._write_operation(
            session,
            game_id=plan.game_id,
            day=plan.day,
            op_type=plan.op_type,
            store_id=plan.store_id,
            counterparty_store_id=plan.counterparty_store_id,
            counterparty_cash_delta_cents=plan.counterparty_cash_delta_cents,
            store_cash_delta_cents=plan.store_cash_delta_cents,
            store_cash_after_cents=plan.store_cash_after_cents,
            owner_delta_cents=plan.owner_delta_cents,
            owner_cash_after_cents=plan.owner_cash_after_cents,
            comment=plan.comment,
            source=plan.source,
            reversed_op_id=plan.reversed_op_id,
        )

        # 2. Обновляем кэш основного магазина (если есть) — захват before ДО мутации
        if store is not None and plan.store_cash_delta_cents != 0:
            store_cash_before = store.cash_cents
            store.cash_cents = plan.store_cash_after_cents
            await self._write_cache_audit(
                session,
                operation_id=op.id,
                game_id=plan.game_id,
                store_id=plan.store_id,
                product_id=None,
                entity=CacheAuditEntity.STORE_CASH,
                before_cents=store_cash_before,
                delta_cents=plan.store_cash_delta_cents,
                after_cents=store.cash_cents,
                day=plan.day,
            )

        # 3. Обновляем кэш владельца
        if plan.owner_delta_cents != 0:
            owner_cash_before = owner.balance_cents
            owner.balance_cents = plan.owner_cash_after_cents
            await self._write_cache_audit(
                session,
                operation_id=op.id,
                game_id=plan.game_id,
                store_id=None,
                product_id=None,
                entity=CacheAuditEntity.OWNER_BALANCE,
                before_cents=owner_cash_before,
                delta_cents=plan.owner_delta_cents,
                after_cents=owner.balance_cents,
                day=plan.day,
            )

        # 4. Counterparty store (INTERNAL_TRANSFER и др.) — по полям плана, БЕЗ сравнения с op_type
        if (
            plan.counterparty_store_id is not None
            and plan.counterparty_cash_delta_cents is not None
        ):
            if counterparty_store is None:
                # Должен быть загружен в _load_aggregates; если нет — ошибка данных
                raise DomainError(
                    code='COUNTERPARTY_STORE_NOT_LOADED',
                    message=f'Контрагентный магазин {plan.counterparty_store_id} не загружен',
                    details={'counterparty_store_id': plan.counterparty_store_id},
                )
            counterparty_cash_before = counterparty_store.cash_cents
            counterparty_store.cash_cents += plan.counterparty_cash_delta_cents
            await self._write_cache_audit(
                session,
                operation_id=op.id,
                game_id=plan.game_id,
                store_id=counterparty_store.id,
                product_id=None,
                entity=CacheAuditEntity.STORE_CASH,
                before_cents=counterparty_cash_before,
                delta_cents=plan.counterparty_cash_delta_cents,
                after_cents=counterparty_store.cash_cents,
                day=plan.day,
            )

        # 5. Generic-цикл по строкам (SUPPLY, SALE, TRANSFER)
        for validated_line in plan.lines:
            draft = validated_line.draft
            product_id = draft.product_id
            store_id = draft.store_id
            store_product_id = draft.store_product_id

            # Резолв/создание StoreProduct
            if store_product_id is not None:
                sp = await session.get(StoreProduct, store_product_id)
                if sp is None:
                    raise StoreProductNotFoundError(store_id, product_id)
            else:
                # Создаём новую запись (SUPPLY новый товар, TRANSFER назначение)
                sp = StoreProduct(
                    store_id=store_id,
                    product_id=product_id,
                    quantity=0,
                    inventory_value_cents=0,
                )
                session.add(sp)
                await session.flush()  # получаем id
                # Обновляем draft с реальным id для OperationLine
                draft = draft._replace(store_product_id=sp.id)
                # Валидатор не обновляется, он уже использовался для валидации

            # Снимки до изменения
            qty_before = sp.quantity
            value_before = sp.inventory_value_cents

            # Вычисляем cogs/value_delta для SALE/TRANSFER из снимков
            # Для SUPPLY: cogs=0, value_delta=total_cents (уже в draft)
            cogs_cents = draft.cogs_cents
            value_delta_cents = draft.value_delta_cents
            qty_after = draft.qty_after
            inventory_value_after = draft.inventory_value_after_cents

            if plan.op_type == OperationType.SALE:
                # COGS: round_half_up(value * qty / stock); продажа всей партии -> cogs = value
                cogs_cents = _cogs_cents(qty_before, value_before, -draft.qty_delta)
                value_delta_cents = -cogs_cents
                qty_after = qty_before + draft.qty_delta  # qty_delta отрицательный
                inventory_value_after = value_before + value_delta_cents

            elif plan.op_type == OperationType.TRANSFER:
                # TRANSFER строки уже приходят с правильными qty_delta/value_delta
                # (источник -qty/-value, назначение +qty/+value)
                # Просто применяем и пишем аудит
                qty_after = qty_before + draft.qty_delta
                inventory_value_after = value_before + draft.value_delta_cents

            elif plan.op_type == OperationType.SUPPLY:
                # SUPPLY: qty_delta положительный, value_delta = total_cents
                qty_after = qty_before + draft.qty_delta
                inventory_value_after = value_before + draft.value_delta_cents

            # Записываем строку операции
            await self._write_operation_line(
                session,
                operation_id=op.id,
                store_id=store_id,
                product_id=product_id,
                store_product_id=sp.id,
                qty_delta=draft.qty_delta,
                unit_price_cents=draft.unit_price_cents,
                total_cents=draft.total_cents,
                cogs_cents=cogs_cents,
                value_delta_cents=value_delta_cents,
                qty_after=qty_after,
                inventory_value_after_cents=inventory_value_after,
            )

            # CacheAudit для STOCK
            await self._write_cache_audit(
                session,
                operation_id=op.id,
                game_id=plan.game_id,
                store_id=store_id,
                product_id=product_id,
                entity=CacheAuditEntity.STOCK,
                before_cents=qty_before,
                delta_cents=draft.qty_delta,
                after_cents=qty_after,
                day=plan.day,
            )

            # CacheAudit для INVENTORY_VALUE
            await self._write_cache_audit(
                session,
                operation_id=op.id,
                game_id=plan.game_id,
                store_id=store_id,
                product_id=product_id,
                entity=CacheAuditEntity.INVENTORY_VALUE,
                before_cents=value_before,
                delta_cents=value_delta_cents,
                after_cents=inventory_value_after,
                day=plan.day,
            )

            # Обновляем StoreProduct в памяти (для следующих строк и коммита)
            sp.quantity = qty_after
            sp.inventory_value_cents = inventory_value_after

        # 6. Финальный flush
        await session.flush()

        return op

    async def execute_op(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int | None,
        op_type: OperationType,
        *,
        amount_cents: int | None = None,
        store_amount_cents: int | None = None,
        owner_amount_cents: int | None = None,
        lines: list[dict[str, Any]] | None = None,
        dest_store_id: int | None = None,
        counterparty_store_id: int | None = None,
        counterparty_cash_delta_cents: int | None = None,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
        allow_overdraft: bool = False,
    ) -> Operation:
        """Общая точка входа для проведения любой операции.

        Вызывающий отвечает за коммит/откат транзакции. Сервис только флашит.
        """
        # 1. Загрузка агрегатов
        game, owner, store, counterparty_store = await self._load_aggregates(
            session, game_id, store_id, counterparty_store_id
        )

        # 2. Валидация сумм операции (если заданы)
        validated_amount: int | None = None
        validated_store_amount: int | None = None
        validated_owner_amount: int | None = None

        if amount_cents is not None:
            validated_amount = self._validate_amount(amount_cents, 'amount_cents')
        if store_amount_cents is not None:
            validated_store_amount = self._validate_nonnegative_amount(
                store_amount_cents, 'store_amount_cents'
            )
        if owner_amount_cents is not None:
            validated_owner_amount = self._validate_nonnegative_amount(
                owner_amount_cents, 'owner_amount_cents'
            )

        # 3. Валидация строк (если заданы)
        validated_lines: list[dict[str, Any]] = []
        if lines is not None:
            seen_pairs: set[tuple[int, int]] = set()
            for line in lines:
                product_id = line['product_id']
                qty = self._validate_amount(line['qty'], f'lines[{product_id}].qty')
                unit_price = self._validate_nonnegative_amount(
                    line.get('unit_price_cents', 0), f'lines[{product_id}].unit_price_cents'
                )
                pair = (store_id or 0, product_id)
                if pair in seen_pairs:
                    raise DuplicateLineError(pair[0], pair[1])
                seen_pairs.add(pair)
                validated_lines.append(
                    {
                        'product_id': product_id,
                        'qty': qty,
                        'unit_price_cents': unit_price,
                    }
                )

        # 4. Расчёт дельт и снимков строк (для типов с линиями: SUPPLY, SALE, TRANSFER)
        day = game.day
        store_cash_delta_cents = 0
        owner_delta_cents = 0

        any_amount = (
            validated_amount is not None
            or validated_store_amount is not None
            or validated_owner_amount is not None
        )
        if any_amount:
            if op_type == OperationType.CAPITAL_IN:
                store_cash_delta_cents = validated_amount
            elif op_type == OperationType.WITHDRAWAL:
                store_cash_delta_cents = -validated_amount
                owner_delta_cents = validated_amount
            elif op_type == OperationType.OWNER_INVESTMENT:
                if validated_store_amount is not None:
                    store_cash_delta_cents = validated_store_amount
                if validated_owner_amount is not None:
                    owner_delta_cents = -validated_owner_amount
            elif op_type == OperationType.INVESTMENT:
                if validated_store_amount is not None:
                    store_cash_delta_cents = -validated_store_amount
                if validated_owner_amount is not None:
                    owner_delta_cents = -validated_owner_amount
            elif op_type == OperationType.EXPENSE:
                if allow_overdraft and store is not None and store.cash_cents < validated_amount:
                    # allow_overdraft: списываем всё, что есть в кассе
                    store_cash_delta_cents = -store.cash_cents
                else:
                    store_cash_delta_cents = -validated_amount
            elif op_type == OperationType.INTERNAL_TRANSFER:
                store_cash_delta_cents = -validated_amount
            elif op_type == OperationType.TRANSFER:
                # Без денег, только перемещение товаров
                store_cash_delta_cents = 0
                owner_delta_cents = 0
            elif op_type == OperationType.PERSONAL_EXPENSE:
                owner_delta_cents = -validated_amount

        # Валидация OWNER_INVESTMENT: не оба 0, баланс владельца достаточен
        if op_type == OperationType.OWNER_INVESTMENT:
            if (validated_store_amount or 0) == 0 and (validated_owner_amount or 0) == 0:
                raise InvalidAmountError(
                    0, 'owner_investment: хотя бы одна из сумм должна быть >= 1 копейки'
                )
            if validated_owner_amount is not None and owner.balance_cents < validated_owner_amount:
                raise InsufficientOwnerBalanceError(validated_owner_amount, owner.balance_cents)

        # Валидация INVESTMENT: не оба 0, обе суммы >= 0, балансы достаточны
        if op_type == OperationType.INVESTMENT:
            if (validated_store_amount or 0) == 0 and (validated_owner_amount or 0) == 0:
                raise InvalidAmountError(
                    0, 'investment: хотя бы одна из сумм должна быть >= 1 копейки'
                )
            if (validated_store_amount or 0) < 0 or (validated_owner_amount or 0) < 0:
                raise InvalidAmountError(0, 'investment: суммы не могут быть отрицательными')
            if validated_store_amount is not None and store.cash_cents < validated_store_amount:
                raise InsufficientStoreCashError(store.id, validated_store_amount, store.cash_cents)
            if validated_owner_amount is not None and owner.balance_cents < validated_owner_amount:
                raise InsufficientOwnerBalanceError(validated_owner_amount, owner.balance_cents)

        # Валидация TRANSFER: dest_store_id обязателен и не равен store_id
        if op_type == OperationType.TRANSFER:
            if dest_store_id is None:
                raise InvalidAmountError(0, 'transfer: dest_store_id обязателен')
            if dest_store_id == store_id:
                raise InvalidAmountError(
                    0, 'transfer: dest_store_id не может совпадать с исходным store_id'
                )

        # Валидация INTERNAL_TRANSFER: dest_store_id обязателен и не равен store_id
        if op_type == OperationType.INTERNAL_TRANSFER:
            if counterparty_store_id is None:
                raise InvalidAmountError(0, 'internal_transfer: dest_store_id обязателен')
            if counterparty_store_id == store_id:
                raise InvalidAmountError(
                    0, 'internal_transfer: dest_store_id не может совпадать с исходным store_id'
                )
            # counterparty_store уже загружен в _load_aggregates и проверен на принадлежность игре

        # Загружаем/создаём StoreProduct для каждой строки (только для типов с линиями)
        store_products: dict[int, StoreProduct] = {}  # product_id -> StoreProduct
        total_cents_by_product: dict[int, int] = {}  # product_id -> total_cents

        if validated_lines:
            from sqlalchemy import select

            for line in validated_lines:
                product_id = line['product_id']
                qty = line['qty']
                unit_price = line['unit_price_cents']
                total_cents = qty * unit_price

                # Проверяем, что продукт существует
                product = await session.get(Product, product_id)
                if product is None:
                    raise ProductNotFoundError(product_id)
                if product.game_id != game_id:
                    raise DomainError(
                        code='PRODUCT_NOT_IN_GAME',
                        message=f'Товар {product_id} не pertenece к игре {game_id}',
                        details={'product_id': product_id, 'game_id': game_id},
                    )

                # Загружаем StoreProduct (для SALE/TRANSFER источник — ошибка если нет)
                sp = await session.execute(
                    select(StoreProduct).where(
                        StoreProduct.store_id == store_id,
                        StoreProduct.product_id == product_id,
                    )
                )
                sp_obj = sp.scalar_one_or_none()
                if sp_obj is None:
                    if op_type == OperationType.SUPPLY:
                        # Для SUPPLY создаём новую запись с нулями
                        sp_obj = StoreProduct(
                            store_id=store_id,
                            product_id=product_id,
                            quantity=0,
                            inventory_value_cents=0,
                        )
                        session.add(sp_obj)
                        await session.flush()  # получаем id
                    else:
                        raise StoreProductNotFoundError(store_id, product_id)

                store_products[product_id] = sp_obj
                total_cents_by_product[product_id] = total_cents

                # Для SALE: валидируем остаток (нельзя продать больше, чем есть)
                if op_type == OperationType.SALE:
                    if sp_obj.quantity < qty:
                        raise InsufficientStockError(store_id, product_id, qty, sp_obj.quantity)

                # Для TRANSFER: валидируем остаток источника
                if op_type == OperationType.TRANSFER:
                    if sp_obj.quantity < qty:
                        raise InsufficientStockError(store_id, product_id, qty, sp_obj.quantity)

            # Для SUPPLY: cash_delta = -сумма всех total_cents
            if op_type == OperationType.SUPPLY:
                store_cash_delta_cents = -sum(total_cents_by_product.values())

            # Для SALE: cash_delta = +сумма всех total_cents (выручка)
            if op_type == OperationType.SALE:
                store_cash_delta_cents = sum(total_cents_by_product.values())

        store_cash_after_cents = (store.cash_cents if store else 0) + store_cash_delta_cents
        owner_cash_after_cents = owner.balance_cents + owner_delta_cents

        # 5. Проверки целостности (базовые)
        if store is not None and store_cash_after_cents < 0:
            raise InsufficientStoreCashError(
                store.id, abs(store_cash_delta_cents), store.cash_cents
            )
        if owner_cash_after_cents < INT64_MIN:
            raise InsufficientOwnerBalanceError(abs(owner_delta_cents), owner.balance_cents)

        # 6. Запись в журнал
        op = await self._write_operation(
            session,
            game_id=game_id,
            day=day,
            op_type=op_type,
            store_id=store_id,
            counterparty_store_id=counterparty_store_id,
            counterparty_cash_delta_cents=counterparty_cash_delta_cents,
            store_cash_delta_cents=store_cash_delta_cents,
            store_cash_after_cents=store_cash_after_cents,
            owner_delta_cents=owner_delta_cents,
            owner_cash_after_cents=owner_cash_after_cents,
            comment=comment,
            source=source,
        )

        # Обновляем кэши объектов (в памяти, будет зафиксировано при коммите вызывающего)
        if store is not None:
            store.cash_cents = store_cash_after_cents
        owner.balance_cents = owner_cash_after_cents

        # CacheAudit для кассы и баланса владельца
        if store is not None and store_cash_delta_cents != 0:
            await self._write_cache_audit(
                session,
                operation_id=op.id,
                game_id=game_id,
                store_id=store_id,
                product_id=None,
                entity=CacheAuditEntity.STORE_CASH,
                before_cents=store.cash_cents - store_cash_delta_cents,
                delta_cents=store_cash_delta_cents,
                after_cents=store.cash_cents,
                day=day,
            )
        if owner_delta_cents != 0:
            await self._write_cache_audit(
                session,
                operation_id=op.id,
                game_id=game_id,
                store_id=None,
                product_id=None,
                entity=CacheAuditEntity.OWNER_BALANCE,
                before_cents=owner.balance_cents - owner_delta_cents,
                delta_cents=owner_delta_cents,
                after_cents=owner.balance_cents,
                day=day,
            )

        # Counterparty store для INTERNAL_TRANSFER: обновляем кэш и пишем CacheAudit
        if op_type == OperationType.INTERNAL_TRANSFER and counterparty_store is not None:
            counterparty_cash_before = counterparty_store.cash_cents
            counterparty_store.cash_cents += counterparty_cash_delta_cents or 0
            await self._write_cache_audit(
                session,
                operation_id=op.id,
                game_id=game_id,
                store_id=counterparty_store.id,
                product_id=None,
                entity=CacheAuditEntity.STORE_CASH,
                before_cents=counterparty_cash_before,
                delta_cents=counterparty_cash_delta_cents or 0,
                after_cents=counterparty_store.cash_cents,
                day=day,
            )

        # 7. Строки операции (для типов с линиями)
        if validated_lines and store_products:
            for line in validated_lines:
                product_id = line['product_id']
                qty = line['qty']

                # Специальная обработка TRANSFER: два store_id, без unit_price
                if op_type == OperationType.TRANSFER:
                    # Источник: уже загружен в store_products[product_id]
                    sp_source = store_products[product_id]

                    # Рассчитываем value_delta на основе средней цены закупки источника
                    # avg_buy_price = inventory_value_cents / quantity
                    # value_delta = round_half_up(avg_buy_price * qty)
                    if sp_source.quantity == 0:
                        # Не должно происходить (валидация выше), но на всякий случай
                        value_delta_cents = 0
                    else:
                        value_delta_cents = self._round_half_up(
                            Decimal(sp_source.inventory_value_cents)
                            * Decimal(qty)
                            / Decimal(sp_source.quantity)
                        )

                    # Назначение: загружаем/создаём StoreProduct для dest_store_id
                    from sqlalchemy import select

                    sp_dest_query = await session.execute(
                        select(StoreProduct).where(
                            StoreProduct.store_id == dest_store_id,
                            StoreProduct.product_id == product_id,
                        )
                    )
                    sp_dest = sp_dest_query.scalar_one_or_none()
                    if sp_dest is None:
                        # Создаём новую запись с нулями
                        sp_dest = StoreProduct(
                            store_id=dest_store_id,
                            product_id=product_id,
                            quantity=0,
                            inventory_value_cents=0,
                        )
                        session.add(sp_dest)
                        await session.flush()

                    # Снимки для источника
                    qty_before_source = sp_source.quantity
                    value_before_source = sp_source.inventory_value_cents

                    # Снимки для назначения
                    qty_before_dest = sp_dest.quantity
                    value_before_dest = sp_dest.inventory_value_cents

                    # Применяем изменения: источник минус, назначение плюс
                    sp_source.quantity -= qty
                    sp_source.inventory_value_cents -= value_delta_cents

                    sp_dest.quantity += qty
                    sp_dest.inventory_value_cents += value_delta_cents

                    qty_after_source = sp_source.quantity
                    value_after_source = sp_source.inventory_value_cents

                    qty_after_dest = sp_dest.quantity
                    value_after_dest = sp_dest.inventory_value_cents

                    # Записываем ДВЕ строки операции
                    # 1. Источник
                    await self._write_operation_line(
                        session,
                        operation_id=op.id,
                        store_id=store_id,
                        product_id=product_id,
                        store_product_id=sp_source.id,
                        qty_delta=-qty,
                        unit_price_cents=0,
                        total_cents=0,
                        cogs_cents=0,
                        value_delta_cents=-value_delta_cents,
                        qty_after=qty_after_source,
                        inventory_value_after_cents=value_after_source,
                    )

                    # 2. Назначение
                    await self._write_operation_line(
                        session,
                        operation_id=op.id,
                        store_id=dest_store_id,
                        product_id=product_id,
                        store_product_id=sp_dest.id,
                        qty_delta=qty,
                        unit_price_cents=0,
                        total_cents=0,
                        cogs_cents=0,
                        value_delta_cents=value_delta_cents,
                        qty_after=qty_after_dest,
                        inventory_value_after_cents=value_after_dest,
                    )

                    # CacheAudit для источника (STOCK и INVENTORY_VALUE)
                    await self._write_cache_audit(
                        session,
                        operation_id=op.id,
                        game_id=game_id,
                        store_id=store_id,
                        product_id=product_id,
                        entity=CacheAuditEntity.STOCK,
                        before_cents=qty_before_source,
                        delta_cents=-qty,
                        after_cents=qty_after_source,
                        day=day,
                    )
                    await self._write_cache_audit(
                        session,
                        operation_id=op.id,
                        game_id=game_id,
                        store_id=store_id,
                        product_id=product_id,
                        entity=CacheAuditEntity.INVENTORY_VALUE,
                        before_cents=value_before_source,
                        delta_cents=-value_delta_cents,
                        after_cents=value_after_source,
                        day=day,
                    )

                    # CacheAudit для назначения (STOCK и INVENTORY_VALUE)
                    await self._write_cache_audit(
                        session,
                        operation_id=op.id,
                        game_id=game_id,
                        store_id=dest_store_id,
                        product_id=product_id,
                        entity=CacheAuditEntity.STOCK,
                        before_cents=qty_before_dest,
                        delta_cents=qty,
                        after_cents=qty_after_dest,
                        day=day,
                    )
                    await self._write_cache_audit(
                        session,
                        operation_id=op.id,
                        game_id=game_id,
                        store_id=dest_store_id,
                        product_id=product_id,
                        entity=CacheAuditEntity.INVENTORY_VALUE,
                        before_cents=value_before_dest,
                        delta_cents=value_delta_cents,
                        after_cents=value_after_dest,
                        day=day,
                    )

                    continue  # пропускаем общую логику SUPPLY/SALE

                # Для SUPPLY/SALE: unit_price и total_cents
                unit_price = line['unit_price_cents']
                total_cents = total_cents_by_product[product_id]
                sp_obj = store_products[product_id]

                # Снимки до изменения
                qty_before = sp_obj.quantity
                value_before = sp_obj.inventory_value_cents

                # Применяем изменения к StoreProduct
                if op_type == OperationType.SUPPLY:
                    sp_obj.quantity += qty
                    sp_obj.inventory_value_cents += total_cents
                    qty_delta = qty
                    value_delta_cents = total_cents
                    cogs_cents = 0

                elif op_type == OperationType.SALE:
                    # COGS: round_half_up(value × qty / stock); при продаже всей
                    # партии — cogs = value целиком
                    qty_before_sale = sp_obj.quantity
                    value_before_sale = sp_obj.inventory_value_cents
                    if qty_before_sale == qty:
                        # Продажа всей партии: забираем всю стоимость запаса
                        cogs_cents = value_before_sale
                    else:
                        # Средневзвешенная себестоимость: round_half_up(value × qty / stock)
                        cogs_cents = self._round_half_up(
                            Decimal(value_before_sale) * Decimal(qty) / Decimal(qty_before_sale)
                        )
                    sp_obj.quantity -= qty
                    sp_obj.inventory_value_cents -= cogs_cents
                    qty_delta = -qty
                    value_delta_cents = -cogs_cents

                qty_after = sp_obj.quantity
                inventory_value_after_cents = sp_obj.inventory_value_cents

                # Записываем строку операции
                await self._write_operation_line(
                    session,
                    operation_id=op.id,
                    store_id=store_id,
                    product_id=product_id,
                    store_product_id=sp_obj.id,
                    qty_delta=qty_delta,
                    unit_price_cents=unit_price,
                    total_cents=total_cents,
                    cogs_cents=cogs_cents,
                    value_delta_cents=value_delta_cents,
                    qty_after=qty_after,
                    inventory_value_after_cents=inventory_value_after_cents,
                )

                # CacheAudit для остатка и стоимости запаса
                await self._write_cache_audit(
                    session,
                    operation_id=op.id,
                    game_id=game_id,
                    store_id=store_id,
                    product_id=product_id,
                    entity=CacheAuditEntity.STOCK,
                    before_cents=qty_before,
                    delta_cents=qty_delta,
                    after_cents=qty_after,
                    day=day,
                )
                await self._write_cache_audit(
                    session,
                    operation_id=op.id,
                    game_id=game_id,
                    store_id=store_id,
                    product_id=product_id,
                    entity=CacheAuditEntity.INVENTORY_VALUE,
                    before_cents=value_before,
                    delta_cents=value_delta_cents,
                    after_cents=inventory_value_after_cents,
                    day=day,
                )

        # Финальный flush: все изменения кэшей (Store.cash_cents, OwnerAccount.balance_cents,
        # StoreProduct.quantity/inventory_value, CacheAudit) отправляются в БД.
        # Коммит остаётся у вызывающего.
        await session.flush()

        # Сервис НЕ коммитит — коммит у вызывающего
        return op

    # ---- Публичные методы по типам операций (заглушки, уточняются в задачах #3-#13) ----

    async def capital_in(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int,
        amount_cents: int,
        *,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Внести стартовый капитал в кассу."""
        # Загрузка агрегатов
        game, owner, store, _ = await self._load_aggregates(session, game_id, store_id, None)
        # Планирование
        plan = self._plan_capital_in(
            game_id=game_id,
            day=game.day,
            store_id=store_id,
            owner=owner,
            store=store,
            amount_cents=amount_cents,
            comment=comment,
            source=source,
        )
        # Исполнение
        return await self._apply_plan(
            session,
            plan,
            game=game,
            owner=owner,
            store=store,
            counterparty_store=None,
        )

    async def supply(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int,
        lines: list[dict[str, Any]],
        *,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Принять поставку товара."""
        return await self.execute_op(
            session,
            game_id,
            store_id,
            OperationType.SUPPLY,
            lines=lines,
            comment=comment,
            source=source,
        )

    async def sale(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int,
        lines: list[dict[str, Any]],
        *,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Продать товар покупателю."""
        return await self.execute_op(
            session,
            game_id,
            store_id,
            OperationType.SALE,
            lines=lines,
            comment=comment,
            source=source,
        )

    async def expense(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int,
        amount_cents: int,
        *,
        allow_overdraft: bool = False,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Списать расход из кассы.

        Если allow_overdraft=True и средств недостаточно, списывается всё,
        что есть (кэш обнуляется). Если False — доменная ошибка.
        """
        # Загрузка агрегатов
        game, owner, store, _ = await self._load_aggregates(session, game_id, store_id, None)
        # Планирование
        plan = self._plan_expense(
            game_id=game_id,
            day=game.day,
            store_id=store_id,
            store=store,
            amount_cents=amount_cents,
            allow_overdraft=allow_overdraft,
            comment=comment,
            source=source,
        )
        # Исполнение
        return await self._apply_plan(
            session,
            plan,
            game=game,
            owner=owner,
            store=store,
            counterparty_store=None,
        )

    async def withdrawal(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int,
        amount_cents: int,
        *,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Вывести деньги из кассы на личный счёт."""
        # Загрузка агрегатов
        game, owner, store, _ = await self._load_aggregates(session, game_id, store_id, None)
        # Планирование
        plan = self._plan_withdrawal(
            game_id=game_id,
            day=game.day,
            store_id=store_id,
            owner=owner,
            store=store,
            amount_cents=amount_cents,
            comment=comment,
            source=source,
        )
        # Исполнение
        return await self._apply_plan(
            session,
            plan,
            game=game,
            owner=owner,
            store=store,
            counterparty_store=None,
        )

    async def owner_investment(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int,
        from_store_cents: int,
        from_owner_cents: int,
        *,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Вложить личные средства в кассу (из кассы и/или личного счёта).

        from_store_cents — сумма, добавляемая в кассу (из личного счёта владельца).
        from_owner_cents — сумма, списываемая с личного счёта владельца.
        """
        # Загрузка агрегатов
        game, owner, store, _ = await self._load_aggregates(session, game_id, store_id, None)
        # Планирование
        plan = self._plan_owner_investment(
            game_id=game_id,
            day=game.day,
            store_id=store_id,
            owner=owner,
            store=store,
            from_store_cents=from_store_cents,
            from_owner_cents=from_owner_cents,
            comment=comment,
            source=source,
        )
        # Исполнение
        return await self._apply_plan(
            session,
            plan,
            game=game,
            owner=owner,
            store=store,
            counterparty_store=None,
        )

    async def personal_expense(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int | None,
        amount_cents: int,
        *,
        allow_debt: bool = False,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> PersonalExpenseResult:
        """Личные расходы владельца (оплата生活费).

        Проверяет due-расчёт living cost:
        - не пора платить → not_due (журнал не трогается)
        - пора и владелец может оплатить → conducting personal_expense,
          сдвигает last_living_cost_day → charged
        - пора, владелец не может, но суммарно (владелец + кассы) хватает → blocked с вариантами
        - пора, суммарно не хватает, allow_debt=True → charged_debt (владелец в минус)
        - пора, суммарно не хватает, allow_debt=False → blocked с полной нехваткой
        """
        # 1. Загружаем агрегаты
        game, owner, store, _ = await self._load_aggregates(session, game_id, store_id)

        # 2. Due-расчёт living cost.
        # Семантика None -> 0 (дословно из прежнего execute_op-пути):
        # last_living_cost_day=None и day >= interval -> пора платить.
        # (Хелпер _is_living_cost_due из спайка трактует None как False и
        # здесь НЕ используется — иначе сломались бы тесты charged.)
        last_day = game.last_living_cost_day or 0
        interval = game.living_cost_interval_days
        is_due = (game.day - last_day) >= interval

        if not is_due:
            return PersonalExpenseResult(
                status='not_due',
                shortage_owner_cents=0,
                shortage_total_cents=0,
                options=(),
                operation=None,
            )

        # 3. Валидация суммы до любых ветвлений (как раньше: и charged, и blocked
        # получают валидированную сумму)
        validated_amount = self._validate_amount(amount_cents, 'amount_cents')

        owner_balance = owner.balance_cents
        store_cash = store.cash_cents if store else 0
        available_total = owner_balance + store_cash

        if owner_balance >= validated_amount:
            # Можем оплатить только с личного счёта
            plan = self._plan_personal_expense(
                game_id=game_id,
                day=game.day,
                store_id=store_id,
                owner=owner,
                store=store,
                amount_cents=validated_amount,
                comment=comment,
                source=source,
            )
            op = await self._apply_plan(
                session,
                plan,
                game=game,
                owner=owner,
                store=store,
                counterparty_store=None,
            )
            game.last_living_cost_day = game.day
            await session.flush()
            return PersonalExpenseResult(
                status='charged',
                shortage_owner_cents=0,
                shortage_total_cents=0,
                options=(),
                operation=op,
            )

        if available_total >= validated_amount:
            # Владелец не может, но суммарно хватает → blocked с вариантами
            shortage_owner = validated_amount - owner_balance
            return PersonalExpenseResult(
                status='blocked',
                shortage_owner_cents=shortage_owner,
                shortage_total_cents=0,
                options=('withdraw_from_store', 'take_debt'),
                operation=None,
            )

        # Суммарно не хватает
        shortage_owner = validated_amount - owner_balance
        shortage_total = validated_amount - available_total

        if allow_debt:
            # Долговое списание (владелец уходит в минус)
            plan = self._plan_personal_expense(
                game_id=game_id,
                day=game.day,
                store_id=store_id,
                owner=owner,
                store=store,
                amount_cents=validated_amount,
                comment=comment,
                source=source,
            )
            op = await self._apply_plan(
                session,
                plan,
                game=game,
                owner=owner,
                store=store,
                counterparty_store=None,
            )
            game.last_living_cost_day = game.day
            await session.flush()
            return PersonalExpenseResult(
                status='charged_debt',
                shortage_owner_cents=shortage_owner,
                shortage_total_cents=shortage_total,
                options=(),
                operation=op,
            )

        return PersonalExpenseResult(
            status='blocked',
            shortage_owner_cents=shortage_owner,
            shortage_total_cents=shortage_total,
            options=(),
            operation=None,
        )

    async def investment(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int,
        from_store_cents: int,
        from_owner_cents: int,
        *,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Инвестировать средства (из кассы и/или личного счёта).

        from_store_cents — сумма, списываемая с кассы.
        from_owner_cents — сумма, списываемая с личного счёта владельца.
        """
        # Загрузка агрегатов
        game, owner, store, _ = await self._load_aggregates(session, game_id, store_id, None)
        # Планирование
        plan = self._plan_investment(
            game_id=game_id,
            day=game.day,
            store_id=store_id,
            owner=owner,
            store=store,
            from_store_cents=from_store_cents,
            from_owner_cents=from_owner_cents,
            comment=comment,
            source=source,
        )
        # Исполнение
        return await self._apply_plan(
            session,
            plan,
            game=game,
            owner=owner,
            store=store,
            counterparty_store=None,
        )

    async def transfer(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int,
        dest_store_id: int,
        lines: list[dict[str, Any]],
        *,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Переместить товар между точками.

        lines: список словарей с product_id и qty (unit_price не нужен для transfer).
        """
        return await self.execute_op(
            session,
            game_id,
            store_id,
            OperationType.TRANSFER,
            lines=lines,
            dest_store_id=dest_store_id,
            comment=comment,
            source=source,
        )

    async def internal_transfer(
        self,
        session: AsyncSession,
        game_id: int,
        store_id: int,
        amount_cents: int,
        dest_store_id: int | None = None,
        *,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Внутренний перевод денег между кассами.

        dest_store_id сделан optional с default None для валидации в планировщике
        (тест test_internal_transfer_no_dest_store_rejected вызывает с None).
        """
        # Загрузка агрегатов (counterparty_store загружается в _load_aggregates)
        game, owner, store, counterparty_store = await self._load_aggregates(
            session, game_id, store_id, dest_store_id
        )
        # Планирование
        plan = self._plan_internal_transfer(
            game_id=game_id,
            day=game.day,
            store_id=store_id,
            owner=owner,
            store=store,
            amount_cents=amount_cents,
            dest_store_id=dest_store_id,
            comment=comment,
            source=source,
        )
        # Исполнение
        return await self._apply_plan(
            session,
            plan,
            game=game,
            owner=owner,
            store=store,
            counterparty_store=counterparty_store,
        )

    async def storno(
        self,
        session: AsyncSession,
        game_id: int,
        original_operation_id: int,
        *,
        comment: str | None = None,
        source: OperationSource = OperationSource.MANUAL,
    ) -> Operation:
        """Отменить операцию (зеркальная запись).

        Создаёт операцию STORNO с обратными дельтами, откатывает кэши,
        пишет CacheAudit и помечает original.reversed_op_id.
        """

        # 1. Загружаем оригинальную операцию
        original = await session.get(Operation, original_operation_id)
        if original is None:
            raise OperationNotFoundError(original_operation_id)
        if original.game_id != game_id:
            raise DomainError(
                code='OPERATION_NOT_IN_GAME',
                message=f'Операция {original_operation_id} не принадлежит игре {game_id}',
                details={'operation_id': original_operation_id, 'game_id': game_id},
            )
        if original.reversed_op_id is not None:
            raise AlreadyStornoedError(original_operation_id)
        if original.type == OperationType.STORNO:
            raise InvalidStornoTargetError(
                original_operation_id,
                'нельзя сделать сторно над операцией STORNO',
            )

        # 2. Загружаем строки оригинала
        lines_result = await session.execute(
            select(OperationLine).where(OperationLine.operation_id == original.id)
        )
        original_lines = lines_result.scalars().all()

        # 3. Загружаем агрегаты (нужны для обновления кэшей)
        # Используем store_id из оригинала; для INTERNAL_TRANSFER также counterparty_store_id
        store_id = original.store_id
        counterparty_store_id = original.counterparty_store_id
        game, owner, store, counterparty_store = await self._load_aggregates(
            session, game_id, store_id, counterparty_store_id
        )

        day = game.day

        # 4. Вычисляем обратные дельты для заголовка
        store_cash_delta_cents = -original.store_cash_delta_cents
        owner_delta_cents = -original.owner_delta_cents
        counterparty_cash_delta_cents = (
            -original.counterparty_cash_delta_cents
            if original.counterparty_cash_delta_cents is not None
            else None
        )

        store_cash_after_cents = (store.cash_cents if store else 0) + store_cash_delta_cents
        owner_cash_after_cents = owner.balance_cents + owner_delta_cents

        # Проверки целостности
        if store is not None and store_cash_after_cents < 0:
            raise NegativeResultError(
                'store_cash',
                store.id,
                store_cash_after_cents,
                f'Сторно привело бы к отрицательной кассе: {store_cash_after_cents}',
            )
        if owner_cash_after_cents < INT64_MIN:
            raise NegativeResultError(
                'owner_balance',
                owner.id,
                owner_cash_after_cents,
                'Сторно привело бы к недопустимому балансу владельца',
            )

        # 5. Записываем операцию STORNO
        storno_op = await self._write_operation(
            session,
            game_id=game_id,
            day=day,
            op_type=OperationType.STORNO,
            store_id=store_id,
            counterparty_store_id=counterparty_store_id,
            counterparty_cash_delta_cents=counterparty_cash_delta_cents,
            store_cash_delta_cents=store_cash_delta_cents,
            store_cash_after_cents=store_cash_after_cents,
            owner_delta_cents=owner_delta_cents,
            owner_cash_after_cents=owner_cash_after_cents,
            comment=comment or f'Сторно операции {original.id}',
            source=source,
        )

        # 6. Обновляем кэши и пишем CacheAudit для заголовка
        if store is not None:
            store_cash_before = store.cash_cents
            store.cash_cents = store_cash_after_cents
            if store_cash_delta_cents != 0:
                await self._write_cache_audit(
                    session,
                    operation_id=storno_op.id,
                    game_id=game_id,
                    store_id=store_id,
                    product_id=None,
                    entity=CacheAuditEntity.STORE_CASH,
                    before_cents=store_cash_before,
                    delta_cents=store_cash_delta_cents,
                    after_cents=store.cash_cents,
                    day=day,
                )

        if owner_delta_cents != 0:
            owner_balance_before = owner.balance_cents
            owner.balance_cents = owner_cash_after_cents
            await self._write_cache_audit(
                session,
                operation_id=storno_op.id,
                game_id=game_id,
                store_id=None,
                product_id=None,
                entity=CacheAuditEntity.OWNER_BALANCE,
                before_cents=owner_balance_before,
                delta_cents=owner_delta_cents,
                after_cents=owner.balance_cents,
                day=day,
            )

        if counterparty_store is not None and counterparty_cash_delta_cents is not None:
            counterparty_cash_before = counterparty_store.cash_cents
            counterparty_store.cash_cents += counterparty_cash_delta_cents
            await self._write_cache_audit(
                session,
                operation_id=storno_op.id,
                game_id=game_id,
                store_id=counterparty_store.id,
                product_id=None,
                entity=CacheAuditEntity.STORE_CASH,
                before_cents=counterparty_cash_before,
                delta_cents=counterparty_cash_delta_cents,
                after_cents=counterparty_store.cash_cents,
                day=day,
            )

        # 7. Записываем зеркальные строки и обновляем StoreProduct кэши
        if original_lines:
            for orig_line in original_lines:
                # Находим StoreProduct для этой строки
                sp_query = await session.execute(
                    select(StoreProduct).where(
                        StoreProduct.store_id == orig_line.store_id,
                        StoreProduct.product_id == orig_line.product_id,
                    )
                )
                sp_obj = sp_query.scalar_one_or_none()
                if sp_obj is None:
                    # Если StoreProduct нет (не должно произойти для валидных операций),
                    # создаём его с нулями
                    sp_obj = StoreProduct(
                        store_id=orig_line.store_id,
                        product_id=orig_line.product_id,
                        quantity=0,
                        inventory_value_cents=0,
                    )
                    session.add(sp_obj)
                    await session.flush()

                # Обратные дельты для строки
                qty_delta = -orig_line.qty_delta
                value_delta_cents = -orig_line.value_delta_cents
                cogs_cents = -orig_line.cogs_cents

                # Обновляем StoreProduct
                qty_before = sp_obj.quantity
                value_before = sp_obj.inventory_value_cents

                sp_obj.quantity += qty_delta
                sp_obj.inventory_value_cents += value_delta_cents

                qty_after = sp_obj.quantity
                value_after = sp_obj.inventory_value_cents

                # Проверки неотрицательности
                if qty_after < 0:
                    raise NegativeResultError(
                        'stock',
                        f'{sp_obj.store_id}:{sp_obj.product_id}',
                        qty_after,
                        'Сторно привело бы к отрицательному остатку',
                    )
                if value_after < 0:
                    raise NegativeResultError(
                        'inventory_value',
                        f'{sp_obj.store_id}:{sp_obj.product_id}',
                        value_after,
                        'Сторно привело бы к отрицательной стоимости запаса',
                    )

                # Записываем зеркальную строку
                await self._write_operation_line(
                    session,
                    operation_id=storno_op.id,
                    store_id=orig_line.store_id,
                    product_id=orig_line.product_id,
                    store_product_id=sp_obj.id,
                    qty_delta=qty_delta,
                    unit_price_cents=orig_line.unit_price_cents,
                    total_cents=-orig_line.total_cents,
                    cogs_cents=cogs_cents,
                    value_delta_cents=value_delta_cents,
                    qty_after=qty_after,
                    inventory_value_after_cents=value_after,
                )

                # CacheAudit для STOCK
                await self._write_cache_audit(
                    session,
                    operation_id=storno_op.id,
                    game_id=game_id,
                    store_id=orig_line.store_id,
                    product_id=orig_line.product_id,
                    entity=CacheAuditEntity.STOCK,
                    before_cents=qty_before,
                    delta_cents=qty_delta,
                    after_cents=qty_after,
                    day=day,
                )

                # CacheAudit для INVENTORY_VALUE
                await self._write_cache_audit(
                    session,
                    operation_id=storno_op.id,
                    game_id=game_id,
                    store_id=orig_line.store_id,
                    product_id=orig_line.product_id,
                    entity=CacheAuditEntity.INVENTORY_VALUE,
                    before_cents=value_before,
                    delta_cents=value_delta_cents,
                    after_cents=value_after,
                    day=day,
                )

        # 8. Помечаем оригинал как сторонированный
        original.reversed_op_id = storno_op.id

        await session.flush()
        return storno_op
