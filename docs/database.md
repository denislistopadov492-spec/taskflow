# База данных TaskFlow

`projects`: `id` — первичный ключ; `name` — обязательное уникальное имя длиной до 120 символов в модели.

`tasks`: `id` — первичный ключ; `title` — обязательный заголовок; `status` — статус; `project_id` — обязательная ссылка на `projects.id`; `created_at`, `updated_at` — временные метки.

Связь: один проект содержит несколько задач. Индексы `idx_tasks_status` и `idx_tasks_project` созданы соответственно по статусу и проекту. Триггер `trg_tasks_updated_at` обновляет время изменения задачи.

При стандартных настройках файл находится в `backend/instance/taskflow.db`. Он исключён из Git; таблицы и учебные записи воспроизводятся кодом.

Для проверки открыть этот файл в DB Browser for SQLite и выполнить:

```sql
SELECT name, type FROM sqlite_master
WHERE type IN ('table', 'index', 'trigger') ORDER BY type, name;
SELECT * FROM projects;
SELECT id, title, status, project_id, created_at, updated_at FROM tasks;
```

Затем изменить статус одной задачи, сохранить изменение и повторить запрос. Между первоначальным заполнением и изменением должна пройти как минимум одна секунда: `CURRENT_TIMESTAMP` в SQLite имеет секундную точность. Повторить `GET /tasks` и сравнить данные. Поля `created_at` и `updated_at` добавлены в JSON, чтобы проверка временной метки была видна и через API.

Скрипт `seed.py` не создаёт повторные задачи, если таблица задач уже заполнена. Внешние ключи включаются для каждого SQLite-соединения обработчиком в `models.py`.
