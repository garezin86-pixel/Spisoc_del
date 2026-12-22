import { describe, expect, it } from "vitest";
import { aggregateOfItem, buildMenuItems } from "./columnMenuItems";

const col = (type, extra = {}) => ({ key: "k", label: "К", type, sortable: true, ...extra });
const ids = items => items.filter(i => i.id).map(i => i.id);
const byId = (items, id) => items.find(i => i.id === id);

describe("пункты меню колонки", () => {
    it("подписи сортировки зависят от типа колонки", () => {
        expect(byId(buildMenuItems({ column: col("number") }), "sort-asc").label).toBe("Сначала меньшие");
        expect(byId(buildMenuItems({ column: col("date") }), "sort-desc").label).toBe("Сначала новые");
        expect(byId(buildMenuItems({ column: col("text") }), "sort-asc").label).toBe("От А до Я");
        expect(byId(buildMenuItems({ column: col("boolean") }), "sort-desc").label).toBe("Сначала «Да»");
    });
    it("текущая сортировка отмечена, «Сбросить сортировку» есть только когда сортировка по этой колонке включена", () => {
        const sorted = buildMenuItems({ column: col("text"), sortDir: "desc" });
        expect(byId(sorted, "sort-desc").checked).toBe(true);
        expect(byId(sorted, "sort-asc").checked).toBe(false);
        expect(ids(sorted)).toContain("sort-clear");
        expect(ids(buildMenuItems({ column: col("text") }))).not.toContain("sort-clear");
    });
    it("колонка, по которой сортировать нельзя, не получает активных пунктов сортировки", () => {
        const items = buildMenuItems({ column: col("text", { sortable: false }) });
        expect(byId(items, "sort-asc").disabled).toBe(true);
        expect(byId(items, "sort-desc").disabled).toBe(true);
    });
    it("скрыть нельзя последнюю колонку", () => {
        expect(byId(buildMenuItems({ column: col("text"), canHide: false }), "hide").disabled).toBe(true);
        expect(byId(buildMenuItems({ column: col("text") }), "hide").disabled).toBeFalsy();
    });
    it("закрепление предлагается только первой колонке и меняет подпись", () => {
        expect(ids(buildMenuItems({ column: col("text") }))).not.toContain("freeze");
        expect(byId(buildMenuItems({ column: col("text"), isFirst: true }), "freeze").label).toBe("Закрепить первую колонку");
        expect(byId(buildMenuItems({ column: col("text"), isFirst: true, frozen: true }), "freeze").label).toBe("Открепить первую колонку");
    });
    it("«Сбросить ширину» только у колонки с заданной шириной", () => {
        expect(ids(buildMenuItems({ column: col("text") }))).not.toContain("reset-width");
        expect(ids(buildMenuItems({ column: col("text"), hasWidth: true }))).toContain("reset-width");
    });
    it("итог внизу: все пять функций, текущая отмечена; у нечисловой колонки раздела нет", () => {
        const items = buildMenuItems({ column: col("number"), aggregate: "avg" });
        const aggs = items.filter(i => i.id?.startsWith("agg-"));
        expect(aggs.map(i => i.id)).toEqual(["agg-sum", "agg-avg", "agg-min", "agg-max", "agg-count"]);
        expect(aggs.filter(i => i.checked).map(i => i.id)).toEqual(["agg-avg"]);
        expect(items.some(i => i.kind === "heading" && i.label === "Итог внизу")).toBe(true);
        expect(ids(buildMenuItems({ column: col("text") })).some(id => id.startsWith("agg-"))).toBe(false);
    });
    it("aggregateOfItem выделяет функцию из id пункта", () => {
        expect(aggregateOfItem("agg-max")).toBe("max");
        expect(aggregateOfItem("hide")).toBeNull();
        expect(aggregateOfItem(undefined)).toBeNull();
    });
});
