# План реализации: ядро (журнал, деньги, личный счёт)

**Ticket:** core
**Status:** PLAN_APPROVED

**Источники:**
- `opc_docs/prd/core.prd.md` — `Status: PRD_READY` (Этап 1 из `main_docs/PLAN.md`)
- `opc_docs/research/core.md`
- `main_docs/ARCHITECTURE.md` (§2 доменная модель, §3.4 инварианты, §10 хранение, §11 слои, §12 API-концепции)
- `main_docs/MECHANICS.md` (§2.3–2.5, §2.10)
- Конвенции: файл `conventions.md` в репозитории отсутствует; фактические конвенции проекта — `AGENTS.local.md`
  (комментарии/docstrings/логи на русском, async везде, `snake_case`/`PascalCase`, строгая обработка ошибок
  с конкретными исключениями и `logger.error(..., exc_info=True)`, деньги — `int64` копейки, запуск бэкенда
  из корня с `--app-dir backend`, статусные переходы артефактов).

> Кода в этом документе нет намеренно: только компоненты, границы, контракты и потоки.

---

## Обзор решения

Реализуется Этап 1 («самое важное ядро, от которого зависит всё») как набор сервисов поверх журнальной
модели БД, без фронтенда и без HTTP-команд проведения операций:

- 8 доменных моделей из PRD (`Game`, `Store`, `Product`, `StoreProduct`, `Operation`, `OperationLine`,
  `OwnerAccount`, `OwnerSkill`) + служебная `CacheAudit` (история изменений кэшей, подтверждена как необходимая).
- Единый `OperationService` — единственная точка изменения денег/остатков/кэшей. Реализует все 11 типов
  операций, запись в журнал + обновление кэшей + audit-записи в одной транзакции вызывающего.
- Средневзвешенная себестоимость на целых копейках (стоимость запаса хранится целиком, средняя цена —
  производная, не хранится): `cogs = round_half_up(value × qty / stock)`, при продаже всей партии
  `cogs = value` целиком.
- `ReconcileService` (`GET /games/{game_id}/reconcile`): 5 инвариантов по уточнённым формулам PRD §Ограничения
  с нулевым допуском + дополнительные проверки целостности той же кнопкой.
- `StateService` (`GET /games/{game_id}/state`): текущие кэши без пересчёта.
- `LivingCostService`: проверка и списание прожиточного минимума как сервис (HTTP advance — Этап 3).

**Принятые при планировании решения** (подтверждены командой, см. `opc_docs/adr/core.md`):
1. СУБД — SQLite WAL + Alembic с первой миграции в этом этапе; `aiosqlite` добавляется в зависимости.
2. HTTP-scope этапа — только `/state` и `/reconcile`; проведение операций только через сервисы из тестов.
3. Слои — инкрементно по ARCHITECTURE §11: `domain/` + `services/` + `db/` сейчас; `repositories/` и
   `simulation/` не создаются до появления реальной потребности (Этап 3).
4. Пятый инвариант — замкнутый баланс системы по уточнённым формулам PRD. Репутация в core — только поле
   `Store.reputation` со стартом 50; `ReputationEvent` и репутационная проверка — Этап 7 (см. ADR: расхождение
   с ARCHITECTURE §3.4/PLAN Этапа 1 разрешено в пользу уточнённых формул).
5. Audit log — отдельная append-only таблица `CacheAudit` в той же транзакции, что и операция.
6. Living cost — сервисный контракт без HTTP advance: нехватка возвращается типизированным результатом
   с вариантами действий; долг — только явным флагом вызывающего.

**Вне scope Этапа 1** (явно, чтобы tasklist их не тащил): `PurchaseOrder`/резервы/доставки (Этап 2),
движок дня и `advance` (Этап 3), прогрессия/`Game.stage` как хранимое или отдаваемое поле (Этап 4; в core
`stage` не хранится и в `/state` не возвращается), автоматизация (Этап 5), адаптация (Этап 6), события
репутации (Этап 7), полный API/пагинация/отчёты (Этап 8), фронтенд, каталоги YAML с данными, логика покупки
навыков (только хранение `OwnerSkill`), HTTP-эндпоинты создания игры (игру создают сервисы/фикстуры тестов).

---

## Компоненты и границы

### Целевая структура бэкенда (только добавляемые пакеты)

```
backend/app/
├── domain/                 # чистые правила, без I/O и без SQLAlchemy
│   ├── enums.py            # OperationType, OperationSource, StoreFormat, ExpensePolicyPreference
│   ├── money.py            # валидация сумм (int64, не bool), округление COGS целыми числами
│   ├── errors.py           # иерархия доменных ошибок с code/message/details
│   └── living_cost.py      # чистые функции: due-расчёт по (day, last_day, interval)
├── services/               # use cases; границы транзакций — у вызывающего (см. ниже)
│   ├── operation_service.py
│   ├── reconcile_service.py
│   ├── state_service.py
│   ├── living_cost_service.py
│   └── game_service.py     # фабрика новой игры (Game + Store + OwnerAccount), без HTTP
├── db/
│   ├── base.py             # существует
│   ├── session.py          # доработка: URL из env, WAL/FK/busy_timeout pragmas, dispose
│   └── models/             # все модели этапа + CacheAudit, экспорты в __init__.py
├── api/
│   ├── routes/health.py    # существует, не меняется
│   ├── routes/state.py     # GET /games/{game_id}/state
│   ├── routes/reconcile.py # GET /games/{game_id}/reconcile
│   └── schemas/            # state.py, reconcile.py, errors.py (единый формат ошибки)
└── config/
    ├── loader.py           # минимально: загрузка living_cost для фабрики игры
    └── models.py           # Pydantic-модель LivingCostConfig
backend/alembic/            # новая папка миграций + backend/alembic.ini
```

**Границы:**
- `domain/` не импортирует SQLAlchemy/FastAPI: только проверки сумм, COGS, due-расчёт, enum-ы, ошибки.
- Сервисы — единственные, кто пишет деньги/остатки: ни один роутер не меняет кэши напрямую
  (правило ARCHITECTURE §11). Роутеры `/state` и `/reconcile` только читают.
- `repositories/` не вводим: сервисы выполняют SQLAlchemy-запросы сами; слой появится, только если
  запросы начнут дублироваться между сервисами (Этап 2–3 — естественная точка пересмотра).
- Каталоги YAML (`catalog/`) и остальные конфиги, кроме `living_cost`, в этапе не загружаются:
  loader реализует только `LivingCostConfig`; `config/living_cost.yaml` заполняется дефолтами
  5000 / 7 / 10 / 15, `config/game.yaml` остаётся как есть (его поля понадобятся Этапам 3–6).
- Все комментарии, docstrings и лог-сообщения — на русском (конвенция AGENTS.local.md).

### Модель данных

Общие правила: все деньги — `Integer` (SQLite int64), никаких float для денег; суммы-копейки в именах
колонок суффиксом `_cents`; даты — игровой `day` (int), не wall-clock (колонка `created_at` — только
диагностика, в бизнес-логике не участвует); FK без каскадных удалений (журнал append-only, удалений в core нет).

| Модель | Ключевые поля | Заметки |
|--------|--------------|---------|
| `Game` | `id`, `day` (старт 1), `rng_seed` (nullable-до-Этапа-3), `living_cost_cents` (дефолт 5000), `living_cost_interval_days` (дефолт 7), `last_living_cost_day` (nullable; у новой игры 0 → первое списание в день 7), `expense_policy_preference` (enum, дефолт `debt`) | `stage` сознательно не храним (Этап 4) |
| `Store` | `id`, `game_id` FK, `name`, `location_code` (nullable строка — ключ каталога локаций; таблицы Location в core нет, FK на несуществующую таблицу не ставим), `format` (enum kiosk/shop/supermarket, дефолт kiosk), `cash_cents` — КЭШ, `reserved_cents` — КЭШ (в core всегда 0; поле введено сейчас, чтобы Этап 2 не начинал со схемы — резервная логика Этапа 2), `capacity` (nullable int; null = без ограничения в core), `reputation` (дефолт 50, проверка 0..100) | Доступно = `cash_cents − reserved_cents` |
| `Product` | `id`, `code` (unique), `name`, `category`, `base_buy_price_cents`/`base_sell_price_cents` (nullable), `base_demand_per_day` (float, не деньги), `elasticity` (float), `perishable` (bool), `is_active` (bool) | Минимум для операций core; каталог YAML в БД не импортируем |
| `StoreProduct` | surrogate `id` + unique(`store_id`,`product_id`), `quantity` — КЭШ остатка, `inventory_value_cents` — КЭШ стоимости запаса целыми копейками, `sell_price_cents` (nullable), `low_stock_threshold` (дефолт 0) | `avg_buy_price` НЕ хранится: выводится как `value/stock` при отдаче в `/state` (округление half-up, при stock=0 — 0) |
| `OwnerAccount` | `id`, `game_id` FK unique (1:1), `balance_cents` — КЭШ (может быть отрицательным только через долговое списание living cost) | `withdrawn_total` не хранится — производная из журнала при сверке |
| `OwnerSkill` | `id`, `game_id` FK, `skill_id` (str-код), `level` (≥0), unique(`game_id`,`skill_id`) | Только хранение; покупка/эффекты — позже |
| `Operation` | `id` (автоинкремент = хронология журнала), `game_id` FK, `day` (снимок `Game.day` в момент проведения), `type` (11 значений), `store_id` FK nullable (основная точка; null только у чисто личных операций), `counterparty_store_id` FK nullable + `counterparty_cash_delta_cents` (только `internal_transfer`), `store_cash_delta_cents`, `store_cash_after_cents` (снимок кассы основной точки после), `owner_delta_cents`, `owner_cash_after_cents` (снимки владельца; заполняются всегда — у операций без владельца дельта 0, after = текущий баланс), `comment` nullable, `source` (manual/simulation/automation/order/system), `reversed_op_id` FK на `Operation` nullable (unique — одно сторно на оригинал) | Append-only: UPDATE/DELETE запрещены на уровне сервисов |
| `OperationLine` | `id`, `operation_id` FK, `store_id` FK (строка относится к точке строки; у обычных операций = точке заголовка, у `transfer` — точке строки: источник/назначение), `product_id` FK, `qty_delta` (со знаком), `unit_price_cents` (≥0; у transfer — 0), `total_cents` (правила по типам — ниже), `cogs_cents` (только sale: ≥0; возвратное сторно sale: <0; прочие: 0), `value_delta_cents` (со знаком), `qty_after`, `inventory_value_after_cents` (снимки кэшей пары после строки) | Дубли (store,product) внутри одной команды запрещены валидатором |
| `CacheAudit` | `id`, `operation_id` FK, `game_id`, `store_id` nullable, `product_id` nullable, `entity` (store_cash/owner_balance/stock/inventory_value), `before_cents`/`delta_cents`/`after_cents` (для stock — в штуках), `day` | По строке на каждое изменение кэша, в той же транзакции; источник истины — журнал, audit — читаемая история |

Индексы: `Operation(game_id, day)`, `Operation(game_id, type)`, `Operation(store_id, day)`,
`OperationLine(operation_id)`, `OperationLine(store_id, product_id, operation_id)` (цепочка stock_after),
unique: `StoreProduct(store_id, product_id)`, `OwnerAccount.game_id`, `Operation.reversed_op_id`,
`Product.code`. Остальные будущие индексы ARCHITECTURE §10 (`product_id` в operation) — Этап 8.

### OperationService

Публичные методы — по одному на тип операции (команды с положительными величинами на входе: `amount_cents`,
`qty`, `unit_price_cents`; знаки дельт сервис выставляет сам и хранит уже подписанными):

| Метод | Заголовок: касса/владелец | Строки | Ключевые проверки |
|-------|---------------------------|--------|-------------------|
| `capital_in(..., amount)` | store +amount | нет | сумма ≥ 1 |
| `supply(..., lines[(product, qty, unit_price)])` | store −Σtotal | qty+, value_delta=+total | касса ≥ Σtotal; вместимость; total строки = qty×price |
| `sale(..., lines[(product, qty, unit_price)])` | store +Σtotal | qty−, value_delta=−cogs, cogs по средней | остаток ≥ qty по каждой строке; цена ≥ 1 |
| `expense(..., amount, allow_overdraft=False)` | store −amount | нет | при `allow_overdraft=False` касса ≥ amount (флаг — для будущей политики долга Этапа 3) |
| `withdrawal(..., amount)` | store −amount, owner +amount (парность) | нет | касса ≥ amount (буфер/резерв — Этап 2) |
| `owner_investment(..., amount)` | store +amount, owner −amount | нет | owner ≥ amount |
| `personal_expense(..., amount, allow_debt=False)` | owner −amount | нет | owner ≥ amount, если не разрешён долг |
| `investment(..., from_store, from_owner)` | store −from_store, owner −from_owner | нет | сумма ≥ 1, каждое слагаемое ≥ 0, не оба 0; балансы достаточны |
| `transfer(..., lines[(product, qty)] из store_id в dest_store_id)` | без денег | пары строк: источник qty−/value−, назначение qty+/value+ (value движется одним рассчитанным значением) | остаток источника; вместимость назначения |
| `internal_transfer(..., amount, dest_store_id)` | store −amount, counterparty +amount | нет | касса источника ≥ amount; source ≠ dest |
| `storno(..., original_operation_id)` | точное зеркало оригинала (включая counterparty) | зеркальные строки (у сторно продажи cogs отрицателен) | оригинал существует и принадлежит игре; не сторонирован ранее; оригинал — не сторно; результат не уводит stock/value в минус |

Внутренняя схема каждого метода (один приватный конвейер проведения): загрузить агрегаты
(Game → OwnerAccount → точки по возрастанию id → StoreProduct по возрастанию product_id; детерминированный
порядок — защита от взаимных блокировок при будущем росте) → доменная валидация → рассчитать дельты
и построчные снимки `*_after` → применить к кэшам → записать Operation/OperationLine → записать CacheAudit →
`flush`. **Коммит/откат — граница вызывающего**: сервис никогда не коммитит сам (тесты откатывают фикстуру,
будущие роутеры Этапа 8 откроют транзакцию вокруг вызова). Атомарность «журнал + кэши + audit в одной
транзакции» при этом сохраняется.

Правила строк: дубли (store, product) в одной команде отклоняются; отсутствующая пара StoreProduct
создаётся с нулями для supply/назначения transfer и считается пустой (отказ) для sale/источника transfer;
себестоимость продажи считается по состоянию кэша на момент строки;
`total_cents`: supply — qty×price, sale — qty×price (выручка), transfer — 0, сторно — отрицание оригинала, `cogs_cents` — по таблице выше.

Общие валидации домена: сумма операции ≥ 1 копейки (PRD); все входные суммы/цены — `int` (bool отклоняется,
потому что bool есть int в Python) в диапазоне int64; qty ≥ 1 на входе; день операции всегда = текущий
`Game.day` (команды день не принимают: продвижение дня меняет его до вызова — Этап 3); ошибки — доменные
исключения с `code/message/details` и числами (например, «Нужно X, доступно Y»), как требует единый
формат ошибок ARCHITECTURE §12.

### ReconcileService

Чистая функция чтения по (session, game_id) → отчёт `{ok, discrepancies[], checks[]}`.
Расхождение — запись `(invariant, key{store_id, product_id?}, cache_value, journal_value, diff)`;
пустой список расхождений = всё сходится. Пять инвариантов строго по PRD §Ограничения (допуск 0;
сторно — обычная операция с обратными знаками; начальный капитал — операция, в формулах констант нет):

1. Касса: `Store.cash_cents = Σ store_cash_delta` по операциям точки + `Σ counterparty_cash_delta`
   по операциям, где точка — контрагент.
2. Остаток: `StoreProduct.quantity = Σ qty_delta` по паре; отдельно `quantity ≥ 0` и цепочка
   `qty_after`/`inventory_value_after` пересчитывается в хронологическом порядке (по id операций).
3. Стоимость запаса: `inventory_value_cents = Σ value_delta_cents` по паре.
4. Владелец: `balance_cents = Σ owner_delta`; плюс проверка парности withdrawal/owner_investment.
5. Замкнутый баланс: `Σ store.cash + owner.balance = Σ по всем операциям (store_delta + counterparty_delta + owner_delta)`
   (нейтральные типы withdrawal/owner_investment/internal_transfer дают 0 автоматически; сторно —
   зеркальный вклад своей операции). Отдельно проверяется, что у каждого internal_transfer сумма дельт = 0.

Дополнительные проверки той же кнопкой (не входят в пятёрку): целостность операции
(`Σ line.total` согласуется с дельтой заголовка по типу; сторно — с зеркалом оригинала),
`reserved_cents ≥ 0` (полная резервная проверка — Этап 2, когда появятся заказы),
reserve-invariance в core тривиальна. Репутация в сверку core не входит (Этап 7).

Реализация — агрегаты SQL `SUM/GROUP BY`, не построчный Python-обход журнала; исключение — проверка
цепочки `*_after`, которая идёт упорядоченным проходом по строкам (для одного игрока приемлемо;
оптимизация — только если замер покажет проблему).

### StateService

Читает только кэши (без пересчёта из журнала): игра (day, living cost: сумма/интервал/день последнего
списания/сколько дней до следующего/признак «пора платить»/нехватка по сравнению с
`owner + Σ available`), владелец (баланс, производные `withdrawn_total`, признак долга `balance < 0`),
точки (касса/резерв/доступно/репутация), остатки пар (quantity, inventory_value, производная средняя цена),
навыки. `stage`, in_transit и заказы в core отсутствуют как сущности.

### LivingCostService

`check_and_charge(session, game_id, allow_debt=False)` по чистому due-расчёту из `domain/living_cost.py`
(пора, если `day − last_living_cost_day ≥ interval_days` при непустом last; новая игра: last=0, day=1 →
первое списание в день 7):
- не пора → результат `not_due`, ничего не пишет;
- пора и owner ≥ суммы → проводит `personal_expense` через OperationService, обновляет
  `Game.last_living_cost_day = day` в той же транзакции, результат `charged`;
- пора, owner < суммы, но `owner + Σ available ≥ суммы` → результат `blocked` с нехваткой по владельцу
  и вариантами (`withdraw_from_store`, `take_debt`); журнал не трогается, `last_*` не сдвигается
  (вызывающий может вывести деньги и повторить);
- суммарно не хватает → `blocked` с суммарной нехваткой; при явном `allow_debt=True` — долговое
  `personal_expense` (owner уходит в минус), результат `charged_debt` (штраф репутации −10 — только
  поле результата в core; применять его будет Этап 7).

HTTP advance/409-модалки (`POST /games/{id}/advance*`) — Этап 3/8, здесь не делаем.

### GameFactory, конфигурация, БД-инфраструктура

- `GameFactory.create_game(...)`: создаёт Game (дефолты living cost — из заполненного
  `config/living_cost.yaml` через loader, с явными параметрами-override для тестов) + один Store
  (kiosk, касса 0, репутация 50) + OwnerAccount. Используется тестами; HTTP-роута в core нет.
- `db/session.py`: URL из env `DATABASE_URL` (дефолт — SQLite-файл в корне рабочего каталога);
  на connecting-событии: `journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`;
  `init_db` вызывается из lifespan в `main.py`, dispose — при завершении. `/health` от БД не зависит
  (существующий тест без БД продолжает работать).
- Зависимость `aiosqlite` добавляется в основные зависимости `pyproject.toml` (нужна рантайму, не только тестам).
- Alembic: `backend/alembic/` + `backend/alembic.ini` (async-окружение по официальному шаблону,
  `target_metadata` — из `Base.metadata` после импорта моделей), первая миграция = вся схема core;
  команды `just migrate`/`make migrate` переводятся на конфиг в `backend/`.
  Проверка приёмки — upgrade на пустой БД и downgrade base (в QA, не в unit-тестах).

---

## Интерфейсы и потоки данных

### Сервисные контракты (внутренние)

| Интерфейс | Вход | Выход / эффект |
|-----------|------|----------------|
| `OperationService.<тип>(session, game_id, store_id?, ...)` | положительные суммы/qty/цены; сторно — id оригинала | созданная `Operation` со строками и снимками; кэши и CacheAudit обновлены в транзакции вызывающего |
| `LivingCostService.check_and_charge(session, game_id, allow_debt=False)` | — | результат: `not_due` / `charged` / `charged_debt` / `blocked{shortage_owner, shortage_total, options[]}` |
| `ReconcileService.reconcile(session, game_id)` | — | отчёт: `ok`, список расхождений пятёрки, доп. проверки |
| `StateService.get_state(session, game_id)` | — | снимок кэшей (см. выше) |
| `GameFactory.create_game(session, ...)` | параметры старта/override | id игры, точки, владельца |

### HTTP-контракты (единственные в этапе)

| Метод | Путь | Успех | Ошибки |
|-------|------|-------|--------|
| GET | `/games/{game_id}/state` | 200: day, living_cost{...}, owner{balance_cents, withdrawn_total_cents, in_debt}, stores[], store_products[], owner_skills[] | 404 `GAME_NOT_FOUND` |
| GET | `/games/{game_id}/reconcile` | 200 всегда при существующей игре: расхождения = данные отчёта, не ошибка (`ok=false` допустим) | 404 `GAME_NOT_FOUND` |
| GET | `/health` | без изменений | — |

Единый формат ошибки (ARCHITECTURE §12): `{code, message, details{...}}`; деньги в responses — только
`_cents` целыми. Доменная ошибка сервиса в HTTP-слое не появляется в core (команд проведения через HTTP нет).

### Потоки

1. **Проведение операции** (тесты/будущая симуляция): вызывающий открывает транзакцию → `OperationService.*`
   → валидация по кэшам → запись журнала+строк → обновление кэшей → CacheAudit → commit у вызывающего;
   при доменной ошибке — ничего не записано (откат вызывающего), вызывающий видит ошибку с числами.
2. **Сверка**: `GET /reconcile` → агрегаты журнала vs кэши → отчёт; кэши/журнал не меняются.
3. **Состояние**: `GET /state` → только кэши + производные (средняя цена, withdrawn_total, due-статус).
4. **Living cost**: вызывающий (Этап 3 — движок дня) → `check_and_charge` → при успехе та же транзакция
   проводит `personal_expense` и двигает `last_living_cost_day`; при нехватке — результат `blocked`,
   ход игры вызывающий решает (вывод → повтор, или `allow_debt=True`).
5. **Запуск**: `just backend` из корня → lifespan: `init_db(URL)` → миграции применяются отдельно
   (`just migrate`); в тестах — временная файловая SQLite (WAL-pragmas те же), `create_all` по моделям,
   сессия на тест, после — откат/удаление.

---

## NFR и ограничения

- **Целостность денег:** только int64-копейки; float для денег запрещён (проверка на bool и выход за int64 —
  доменная ошибка); себестоимость продажи фиксируется в строке и прошлые строки не меняются.
- **Append-only:** журнал и CacheAudit не обновляются и не удаляются; исправления — только `storno`;
  прямое изменение кэшей вне OperationService запрещено границей слоёв (ревью + тесты сверки это ловят).
- **Транзакционность:** журнал + кэши + audit — одна транзакция вызывающего; сервис флешит, не коммитит.
- **Конкурентность:** одиночная игра, SQLite WAL + один писатель; конкурентные HTTP-записи — забота Этапа 8
  (в core тесты последовательны). `busy_timeout` смягчает редкие конфликты писателей.
- **Производительность:** сверка — SQL-агрегаты; цепочка `*_after` — один упорядоченный проход.
  Цель полного прогона property-тестов — секунды, не минуты (короткие последовательности, временная БД на пример).
- **Ошибки и логи (AGENTS.local.md):** конкретные исключения, не «проглатывать»; неожиданное — лог на русском
  с `exc_info=True` на границе сервиса/роутера и 500 с code; доменные отказы — с цифрами в `details`.
- **Стиль:** комментарии/docstrings/логи на русском; async I/O; имена по конвенции; запуск — из корня
  с `--app-dir backend`; после правок — `ruff check backend/`, тесты — `just test`.
- **Ограничения окружения:** `alembic`/aiosqlite отсутствуют — добавляем в этом этапе; `conftest` сейчас
  без БД — переписывается под async-фикстуры на временной SQLite.

---

## Риски и варианты

| Риск / развилка | Влияние | Решение в плане | Альтернатива (отклонена) и почему |
|-----------------|---------|-----------------|-----------------------------------|
| Расхождение журнала и кэшей при ошибке в одной транзакции | Высокое | Единый конвейер записи; сверка — SQL-агрегаты; property-тесты случайных последовательностей → 0 расхождений | Довериться кэшам без журнала — противоречит главному принципу архитектуры |
| Округление COGS накапливает ошибку | Среднее | Стоимость запаса — целое; `cogs` целочисленный half-up; продажа всей партии забирает value целиком; средняя цена не хранится | Хранить среднюю цену float/копейками — дрейф округления, расхождение инвентаря |
| Инвариант репутации из ARCHITECTURE §3.4 против уточнённой пятёрки PRD | Среднее | Пятёрка по PRD; репутация — поле без событий до Этапа 7; расхождение зафиксировано в ADR | Реализовать ReputationEvent сейчас — тянет Этап 7 в core, а формулы PRD уточнены позже архитектуры |
| Сторно поставки после продажи товара уводит остаток в минус | Среднее | Сторно валидирует неотрицательность результата; сначала отменяется продажа | Разрешать минус остатка — ломает инвариант №2 |
| Двойная запись истории (журнал `*_after` + CacheAudit) | Низкое | Audit — удобная проекция для UI/диагностики; источник истины только журнал; сверка идёт по журналу | Только `*_after` — запрос истории одного кэша превращается в ручной проход журнала (команда подтвердила отдельную таблицу) |
| Граница транзакции у вызывающего запутает будущие роутеры | Среднее | Контракт явный: сервис флешит, коммитит вызывающий; задокументирован здесь и в ADR | Сервис коммитит сам — ломает откат в тестах и будущий пакетный режим «день в одной транзакции» (Этап 3) |
| `transfer`/`internal_transfer` не влезают в схему «один store_id в заголовке» | Среднее | `OperationLine.store_id` у строки + `counterparty_*` у заголовка; формулы сверки обобщены | Два связанных Operation — рвётся атомарность и ид сторно |
| Полный каркас слоёв сейчас (\_\_repositories/\_\_simulation) | Низкое | Инкрементно: только нужные пакеты; точка пересмотра — Этапы 2–3 | Полный каркас — пустые абстракции без потребителей |
| Alembic async для SQLite | Низкое | Официальное async-окружение; приёмка — upgrade/downgrade на временной БД в QA | `create_all` навсегда — нет управляемой эволюции схемы при Этапах 2–7 |
| Living cost с несколькими точками: чья касса в проверке | Среднее | Проверка по сумме `owner + Σ available` всех точек; списание — только с owner (при нехватке — blocked до вывода/долга) | Проверка по одной точке — неоднозначно при сети; авто-перевод из кассы в операцию не закладываем (вывод — явная операция) |

**Критерии готовности этапа** (приёмка для tasklist): все 8 моделей + CacheAudit и initial-миграция;
все 11 типов операций проходят unit-проверки включая отказы без записи; COGS покрыт граничными тестами
(частичная продажа, округление .5 вверх, продажа последней единицы); полный цикл
capital→supply→sale→withdrawal/investment→personal_expense→сверка=0; property-тест Hypothesis
(случайные валидные и невалидные попытки → сверка 0 расхождений); living cost — все четыре исхода;
`/state` и `/reconcile` через TestClient включая 404; `just test` и `ruff` зелёные, `/health` не сломан.

---

## ADR ссылки

- `opc_docs/adr/core.md` — ADR тикета core: SQLite WAL + Alembic, инкрементные слои, журнал + CacheAudit
  как источник истины, целочисленная стоимость запаса/COGS, минимальная пятёрка инвариантов вместо
  репутационной из ARCHITECTURE §3.4, граница транзакции у вызывающего, HTTP-scope только state/reconcile.

## Status

Status: PLAN_APPROVED
