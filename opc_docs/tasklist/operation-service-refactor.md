# Чек-лист реализации: operation-service-refactor

**Ticket:** operation-service-refactor
**Status:** TASKLIST_READY

---

## Обзор

Декомпозиция `opc_docs/plan/operation-service-refactor.md` (`Status: PLAN_APPROVED`) по его разделу
«Порядок переноса». PRD: `opc_docs/prd/operation-service-refactor.prd.md` (`PRD_READY`).
ADR: `opc_docs/adr/operation-service-refactor.md`.

Все задачи, кроме baseline и финальной верификации, — **REFACTOR: поведение не меняется**. После каждой
задачи: `ruff check backend/` + целевые тесты; в конце — полный сьют. Перенос строго по одному типу,
«заодно улучшить» запрещено.

**Предусловия:**
- `core` задачи #12 (`internal_transfer`) и #13 (`storno`) выполнены в текущей структуре — точка прерывания
  `core` перед #14 (`ReconcileService`).
- `storno` (строки 1158–1405) **не трогаем** — отложен решением пользователя (долг, см. ниже).
- Бюджет сложности (план, утверждён 2026-12-17): функция ≤100 строк целевая / **120 триггер**;
  `_apply_plan` — **0 ветвлений по `op_type`**; общий цикл строк — 0 спецслучаев; файл 1200 warn / 1400 выделение.

**Ссылки:** `backend/app/services/operation_service.py` (1405 строк; `execute_op` 283–830, `storno` 1158–1405),
`backend/tests/test_operations.py` (39 тестов), `backend/tests/conftest.py` (async-фикстуры, два магазина).

---

## Задачи

- [x] **1 (TEST) — Baseline characterization до любых изменений**
  - **Ссылки:** план §NFR; `backend/tests/test_operations.py`
  - **Acceptance:**
    - Запущены `pytest backend/tests/test_operations.py` (из `backend/`) и `ruff check backend/`; зафиксирован зелёный baseline: **39 тестов**, ruff чист.
    - Код не изменялся (diff пуст).
    - Число тестов по типам записано здесь для сверки после переноса: capital_in 4, supply 2, expense 2, owner_investment 3, investment 4, personal_expense 5, sale 4, withdrawal 2, transfer 4, internal_transfer 4, storno 5.
    - **Выполнено 2026-12-17:** 39 passed, ruff clean.

- [x] **2 (REFACTOR) — Spike PostingPlan: value-объекты, чистые хелперы, пилотные планировщики и юнит-тесты без БД**
  - **Тип-факт:** выделение шва; поведение не меняется (пилотные планировщики ещё не подключены или подключены с идентичным результатом).
  - **Ссылки:** план §Компоненты 1–3, §Порядок переноса шаг 0; `operation_service.py` строки 49–57 (`PersonalExpenseResult`), 279–281 (`_round_half_up`), 325–344 (валидация строк), 608–614 (value transfer), 766–773 (COGS), 998–1000 (due); новый `backend/tests/test_operation_planners.py`
  - **Acceptance:**
    - В `operation_service.py` объявлены `PostingPlan`, `LineDraft`, `ValidatedLine` с полями строго по плану §1 (без полей «на вырост» под storno; `counterparty_*` = `None` по умолчанию).
    - Реализованы чистые функции `_validate_lines(lines, store_id)`, `_cogs_cents(quantity_before, value_before_cents, qty)`, `_moving_value_cents(quantity_before, value_before_cents, qty)` (при `quantity_before == 0` → 0, защитная ветка сохранена), `_is_living_cost_due(day, last_living_cost_day, interval_days)`.
    - Пилотные `_plan_supply` и `_plan_sale` синхронны (`def`, не `async def`), не принимают `AsyncSession`, не делают `await`/`session.add`.
    - Новый `backend/tests/test_operation_planners.py` не импортирует `AsyncSession`/SQLAlchemy и покрывает: whole-batch COGS (`qty == stock` → cogs = value), округление half-up (например, value=101, qty=1, stock=3), transfer-value с нулём, due-расчёт (not due / due / last=None), дубли строк → `DuplicateLineError`, qty=0/bool → `InvalidAmountError`.
    - Characterization: существующие 39 тестов зелёные ДО и ПОСЛЕ; публичные сигнатуры методов `OperationService` не изменились; `ruff check backend/` чист.
    - **Гейт:** если дизайн плана вскрывает зацепки в публичных сигнатурах или формат `PostingPlan` не покрывает заголовок/строки/counterparty — остановиться, обновить план (оценка M → L) и не начинать массовый перенос.
    - **Выполнено 2026-12-17:** 29 новых тестов зелёные, 39 существующих зелёные, ruff clean.

- [x] **3 (REFACTOR) — `_apply_plan` + `_plan_capital_in` (пилот сквозного шва)**
  - **Ссылки:** план §Компоненты 3–4, шаг 1; `operation_service.py` 284–830 (порядок записи 528–827), 834–853 (`capital_in`)
  - **Acceptance:**
    - `_apply_plan` реализован по плану §4: `_write_operation` → захват before, присваивание absolutes кэшей, CacheAudit STORE_CASH/OWNER_BALANCE при delta≠0 → counterparty по полям плана → generic-цикл `LineDraft` (резолв пары, создание при `store_product_id=None`) → финальный `flush`; commits нет.
    - В `_apply_plan` **ноль** сравнений с `OperationType` / `op_type` (кроме вычисления COGS/value для SALE/TRANSFER/SUPPLY внутри generic-цикла — это не диспетчеризация, а математика из снимков).
    - `capital_in` — тонкая обёртка «загрузить → `_plan_capital_in` → `_apply_plan`»; сигнатура публичного метода не изменена.
    - `test_capital_in_*` (4 теста: happy, zero, negative, bool) зелёные без изменения ожиданий; все 39 тестов зелёные; `ruff` чист.
    - Порядок `flush` (внутренний в `_write_operation`, финальный) и поля `Operation`/`OperationLine`/`CacheAudit` идентичны прежним.
    - **Выполнено 2026-12-17:** 68 тестов зелёные (4 capital_in + 35 остальных + 29 planners), ruff clean.

- [x] **4 (REFACTOR) — `withdrawal`**
  - **Ссылки:** план §Компоненты 3, шаг 2; `operation_service.py` 924–943
  - **Acceptance:** `_plan_withdrawal` (store −amount, owner +amount, проверка кассы) + обёртка; `test_withdrawal_*` (2) зелёные; 39 тестов зелёные; `ruff` чист; публичная сигнатура не изменена.
  - **Выполнено 2026-12-17:** Добавлен `_plan_withdrawal` (строки ~596–630), `withdrawal` переведён на load→plan→apply. Все 68 тестов зелёные, ruff чист.

- [x] **5 (REFACTOR) — `expense` (семантика `allow_overdraft`)**
  - **Ссылки:** план §Компоненты 3, шаг 2; `operation_service.py` 897–922, 370–375 (overdraft)
  - **Acceptance:** `_plan_expense` дословно переносит обе ветки: `allow_overdraft=True` и нехватка → списать весь остаток кассы; иначе −amount и проверка `after ≥ 0` → `InsufficientStoreCashError` с теми же аргументами. `test_expense_*` (2) зелёные; 39 зелёные; `ruff` чист.
  - **Выполнено 2026-12-17:** Добавлен `_plan_expense` (строки ~646–680), `expense` переведён на load→plan→apply. Все 68 тестов зелёные, ruff чист.

- [x] **6 (REFACTOR) — `owner_investment`**
  - **Ссылки:** план §Компоненты 3, шаг 2; `operation_service.py` 945–970, 386–395
  - **Acceptance:** `_plan_owner_investment` сохраняет обе суммы 0 → `InvalidAmountError` (то же сообщение) и owner-нехватку → `InsufficientOwnerBalanceError`. `test_owner_investment_*` (3) зелёные; 39 зелёные; `ruff` чист.
  - **Выполнено 2026-12-17:** Добавлен `_plan_owner_investment` (строки ~683–735), `owner_investment` переведён на load→plan→apply. Все 68 тестов зелёные, ruff чист.

- [x] **7 (REFACTOR) — `investment`**
  - **Ссылки:** план §Компоненты 3, шаг 2; `operation_service.py` 1081–1106, 398–415, 519–525
  - **Acceptance:** `_plan_investment` сохраняет порядок и аргументы ошибок: обе 0 → `InvalidAmountError`; отрицательные → `InvalidAmountError`; store-нехватка → `InsufficientStoreCashError`; owner-нехватка → `InsufficientOwnerBalanceError`. `test_investment_*` (4) зелёные; 39 зелёные; `ruff` чист.
  - **Выполнено 2026-12-17:** Добавлен `_plan_investment` (строки ~736–800), `investment` переведён на load→plan→apply. Все 68 тестов зелёные, ruff чист.

- [x] **8 (REFACTOR) — `personal_expense` (due-контур + `_plan_personal_expense`)**
  - **Ссылки:** план §Компоненты 3 и 6, шаг 2; `operation_service.py` 972–1079
  - **Acceptance:**
    - `_plan_personal_expense` принимает только amount + снимки и возвращает план owner −amount (проверка int64-минимума); **флаг `allow_debt` в планировщик не протаскивается**.
    - Публичный `personal_expense` сохраняет все 4 исхода и точную математику нехваток (`shortage_owner_cents`, `shortage_total_cents`, `options`, `operation`); при conducted-исходах `game.last_living_cost_day = game.day` ставится в той же транзакции + flush; `not_due`/`blocked` не пишут в журнал.
    - `test_personal_expense_*` (5) зелёные без изменения ожиданий; 39 зелёные; `ruff` чист; метод ≤120 строк (иначе — чистый решатель due в том же шаге).
    - **Выполнено 2026-12-17:** due-расчёт сохранён инлайн с семантикой `last_living_cost_day or 0` (хелпер `_is_living_cost_due` из спайка None→False не совпадает с текущим поведением при day≥interval — тесты charged ставят last=None+day7); charged/charged_debt через `_plan_personal_expense`→`_apply_plan` + flush после `last_living_cost_day`; 69 тестов зелёных (39+29+1), ruff чист.

- [x] **9 (REFACTOR) — `internal_transfer` + counterparty-ветка `_apply_plan`**
  - **Ссылки:** план §Компоненты 3–4, шаг 3; `operation_service.py` 1134–1156, 429–437, 578–592; тест `test_internal_transfer_no_dest_store_rejected` (строка ~1377)
  - **Acceptance:**
    - `_plan_internal_transfer`: counterparty обязателен и ≠ store (те же сообщения), store −amount, `counterparty_cash_delta_cents=+amount`, проверка кассы источника.
    - Counterparty-эффект в `_apply_plan` применяется по полям плана (не по `op_type`) с CacheAudit STORE_CASH; порядок как в строках 578–592.
    - `test_internal_transfer_*` (4) зелёные; тест `test_internal_transfer_no_dest_store_rejected` переписан с `execute_op` на `internal_transfer(..., dest_store_id=None)` с **тем же** ожидаемым `InvalidAmountError`/сообщением (отклонение только в способе вызова, ADR §2).
    - 39 тестов зелёные; `ruff` чист.
    - **Выполнено 2026-12-17:** `_plan_internal_transfer` добавлен (строки ~826–870), `internal_transfer` переведён на load→plan→apply, сигнатура чуть изменена (`dest_store_id: int | None = None`), 69 тестов зелёных, ruff чист.

- [ ] **10 (REFACTOR) — `supply` (снимки остатков, virtual zero, создание пар в исполнителе)**
  - **Ссылки:** план §Компоненты 3 и 5, шаг 4; `operation_service.py` 855–874, 446–508, 744–760, 798–822
  - **Acceptance:** загрузчик снимков с политикой `virtual_zero` (отсутствующая пара → `id=None`, нули); `_plan_supply` считает строки qty+/value+total и кассу −Σtotal; пара создаётся **только** в `_apply_plan` (после полной валидации), `add`+`flush` как сейчас. `test_supply_*` (2) зелёные; 39 зелёные; `ruff` чист.

- [ ] **11 (REFACTOR) — `sale` (COGS, политика `required`)**
  - **Ссылки:** план §Компоненты 3 и 5, шаг 4; `operation_service.py` 876–895, 494–498, 761–797
  - **Acceptance:** снимки с политикой `required` (нет пары → `StoreProductNotFoundError`); остаток проверяется до записи (≤ qty → `InsufficientStockError` с теми же аргументами); COGS через `_cogs_cents`; касса +Σtotal. `test_sale_*` (4: happy, last unit, insufficient, rounding) зелёные; 39 зелёные; `ruff` чист.

- [ ] **12 (REFACTOR) — `transfer` (пары черновиков source/dest)**
  - **Ссылки:** план §Компоненты 3, шаг 5; `operation_service.py` 1108–1132, 418–426, 500–504, 600–742; тест `test_transfer_no_dest_store_rejected` (строка ~1229)
  - **Acceptance:**
    - `_plan_transfer`: dest обязателен и ≠ store (те же сообщения), остаток источника, value через `_moving_value_cents`, пары черновиков источник(−qty/−value) и назначение(+qty/+value), `unit_price=0,total=0,cogs=0`; заголовок без денег; общего `continue`-спецслучая в цикле строк больше нет.
    - Назначение отсутствующей пары — виртуальные нули, создаётся в `_apply_plan`.
    - `test_transfer_*` (4) зелёные, включая исходный симптом `test_transfer_insufficient_stock_rejected`; тест `test_transfer_no_dest_store_rejected` переписан на публичный `transfer(...)` с тем же ожиданием (ADR §2).
    - Формат CacheAudit transfer (4 записи: STOCK+INVENTORY_VALUE для источника и назначения) и строки идентичны прежним; 39 тестов зелёные; `ruff` чист.

- [ ] **13 (REFACTOR) — Удаление `execute_op`**
  - **Ссылки:** план §Компоненты 6, шаг 6; ADR §2; `operation_service.py` 283–830
  - **Acceptance:**
    - Все внутренние вызовы `execute_op` переведены на планировщики/исполнителя (включая `personal_expense`); метод удалён целиком.
    - `grep -rn "execute_op" backend/` не даёт совпадений вне истории git.
    - Публичные сигнатуры 11 методов типов операций не изменены (единственное одобренное удаление — `execute_op`, ADR §2).
    - Все 39 тестов зелёные; `ruff check backend/` чист.

- [ ] **14 (TEST) — Финальная верификация бюджета и сьюта**
  - **Ссылки:** план §NFR, §Бюджет, «Критерии готовности тикета»; PRD §Метрики
  - **Acceptance:**
    - `just test` (или pytest из `backend/`) — весь сьют зелёный, `test_operations.py` = 39 тестов.
    - `ruff check backend/` чист.
    - Ручной аудит бюджета: каждая функция ≤120 строк, превышение только зафиксированный долг `storno` (~248); `_apply_plan` не содержит `op_type`/`OperationType`; ни один `_plan_*` не `async` и не содержит `await`/`session.add`.
    - Новый файл чистых тестов зелёный и не импортирует `AsyncSession`.
    - Сверка числа тестов по типам с baseline задачи 1: не изменилось.

- [ ] **15 (REFACTOR) — Фиксация точки прерывания core и долга storno (только документация)**
  - **Ссылки:** план §Порядок переноса шаг 7; PRD §Открытые вопросы (решение «да, обновить tasklist/core.md»); `opc_docs/tasklist/core.md`
  - **Acceptance:**
    - В `opc_docs/tasklist/core.md` перед задачей #14 (`ReconcileService`) явная пометка: `core` прерван, `operation-service-refactor` выполнен, продолжение с #14 на новой структуре (планировщики + `_apply_plan`).
    - Долг `storno` записан одной строкой (follow-up «REFACTOR: `_plan_storno` через `_apply_plan`», триггер: любая будущая правка `storno`) — **без постановки в очередь**, по правилу согласования.
    - Характеризация: полный сьют зелёный ДО; публичные сигнатуры и форматы данных не изменены (правка только Markdown); сьют зелёный ПОСЛЕ.

- [ ] **16 (FEATURE) — Создать `opc_docs/conventions.md` с бюджетом сложности и конвенциями проекта**
  - **Ссылки:** план §Бюджет; `opc_docs/plan/operation-service-refactor.md` (бюджет 100/120); `AGENTS.local.md` (нет лимитов)
  - **Acceptance:**
    - Файл `opc_docs/conventions.md` создан с разделом «Бюджет сложности»: функция ≤100 строк целевая / 120 триггер, ≤4 ветвлений в не-диспетчерской логике, 0 по `op_type` в исполнителе, 0 спецслучаев в общем цикле, файл 1200 warn / 1400 выделение.
    - Зафиксировано правило триггера: >120 строк или 3-й спецслучай в методе/цикле → сначала REFACTOR-задача «выделить шов».
    - При необходимости — минимальные конвенции именования/стиля (если не дублируют `AGENTS.local.md`).
    - Ссылка на файл добавлена в `AGENTS.local.md` или `opc_docs/templates/plan-template.md` (раздел Бюджет) для видимости.
    - `ruff check backend/` чист; никаких изменений в коде/логике — только документация.

---

## Долги и замечания (не задачи очереди)

- **Долг `storno`** (решение пользователя 2026-12-17): остаётся второй пишущей дорожкой, ~248 строк > бюджета 120.
  Follow-up: `_plan_storno` через `_apply_plan` (зеркальные `LineDraft`, отрицательный cogs сторно-продажи,
  пометка `original.reversed_op_id` в обёртке). Триггер: любая будущая правка `storno` — сначала подключение к шву.
- **Наблюдение (не правим попутно):** `_plan_transfer`/`transfer` не проверяет существование dest-магазина
  (`session.get(Store)` для назначения) — текущее поведение сохраняется дословно; кандидат в отдельный тикет:
  `opc_docs/ideas/transfer-dest-store-validation.md` (Type: FEATURE, Priority: LOW, Status: CAPTURED).
- **Наблюдение:** бюджет сложности переносится в `opc_docs/conventions.md` задачей 16.

## Status

Status: TASKLIST_READY
