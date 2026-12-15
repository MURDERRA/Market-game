# Market Game — Ларёк → Сеть

Игра про управление сетью продуктовых лавок: от одного ларька до цепочки магазинов.

## Структура репозитория

```
Market-game/
├── backend/              # FastAPI + SQLAlchemy 2.x + Alembic
│   ├── app/
│   │   ├── main.py       # Точка входа FastAPI, /health endpoint
│   │   ├── api/
│   │   │   └── routes/
│   │   │       └── health.py
│   │   ├── config/
│   │   │   ├── loader.py
│   │   │   └── models.py
│   │   └── db/
│   │       ├── base.py
│   │       └── session.py
│   └── tests/
│       ├── conftest.py
│       └── test_health.py
├── frontend/             # Vite + React + TypeScript + TanStack Query
│   ├── package.json
│   ├── vite.config.ts    # proxy /api -> http://localhost:8000
│   ├── tsconfig.json
│   ├── index.html
│   └── src/
│       ├── main.tsx
│       ├── App.tsx
│       ├── index.css
│       ├── app/
│       │   ├── providers.tsx   # TanStack QueryClientProvider
│       │   └── routes.tsx      # React Router stub
│       └── shared/
│           └── api/
│               ├── client.ts   # axios base client
│               └── generated/  # пустая папка для TS-типов из OpenAPI
├── catalog/              # YAML конфиги товаров, поставщиков, локаций и т.д.
├── config/               # YAML конфиги игры (living_cost, game)
├── justfile              # команды для fish shell
├── Makefile              # аналогичные команды (make)
├── pyproject.toml        # зависимости бэкенда
└── README.md
```

## Требования

- Python 3.11+ (venv)
- Node.js 20+ + npm
- `just` (опционально, можно использовать `make`)

## Запуск бэкенда

```bash
# Активировать venv (fish shell)
source .venv/bin/activate.fish

# Установить зависимости
pip install -e .

# Запустить uvicorn (из корня проекта, --app-dir backend)
uvicorn app.main:app --app-dir backend --reload --port 8000
```

Бэкенд будет доступен на `http://localhost:8000`.

Проверка: `GET http://localhost:8000/health` → `{"status":"ok","version":"0.1.0"}`.

## Запуск фронтенда

```bash
cd frontend
npm install
npm run dev
```

Фронт будет доступен на `http://localhost:5173`. Проксирует `/api` на `http://localhost:8000`.

## Запуск через just / Makefile

```bash
just backend    # uvicorn на порту 8000
just frontend   # vite на порту 5173
just dev        # оба сразу (фоны)
just test       # pytest бэкенда
just lint       # ruff + tsc
```

## Прави игры (кратко)

1. У вас есть ларёк, касса владельца и личные деньги.
2. Каждый день происходит: приёмка поставок → автоматизация → продажи → ежедневные расходы (аренда, зарплата) → репутация.
3. Нужно покрывать «прожиточный минимум» (living cost) каждые N дней, иначе — долг и потеря репутации.
4. Можно открывать новые точки, улучшать формат, настраивать автоматизацию закупок.

## Пошаговый сценарий проверки (из задания Этап 0)

1. **Репозиторий initialized** — `git status` чистый, есть `.gitignore`.
2. **Структура папок** — существуют `backend/`, `frontend/`, `catalog/`, `config/`.
3. **Бэкенд: venv + FastAPI** — `source .venv/bin/activate.fish`, `uvicorn app.main:app --app-dir backend` запускается без ошибок.
4. **Health endpoint** — `curl http://localhost:8000/health` возвращает `{"status":"ok","version":"0.1.0"}`.
5. **Фронт открывается** — `npm run dev` в `frontend/`, страница загружается на `http://localhost:5173`.
6. **Фронт обращается к бэкенду** — конфиг `vite.config.ts` проксирует `/api` → `http://localhost:8000`.
7. **Конфиги данных** — 8 YAML-файлов в `catalog/` и `config/` парсятся без ошибок.
8. **Тесты** — `pytest` в `backend/` проходит (1 тест: `test_health_returns_ok`).
9. **Lint** — `ruff check .` и `npx tsc --noEmit` проходят без ошибок.

## Документация

- [`CHANGELOG.md`](CHANGELOG.md) — история изменений по релизам/тикетам.
- [`opc_docs/summary/preparations-summary.md`](opc_docs/summary/preparations-summary.md) — сводка по Этапу 0.
- [`main_docs/PLAN.md`](main_docs/PLAN.md) — план всех этапов реализации.

## Статус

Этап 0 «Подготовка v1» — **выполнен**. Бэкенд отвечает на `/health`, фронт открывается и проксирует запросы к бэкенду. Следующий этап — Этап 1 «Ядро: журнал, деньги, личный счёт».
