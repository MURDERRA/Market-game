# Research: тикет `core` (Этап 1: Ядро — журнал, деньги, личный счёт)

**Активный тикет:** `core` (подтверждено в `opc_docs/.active_ticket`)
**PRD:** `opc_docs/prd/core.prd.md` — `Status: PRD_READY`
**Источник контекста:** `main_docs/PLAN.md` (Этап 1), `main_docs/ARCHITECTURE.md`, `main_docs/MECHANICS.md`, `AGENTS.local.md`

---

## Связанные модули и сервисы

### Бэкенд (FastAPI, async, SQLAlchemy 2.x)

| Путь | Назначение | Состояние |
|------|-----------|-----------|
| `backend/app/main.py` | Точка входа FastAPI, только `/health` | Существует, stub |
| `backend/app/db/base.py` | `DeclarativeBase` (SQLAlchemy) | Существует, пустая `Base` |
| `backend/app/db/session.py` | Async engine/session factory, `engine=None` stub | Существует, `init_db()` не вызывается |
| `backend/app/db/models/__init__.py` | Модели БД | **Отсутствует** — пустой файл (0 строк) |
| `backend/app/api/routes/health.py` | Роут `GET /health` | Существует |
| `backend/app/api/schemas/health.py` | Pydantic схема `HealthResponse` | Существует |
| `backend/app/api/routes/__init__.py` | Пакет роутов | Существует (пустой init) |
| `backend/app/api/schemas/__init__.py` | Пакет схем | Существует (пустой init) |
| `backend/app/api/__init__.py` | Пакет API | Существует (пустой init) |
| `backend/app/config/loader.py` | `load_all()` stub (возвращает `{}`) | Существует, stub |
| `backend/app/config/models.py` | `ConfigStub` Pydantic модель | Существует, stub |
| `backend/app/__init__.py` | Пакет app | Существует (пустой init) |

### Тесты (pytest + Hypothesis)

| Путь | Назначение | Состояние |
|------|-----------|-----------|
| `backend/tests/conftest.py` | `fastapi_app` фикстура | Существует |
| `backend/tests/test_health.py` | `test_health_returns_ok` (1 тест) | Существует |

### Фронтенд (Vite + React + TS)

| Путь | Назначение | Состояние |
|------|-----------|-----------|
| `frontend/vite.config.ts` | Прокси `/api` → `http://localhost:8000` | Существует |
| `frontend/package.json` | React 18, TanStack Query 5, axios, TS 5.3 | Существует |
| `frontend/src/app/` | Роутинг, провайдеры | Существует (stub) |
| `frontend/src/shared/api/client.ts` | Axios базовый клиент | Существует (stub) |
| `frontend/src/shared/api/generated/` | Папка для TS-типов из OpenAPI | Пустая |

### Конфиги и каталоги (YAML — только структура, без данных)

| Файл | Содержание | Состояние |
|------|-----------|-----------|
| `catalog/products.yaml` | `products: []` | Пустая структура |
| `catalog/suppliers.yaml` | `suppliers: []` | Пустая структура |
| `catalog/locations.yaml` | `locations: []` | Пустая структура |
| `catalog/store_formats.yaml` | `formats: {}` | Пустая структура |
| `catalog/owner_skills.yaml` | `skills: []` | Пустая структура |
| `catalog/start_scenarios.yaml` | `scenarios: []` | Пустая структура |
| `config/game.yaml` | `seed: null`, `adaptation_window_days: 0`, … | Нулевые значения |
| `config/living_cost.yaml` | `living_cost_cents: 0`, `interval_days: 0`, … | Нулевые значения |

### Инструменты и скрипты

| Файл | Команда | Примечание |
|------|---------|-----------|
| `justfile` / `Makefile` | `backend`, `frontend`, `dev`, `install`, `test`, `lint`, `migrate`, `generate-api`, `clean` | Эквивалентны, fish shell |
| `pyproject.toml` | Зависимости: fastapi, sqlalchemy[asyncio], alembic, uvicorn, pydantic, pyyaml, pytest, hypothesis, ruff | Python 3.11+ |

---

## Существующие эндпоинты и сущности

### Эндпоинты (всего 1)

| Метод | Путь | Описание | Статус |
|-------|------|----------|--------|
| `GET` | `/health` | Health check, возвращает `{"status": "ok", "version": "0.1.0"}` | Работает |

**Отсутствующие эндпоинты (из PRD Этапа 1):**
- `GET /reconcile` — сверка с 5 инвариантами
- `GET /state` — состояние кэшей (баланс, касса, остатки)
- Эндпоинты операций: проведение операций, получение журнала, etc.

### Сущности БД (только в архитектуре, не реализованы в коде)

Из `main_docs/ARCHITECTURE.md` §2.1:

| Сущность | Ключевые поля | Реализована в коде |
|----------|--------------|-------------------|
| `Game` | `day`, `stage`, `rng_seed`, `living_cost_cents`, `living_cost_interval_days`, `expense_policy_preference` | ❌ Нет |
| `Store` | `game_id`, `location_id`, `format`, `cash_cents`, `capacity`, `reputation` | ❌ Нет |
| `Product` | `name`, `category`, `base_buy_price`, `base_sell_price`, `base_demand`, `elasticity`, `perishable` | ❌ Нет |
| `StoreProduct` | `store_id`, `product_id`, `quantity`, `sell_price`, `avg_buy_price`, `low_stock_threshold` | ❌ Нет |
| `Operation` | `id`, `game_id`, `day`, `type`, `store_id`, `comment`, `source`, `reversed_op_id` | ❌ Нет |
| `OperationLine` | `operation_id`, `product_id`, `qty`, `unit_price_cents`, `total_cents`, `qty_after`, `avg_buy_price_cents` | ❌ Нет |
| `OwnerAccount` | `game_id`, `balance_cents` | ❌ Нет |
| `OwnerSkill` | `skill_id`, `level`, `game_id` | ❌ Нет |

### Типы операций (из ARCHITECTURE.md §2.2)

| Тип | Остатки | Касса магазина | Касса владельца |
|-----|---------|----------------|-----------------|
| `capital_in` | — | + | — |
| `supply` | + | − | — |
| `sale` | − | + | — |
| `expense` | — | − | — |
| `withdrawal` | — | − | + |
| `personal_expense` | — | — | − |
| `owner_investment` | — | + | − |
| `investment` | — | − | — |
| `transfer` | − / + | — | — |
| `storno` | зеркально | зеркально | зеркально |
| `internal_transfer` | — | − / + | — |

---

## Зависимости и конфиги

### Python зависимости (`pyproject.toml`)

**Основные:**
- `fastapi>=0.115,<1.0`
- `sqlalchemy[asyncio]>=2.0,<3.0`
- `alembic>=1.13,<2.0`
- `uvicorn[standard]>=0.30,<1.0`
- `pydantic>=2.8,<3.0`
- `python-multipart>=0.0.9,<0.0.10`
- `pyyaml>=6.0,<7.0`

**Тестовые (`test`):**
- `pytest>=8.0,<9.0`
- `pytest-asyncio>=0.24,<1.0`
- `hypothesis>=6.100,<7.0`

**Линтинг (`lint`):**
- `ruff>=0.8,<1.0`

### Конфигурация БД

- Движок: SQLite (WAL mode) — один файл = сохранение (ARCHITECTURE.md §10)
- ORM: SQLAlchemy 2.x async
- Миграции: Alembic (папка `alembic/` **не существует** — будет создана на Этапе 1)
- `engine = None`, `AsyncSessionLocal = None` — не инициализированы (stub)

### Инфраструктура

- Venv в корне проекта: `.venv/` (Python 3.14, см. AGENTS.local.md)
- Shell: fish (активация: `source .venv/bin/activate.fish`)
- Бэкенд запускается из корня: `uvicorn app.main:app --reload --app-dir backend` (порт 8000)
- Фронтенд: Vite на порту 5173, прокси `/api` → `localhost:8000`

---

## Риски

| # | Риск | Источник | Уровень |
|---|------|----------|---------|
| 1 | Ошибка в логике одной транзакции приведёт к расхождению между журналом и кэшами | PRD | Высокий |
| 2 | Сложность поддержания 5 инвариантов при добавлении новых типов операций | PRD | Средний |
| 3 | Средневзвешенная себестоимость требует корректного расчёта при частичных продажах (`cogs = round(value × qty / stock)`, при продаже последней единицы `cogs = value`) | PRD + ARCHITECTURE.md | Средний |
| 4 | При блокировке на living cost требуется запрос у пользователя через API (долг / покрыть из личного счёта / отказ) — зависит от клиентской логики | PRD | Средний |
| 5 | Отсутствие фронтенда ограничивает ручную проверку только тестами и API | PRD | Низкий |
| 6 | `alembic/` папка не существует — нужна инициализация миграций | Код | Средний |
| 7 | `backend/app/db/models/__init__.py` пуст — все модели нужно создавать с нуля | Код | Высокий |

---

## Предположения и открытые вопросы

### Подтверждённые факты (из ответов команды)

1. **Дефолты living cost:** `living_cost_cents = 5000`, `interval_days = 7` (из Этапа 0 `config/living_cost.yaml`, сейчас в файле нули — нужно заполнить)
2. **Поведение при блокировке на living cost:** запрос у пользователя через API (долг / покрыть из личного счёта / отказ)
3. **Минимальная сумма операции:** 1 копейка (нулевые и отрицательные запрещены)
4. **Нужен отдельный эндпоинт состояния кэшей:** `GET /state` или аналогичный, вне `/reconcile`
5. **Audit log:** необходим (история изменений кэшей)
6. **Формулы 5 инвариантов сверки:** зафиксированы в PRD §Ограничения и NFR

### Открытые вопросы (не blocking)

| # | Вопрос | Статус |
|---|--------|--------|
| 1 | Нужно ли заполнять `config/living_cost.yaml` и `config/game.yaml` реальными значениями на Этапе 1, или они остаются нулевыми до späterх этапов? | Открыт |
| 2 | Какая СУБД по умолчанию для Этапа 1 (SQLite WAL по ARCHITECTURE.md §10, или может быть PostgreSQL)? | Открыт |
| 3 | Нужна ли папка `alembic/` с начальным миграцией на Этапе 1, или миграции добавляются позже? | Открыт |
| 4 | Какая точная структура папок внутри `backend/app/` ожидается (domain/, services/, repositories/, simulation/) по ARCHITECTURE.md §11 — создавать все сразу или по мере необходимости? | Открыт |

---

## Готовность к реализации

| Компонент | Готовность |
|-----------|-----------|
| PRD | ✅ PRD_READY |
| Активный тикет | ✅ `core` |
| Стек технологий | ✅ Определён (FastAPI, SQLAlchemy 2.x, Alembic, pytest, Hypothesis, ruff) |
| Существующий код | ⚠️ Только stub (health endpoint, пустые модели, пустые конфиги) |
| Модели БД | ❌ Не реализованы (нужно создавать с нуля) |
| OperationService | ❌ Не реализован |
| Эндпоинт `/reconcile` | ❌ Не реализован |
| Эндпоинт `/state` | ❌ Не реализован |
| Тесты инвариантов | ❌ Не реализованы (только `test_health`) |
| Alembic миграции | ❌ Папка `alembic/` отсутствует |

**Вывод:** кодовая база находится на состоянии Этапа 0 (подготовка). Этап 1 требует реализации всех доменных моделей, сервиса операций, эндпоинтов и тестов с нуля. Инфраструктура (venv, FastAPI, тесты, линтинг) уже готова.
