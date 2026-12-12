import { afterEach, describe, expect, it, vi } from "vitest";
import { isChunkLoadError, loadNamed, shouldReloadAfterChunkError } from "./lazyNamed.js";

const memoryStorage = (initial = {}) => {
    const data = { ...initial };
    return { getItem: k => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = String(v); }, data };
};

afterEach(() => vi.unstubAllGlobals());

describe("isChunkLoadError", () => {
    it("узнаёт сообщения браузеров об ошибке загрузки модуля", () => {
        expect(isChunkLoadError(new TypeError("Failed to fetch dynamically imported module: https://x/assets/A-1.js"))).toBe(true);
        expect(isChunkLoadError(new TypeError("error loading dynamically imported module"))).toBe(true);
        expect(isChunkLoadError(new TypeError("Importing a module script failed."))).toBe(true);
        expect(isChunkLoadError({ message: "ChunkLoadError: Loading chunk 3 failed" })).toBe(true);
    });

    it("обычные ошибки приложения не принимает за устаревший чанк", () => {
        expect(isChunkLoadError(new Error("Cannot read properties of undefined"))).toBe(false);
        expect(isChunkLoadError(undefined)).toBe(false);
        expect(isChunkLoadError(null)).toBe(false);
    });
});

describe("shouldReloadAfterChunkError", () => {
    it("первый раз разрешает перезагрузку и запоминает время", () => {
        const s = memoryStorage();
        expect(shouldReloadAfterChunkError(s, 1_000_000)).toBe(true);
        expect(s.data.spisok_chunk_reload_at).toBe("1000000");
    });

    it("повторно в течение 15 секунд не перезагружает: защита от бесконечного цикла", () => {
        const s = memoryStorage({ spisok_chunk_reload_at: "1000000" });
        expect(shouldReloadAfterChunkError(s, 1_000_000 + 14_999)).toBe(false);
        expect(shouldReloadAfterChunkError(s, 1_000_000 + 15_000)).toBe(true);
    });

    it("недоступное хранилище не ломает: просто не перезагружаем", () => {
        const broken = { getItem: () => { throw new Error("denied"); }, setItem: () => {} };
        expect(shouldReloadAfterChunkError(broken)).toBe(false);
    });
});

describe("loadNamed", () => {
    it("возвращает именованный экспорт как default", async () => {
        const Comp = () => null;
        await expect(loadNamed(async () => ({ Comp }), "Comp")).resolves.toEqual({ default: Comp });
    });

    it("нет нужного экспорта: понятная ошибка, а не молчаливый undefined", async () => {
        await expect(loadNamed(async () => ({ Other: () => null }), "Comp")).rejects.toThrow("нет экспорта «Comp»");
    });

    it("устаревший чанк: один раз перезагружает страницу, ошибку не показывает", async () => {
        const reload = vi.fn();
        const storage = memoryStorage();
        vi.stubGlobal("window", { sessionStorage: storage, location: { reload } });
        const result = loadNamed(() => Promise.reject(new TypeError("Failed to fetch dynamically imported module: x")), "Comp");
        const settled = await Promise.race([result.then(() => "resolved", () => "rejected"), new Promise(r => setTimeout(() => r("pending"), 50))]);
        expect(settled).toBe("pending"); // промис намеренно не завершается — идёт перезагрузка
        expect(reload).toHaveBeenCalledTimes(1);
    });

    it("устаревший чанк повторно сразу после перезагрузки: ошибка доходит до границы, цикла нет", async () => {
        const reload = vi.fn();
        const storage = memoryStorage({ spisok_chunk_reload_at: String(Date.now()) });
        vi.stubGlobal("window", { sessionStorage: storage, location: { reload } });
        await expect(loadNamed(() => Promise.reject(new TypeError("Failed to fetch dynamically imported module")), "Comp")).rejects.toThrow();
        expect(reload).not.toHaveBeenCalled();
    });

    it("прочие ошибки загрузки не вызывают перезагрузку", async () => {
        const reload = vi.fn();
        vi.stubGlobal("window", { sessionStorage: memoryStorage(), location: { reload } });
        await expect(loadNamed(() => Promise.reject(new Error("синтаксическая ошибка в модуле")), "Comp")).rejects.toThrow("синтаксическая");
        expect(reload).not.toHaveBeenCalled();
    });
});
