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
const { apiRequest, AuthExpiredError, getAccessToken, getRefreshToken, saveTokens } = await import("./api.js");

const json = (status, body = {}) => ({
    ok: status >= 200 && status < 300, status,
    headers: { get: () => "application/json" },
    json: async () => body, text: async () => JSON.stringify(body),
});

beforeEach(() => { store.clear(); reload.mockClear(); saveTokens("old-access", "old-refresh"); });
afterEach(() => { vi.stubGlobal("fetch", undefined); });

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
