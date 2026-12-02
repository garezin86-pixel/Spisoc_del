import { describe, expect, it } from "vitest";
import {
    clearMatrix, describeError, errorsByCell, fillDownMatrix, inRect, normalizeDate, parsePasted, pasteSummary, planLimitError,
    planPaste, rangeToMatrix, rectCells, selectionRect,
} from "./paste";

const col = (key, type = "text", extra = {}) => ({ key, label: key.toUpperCase(), type, editable: true, linked: false, ...extra });
const columns = [col("name"), col("qty", "number"), col("day", "date"), col("ok", "boolean"), col("state", "select", { options: ["Новый", "БУ"] }), col("ro", "text", { editable: false })];
const row = (id, extra = {}) => ({ _id: id, _version: `v${id}`, name: `Имя ${id}`, qty: id, day: null, ok: false, state: null, ro: "x", ...extra });
const items = [row(10), row(11), row(12)];
const editable = c => c.editable && !c.linked;
const plan = (matrix, rect, extra = {}) => planPaste({ columns, items, rect, matrix, isEditable: editable, ...extra });
const at = (r, c) => ({ r0: r, r1: r, c0: c, c1: c });

describe("прямоугольник выделения", () => {
    it("между якорем и концом в любом направлении", () => {
        expect(selectionRect({ r: 2, c: 3 }, { r: 0, c: 1 })).toEqual({ r0: 0, r1: 2, c0: 1, c1: 3 });
        expect(selectionRect({ r: 1, c: 1 }, null)).toEqual({ r0: 1, r1: 1, c0: 1, c1: 1 });
    });
    it("размер и принадлежность", () => {
        const rect = { r0: 1, r1: 2, c0: 0, c1: 2 };
        expect(rectCells(rect)).toBe(6);
        expect(inRect(rect, 2, 2)).toBe(true);
        expect(inRect(rect, 0, 0)).toBe(false);
        expect(inRect(rect, 1, 3)).toBe(false);
    });
});

describe("normalizeDate / parsePasted", () => {
    it("даты Excel ДД.ММ.ГГГГ превращаются в ISO; несуществующие остаются как есть", () => {
        expect(normalizeDate("1.3.2026")).toBe("2026-03-01");
        expect(normalizeDate("31.12.2026")).toBe("2026-12-31");
        expect(normalizeDate("2026-03-01")).toBe("2026-03-01");
        expect(normalizeDate("31.02.2026")).toBe("31.02.2026");
        expect(normalizeDate("вчера")).toBe("вчера");
    });
    it("число с запятой и пробелами, текст, список, дата", () => {
        expect(parsePasted(col("qty", "number"), " 1 234,5 ")).toEqual({ ok: true, value: 1234.5 });
        expect(parsePasted(col("qty", "number"), "abc").ok).toBe(false);
        expect(parsePasted(col("name"), "  Роутер ")).toEqual({ ok: true, value: "Роутер" });
        expect(parsePasted(col("name"), "")).toEqual({ ok: true, value: null });
        expect(parsePasted(col("day", "date"), "01.03.2026")).toEqual({ ok: true, value: "2026-03-01" });
        expect(parsePasted(col("day", "date"), "31.02.2026").ok).toBe(false);
        expect(parsePasted(columns[4], "БУ")).toEqual({ ok: true, value: "БУ" });
        expect(parsePasted(columns[4], "Нет такого").ok).toBe(false);
    });
    it("флажок: слова, пусто — без изменений, неизвестное — ошибка", () => {
        for (const yes of ["Да", "да", "TRUE", "1", " yes "]) expect(parsePasted(columns[3], yes)).toEqual({ ok: true, value: true });
        for (const no of ["Нет", "false", "0", "No"]) expect(parsePasted(columns[3], no)).toEqual({ ok: true, value: false });
        expect(parsePasted(columns[3], "")).toEqual({ skip: true });
        expect(parsePasted(columns[3], "возможно").ok).toBe(false);
    });
});

describe("planPaste", () => {
    it("раскладывает блок от выделенной ячейки вправо и вниз", () => {
        const result = plan([["Новое 10", "5"], ["Новое 11", "6"]], at(0, 0));
        expect(result.rows).toEqual([
            { row_id: 10, version: "v10", values: { name: "Новое 10", qty: 5 } },
            { row_id: 11, version: "v11", values: { name: "Новое 11", qty: 6 } },
        ]);
        expect(result.cells).toBe(4);
        expect(result.errors).toEqual([]);
    });
    it("начинает со смещения: колонка и строка выделения", () => {
        const result = plan([["7"]], at(2, 1));
        expect(result.rows).toEqual([{ row_id: 12, version: "v12", values: { qty: 7 } }]);
    });
    it("одна ячейка буфера заполняет выделенный диапазон (массовая правка)", () => {
        const result = plan([["БУ"]], { r0: 0, r1: 2, c0: 4, c1: 4 });
        expect(result.rows.map(r => r.row_id)).toEqual([10, 11, 12]);
        expect(result.cells).toBe(3);
        expect(result.rows.every(r => r.values.state === "БУ")).toBe(true);
    });
    it("одна ячейка в одну — «single» для обычной правки", () => {
        const result = plan([["Один"]], at(1, 0));
        expect(result.single).toEqual({ r: 1, c: 0, raw: "Один" });
        expect(plan([["Один", "2"]], at(1, 0)).single).toBeNull();
        expect(plan([["Один"]], { r0: 0, r1: 1, c0: 0, c1: 0 }).single).toBeNull();
    });
    it("флажок в single приходит булевым значением", () => {
        expect(plan([["Да"]], at(0, 3)).single).toEqual({ r: 0, c: 3, raw: true });
    });
    it("ячейки без изменений не отправляются, строки без изменений — тоже", () => {
        const result = plan([["Имя 10", "10"], ["Другое", "11"]], at(0, 0));
        expect(result.rows).toEqual([{ row_id: 11, version: "v11", values: { name: "Другое" } }]);
        expect(result.unchanged).toBe(3);
        expect(plan([["Имя 10"]], at(0, 0)).rows).toEqual([]);
    });
    it("колонки только для чтения пропускаются и перечисляются", () => {
        const result = plan([["a", "b"]], at(0, 5));
        expect(result.rows).toEqual([]);
        expect(result.readOnly).toEqual(["RO"]);
        expect(result.skippedCols).toBe(1);
        const mixed = plan([["1", "9", "z"]], at(0, 3)); // флажок, список и «ro»
        expect(mixed.readOnly).toEqual(["RO"]);
        expect(mixed.errors.map(e => e.field)).toEqual(["state"]); // «9» не из списка
        expect(mixed.rows).toEqual([{ row_id: 10, version: "v10", values: { ok: true } }]); // «1» → флажок
    });
    it("считает строки и колонки, которые не поместились", () => {
        const result = plan([["a"], ["b"], ["c"], ["d"], ["e"]], at(1, 0));
        expect(result.skippedRows).toBe(3);
        expect(result.rows.map(r => r.row_id)).toEqual([11, 12]);
        expect(plan([["a", "1", "2026-01-01", "Да", "БУ", "ro", "лишняя"]], at(0, 0)).skippedCols).toBe(1);
    });
    it("неподходящие значения — ошибки по ячейкам, остальное готово", () => {
        const result = plan([["Хорошо", "abc", "31.02.2026", "возможно", "Нет такого"]], at(0, 0));
        expect(result.errors.map(e => e.field)).toEqual(["qty", "day", "ok", "state"]);
        expect(result.errors.every(e => e.row_id === 10 && e.message)).toBe(true);
        expect(result.rows).toEqual([{ row_id: 10, version: "v10", values: { name: "Хорошо" } }]);
    });
    it("короткие строки буфера дополняются пустыми значениями", () => {
        const result = plan([["А", "1", "01.01.2026"], ["Б"]], at(0, 0));
        expect(result.rows.find(r => r.row_id === 11).values).toEqual({ name: "Б", qty: null });
        expect(result.rows.find(r => r.row_id === 10).values).toEqual({ name: "А", qty: 1, day: "2026-01-01" });
    });
    it("пустой буфер ничего не планирует", () => {
        expect(plan([], at(0, 0)).rows).toEqual([]);
    });
    it("версия строки уходит вместе со значениями (для защиты от чужой правки)", () => {
        expect(plan([["Новое"]], at(0, 0)).rows[0].version).toBe("v10");
        const noVersion = planPaste({ columns, items: [{ _id: 1, name: "a" }], rect: at(0, 0), matrix: [["b"]], isEditable: editable });
        expect(noVersion.rows[0].version).toBeNull();
    });
    it("очистка и заполнение вниз строятся из диапазона", () => {
        const cleared = plan(clearMatrix({ r0: 0, r1: 1, c0: 0, c1: 1 }), { r0: 0, r1: 1, c0: 0, c1: 1 });
        expect(cleared.rows.map(r => r.values)).toEqual([{ name: null, qty: null }, { name: null, qty: null }]);
        const rect = { r0: 0, r1: 2, c0: 0, c1: 1 };
        const filled = plan(fillDownMatrix({ columns, items, rect }), rect);
        expect(filled.rows.map(r => r.row_id)).toEqual([11, 12]); // у строки 10 значения уже такие
        expect(filled.rows[0].values).toEqual({ name: "Имя 10", qty: 10 });
    });
});

describe("лимиты, ошибки и тексты", () => {
    it("слишком большая вставка", () => {
        expect(planLimitError({ rows: new Array(501), cells: 501 })).toMatch(/500 строк/);
        expect(planLimitError({ rows: new Array(10), cells: 5001 })).toMatch(/5000 ячеек/);
        expect(planLimitError({ rows: new Array(500), cells: 5000 })).toBeNull();
    });
    it("ошибки по ячейкам: ключ строка:колонка, первая ошибка побеждает", () => {
        const map = errorsByCell([
            { row_id: 10, field: "qty", message: "Нужно число" },
            { row_id: 10, field: "qty", message: "Вторая" },
            { row_id: 11, field: "name", message: "Нет прав" },
        ]);
        expect(map).toEqual({ "10:qty": "Нужно число", "11:name": "Нет прав" });
    });
    it("строка ошибки с названием колонки; неизвестную колонку показывает ключом", () => {
        expect(describeError({ row_id: 12, field: "qty", message: "Нужно число" }, columns)).toBe("Строка 12 · QTY: Нужно число");
        expect(describeError({ row_id: 12, field: "cf_9", message: "x" }, columns)).toBe("Строка 12 · cf_9: x");
    });
    it("диапазон в буфер: пусто, флажок, число", () => {
        const matrix = rangeToMatrix({ columns, items: [row(10, { day: "2026-03-01", ok: true, name: null })], rect: { r0: 0, r1: 5, c0: 0, c1: 3 } });
        expect(matrix).toEqual([["", "10", "2026-03-01", "Да"]]);
    });
    it("сообщение после вставки", () => {
        const text = pasteSummary({ unchanged: 2, skippedRows: 1, skippedCols: 0, readOnly: ["RO"] }, { cells: 6, rows: 3 });
        expect(text).toBe("Записано ячеек: 6, строк: 3; без изменений: 2; не поместилось строк: 1; только для чтения, пропущены: RO.");
        expect(pasteSummary({ unchanged: 0, skippedRows: 0, skippedCols: 0, readOnly: [] }, { cells: 1, rows: 1 })).toBe("Записано ячеек: 1, строк: 1.");
    });
});
