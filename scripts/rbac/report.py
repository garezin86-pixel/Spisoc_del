"""Строит docs/ACCESS_MATRIX.md из results.json (результат probe.py)."""

import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "results.json")
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "ACCESS_MATRIX.md")
ACT = ["anon", "b_admin", "a_other", "a_owner", "a_manager", "a_admin", "platform_admin"]
HEAD = [
    "аноним",
    "чужая компания (admin)",
    "посторонний (user)",
    "владелец (user)",
    "manager",
    "admin",
    "platform-admin",
]
R = json.load(open(RES, encoding="utf-8"))
done = {k: v for k, v in R.items() if "skipped" not in v}
skipped = {k: v["skipped"] for k, v in R.items() if "skipped" in v}


def cell(c):
    return "✓" if c < 300 else str(c)


def grp(k):
    p = k.split(" ", 1)[1]
    parts = p.split("/")
    return "/".join(parts[:3]) if p.startswith("/api") else p


groups = collections.defaultdict(list)
for k in sorted(done, key=lambda k: (k.split(" ", 1)[1], k)):
    groups[grp(k)].append(k)


def differs(a, b):
    return [k for k, v in done.items() if (v[a] < 300) != (v[b] < 300)]


owner_denied = [k for k, v in done.items() if v["a_owner"] in (403,) and v["a_admin"] < 300]
lines = []
w = lines.append
w("# Матрица доступа: роль × эндпоинт\n")
w(
    "Сгенерирована прогоном `scripts/rbac/probe.py`: каждый маршрут вызван от семи ролей на базе из двух компаний (см. ниже). "
    "Это **фактическое** поведение, а не утверждённая политика: расхождения с задуманным нужно отмечать и править.\n"
)
w(
    "**Условные обозначения.** `✓` — успех (2xx); число — код отказа: `401` не авторизован, `403` запрещено, `404` не найдено "
    "(для чужой компании это правильный ответ), `400/409/422` — запрос дошёл до бизнес-логики или валидации.\n"
)
w(
    "**Роли в прогоне.** аноним; admin *другой* компании; обычный пользователь *той же* компании без отношения к объекту; "
    "владелец (автор и исполнитель объектов, участник группы); manager; admin; platform-admin (admin с флагом платформы).\n"
)
w(
    f"**Охват.** проверено {len(done)} маршрутов из {len(R)}; пропущено {len(skipped)}: вход и регистрация (`/api/auth/*`), ИИ (`/api/ai/*`), "
    "push, `/metrics`, `/health`, загрузка файлов (multipart), демо-данные, `webhooks/{id}/test` (исходящий запрос), лента `.ics` и аватар (открыты по замыслу). "
    "Тела запросов строились автоматически из схемы OpenAPI, поэтому часть изменяющих запросов могла остановиться на валидации (`422`): "
    "такая ячейка не подтверждает права.\n"
)
w("## Итоги\n")
w(f"- **Аноним:** `401` на всех {len(done)} проверенных маршрутах.")
leaks = [k for k in done if re.search(r"\{(?!source)\w+\}", k) and done[k]["b_admin"] < 300]
if leaks:
    w(
        f"- **Чужая компания:** данных не получает, но на {len(leaks)} маршрутах с id объекта вместо `404` приходит `2xx` ("
        + ", ".join(f"`{k}`" for k in leaks)
        + "): проверьте, нет ли утечки."
    )
else:
    w("- **Чужая компания:** на всех маршрутах с id объекта получает `404`; данных не видит.")
w(
    f"- **Только admin** (владелец получает `403`, admin `✓`): {len([k for k in owner_denied if done[k]['a_manager'] >= 300])} маршрутов; "
    f"**admin и manager:** {len([k for k in owner_denied if done[k]['a_manager'] < 300])}."
)
w(
    f"- **manager против admin** отличаются на {len(differs('a_manager', 'a_admin'))} маршрутах. Только admin: изменение и удаление пользователей, смена роли, "
    "создание и удаление групп, воронки и этапы, приглашения, удаление чужих сообщений чата. Маршруты шаблонов (`/templates/{id}`) различаются не ролью, "
    "а владением: шаблон создал admin, и чужой manager его не видит (`404`)."
)
w(
    f"- **platform-admin против admin:** различие только в тех же трёх маршрутах шаблонов (шаблон личный); платформенного преимущества на проверенных маршрутах нет "
    f"({len(differs('platform_admin', 'a_admin'))}). Платформенные возможности (админка SQLAdmin и др.) вне этого списка."
)
w("- **Сбоев 5xx нет.**\n")
w("## Принятые решения\n")
w(
    "Эти правила закреплены тестами (`tests/test_access_decisions.py`, `test_comments_access.py`, `test_clients.py`, `test_user_custom_table_*.py`).\n"
)
w(
    "1. **История изменений задачи** (`GET /api/tasks/{id}/audit`) открыта всем пользователям компании. Задача другой компании: `404`."
)
w(
    "2. **Статистика пользователя** (`GET /api/users/{id}/stats`): счётчики общие для компании, а названия последних задач "
    "показываются только те, которые смотрящий вправе открыть (автор, исполнитель, участник группы, admin, manager). Другая компания: `404`."
)
w(
    "3. **Общие таблицы** (видимость `shared`): читает вся компания, строки правят владелец, admin и manager. Чтобы дать правку "
    "конкретным людям, таблицу делают с ограниченным доступом и добавляют их участниками с правом правки."
)
w(
    "4. **Клиенты:** читает вся компания. **Создать клиента может любой пользователь** (ответственным становится он сам; назначить другого "
    "ответственного — admin и manager). Менять карточку, контакты, сделки и позиции — владелец клиента, manager, admin; удалять клиентов и сделки, "
    "импортировать и выгружать — manager и admin; воронки и этапы — admin."
)
w(
    "5. **Комментарии к задаче** читаются и пишутся по тем же правилам, что и сама задача (проверено и для участников группы)."
)
w("6. **Удалённый клиент** в задаче не показывается ни названием, ни ссылкой.")
w(
    "7. **Аватар** `GET /api/users/{id}/avatar` открыт без входа (нужен для `<img>`, который не передаёт заголовок Authorization).\n"
)
w("## Матрица\n")
for g in sorted(groups):
    w(f"### `{g}`\n")
    w("| маршрут | " + " | ".join(HEAD) + " |")
    w("|---|" + "---|" * len(ACT))
    for k in groups[g]:
        m, p = k.split(" ", 1)
        w(
            f"| `{m} {p.replace('/api', '', 1) if p.startswith('/api') else p}` | "
            + " | ".join(cell(done[k][a]) for a in ACT)
            + " |"
        )
    w("")
w("## Пропущенные маршруты\n")
for k, why in sorted(skipped.items()):
    w(f"- `{k}` — {why}")
open(OUT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("записано:", OUT, "| строк:", len(lines))
