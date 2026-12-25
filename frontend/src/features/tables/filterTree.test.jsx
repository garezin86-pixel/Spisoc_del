import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FilterBar } from "./FilterBar";
import { addCondition, addGroup, compactFilters, countConditions, filtersParam, pruneFilters, removeNode, setGroupOp } from "./filterTree";
import { buildRowsQuery, describeFilter, parseFilterValue } from "./tableLogic";
import { applyViewToMeta, definitionOf, definitionSummary } from "./views";

const a = { field: "a", op: "eq", value: 1 };
const b = { field: "b", op: "eq", value: 2 };
const tree = { op: "or", items: [a, { op: "and", items: [b] }] };

describe("дерево фильтров", () => {
    it("«всё через И» остаётся списком, «любое» — группой", () => {
        expect(addCondition([a], [], b)).toEqual([a, b]);
        expect(setGroupOp([a], [], "or")).toEqual({ op: "or", items: [a] });
        expect(setGroupOp({ op: "or", items: [a] }, [], "and")).toEqual([a]);
    });
    it("группы добавляются, наполняются и удаляются", () => {
        const withGroup = addGroup([a], []);
        expect(withGroup).toEqual({ op: "and", items: [a, { op: "or", items: [] }] });
        expect(addCondition(withGroup, [1], b).items[1].items).toEqual([b]);
        expect(removeNode(withGroup, [1])).toEqual([a]);
    });
    it("пустые группы на сервер не уходят", () => {
        expect(compactFilters(addGroup([a], []))).toEqual([a]);
        expect(filtersParam(addGroup([], []))).toBeNull();
        expect(JSON.parse(new URLSearchParams(buildRowsQuery({ filters: tree })).get("filters"))).toEqual(tree);
    });
    it("счёт, очистка удалённых колонок и виды", () => {
        expect(countConditions(tree)).toBe(2);
        expect(pruneFilters(tree, new Set(["a", "b"]))).toBe(tree);
        expect(pruneFilters(tree, new Set(["a"]))).toEqual({ op: "or", items: [a] });
        expect(definitionOf({ keys: ["a"], filters: tree, sort: [] }).filters).toEqual(tree);
        expect(definitionSummary({ columns: ["a"], filters: tree, sort: [] })).toContain("условий: 2");
        const view = { columns: [], filters: tree, sort: [] };
        const meta = { columns: [{ key: "a" }], default_columns: ["a"] };
        expect(applyViewToMeta(view, meta).dropped.filters).toBe(1);
    });
});

describe("новые операции", () => {
    const date = { key: "d", label: "Дата", type: "date" };
    it("период и относительные даты", () => {
        expect(parseFilterValue(date, "between", ["2026-01-01", "2026-02-01"]).ok).toBe(true);
        expect(parseFilterValue(date, "between", ["2026-02-01", "2026-01-01"]).ok).toBe(false);
        expect(parseFilterValue(date, "today", "")).toEqual({ ok: true, value: undefined });
        expect(describeFilter({ field: "d", op: "this_week" }, [date])).toBe("Дата — эта неделя");
    });
});

describe("разметка дерева", () => {
    const columns = [{ key: "a", label: "А", type: "number", filterable: true, ops: ["eq"] }];
    it("показывает вложенную группу и переключатель", () => {
        const nested = { op: "or", items: [a, { op: "and", items: [a] }] };
        const out = renderToStaticMarkup(<FilterBar columns={columns} filters={nested} onChange={() => {}} onClear={() => {}} />);
        expect(out).toContain("любое из условий");
        expect(out).toContain("Удалить группу");
    });
});
