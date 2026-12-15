# Changelog

Все заметные изменения проекта документируются в этом файле.
Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/), проект использует [Semantic Versioning](https://semver.org/lang/ru/).

## [0.1.0] — 2026-12-15

### Добавлено — тикет `preparations` (Этап 0. Подготовка v1)

Полный список задач: `opc_docs/tasklist/preparations.md` (12/12 выполнены).

#### Репозиторий и инфраструктура
- Git-репозиторий инициализирован с нуля (первый коммит `ec52adb`).
- `.gitignore`: Python (`__pycache__`, `.pytest_cache`, `.ruff_cache`, `.hypothesis`), Node (`node_modules`, `dist`), IDE (`.vscode/`, `.idea/`), OS (`.DS_Store`).
- Структура папок: `backend/`, `frontend/`, `catalog/`, `config/`.
- `justfile` и `Makefile` с командами под fish shell (`source .venv/bin/activate.fish`):
  `backend`, `frontend`, `dev`, `install`, `test`, `lint`, `migrate`, `generate-api`, `clean`.
  Команда бэкенда: `uvicorn app.main:app --reload --app-dir backend` (проверена, `--app-dir backend` обязателен:
  при `--app-dir .` модульный путь `backend.app.main:app` не резолвится).

#### Бэкенд (FastAPI + SQLAlchemy 2.x)
- `pyproject.toml`: FastAPI 0.168, SQLAlchemy 2.1, Alembic 1.20, uvicorn 0.56, pydantic 2.14,
  python-multipart, pyyaml, pytest 9.2, pytest-asyncio, hypothesis, ruff 0.17.7.
- Виртуальное окружение `.venv/` (Python 3.14), установка через `pip`.
- Конфигурация ruff в `pyproject.toml`; `ruff check`/`ruff format` проходят без ошибок.
- Структура `backend/app/`: `main.py` (FastAPI app), `api/routes/health.py`, `api/schemas/health.py`,
  `config/loader.py`, `config/models.py`, `db/base.py` (DeclarativeBase), `db/session.py` (async engine), `tests/`.
- `GET /health` → 200 `{"status": "ok", "version": "0.1.0"}`; тест `tests/test_health.py` проходит.

#### Фронтенд (Vite + React + TypeScript)
- `frontend/`: Vite 5, React 18, TypeScript ~5.3, TanStack Query v5, axios, react-router-dom.
- `vite.config.ts`: dev-proxy `/api` → `http://localhost:8000`, alias `@` → `./src`.
- `src/app/providers.tsx` — QueryClientProvider; `src/app/routes.tsx` — заготовка роутинга.
- `src/shared/api/client.ts` — axios-клиент; `src/shared/api/generated/` — папка под TS-типы из OpenAPI (пока пуста).
- `npx tsc --noEmit` и `vite build` проходят без ошибок.

#### Конфиги данных (только структура, без данных — по плану Этапа 0)
- `catalog/products.yaml`, `catalog/suppliers.yaml`, `catalog/locations.yaml`,
  `catalog/store_formats.yaml`, `catalog/owner_skills.yaml`, `catalog/start_scenarios.yaml`.
- `config/living_cost.yaml` (дефолты: `living_cost_cents: 5000`, `interval_days: 7`,
  `reputation_penalty_debt: 10`, `reputation_penalty_expense_miss: 15`).
- `config/game.yaml` (seed, окно адаптации 7 дней, буфер вывода 7 дней, лимиты автоматизации).

#### Документация
- `README.md`: структура репозитория, требования, запуск бэкенда/фронтенда, краткие правила игры,
  пошаговый сценарий проверки (из задания Этапа 0).
- `AGENTS.md`: инструкции для ИИ-агентов (команды, структура, конвенции, активный тикет).
- `opc_docs/summary/preparations-summary.md`: сводка по тикету.

### Проверено
- `GET /health` → 200 (TestClient и запущенный uvicorn).
- `pytest backend/tests/` — 1 passed; `ruff check backend/` — All checks passed;
  `tsc --noEmit` — 0 ошибок; `vite build` — успешно.