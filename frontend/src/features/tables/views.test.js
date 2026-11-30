import { describe, expect, it } from "vitest";
import {
    applyViewToMeta, definitionOf, definitionSummary, droppedNotice, groupViews, isDirty, isEditableView, parseViewName,
    sameDefinition,
} from "./views";

const meta = {
    default_columns: ["title", "amount"],
    columns: ["title", "amount", "owner_name", "stage_kind"].map(key => ({ key })),
};
const view = (extra = {}) => ({ key: "view:1", id: 1, builtin: false, visibility: "private", can_edit: true, name: "В", columns: [], filters: [], sort: [], ...extra });
const WON = { field: "stage_kind", op: "eq", value: "won" };

describe("parseViewName", () => {
    it("обрезает пробелы; пустое и длинное — ошибка", () => {
        expect(parseViewName("  Продажи ")).toEqual({ ok: true, value: "Продажи" });
        expect(parseViewName("   ").ok).toBe(false);
        expect(parseViewName(null).ok).toBe(false);
        expect(parseViewName("я".repeat(101)).error).toMatch(/100/);
        expect(parseViewName("я".repeat(100)).ok).toBe(true);
    });
});

describe("definitionOf", () => {
    it("приводит настройки к виду для сервера: значение null вместо undefined", () => {
        expect(definitionOf({ keys: ["a"], filters: [{ field: "x", op: "is_null" }], sort: [{ field: "a", direction: "asc", лишнее: 1 }] })).toEqual({
            columns: ["a"], filters: [{ field: "x", op: "is_null", value: null }], sort: [{ field: "a", direction: "asc" }],
        });
    });
    it("не отдаёт исходные массивы (изменение копии не меняет таблицу)", () => {
        const keys = ["a"];
        definitionOf({ keys, filters: [], sort: [] }).columns.push("b");
        expect(keys).toEqual(["a"]);
    });
});

describe("applyViewToMeta", () => {
    it("применяет вид как есть, если всё на месте", () => {
        const applied = applyViewToMeta(view({ columns: ["owner_name", "title"], filters: [WON], sort: [{ field: "owner_name", direction: "desc" }] }), meta);
        expect(applied.keys).toEqual(["owner_name", "title"]);
        expect(applied.filters).toEqual([WON]);
        expect(applied.sort).toEqual([{ field: "owner_name", direction: "desc" }]);
        expect(applied.dropped).toEqual({ columns: 0, filters: 0, sort: 0 });
    });
    it("пустой список колонок — колонки таблицы по умолчанию", () => {
        const applied = applyViewToMeta(view({ columns: [] }), meta);
        expect(applied.keys).toEqual(["title", "amount"]);
        expect(applied.dropped.columns).toBe(0);
    });
    it("убирает исчезнувшие колонки, фильтры и сортировку и считает убранное", () => {
        const applied = applyViewToMeta(
            view({ columns: ["title", "cf_9", "cf_10"], filters: [WON, { field: "cf_9", op: "eq", value: 1 }], sort: [{ field: "cf_9", direction: "asc" }] }),
            meta,
        );
        expect(applied.keys).toEqual(["title"]);
        expect(applied.filters).toEqual([WON]);
        expect(applied.sort).toEqual([]);
        expect(applied.dropped).toEqual({ columns: 2, filters: 1, sort: 1 });
    });
    it("если не осталось ни одной колонки — берутся колонки по умолчанию", () => {
        const applied = applyViewToMeta(view({ columns: ["cf_9"] }), meta);
        expect(applied.keys).toEqual(["title", "amount"]);
        expect(applied.dropped.columns).toBe(1);
    });
    it("повторы колонок убираются, значение фильтра без значения становится null", () => {
        const applied = applyViewToMeta(view({ columns: ["title", "title"], filters: [{ field: "title", op: "is_null" }] }), meta);
        expect(applied.keys).toEqual(["title"]);
        expect(applied.filters[0].value).toBeNull();
    });
});

describe("droppedNotice", () => {
    it("ничего не убрано — нет сообщения", () => {
        expect(droppedNotice({ columns: 0, filters: 0, sort: 0 })).toBeNull();
    });
    it("перечисляет убранное со склонением", () => {
        expect(droppedNotice({ columns: 1, filters: 2, sort: 5 })).toBe(
            "В виде убрано то, чего больше нет в таблице: 1 колонка, 2 условия, 5 ключей сортировки.",
        );
        expect(droppedNotice({ columns: 3, filters: 0, sort: 1 })).toMatch(/3 колонки, 1 ключ сортировки/);
    });
});

describe("sameDefinition / isDirty", () => {
    const state = { keys: ["title", "amount"], filters: [], sort: [] };
    it("порядок колонок важен, лишний null в значении фильтра — нет", () => {
        expect(sameDefinition({ columns: ["a", "b"], filters: [], sort: [] }, { columns: ["b", "a"], filters: [], sort: [] })).toBe(false);
        expect(sameDefinition(
            { columns: ["a"], filters: [{ field: "x", op: "is_null" }], sort: [] },
            { columns: ["a"], filters: [{ field: "x", op: "is_null", value: null }], sort: [] },
        )).toBe(true);
    });
    it("только что открытый вид не изменён, в том числе когда часть колонок убрана при открытии", () => {
        const v = view({ columns: ["title", "amount"] });
        expect(isDirty(v, meta, state)).toBe(false);
        const stale = view({ columns: ["title", "cf_9", "amount"] });
        expect(isDirty(stale, meta, state)).toBe(false); // применилось ровно то, что осталось
    });
    it("правка колонок, фильтров или сортировки делает вид изменённым", () => {
        const v = view({ columns: ["title", "amount"] });
        expect(isDirty(v, meta, { ...state, keys: ["title"] })).toBe(true);
        expect(isDirty(v, meta, { ...state, filters: [WON] })).toBe(true);
        expect(isDirty(v, meta, { ...state, sort: [{ field: "title", direction: "asc" }] })).toBe(true);
    });
});

describe("groupViews / isEditableView / definitionSummary", () => {
    it("готовые, общие и мои", () => {
        const groups = groupViews([
            view({ key: "builtin:a", builtin: true, visibility: "shared" }),
            view({ key: "view:2", visibility: "shared" }),
            view({ key: "view:3" }),
        ]);
        expect(groups.builtin.map(v => v.key)).toEqual(["builtin:a"]);
        expect(groups.shared.map(v => v.key)).toEqual(["view:2"]);
        expect(groups.mine.map(v => v.key)).toEqual(["view:3"]);
    });
    it("править можно только сохранённый вид с правом правки", () => {
        expect(isEditableView(view())).toBe(true);
        expect(isEditableView(view({ can_edit: false }))).toBe(false);
        expect(isEditableView(view({ builtin: true, can_edit: true }))).toBe(false);
        expect(isEditableView(null)).toBe(false);
    });
    it("краткое описание", () => {
        expect(definitionSummary({ columns: ["a", "b"], filters: [WON], sort: [] })).toBe("Колонок: 2, условий: 1, без сортировки");
        expect(definitionSummary({ columns: ["a"], filters: [], sort: [{}, {}] })).toBe("Колонок: 1, условий: 0, сортировка по 2 ключам");
    });
});
