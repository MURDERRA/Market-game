"""Pydantic config models."""

from pydantic import BaseModel, Field


class LivingCostConfig(BaseModel):
    """Настройки личных расходов владельца."""

    living_cost_cents: int = Field(ge=0, default=5000)
    interval_days: int = Field(gt=0, default=7)
    reputation_penalty_debt: int = Field(ge=0, default=10)
    reputation_penalty_expense_miss: int = Field(ge=0, default=15)


class GameConfig(BaseModel):
    """Настройки игры."""

    seed: int | None = Field(default=None)
    adaptation_window_days: int = Field(ge=0, default=0)
    withdrawal_expense_buffer_days: int = Field(ge=0, default=0)
    automation_daily_budget_limit_cents: int = Field(ge=0, default=0)
    automation_max_order_qty: int = Field(ge=0, default=0)
