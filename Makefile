SHELL := fish

.PHONY: backend frontend dev install test lint migrate generate-api clean

backend:
	source .venv/bin/activate.fish && uvicorn backend.app.main:app --reload --app-dir .

frontend:
	cd frontend && npm run dev

dev:
	source .venv/bin/activate.fish && uvicorn backend.app.main:app --reload --app-dir & \
	cd frontend && npm run dev

install:
	source .venv/bin/activate.fish && pip install fastapi sqlalchemy[asyncio] alembic pytest pytest-asyncio hypothesis ruff uvicorn && \
	cd frontend && npm install

test:
	source .venv/bin/activate.fish && pytest backend/tests/ -v

lint:
	ruff check backend/ && ruff format --check backend/

migrate:
	source .venv/bin/activate.fish && alembic upgrade head

generate-api:
	cd frontend && npm run generate:api

clean:
	rm -rf .venv/ backend/__pycache__/ backend/.pytest_cache/ backend/.ruff_cache/ backend/*.egg-info/ frontend/node_modules/ frontend/dist/ frontend/build/ .pytest_cache/ .ruff_cache/ .mypy_cache/ .hypothesis/ .coverage
