# Чек-лист реализации: core (Этап 1)

**Ticket:** core  
**Status:** TASKLIST_READY

---

## Обзор

Чек-лист декомпозирован из `opc_docs/plan/core.md` и подтвержден в `opc_docs/adr/core.md`. Задачи мелкие (1–2 ч), с acceptance-критериями и ссылками на файлы. После выполнения всех пунктов проставить `Status: TASKLIST_READY` и перейти к этапу реализации.

---

## Задачи

- [x] **1. Модели БД и initial-миграция**
  - **Ссылки:** `opc_docs/plan/core.md` — Модель данных; `opc_docs/adr/core.md` — решение про SQLite WAL + Alembic
  - **Acceptance:** Созданы SQLAlchemy-модели во `backend/app/db/models/` (Game, Store, Product, StoreProduct, Operation, OperationLine, OwnerAccount, OwnerSkill, CacheAudit). В `backend/alembic/versions/` есть initial-миграция, создающая всю схему core на пустой БД. Команда `just migrate` применяетMigration, `just migrate --rollback` возвращает базу base. Все NOT NULL и FK заданы согласно ER-диаграмме.

- [x] **2. OperationService — скелет и транзакционность**
  - **Ссылки:** `opc_docs/plan/core.md` — OperationService; `opc_docs/adr/core.md` — граница транзакции у вызывающего
  - **Acceptance:** Реализован класс `OperationService` во `backend/app/services/operation_service.py` с методом `execute_op(type, **kwargs)`, открывающим сессию, валидирующим и записывающим Operation+OperationLine+CacheAudit. Сервис **не коммитит** — коммит оставляет вызывающий (тест/роутер). В metod `execute_op` доменные валидации выбросят исключения с `code/message/details` при неверных входных данных.

- [x] **3. Operation: capital_in**
  - **Ссылки:** `opc_docs/plan/core.md` — Таблица операций
  - **Acceptance:** Метод `service.capital_in(session, game_id, amount)` записывает Operation type=capital_in с дельтами store=+amount, owner=0. Сумма amount ≥ 1 копейки (domain error иначе). При успехе кэш store.cash_cents прибавляется на amount. Unit-тест: Happy path + tentativa с amount=0 → ошибка.

- [x] **4. Operation: supply** (завершена, ruff чист, все тесты проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — Таблица операций
  - **Acceptance:** Метод `service.supply(session, game_id, store_id, lines)` принимает список (product_id, qty, unit_price_cents). Валидирует: product существует, StoreProduct.quantity + резерв ≥ qty для каждой строки, total_cents = qty × unit_price_cents. Обновляет: StoreProduct.quantity += Σqty_delta, StoreProduct.inventory_value_cents += Σtotal_cents. Unit-тест: полная поставка + попытка превысить вместимость → ошибка.

- [x] **5. Operation: sale с COGS** (завершена, ruff чист, все 12 тестов проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — OperationService; `opc_docs/prd/core.prd.md` — Стоимость запаса, COGS
  - **Acceptance:** Метод `service.sale(session, game_id, store_id, lines)` валидирует остаток по каждой строке (≥ qty), вычисляет cogs_cents = `round_half_up(value × qty / stock)` целыми числами (при продаже последней единицы — cogs = value целиком). В строках записываем qty_delta (−), total_cents (= qty × unit_price), value_delta_cents (= −total_cents + cogs), cogs_cents. Обновляет кэши: inventory_value_cents -= cogs, quantity -= qty. Unit-тест: частичная продажа, продажа последней единицы, округление .5 вверх.

- [x] **6. Operation: expense** (завершена, ruff чист, все 8 тестов проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — Таблица операций
  - **Acceptance:** Метод `service.expense(session, game_id, store_id, amount, allow_overdraft=False)` списывает amount из store.cash_cents. При allow_overdraft=False: доменная ошибка если cash < amount. При allow_overdraft=True: списывает что может, дельта отражает реальное изменение. В награмине нет строк (OperationLine). Unit-тест: хватает средств + не хватает при False.

- [x] **7. Operation: withdrawal с owner_delta** (завершена, ruff чист, все 14 тестов проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — Таблица операций
  - **Acceptance:** Метод `service.withdrawal(session, game_id, store_id, amount)` списывает amount из store.cash_cents и прибавляет amount к owner.balance_cents (paired delta). Валидирует: store.cash_cents ≥ amount. Unit-тест: успешный вывод + попытка при недостатке cash → ошибка.

- [x] **8. Operation: owner_investment** (завершена, ruff чист, все 17 тестов проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — Таблица операций
  - **Acceptance:** Метод `service.owner_investment(session, game_id, store_amount, owner_amount)`: store.cash_cents − store_amount, owner.balance_cents − owner_amount. Валидирует: store.cash_cents ≥ store_amount **и** owner.balance_cents ≥ owner_amount. Оба Amount ≥ 0 и не оба 0 одновременно. Unit-тест: oba слагаемых внутри лимитов + одно превышает лимит → ошибка.

- [x] **9. Operation: personal_expense (living cost)** (завершена, ruff чист, все 22 теста проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — LivingCostService; `opc_docs/prd/core.prd.md` — Личные расходы владельца
  - **Acceptance:** Метод `service.personal_expense(session, game_id, store_id, amount, allow_debt=False)` проводит операцию type=personal_expense owner_delta=−amount. Сначала проверяет living cost due: `day − last_living_cost_day ≥ interval_days` (дефолт 7). Если пора и owner ≥ amount → проводит списание, обновляет Game.last_living_cost_day = day, результат `charged`. Еслиpora но owner < amount ≤ owner + available → результат `blocked` с вариантами (вывод/долг), журнал не трогается. Если суммарно не хватает → результат `blocked` с полной нехваткой. Если allow_debt=True и owner + available < amount → `charged_debt` (owner уходит в минус), штраф −10 репутации в поле результата. Unit-тест: все 4 исхода + дефолтные даты living cost.

- [x] **10. Operation: investment (store+owner simultaneous)** (завершена, ruff чист, все 26 тестов проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — Таблица операций
  - **Acceptance:** Метод `service.investment(session, game_id, from_store_amount, from_owner_amount)`: store.cash_cents − from_store_amount, owner.balance_cents − from_owner_amount. Валидирует: сумма ≥ 1, каждое слагаемое ≥ 0, не оба 0, балансы достаточны. Unit-тест: oba в пределах + одно превышает → ошибка.

- [x] **11. Operation: transfer между магазинами** (завершена, ruff чист, все 30 тестов проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — Таблица операций
  - **Acceptance:** Метод `service.transfer(session, game_id, store_id, dest_store_id, lines)` принимает список (product_id, qty) для перемещения. Создает две пары строк: источник qty_delta(−), value_delta(−) (на основе current avg buy price), назначение qty_delta(+), value_delta(+). Валидирует: остаток источника ≥ qty, вместимость назначения. Обновляет оба StoreProduct кэша. Unit-тест: успешный transfer + попытка списать больше, чем есть → ошибка.

- [x] **12. Operation: internal_transfer** (завершена, ruff чист, все 39 тестов проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — Таблица операций
  - **Acceptance:** Метод `service.internal_transfer(session, game_id, store_id, amount, dest_store_id)`: store.cash_cents − amount, counterparty_store.cash_cents + amount. Валидирует: store.cash_cents ≥ amount, store_id ≠ dest_store_id. Нет строк OperationLine (только заголовок). Unit-тест: успешный internal_transfer + попытка при недостатке cash → ошибка + source === dest → ошибка.

- [x] **13. Operation: storno (отмена операции)** (завершена, ruff чист, все 39 тестов проходят)
  - **Ссылки:** `opc_docs/plan/core.md` — Таблица операций
  - **Acceptance:** Метод `service.storno(session, game_id, original_operation_id)` валидирует: оригинал существует, принадлежит той же игре, не был сторонирован ранее (reversed_op_id IS NULL). Создает镜像 Operation с обратными дельтами (store_cash_delta opposite, owner_delta opposite, строки с противоположными qty_delta/value_delta/cogs_cents). Маркирует reversed_op_id на оригинале. Результат: после storno все кэши вернулись к состоянию до оригинала. Unit-тест: storno полного цикла (supply→storno → invariants=0).

- [ ] **14. ReconcileService — 5 инвариантов**
  - **Ссылки:** `opc_docs/plan/core.md` — ReconcileService; `opc_docs/prd/core.prd.md` — Ограничения, 5 инвариантов
  - **Acceptance:** Реализован сервис `reconcile_service.reconcile(session, game_id)` возвращающий `{ok, discrepancies, checks}`. Проверки (по уточнённым формулам PRD):
    1. `store.cash_cents = Σ store_cash_delta` по операциям точки + counterparty delta
    2. `StoreProduct.quantity = Σ qty_delta` по паре; `quantity ≥ 0`; цепочка `stock_after` хронологична
    3. `inventory_value_cents = Σ value_delta_cents` по паре
    4. `owner.balance_cents = Σ owner_delta`; проверка парности withdrawal/owner_investment
    5. `Σ store.cash + owner.balance = капитал + выручка − закупки − расходы − улучшения − личные траты` (нейтральны withdrawal/investment/internal_transfer)
    Дополнительно: проверка целостности операции (Σ line.total ≡ header_delta) и what internal_transfer сумма дельт = 0.
    Acceptance: При совпадении all invariants → `ok=True, discrepancies=[]`. При расхождении → `ok=False, discrepancies=[(invariant, key, cache_val, journal_val, diff)]`. Property-тест: 1000 случайных последовательных операций → reconcile показывает 0 расхождений.

- [ ] **15. StateService — GET /games/{id}/state**
  - **Ссылки:** `opc_docs/plan/core.md` — StateService; `opc_docs/prd/core.prd.md` — Метрики успеха
  - **Acceptance:** Эндпоинт `GET /games/{game_id}/state` возвращает JSON: `day`, `living_cost{ cents, interval_days, last_day, due_next_day, in_debt }`, `owner{ balance_cents, withdrawn_total_cents, in_debt }`, `stores[].{ id, name, cash_cents, reserved_cents, available_cents, reputation }`, `store_products[].{ product_id, quantity, inventory_value_cents, sell_price_cents, avg_buy_price }` (вычисляется как inventory_value/quantity, 0 если stock=0). `owner_skills[].{ skill_id, level }`. При game_id, не существующем → 404. Эндпоинт не пересчитывает из журнала — читает только текущие кэши.

- [ ] **16. LivingCostService — check_and_charge**
  - **Ссылки:** `opc_docs/plan/core.md` — LivingCostService; `opc_docs/prd/core.prd.md` — Личные расходы владельца
  - **Acceptance:** Сервис `living_cost_service.check_and_charge(session, game_id, allow_debt=False)` реализует due-расчёт и 4 исхода (см. пункт 9 про personal_expense). Дефолтные параметры из `config/living_cost.yaml`: `living_cost_cents=5000`, `interval_days=7`. Результат — enum/namespace: `not_due | charged | blocked{ shortage_owner, shortage_total, options[] } | charged_debt`. При вызове без advancing дня (в рамках одного дня) результат `not_due` при last_day текущий.

- [ ] **17. CacheAudit — история изменений кэшей**
  - **Ссылки:** `opc_docs/plan/core.md` — Модель данных; `opc_docs/adr/core.md` — Audit log
  - **Acceptance:** В `OperationService.execute_op` после обновления каждого кэша (store.cash_cents, StoreProduct.inventory_value_cents, OwnerAccount.balance_cents) создается запись в таблице CacheAudit с полями: operation_id, game_id, store_id (nullable), product_id (nullable), entity (store_cash/owner_balance/stock/inventory_value), before_cents, delta_cents, after_cents, day. При запросе `CacheAudit.get_history(game_id, entity, store_id?, product_id?)` возвращает хронологию изменений. Acceptance: после операции supply создается 1 запись (cash_delta + inventory_value_delta), после sale — 2 записи (cogs + value_delta), после storno — зеркальные записи, восстанавливающие предыдущие значения.

- [ ] **18. HTTP-роуты /state и /reconcile**
  - **Ссылки:** `opc_docs/plan/core.md` — HTTP-контракты; `opc_docs/prd/core.prd.md` — Эндпоинты
  - **Acceptance:** Добавлены роуты во `backend/app/api/routes/state.py` и `reconcile.py`. `GET /games/{game_id}/state` — 200 с JSON-схемой из п.15, 404 если游戏 не найден. `GET /games/{game_id}/reconcile` — 200 всегда (даже если discrepancies есть, `ok=false` не является ошибкой), body `{ok, discrepancies[], checks[]}`. `/health` без изменений. Все ошибки возвращают единый формат `{code, message, details{...}}`.

- [ ] **19. Unit-тесты: все 11 типов операций**
  - **Ссылки:** `opc_docs/prd/core.prd.md` — Unit-tests + property-based; `opc_docs/plan/core.md` — Критерии готовности
  - **Acceptance:** Файл `backend/tests/test_operations.py` с pytest-тестами по каждому из 11 типов операций. Каждый тест проверяет: Happy path (успешное проведение) + отказа (domain error при неверных входных). При refuse — операция не должна быть записана в БД (rollback сессии). Тесты используют async-фикстуру на временной SQLite (WAL-режим). Запуск `pytest backend/tests/test_operations.py` — все 22 теста (2 на тип: happy + refusal) проходят.

- [ ] **20. Property-тесты Hypothesis: случайные последовательности → reconcile = 0**
  - **Ссылки:** `opc_docs/prd/core.prd.md` — Hypothesis property-тесты; `opc_docs/plan/core.md` — Критерии готовности
  - **Acceptance:** Файл `backend/tests/test_property_hypothesis.py` с Hypothesis-примерами, который генерирует случайные валидные и невалидные последовательности операций (с соблюдением доменных ограничений). После каждой операции вызывает `reconcile()` и проверяет, что `discrepancies` пуст (все 5 инвариантов соблюдаются). Стратегии: корректныеsupply/sale/withdrawal, некорректные суммы (0, отрицательные), продажа больше чем есть, storno двойного применения. Acceptance: 1000 генераций → 0 discrepancies в 99%+ случаев (при правильной реализации). Запуск `pytest backend/tests/test_property_hypothesis.py` — зеленый.

- [ ] **21. Full end-to-end цикл из тестов**
  - **Ссылки:** `opc_docs/prd/core.prd.md` — Результат этапа; `opc_docs/plan/core.md` — Критерии готовности
  - **Acceptance:** Тест, который выполняет полный цикл: `capital_in(10000)` → `supply([(prod_id, 5, 2000)])` → `sale([(prod_id, 3, 3000)])` → `withdrawal(2000)` → `owner_investment(1000, 1000)` → `personal_expense(500)` (если living cost due) → `reconcile()` → проверка `ok=True, discrepancies=[]`. После цикла invariants должны выполняться с нулевым допуском. Тест покрывает и живой cost block/flow.

- [ ] **22. Code style: ruff check**
  - **Ссылки:** `opc_docs/plan/core.md` — NFR и ограничения; конвенции AGENTS.local.md
  - **Acceptance:** Команда `ruff check backend/` проходит без ошибок (строгая обработка ошибок, JSON-логи, docstrings на русском, naming conventions). При наличии спорных стилей — решения принимаются на code review, но автоматический лinter не должен падать.

- [ ] **23. Test suite: just test / pytest**
  - **Ссылки:** `opc_docs/plan/core.md` — NFR и ограничения; pyproject.toml test config
  - **Acceptance:** Команда `just test` (или `pytest backend/tests/ -vv`) запускается успешно: все unit-тесты, property-тесты и полный end-to-end тест проходят. Эндпоинт `/health` по-прежнему возвращает 200 (без зависимости от БД). Журнал работы не содержит необработанных исключений на INFO+ уровнях.

---

## Статус

Status: TASKLIST_READY
