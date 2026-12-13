"""Pytest configuration and fixtures."""

import pytest

from app.main import app


@pytest.fixture
def fastapi_app():
    """Return the FastAPI app instance."""
    return app
