import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { GroupsView } from "./GroupsView";
import { aggregateTexts, groupByParam, groupableColumns } from "./grouping";

const columns = [
    { key: "s", label: "Статус", type: "select" },
    { key: "d", label: "Дата", type: "date" },
    { key: "n", label: "Сумма", type: "number" },
    { key: "o", label: "Менеджер", type: "text", groupable: true },
];

describe("группировка", () => {
    it("группировать можно не по любой колонке", () => {
        expect(groupableColumns(columns).map(c => c.key)).toEqual(["s", "d", "o"]);
    });
    it("у дат есть период, повторы пропускаются", () => {
        expect(groupByParam([{ key: "s", bucket: "month" }, { key: "d", bucket: "year" }, { key: "s" }], columns)).toBe("s,d:year");
    });
    it("валюты не складываются", () => {
        const group = { columns: {}, currencies: { n: [{ currency: "USD", sum: 10 }, { currency: "EUR", sum: 5 }] } };
        expect(aggregateTexts(group, "sum", columns)).toEqual(["Сумма: 10 USD", "Сумма: 5 EUR"]);
    });
    it("режим показывает выбор уровней", () => {
        const out = renderToStaticMarkup(<GroupsView token="t" source="tasks" meta={{ columns }} columns={columns} keys={["n"]} filters={[]} sort={[]} search="" refreshKey="0" grouping={{ levels: [], fn: "sum" }} onGroupingChange={() => {}} />);
        expect(out).toContain("Уровень группировки 1");
        expect(out).toContain("+ уровень");
    });
});
