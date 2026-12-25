import { describe, expect, it } from "vitest";
import {
    cellDraft, cellKey, createRowQueue, editorKind, isCellEditable, messageForError, moveSelection, needsReload, parseCellInput,
    patchRow, sameValue, saveCell, selectionAfterCommit,
} from "./cellEdit";

const col = (type, extra = {}) => ({ key: "f", label: "F", type, editable: true, linked: false, ...extra });
const err = (status, message = "") => Object.assign(new Error(message), { status });

describe("какие ячейки можно править", () => {
    it("только редактируемые и не связанные", () => {
        expect(isCellEditable(col("text"))).toBe(true);
        expect(isCellEditable(col("text", { editable: false }))).toBe(false);
        expect(isCellEditable(col("text", { linked: true }))).toBe(false);
    });

    it("процессные поля — только admin и manager", () => {
        const amount = col("number", { manager_only: true });
        expect(isCellEditable(amount, { canManage: false })).toBe(false);
        expect(isCellEditable(amount, { canManage: true })).toBe(true);
    });

    it("таблица только для чтения не правится целиком", () => {
        expect(isCellEditable(col("text"), { canEditRows: false })).toBe(false);
        expect(isCellEditable(col("text"), { canEditRows: true })).toBe(true);
    });

    it("служебное время и неизвестные типы править нельзя", () => {
        expect(isCellEditable(col("datetime", { editable: false }))).toBe(false);
        expect(isCellEditable(col("strange"))).toBe(false);
        expect(editorKind(col("datetime", { editable: false }))).toBeNull();
        expect(editorKind(col("datetime"))).toBe("datetime");
    });

    it("подбор редактора по типу", () => {
        const kinds = Object.fromEntries(["text", "number", "date", "select", "boolean", "user", "client", "deal"].map(t => [t, editorKind(col(t))]));
        expect(kinds).toEqual({ text: "text", number: "number", date: "date", select: "select", boolean: "boolean", user: "user", client: "id", deal: "id" });
    });
});

describe("разбор введённого значения", () => {
    it("текст: пробелы обрезаются, пустое очищает", () => {
        expect(parseCellInput(col("text"), "  Роутер ")).toEqual({ ok: true, value: "Роутер" });
        expect(parseCellInput(col("text"), "   ")).toEqual({ ok: true, value: null });
        expect(parseCellInput(col("text"), null)).toEqual({ ok: true, value: null });
    });

    it("число: запятая и пробелы, пустое очищает, текст отвергается", () => {
        expect(parseCellInput(col("number"), "1 234,5")).toEqual({ ok: true, value: 1234.5 });
        expect(parseCellInput(col("number"), "0")).toEqual({ ok: true, value: 0 });
        expect(parseCellInput(col("number"), "")).toEqual({ ok: true, value: null });
        for (const bad of ["abc", "1,2,3", "Infinity"]) expect(parseCellInput(col("number"), bad).ok).toBe(false);
    });

    it("id связей — положительные целые", () => {
        for (const type of ["user", "client", "deal"]) {
            expect(parseCellInput(col(type), "42")).toEqual({ ok: true, value: 42 });
            expect(parseCellInput(col(type), "")).toEqual({ ok: true, value: null });
            for (const bad of ["0", "-1", "4,5", "abc"]) expect(parseCellInput(col(type), bad).ok).toBe(false);
        }
    });

    it("дата, список и флажок", () => {
        expect(parseCellInput(col("date"), "2026-11-21")).toEqual({ ok: true, value: "2026-11-21" });
        expect(parseCellInput(col("date"), "21.11.2026").ok).toBe(false);
        expect(parseCellInput(col("date"), "")).toEqual({ ok: true, value: null });
        const select = col("select", { options: ["Новый", "БУ"] });
        expect(parseCellInput(select, "БУ")).toEqual({ ok: true, value: "БУ" });
        expect(parseCellInput(select, "Сломан").ok).toBe(false);
        expect(parseCellInput(select, "")).toEqual({ ok: true, value: null });
        expect(parseCellInput(col("boolean"), false)).toEqual({ ok: true, value: false }); // false — значение, не очистка
        expect(parseCellInput(col("boolean"), "да").ok).toBe(false);
    });

    it("колонку без редактора принять нельзя", () => {
        expect(parseCellInput(col("datetime"), "2026-11-21").ok).toBe(false);
    });

    it("начальный текст редактора: число с запятой, пусто — пустая строка, ноль остаётся нулём", () => {
        expect(cellDraft(1234.5, col("number"))).toBe("1234,5");
        expect(cellDraft(0, col("number"))).toBe("0");
        expect(cellDraft(null, col("text"))).toBe("");
        expect(cellDraft("Роутер", col("text"))).toBe("Роутер");
        expect(cellDraft("2026-11-21", col("date"))).toBe("2026-11-21");
    });

    it("сравнение значений: пусто и null одно и то же, ноль и false — нет", () => {
        expect(sameValue(null, "")).toBe(true);
        expect(sameValue(undefined, null)).toBe(true);
        expect(sameValue(0, null)).toBe(false);
        expect(sameValue(false, null)).toBe(false);
        expect(sameValue("a", "a")).toBe(true);
        expect(sameValue(5, 5)).toBe(true);
        expect(sameValue(5, 6)).toBe(false);
    });
});

describe("строки и сообщения", () => {
    it("patchRow меняет только одну строку и не трогает исходный массив", () => {
        const items = [{ _id: 1, name: "a" }, { _id: 2, name: "b" }];
        const next = patchRow(items, 2, { name: "B", _version: "v2" });
        expect(next).toEqual([{ _id: 1, name: "a" }, { _id: 2, name: "B", _version: "v2" }]);
        expect(items[1]).toEqual({ _id: 2, name: "b" });
        expect(next[0]).toBe(items[0]);
    });

    it("сообщения об ошибках понятны, а сервер даёт детали для 403 и 422", () => {
        expect(messageForError(err(409))).toMatch(/уже изменили/u);
        expect(messageForError(err(403, "Править может ответственный"))).toBe("Править может ответственный");
        expect(messageForError(err(403))).toMatch(/Нет прав/u);
        expect(messageForError(err(404))).toMatch(/не найдена/u);
        expect(messageForError(err(422, "Колонка «Сумма»: нужно число"))).toBe("Колонка «Сумма»: нужно число");
        expect(messageForError(err(500))).toBe("Не удалось сохранить");
        expect(messageForError(new Error("Сеть недоступна"))).toBe("Сеть недоступна");
        expect(messageForError(undefined)).toBe("Не удалось сохранить");
    });

    it("перечитывать строку нужно после конфликта и исчезновения, но не после отказа в правах", () => {
        expect(needsReload(err(409))).toBe(true);
        expect(needsReload(err(404))).toBe(true);
        expect(needsReload(err(403))).toBe(false);
        expect(needsReload(err(422))).toBe(false);
        expect(needsReload(undefined)).toBe(false);
    });

    it("ключ ячейки", () => {
        expect(cellKey(7, "phone")).toBe("7:phone");
    });
});

describe("saveCell", () => {
    it("успех: возвращает обновлённую строку и новую версию, отправляет версию строки", async () => {
        const sent = [];
        const patchCell = async payload => { sent.push(payload); return { version: "v2", row: { _id: 5, _version: "v2", phone: "123" } }; };
        const outcome = await saveCell({ rowId: 5, field: "phone", value: "123", version: "v1", patchCell });
        expect(sent).toEqual([{ rowId: 5, field: "phone", value: "123", version: "v1" }]);
        expect(outcome).toEqual({ status: "saved", row: { _id: 5, _version: "v2", phone: "123" }, version: "v2" });
    });

    it("конфликт версий: ошибка с текстом и просьбой перечитать", async () => {
        const outcome = await saveCell({ rowId: 5, field: "phone", value: "1", version: "old", patchCell: async () => { throw err(409, "Строку уже изменили"); } });
        expect(outcome.status).toBe("error");
        expect(outcome.reload).toBe(true);
        expect(outcome.message).toMatch(/уже изменили/u);
    });

    it("отказ в правах: без перечитывания, с текстом сервера", async () => {
        const outcome = await saveCell({ rowId: 5, field: "amount", value: 1, version: "v", patchCell: async () => { throw err(403, "Только admin и manager"); } });
        expect(outcome).toMatchObject({ status: "error", reload: false, message: "Только admin и manager" });
    });
});

describe("очередь правок по строке", () => {
    const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

    it("правки одной строки идут строго друг за другом", async () => {
        const queue = createRowQueue();
        const log = [];
        const task = (name, ms) => async () => { log.push(`start ${name}`); await delay(ms); log.push(`end ${name}`); return name; };
        const results = await Promise.all([queue.run(1, task("a", 30)), queue.run(1, task("b", 5)), queue.run(1, task("c", 1))]);
        expect(results).toEqual(["a", "b", "c"]);
        expect(log).toEqual(["start a", "end a", "start b", "end b", "start c", "end c"]);
    });

    it("разные строки не ждут друг друга", async () => {
        const queue = createRowQueue();
        const log = [];
        const slow = queue.run(1, async () => { await delay(30); log.push("row1"); });
        const fast = queue.run(2, async () => { await delay(1); log.push("row2"); });
        await Promise.all([slow, fast]);
        expect(log).toEqual(["row2", "row1"]);
    });

    it("сбой одной правки не блокирует следующие", async () => {
        const queue = createRowQueue();
        const failed = queue.run(1, async () => { throw new Error("boom"); });
        const after = queue.run(1, async () => "ok");
        await expect(failed).rejects.toThrow("boom");
        await expect(after).resolves.toBe("ok");
    });

    it("вторая правка получает версию, которую вернула первая", async () => {
        const queue = createRowQueue();
        const versions = new Map([[1, "v1"]]);
        const seen = [];
        let counter = 1;
        const patchCell = async ({ version }) => { seen.push(version); counter += 1; return { version: `v${counter}`, row: { _id: 1 } }; };
        const edit = value => queue.run(1, async () => {
            const outcome = await saveCell({ rowId: 1, field: "f", value, version: versions.get(1), patchCell });
            if (outcome.status === "saved") versions.set(1, outcome.version);
            return outcome;
        });
        await Promise.all([edit("a"), edit("b"), edit("c")]);
        expect(seen).toEqual(["v1", "v2", "v3"]); // без очереди все три ушли бы с v1 и два получили бы 409
    });
});

describe("навигация по ячейкам", () => {
    it("стрелки двигают выделение и не выходят за таблицу", () => {
        const at = (r, c) => ({ r, c });
        expect(moveSelection(at(1, 1), "ArrowUp", 3, 4)).toEqual(at(0, 1));
        expect(moveSelection(at(0, 1), "ArrowUp", 3, 4)).toEqual(at(0, 1));
        expect(moveSelection(at(2, 1), "ArrowDown", 3, 4)).toEqual(at(2, 1));
        expect(moveSelection(at(1, 0), "ArrowLeft", 3, 4)).toEqual(at(1, 0));
        expect(moveSelection(at(1, 3), "ArrowRight", 3, 4)).toEqual(at(1, 3));
        expect(moveSelection(at(1, 2), "Home", 3, 4)).toEqual(at(1, 0));
        expect(moveSelection(at(1, 1), "End", 3, 4)).toEqual(at(1, 3));
        expect(moveSelection(at(1, 1), "q", 3, 4)).toEqual(at(1, 1));
    });

    it("без выделения или в пустой таблице ничего не двигается", () => {
        expect(moveSelection(null, "ArrowDown", 3, 4)).toBeNull();
        expect(moveSelection({ r: 0, c: 0 }, "ArrowDown", 0, 4)).toEqual({ r: 0, c: 0 });
    });

    it("после правки: Enter вниз, Tab вправо с переносом, Shift+Tab влево с переносом", () => {
        expect(selectionAfterCommit({ r: 0, c: 1 }, "enter", 3, 4)).toEqual({ r: 1, c: 1 });
        expect(selectionAfterCommit({ r: 2, c: 1 }, "enter", 3, 4)).toEqual({ r: 2, c: 1 });
        expect(selectionAfterCommit({ r: 0, c: 1 }, "tab", 3, 4)).toEqual({ r: 0, c: 2 });
        expect(selectionAfterCommit({ r: 0, c: 3 }, "tab", 3, 4)).toEqual({ r: 1, c: 0 });
        expect(selectionAfterCommit({ r: 2, c: 3 }, "tab", 3, 4)).toEqual({ r: 2, c: 3 });
        expect(selectionAfterCommit({ r: 1, c: 0 }, "shift-tab", 3, 4)).toEqual({ r: 0, c: 3 });
        expect(selectionAfterCommit({ r: 0, c: 0 }, "shift-tab", 3, 4)).toEqual({ r: 0, c: 0 });
        expect(selectionAfterCommit({ r: 1, c: 1 }, "blur", 3, 4)).toEqual({ r: 1, c: 1 });
    });
});

describe("дата и время", () => {
    it("время без пояса считается UTC и не меняется от открытия редактора", () => {
        const stored = "2026-12-25T09:30:00";
        const parsed = parseCellInput(col("datetime"), cellDraft(stored, col("datetime")));
        expect(sameValue(stored, parsed.value)).toBe(true);
        expect(parseCellInput(col("datetime"), "2026-11-21").ok).toBe(false);
    });
});
