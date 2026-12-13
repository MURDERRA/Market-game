# Tasklist

**Ticket:** preparations
**Status:** TASKLIST_READY

- [x] **Инициализировать git-репозиторий**
  - Acceptance: Repo initialized with initial commit, `.gitignore` добавлен для Python, Node, IDE, OS
  - Links: `.gitignore` updated (Node, IDE, OS patterns added), `git commit 5e1af16`

- [x] **Проверить структуру папок проекта**
  - Acceptance: Главная папка `/home/murderra/Projects/Market-game/` существует, созданы подпапки `backend/`, `frontend/`, `catalog/`, `config/` (justfile и Makefile созданы внутри этой папки)
  - Links: `Market-game/` directory structure (subfolders created)

- [x] **Настроить venv и зависимости бэкенда**
  - Acceptance: `pyproject.toml` с зависимостями (FastAPI, SQLAlchemy 2.x, Alembic, pytest, Hypothesis, ruff, uvicorn), `.venv/` создан, `source .venv/bin/activate.fish` работает в fish shell
  - Links: `pyproject.toml` created, venv initialized, `git commit 844077b`

- [x] **Создать конфигурацию ruff**
  - Acceptance: ruff configured in pyproject.toml (lint + format), `ruff check .` проходит без ошибок
  - Links: pyproject.toml ruff config section, `git commit 844077b`

- [ ] **Создать структуру бэкенда (FastAPI + SQLAlchemy 2.x)**
  - Acceptance: Создана папка `backend/app/` с `__init__.py`, `main.py` (FastAPI app), `config/loader.py` (пока пустой), `db/` с `base.py` и `session.py`, `tests/` с `conftest.py`
  - Links: `backend/app/main.py`, `backend/app/db/base.py`, `backend/app/db/session.py`, `backend/tests/conftest.py`

- [ ] **Создать Health endpoint**
  - Acceptance: `GET /health` возвращает `{"status": "ok", "version": "0.1.0"}`, роутер в `backend/app/api/routes/health.py`
  - Links: `backend/app/api/routes/health.py`

- [ ] **Создать 8 файлов конфигов (структура YAML/JSON, без данных)**
  - Acceptance: Все 8 файлов созданы в `catalog/` и `config/` с правильной структурой (см. PRD §4), YAML парсится без ошибок
    - `catalog/products.yaml` — структуры товаров
    - `catalog/suppliers.yaml` — структуры поставщиков
    - `catalog/locations.yaml` — структуры локаций
    - `catalog/store_formats.yaml` — форматы точек
    - `catalog/owner_skills.yaml` — навыки владельца
    - `catalog/start_scenarios.yaml` — стартовые сценарии
    - `config/living_cost.yaml` — личные расходы
    - `config/game.yaml` — настройки игры
  - Links: all 8 config files in `opc_docs/catalog/` and `opc_docs/config/`

- [ ] **Создать justfile с учетом fish shell**
  - Acceptance: `justfile` содержит команды `backend`, `frontend`, `dev`, `install`, `test`, `lint`, `migrate`, `generate-api`, `clean`, с `source .venv/bin/activate.fish`
  - Links: `justfile` created

- [ ] **Создать Makefile с учетом fish shell**
  - Acceptance: `Makefile` содержит аналогичные команды `backend`, `frontend`, `dev`, `install`, `test`, `lint`, `migrate`, `generate-api`, `clean`
  - Links: `Makefile` created

- [ ] **Создать фронтенд-проект (Vite + React + TypeScript)**
  - Acceptance: `frontend/package.json`, `vite.config.ts`, `tsconfig.json`, `src/main.tsx`, `src/App.tsx`, `src/app/providers.tsx`, `src/app/routes.tsx`, `src/shared/api/client.ts` (базовый), `src/shared/api/generated/` (пустая папка для типов)
  - Links: `frontend/` directory created

- [ ] **Создать TanStack QueryProvider**
  - Acceptance: `src/app/providers.tsx` содержит `QueryClient` провайдер и роутинг, TypeScript компилируется без ошибок
  - Links: `src/app/providers.tsx`

- [ ] **Проверить интеграцию бэкенд-фронтенд**
  - Acceptance: `just dev` запускает и бэкенд (uvicorn), и фронтенд (vite), фронтенд делает запрос к `/health` и получает 200 OK
  - Links: manual verification via `just dev`

- [ ] **Добавить README с пошаговым сценарием**
  - Acceptance: `README.md` содержит разделы "Запуск", "Правила игры", "Пошаговый сценарий проверки из задания"
  - Links: `README.md` created

---
Status: TASKLIST_READY