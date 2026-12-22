import { describe, expect, it } from "vitest";
import {
    MAX_RULES, conditionalColor, dayNumber, describeRule, groupRules, loadRules, matches, normalizeRule, opsFor, saveRules, todayNumber,
} from "./conditional";

const num = { key: "amount", label: "Сумма", type: "number" };
const txt = { key: "name", label: "Название", type: "text" };
const dat = { key: "due", label: "Срок", type: "date" };
const columns = [num, txt, dat, { key: "done", label: "Готово", type: "boolean" }, { key: "owner", label: "Ответственный", type: "user" }];
const TODAY = dayNumber("2026-12-18");
const rule = (column, op, extra = {}) => ({ id: "r", column: column.key, op, color: "red", ...extra });

describe("числа", () => {
    it.each([["gt", 100, 101, true], ["gt", 100, 100, false], ["gte", 100, 100, true], ["lt", 100, 99, true], ["lte", 100, 101, false],
        ["eq", 5, 5, true], ["ne", 5, 5, false]])("%s %s: значение %s → %s", (op, limit, value, expected) => {
        expect(matches(rule(num, op, { value: limit }), value, num)).toBe(expected);
    });
    it("«между» не зависит от порядка границ, число-строка тоже считается", () => {
        const r = rule(num, "between", { value: 10, value2: 5 });
        expect([matches(r, 7, num), matches(r, "7,5", num), matches(r, 11, num), matches(r, 5, num)]).toEqual([true, true, false, true]);
    });
    it("пустое и нечисловое значение условиям-сравнениям не подходит, «пусто» подходит", () => {
        expect(matches(rule(num, "lt", { value: 100 }), null, num)).toBe(false);
        expect(matches(rule(num, "lt", { value: 100 }), "abc", num)).toBe(false);
        expect(matches(rule(num, "empty"), null, num)).toBe(true);
        expect(matches(rule(num, "notempty"), 0, num)).toBe(true); // ноль — это значение
    });
});

describe("даты", () => {
    const at = (op, value, extra = {}) => matches(rule(dat, op, extra), value, dat, TODAY);
    it("просрочено, сегодня, ближайшие дни", () => {
        expect([at("overdue", "2026-12-17"), at("overdue", "2026-12-18"), at("overdue", null)]).toEqual([true, false, false]);
        expect([at("today", "2026-12-18"), at("today", "2026-12-19")]).toEqual([true, false]);
        expect([at("within", "2026-12-18", { value: 3 }), at("within", "2026-12-21", { value: 3 }), at("within", "2026-12-22", { value: 3 }), at("within", "2026-12-17", { value: 3 })])
            .toEqual([true, true, false, false]);
    });
    it("раньше и позже заданной даты", () => {
        expect([at("before", "2026-01-01", { value: "2026-02-01" }), at("after", "2026-01-01", { value: "2026-02-01" })]).toEqual([true, false]);
    });
    it("день считается по календарю, а не по часам: конец суток всё ещё «сегодня»", () => {
        expect(dayNumber("2026-12-18")).toBe(todayNumber(new Date(2026, 11, 18, 23, 59)));
        expect(dayNumber("не дата")).toBeNull();
    });
});

describe("текст, флажки, связи", () => {
    it("текст без учёта регистра; пустая строка в «содержит» ничего не красит", () => {
        expect(matches(rule(txt, "contains", { value: "РОУТ" }), "Роутер", txt)).toBe(true);
        expect(matches(rule(txt, "contains", { value: "" }), "Роутер", txt)).toBe(false);
        expect(matches(rule(txt, "eq", { value: "onu" }), "ONU", txt)).toBe(true);
    });
    it("флажок: Да только для true, Нет только для false (пусто не считается)", () => {
        const done = columns[3];
        expect([matches(rule(done, "yes"), true, done), matches(rule(done, "yes"), null, done), matches(rule(done, "no"), false, done), matches(rule(done, "no"), null, done)])
            .toEqual([true, false, true, false]);
    });
    it("для связей доступно только «пусто / не пусто»", () => {
        expect(opsFor("user").map(o => o.key)).toEqual(["empty", "notempty"]);
        expect(matches(rule(columns[4], "empty"), null, columns[4])).toBe(true);
    });
});

describe("порядок правил и проверка формы", () => {
    it("для колонки действует первое подходящее правило", () => {
        const rules = [rule(num, "gt", { value: 1000, color: "red" }), rule(num, "gt", { value: 100, color: "yellow" }), rule(txt, "eq", { value: "x", color: "blue" })];
        const by = groupRules(rules);
        expect([conditionalColor(by.amount, 5000, num), conditionalColor(by.amount, 500, num), conditionalColor(by.amount, 5, num), conditionalColor(by.nope, 1, num)])
            .toEqual(["red", "yellow", null, null]);
    });
    it("форма: колонка, условие, значение и цвет обязательны и проверяются", () => {
        const ok = normalizeRule({ column: "amount", op: "gt", value: "1000", color: "red" }, columns);
        expect(ok.ok).toBe(true);
        expect(ok.rule.value).toBe(1000);
        expect(normalizeRule({ column: "amount", op: "gt", value: "abc", color: "red" }, columns).ok).toBe(false);
        expect(normalizeRule({ column: "amount", op: "gt", value: "1", color: "розовый" }, columns).ok).toBe(false);
        expect(normalizeRule({ column: "nope", op: "gt", value: "1", color: "red" }, columns).ok).toBe(false);
        expect(normalizeRule({ column: "name", op: "gt", value: "1", color: "red" }, columns).ok).toBe(false); // «больше» к тексту не подходит
        expect(normalizeRule({ column: "amount", op: "between", value: "1", color: "red" }, columns).ok).toBe(false);
        expect(normalizeRule({ column: "due", op: "within", value: "-2", color: "red" }, columns).ok).toBe(false);
        expect(normalizeRule({ column: "due", op: "before", value: "18.12.2026", color: "red" }, columns).ok).toBe(false);
        expect(normalizeRule({ column: "due", op: "overdue", color: "red" }, columns).ok).toBe(true); // значение не нужно
    });
    it("описание читается по-человечески", () => {
        expect(describeRule(rule(num, "gt", { value: 1000 }), columns)).toBe("Сумма: больше 1000 → красный");
        expect(describeRule(rule(dat, "overdue", { color: "orange" }), columns)).toContain("просрочено");
        expect(describeRule(rule(num, "between", { value: 1, value2: 5 }), columns)).toContain("между 1 и 5");
    });
});

describe("хранение", () => {
    const fakeStorage = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: k => m.delete(k), m }; };
    it("сохраняется по источнику, пустой список стирает запись", () => {
        const s = fakeStorage();
        saveRules("clients", [rule(num, "gt", { value: 1 })], s);
        expect(loadRules("clients", s)).toHaveLength(1);
        expect(loadRules("deals", s)).toEqual([]);
        saveRules("clients", [], s);
        expect(s.m.size).toBe(0);
    });
    it("испорченные данные не ломают таблицу, лишние правила обрезаются", () => {
        const s = fakeStorage();
        s.setItem("spisoc_tables_rules:a", "{не json");
        expect(loadRules("a", s)).toEqual([]);
        s.setItem("spisoc_tables_rules:b", JSON.stringify([{ column: "x", op: "gt", color: "red" }, { column: 5 }, null, { column: "y", op: "gt", color: "розовый" }]));
        expect(loadRules("b", s)).toHaveLength(1);
        s.setItem("spisoc_tables_rules:c", JSON.stringify(Array.from({ length: MAX_RULES + 5 }, () => rule(num, "empty"))));
        expect(loadRules("c", s)).toHaveLength(MAX_RULES);
    });
    it("недоступное хранилище не роняет", () => {
        const broken = { getItem() { throw new Error("запрещено"); }, setItem() { throw new Error("запрещено"); }, removeItem() {} };
        expect(loadRules("a", broken)).toEqual([]);
        expect(() => saveRules("a", [rule(num, "empty")], broken)).not.toThrow();
    });
});
