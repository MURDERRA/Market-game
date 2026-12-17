# Research: тикет `operation-service-refactor`

**Активный тикет:** `operation-service-refactor` (подтверждено в `opc_docs/.active_ticket`)
**PRD:** `opc_docs/prd/operation-service-refactor.prd.md` — `Status: PRD_READY`
**Идея:** `opc_docs/ideas/operation-service-refactor.md` (тип REFACTOR, источник CODE_REVIEW, приоритет HIGH, статус CAPTURED)

---

## Связанные модули и сервисы

| Путь | Назначение | Состояние |
|------|-----------|-----------|
| `backend/app/services/operation_service.py` | `OperationService` — единая точка изменения денег, остатков и кэшей. Содержит `execute_op` (~550 строк) и 11 публичных методов типов операций. | **Горячая точка (hotspot)** — рефакторинг затрагивает этот файл в первую очередь |
| `backend/app/services/__init__.py` | Пакет сервисов | Существует, пустой init |
| `backend/tests/test_operations.py` | 30+ тестов по типам операций (защитный контур рефакторинга) | Существует, 1698 строк |
| `backend/tests/conftest.py` | async-фикстуры (два магазина для transfer-тестов) | Существует, 103 строки |
| `backend/app/db/models/` | Модели БД (Game, Store, Product, StoreProduct, Operation, OperationLine, OwnerAccount, CacheAudit и др.) | Существуют, используются сервисом |
| `backend/app/domain/errors.py` | Доменные ошибки (InsufficientStockError, InsufficientStoreCashError, и др.) | Существуют, выбрасываются сервисом |

---

## Существующие эндпоинты и сущности

### Эндпоинты

| Метод | Путь | Описание | Статус |
|-------|------|----------|--------|
| `GET` | `/health` | Health check | Работает |

Операции вызываются через публичные методы `OperationService` (не через HTTP-роуты на этом этапе — фронт отсутствует, проверка только через тесты и API).

### Сущности БД (используются `operation_service.py`)

| Сущность | Ключевые поля | Используется в |
|----------|--------------|----------------|
| `Game` | `id`, `day`, `last_living_cost_day`, `living_cost_interval_days` | execute_op, storno, personal_expense |
| `Store` | `id`, `game_id`, `cash_cents` | execute_op, storno |
| `OwnerAccount` | `id`, `game_id`, `balance_cents` | execute_op, storno |
| `Product` | `id`, `game_id` | execute_op (валидация принадлежности к игре) |
| `StoreProduct` | `id`, `store_id`, `product_id`, `quantity`, `inventory_value_cents` | execute_op (SUPPLY, SALE, TRANSFER) |
| `Operation` | `id`, `game_id`, `day`, `type`, `store_id`, `counterparty_store_id`, `store_cash_delta_cents`, `owner_delta_cents`, `reversed_op_id` | execute_op (_write_operation), storno |
| `OperationLine` | `id`, `operation_id`, `store_id`, `product_id`, `qty_delta`, `value_delta_cents`, `cogs_cents`, `qty_after`, `inventory_value_after_cents` | execute_op (_write_operation_line), storno |
| `CacheAudit` | `id`, `operation_id`, `game_id`, `store_id`, `product_id`, `entity`, `before_cents`, `delta_cents`, `after_cents`, `day` | execute_op (_write_cache_audit) |

### Типы операций (11)

`capital_in`, `supply`, `sale`, `expense`, `withdrawal`, `owner_investment`, `personal_expense`, `investment`, `transfer`, `storno`, `internal_transfer`.

---

## Зависимости и конфиги

### Python зависимости (`pyproject.toml`)

- `fastapi>=0.115,<1.0`
- `sqlalchemy[asyncio]>=2.0,<3.0`
- `alembic>=1.13,<2.0`
- `pytest>=8.0,<9.0`, `pytest-asyncio>=0.24,<1.0`, `hypothesis>=6.100,<7.0`
- `ruff>=0.8,<1.0`

### Инфраструктура

- SQLite (WAL mode) — один файл = сохранение
- ORM: SQLAlchemy 2.x async
- Миграции: Alembic
- Бэкенд запускается из корня: `uvicorn app.main:app --reload --app-dir backend` (порт 8000)
- Тесты запускаются из `backend/` или `just test`

---

## Hotspot-аудит (затрагиваемые существующие модули)

### 1. `backend/app/services/operation_service.py` — ГЛАВНЫЙ HOTSPOT

**Размер файла:** 1405 строк (59 315 байт)

**Самые длинные функции:**

| Функция | start_row | Приблизительные строки | Характер |
|---------|-----------|----------------------|----------|
| `execute_op` | 283 | ~550 (283–832) | Центральный метод, диспетчер всех 11 типов операций |
| `storno` | 1157 | ~250 (1157–1405+) | Зеркальная отмена операции, собственная валидация и запись |
| `personal_expense` | 971 | ~90 (971–1060) | Living cost due-расчёт с 4 исходами |
| `_load_aggregates` | 100 | ~60 (100–158) | Загрузка агрегатов с защитой от взаимных блокировок |
| `owner_investment` | 944 | ~30 (944–970) | Публичная обёртка |

**Точки диспетчеризации по типам операций (внутри `execute_op`):**

1. **if/elif по `op_type` для расчёта дельт заголовка** (строки 355–383) — 8 вариантов:
   - `CAPITAL_IN`, `WITHDRAWAL`, `OWNER_INVESTMENT`, `INVESTMENT`, `EXPENSE`, `INTERNAL_TRANSFER`, `TRANSFER`, `PERSONAL_EXPENSE`

2. **Валидация `TRANSFER`** (строки 417–426) — `dest_store_id` обязателен, не равен `store_id`

3. **Валидация `INTERNAL_TRANSFER`** (строки 429–437) — `counterparty_store_id` обязателен, не равен `store_id`

4. **Валидация остатка источника `SALE`** (строки 495–498) — внутри цикла строк

5. **Валидация остатка источника `TRANSFER`** (строки 501–504) — внутри цикла строк

6. **Расчёт cash_delta `SUPPLY`/`SALE`** (строки 507–512) — после цикла валидации строк

7. **Специальный случай `TRANSFER` внутри цикла строк** (строки 600–742) — пишет ДВЕ строки (источник + назначение), `continue` пропускает общую логику SUPPLY/SALE

8. **Общая логика строк `SUPPLY`/`SALE`** (строки 744–822) —包括 COGS расчёт для SALE (строки 761–773)

9. **CacheAudit для `TRANSFER`** (строки 690–740) — 4 записи (STOCK + INVENTORY_VALUE для источника и назначения)

10. **CacheAudit для `SUPPLY`/`SALE`** (строки 798–822) — 2 записи (STOCK + INVENTORY_VALUE)

**Число вариантов диспетчеризации:** 11 типов операций, из них 7 с amount-дельтами (block #1), 2 с линиями (SUPPLY, SALE), 1 с двумя парами строк (TRANSFER), 1 без денег и без строк (в контексте amount-блока), storno — отдельный метод.

**Существующие спецслучаи в общих циклах:**

- `TRANSFER` — классический спецслучай внутри общего цикла строк (строки 600–742): разворачивает входные строки в пары черновиков (источник с отрицательными дельтами, назначение с положительными, value_delta от средней цены закупки источника), пишет две строки операции вместо одной, `continue` на строке 742 пропускает общую логику SUPPLY/SALE.
- `SALE` — COGS расчёт внутри цикла строк (строки 761–773): `round_half_up(value × qty / stock)`, при продаже последней единицы `cogs = value` целиком.
- `INTERNAL_TRANSFER` — counterparty-store кэш обновляется отдельно после основного блока (строки 578–592), вне общего цикла строк.

**Churn по `git log`:**

| Файл | Количество коммитов (все ветки) | Последние коммиты |
|------|-------------------------------|-------------------|
| `backend/app/services/operation_service.py` | 7 | `c929f82` (internal_transfer + storno), `c30e1eb` (investment), `ca45cc5` (personal_expense), `d97ad70` (owner_investment), `8b73fc3` (sale + COGS), `dc18c41` (expense), `d89469a` (скелет + capital_in) |

Все 7 коммитов — это постепенное наращивание типов операций в одном теле `execute_op`. Каждый новый тип добавлял ветвление в if/elif цепочки и спецслучаи в общий цикл. Это подтверждает проблему «растущей простыни» и растущий blast radius регрессий.

### 2. `backend/tests/test_operations.py` — защитный контур

**Размер файла:** 1698 строк

**Churn:** 8 коммитов (все ветки). Тесты добавлялись параллельно с операциями в `core`.

**Роль в рефакторинге:** все тесты должны остаться зелёными без изменения ожиданий (кроме, возможно, импортов/организации). Это основной критерий приёмочности рефакторинга.

### 3. `backend/tests/conftest.py` — фикстуры

**Размер файла:** 103 строки

**Churn:** 4 коммита.

---

## Бюджет сложности (conventions)

**Файл конвенций с бюджетом размера функции не найден.** В `AGENTS.local.md` описаны стиль кода, обработка ошибок, логирование, статусы артефактов, но нет жёсткого лимита на длину функции или файл.

- `execute_op` — ~550 строк, превышает любой разумный неформализованный лимит (обычно 50–100 строк на функцию).
- `storno` — ~250 строк, тоже крупный метод со своей валидацией и записью.

**Открытый вопрос для planner:** зафиксировать бюджет размера функции/файла в конвенциях до начала реализации, чтобы иметь объекттивный критерий «горячей точки» после рефакторинга.

---

## Риски и предположения

### Риски

1. **Зависимость от защитного контура `core`:** тесты в `backend/tests/test_operations.py` (включая #12 `internal_transfer` и #13 `storno`) должны остаться зелёными без изменения ожиданий. Прерывание `core` должно быть зафиксировано в `opc_docs/tasklist/core.md`, чтобы после рефакторинга продолжить с задачи #14 (`ReconcileService`) без потери контекста.

2. **Точная форма `PostingPlan`:** неизвестность снимается кодом и тестами `core` (оба типа `internal_transfer` и `storno` уже реализованы), но дизайн плана нужен в виде отдельного spike перед реализацией.

3. **Тихие регрессии при переносе:** порядок `flush`, снимки `*_after`, содержимое `CacheAudit` могут измениться. Лечится переносом по одному типу с прогоном тестов после каждого шага и запретом «заодно улучшить» что-либо ещё.

4. **Риск изменения поведения `TRANSFER`:** спецслучай с парами строк источник/назначение и `value_delta` от средней цены источника должен сохраниться идентично.

5. **Размер `storno` (~250 строк):** сам по себе крупный метод, может потребовать отдельного выделения в планировщик/исполнитель в рамках этого же тикета.

### Предположения

- Публичные сигнатуры всех 11 методов типов операций не меняются.
- Граница транзакции остаётся у вызывающего (сервис только флашит, не коммитит).
- Коды ошибок (`INSUFFICIENT_STOCK`, `INSUFFICIENT_STORE_CASH`, `INSUFFICIENT_OWNER_BALANCE`, `INVALID_AMOUNT` и др.) не меняются.
- Формат журнала и `CacheAudit` не меняются.
- Деньги остаются `int64` в копейках.

### Открытые вопросы (для planner)

1. Нужен ли отдельный spike на дизайн `PostingPlan` перед началом реализации? (PRD указывает «завести отдельный spike» — требует подтверждения ресурсов.)
2. Нужно ли обновить `opc_docs/tasklist/core.md` для фиксации точки прерывания `core` перед задачей #14 и продолжения после рефакторинга? (PRD указывает «да» — требует действия.)
3. Зафиксировать бюджет размера функции/файла в конвенциях (в настоящее время не задан).

---

## Готовность к планированию

PRD имеет статус `PRD_READY`. Research собран. Hotspot-аудит показывает одну доминирующую горячую точку — `operation_service.py` с методом `execute_op` (~550 строк) и 7 коммитами churn. Шов рефакторинга должен проходить между планировщиками (чистая математика, без БД) и исполнителем (единственное место записи: `Operation` + `OperationLine` + кэши + `CacheAudit` + `flush`).
