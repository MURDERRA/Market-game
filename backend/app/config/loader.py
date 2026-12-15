"""Config loader for YAML configuration files."""

from pathlib import Path
from typing import Any

import yaml

from app.config.models import GameConfig, LivingCostConfig


def load_living_cost(config_dir: Path | None = None) -> LivingCostConfig:
    """Load living cost configuration from YAML file."""
    if config_dir is None:
        config_dir = Path(__file__).resolve().parents[3] / 'config'

    living_cost_path = config_dir / 'living_cost.yaml'
    if not living_cost_path.exists():
        return LivingCostConfig()

    with living_cost_path.open('r', encoding='utf-8') as f:
        data = yaml.safe_load(f) or {}

    return LivingCostConfig(**data)


def load_game_config(config_dir: Path | None = None) -> GameConfig:
    """Load game configuration from YAML file."""
    if config_dir is None:
        config_dir = Path(__file__).resolve().parents[3] / 'config'

    game_path = config_dir / 'game.yaml'
    if not game_path.exists():
        return GameConfig()

    with game_path.open('r', encoding='utf-8') as f:
        data = yaml.safe_load(f) or {}

    return GameConfig(**data)


def load_all(config_dir: Path | None = None) -> dict[str, Any]:
    """Load all configuration."""
    return {
        'living_cost': load_living_cost(config_dir),
        'game': load_game_config(config_dir),
    }
