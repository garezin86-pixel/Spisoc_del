# Матрица доступа: роль × эндпоинт

Сгенерирована прогоном `scripts/rbac/probe.py`: каждый маршрут вызван от семи ролей на базе из двух компаний (см. ниже). Это **фактическое** поведение, а не утверждённая политика: расхождения с задуманным нужно отмечать и править.

**Условные обозначения.** `✓` — успех (2xx); число — код отказа: `401` не авторизован, `403` запрещено, `404` не найдено (для чужой компании это правильный ответ), `400/409/422` — запрос дошёл до бизнес-логики или валидации.

**Роли в прогоне.** аноним; admin *другой* компании; обычный пользователь *той же* компании без отношения к объекту; владелец (автор и исполнитель объектов, участник группы); manager; admin; platform-admin (admin с флагом платформы).

**Охват.** проверено 169 маршрутов из 204; пропущено 35: вход и регистрация (`/api/auth/*`), ИИ (`/api/ai/*`), push, `/metrics`, `/health`, загрузка файлов (multipart), демо-данные, `webhooks/{id}/test` (исходящий запрос), лента `.ics` и аватар (открыты по замыслу). Тела запросов строились автоматически из схемы OpenAPI, поэтому часть изменяющих запросов могла остановиться на валидации (`422`): такая ячейка не подтверждает права.

## Итоги

- **Аноним:** `401` на всех 169 проверенных маршрутах.
- **Чужая компания:** на всех маршрутах с id объекта получает `404`; данных не видит.
- **Только admin** (владелец получает `403`, admin `✓`): 12 маршрутов; **admin и manager:** 22.
- **manager против admin** отличаются на 16 маршрутах. Только admin: изменение и удаление пользователей, смена роли, создание и удаление групп, воронки и этапы, приглашения, удаление чужих сообщений чата. Маршруты шаблонов (`/templates/{id}`) различаются не ролью, а владением: шаблон создал admin, и чужой manager его не видит (`404`).
- **platform-admin против admin:** различие только в тех же трёх маршрутах шаблонов (шаблон личный); платформенного преимущества на проверенных маршрутах нет (3). Платформенные возможности (админка SQLAdmin и др.) вне этого списка.
- **Сбоев 5xx нет.**

## Принятые решения

Эти правила закреплены тестами (`tests/test_access_decisions.py`, `test_comments_access.py`, `test_clients.py`, `test_user_custom_table_*.py`).

1. **История изменений задачи** (`GET /api/tasks/{id}/audit`) открыта всем пользователям компании. Задача другой компании: `404`.
2. **Статистика пользователя** (`GET /api/users/{id}/stats`): счётчики общие для компании, а названия последних задач показываются только те, которые смотрящий вправе открыть (автор, исполнитель, участник группы, admin, manager). Другая компания: `404`.
3. **Общие таблицы** (видимость `shared`): читает вся компания, строки правят владелец, admin и manager. Чтобы дать правку конкретным людям, таблицу делают с ограниченным доступом и добавляют их участниками с правом правки.
4. **Клиенты:** читает вся компания. **Создать клиента может любой пользователь** (ответственным становится он сам; назначить другого ответственного — admin и manager). Менять карточку, контакты, сделки и позиции — владелец клиента, manager, admin; удалять клиентов и сделки, импортировать и выгружать — manager и admin; воронки и этапы — admin.
5. **Комментарии к задаче** читаются и пишутся по тем же правилам, что и сама задача (проверено и для участников группы).
6. **Удалённый клиент** в задаче не показывается ни названием, ни ссылкой.
7. **Аватар** `GET /api/users/{id}/avatar` открыт без входа (нужен для `<img>`, который не передаёт заголовок Authorization).

## Матрица

### `/api/analytics`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /analytics/activity` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /analytics/dashboard` | 401 | ✓ | 403 | 403 | ✓ | ✓ | ✓ |

### `/api/attachments`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /attachments/tasks/{task_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `DELETE /attachments/{attachment_id}` | 401 | 404 | 404 | 404 | 404 | 404 | 404 |
| `GET /attachments/{attachment_id}/download` | 401 | 404 | 404 | 404 | 404 | 404 | 404 |

### `/api/calendar`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /calendar/token` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /calendar/token` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

### `/api/chat`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /chat/channels` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /chat/dm/conversations` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /chat/dm/{other_user_id}` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /chat/dm/{other_user_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /chat/messages` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /chat/messages` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /chat/messages/{message_id}` | 401 | 404 | 403 | ✓ | 403 | ✓ | ✓ |

### `/api/clients`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /clients` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /clients` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /clients/export` | 401 | ✓ | 403 | 403 | ✓ | ✓ | ✓ |
| `GET /clients/status-counts` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /clients/{client_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `GET /clients/{client_id}` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `PATCH /clients/{client_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /clients/{client_id}/contacts` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /clients/{client_id}/contacts` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `DELETE /clients/{client_id}/contacts/{contact_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /clients/{client_id}/contacts/{contact_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /clients/{client_id}/deals` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /clients/{client_id}/deals` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /clients/{client_id}/events` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /clients/{client_id}/events` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /clients/{client_id}/interactions` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /clients/{client_id}/interactions` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `DELETE /clients/{client_id}/interactions/{interaction_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `PATCH /clients/{client_id}/interactions/{interaction_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |

### `/api/comments`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `POST /comments/tasks/{task_id}/comment` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /comments/tasks/{task_id}/comments` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |

### `/api/custom-fields`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /custom-fields` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /custom-fields` | 401 | ✓ | 403 | 403 | ✓ | ✓ | ✓ |
| `GET /custom-fields/values` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /custom-fields/{field_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `PATCH /custom-fields/{field_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `PUT /custom-fields/{field_id}/values/{entity_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |

### `/api/dashboard`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /dashboard` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

### `/api/deal-items`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /deal-items/suggest` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

### `/api/deals`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /deals` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /deals/export` | 401 | ✓ | 403 | 403 | ✓ | ✓ | ✓ |
| `DELETE /deals/{deal_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `GET /deals/{deal_id}` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `PATCH /deals/{deal_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /deals/{deal_id}/history` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /deals/{deal_id}/items` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /deals/{deal_id}/items` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `DELETE /deals/{deal_id}/items/{item_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /deals/{deal_id}/items/{item_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /deals/{deal_id}/stage` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |

### `/api/events`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /events` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /events/{event_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `PATCH /events/{event_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `POST /events/{event_id}/complete` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |

### `/api/groups`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /groups` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /groups` | 401 | ✓ | 403 | 403 | 403 | ✓ | ✓ |
| `DELETE /groups/{group_id}` | 401 | 404 | 403 | 403 | 403 | ✓ | ✓ |
| `GET /groups/{group_id}/users` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /groups/{group_id}/users/{user_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `POST /groups/{group_id}/users/{user_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |

### `/api/notifications`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /notifications` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /notifications/read-all` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /notifications/unread-count` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /notifications/{notification_id}/read` | 401 | 404 | 404 | 404 | 404 | 404 | 404 |

### `/api/pipeline`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /pipeline` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /pipeline/stages` | 401 | ✓ | 403 | 403 | 403 | ✓ | ✓ |
| `DELETE /pipeline/stages/{stage_id}` | 401 | 404 | 403 | 403 | 403 | 409 | 409 |
| `PATCH /pipeline/stages/{stage_id}` | 401 | 404 | 403 | 403 | 403 | ✓ | ✓ |
| `GET /pipeline/summary` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

### `/api/pipelines`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /pipelines` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /pipelines` | 401 | ✓ | 403 | 403 | 403 | ✓ | ✓ |
| `DELETE /pipelines/{pipeline_id}` | 401 | 404 | 403 | 403 | 403 | 409 | 409 |
| `PATCH /pipelines/{pipeline_id}` | 401 | 404 | 403 | 403 | 403 | ✓ | ✓ |

### `/api/projects`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /projects` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /projects` | 401 | ✓ | 403 | 403 | ✓ | ✓ | ✓ |
| `DELETE /projects/{project_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `GET /projects/{project_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `PATCH /projects/{project_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `PATCH /projects/{project_id}/client` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `PATCH /projects/{project_id}/group` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `DELETE /projects/{project_id}/members/{user_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |
| `POST /projects/{project_id}/members/{user_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |

### `/api/table-views`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /table-views` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /table-views` | 401 | 404 | 404 | 404 | 404 | 404 | 404 |
| `DELETE /table-views/{view_id}` | 401 | 404 | 404 | ✓ | 404 | 404 | 404 |
| `GET /table-views/{view_id}` | 401 | 404 | 404 | ✓ | 404 | 404 | 404 |
| `PATCH /table-views/{view_id}` | 401 | 404 | 404 | ✓ | 404 | 404 | 404 |

### `/api/tables`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /tables` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /tables/{source}/export` | 401 | ✓ | 403 | 403 | ✓ | ✓ | ✓ |
| `GET /tables/{source}/meta` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /tables/{source}/paste` | 401 | 422 | 422 | 422 | 422 | 422 | 422 |
| `GET /tables/{source}/report` | 401 | 422 | 422 | 422 | 422 | 422 | 422 |
| `GET /tables/{source}/report/export` | 401 | 422 | 403 | 403 | 422 | 422 | 422 |
| `GET /tables/{source}/rows` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `PATCH /tables/{source}/{row_id}/cells` | 401 | 422 | 422 | 422 | 422 | 422 | 422 |

### `/api/tags`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /tags` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /tags` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `PUT /tags/tasks/{task_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `DELETE /tags/{tag_id}` | 401 | 404 | 403 | 403 | ✓ | ✓ | ✓ |

### `/api/tasks`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `POST /tasks` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `PATCH /tasks/bulk` | 401 | 422 | 422 | 422 | 422 | 422 | 422 |
| `GET /tasks/calendar` | 401 | 400 | 400 | 400 | 400 | 400 | 400 |
| `GET /tasks/export` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /tasks/filter` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /tasks/kanban` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /tasks/presets` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /tasks/presets` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /tasks/presets/{preset_id}` | 401 | 404 | 404 | 404 | 404 | 404 | 404 |
| `GET /tasks/trash` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /tasks/{task_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /tasks/{task_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /tasks/{task_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /tasks/{task_id}/audit` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `GET /tasks/{task_id}/checklist` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `POST /tasks/{task_id}/checklist` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /tasks/{task_id}/checklist/reorder` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `DELETE /tasks/{task_id}/checklist/{item_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /tasks/{task_id}/checklist/{item_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /tasks/{task_id}/dependencies` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `POST /tasks/{task_id}/dependencies` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `DELETE /tasks/{task_id}/dependencies/{blocker_task_id}` | 401 | 404 | 403 | 404 | 404 | 404 | 404 |
| `DELETE /tasks/{task_id}/hard` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /tasks/{task_id}/reassign` | 401 | 404 | 403 | 400 | 400 | 400 | 400 |
| `PATCH /tasks/{task_id}/restore` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /tasks/{task_id}/status` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |

### `/api/templates`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /templates` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /templates` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /templates/{template_id}` | 401 | 404 | 404 | 404 | 404 | ✓ | 404 |
| `GET /templates/{template_id}` | 401 | 404 | 404 | 404 | 404 | ✓ | 404 |
| `PUT /templates/{template_id}` | 401 | 404 | 404 | 404 | 404 | ✓ | 404 |
| `POST /templates/{template_id}/apply` | 401 | 404 | 404 | 404 | 404 | 400 | 404 |

### `/api/tokens`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /tokens` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /tokens` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /tokens/{token_id}` | 401 | 404 | 404 | ✓ | 404 | 404 | 404 |

### `/api/user-custom-tables`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /user-custom-tables` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /user-custom-tables` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /user-custom-tables/{table_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /user-custom-tables/{table_id}` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `PATCH /user-custom-tables/{table_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `POST /user-custom-tables/{table_id}/columns` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `DELETE /user-custom-tables/{table_id}/columns/{column_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /user-custom-tables/{table_id}/columns/{column_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /user-custom-tables/{table_id}/members` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PUT /user-custom-tables/{table_id}/members` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `GET /user-custom-tables/{table_id}/rows` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /user-custom-tables/{table_id}/rows` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `DELETE /user-custom-tables/{table_id}/rows/{row_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |
| `PATCH /user-custom-tables/{table_id}/rows/{row_id}` | 401 | 404 | 403 | ✓ | ✓ | ✓ | ✓ |

### `/api/users`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /users` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /users` | 401 | 422 | 422 | 422 | 422 | 422 | 422 |
| `GET /users/me` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /users/me/password` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `DELETE /users/{user_id}` | 401 | 404 | 403 | 403 | 403 | ✓ | ✓ |
| `GET /users/{user_id}` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |
| `PATCH /users/{user_id}` | 401 | 404 | 403 | 403 | 403 | ✓ | ✓ |
| `PATCH /users/{user_id}/role` | 401 | 404 | 403 | 403 | 403 | ✓ | ✓ |
| `GET /users/{user_id}/stats` | 401 | 404 | ✓ | ✓ | ✓ | ✓ | ✓ |

### `/api/webhooks`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /webhooks` | 401 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `POST /webhooks` | 401 | 422 | 422 | 422 | 422 | 422 | 422 |
| `DELETE /webhooks/{webhook_id}` | 401 | 404 | 404 | ✓ | 404 | 404 | 404 |
| `PATCH /webhooks/{webhook_id}` | 401 | 404 | 404 | ✓ | 404 | 404 | 404 |
| `POST /webhooks/{webhook_id}/rotate-secret` | 401 | 404 | 404 | ✓ | 404 | 404 | 404 |

### `/api/workspace`

| маршрут | аноним | чужая компания (admin) | посторонний (user) | владелец (user) | manager | admin | platform-admin |
|---|---|---|---|---|---|---|---|
| `GET /workspace/invites` | 401 | ✓ | 403 | 403 | 403 | ✓ | ✓ |
| `POST /workspace/invites` | 401 | ✓ | 403 | 403 | 403 | ✓ | ✓ |
| `DELETE /workspace/invites/{invite_id}` | 401 | 404 | 403 | 403 | 403 | ✓ | ✓ |

## Пропущенные маршруты

- `DELETE /api/demo` — вне охвата
- `DELETE /api/users/me/avatar` — вне охвата
- `GET /api/auth/2fa/status` — вне охвата
- `GET /api/auth/invite/{token}` — вне охвата
- `GET /api/auth/registration-options` — вне охвата
- `GET /api/calendar/feed.ics` — вне охвата
- `GET /api/demo` — вне охвата
- `GET /api/push/subscriptions` — вне охвата
- `GET /api/push/vapid-public-key` — вне охвата
- `GET /api/users/{user_id}/avatar` — вне охвата
- `GET /metrics` — вне охвата
- `POST /api/ai/choose` — вне охвата
- `POST /api/ai/confirm` — вне охвата
- `POST /api/ai/message` — вне охвата
- `POST /api/attachments/tasks/{task_id}` — multipart
- `POST /api/auth/2fa/confirm` — вне охвата
- `POST /api/auth/2fa/disable` — вне охвата
- `POST /api/auth/2fa/setup` — вне охвата
- `POST /api/auth/login` — вне охвата
- `POST /api/auth/login/2fa` — вне охвата
- `POST /api/auth/logout` — вне охвата
- `POST /api/auth/refresh` — вне охвата
- `POST /api/auth/register` — вне охвата
- `POST /api/clients/import` — multipart
- `POST /api/clients/import/columns` — multipart
- `POST /api/demo/load` — вне охвата
- `POST /api/push/subscribe` — вне охвата
- `POST /api/push/unsubscribe` — вне охвата
- `POST /api/tasks/import` — multipart
- `POST /api/user-custom-tables/from-file` — multipart
- `POST /api/user-custom-tables/from-file/columns` — multipart
- `POST /api/user-custom-tables/{table_id}/import` — multipart
- `POST /api/user-custom-tables/{table_id}/import/columns` — multipart
- `POST /api/users/me/avatar` — multipart
- `POST /api/webhooks/{webhook_id}/test` — вне охвата
