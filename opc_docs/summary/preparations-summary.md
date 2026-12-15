# Сводка по тикету `preparations` (Этап 0. Подготовка v1)

**Status:** DOCS_UPDATED
**Дата завершения:** 2026-12-15
**Источники:** `opc_docs/prd/preparations.prd.md` (PRD_READY), `opc_docs/plan/preparations.md` (PLAN_APPROVED), `opc_docs/tasklist/preparations.md` (12/12 задач)
**Research / QA:** не проводились (инфраструктурный этап, ручная проверка acceptance).
**Коммиты:** `ec52adb` … `916e91b` (16 коммитов).

## Что сделано

Этап 0 «Подготовка» завершён полностью: репозиторий с нуля, бэкенд отвечает на `/health`, фронтенд открывается и проксирует запросы к API, все 8 конфигов созданы (только структура), README + justfile/Makefile.

**28 артефактов ключевых файлов:**
- `backend/` — FastAPI app, `/health` (роутер + Pydantic-схема), `config/loader.py`, `config/models.py`, `db/base.py` (DeclarativeBase), `db/session.py` (async engine), `tests/test_health.py`; `pyproject.toml` (FastAPI 0.168, SQLAlchemy 2.1, Alembic 1.20, pytest 9.2, hypothesis, ruff 0.17.7, Python 3.14).
- `frontend/` — Vite 5 + React 18 + TS (TanStack Query v5, axios, react-router-dom); vite-proxy `/api` → `localhost:8000`; `src/app/providers.tsx`, `src/app/routes.tsx`, `src/shared/api/client.ts`, `src/shared/api/generated/` (пусто).
- `catalog/` — 6 YAML (products, suppliers, locations, store_formats, owner_skills, start_scenarios).
- `config/` — `living_cost.yaml` (дефолты 5000/7/10/15), `game.yaml`.
- `justfile` + `Makefile` (fish: `source .venv/bin/activate.fish`), `README.md`, `CHANGELOG.md`, `AGENTS.local.md`, `.gitignore`.

## Ключевые решения

1. **Запуск бэкенда: `uvicorn app.main:app --app-dir backend` из корня** — исправление
   по ходу: ранняя версия (`backend.app.main:app --app-dir .`) падала с
   `ModuleNotFoundError: No module named 'app'`. В justfile/Makefile/README команда
   рабочая и проверена вручную.
2. **Vite dev-proxy `/api` → `localhost:8000`** — обход CORS, единый origin для фронта.
3. **ruff вместо black/isort** — единый конфиг в `pyproject.toml`.
4. **Конфиги — только структура с документирующими полями** (по плану, без данных).

## Проверено (acceptance PRD)

- `GET /health` → 200 `{"status": "ok", "version": "0.1.0"}` (TestClient + запущенный uvicorn).
- `pytest backend/tests/` — 1 passed; `ruff check backend/` — All checks passed;
  `tsc --noEmit` — 0 ошибок; `vite build` — успешно; 8 YAML парсятся без ошибок.

## Известные ограничения / follow-up

- **`just dev` с параллельным uvicorn (fish `&`) не проверялся в полном прогоне** — проверялись процессы по отдельности. Рекомендуется проверить при старте Этапа 1.
- **Alembic инициализирован зависимостью, но `alembic init` не запускался** — миграции появятся на Этапе 1 с первыми моделями.
- **Генерация TS-типов из OpenAPI (`just generate-api`)** заработает после появления схем API (Этап 8); папка `src/shared/api/generated/` готова.
- **`vite.config.ts` alias `@`** добавлен, но пока не используется в коде.
- **README-статус этапа** и `main_docs/PLAN.md` не менялись — план-документ остаётся источником правды.

## Что дальше

Следующий тикет: **Этап 1. Ядро: журнал, деньги, личный счёт v1** — модели `Game`, `Store`, `Product`, `StoreProduct`, `Operation`, `OperationLine`, `OwnerAccount`, `OwnerSkill`; `OperationService` (единая транзакция правил → операция → обновление кэшей); типы операций; средневзвешенная себестоимость; `/reconcile` с 5 инвариантами; Hypothesis-тесты инвариантов; личные расходы (living cost). Блокирующий этап для всего остального.