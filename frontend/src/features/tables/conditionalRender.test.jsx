import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DataGrid } from "./DataGrid";

const columns = [
    { key: "name", label: "Название", type: "text", sortable: true, filterable: true, ops: ["eq"] },
    { key: "amount", label: "Сумма", type: "number", sortable: true, filterable: true, ops: ["eq"] },
];
const items = [{ _id: 1, name: "Роутер", amount: 100 }, { _id: 2, name: "ONU", amount: 50 }];
const grid = props => renderToStaticMarkup(<DataGrid columns={columns} items={items} sort={[]} onSort={() => {}} loading={false} {...props} />);
const rule = (extra = {}) => ({ id: "r1", column: "amount", op: "gte", value: 100, color: "red", ...extra });

describe("DataGrid: условное форматирование", () => {
    it("красит только ячейки колонки, где значение подходит под правило", () => {
        const out = grid({ rules: [rule()] });
        expect((out.match(/tbl-fill-red/g) ?? []).length).toBe(1);
    });
    it("без правил и с правилом на другую колонку цвета нет", () => {
        expect(grid({ rules: [] })).not.toContain("tbl-fill-");
        expect(grid({ rules: [rule({ column: "name", op: "eq", value: "нет такого" })] })).not.toContain("tbl-fill-");
    });
    it("цвет, поставленный вручную, сильнее правила", () => {
        const out = grid({ rules: [rule()], fills: { 1: { amount: "blue" } } });
        expect(out).toContain("tbl-fill-blue");
        expect(out).not.toContain("tbl-fill-red");
    });
    it("для колонки действует первое подходящее правило", () => {
        const out = grid({ rules: [rule({ id: "a", op: "gte", value: 100, color: "green" }), rule({ id: "b", op: "gte", value: 0, color: "red" })] });
        expect((out.match(/tbl-fill-green/g) ?? []).length).toBe(1); // 100 → зелёное правило
        expect((out.match(/tbl-fill-red/g) ?? []).length).toBe(1); // 50 → до красного правила дошла очередь
    });
});
