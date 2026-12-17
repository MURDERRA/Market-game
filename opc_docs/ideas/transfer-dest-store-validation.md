# Idea / Task Template

**Ticket:** transfer-dest-store-validation
**Type:** FEATURE
**Source:** CODE_REVIEW
**Priority:** LOW
**Status:** CAPTURED

## Суть идеи / проблемы

Метод `transfer()` (и планировщик `_plan_transfer`) не проверяет существование магазина-получателя (`dest_store_id`) в базе — если магазина нет, операция проходит тихо, а при записи может упасть на FK или создать некорректное состояние.

## Контекст

Откуда пришло:
- Code review / планирование рефакторинга operation-service-refactor (задача 12 в `opc_docs/tasklist/operation-service-refactor.md`)
- `backend/app/services/operation_service.py`: текущий `transfer()` (стр. ~1108) и будущий `_plan_transfer` принимают `dest_store_id`, но не делают `session.get(Store, dest_store_id)`
- В отличие от `internal_transfer()`, где валидация `dest_store_id` присутствует (стр. ~429–437, ~578–592)
- Связанный тикет: `operation-service-refactor` (рефакторинг сейчас, валидация не входит в scope — поведение сохраняется дословно)

## Желаемое поведение / ожидаемый результат

При вызове `transfer(session, ..., dest_store_id)` с несуществующим `dest_store_id` выбрасывается доменная ошибка (например, `StoreNotFoundError` или `InvalidAmountError` с понятным сообщением) **до** любой записи в БД.

## Текущее поведение (если баг)

- `dest_store_id` не валидируется на уровне сервиса
- Если магазина нет — поведение зависит от БД: либо FK-ошибка при flush, либо операция проходит с «фантомным» магазином (если FK отключен/ленив)
- Тест `test_transfer_no_dest_store_rejected` (в `test_operations.py` ~стр. 1229) сейчас вызывает `execute_op` с `dest=None` и ожидает ошибку — после рефакторинга тест переписывается на публичный `transfer()` с тем же ожиданием, но **валидации магазина всё равно нет**

## Предлагаемое решение / направление исследования

В планировщике `_plan_transfer` (или в обёртке `transfer()`) добавить загрузку `dest_store = await session.get(Store, dest_store_id)` с проверкой `if not dest_store: raise StoreNotFoundError(...)` — аналогично тому, как `internal_transfer` валидирует counterparty. Это чистая валидация предусловия (Validate-before-mutate), не меняет бизнес-логику.

## Оценка усилий

- [x] S (≤2ч)

## Риски / блокеры

- Зависимость: делать **после** завершения `operation-service-refactor` (тикет #15), чтобы не путать рефакторинг с добавлением фичи
- Неизвестность: какой код ошибки/тип исключения использовать — согласовать с `domain/errors.py`
- Риск регрессии: если текущие тесты не покрывают отсутствие магазина, новый тест нужно добавить; старый `test_transfer_no_dest_store_rejected` проверяет `dest=None`, а не несуществующий ID

## Следующие шаги

- [ ] Создать тикет в трекере (если нужен)
- [x] Запустить `/idea <ticket>` для сбора PRD — **зафиксировано как идея, PRD не требуется (S-задача)**
- [ ] Добавить в backlog / sprint — **после operation-service-refactor**
- [ ] Назначить ответственного
- [ ] Ничего — просто зафиксировано

## Связанные артефакты

- PRD: `opc_docs/prd/transfer-dest-store-validation.prd.md` (не требуется для S)
- Research: `opc_docs/research/transfer-dest-store-validation.md` (не требуется)
- Plan: `opc_docs/plan/transfer-dest-store-validation.md` (не требуется)
- Текущий тикет-контекст: `opc_docs/tasklist/operation-service-refactor.md` задача 12 (комментарий в «Долги и замечания»)
