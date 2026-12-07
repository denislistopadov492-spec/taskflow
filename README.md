# TaskFlow

## О проекте

Учебный API для проектов, задач и комментариев. Проект собирается по этапам лабораторных работ: от простого Flask-приложения до базы SQLite, регистрации и автоматической проверки кода.

## Возможности

- Создание проекта и просмотр его задач.
- Создание, чтение, изменение и удаление задач.
- Добавление и просмотр комментариев задачи.
- Регистрация и проверка пароля через bcrypt.
- JSON-ошибки 404/500, локальный журнал и проверки GitHub Actions.

Реализована учебная часть схемы ТЗ: `projects`, `tasks`, `comments`, `users`. Проект не реализует роли, исполнителей, JWT, пользовательские сессии или разграничение доступа. Вход только проверяет email и пароль; остальные маршруты доступны без авторизации. Полная схема из ЛР 2 остаётся проектным заданием.

## Установка

Ссылки настроены для репозитория `denislistopadov492-spec/taskflow`. Если репозиторий называется иначе, замените `taskflow` в ссылках.

```bash
git clone https://github.com/denislistopadov492-spec/taskflow.git
cd taskflow
python -m venv venv
```

Активируйте окружение в терминале своей системы:

```powershell
# Windows PowerShell
venv\Scripts\Activate.ps1
```

```bash
# Linux / macOS
source venv/bin/activate
```

Затем установите зависимости:

```bash
python -m pip install -r requirements.txt
```

Если PowerShell запрещает запуск скрипта активации, используйте интерпретатор напрямую: `venv\Scripts\python.exe -m pip install -r requirements.txt` и `venv\Scripts\python.exe backend/app.py`.

## Запуск

```bash
python backend/app.py
```

Сервер доступен по адресу `http://127.0.0.1:5000`. Откройте `/tasks`, чтобы получить список задач; в пустой базе он равен `[]`. Таблицы создаются при запуске. Создать учебные проекты и задачи можно через API или существующий `backend/seed.py` из ЛР 8.

SQLite хранится в `backend/instance/taskflow.db`. Переменная `TASKFLOW_DATABASE_URI` позволяет выбрать другую БД. Не используйте для проверки личные пароли: достаточно отдельного учебного пользователя. Полный хеш и пароль не возвращаются клиенту.

В VS Code выберите Python из `venv`, откройте Run and Debug и запустите конфигурацию **TaskFlow: Python**. Debug по умолчанию выключен; журнал создаётся в `app.log` и исключён из Git.

## API

Подробности: [справочник API](docs/API.md). Документация на GitHub Pages: [TaskFlow](https://denislistopadov492-spec.github.io/taskflow/).

Pages публикует только страницы из `docs`. Для проверки самого API нужно отдельно запустить Flask локально.

## CI

[Запуски GitHub Actions](https://github.com/denislistopadov492-spec/taskflow/actions) проверяют установку зависимостей, синтаксис Python и стиль `flake8` при push и Pull Request. Конфигурация: [.github/workflows/ci.yml](.github/workflows/ci.yml).

Те же проверки можно выполнить локально:

```bash
python -m pip install flake8
python -m compileall backend
flake8 backend --max-line-length=120
```

Фактический результат CI смотрите во вкладке Actions. При публикации Pages выберите `main` и `/docs`; предварительно перенесите в `main` итоговые изменения `feature/api`.
