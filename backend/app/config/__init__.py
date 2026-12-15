"""Config package."""

from app.config.loader import load_all, load_game_config, load_living_cost
from app.config.models import GameConfig, LivingCostConfig

__all__ = [
    'GameConfig',
    'LivingCostConfig',
    'load_all',
    'load_game_config',
    'load_living_cost',
]
