import { describe, expect, it, vi } from "vitest";

vi.stubGlobal("localStorage", { getItem: () => null, setItem: () => {}, removeItem: () => {} });
vi.stubGlobal("window", { location: { origin: "http://localhost", reload: () => {} } });
const { AuthExpiredError } = await import("../api.js");
const { isSessionError, loadErrorMessage } = await import("./loadErrors.js");

const httpError = (status, message = `Ошибка ${status}`) => Object.assign(new Error(message), { status });

describe("isSessionError", () => {
    it("конец сессии: AuthExpiredError и любой 401", () => {
        expect(isSessionError(new AuthExpiredError())).toBe(true);
        expect(isSessionError(httpError(401, "Invalid or expired token"))).toBe(true);
    });

    it("403, 404, 422 и 500 сессию не заканчивают", () => {
        for (const s of [403, 404, 422, 500, 502]) expect(isSessionError(httpError(s))).toBe(false);
    });

    it("текст сообщения роли не играет: слово invalid или число 403 в detail не разлогинивают", () => {
        expect(isSessionError(httpError(400, "invalid date format"))).toBe(false);
        expect(isSessionError(httpError(400, "Задача 403 не найдена"))).toBe(false);
        expect(isSessionError(new Error("invalid"))).toBe(false);
    });

    it("не падает на пустом значении", () => {
        expect(isSessionError(undefined)).toBe(false);
        expect(isSessionError(null)).toBe(false);
    });
});

describe("loadErrorMessage: 403, 500 и обрыв сети не выглядят как пустой список", () => {
    it("403 — нет доступа", () => {
        expect(loadErrorMessage("группы", httpError(403))).toBe("Нет доступа: не удалось загрузить группы.");
    });

    it("5xx — сервер не смог, с кодом", () => {
        expect(loadErrorMessage("теги", httpError(500))).toBe("Сервер не смог загрузить теги (ошибка 500). Попробуйте позже.");
        expect(loadErrorMessage("теги", httpError(502))).toContain("ошибка 502");
    });

    it("нет статуса (fetch упал, сеть недоступна) — нет связи", () => {
        expect(loadErrorMessage("проекты", new TypeError("Failed to fetch"))).toBe("Нет связи с сервером: не удалось загрузить проекты.");
    });

    it("прочие ошибки сохраняют текст сервера", () => {
        expect(loadErrorMessage("задачи", httpError(422, "size: слишком большой"))).toBe("Не удалось загрузить задачи: size: слишком большой");
    });
});
