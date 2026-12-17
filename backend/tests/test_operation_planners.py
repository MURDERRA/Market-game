"""Юнит-тесты для чистых планировщиков и хелперов (без БД).

Тестирует:
- _validate_lines: дубликаты, qty=0/bool, unit_price<0
- _cogs_cents: whole-batch, rounding half-up, zero protection
- _moving_value_cents: transfer value, zero protection
- _is_living_cost_due: not due / due / last=None
- _plan_supply / _plan_sale: базовые сценарии (пока с заглушками снимков)
"""

from __future__ import annotations

import pytest

from app.db.models import OperationSource, OperationType, OwnerAccount, Store
from app.services.operation_service import (
    OperationService,
    _cogs_cents,
    _is_living_cost_due,
    _moving_value_cents,
    _validate_lines,
)


class TestValidateLines:
    """Тесты для _validate_lines."""

    def test_happy_path(self):
        lines = [
            {'product_id': 1, 'qty': 5, 'unit_price_cents': 1000},
            {'product_id': 2, 'qty': 3, 'unit_price_cents': 2000},
        ]
        result = _validate_lines(lines, store_id=1)
        assert len(result) == 2
        assert result[0]['product_id'] == 1
        assert result[0]['qty'] == 5
        assert result[0]['unit_price_cents'] == 1000

    def test_duplicate_product_id_raises(self):
        lines = [
            {'product_id': 1, 'qty': 5, 'unit_price_cents': 1000},
            {'product_id': 1, 'qty': 3, 'unit_price_cents': 2000},
        ]
        from app.domain.errors import DuplicateLineError

        with pytest.raises(DuplicateLineError):
            _validate_lines(lines, store_id=1)

    def test_qty_zero_raises(self):
        lines = [{'product_id': 1, 'qty': 0, 'unit_price_cents': 1000}]
        from app.domain.errors import InvalidAmountError

        with pytest.raises(InvalidAmountError):
            _validate_lines(lines, store_id=1)

    def test_qty_negative_raises(self):
        lines = [{'product_id': 1, 'qty': -1, 'unit_price_cents': 1000}]
        from app.domain.errors import InvalidAmountError

        with pytest.raises(InvalidAmountError):
            _validate_lines(lines, store_id=1)

    def test_qty_bool_raises(self):
        lines = [{'product_id': 1, 'qty': True, 'unit_price_cents': 1000}]
        from app.domain.errors import InvalidAmountError

        with pytest.raises(InvalidAmountError):
            _validate_lines(lines, store_id=1)

    def test_qty_float_raises(self):
        lines = [{'product_id': 1, 'qty': 5.0, 'unit_price_cents': 1000}]
        from app.domain.errors import InvalidAmountError

        with pytest.raises(InvalidAmountError):
            _validate_lines(lines, store_id=1)

    def test_unit_price_negative_raises(self):
        lines = [{'product_id': 1, 'qty': 5, 'unit_price_cents': -100}]
        from app.domain.errors import InvalidAmountError

        with pytest.raises(InvalidAmountError):
            _validate_lines(lines, store_id=1)

    def test_unit_price_bool_raises(self):
        lines = [{'product_id': 1, 'qty': 5, 'unit_price_cents': True}]
        from app.domain.errors import InvalidAmountError

        with pytest.raises(InvalidAmountError):
            _validate_lines(lines, store_id=1)

    def test_missing_product_id_raises(self):
        lines = [{'qty': 5, 'unit_price_cents': 1000}]
        from app.domain.errors import InvalidAmountError

        with pytest.raises(InvalidAmountError):
            _validate_lines(lines, store_id=1)

    def test_product_id_not_int_raises(self):
        lines = [{'product_id': 'abc', 'qty': 5, 'unit_price_cents': 1000}]
        from app.domain.errors import InvalidAmountError

        with pytest.raises(InvalidAmountError):
            _validate_lines(lines, store_id=1)


class TestCogsCents:
    """Тесты для _cogs_cents."""

    def test_whole_batch_cogs_equals_value(self):
        # Продажа всей партии: qty == quantity_before -> cogs = value_before
        assert _cogs_cents(quantity_before=10, value_before_cents=5000, qty=10) == 5000

    def test_partial_sale_rounding_half_up(self):
        # value=101, qty=1, stock=3 -> 101/3 = 33.666... -> round_half_up = 34
        assert _cogs_cents(quantity_before=3, value_before_cents=101, qty=1) == 34

    def test_partial_sale_exact_division(self):
        # value=300, qty=1, stock=3 -> 100 точно
        assert _cogs_cents(quantity_before=3, value_before_cents=300, qty=1) == 100

    def test_rounding_half_up_point_five(self):
        # value=10, qty=1, stock=2 -> 5.0 -> round_half_up = 5
        assert _cogs_cents(quantity_before=2, value_before_cents=10, qty=1) == 5

    def test_zero_quantity_before_protection(self):
        # Защитная ветка: quantity_before == 0 -> 0
        assert _cogs_cents(quantity_before=0, value_before_cents=1000, qty=1) == 0

    def test_large_numbers(self):
        # Большие числа, проверка int64: value=9223372036854775807, stock=1_000_000, qty=1
        # 9223372036854775807 / 1_000_000 = 9223372036854.775807 -> round_half_up = 9223372036855
        assert (
            _cogs_cents(
                quantity_before=1_000_000, value_before_cents=9_223_372_036_854_775_807, qty=1
            )
            == 9_223_372_036_855
        )


class TestMovingValueCents:
    """Тесты для _moving_value_cents (TRANSFER)."""

    def test_transfer_value_basic(self):
        # value=1000, qty=2, stock=10 -> 1000*2/10 = 200
        assert _moving_value_cents(quantity_before=10, value_before_cents=1000, qty=2) == 200

    def test_transfer_value_rounding_half_up(self):
        # value=101, qty=1, stock=3 -> 33.666 -> 34
        assert _moving_value_cents(quantity_before=3, value_before_cents=101, qty=1) == 34

    def test_zero_quantity_before_protection(self):
        assert _moving_value_cents(quantity_before=0, value_before_cents=1000, qty=1) == 0

    def test_full_transfer(self):
        # qty == quantity_before -> value_before_cents
        assert _moving_value_cents(quantity_before=5, value_before_cents=500, qty=5) == 500


class TestIsLivingCostDue:
    """Тесты для _is_living_cost_due."""

    def test_not_due(self):
        # day=10, last=5, interval=7 -> 10-5=5 < 7 -> False
        assert _is_living_cost_due(day=10, last_living_cost_day=5, interval_days=7) is False

    def test_due_exact(self):
        # day=12, last=5, interval=7 -> 12-5=7 >= 7 -> True
        assert _is_living_cost_due(day=12, last_living_cost_day=5, interval_days=7) is True

    def test_due_overdue(self):
        # day=15, last=5, interval=7 -> 15-5=10 >= 7 -> True
        assert _is_living_cost_due(day=15, last_living_cost_day=5, interval_days=7) is True

    def test_last_none_not_due(self):
        # last_living_cost_day = None -> False
        assert _is_living_cost_due(day=100, last_living_cost_day=None, interval_days=7) is False

    def test_interval_one_day(self):
        # interval=1 -> каждый день
        assert _is_living_cost_due(day=5, last_living_cost_day=4, interval_days=1) is True
        assert _is_living_cost_due(day=5, last_living_cost_day=5, interval_days=1) is False


class TestPlanSupply:
    """Тесты для _plan_supply (пилотный планировщик)."""

    def _make_store(self, cash_cents: int = 100000) -> Store:
        return Store(id=1, game_id=1, name='Test Store', cash_cents=cash_cents)

    def _make_owner(self, balance_cents: int = 50000) -> OwnerAccount:
        return OwnerAccount(id=1, game_id=1, balance_cents=balance_cents)

    def test_happy_path(self):
        store = self._make_store()
        owner = self._make_owner()
        validated_lines = [
            {'product_id': 1, 'qty': 10, 'unit_price_cents': 500},
            {'product_id': 2, 'qty': 5, 'unit_price_cents': 1000},
        ]

        plan = OperationService._plan_supply(
            game_id=1,
            day=5,
            store_id=1,
            owner=owner,
            store=store,
            validated_lines=validated_lines,
            comment='Test supply',
            source=OperationSource.MANUAL,
        )

        assert plan.op_type == OperationType.SUPPLY
        assert plan.game_id == 1
        assert plan.day == 5
        assert plan.store_id == 1
        assert plan.counterparty_store_id is None
        assert plan.counterparty_cash_delta_cents is None
        assert plan.store_cash_delta_cents == -(10 * 500 + 5 * 1000)  # -10000
        assert plan.store_cash_after_cents == store.cash_cents - 10000
        assert plan.owner_delta_cents == 0
        assert plan.owner_cash_after_cents == owner.balance_cents
        assert plan.comment == 'Test supply'
        assert plan.source == OperationSource.MANUAL
        assert len(plan.lines) == 2

        # Проверяем черновики строк
        line1 = plan.lines[0].draft
        assert line1.store_id == 1
        assert line1.product_id == 1
        assert line1.qty_delta == 10
        assert line1.unit_price_cents == 500
        assert line1.total_cents == 5000
        assert line1.cogs_cents == 0
        assert line1.value_delta_cents == 5000
        assert line1.store_product_id is None  # будет создан в _apply_plan

    def test_empty_lines(self):
        store = self._make_store()
        owner = self._make_owner()

        plan = OperationService._plan_supply(
            game_id=1,
            day=5,
            store_id=1,
            owner=owner,
            store=store,
            validated_lines=[],
            comment=None,
            source=OperationSource.MANUAL,
        )

        assert plan.store_cash_delta_cents == 0
        assert plan.store_cash_after_cents == store.cash_cents
        assert len(plan.lines) == 0


class TestPlanSale:
    """Тесты для _plan_sale (пилотный планировщик)."""

    def _make_store(self, cash_cents: int = 50000) -> Store:
        return Store(id=1, game_id=1, name='Test Store', cash_cents=cash_cents)

    def _make_owner(self, balance_cents: int = 50000) -> OwnerAccount:
        return OwnerAccount(id=1, game_id=1, balance_cents=balance_cents)

    def test_happy_path(self):
        store = self._make_store()
        owner = self._make_owner()
        validated_lines = [
            {'product_id': 1, 'qty': 3, 'unit_price_cents': 1000},
            {'product_id': 2, 'qty': 2, 'unit_price_cents': 1500},
        ]

        plan = OperationService._plan_sale(
            game_id=1,
            day=5,
            store_id=1,
            owner=owner,
            store=store,
            validated_lines=validated_lines,
            comment='Test sale',
            source=OperationSource.MANUAL,
        )

        assert plan.op_type == OperationType.SALE
        assert plan.game_id == 1
        assert plan.day == 5
        assert plan.store_id == 1
        assert plan.counterparty_store_id is None
        assert plan.counterparty_cash_delta_cents is None
        total = 3 * 1000 + 2 * 1500  # 6000
        assert plan.store_cash_delta_cents == total
        assert plan.store_cash_after_cents == store.cash_cents + total
        assert plan.owner_delta_cents == 0
        assert plan.owner_cash_after_cents == owner.balance_cents
        assert plan.comment == 'Test sale'
        assert plan.source == OperationSource.MANUAL
        assert len(plan.lines) == 2

        # Проверяем черновики строк
        line1 = plan.lines[0].draft
        assert line1.store_id == 1
        assert line1.product_id == 1
        assert line1.qty_delta == -3
        assert line1.unit_price_cents == 1000
        assert line1.total_cents == 3000
        # cogs_cents и value_delta_cents — заглушки, реальные вычислятся в _apply_plan
        assert line1.cogs_cents == 0
        assert line1.value_delta_cents == 0
        assert line1.store_product_id is None  # required, будет резолвлен в _apply_plan

    def test_empty_lines(self):
        store = self._make_store()
        owner = self._make_owner()

        plan = OperationService._plan_sale(
            game_id=1,
            day=5,
            store_id=1,
            owner=owner,
            store=store,
            validated_lines=[],
            comment=None,
            source=OperationSource.MANUAL,
        )

        assert plan.store_cash_delta_cents == 0
        assert plan.store_cash_after_cents == store.cash_cents
        assert len(plan.lines) == 0
