import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// api.js читает localStorage и window при загрузке: подставляем их до импорта модуля
const store = new Map();
const reload = vi.fn();
vi.stubGlobal("localStorage", {
    getItem: key => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => { store.set(key, String(value)); },
    removeItem: key => { store.delete(key); },
});
vi.stubGlobal("window", { location: { origin: "http://localhost", reload } });
const { apiRequest, AuthExpiredError, downloadFile, getAccessToken, getRefreshToken, saveTokens } = await import("./api.js");

const json = (status, body = {}) => ({
    ok: status >= 200 && status < 300, status,
    headers: { get: () => "application/json" },
    json: async () => body, text: async () => JSON.stringify(body),
});

beforeEach(() => { store.clear(); reload.mockClear(); saveTokens("old-access", "old-refresh"); });
afterEach(() => { vi.stubGlobal("fetch", undefined); });

describe("браузерный кэш", () => {
    it("GET списка задач и скачивание уходят с cache: no-store, чтобы после обновления страницы не показывался старый статус", async () => {
        const fetchMock = vi.fn(async () => json(200, { items: [] }));
        vi.stubGlobal("fetch", fetchMock);
        await apiRequest({ path: "/tasks/filter?page=1", token: "old-access" });
        expect(fetchMock.mock.calls[0][1].cache).toBe("no-store");
    });
});

describe("apiRequest при протухшем токене", () => {
    it("refresh не удался: запрос отклоняется ошибкой авторизации, токены очищены, страница перезагружена", async () => {
        const fetchMock = vi.fn(async url => (String(url).endsWith("/auth/refresh") ? json(401) : json(401)));
        vi.stubGlobal("fetch", fetchMock);
        const result = apiRequest({ path: "/tasks/1", method: "DELETE", token: "old-access" });
        await expect(result).rejects.toBeInstanceOf(AuthExpiredError);
        await expect(result).rejects.toMatchObject({ status: 401, name: "AuthExpiredError" });
        expect(getAccessToken()).toBeNull();
        expect(getRefreshToken()).toBeNull();
        expect(reload).toHaveBeenCalledTimes(1);
        expect(fetchMock.mock.calls.map(c => String(c[0]).replace(/^.*\/api/, ""))).toEqual(["/tasks/1", "/auth/refresh"]);
    });

    it("вызывающий код попадает в catch и может откатить оптимистичное изменение", async () => {
        vi.stubGlobal("fetch", vi.fn(async () => json(401)));
        let state = ["задача"];
        const optimisticDelete = async () => {
            const before = state;
            state = [];
            try {
                await apiRequest({ path: "/tasks/1", method: "DELETE", token: "old-access" });
            } catch {
                state = before; // откат
                return "rolled back";
            }
            return "kept";
        };
        expect(await optimisticDelete()).toBe("rolled back");
        expect(state).toEqual(["задача"]);
    });

    it("refresh удался: исходный запрос повторяется с новым токеном и возвращает данные", async () => {
        const fetchMock = vi.fn(async (url, init) => {
            if (String(url).endsWith("/auth/refresh")) return json(200, { access_token: "new-access", refresh_token: "new-refresh" });
            return init.headers.Authorization === "Bearer new-access" ? json(200, { ok: true }) : json(401);
        });
        vi.stubGlobal("fetch", fetchMock);
        await expect(apiRequest({ path: "/tasks", token: "old-access" })).resolves.toEqual({ ok: true });
        expect(getAccessToken()).toBe("new-access");
        expect(getRefreshToken()).toBe("new-refresh");
        expect(reload).not.toHaveBeenCalled();
        expect(fetchMock).toHaveBeenCalledTimes(3);
    });

    it("повторный запрос снова вернул 401: бесконечного цикла нет, возвращается обычная ошибка запроса", async () => {
        const fetchMock = vi.fn(async url => (String(url).endsWith("/auth/refresh") ? json(200, { access_token: "n", refresh_token: "r" }) : json(401, { detail: "Недействительный токен" })));
        vi.stubGlobal("fetch", fetchMock);
        await expect(apiRequest({ path: "/tasks", token: "old-access" })).rejects.not.toBeInstanceOf(AuthExpiredError);
        expect(fetchMock).toHaveBeenCalledTimes(3); // запрос, refresh, повтор: и всё
    });

    it("запрос без токена с 401 не запускает refresh и не перезагружает страницу (логин с неверным паролем)", async () => {
        const fetchMock = vi.fn(async () => json(401, { detail: "Неверный пароль" }));
        vi.stubGlobal("fetch", fetchMock);
        await expect(apiRequest({ path: "/auth/login", method: "POST", body: { username: "u", password: "p" } })).rejects.not.toBeInstanceOf(AuthExpiredError);
        expect(reload).not.toHaveBeenCalled();
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it("другие ошибки сервера не трактуются как конец сессии", async () => {
        vi.stubGlobal("fetch", vi.fn(async () => json(403, { detail: "Нет доступа" })));
        const result = apiRequest({ path: "/tasks/1", token: "old-access" });
        await expect(result).rejects.not.toBeInstanceOf(AuthExpiredError);
        expect(getAccessToken()).toBe("old-access");
        expect(reload).not.toHaveBeenCalled();
    });
});

// ─── Ответ не в JSON (страница шлюза) ────────────────────────────────────────
const raw = (status, text) => ({
    ok: status >= 200 && status < 300, status,
    headers: { get: () => "text/html" },
    json: async () => { throw new SyntaxError("not json"); }, text: async () => text,
});

describe("apiRequest: ответ не в JSON", () => {
    it("502 со страницей шлюза даёт ошибку со статусом, а не SyntaxError", async () => {
        vi.stubGlobal("fetch", vi.fn(async () => raw(502, "<html>Bad Gateway</html>")));
        const err = await apiRequest({ path: "/tasks", token: "old-access" }).catch(e => e);
        expect(err).not.toBeInstanceOf(SyntaxError);
        expect(err.status).toBe(502);
        expect(err.message).toBe("Ошибка 502");
    });

    it("успешный статус, но тело не JSON: понятная ошибка со статусом", async () => {
        vi.stubGlobal("fetch", vi.fn(async () => raw(200, "<html>proxy</html>")));
        const err = await apiRequest({ path: "/tasks", token: "old-access" }).catch(e => e);
        expect(err.message).toBe("Сервер вернул некорректный ответ");
        expect(err.status).toBe(200);
    });

    it("пустое тело (204) по-прежнему возвращает null", async () => {
        vi.stubGlobal("fetch", vi.fn(async () => raw(204, "")));
        await expect(apiRequest({ path: "/tasks/1", method: "DELETE", token: "old-access" })).resolves.toBeNull();
    });
});

// ─── downloadFile ─────────────────────────────────────────────────────────────
const file = (status, { body = {}, name = "export.csv" } = {}) => ({
    ok: status >= 200 && status < 300, status,
    headers: { get: h => (h === "Content-Disposition" ? `attachment; filename="${name}"` : null) },
    json: async () => body, blob: async () => ({ size: 3 }),
});

describe("downloadFile", () => {
    let link;
    beforeEach(() => {
        link = { click: vi.fn(), remove: vi.fn() };
        vi.stubGlobal("document", { createElement: () => link, body: { appendChild: vi.fn() } });
        window.URL = { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() };
    });

    it("успешное скачивание: имя берётся из Content-Disposition, токен не трогается", async () => {
        const fetchMock = vi.fn(async () => file(200, { name: "clients.csv" }));
        vi.stubGlobal("fetch", fetchMock);
        await downloadFile({ path: "/clients/export", token: "old-access" });
        expect(link.download).toBe("clients.csv");
        expect(link.click).toHaveBeenCalledTimes(1);
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it("401: токен обновляется и скачивание повторяется с новым токеном", async () => {
        const fetchMock = vi.fn(async (url, init) => {
            if (String(url).endsWith("/auth/refresh")) return json(200, { access_token: "new-access", refresh_token: "new-refresh" });
            return init.headers.Authorization === "Bearer new-access" ? file(200) : file(401);
        });
        vi.stubGlobal("fetch", fetchMock);
        await downloadFile({ path: "/deals/export", token: "old-access" });
        expect(link.click).toHaveBeenCalledTimes(1);
        expect(getAccessToken()).toBe("new-access");
        expect(reload).not.toHaveBeenCalled();
        expect(fetchMock).toHaveBeenCalledTimes(3);
    });

    it("401 и refresh не удался: AuthExpiredError, токены очищены, страница перезагружена, файл не отдан", async () => {
        vi.stubGlobal("fetch", vi.fn(async () => file(401)));
        const err = await downloadFile({ path: "/deals/export", token: "old-access" }).catch(e => e);
        expect(err).toBeInstanceOf(AuthExpiredError);
        expect(getAccessToken()).toBeNull();
        expect(reload).toHaveBeenCalledTimes(1);
        expect(link.click).not.toHaveBeenCalled();
    });

    it("повторный запрос снова 401: бесконечного цикла нет", async () => {
        const fetchMock = vi.fn(async url => (String(url).endsWith("/auth/refresh") ? json(200, { access_token: "n", refresh_token: "r" }) : file(401, { body: { detail: "Нет доступа" } })));
        vi.stubGlobal("fetch", fetchMock);
        const err = await downloadFile({ path: "/x", token: "old-access" }).catch(e => e);
        expect(err.status).toBe(401);
        expect(fetchMock).toHaveBeenCalledTimes(3);
    });

    it("403 с текстом сервера: ошибка со статусом и сообщением, без refresh", async () => {
        const fetchMock = vi.fn(async () => file(403, { body: { detail: "For administrator only" } }));
        vi.stubGlobal("fetch", fetchMock);
        const err = await downloadFile({ path: "/clients/export", token: "old-access" }).catch(e => e);
        expect(err.status).toBe(403);
        expect(err.message).toBe("For administrator only");
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(reload).not.toHaveBeenCalled();
    });

    it("422 с detail-массивом превращается в читаемую строку, а не [object Object]", async () => {
        vi.stubGlobal("fetch", vi.fn(async () => file(422, { body: { detail: [{ msg: "поле обязательно" }, { msg: "неверный формат" }] } })));
        const err = await downloadFile({ path: "/x", token: "old-access" }).catch(e => e);
        expect(err.message).toBe("поле обязательно; неверный формат");
    });

    it("502 без JSON в теле: ошибка со статусом", async () => {
        vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 502, headers: { get: () => null }, json: async () => { throw new SyntaxError("x"); } })));
        const err = await downloadFile({ path: "/x", token: "old-access" }).catch(e => e);
        expect(err.status).toBe(502);
        expect(err.message).toBe("Ошибка 502");
    });
});
