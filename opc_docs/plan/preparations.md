# Plan Template

**Ticket:** preparations
**Status:** DRAFT

## Обзор решения

**Цель:** Подготовить инфраструктуру репозитория (бэкенд + фронтенд + конфиги) как фундамент для последующих этапов реализации (Этапы 1–11 по PLAN.md).

**Скоуп Этапа 0 (подготовка):**
- Репозиторий с точной структурой папок из архитектуры, git
- Бэкенд: venv, FastAPI, SQLAlchemy 2.x, Alembic, pytest, Hypothesis, ruff
- Фронтенд: Vite + React + TypeScript, TanStack Query, генерация TS-типов из OpenAPI
- `justfile` и `Makefile` с командами (учитываем fish: `source .venv/bin/activate.fish`)
- Конфиги данных (YAML/JSON) — только структура, без заполнения данными; структура финальная (8 файлов)
- Пустой бэкенд отвечает на `/health`, фронт открывается и обращается к нему
- Репозиторий создаётся с нуля

**Выходные критерии (из PRD):**
- Бэкенд отвечает на `GET /health` со статусом 200
- Фронтенд открывается и успешно выполняет запрос к бэкенду
- Все 8 файлов конфигов данных созданы с правильной структурой (YAML/JSON парсится без ошибок), данные не заполняются
- `justfile` и `Makefile` содержат команды для запуска бэкенда и фронтенда (с учётом fish shell)
- git-репозиторий инициализирован, структура папок соответствует архитектуре

---

## Компоненты

### 1. Репозиторий и структура папок

Согласно архитектуре (§14), структура проекта:

```
shop-game/
├── backend/
│   ├── app/
│   │   ├── api/            # роутеры, схемы, ошибки
│   │   ├── config/         # данные: каталог, поставщики, локации, форматы, навыки, living_cost
│   │   ├── domain/         # чистая логика: операции, финансы, спрос, адаптация, репутация, прогрессия
│   │   ├── services/       # use cases + транзакции
│   │   ├── simulation/     # движок дня, пакетный режим
│   │   └── db/             # модели, репозитории, миграции
│   └── tests/              # unit, инварианты, сценарии, property-based (Hypothesis)
├── frontend/
│   └── src/
│       ├── features/       # world, dashboard, inventory, journal, automation, analytics, simulation, settings
│       ├── shared/         # таблицы, API-клиент, UI-компоненты, хуки
│       └── app/            # роутинг, провайдеры, провайдер TanStack Query
├── catalog/                # YAML/JSON конфиги каталогов (6 файлов)
│   ├── products.yaml
│   ├── suppliers.yaml
│   ├── locations.yaml
│   ├── store_formats.yaml
│   ├── owner_skills.yaml
│   └── start_scenarios.yaml
├── config/                 # YAML/JSON конфиги настроек (2 файла)
│   ├── living_cost.yaml
│   └── game.yaml
├── justfile                # команды для запуска (с учётом fish)
├── Makefile                # команды для запуска (с учётом fish)
└── README.md               # запуск, правила игры, пошаговый сценарий проверки
```

**Задачи:**
- Создать структуру папок
- Инициализировать git-репозиторий
- Добавить `.gitignore` для Python (venv, __pycache__, .pytest_cache), Node (node_modules, dist), IDE, OS

### 2. Бэкенд (FastAPI)

**Стек:**
- Python 3.11+
- FastAPI (современный, быстрый, автогенерация OpenAPI)
- SQLAlchemy 2.x (async, 2.0 стиль)
- Alembic (миграции)
- pytest + pytest-asyncio (тесты)
- Hypothesis (property-based тесты для инвариантов)
- ruff (линтер/форматтер, быстрый)
- uvicorn (ASGI сервер)

**Файловая структура бэкенда (начальная):**
```
backend/
├── pyproject.toml          # зависимости, конфиг ruff, pytest
├── .python-version         # версия Python (опционально)
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
├── app/
│   ├── __init__.py
│   ├── main.py             # FastAPI app, lifespan, middleware
│   ├── api/
│   │   ├── __init__.py
│   │   ├── routes/
│   │   │   ├── __init__.py
│   │   │   └── health.py   # GET /health
│   │   └── schemas/
│   │       ├── __init__.py
│   │       └── health.py   # Pydantic схемы для /health
│   ├── config/
│   │   ├── __init__.py
│   │   ├── loader.py       # загрузка YAML конфигов
│   │   └── models.py       # Pydantic модели конфигов (структура)
│   ├── domain/
│   │   └── __init__.py
│   ├── services/
│   │   └── __init__.py
│   ├── simulation/
│   │   └── __init__.py
│   └── db/
│       ├── __init__.py
│       ├── base.py         # DeclarativeBase, metadata
│       ├── session.py      # async engine, session factory
│       └── models/
│           └── __init__.py
└── tests/
    ├── __init__.py
    ├── conftest.py         # фикстуры pytest
    └── test_health.py      # тест /health
```

**Ключевые решения:**
- **Async-first**: FastAPI + SQLAlchemy 2.x async для производительности
- **OpenAPI-спецификация** автоматически генерируется FastAPI — будет использована фронтендом для генерации TS-типов
- **ruff** вместо black/isort/flake8 — быстрее, единый конфиг в `pyproject.toml`
- **Alembic** настроен с автогенерацией миграций из моделей SQLAlchemy

### 3. Фронтенд (Vite + React + TypeScript)

**Стек:**
- Vite (быстрый dev server, оптимизированный билд)
- React 18+ с TypeScript
- TanStack Query (v5) — серверное состояние, кэширование, инвалидация
- TanStack Table + виртуализация (для будущих таблиц)
- Генерация TS-типов из OpenAPI: `openapi-typescript` или `orval`
- CSS-переменные (или Tailwind — решение отложено, по умолчанию CSS variables)

**Файловая структура фронтенда (начальная):**
```
frontend/
├── package.json
├── tsconfig.json
├── vite.config.ts
├── .env.example
├── index.html
├── public/
│   └── vite.svg
└── src/
    ├── main.tsx
    ├── App.tsx
    ├── app/
    │   ├── providers.tsx       # TanStack Query Provider, роутинг
    │   └── routes.tsx
    ├── shared/
    │   ├── api/
    │   │   ├── client.ts       # fetch wrapper с базовым URL
    │   │   └── generated/      # сгенерированные TS типы из OpenAPI
    │   ├── components/
    │   │   └── ui/             # базовые UI компоненты
    │   ├── hooks/
    │   │   └── index.ts
    │   └── utils/
    │       └── index.ts
    └── features/
        └── index.ts            # пустой экспорт для будущих фич
```

**Ключевые решения:**
- **TanStack Query** с `queryClient` провайдером на уровне приложения
- **API-клиент** — тонкая обёртка над `fetch`, использует переменную окружения `VITE_API_URL`
- **Генерация типов** — скрипт в `package.json` (`npm run generate:api`), запускается после старта бэкенда
- **Dev proxy** в Vite для проксирования `/api` на бэкенд (избегает CORS в dev)

### 4. Файлы конфигурации (8 файлов)

Все файлы создаются с **только структурой** (пустыми/заготовками), структура финальная.

#### 4.1 Каталог товаров (`catalog/products.yaml`)
```yaml
# Массив товаров
# Поля: id, name, category, base_buy_price_cents, base_sell_price_cents, base_demand_per_day, elasticity, perishable, substitutes[]
```

#### 4.2 Каталог поставщиков (`catalog/suppliers.yaml`)
```yaml
# Массив поставщиков
# Поля: id, name, profile (premium_fast/economy_slow/wholesale_bulk), lead_time_days, min_order_qty, price_modifier, volume_discount_tiers[]
```

#### 4.3 Каталог локаций (`catalog/locations.yaml`)
```yaml
# Массив локаций
# Поля: id, name, district_type, traffic_base, rent_cents_per_day, demand_modifiers (по категориям), nearby_store_ids[]
```

#### 4.4 Форматы точек (`catalog/store_formats.yaml`)
```yaml
# Объект с ключами: kiosk, shop, supermarket
# Поля: name, assortment_limit, capacity, traffic_multiplier, automation_level, daily_expenses_cents
```

#### 4.5 Навыки владельца (`catalog/owner_skills.yaml`)
```yaml
# Массив навыков
# Поля: id, name, levels[] (level, effects, price_cents)
```

#### 4.6 Сценарии старта (`catalog/start_scenarios.yaml`)
```yaml
# Массив сценариев
# Поля: id, name, location_id, product_ids[], starting_capital_cents
```

#### 4.7 Настройки личных расходов (`config/living_cost.yaml`)
```yaml
living_cost_cents: 5000
interval_days: 7
reputation_penalty_debt: 10
reputation_penalty_expense_miss: 15
```

#### 4.8 Настройки игры (`config/game.yaml`)
```yaml
# Дефолты из PLAN.md
seed: null  # null = случайный
adaptation_window_days: 7
withdrawal_expense_buffer_days: 7
automation_daily_budget_limit_cents: 50000
automation_max_order_qty: 100
```

### 5. Команды запуска (`justfile` и `Makefile`)

Оба файла содержат эквивалентные команды с учётом **fish shell**.

**Основные команды:**
- `just backend` / `make backend` — запуск бэкенда (uvicorn с reload)
- `just frontend` / `make frontend` — запуск фронтенда (vite dev server)
- `just dev` / `make dev` — запуск обоих (через concurrently или параллельно)
- `just install` / `make install` — установка зависимостей (pip + npm)
- `just test` / `make test` — запуск тестов бэкенда (pytest)
- `just lint` / `make lint` — линтинг (ruff check + ruff format)
- `just migrate` / `make migrate` — применение миграций Alembic
- `just generate-api` / `make generate-api` — генерация TS типов из OpenAPI
- `just clean` / `make clean` — очистка кэшей, виртуальных окружений, node_modules

**Fish shell особенность:**
```fish
# В justfile/Makefile команды активации venv:
source .venv/bin/activate.fish
```

### 6. Health Endpoint

**Бэкенд:** `GET /health` → `{"status": "ok", "version": "0.1.0"}`
- Роутер в `backend/app/api/routes/health.py`
- Проверка подключения к БД (опционально, для полноты)

**Фронтенд:** При загрузке делает запрос к `/health`, показывает статус подключения.

---

## Интерфейсы / Контракты

### 1. Health Check API

| Метод | Путь | Ответ (200) |
|-------|------|-------------|
| GET | `/health` | `{"status": "ok", "version": "string"}` |

### 2. OpenAPI Specification

- Автоматически генерируется FastAPI по адресу `/openapi.json`
- Используется фронтендом для генерации TypeScript типов
- Версионирование через заголовок `Accept: application/json` или путь

### 3. Конфиг-загрузчик (Backend)

Интерфейс `ConfigLoader`:
- `load_products() -> list[ProductConfig]`
- `load_suppliers() -> list[SupplierConfig]`
- `load_locations() -> list[LocationConfig]`
- `load_store_formats() -> StoreFormatsConfig`
- `load_owner_skills() -> list[OwnerSkillConfig]`
- `load_start_scenarios() -> list[StartScenarioConfig]`
- `load_living_cost() -> LivingCostConfig`
- `load_game_config() -> GameConfig`

Все модели — Pydantic v2, валидация при загрузке.

---

## Потоки данных

### 1. Запуск разработки

```
Developer → just dev
    ├── just backend → source .venv/bin/activate.fish && uvicorn app.main:app --reload
    └── just frontend → npm run dev (Vite dev server с proxy на /api)
```

### 2. Генерация API типов (Frontend)

```
Backend running on :8000
    → GET /openapi.json
    → openapi-typescript /orval → frontend/src/shared/api/generated/
    → npm run typecheck (проверка)
```

### 3. Health Check (Frontend → Backend)

```
Frontend (App.tsx mount)
    → fetch("/health")
    → Backend (FastAPI) → 200 OK {"status": "ok"}
    → Frontend обновляет UI: "Backend connected"
```

### 4. Конфигурация (Backend startup)

```
App startup (lifespan)
    → ConfigLoader.load_all()
    → Читает YAML из catalog/ и config/
    → Валидирует через Pydantic модели
    → Кэширует в памяти (singleton)
    → Доступно через dependency injection
```

---

## NFR (Нефункциональные требования)

| Требование | Детали |
|------------|--------|
| **Производительность** | `/health` < 50ms (нет БД запросов в MVP). Cold start бэкенда < 3s. |
| **Надёжность** | Бэкенд не падает при отсутствии конфигов (валидация с понятными ошибками). Фронтенд показывает ошибку подключения, не крашится. |
| **Воспроизводимость** | Одинаковые версии зависимостей (lock-файлы: `uv.lock` / `package-lock.json`). |
| **Детерминизм** | Seed в `config/game.yaml` для будущей симуляции (пока не используется). |
| **Развёртывание** | `just install` / `make install` подготавливает всё за одну команду. |
| **Разработка** | Hot reload: бэкенд (uvicorn --reload), фронтенд (Vite HMR). |
| **Линтинг** | `ruff check .` + `ruff format .` в CI. ESLint + Prettier для фронтенда. |
| **Тестирование** | `pytest` проходит без БД (моки/ин мемори SQLite для будущих тестов). |

---

## Риски и варианты

| Риск | Вероятность | Влияние | Митигация / Вариант |
|------|-------------|---------|---------------------|
| **Структура папок не совпадёт с архитектурой** | Средняя | Высокая | Открытый вопрос в PRD: "Какая точная структура папок репозитория ожидается?" — нужно уточнить перед созданием. Вариант: создать структуру как в §14 ARCHITECTURE.md, корректировать позже. |
| **Fish shell команды не работают в justfile/Makefile** | Низкая | Средняя | Протестировать `source .venv/bin/activate.fish` в обоих файлах. Вариант: документация для fish пользователей отдельно. |
| **Генерация TS типов из OpenAPI сломается** | Средняя | Средняя | Использовать проверенный инструмент (`orval` или `openapi-typescript-codegen`). Скрипт в package.json с fallback. |
| **Конфиги YAML имеют невалидную структуру** | Низкая | Высокая | Pydantic валидация при старте бэкенда — ранний фейл с понятной ошибкой. |
| **Vite proxy не работает для /api** | Низкая | Низкая | Настроить `server.proxy` в `vite.config.ts` на `http://localhost:8000`. |
| **Alembic не настроен для async SQLAlchemy** | Низкая | Средняя | Использовать официальный пример `alembic.ini` + `env.py` для async. |

**Ключевой архитектурный выбор (потенциальный ADR):**
- **ADR-001**: Async-first бэкенд (FastAPI + SQLAlchemy 2.x async) — подтверждён архитектурой.
- **ADR-002**: Репозиторий создаётся с нуля (не используется существующая заготовка) — подтверждено в PRD.
- **ADR-003**: Оба `justfile` и `Makefile` создаются — подтверждено в PRD.
- **ADR-004**: Конфиги — только структура на Этапе 0 — подтверждено в PRD.

---

## ADR ссылки

Пока нет созданных ADR. При необходимости будут созданы:
- `opc_docs/adr/001-async-backend.md`
- `opc_docs/adr/002-repo-from-scratch.md`
- `opc_docs/adr/003-both-justfile-makefile.md`
- `opc_docs/adr/004-configs-structure-only.md`

---

## Status

Status: PLAN_APPROVED