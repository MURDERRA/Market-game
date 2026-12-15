"""Доменные ошибки с единым форматом {code, message, details}."""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """Базовая доменная ошибка."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        return f'{self.code}: {self.message} ({self.details})'


class InvalidAmountError(DomainError):
    """Сумма операции некорректна (не int, bool, выходит за int64, < 1)."""

    def __init__(self, amount: Any, reason: str):
        super().__init__(
            code='INVALID_AMOUNT',
            message=f'Некорректная сумма операции: {amount!r} ({reason})',
            details={'amount': amount, 'reason': reason},
        )


class InsufficientStoreCashError(DomainError):
    """Недостаточно денег в кассе точки."""

    def __init__(self, store_id: int, needed_cents: int, available_cents: int):
        super().__init__(
            code='INSUFFICIENT_STORE_CASH',
            message=(
                f'Недостаточно средств в кассе точки {store_id}: '
                f'нужно {needed_cents}, доступно {available_cents}'
            ),
            details={
                'store_id': store_id,
                'needed_cents': needed_cents,
                'available_cents': available_cents,
            },
        )


class InsufficientOwnerBalanceError(DomainError):
    """Недостаточно средств на личном счёте владельца."""

    def __init__(self, needed_cents: int, available_cents: int):
        super().__init__(
            code='INSUFFICIENT_OWNER_BALANCE',
            message=(
                f'Недостаточно средств владельца: нужно {needed_cents}, доступно {available_cents}'
            ),
            details={
                'needed_cents': needed_cents,
                'available_cents': available_cents,
            },
        )


class InsufficientStockError(DomainError):
    """Недостаточно остатка товара в точке."""

    def __init__(self, store_id: int, product_id: int, needed_qty: int, available_qty: int):
        super().__init__(
            code='INSUFFICIENT_STOCK',
            message=(
                f'Недостаточно товара {product_id} в точке {store_id}: '
                f'нужно {needed_qty}, доступно {available_qty}'
            ),
            details={
                'store_id': store_id,
                'product_id': product_id,
                'needed_qty': needed_qty,
                'available_qty': available_qty,
            },
        )


class DuplicateLineError(DomainError):
    """Дублирующаяся строка (store, product) внутри одной операции."""

    def __init__(self, store_id: int, product_id: int):
        super().__init__(
            code='DUPLICATE_LINE',
            message=f'Дублирующаяся строка (точка={store_id}, товар={product_id}) внутри операции',
            details={'store_id': store_id, 'product_id': product_id},
        )


class GameNotFoundError(DomainError):
    """Игра не найдена."""

    def __init__(self, game_id: int):
        super().__init__(
            code='GAME_NOT_FOUND',
            message=f'Игра {game_id} не найдена',
            details={'game_id': game_id},
        )


class StoreNotFoundError(DomainError):
    """Точка продаж не найдена."""

    def __init__(self, store_id: int):
        super().__init__(
            code='STORE_NOT_FOUND',
            message=f'Точка {store_id} не найдена',
            details={'store_id': store_id},
        )


class ProductNotFoundError(DomainError):
    """Товар не найден."""

    def __init__(self, product_id: int):
        super().__init__(
            code='PRODUCT_NOT_FOUND',
            message=f'Товар {product_id} не найден',
            details={'product_id': product_id},
        )


class StoreProductNotFoundError(DomainError):
    """Пара точка+товар не найдена."""

    def __init__(self, store_id: int, product_id: int):
        super().__init__(
            code='STORE_PRODUCT_NOT_FOUND',
            message=f'Товар {product_id} отсутствует в точке {store_id}',
            details={'store_id': store_id, 'product_id': product_id},
        )


class OperationNotFoundError(DomainError):
    """Операция не найдена."""

    def __init__(self, operation_id: int):
        super().__init__(
            code='OPERATION_NOT_FOUND',
            message=f'Операция {operation_id} не найдена',
            details={'operation_id': operation_id},
        )


class AlreadyStornoedError(DomainError):
    """Операция уже была отменена сторно."""

    def __init__(self, operation_id: int):
        super().__init__(
            code='ALREADY_STORNOED',
            message=f'Операция {operation_id} уже отменена сторно',
            details={'operation_id': operation_id},
        )


class InvalidStornoTargetError(DomainError):
    """Нельзя провести сторно над целевой операцией (сторно над сторно или чужой игры)."""

    def __init__(self, operation_id: int, reason: str):
        super().__init__(
            code='INVALID_STORNO_TARGET',
            message=f'Невозможно провести сторно над операцией {operation_id}: {reason}',
            details={'operation_id': operation_id, 'reason': reason},
        )


class NegativeResultError(DomainError):
    """Результат операции уводит остаток/стоимость в минус."""

    def __init__(self, entity: str, store_id: int, product_id: int | None):
        super().__init__(
            code='NEGATIVE_RESULT',
            message=f'Операция уводит {entity} в минус (точка={store_id}, товар={product_id})',
            details={'entity': entity, 'store_id': store_id, 'product_id': product_id},
        )


class CapacityExceededError(DomainError):
    """Превышена вместимость точки при закупке/перемещении."""

    def __init__(self, store_id: int, current: int, added: int, capacity: int):
        super().__init__(
            code='CAPACITY_EXCEEDED',
            message=(
                f'Превышена вместимость точки {store_id}: '
                f'текущее {current} + добавлено {added} > вместимость {capacity}'
            ),
            details={
                'store_id': store_id,
                'current': current,
                'added': added,
                'capacity': capacity,
            },
        )


__all__ = [
    'DomainError',
    'InvalidAmountError',
    'InsufficientStoreCashError',
    'InsufficientOwnerBalanceError',
    'InsufficientStockError',
    'DuplicateLineError',
    'GameNotFoundError',
    'StoreNotFoundError',
    'ProductNotFoundError',
    'StoreProductNotFoundError',
    'OperationNotFoundError',
    'AlreadyStornoedError',
    'InvalidStornoTargetError',
    'NegativeResultError',
    'CapacityExceededError',
]
