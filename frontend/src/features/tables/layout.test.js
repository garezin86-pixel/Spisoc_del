import { describe, expect, it } from "vitest";
import {
    FILL_PALETTE, MAX_COL_WIDTH, MIN_COL_WIDTH, applyFills, clampWidth, emptyLayout, fillCells, fillClass, formatTotal,
    isSummable, loadLayout, normalizeLayout, saveLayout, totalCellText, widthsFor, withSnapshot, withWidth,
} from "./layout";

const memoryStorage = () => {
    const data = new Map();
    return { getItem: k => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: k => data.delete(k), data };
};

describe("раскладка", () => {
    it("ширина ограничена, дробные округляются", () => {
        expect(clampWidth(5)).toBe(MIN_COL_WIDTH);
        expect(clampWidth(99999)).toBe(MAX_COL_WIDTH);
        expect(clampWidth(150.6)).toBe(151);
        expect(clampWidth(undefined)).toBe(MIN_COL_WIDTH);
    });
    it("испорченное сохранённое не ломает таблицу", () => {
        expect(normalizeLayout(null)).toEqual(emptyLayout());
        expect(normalizeLayout("x")).toEqual(emptyLayout());
        expect(normalizeLayout({ widths: [1, 2], freeze: "yes", aggregate: "drop table" })).toEqual(emptyLayout());
        expect(normalizeLayout({ widths: { a: 200, b: "wide", c: NaN, d: 1 }, freeze: true, aggregate: "avg" })).toEqual({
            widths: { a: 200, d: MIN_COL_WIDTH }, freeze: true, aggregate: "avg",
        });
    });
    it("сохраняется и читается по источнику; пустая раскладка хранилище не занимает", () => {
        const storage = memoryStorage();
        const layout = { widths: { name: 240 }, freeze: true, aggregate: "max" };
        saveLayout("clients", layout, storage);
        expect(loadLayout("clients", storage)).toEqual(layout);
        expect(loadLayout("deals", storage)).toEqual(emptyLayout());
        saveLayout("clients", emptyLayout(), storage);
        expect(storage.data.size).toBe(0);
    });
    it("недоступное хранилище и неверный JSON — раскладка по умолчанию, без ошибки", () => {
        const broken = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); }, removeItem: () => {} };
        expect(loadLayout("clients", broken)).toEqual(emptyLayout());
        expect(() => saveLayout("clients", { widths: { a: 100 }, freeze: false, aggregate: "sum" }, broken)).not.toThrow();
        expect(loadLayout("clients", { getItem: () => "{oops" })).toEqual(emptyLayout());
    });
    it("ширину можно задать и сбросить", () => {
        const set = withWidth(emptyLayout(), "name", 300);
        expect(set.widths).toEqual({ name: 300 });
        expect(withWidth(set, "name", null).widths).toEqual({});
    });
    it("первое изменение фиксирует ширину всех колонок, следующее — нет", () => {
        const first = withSnapshot(emptyLayout(), { a: 100, b: 220 });
        expect(first.widths).toEqual({ a: 100, b: 220 });
        expect(withSnapshot(first, { a: 1, b: 2 })).toBe(first);
    });
    it("ширины убранных колонок не попадают в таблицу", () => {
        expect(widthsFor({ widths: { a: 100, gone: 300 } }, ["a", "b"])).toEqual({ a: 100 });
    });
});

describe("итоги", () => {
    const money = { key: "amount", type: "number" };
    const qty = { key: "qty", type: "number" };
    it("считаются только числа, кроме номеров и идентификаторов", () => {
        expect(isSummable(money)).toBe(true);
        expect(isSummable({ key: "id", type: "number" })).toBe(false);
        expect(isSummable({ key: "client_id", type: "number" })).toBe(false);
        expect(isSummable({ key: "title", type: "text" })).toBe(false);
    });
    it("форматирование: разряды, среднее до сотых, пустое — тире", () => {
        expect(formatTotal(1234.5, "sum")).toBe((1234.5).toLocaleString("ru-RU", { maximumFractionDigits: 4 }));
        expect(formatTotal(10 / 3, "avg")).toBe((3.33).toLocaleString("ru-RU"));
        expect(formatTotal(null, "sum")).toBe("—");
        expect(formatTotal(0, "sum")).toBe("0");
    });
    it("деньги разных валют не складываются", () => {
        const totals = { columns: {}, currencies: { amount: [
            { currency: "USD", count: 2, sum: 150.5, avg: 75.25, min: 50.5, max: 100 },
            { currency: "EUR", count: 1, sum: 70, avg: 70, min: 70, max: 70 },
            { currency: null, count: 0, sum: null, avg: null, min: null, max: null },
        ] } };
        const text = totalCellText(money, totals, "sum");
        expect(text).toContain("USD");
        expect(text).toContain("EUR");
        expect(text).toContain(" · ");
        expect(text).not.toContain("220"); // 150,5 + 70 не складывается
        expect(totalCellText(money, totals, "count")).toBe("2 · 1 · 0".replace("0", "0"));
    });
    it("обычная числовая колонка — одно значение; не числовая и пустой ответ — пусто", () => {
        const totals = { columns: { qty: { count: 3, sum: 12.5, avg: 4.17, min: 2.5, max: 10 } }, currencies: {} };
        expect(totalCellText(qty, totals, "max")).toBe(formatTotal(10, "max"));
        expect(totalCellText({ key: "title", type: "text" }, totals, "sum")).toBe("");
        expect(totalCellText(qty, null, "sum")).toBe("");
        expect(totalCellText({ key: "other", type: "number" }, totals, "sum")).toBe("");
    });
});

describe("заливка", () => {
    it("класс только для цветов из палитры", () => {
        for (const { key } of FILL_PALETTE) expect(fillClass(key)).toBe(`tbl-fill-${key}`);
        expect(fillClass("#ff0000")).toBe("");
        expect(fillClass("red; background:url(x)")).toBe("");
        expect(fillClass(undefined)).toBe("");
    });
    it("диапазон выделения превращается в ячейки с id строки и ключом колонки", () => {
        const columns = [{ key: "name" }, { key: "phone" }, { key: "status" }];
        const items = [{ _id: 10 }, { _id: 11 }, { _id: 12 }];
        expect(fillCells({ columns, items, rect: { r0: 1, r1: 2, c0: 0, c1: 1 } })).toEqual([
            { row_id: 11, field: "name" }, { row_id: 11, field: "phone" },
            { row_id: 12, field: "name" }, { row_id: 12, field: "phone" },
        ]);
    });
    it("заливка ставится, перекрашивается и снимается, не меняя исходный объект", () => {
        const start = { 5: { name: "red" } };
        const painted = applyFills(start, [{ row_id: 5, field: "phone" }, { row_id: 6, field: "name" }], "green");
        expect(painted).toEqual({ 5: { name: "red", phone: "green" }, 6: { name: "green" } });
        expect(start).toEqual({ 5: { name: "red" } });
        const cleared = applyFills(painted, [{ row_id: 5, field: "name" }, { row_id: 5, field: "phone" }, { row_id: 6, field: "name" }], null);
        expect(cleared).toEqual({});
        expect(applyFills(undefined, [{ row_id: 1, field: "a" }], "blue")).toEqual({ 1: { a: "blue" } });
    });
});
