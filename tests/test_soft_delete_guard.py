# tests/test_soft_delete_guard.py
"""Защита от повторения пункта B3 аудита: запрос к модели с мягким удалением без фильтра по `deleted_at`.

Тест просматривает код в src/ и находит функции, где есть запрос (select/update/delete/count/get) к модели с
мягким удалением, а ни `not_deleted_filter()`, ни `deleted_at` во всей функции не встречаются. Такие места либо
ошибка (корзина «протекает» в списки, счётчики и блокировки), либо осознанное исключение: тогда внесите его в
ALLOWED ниже вместе с причиной. Тест статический и не заменяет проверку поведения: он ловит только забытый фильтр
и не знает, какой именно условие нужно в сложных запросах."""

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

# (файл относительно src, функция) -> почему здесь запрос без фильтра — это нормально
ALLOWED = {
    ("repositories/groups_repository.py", "delete_group"): (
        "задачи из корзины тоже отвязываются: иначе внешний ключ не даст удалить группу"
    ),
    ("services/table_tasks_source.py", "_checklist_progress"): "подзапрос коррелирован с задачей внешнего запроса",
    ("ai/tools/tasks.py", "_search_condition"): "видимость задает _visible_tasks(ctx): там deleted_at IS NULL",
    ("ai/tools/tasks.py", "_search_tasks"): "видимость задает _visible_tasks(ctx): там deleted_at IS NULL",
    ("admin/views/trash_admin.py", "details_query"): "корзина: удалённые и нужны",
    ("services/activity_service.py", "get_feed"): "подписи событий истории, в том числе удалённых сущностей",
    ("repositories/deal_repository.py", "get_stage_names"): "подписи этапов в истории сделок, в том числе удалённых",
    ("repositories/deal_repository.py", "get_stages_by_ids"): "подписи этапов в истории сделок, в том числе удалённых",
    ("repositories/task_repository.py", "get_by_id_include_deleted"): "корзина и восстановление",
    ("repositories/scheduled_event_repository.py", "client_names"): "подписи клиентов (в том числе удалённых)",
    (
        "repositories/other_repositories.py",
        "get_comment_with_relations",
    ): "уведомление о только что созданном комментарии",
}

QUERY = re.compile(r"\b(select|update|delete|exists)\s*\(|\.get\(|\.scalar\(|func\.count|\.execute\(")
FILTER = re.compile(r"not_deleted_filter|deleted_at|is_deleted")


def _soft_delete_models() -> set[str]:
    """Классы моделей, у которых есть мягкое удаление: наследуют SoftDeleteMixin или сами объявляют deleted_at."""
    names: set[str] = set()
    for path in (SRC / "models").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef) or node.name == "SoftDeleteMixin":
                continue
            inherits = any(isinstance(b, ast.Name) and b.id == "SoftDeleteMixin" for b in node.bases)
            declares = any(
                isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.target.id == "deleted_at"
                for s in node.body
            )
            if inherits or declares:
                names.add(node.name)
    return names


def _unfiltered_functions() -> set[tuple[str, str]]:
    models = _soft_delete_models()
    # имя модели не как конструктор: SpisokModel(...) создаёт объект, а не читает
    model_re = re.compile(r"\b(" + "|".join(sorted(models)) + r")\b(?!\s*\()")
    found: set[tuple[str, str]] = set()
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC).as_posix()
        if rel.startswith("models/"):
            continue
        source = path.read_text(encoding="utf-8")
        for fn in ast.walk(ast.parse(source)):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = ast.get_source_segment(source, fn) or ""
            if FILTER.search(body):
                continue
            for stmt in ast.walk(fn):
                if isinstance(stmt, ast.stmt) and not isinstance(
                    stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    segment = ast.get_source_segment(source, stmt) or ""
                    if model_re.search(segment) and QUERY.search(segment):
                        found.add((rel, fn.name))
                        break
    return found


def test_detects_the_soft_delete_models():
    models = _soft_delete_models()
    assert {"SpisokModel", "ClientModel", "DealModel", "CommentModel", "ScheduledEventModel"} <= models


def test_every_query_to_soft_delete_model_is_filtered_or_explained():
    unexplained = sorted(_unfiltered_functions() - set(ALLOWED))
    assert not unexplained, (
        "Запрос к модели с мягким удалением без фильтра deleted_at (корзина попадёт в списки, счётчики, блокировки):\n"
        + "\n".join(f"  {f} :: {name}" for f, name in unexplained)
        + "\nДобавьте .where(Model.not_deleted_filter()) или, если так задумано, внесите в ALLOWED с причиной."
    )


def test_allowed_list_has_no_stale_entries():
    """Исключение, которого в коде уже нет (функцию переименовали или исправили), убираем из списка."""
    stale = sorted(set(ALLOWED) - _unfiltered_functions())
    assert not stale, f"Устаревшие записи ALLOWED: {stale}"
