"""SQLAlchemy models for core domain (Stage 1)."""

from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.db.base import Base


class OperationType(StrEnum):
    """Типы операций в журнале."""

    CAPITAL_IN = 'capital_in'
    SUPPLY = 'supply'
    SALE = 'sale'
    EXPENSE = 'expense'
    WITHDRAWAL = 'withdrawal'
    OWNER_INVESTMENT = 'owner_investment'
    PERSONAL_EXPENSE = 'personal_expense'
    INVESTMENT = 'investment'
    TRANSFER = 'transfer'
    STORNO = 'storno'
    INTERNAL_TRANSFER = 'internal_transfer'


class OperationSource(StrEnum):
    """Источник операции."""

    MANUAL = 'manual'
    SIMULATION = 'simulation'
    AUTOMATION = 'automation'
    ORDER = 'order'
    SYSTEM = 'system'


class StoreFormat(StrEnum):
    """Формат точки продаж."""

    KIOSK = 'kiosk'
    SHOP = 'shop'
    SUPERMARKET = 'supermarket'


class ExpensePolicyPreference(StrEnum):
    """Политика поведения при нехватке на расходы."""

    DEBT = 'debt'
    COVER_FROM_PERSONAL = 'cover_from_personal'
    REFUSE = 'refuse'


class CacheAuditEntity(StrEnum):
    """Тип кэша для audit log."""

    STORE_CASH = 'store_cash'
    OWNER_BALANCE = 'owner_balance'
    STOCK = 'stock'
    INVENTORY_VALUE = 'inventory_value'


class Game(Base):
    """Игровая сессия."""

    __tablename__ = 'games'

    id = Column(Integer, primary_key=True, autoincrement=True)
    day = Column(Integer, nullable=False, default=1)
    rng_seed = Column(BigInteger, nullable=True)
    living_cost_cents = Column(BigInteger, nullable=False, default=5000)
    living_cost_interval_days = Column(Integer, nullable=False, default=7)
    last_living_cost_day = Column(Integer, nullable=True)
    expense_policy_preference = Column(
        Enum(ExpensePolicyPreference, native_enum=False),
        nullable=False,
        default=ExpensePolicyPreference.DEBT,
    )

    # Relationships
    stores = relationship('Store', back_populates='game', cascade='all, delete-orphan')
    products = relationship('Product', back_populates='game', cascade='all, delete-orphan')
    owner_account = relationship(
        'OwnerAccount', back_populates='game', uselist=False, cascade='all, delete-orphan'
    )
    operations = relationship('Operation', back_populates='game', cascade='all, delete-orphan')
    cache_audits = relationship('CacheAudit', back_populates='game', cascade='all, delete-orphan')
    owner_skills = relationship('OwnerSkill', back_populates='game', cascade='all, delete-orphan')

    __table_args__ = (
        CheckConstraint('living_cost_cents >= 0', name='ck_game_living_cost_cents_nonneg'),
        CheckConstraint(
            'living_cost_interval_days > 0', name='ck_game_living_cost_interval_positive'
        ),
    )


class Store(Base):
    """Точка продаж."""

    __tablename__ = 'stores'

    id = Column(Integer, primary_key=True, autoincrement=True)
    game_id = Column(Integer, ForeignKey('games.id', ondelete='CASCADE'), nullable=False)
    name = Column(String(255), nullable=False)
    location_code = Column(String(64), nullable=True)
    format = Column(
        Enum(StoreFormat, native_enum=False),
        nullable=False,
        default=StoreFormat.KIOSK,
    )
    cash_cents = Column(BigInteger, nullable=False, default=0)
    reserved_cents = Column(BigInteger, nullable=False, default=0)
    capacity = Column(Integer, nullable=True)
    reputation = Column(Integer, nullable=False, default=50)

    # Relationships
    game = relationship('Game', back_populates='stores')
    store_products = relationship(
        'StoreProduct', back_populates='store', cascade='all, delete-orphan'
    )
    operations = relationship(
        'Operation',
        back_populates='store',
        foreign_keys='Operation.store_id',
        cascade='all, delete-orphan',
    )
    cache_audits = relationship('CacheAudit', back_populates='store', cascade='all, delete-orphan')

    __table_args__ = (
        CheckConstraint('reputation >= 0 AND reputation <= 100', name='ck_store_reputation_range'),
        CheckConstraint('cash_cents >= 0', name='ck_store_cash_cents_nonneg'),
        CheckConstraint('reserved_cents >= 0', name='ck_store_reserved_cents_nonneg'),
        Index('ix_stores_game_id', 'game_id'),
    )


class Product(Base):
    """Товар (каталог)."""

    __tablename__ = 'products'

    id = Column(Integer, primary_key=True, autoincrement=True)
    game_id = Column(Integer, ForeignKey('games.id', ondelete='CASCADE'), nullable=False)
    code = Column(String(64), nullable=False, unique=True)
    name = Column(String(255), nullable=False)
    category = Column(String(64), nullable=False)
    base_buy_price_cents = Column(BigInteger, nullable=True)
    base_sell_price_cents = Column(BigInteger, nullable=True)
    base_demand_per_day = Column(Integer, nullable=False, default=0)
    elasticity = Column(Integer, nullable=False, default=100)
    perishable = Column(Integer, nullable=False, default=0)
    is_active = Column(Integer, nullable=False, default=1)

    # Relationships
    game = relationship('Game', back_populates='products')
    store_products = relationship(
        'StoreProduct', back_populates='product', cascade='all, delete-orphan'
    )
    operation_lines = relationship(
        'OperationLine', back_populates='product', cascade='all, delete-orphan'
    )

    __table_args__ = (
        CheckConstraint(
            'base_buy_price_cents IS NULL OR base_buy_price_cents >= 0',
            name='ck_product_buy_price_nonneg',
        ),
        CheckConstraint(
            'base_sell_price_cents IS NULL OR base_sell_price_cents >= 0',
            name='ck_product_sell_price_nonneg',
        ),
        CheckConstraint('elasticity > 0', name='ck_product_elasticity_positive'),
        CheckConstraint('perishable IN (0, 1)', name='ck_product_perishable_bool'),
        CheckConstraint('is_active IN (0, 1)', name='ck_product_is_active_bool'),
        Index('ix_products_game_id', 'game_id'),
        Index('ix_products_code', 'code'),
    )


class StoreProduct(Base):
    """Остаток товара в точке (кэш)."""

    __tablename__ = 'store_products'

    id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(Integer, ForeignKey('stores.id', ondelete='CASCADE'), nullable=False)
    product_id = Column(Integer, ForeignKey('products.id', ondelete='CASCADE'), nullable=False)
    quantity = Column(Integer, nullable=False, default=0)
    inventory_value_cents = Column(BigInteger, nullable=False, default=0)
    sell_price_cents = Column(BigInteger, nullable=True)
    low_stock_threshold = Column(Integer, nullable=False, default=0)

    # Relationships
    store = relationship('Store', back_populates='store_products')
    product = relationship('Product', back_populates='store_products')
    operation_lines = relationship(
        'OperationLine', back_populates='store_product', cascade='all, delete-orphan'
    )

    __table_args__ = (
        UniqueConstraint('store_id', 'product_id', name='uq_store_product'),
        CheckConstraint('quantity >= 0', name='ck_store_product_quantity_nonneg'),
        CheckConstraint('inventory_value_cents >= 0', name='ck_store_product_value_nonneg'),
        CheckConstraint('low_stock_threshold >= 0', name='ck_store_product_low_stock_nonneg'),
        Index('ix_store_products_store_id', 'store_id'),
        Index('ix_store_products_product_id', 'product_id'),
    )


class Operation(Base):
    """Операция в журнале (append-only)."""

    __tablename__ = 'operations'

    id = Column(Integer, primary_key=True, autoincrement=True)
    game_id = Column(Integer, ForeignKey('games.id', ondelete='CASCADE'), nullable=False)
    day = Column(Integer, nullable=False)
    type = Column(Enum(OperationType, native_enum=False), nullable=False)
    store_id = Column(Integer, ForeignKey('stores.id', ondelete='SET NULL'), nullable=True)
    counterparty_store_id = Column(
        Integer, ForeignKey('stores.id', ondelete='SET NULL'), nullable=True
    )
    counterparty_cash_delta_cents = Column(BigInteger, nullable=True)
    store_cash_delta_cents = Column(BigInteger, nullable=False, default=0)
    store_cash_after_cents = Column(BigInteger, nullable=False)
    owner_delta_cents = Column(BigInteger, nullable=False, default=0)
    owner_cash_after_cents = Column(BigInteger, nullable=False)
    comment = Column(String(1024), nullable=True)
    source = Column(
        Enum(OperationSource, native_enum=False),
        nullable=False,
        default=OperationSource.MANUAL,
    )
    reversed_op_id = Column(
        Integer, ForeignKey('operations.id', ondelete='SET NULL'), nullable=True, unique=True
    )

    # Relationships
    game = relationship('Game', back_populates='operations')
    store = relationship('Store', back_populates='operations', foreign_keys=[store_id])
    counterparty_store = relationship('Store', foreign_keys=[counterparty_store_id])
    lines = relationship('OperationLine', back_populates='operation', cascade='all, delete-orphan')
    reversed_operation = relationship('Operation', remote_side=[id], backref='storno_operation')

    __table_args__ = (
        Index('ix_operations_game_id_day', 'game_id', 'day'),
        Index('ix_operations_game_id_type', 'game_id', 'type'),
        Index('ix_operations_store_id_day', 'store_id', 'day'),
        Index('ix_operations_reversed_op_id', 'reversed_op_id'),
    )


class OperationLine(Base):
    """Строка операции (движение товара/стоимости)."""

    __tablename__ = 'operation_lines'

    id = Column(Integer, primary_key=True, autoincrement=True)
    operation_id = Column(Integer, ForeignKey('operations.id', ondelete='CASCADE'), nullable=False)
    store_id = Column(Integer, ForeignKey('stores.id', ondelete='CASCADE'), nullable=False)
    product_id = Column(Integer, ForeignKey('products.id', ondelete='CASCADE'), nullable=False)
    store_product_id = Column(
        Integer, ForeignKey('store_products.id', ondelete='CASCADE'), nullable=False
    )
    qty_delta = Column(Integer, nullable=False)
    unit_price_cents = Column(BigInteger, nullable=False, default=0)
    total_cents = Column(BigInteger, nullable=False, default=0)
    cogs_cents = Column(BigInteger, nullable=False, default=0)
    value_delta_cents = Column(BigInteger, nullable=False, default=0)
    qty_after = Column(Integer, nullable=False)
    inventory_value_after_cents = Column(BigInteger, nullable=False, default=0)

    # Relationships
    operation = relationship('Operation', back_populates='lines')
    store = relationship('Store')
    product = relationship('Product', back_populates='operation_lines')
    store_product = relationship('StoreProduct', back_populates='operation_lines')

    __table_args__ = (
        CheckConstraint('unit_price_cents >= 0', name='ck_operation_line_unit_price_nonneg'),
        CheckConstraint('qty_after >= 0', name='ck_operation_line_qty_after_nonneg'),
        CheckConstraint(
            'inventory_value_after_cents >= 0', name='ck_operation_line_value_after_nonneg'
        ),
        Index('ix_operation_lines_operation_id', 'operation_id'),
        Index('ix_operation_lines_store_product_op', 'store_id', 'product_id', 'operation_id'),
        Index('ix_operation_lines_store_product_id', 'store_product_id'),
    )


class OwnerAccount(Base):
    """Личный счёт владельца."""

    __tablename__ = 'owner_accounts'

    id = Column(Integer, primary_key=True, autoincrement=True)
    game_id = Column(
        Integer, ForeignKey('games.id', ondelete='CASCADE'), nullable=False, unique=True
    )
    balance_cents = Column(BigInteger, nullable=False, default=0)

    # Relationships
    game = relationship('Game', back_populates='owner_account')

    __table_args__ = (
        CheckConstraint('balance_cents >= -9223372036854775808', name='ck_owner_balance_int64_min'),
    )


class OwnerSkill(Base):
    """Навык владельца (только хранение)."""

    __tablename__ = 'owner_skills'

    id = Column(Integer, primary_key=True, autoincrement=True)
    game_id = Column(Integer, ForeignKey('games.id', ondelete='CASCADE'), nullable=False)
    skill_id = Column(String(64), nullable=False)
    level = Column(Integer, nullable=False, default=0)

    # Relationships
    game = relationship('Game', back_populates='owner_skills')

    __table_args__ = (
        UniqueConstraint('game_id', 'skill_id', name='uq_owner_skill'),
        CheckConstraint('level >= 0', name='ck_owner_skill_level_nonneg'),
    )


class CacheAudit(Base):
    """История изменений кэшей (audit log)."""

    __tablename__ = 'cache_audits'

    id = Column(Integer, primary_key=True, autoincrement=True)
    operation_id = Column(Integer, ForeignKey('operations.id', ondelete='CASCADE'), nullable=False)
    game_id = Column(Integer, ForeignKey('games.id', ondelete='CASCADE'), nullable=False)
    store_id = Column(Integer, ForeignKey('stores.id', ondelete='SET NULL'), nullable=True)
    product_id = Column(Integer, ForeignKey('products.id', ondelete='SET NULL'), nullable=True)
    entity = Column(Enum(CacheAuditEntity, native_enum=False), nullable=False)
    before_cents = Column(BigInteger, nullable=False, default=0)
    delta_cents = Column(BigInteger, nullable=False, default=0)
    after_cents = Column(BigInteger, nullable=False, default=0)
    day = Column(Integer, nullable=False)

    # Relationships
    operation = relationship('Operation')
    game = relationship('Game', back_populates='cache_audits')
    store = relationship('Store', back_populates='cache_audits')
    product = relationship('Product')

    __table_args__ = (
        Index('ix_cache_audits_game_id_day', 'game_id', 'day'),
        Index('ix_cache_audits_operation_id', 'operation_id'),
        Index('ix_cache_audits_entity_store_product', 'entity', 'store_id', 'product_id'),
    )
