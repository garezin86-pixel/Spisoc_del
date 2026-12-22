import { describe, expect, it } from "vitest";
import {
    MAX_SORTS, moveColumn, nextSort, nextSortMulti, removeSortKey, reorderColumn, setSortKey, sortDirection, sortPosition,
} from "./tableLogic";
import { buildMenuItems } from "./columnMenuItems";

const asc = field => ({ field, direction: "asc" });
const desc = field => ({ field, direction: "desc" });

describe("сортировка по нескольким колонкам", () => {
    it("обычный щелчок заменяет всю сортировку одной колонкой: по возрастанию, по убыванию, сброс", () => {
        expect(nextSort([], "a")).toEqual([asc("a")]);
        expect(nextSort([asc("a")], "a")).toEqual([desc("a")]);
        expect(nextSort([desc("a")], "a")).toEqual([]);
        expect(nextSort([asc("a"), asc("b")], "c")).toEqual([asc("c")]);
        expect(nextSort([asc("a"), asc("b")], "b")).toEqual([desc("b")]); // направление берётся у самой колонки
    });
    it("Shift+щелчок добавляет ключи по порядку, повторно меняет сторону, затем убирает", () => {
        let sort = nextSort([], "a");
        sort = nextSortMulti(sort, "b");
        expect(sort).toEqual([asc("a"), asc("b")]);
        sort = nextSortMulti(sort, "b");
        expect(sort).toEqual([asc("a"), desc("b")]);
        sort = nextSortMulti(sort, "b");
        expect(sort).toEqual([asc("a")]);
    });
    it("больше MAX_SORTS ключей не добавляется (сервер ответил бы ошибкой)", () => {
        const full = Array.from({ length: MAX_SORTS }, (_, i) => asc(`k${i}`));
        expect(MAX_SORTS).toBe(3);
        expect(nextSortMulti(full, "лишняя")).toEqual(full);
        expect(setSortKey(full, "лишняя", "asc", { add: true })).toEqual(full);
    });
    it("меню: без «добавить» сортировка заменяется, с «добавить» остальные ключи сохраняются, сторона существующего меняется на месте", () => {
        expect(setSortKey([asc("a"), asc("b")], "c", "desc")).toEqual([desc("c")]);
        expect(setSortKey([asc("a")], "b", "desc", { add: true })).toEqual([asc("a"), desc("b")]);
        expect(setSortKey([asc("a"), asc("b")], "a", "desc", { add: true })).toEqual([desc("a"), asc("b")]);
        expect(removeSortKey([asc("a"), desc("b")], "a")).toEqual([desc("b")]);
    });
    it("направление и номер читаются по любой колонке, а не только по первой", () => {
        const sort = [asc("a"), desc("b")];
        expect([sortDirection(sort, "a"), sortDirection(sort, "b"), sortDirection(sort, "c")]).toEqual(["asc", "desc", null]);
        expect([sortPosition(sort, "a"), sortPosition(sort, "b"), sortPosition(sort, "c")]).toEqual([1, 2, null]);
    });
});

describe("порядок колонок", () => {
    it("перетаскивание ставит колонку на место другой в обе стороны", () => {
        expect(reorderColumn(["a", "b", "c", "d"], "a", "c")).toEqual(["b", "c", "a", "d"]);
        expect(reorderColumn(["a", "b", "c", "d"], "d", "b")).toEqual(["a", "d", "b", "c"]);
    });
    it("неизвестные ключи и «на себя» ничего не меняют", () => {
        const keys = ["a", "b", "c"];
        expect(reorderColumn(keys, "a", "a")).toBe(keys);
        expect(reorderColumn(keys, "x", "b")).toBe(keys);
        expect(reorderColumn(keys, "a", "x")).toBe(keys);
        expect(moveColumn(keys, "a", -1)).toBe(keys); // край
    });
});

describe("новые пункты меню колонки", () => {
    const col = { key: "k", label: "К", type: "text", sortable: true };
    const ids = items => items.filter(i => i.id).map(i => i.id);
    it("«к сортировке» появляется, когда она уже есть и ключей меньше трёх; для колонки в сортировке — «изменить»", () => {
        expect(ids(buildMenuItems({ column: col, sortCount: 0 }))).not.toContain("sort-add-asc");
        expect(ids(buildMenuItems({ column: col, sortCount: 1 }))).toContain("sort-add-asc");
        expect(ids(buildMenuItems({ column: col, sortCount: MAX_SORTS }))).not.toContain("sort-add-asc");
        const inSort = buildMenuItems({ column: col, sortCount: MAX_SORTS, sortDir: "asc" });
        expect(inSort.find(i => i.id === "sort-add-desc").label).toMatch(/^Изменить в сортировке/);
    });
    it("«убрать из сортировки» только когда ключей несколько", () => {
        expect(ids(buildMenuItems({ column: col, sortCount: 1, sortDir: "asc" }))).not.toContain("sort-remove");
        expect(ids(buildMenuItems({ column: col, sortCount: 2, sortDir: "asc" }))).toContain("sort-remove");
    });
    it("фильтр и выделение колонки по запросу, сдвиг недоступен на краю", () => {
        const items = buildMenuItems({ column: col, canFilter: true, canSelect: true, canMoveLeft: false, canMoveRight: true });
        expect(ids(items)).toEqual(expect.arrayContaining(["filter", "select-column"]));
        expect(items.find(i => i.id === "move-left").disabled).toBe(true);
        expect(items.find(i => i.id === "move-right").disabled).toBe(false);
        expect(ids(buildMenuItems({ column: col }))).not.toContain("filter");
    });
});
