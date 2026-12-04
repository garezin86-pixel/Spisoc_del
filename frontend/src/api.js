export const API_BASE = import.meta.env.VITE_API_BASE || "/api";

// Ссылка на SQLAdmin (меню пользователя). Ничего подгонять под окружение не нужно:
//   * по умолчанию относительная "/admin/" — на проде интерфейс и админку отдаёт один и тот же
//     сервер (Render, Docker, за reverse proxy), а в разработке запрос идёт через dev-прокси
//     Vite (см. vite.config.js, правило "/admin");
//   * если API вынесен на другой домен (VITE_API_BASE=https://api.example.com), админка берётся
//     оттуда же: https://api.example.com/admin/;
//   * явная VITE_ADMIN_URL перекрывает всё (нестандартный адрес админки).
function resolveAdminUrl() {
    const explicit = import.meta.env.VITE_ADMIN_URL;
    if (explicit) return explicit;
    try {
        const api = new URL(API_BASE, window.location.origin);
        if (api.origin !== window.location.origin) return `${api.origin}/admin/`;
    } catch {
        // некорректный VITE_API_BASE — остаёмся на относительной ссылке
    }
    return "/admin/";
}

export const ADMIN_URL = resolveAdminUrl();

// ─── Ключи хранилища ──────────────────────────────────────────────────────────
const TOKEN_KEY = "spisoc_token";
const REFRESH_TOKEN_KEY = "spisoc_refresh_token";

export function getAccessToken() {
    return localStorage.getItem(TOKEN_KEY);
}

export function getRefreshToken() {
    return localStorage.getItem(REFRESH_TOKEN_KEY);
}

export function saveTokens(accessToken, refreshToken) {
    localStorage.setItem(TOKEN_KEY, accessToken);
    if (refreshToken) {
        localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
    }
}

export function clearTokens() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_TOKEN_KEY);
}

// ─── Базовый парсер ответа ────────────────────────────────────────────────────
function extractErrorMessage(data, status) {
    const detail = data?.detail ?? data?.message;
    if (!detail) return `Ошибка ${status}`;
    if (typeof detail === "string") return detail;
    // FastAPI 422 отдаёт detail как массив {loc, msg, type} — а не строку,
    // из-за чего new Error(detail) превращался в "[object Object]".
    if (Array.isArray(detail)) {
        return detail.map(d => (typeof d === "string" ? d : d?.msg || JSON.stringify(d))).join("; ");
    }
    return typeof detail === "object" ? (detail.msg || JSON.stringify(detail)) : String(detail);
}

async function parseResponse(response) {
    const text = await response.text();
    const data = text ? JSON.parse(text) : null;
    if (!response.ok) {
        const error = new Error(extractErrorMessage(data, response.status));
        error.status = response.status;
        throw error;
    }
    return data;
}

// ─── Флаг чтобы не запускать несколько рефрешей одновременно ─────────────────
let _isRefreshing = false;
let _refreshPromise = null;

// ─── Подписка на обновление токена ────────────────────────────────────────────
// api.js рефрешит токен "тихо" (внутри apiRequest), но само по себе React-состояние
// `token` в App.jsx об этом не узнаёт и продолжает использовать старый токен для
// всех остальных запросов — это и вызывает повторные 401 и, в худшем случае,
// refresh_token_reuse на бэкенде (второй рефреш уходит с уже использованным токеном).
// App.jsx подписывается через setTokenRefreshHandler и синхронизирует свой useState.
let _onTokenRefresh = null;
export function setTokenRefreshHandler(fn) {
    _onTokenRefresh = fn;
}

async function tryRefreshToken() {
    // Если рефреш уже идёт — ждём его результата вместо второго запроса
    if (_isRefreshing) {
        return _refreshPromise;
    }

    _isRefreshing = true;
    _refreshPromise = (async () => {
        const refreshToken = getRefreshToken();
        if (!refreshToken) {
            throw new Error("Нет refresh token");
        }

        const response = await fetch(`${API_BASE}/auth/refresh`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ refresh_token: refreshToken }),
        });

        if (!response.ok) {
            throw new Error("Refresh failed");
        }

        const data = await response.json();
        saveTokens(data.access_token, data.refresh_token);
        _onTokenRefresh?.(data.access_token);
        return data.access_token;
    })()
        .finally(() => {
            _isRefreshing = false;
            _refreshPromise = null;
        });

    return _refreshPromise;
}

// Сессия закончилась: access-токен отклонён, а обновить его не удалось. Вызывающий код получает ошибку и может откатить
// оптимистичные изменения (раньше apiRequest возвращал null, и откат не срабатывал).
export class AuthExpiredError extends Error {
    constructor() {
        super("Сессия истекла: войдите снова");
        this.name = "AuthExpiredError";
        this.status = 401;
    }
}

// ─── Основной метод запросов ──────────────────────────────────────────────────
export async function apiRequest({
    path,
    method = "GET",
    token = null,
    body = null,
    _retry = false,   // внутренний флаг — защита от бесконечного цикла
}) {
    const headers = {};
    // if (token) {
    //     headers.Authorization = `Bearer ${token}`;
    // }
    const accessToken = token || getAccessToken();
    if (accessToken) {
        headers.Authorization = `Bearer ${accessToken}`;
    }
    // FormData (загрузка файла) отправляем как есть: Content-Type с boundary браузер выставит сам
    const isForm = typeof FormData !== "undefined" && body instanceof FormData;
    if (body !== null && !isForm) {
        headers["Content-Type"] = "application/json";
    }

    const response = await fetch(`${API_BASE}${path}`, {
        method,
        headers,
        body: body === null ? null : isForm ? body : JSON.stringify(body),
    });

    // ── Автообновление токена при 401 ────────────────────────────────────────
    if (response.status === 401 && token && !_retry) {
        try {
            const newAccessToken = await tryRefreshToken();
            // Повторяем исходный запрос с новым токеном
            return apiRequest({ path, method, token: newAccessToken, body, _retry: true });
        } catch {
            // Refresh не прошёл — очищаем токены и перезагружаем страницу
            // App.jsx поймёт что token=null и покажет экран логина
            clearTokens();
            window.location.reload();
            throw new AuthExpiredError();
        }
    }

    return parseResponse(response);
}

// ─── Скачивание файла (CSV и т.п.) ────────────────────────────────────────────
// apiRequest ждёт JSON, поэтому файл забираем отдельным fetch и отдаём браузеру через временную ссылку.
export async function downloadFile({ path, token, fallbackName = "export.csv" }) {
    const response = await fetch(`${API_BASE}${path}`, {
        headers: { Authorization: `Bearer ${token || getAccessToken()}` },
    });
    if (!response.ok) {
        let message = `Ошибка ${response.status}`;
        try {
            const data = await response.json();
            if (typeof data?.detail === "string") message = data.detail;
        } catch { /* тело не JSON — оставляем код ошибки */ }
        throw new Error(message);
    }
    const blob = await response.blob();
    const match = (response.headers.get("Content-Disposition") || "").match(/filename="?([^";]+)"?/);
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = match ? match[1] : fallbackName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
}
