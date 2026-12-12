# tests/test_auth_required.py
"""Каждый маршрут API требует вход, кроме явного списка открытых (находка C2 аудита: матрица доступа).

Проверка статическая: смотрим дерево зависимостей каждого маршрута целого приложения. Новый маршрут без get_current_user
(или без зависимости, которая его включает) попадёт в этот тест и потребует осознанного решения: либо добавить вход,
либо внести маршрут в PUBLIC с причиной."""

from fastapi.routing import APIRoute

from src.main import app

# (метод, путь) -> почему маршрут открыт
PUBLIC = {
    ("GET", "/health"): "проверка живости для оркестратора",
    ("GET", "/metrics"): "Prometheus; доступ ограничивает _verify_metrics_access (токен или внутренняя сеть)",
    ("POST", "/api/auth/login"): "вход",
    ("POST", "/api/auth/login/2fa"): "второй шаг входа",
    ("POST", "/api/auth/refresh"): "обновление токена по refresh-токену",
    ("POST", "/api/auth/register"): "регистрация (по приглашению или если разрешена настройками)",
    ("GET", "/api/auth/registration-options"): "что показать на экране регистрации",
    ("GET", "/api/auth/invite/{token}"): "проверка приглашения до регистрации",
    ("GET", "/api/users/{user_id}/avatar"): "картинка для <img>: браузер не передаёт заголовок Authorization",
    ("GET", "/api/push/vapid-public-key"): "публичный ключ для подписки на push",
    ("GET", "/api/calendar/feed.ics"): "лента календаря открывается по секретному токену в адресе",
}


def _dependency_names(dependant) -> set[str]:
    names: set[str] = set()
    for sub in dependant.dependencies:
        names.add(getattr(sub.call, "__name__", str(sub.call)))
        names |= _dependency_names(sub)
    return names


def _routes() -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = {}
    for route in app.routes:
        if isinstance(route, APIRoute):
            deps = _dependency_names(route.dependant)
            for method in route.methods - {"HEAD", "OPTIONS"}:
                found[(method, route.path)] = deps
    return found


def test_there_are_routes_to_check():
    assert len(_routes()) > 150


def test_every_route_requires_login_or_is_listed_public():
    unprotected = sorted(
        f"{method} {path}"
        for (method, path), deps in _routes().items()
        if "get_current_user" not in deps and (method, path) not in PUBLIC
    )
    assert not unprotected, (
        "Маршруты без проверки входа:\n  "
        + "\n  ".join(unprotected)
        + "\nДобавьте Depends(get_current_user) или, если маршрут открыт намеренно, внесите его в PUBLIC с причиной."
    )


def test_public_list_has_no_stale_entries():
    routes = _routes()
    stale = sorted(f"{m} {p}" for (m, p) in PUBLIC if (m, p) not in routes)
    assert not stale, f"В PUBLIC есть маршруты, которых уже нет: {stale}"


def test_public_routes_are_really_public():
    """Если открытый маршрут вдруг получил get_current_user, список надо обновить, а не держать устаревшим."""
    routes = _routes()
    now_protected = sorted(f"{m} {p}" for (m, p) in PUBLIC if "get_current_user" in routes.get((m, p), set()))
    assert not now_protected, f"Эти маршруты уже требуют вход, уберите их из PUBLIC: {now_protected}"
